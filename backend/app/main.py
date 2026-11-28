"""FastAPI: upload / review / archive + static frontend, single origin."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
from threading import Lock
import time

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import db as dbmod
from .archive import ARCHIVE_AGENTS_MD, archive_document, regenerate_index, safe_join
from .config import Settings
from .extractor import ALLOWED_EXTS, check_signature
from .models import (
    ApproveRequest,
    CategoriesResponse,
    DocumentPublic,
    DocumentsListResponse,
    HealthResponse,
    IndexEntry,
    RebuildIndexResponse,
    RetryResponse,
    UploadResponse,
)

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("archivist.api")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

app = FastAPI(title="AI Archivist")


def S() -> Settings:
    return Settings()  # fresh each call: env-driven, test-friendly


def get_conn(s: Settings):
    os.makedirs(s.state_dir, exist_ok=True)
    return dbmod.connect(s.db_path)


def public_doc(d: dict, s: Settings) -> dict:
    preview = ""
    inbox_preview = os.path.join(s.inbox_dir, d["id"], "content.md")
    if os.path.exists(inbox_preview):
        with open(inbox_preview, encoding="utf-8") as f:
            preview = f.read(2000)
    # Empty suggestion ({}) means "no suggestion" (manual/failed LLM); expose
    # it as null so the typed boundary never expands it into default values
    # (which the UI would misread as a real "other" proposal).
    suggestion = d.get("suggestion") or None
    return {
        "id": d["id"], "batch_id": d["batch_id"],
        "original_name": d["original_name"], "mime": d["mime"],
        "size": d["size"], "created_at": d["created_at"],
        "status": d["status"], "extraction_status": d.get("extraction_status", ""),
        "warnings": d.get("warnings", []), "engine": d.get("engine", ""),
        "llm_provider": d.get("llm_provider", ""), "llm_model": d.get("llm_model", ""),
        "llm_mode": s.llm_mode,
        "suggestion": suggestion,
        "approved_category": d.get("approved_category", ""),
        "title": d.get("title", ""), "summary": d.get("summary", ""),
        "last_error": d.get("last_error", ""),
        "preview": preview,
    }


@app.get("/healthz", response_model=HealthResponse)
def healthz():
    s = S()
    worker_alive, worker_age = False, None
    try:
        age = time.time() - float(open(s.heartbeat_path).read().strip())
        worker_alive, worker_age = age < 30, round(age, 1)
    except (OSError, ValueError):
        pass
    return {"ok": True, "worker_alive": worker_alive,
            "worker_heartbeat_age_s": worker_age, "llm_mode": s.llm_mode}


@app.get("/api/categories", response_model=CategoriesResponse)
def categories():
    s = S()
    return {"categories": s.categories(), "llm_mode": s.llm_mode}


@app.post("/api/documents", status_code=202, response_model=UploadResponse)
async def upload(files: list[UploadFile] = File(...)):  # noqa: B008 - canonical FastAPI pattern
    s = S()
    if len(files) > s.max_batch_files:
        raise HTTPException(400, f"слишком много файлов (максимум {s.max_batch_files})")
    max_bytes = s.max_upload_mb * 1024 * 1024
    batch_id = dbmod.new_id()
    accepted, errors = [], []
    conn = get_conn(s)
    for uf in files:
        fname = os.path.basename(uf.filename or "unnamed")
        ext = os.path.splitext(fname)[1].lower()
        if ext not in ALLOWED_EXTS:
            errors.append({"filename": fname,
                           "error": f"формат {ext or 'без расширения'} не поддерживается"})
            continue
        data = await uf.read()
        if not data:
            errors.append({"filename": fname, "error": "пустой файл"})
            continue
        if len(data) > max_bytes:
            errors.append({"filename": fname,
                           "error": f"больше лимита {s.max_upload_mb} МБ"})
            continue
        doc_id = dbmod.new_id()
        inbox = os.path.join(s.inbox_dir, doc_id)
        os.makedirs(inbox, exist_ok=True)
        tmp = os.path.join(inbox, "upload.tmp")
        with open(tmp, "wb") as f:
            f.write(data)
        if not check_signature(tmp, ext):
            os.remove(tmp)
            errors.append({"filename": fname,
                           "error": "сигнатура файла не соответствует расширению"})
            continue
        sha = hashlib.sha256(data).hexdigest()
        dup = conn.execute(
            "SELECT id FROM documents WHERE sha256=? AND status != 'failed' LIMIT 1",
            (sha,)).fetchone()
        if dup:
            errors.append({"filename": fname,
                           "error": f"дубликат уже загруженного документа (id {dup['id'][:8]}…)"})
            os.remove(tmp)
            continue
        os.rename(tmp, os.path.join(inbox, f"original{ext}"))
        with dbmod.tx(conn):
            conn.execute(
                "INSERT INTO documents (id, batch_id, original_name, mime, sha256, size,"
                " created_at, updated_at, status) VALUES (?,?,?,?,?,?,?,?,?)",
                (doc_id, batch_id, fname,
                 uf.content_type or "application/octet-stream",
                 sha, len(data), dbmod.now(), dbmod.now(), "queued"))
        log.info("uploaded doc=%s name=%s size=%d", doc_id, fname, len(data))
        accepted.append({"id": doc_id, "status": "queued"})
    return {"accepted": accepted, "errors": errors}


@app.get("/api/documents", response_model=DocumentsListResponse)
def list_documents(status: str = "", search: str = "", category: str = ""):
    s = S()
    conn = get_conn(s)
    q = "SELECT * FROM documents WHERE 1=1"
    args: list = []
    if status:
        q += " AND status=?"
        args.append(status)
    if category:
        q += " AND approved_category=?"
        args.append(category)
    q += " ORDER BY created_at DESC"
    docs = [dbmod.row_to_dict(r) for r in conn.execute(q, args).fetchall()]
    if search:
        s_ = search.lower()
        docs = [d for d in docs
                if s_ in (d.get("title") or "").lower()
                or s_ in (d.get("original_name") or "").lower()
                or s_ in (d.get("summary") or "").lower()
                or s_ in " ".join((d.get("suggestion") or {}).get("keywords") or []).lower()]
    return {"documents": [public_doc(d, s) for d in docs]}


@app.get("/api/documents/{doc_id}", response_model=DocumentPublic)
def get_document(doc_id: str):
    s = S()
    conn = get_conn(s)
    row = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "документ не найден")
    return public_doc(dbmod.row_to_dict(row), s)


@app.post("/api/documents/{doc_id}/approve", response_model=DocumentPublic)
def approve(doc_id: str, req: ApproveRequest):
    s = S()
    conn = get_conn(s)
    row = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "документ не найден")
    try:
        allowed = [c["id"] for c in s.categories()]
        updated = archive_document(conn, s, dbmod.row_to_dict(row),
                                   req.category_id, req.title, req.summary, allowed)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e)) from e
    return public_doc(updated, s)


@app.post("/api/documents/{doc_id}/retry", response_model=RetryResponse)
def retry(doc_id: str):
    s = S()
    conn = get_conn(s)
    row = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "документ не найден")
    d = dbmod.row_to_dict(row)
    if d["status"] not in ("failed", "awaiting_review"):
        raise HTTPException(400, f"retry доступен из failed/awaiting_review, а не {d['status']}")
    dbmod.set_fields(conn, doc_id, status="queued", last_error="")
    return {"id": doc_id, "status": "queued"}


PDF_TABLE_LOCK = Lock()
FILE_KINDS = {"original", "content", "extraction", "metadata"}


def document_file_path(doc_id: str, kind: str):
    s = S()
    if kind not in FILE_KINDS:
        raise HTTPException(400, "kind: original|content|extraction|metadata")
    conn = get_conn(s)
    row = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "документ не найден")
    d = dbmod.row_to_dict(row)
    names = {"original": f"original{os.path.splitext(d['original_name'])[1].lower()}",
             "content": "content.md", "extraction": "extraction.json",
             "metadata": "metadata.json"}
    if d["status"] == "archived":
        base = safe_join(s.archive_dir, d["approved_category"], d["id"])
        if kind == "original":
            cands = [n for n in os.listdir(base) if n.startswith("original.")]
            if not cands:
                raise HTTPException(404, "файл архива отсутствует")
            path = os.path.join(base, cands[0])
        else:
            path = os.path.join(base, names[kind])
    else:
        path = safe_join(s.inbox_dir, d["id"], names[kind])
    if not os.path.exists(path):
        raise HTTPException(404, "файл ещё не готов")
    return path


@app.get("/api/documents/{doc_id}/files/{kind}")
def download_file(doc_id: str, kind: str):
    return FileResponse(document_file_path(doc_id, kind))


@app.get("/api/documents/{doc_id}/tables")
def pdf_page_tables(doc_id: str, page: int = Query(ge=1)):
    path = document_file_path(doc_id, "original")
    if not path.lower().endswith(".pdf"):
        raise HTTPException(415, "Извлечение таблиц доступно для PDF")
    if not PDF_TABLE_LOCK.acquire(blocking=False):
        raise HTTPException(429, "Другая страница уже обрабатывается. Повторите позже.")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "app.pdf_tables", path, str(page)],
            cwd=os.path.dirname(os.path.dirname(STATIC_DIR)),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25, check=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "Не удалось извлечь таблицы за 25 секунд") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise HTTPException(422, "Не удалось извлечь таблицы из этой страницы") from exc
    finally:
        PDF_TABLE_LOCK.release()
    payload = json.loads(result.stdout)
    if page > payload["page_count"]:
        raise HTTPException(422, f"В PDF только {payload['page_count']} стр.")
    return {"page": page, **payload}


@app.get("/api/index.md", response_class=PlainTextResponse)
def api_index_md():
    p = os.path.join(S().archive_dir, "INDEX.md")
    if not os.path.exists(p):
        return "# Каталог архива\n\n_Архив пуст._\n"
    return open(p, encoding="utf-8").read()


@app.get("/api/index.json", response_model=list[IndexEntry])
def api_index_json():
    p = os.path.join(S().archive_dir, "index.json")
    if not os.path.exists(p):
        return []
    return json.load(open(p, encoding="utf-8"))


@app.get("/api/agents.md", response_class=PlainTextResponse)
def api_agents_md():
    p = os.path.join(S().archive_dir, "AGENTS.md")
    if os.path.exists(p):
        return open(p, encoding="utf-8").read()
    return ARCHIVE_AGENTS_MD


@app.get("/api/rebuild-index", response_model=RebuildIndexResponse)
def rebuild_index():
    s = S()
    regenerate_index(get_conn(s), s)
    return {"ok": True}


if os.path.isdir(STATIC_DIR):
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
