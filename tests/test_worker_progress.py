"""RFC AC02: track a multi-page PDF through the public document API."""
import io
from pathlib import Path
import subprocess
import sys
import time

from reportlab.pdfgen import canvas

from test_api import upload


def test_pdf_processing_reports_extraction_before_review(env, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "manual")
    pdf = io.BytesIO()
    fixture = canvas.Canvas(pdf, pagesize=(595, 842))
    for page in range(30):
        for row in range(55):
            fixture.drawString(30, 810 - row * 14, f"Synthetic specification {page} row {row}")
        fixture.showPage()
    fixture.save()

    client = env["client"]
    response = upload(client, "specification.pdf", pdf.getvalue())
    assert response.status_code == 202
    path = f"/api/documents/{response.json()['accepted'][0]['id']}"
    assert client.get(path).json()["status"] == "queued"

    worker = subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        cwd=Path(__file__).resolve().parents[1] / "backend",
    )
    try:
        seen = set()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            assert worker.poll() is None, "worker exited before review"
            status = client.get(path).json()["status"]
            seen.add(status)
            if status in {"awaiting_review", "failed"}:
                break
            time.sleep(0.01)
        assert status == "awaiting_review"
        assert "extracting" in seen
        assert "classifying" not in seen
    finally:
        worker.terminate()
        worker.wait(timeout=5)
