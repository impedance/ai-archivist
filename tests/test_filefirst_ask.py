"""File-first checkpoint 2: thin grounded Q&A over shared retrieval (Issue #8).

Black-box via the real FastAPI app + real worker code. No network, no Docker.
LLM is never called here: the env fixture runs in stub/manual mode, so /api/ask
must answer 503 with verified retrieval evidence and no generated text.
"""
import io


def make_docx_bytes(title="Договор поставки № 42", body="Поставка насосов НМ-100, цена 12000 рублей."):
    from docx import Document
    doc = Document()
    doc.add_heading(title, level=1)
    doc.add_paragraph(body)
    buf = io.BytesIO()
    doc.save(buf)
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
                   title="Договор №42", summary="Поставка насосов"):
    c = env["client"]
    doc_id = c.post("/api/documents",
                    files={"files": (name, payload)}).json()["accepted"][0]["id"]
    process_all(env)
    r = c.post(f"/api/documents/{doc_id}/approve",
               json={"category_id": category, "title": title, "summary": summary})
    assert r.status_code == 200, r.text
    return doc_id


def test_ask_unavailable_without_key_but_evidence_verified(env):
    c = env["client"]
    doc_id = upload_approve(env, "d42.docx", make_docx_bytes())
    r = c.get("/api/ask?q=насос НМ-100")
    assert r.status_code == 503, r.text  # no authorized LLM in test env
    body = r.json()["detail"]
    assert "evidence" in body and body["evidence"], "evidence must be present even at 503"
    ev = next(e for e in body["evidence"] if e["doc_id"] == doc_id)
    assert ev["verified"] is True
    content = c.get(f"/api/documents/{doc_id}/files/content").text
    assert ev["quote"] in content, "ask quote must be a verbatim slice of content.md"
    assert ev["read"].endswith("/read") and ev["document"].endswith("document.md")
    assert "answer" not in body, "no generated answer without an authorized LLM"


def test_ask_hides_unapproved_and_respects_category(env):
    c = env["client"]
    payload = make_docx_bytes("Секретный протокол", "Совершенно секретные насосы.")
    doc_id = c.post("/api/documents",
                    files={"files": ("secret.docx", payload)}).json()["accepted"][0]["id"]
    process_all(env)
    body = c.get("/api/ask?q=секретные насосы").json()["detail"]
    assert all(e["doc_id"] != doc_id for e in body.get("evidence", []))
    c.post(f"/api/documents/{doc_id}/approve",
           json={"category_id": "other", "title": "Протокол", "summary": ""})
    ask_ok = c.get("/api/ask?q=секретные насосы").json()["detail"]
    assert any(e["doc_id"] == doc_id for e in ask_ok["evidence"])
    assert c.get("/api/ask?q=секретные насосы&category=finance").json()["detail"]["evidence"] == []


def test_ask_rejects_empty_and_neutralizes_injection(env):
    c = env["client"]
    upload_approve(env, "d43.docx", make_docx_bytes())
    assert c.get("/api/ask?q=").status_code == 400
    for evil in ("../../etc/passwd", "<script>alert(1)</script>"):
        r = c.get(f"/api/ask?q={evil}")
        assert r.status_code in (200, 503), evil
        body = r.json()
        ev = body.get("evidence", body.get("detail", {}).get("evidence", []))
        for e in ev:
            assert ".." not in e["document"] and ".." not in e["read"]
    # too-short tokens only -> honest 400, same as /api/search
    assert c.get("/api/ask?q=x").status_code == 400
    neg = c.get("/api/ask?q=такого слова нет в архиве").json()["detail"]
    assert neg["evidence"] == []


def test_ask_and_search_share_retrieval(env):
    c = env["client"]
    doc_id = upload_approve(env, "d44.docx", make_docx_bytes())
    top_search = c.get("/api/search?q=цена 12000").json()["results"][0]["id"]
    ev_ids = [e["doc_id"] for e in c.get("/api/ask?q=цена 12000").json()["detail"]["evidence"]]
    assert top_search == doc_id and ev_ids and ev_ids[0] == doc_id


def test_ui_has_thin_ask_form_over_same_endpoints():
    html = open("backend/app/static/index.html", encoding="utf-8").read()
    assert "/api/ask" in html and "/api/search" in html
    assert "askq" in html and "evidenceHtml" in html
