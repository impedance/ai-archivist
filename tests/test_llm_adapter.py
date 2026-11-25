"""AC04/AC08 using the document API and a local fake LLM."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.config import Settings
from test_api import make_docx_bytes, process_all, upload


class Handler(BaseHTTPRequestHandler):
    mode = "ok"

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
        if self.server.mode == "ok":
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
        elif self.server.mode == "ratelimit":
            self._send(429, {"error": "rate limited"})
        else:
            body = b"not json {{{"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


@pytest.fixture()
def api(env, monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("LLM_MODE", "api")
    monkeypatch.setenv("ALLOW_EXTERNAL_LLM", "true")
    monkeypatch.setenv("LLM_API_KEY", "mock-key")
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("LLM_MODEL", "mock-free")
    env["settings"] = Settings()
    try:
        yield srv, env
    finally:
        srv.shutdown()
        srv.server_close()


def review_document(api, mode):
    server, env = api
    server.mode = mode
    client = env["client"]
    response = upload(client, "contract.docx", make_docx_bytes())
    assert response.status_code == 202
    doc_id = response.json()["accepted"][0]["id"]
    process_all(env)
    response = client.get(f"/api/documents/{doc_id}")
    assert response.status_code == 200
    document = response.json()
    assert document["status"] == "awaiting_review"
    return client, document


def test_AC04_mocked_api_success_keeps_verbatim_evidence(api):
    _, document = review_document(api, "ok")
    assert not document["last_error"]
    assert document["llm_model"] == "mock-free"
    assert document["suggestion"]["category_id"] == "contracts"
    assert document["suggestion"]["evidence_excerpt"] == "поставка оборудования"
    assert document["suggestion"]["evidence_excerpt"] in document["preview"]


@pytest.mark.parametrize(("mode", "error"), [("ratelimit", "429"), ("garbage", "JSON")])
def test_AC08_mocked_failure_allows_manual_approval(api, mode, error):
    client, document = review_document(api, mode)
    assert not document["suggestion"]
    assert error in document["last_error"]
    assert any("заполните вручную" in warning for warning in document["warnings"])
    response = client.post(f"/api/documents/{document['id']}/approve", json={
        "category_id": "finance", "title": "Ручное согласование", "summary": "",
    })
    assert response.status_code == 200
    assert response.json()["status"] == "archived"
    assert response.json()["approved_category"] == "finance"
