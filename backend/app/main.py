"""FastAPI: upload / review / archive + static frontend, single origin."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

import re as _re

from . import db as dbmod
from .archive import ARCHIVE_AGENTS_MD, archive_document, regenerate_index, safe_join
from .config import Settings
from .extractor import ALLOWED_EXTS, check_signature
from .models import ApproveRequest, UploadResponse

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
    return {
        "id": d["id"], "batch_id": d["batch_id"],
        "original_name": d["original_name"], "mime": d["mime"],
        "size": d["size"], "created_at": d["created_at"],
        "status": d["status"], "extraction_status": d.get("extraction_status", ""),
        "warnings": d.get("warnings", []), "engine": d.get("engine", ""),
        "llm_provider": d.get("llm_provider", ""), "llm_model": d.get("llm_model", ""),
        "llm_mode": s.llm_mode,
        "suggestion": d.get("suggestion"),
        "approved_category": d.get("approved_category", ""),
        "title": d.get("title", ""), "summary": d.get("summary", ""),
        "last_error": d.get("last_error", ""),
        "preview": preview,
    }


@app.get("/healthz")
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


@app.get("/api/categories")
def categories():
    s = S()
    return {"categories": s.categories(), "llm_mode": s.llm_mode}


@app.post("/api/documents", status_code=202, response_model=UploadResponse)
async def upload(files: list[UploadFile] = File(...)):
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


@app.get("/api/documents")
def list_documents(status: str = "", search: str = "", category: str = ""):
    s = S()
    conn = get_conn(s)
    q = "SELECT * FROM documents WHERE 1=1"
    args: list = []
    if status:
        q += " AND status=?"; args.append(status)
    if category:
        q += " AND approved_category=?"; args.append(category)
    q += " ORDER BY created_at DESC"
    docs = [dbmod.row_to_dict(r) for r in conn.execute(q, args).fetchall()]
    if search:
        s_ = search.lower()
        docs = [d for d in docs
                if s_ in (d.get("title") or "").lower()
                or s_ in (d.get("original_name") or "").lower()
                or s_ in (d.get("summary") or "").lower()
                or s_ in " ".join(((d.get("suggestion") or {}).get("keywords") or [])).lower()]
    return {"documents": [public_doc(d, s) for d in docs]}


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: str):
    s = S()
    conn = get_conn(s)
    row = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "документ не найден")
    return public_doc(dbmod.row_to_dict(row), s)


@app.post("/api/documents/{doc_id}/approve")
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


@app.post("/api/documents/{doc_id}/retry")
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


FILE_KINDS = {"original", "content", "extraction", "metadata", "document"}


@app.get("/api/documents/{doc_id}/files/{kind}")
def download_file(doc_id: str, kind: str):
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
             "metadata": "metadata.json", "document": "document.md"}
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
    return FileResponse(path)


@app.get("/api/index.md", response_class=PlainTextResponse)
def api_index_md():
    p = os.path.join(S().archive_dir, "INDEX.md")
    if not os.path.exists(p):
        return "# Каталог архива\n\n_Архив пуст._\n"
    return open(p, encoding="utf-8").read()


@app.get("/api/index.json")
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


_NORM_RE = _re.compile(r"[^a-zа-яё0-9]+")

SEARCH_CONTENT_PER_DOC_CHARS = 200_000
SEARCH_SNIPPET_CHARS = 300
READ_MAX_CHARS = 20_000
READ_DEFAULT_CHARS = 4_000


def _norm(text: str) -> str:
    return _NORM_RE.sub(" ", (text or "").lower().replace("ё", "е")).strip()


def _tokens(query: str) -> list[str]:
    return [t for t in _norm(query).split() if len(t) >= 2][:12]


def _snippet(text: str, token: str, radius: int = 150) -> str:
    low = _norm(text)
    pos = low.find(token)
    if pos < 0:
        return text[:SEARCH_SNIPPET_CHARS]
    # map back approximately: normalized text is shorter; fall back to head
    # slice when positions diverge, keeping the snippet bounded and safe.
    start = max(0, pos - radius)
    frag = text[start:start + SEARCH_SNIPPET_CHARS]
    return ("…" if start > 0 else "") + frag


@app.get("/api/search")
def search(q: str = Query("", max_length=200), category: str = "",
           limit: int = Query(20, ge=1, le=50)):
    """Lexical search over APPROVED documents only. No embeddings, no writes.

    Compares normalized tokens against title/summary/keywords/type plus a
    bounded prefix of content.md. Returns top matches with reasons and links.
    """
    s = S()
    toks = _tokens(q)
    if not toks:
        raise HTTPException(400, "запрос пуст")
    conn = get_conn(s)
    rows = conn.execute(
        "SELECT * FROM documents WHERE status='archived' ORDER BY title ASC"
    ).fetchall()
    scored = []
    for r in rows:
        d = dbmod.row_to_dict(r)
        if category and d.get("approved_category") != category:
            continue
        sug = d.get("suggestion") or {}
        hay = {
            "title": _norm(d.get("title", "")),
            "summary": _norm(d.get("summary", "")),
            "keywords": _norm(" ".join(sug.get("keywords", []) or [])),
            "document_type": _norm(sug.get("document_type", "")),
        }
        score, matched_in = 0, []
        for field, weight in (("title", 3), ("keywords", 2),
                              ("summary", 2), ("document_type", 1)):
            hits = sum(1 for t in toks if t in hay[field])
            if hits:
                score += weight * hits
                matched_in.append(field)
        content_hit = ""
        if score or True:  # content may rescue weak metadata matches
            try:
                base = safe_join(s.archive_dir, d["approved_category"], d["id"])
                cpath = os.path.join(base, "content.md")
                if os.path.exists(cpath) and os.path.getsize(cpath) > 0:
                    with open(cpath, encoding="utf-8") as f:
                        text = f.read(SEARCH_CONTENT_PER_DOC_CHARS)
                    low = _norm(text)
                    chits = sum(1 for t in toks if t in low)
                    if chits:
                        score += chits
                        matched_in.append("content")
                        first = next(t for t in toks if t in low)
                        content_hit = _snippet(text, first)
            except (OSError, ValueError):
                pass
        if score > 0:
            scored.append((score, d, matched_in, content_hit))
    scored.sort(key=lambda x: (-x[0], x[1].get("title", "")))
    out = []
    for score, d, matched_in, snippet in scored[:limit]:
        rel = f"{d['approved_category']}/{d['id']}"
        out.append({
            "id": d["id"], "title": d["title"], "score": score,
            "matched_in": matched_in, "snippet": snippet[:SEARCH_SNIPPET_CHARS + 1],
            "document_type": (d.get("suggestion") or {}).get("document_type", ""),
            "category": d["approved_category"],
            "document": f"{rel}/document.md", "content": f"{rel}/content.md",
            "original": d["rel_original"],
            "read": f"/api/documents/{d['id']}/read",
        })
    return {"query": q, "count": len(out), "results": out}


@app.get("/api/documents/{doc_id}/read")
def read_fragment(doc_id: str, page: int = Query(0, ge=0, le=10000),
                  sheet: str = Query("", max_length=120),
                  section: str = Query("", max_length=120),
                  max_chars: int = Query(READ_DEFAULT_CHARS, ge=100,
                                        le=READ_MAX_CHARS)):
    """Bounded read of an APPROVED document's content.md by locator.

    page: 1-based PDF page (markers `<!-- page N -->`); sheet: XLSX sheet
    name; section: DOCX heading substring. Exactly one locator at a time.
    Unapproved documents are not served here.
    """
    s = S()
    locators = [bool(page), bool(sheet), bool(section)]
    if sum(locators) > 1:
        raise HTTPException(400, "укажите только один локатор: page, sheet или section")
    conn = get_conn(s)
    row = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "документ не найден")
    d = dbmod.row_to_dict(row)
    if d["status"] != "archived":
        raise HTTPException(404, "документ ещё не подтверждён")
    try:
        base = safe_join(s.archive_dir, d["approved_category"], d["id"])
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    try:
        text = open(os.path.join(base, "content.md"), encoding="utf-8").read()
        extraction = json.load(open(os.path.join(base, "extraction.json"),
                                    encoding="utf-8"))
    except OSError:
        raise HTTPException(404, "содержимое архива отсутствует")
    data = (extraction or {}).get("data") or {}
    locator, frag = "head", text[:max_chars]
    if page:
        markers = [(m.start(), int(m.group(1)))
                   for m in _re.finditer(r"<!--\s*page\s+(\d+)", text)]
        total = data.get("pages") or (markers[-1][1] if markers else 0)
        if not markers:
            raise HTTPException(400, "в документе нет постраничной разметки")
        if page < 1 or (total and page > total):
            raise HTTPException(404, f"страницы {page} нет (всего: {total})")
        starts = [pos for pos, n in markers if n == page]
        if not starts:
            raise HTTPException(404, f"страница {page} не извлечена")
        start = starts[0]
        following = [pos for pos, n in markers if n > page]
        end = min(following) if following else len(text)
        locator = f"page {page}"
        frag = text[start:end].strip()[:max_chars]
    elif sheet:
        sheets = data.get("sheets") or []
        match = next((x for x in sheets
                      if _norm(x) == _norm(sheet) or _norm(sheet) in _norm(x)), None)
        if match is None:
            raise HTTPException(404, f"лист '{sheet}' не найден")
        head = f"## Лист: {match}"
        idx = text.find(head)
        if idx < 0:  # fall back: sheet name mention
            idx = _norm(text).find(_norm(match))
            if idx < 0:
                raise HTTPException(404, f"лист '{match}' не извлечён")
        locator = f"sheet {match}"
        frag = text[idx:idx + max_chars]
    elif section:
        needle = _norm(section)
        lines = text.splitlines()
        hit = next((i for i, ln in enumerate(lines) if needle in _norm(ln)), None)
        if hit is None:
            raise HTTPException(404, "раздел не найден")
        locator = f"section ~{lines[hit].strip()[:80]}"
        frag = "\n".join(lines[hit:])[:max_chars]
    truncated = len(frag) >= max_chars or len(text) > len(frag)
    return {
        "id": doc_id, "locator": locator, "text": frag,
        "truncated": truncated, "total_chars": len(text),
        "extraction_status": (extraction or {}).get("status", ""),
        "coverage_warnings": d.get("warnings", []),
    }


@app.get("/api/rebuild-index")
def rebuild_index():
    s = S()
    regenerate_index(get_conn(s), s)
    return {"ok": True}


if os.path.isdir(STATIC_DIR):
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
