"""RFC AC03 (PDF table subset): keep selected cells and original bytes."""
import io
import time

from reportlab.lib.colors import black
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

from test_api import upload


def test_selected_pdf_page_keeps_value_in_its_column(env, start_worker):
    document = io.BytesIO()
    table = Table([["System", "Power (kW)", "Flow (m3/h)"],
                   ["A-101", "2.10", "1100"], ["A-102", "1.50", "700"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, black)]))
    SimpleDocTemplate(document).build([table])

    client = env["client"]
    uploaded = upload(client, "equipment.pdf", document.getvalue())
    assert uploaded.status_code == 202
    path = f"/api/documents/{uploaded.json()['accepted'][0]['id']}"
    with start_worker() as worker:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            assert worker.poll() is None, "worker stopped before review"
            status = client.get(path).json()["status"]
            if status in {"awaiting_review", "failed"}:
                break
            time.sleep(0.05)
        assert status == "awaiting_review"
    response = client.get(f"{path}/tables?page=1")
    assert response.status_code == 200
    assert response.json()["tables"] == [
        [["System", "Power (kW)", "Flow (m3/h)"],
         ["A-101", "2.10", "1100"], ["A-102", "1.50", "700"]]
    ]
    assert client.get(path).json()["status"] == "awaiting_review"
    assert client.get(f"{path}/tables?page=2").status_code == 422

    approved = client.post(f"{path}/approve", json={
        "category_id": "finance", "title": "Equipment", "summary": "",
    })
    assert approved.status_code == 200
    assert client.get(f"{path}/tables?page=1").json() == response.json()
    assert client.get(f"{path}/files/original").content == document.getvalue()
