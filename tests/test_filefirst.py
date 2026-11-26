"""File-first checkpoint 1: passport, index, search/read (Issue #8).

Black-box via the real FastAPI app + real worker code. No network, no Docker.
"""
import hashlib
import io
import json
import os


def make_docx_bytes(title="Договор поставки № 7", body="Поставка насосов НМ-100."):
    from docx import Document
    doc = Document()
    doc.add_heading(title, level=1)
    doc.add_paragraph(body)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def make_xlsx_bytes():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Спецификация"
    ws.append(["Позиция", "Кол-во"])
    ws.append(["Насос НМ-100", 2])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def process_all(env):
    from app import db as dbmod
    conn = dbmod.connect(env["settings"].db_path)
    while True:
        job = dbmod.claim_next_job(conn)
        if job is None:
            break
        env["worker"].process_one(conn, env["settings"], job)


def upload_approve(env, name, payload, category="contracts",
                   title="Договор №7", summary="Поставка насосов"):
    c = env["client"]
    doc_id = c.post("/api/documents",
                    files={"files": (name, payload)}).json()["accepted"][0]["id"]
    process_all(env)
    r = c.post(f"/api/documents/{doc_id}/approve",
               json={"category_id": category, "title": title, "summary": summary})
    assert r.status_code == 200, r.text
    return doc_id


def test_passport_written_and_index_links_it(env):
    c, s = env["client"], env["settings"]
    doc_id = upload_approve(env, "dogovor.docx", make_docx_bytes())
    for kind in ("document", "content", "extraction", "metadata", "original"):
        assert c.get(f"/api/documents/{doc_id}/files/{kind}").status_code == 200, kind
    passport = c.get(f"/api/documents/{doc_id}/files/document").text
    assert passport.startswith("---")
    assert "doc_id:" in passport and doc_id in passport
    assert "original_sha256" in passport
    assert "coverage_warnings" in passport
    assert "verified_by" in passport
    idx = c.get("/api/index.json").json()
    entry = next(e for e in idx if e["id"] == doc_id)
    assert entry["document"].endswith("document.md")
    assert "engine" in entry and "extraction_status" in entry
    md = c.get("/api/index.md").text
    assert "document.md" in md and doc_id in md
    # original bytes untouched: sha in passport matches uploaded payload
    sha = hashlib.sha256(make_docx_bytes()).hexdigest()
    meta = c.get(f"/api/documents/{doc_id}/files/metadata").json()
    assert meta["sha256"] == sha
    assert sha in passport


def test_unapproved_invisible_in_search_and_read(env):
    c = env["client"]
    payload = make_docx_bytes("Секретный протокол", "Совершенно секретные данные.")
    doc_id = c.post("/api/documents",
                    files={"files": ("secret.docx", payload)}).json()["accepted"][0]["id"]
    process_all(env)
    assert c.get("/api/search?q=секрет").json()["count"] == 0
    assert c.get(f"/api/documents/{doc_id}/read").status_code == 404
    # approve -> immediately searchable, no restart/reindex call
    c.post(f"/api/documents/{doc_id}/approve",
           json={"category_id": "other", "title": "Протокол", "summary": ""})
    res = c.get("/api/search?q=секрет").json()
    assert res["count"] == 1 and res["results"][0]["id"] == doc_id
    assert res["results"][0]["document"].endswith("document.md")


def test_read_section_and_bounds(env):
    c = env["client"]
    doc_id = upload_approve(env, "d2.docx", make_docx_bytes())
    r = c.get(f"/api/documents/{doc_id}/read?section=Договор").json()
    assert "Договор" in r["text"] and r["locator"].startswith("section")
    xlsx_id = upload_approve(env, "spec.xlsx", make_xlsx_bytes(),
                             category="projects", title="Спецификация",
                             summary="Насосы")
    r = c.get(f"/api/documents/{xlsx_id}/read?sheet=Спецификация").json()
    assert "НМ-100" in r["text"]
    assert c.get(f"/api/documents/{xlsx_id}/read?sheet=НетТакого").status_code == 404
    assert c.get(f"/api/documents/{xlsx_id}/read?page=1").status_code == 400
    assert c.get(f"/api/documents/{doc_id}/read?page=99").status_code in (400, 404)
    assert c.get(f"/api/documents/{doc_id}/read?page=1&sheet=x").status_code == 400
    assert c.get("/api/documents/..%2F..%2Fx/read").status_code == 404


def test_search_normalizes_and_links(env):
    c = env["client"]
    doc_id = upload_approve(env, "d3.docx", make_docx_bytes())
    # case must not matter (substring, no stemming: НАСОС ⊂ НАСОСОВ)
    res = c.get("/api/search?q=НАСОС").json()
    assert any(r["id"] == doc_id for r in res["results"])
    r0 = next(r for r in res["results"] if r["id"] == doc_id)
    assert "content" in r0["matched_in"] or "summary" in r0["matched_in"]
    assert r0["read"].endswith("/read") and r0["original"]
    # category filter
    assert c.get("/api/search?q=насос&category=finance").json()["count"] == 0
    assert c.get("/api/search?q=").status_code == 400
    # ё/е equivalence: content has "Расчёт", query with "РАСЧЕТ"
    yo_id = upload_approve(env, "yo.docx",
                           make_docx_bytes("Смета", "Расчёт суммы по смете."),
                           category="finance", title="Смета", summary="Сумма")
    yo = c.get("/api/search?q=РАСЧЕТ").json()
    assert any(r["id"] == yo_id for r in yo["results"])


def test_agents_guide_describes_passport_and_search(env):
    agents = env["client"].get("/api/agents.md").text
    assert "document.md" in agents
    assert "/api/search" in agents
    assert "/api/documents/{id}/read" in agents
    assert "/api/ask" in agents


def test_reindex_backfills_passport_for_old_archives(env):
    c, s = env["client"], env["settings"]
    doc_id = upload_approve(env, "old.docx", make_docx_bytes())
    base = os.path.join(s.archive_dir, "contracts", doc_id)
    os.remove(os.path.join(base, "document.md"))
    assert c.get("/api/rebuild-index").json() == {"ok": True}
    assert os.path.exists(os.path.join(base, "document.md"))
    assert c.get(f"/api/documents/{doc_id}/files/document").status_code == 200
