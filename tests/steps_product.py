"""Step definitions for the executable product specs (tests/features/).

Each step maps to an explicitly approved requirement (RFC-001 §9, AC IDs in
the feature files). Steps drive the public HTTP API only — the same code
paths as the Docker container (worker.process_one via tests/support).
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pytest_bdd import given, parsers, then, when
from support import make_docx_bytes, process_all, upload


@pytest.fixture()
def ctx():
    return {}


# ---------------------------------------------------------------- upload ----
@given("загружен DOCX-документ с текстом про поставку оборудования")
def uploaded_docx(env, ctx):
    r = upload(env["client"], "dogovor.docx", make_docx_bytes())
    assert r.status_code == 202, r.text
    ctx["doc_id"] = r.json()["accepted"][0]["id"]


@given("загружен годный DOCX-документ")
def uploaded_good(env, ctx):
    r = upload(env["client"], "good.docx", make_docx_bytes())
    assert r.status_code == 202, r.text
    assert r.json()["accepted"]
    ctx["good_id"] = r.json()["accepted"][0]["id"]


@given("загружен битый PDF-документ")
def uploaded_broken(env, ctx):
    r = upload(env["client"], "broken.pdf", b"%PDF-1.4 garbage not a pdf")
    assert r.status_code == 202, r.text
    assert r.json()["accepted"], "битый PDF принимается, но должен упасть в failed"
    ctx["bad_id"] = r.json()["accepted"][0]["id"]


@given("отклонён запрещённый EXE-файл на загрузке")
def rejected_exe(env, ctx):
    r = upload(env["client"], "run.exe", b"MZ binary")
    assert r.json()["errors"], "запрещённый формат отклоняется на загрузке"


@given("дважды загружены одинаковые байты документа")
def uploaded_twice(env, ctx):
    payload = make_docx_bytes()
    first = upload(env["client"], "a.docx", payload).json()
    dup = upload(env["client"], "a-copy.docx", payload).json()
    assert first["accepted"]
    assert not dup["accepted"] and dup["errors"], "дубликат должен отклоняться"
    ctx["doc_id"] = first["accepted"][0]["id"]


@given("в архиве подтверждённый документ с фактом \"Насос НМ-100\"")
def archived_pump(env, ctx):
    import io

    from docx import Document
    doc = Document()
    doc.add_paragraph("Насос НМ-100 в количестве 2 штук.")
    buf = io.BytesIO()
    doc.save(buf)
    r = upload(env["client"], "pump.docx", buf.getvalue())
    assert r.status_code == 202, r.text
    ctx["doc_id"] = r.json()["accepted"][0]["id"]
    process_all(env)
    approved = env["client"].post(
        f"/api/documents/{ctx['doc_id']}/approve",
        json={"category_id": "projects", "title": "Насос", "summary": ""})
    assert approved.status_code == 200, approved.text


# ----------------------------------------------------------------- fake LLM --
class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        ln = int(self.headers.get("Content-Length", 0))
        self.rfile.read(ln)
        if self.server.mode == "ok":  # type: ignore[attr-defined]
            self._send(200, {
                "model": "mock-free",
                "choices": [{"message": {"content": json.dumps({
                    "title": "Договор поставки",
                    "document_type": "договор",
                    "summary": "Поставка оборудования.",
                    "category_id": "contracts",
                    "keywords": ["поставка"],
                    "evidence_excerpt": "поставка оборудования",
                    "needs_review": False,
                })}}],
            })
        elif self.server.mode == "ratelimit":  # type: ignore[attr-defined]
            self._send(429, {"error": "rate limited"})
        else:
            body = b"not json {{{"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


@pytest.fixture()
def fake_llm():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    srv.mode = "ok"  # type: ignore[attr-defined]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


@given(parsers.parse('разрешён внешний LLM через локальный сервер в режиме "{mode}"'))
def llm_allowed(env, fake_llm, monkeypatch, mode):
    from app.config import Settings
    fake_llm.mode = mode  # type: ignore[attr-defined]
    monkeypatch.setenv("LLM_MODE", "api")
    monkeypatch.setenv("ALLOW_EXTERNAL_LLM", "true")
    monkeypatch.setenv("LLM_API_KEY", "mock-key")
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{fake_llm.server_port}")
    monkeypatch.setenv("LLM_MODEL", "mock-free")
    env["settings"] = Settings()


# ------------------------------------------------------------------- process --
@given("worker обработал очередь")
@when("worker обработал очередь")
def worker_drained(env):
    process_all(env)


# ------------------------------------------------------------------- approve --
@when(parsers.parse('пользователь подтверждает документ в папку "{category}"'))
@when(parsers.parse('пользователь подтверждает документ в папку "{category}" повторно'))
def approve_doc(env, ctx, category):
    doc_id = ctx.get("doc_id") or ctx.get("good_id")
    r = env["client"].post(f"/api/documents/{doc_id}/approve",
                           json={"category_id": category, "title": "T", "summary": "S"})
    ctx["approve_status"] = r.status_code
    ctx["approve_body"] = r.text


@when("внешний агент идёт по пути AGENTS.md к index.json")
def agent_walks_catalog(env, ctx):
    agents = env["client"].get("/api/agents.md").text
    assert "index.json" in agents and "content.md" in agents
    index = env["client"].get("/api/index.json").json()
    ctx["index"] = index


# --------------------------------------------------------------------- then --
@then(parsers.parse('документ заархивирован ровно в папку "{category}"'))
def doc_archived_in(env, ctx, category):
    doc_id = ctx.get("doc_id") or ctx.get("good_id")
    detail = env["client"].get(f"/api/documents/{doc_id}").json()
    assert detail["status"] == "archived", detail
    assert detail["approved_category"] == category, detail
    index = {e["id"]: e for e in env["client"].get("/api/index.json").json()}
    assert index[doc_id]["category"] == category


@then("оригинал, слепок, структура и метаданные скачиваются")
def four_artifacts(env, ctx):
    for kind in ("original", "content", "extraction", "metadata"):
        r = env["client"].get(f"/api/documents/{ctx['doc_id']}/files/{kind}")
        assert r.status_code == 200, kind


@then("запись каталога ссылается на артефакты в выбранной папке")
def index_links_valid(env, ctx):
    index = {e["id"]: e for e in env["client"].get("/api/index.json").json()}
    entry = index[ctx["doc_id"]]
    assert entry["content"].startswith("finance/")
    md = env["client"].get("/api/index.md").text
    assert md.count(ctx["doc_id"]) >= 1


@then("каталог не содержит документ")
def index_absent(env, ctx):
    doc_id = ctx.get("doc_id") or ctx.get("good_id")
    index = env["client"].get("/api/index.json").json()
    assert all(e["id"] != doc_id for e in index)


@then("каталог содержит документ ровно один раз")
def index_single(env, ctx):
    doc_id = ctx["doc_id"]
    index = env["client"].get("/api/index.json").json()
    assert sum(1 for e in index if e["id"] == doc_id) == 1


@then("годный документ ожидает подтверждения")
def good_awaiting(env, ctx):
    docs = {d["id"]: d["status"]
            for d in env["client"].get("/api/documents").json()["documents"]}
    assert docs[ctx["good_id"]] == "awaiting_review"


@then("битый документ завершён с понятной причиной")
def bad_failed(env, ctx):
    detail = env["client"].get(f"/api/documents/{ctx['bad_id']}").json()
    assert detail["status"] == "failed", detail
    assert detail["last_error"], "у failed должна быть понятная причина"


@then("повтор битого документа остаётся неуспешным")
def bad_retry_stays_failed(env, ctx):
    env["client"].post(f"/api/documents/{ctx['bad_id']}/retry")
    process_all(env)
    detail = env["client"].get(f"/api/documents/{ctx['bad_id']}").json()
    assert detail["status"] == "failed", detail


@then("подтверждение отклоняется")
def approve_rejected(env, ctx):
    assert ctx["approve_status"] == 400, ctx["approve_body"]


@then("чтение файла по обходному пути невозможно")
def traversal_blocked(env, ctx):
    r = env["client"].get("/api/documents/..%2F..%2Fetc%2Fpasswd/files/content")
    assert r.status_code in (400, 404), r.status_code


@then("агент находит документ в каталоге")
def agent_finds_doc(env, ctx):
    assert len(ctx["index"]) == 1
    assert ctx["index"][0]["id"] == ctx["doc_id"]


@then("контрольный факт извлекается из content.md")
def agent_extracts_fact(env, ctx):
    content = env["client"].get(f"/api/documents/{ctx['doc_id']}/files/content").text
    assert "Насос НМ-100" in content, "контрольный факт извлечён из content.md"


@then("оригинал доступен под сохранённым именем")
def agent_original_name(env, ctx):
    meta = env["client"].get(f"/api/documents/{ctx['doc_id']}/files/metadata").json()
    assert meta["original_name"] == "pump.docx"


@then("документ ожидает подтверждения без ошибки")
def awaiting_no_error(env, ctx):
    detail = env["client"].get(f"/api/documents/{ctx['doc_id']}").json()
    assert detail["status"] == "awaiting_review", detail
    assert not detail["last_error"], detail
    assert detail["llm_model"] == "mock-free", detail


@then(parsers.parse('предложение содержит категорию "{category}"'))
def suggestion_category(env, ctx, category):
    detail = env["client"].get(f"/api/documents/{ctx['doc_id']}").json()
    assert detail["suggestion"]["category_id"] == category, detail


@then("цитата дословно присутствует в извлечённом тексте")
def verbatim_evidence(env, ctx):
    detail = env["client"].get(f"/api/documents/{ctx['doc_id']}").json()
    excerpt = detail["suggestion"]["evidence_excerpt"]
    assert excerpt == "поставка оборудования", detail
    assert excerpt in detail["preview"], "цитата обязана быть из извлечённого текста"


@then("документ ожидает подтверждения без предложения")
def awaiting_no_suggestion(env, ctx):
    detail = env["client"].get(f"/api/documents/{ctx['doc_id']}").json()
    assert detail["status"] == "awaiting_review", detail
    assert not detail["suggestion"], detail


@then(parsers.parse('причина содержит "{marker}"'))
def failure_reason(env, ctx, marker):
    detail = env["client"].get(f"/api/documents/{ctx['doc_id']}").json()
    assert marker in detail["last_error"], detail


@then("предупреждение предлагает заполнить вручную")
def manual_warning(env, ctx):
    detail = env["client"].get(f"/api/documents/{ctx['doc_id']}").json()
    assert any("заполните вручную" in w for w in detail["warnings"]), detail
