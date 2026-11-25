"""AC09: external reader uses ONLY the catalog to find a doc and extract a fact."""
import io


def test_AC09_agent_reads_catalog_then_content(env):
    from app import db as dbmod

    c, w, s = env["client"], env["worker"], env["settings"]
    from docx import Document
    doc = Document()
    doc.add_paragraph("Насос НМ-100 в количестве 2 штук.")
    buf = io.BytesIO()
    doc.save(buf)
    doc_id = c.post("/api/documents",
                     files={"files": ("pump.docx", buf.getvalue())}).json()["accepted"][0]["id"]
    conn = dbmod.connect(s.db_path)
    while True:
        job = dbmod.claim_next_job(conn)
        if job is None:
            break
        w.process_one(conn, s, job)
    c.post(f"/api/documents/{doc_id}/approve",
           json={"category_id": "projects", "title": "Насос", "summary": ""})

    # agent path: AGENTS.md -> index.json -> chosen content.md -> original
    agents = c.get("/api/agents.md").text
    assert "index.json" in agents and "content.md" in agents
    index = c.get("/api/index.json").json()
    assert len(index) == 1
    entry = index[0]
    assert entry["id"] == doc_id
    content = c.get(f"/api/documents/{doc_id}/files/content").text
    assert "Насос НМ-100" in content, "контрольный факт извлечён из content.md"
    meta = c.get(f"/api/documents/{doc_id}/files/metadata").json()
    assert meta["original_name"] == "pump.docx"
