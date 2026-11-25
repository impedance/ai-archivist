"""Black-box product specs (Given-When-Then), linked to RFC acceptance criteria.

Runs against the real FastAPI app with a temp DATA_DIR; worker steps are
driven by calling worker.process_one directly (same code as the container).
LLM_MODE=stub marks demo suggestions; manual/API paths covered separately.
"""
import io


def make_docx_bytes() -> bytes:
    from docx import Document
    doc = Document()
    doc.add_heading("Договор поставки № 1", level=1)
    doc.add_paragraph("Предмет договора — поставка оборудования.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def upload(client, name, content, mime="application/octet-stream"):
    return client.post("/api/documents", files={"files": (name, content, mime)})


def process_all(env):
    """Drive the worker over all queued jobs (same function as container)."""
    from app import db as dbmod
    conn = dbmod.connect(env["settings"].db_path)
    while True:
        job = dbmod.claim_next_job(conn)
        if job is None:
            break
        env["worker"].process_one(conn, env["settings"], job)


def test_AC06_no_index_before_approve_single_after_idempotent(env):
    """AC06: до подтверждения записи в индексе нет; после — ровно одна; повтор не дублирует."""
    c = env["client"]
    r = upload(c, "dogovor.docx", make_docx_bytes())
    assert r.status_code == 202, r.text
    doc_id = r.json()["accepted"][0]["id"]
    process_all(env)

    idx = c.get("/api/index.json").json()
    assert all(e["id"] != doc_id for e in idx), "до подтверждения записи быть не должно"

    body = {"category_id": "contracts", "title": "Договор №1", "summary": "Поставка"}
    assert c.post(f"/api/documents/{doc_id}/approve", json=body).status_code == 200
    idx = c.get("/api/index.json").json()
    assert sum(1 for e in idx if e["id"] == doc_id) == 1

    assert c.post(f"/api/documents/{doc_id}/approve", json=body).status_code == 200
    idx = c.get("/api/index.json").json()
    assert sum(1 for e in idx if e["id"] == doc_id) == 1, "повтор не должен дублировать"

    fs = c.get(f"/api/documents/{doc_id}/files/content").text
    assert "поставка оборудования" in fs


def test_AC05_user_category_wins_and_four_artifacts(env):
    """AC05: документ попадает только в выбранную папку; 4 артефакта; ссылки валидны."""
    c = env["client"]
    doc_id = upload(c, "f.docx", make_docx_bytes()).json()["accepted"][0]["id"]
    process_all(env)
    c.post(f"/api/documents/{doc_id}/approve",
           json={"category_id": "finance", "title": "T", "summary": "S"})
    idx = {e["id"]: e for e in c.get("/api/index.json").json()}
    assert idx[doc_id]["category"] == "finance"
    for kind in ("original", "content", "extraction", "metadata"):
        r = c.get(f"/api/documents/{doc_id}/files/{kind}")
        assert r.status_code == 200, kind
    assert idx[doc_id]["content"].startswith("finance/")
    assert c.get("/api/index.md").text.count(idx[doc_id]["id"]) >= 1


def test_AC10_duplicate_bad_category_traversal_prompt(env):
    """AC10: дубликат отклоняется; чужая категория — 400; traversal невозможен; запись только после approve."""
    c = env["client"]
    payload = make_docx_bytes()
    doc_id = upload(c, "a.docx", payload).json()["accepted"][0]["id"]
    dup = upload(c, "a-copy.docx", payload).json()
    assert not dup["accepted"] and dup["errors"], "дубликат должен отклоняться"
    process_all(env)
    r = c.post(f"/api/documents/{doc_id}/approve",
               json={"category_id": "../../etc", "title": "", "summary": ""})
    assert r.status_code == 400
    r = c.get("/api/documents/..%2F..%2Fetc%2Fpasswd/files/content")
    assert r.status_code in (400, 404)
    assert all(e["id"] != doc_id for e in c.get("/api/index.json").json())


def test_AC08_broken_and_forbidden_files_do_not_block_others(env):
    """AC08: битый файл и запрещённый формат — понятные ошибки; соседи обрабатываются."""
    c = env["client"]
    good = upload(c, "good.docx", make_docx_bytes()).json()
    bad = upload(c, "broken.pdf", b"%PDF-1.4 garbage not a pdf").json()
    evil = upload(c, "run.exe", b"MZ binary").json()
    assert good["accepted"]
    assert bad["accepted"], "битый PDF принимается, но должен упасть в failed"
    assert evil["errors"], "запрещённый формат отклоняется на загрузке"
    process_all(env)
    states = {d["id"]: d["status"] for d in c.get("/api/documents").json()["documents"]}
    assert states[good["accepted"][0]["id"]] == "awaiting_review"
    failed = states[bad["accepted"][0]["id"]]
    assert failed == "failed"
    detail = c.get(f"/api/documents/{bad['accepted'][0]['id']}").json()
    assert detail["last_error"], "у failed должна быть понятная причина"
    # retry битого файла снова даёт failed, а не успех
    c.post(f"/api/documents/{bad['accepted'][0]['id']}/retry")
    process_all(env)
    assert c.get(f"/api/documents/{bad['accepted'][0]['id']}").json()["status"] == "failed"


def test_document_reports_extraction_while_text_is_being_read(env, monkeypatch):
    """The API reports text extraction before the manual review step."""
    from app.extractor import Extractor

    client = env["client"]
    response = upload(client, "sample.docx", make_docx_bytes())
    assert response.status_code == 202
    path = f"/api/documents/{response.json()['accepted'][0]['id']}"
    extract = Extractor.extract
    observed = []

    def observe_extraction(self, *args):
        observed.append(client.get(path).json()["status"])
        return extract(self, *args)

    monkeypatch.setattr(Extractor, "extract", observe_extraction)
    process_all(env)
    assert observed == ["extracting"]
    assert client.get(path).json()["status"] == "awaiting_review"
