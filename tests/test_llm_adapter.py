"""Mocked LLM-adapter specs (AC04/AC08): local fake OpenAI-compatible
endpoint on 127.0.0.1 — NO external calls, NOT proof of a real LLM.

- api success with a valid suggestion -> suggestion returned, evidence kept
- 429 -> RuntimeError mentioning 429; classify() falls back to manual
  (returns None + error), document stays processable by hand
- broken JSON twice -> RuntimeError, no crash
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import classifier as clf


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
        if Handler.mode == "ok":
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
        elif Handler.mode == "ratelimit":
            self._send(429, {"error": "rate limited"})
        else:
            body = b"not json {{{"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


@pytest.fixture()
def api(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("LLM_MODE", "api")
    monkeypatch.setenv("ALLOW_EXTERNAL_LLM", "true")
    monkeypatch.setenv("LLM_API_KEY", "mock-key")
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("LLM_MODEL", "mock-free")
    yield srv
    srv.shutdown()


def _settings():
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
    from app.config import Settings
    return Settings()


TEXT = "Договор. Предмет договора — поставка оборудования. Оплата 30 дней."
CATS = [{"id": "contracts", "name_ru": "Договоры"}, {"id": "other", "name_ru": "Прочее"}]


def test_AC04_mocked_api_success_keeps_verbatim_evidence(api):
    Handler.mode = "ok"
    s = _settings()
    sug, warnings, prov, model, err = clf.classify(TEXT, s, CATS)
    assert err == "" and sug is not None
    assert sug["category_id"] == "contracts"
    assert sug["evidence_excerpt"] in TEXT  # дословная цитата — в тексте


def test_AC08_mocked_429_falls_back_to_manual(api):
    Handler.mode = "ratelimit"
    s = _settings()
    sug, warnings, prov, model, err = clf.classify(TEXT, s, CATS)
    assert sug is None and "429" in err  # ручной режим, документ не потерян


def test_AC08_mocked_broken_json_is_surfaced_not_crash(api):
    Handler.mode = "garbage"
    s = _settings()
    with pytest.raises(RuntimeError):
        clf.classify_via_api(TEXT, CATS, s.llm_base_url, s.llm_model,
                             "mock-key", 10, 24000)
