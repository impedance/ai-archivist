from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("LLM_MODE", "stub")
    monkeypatch.setenv("CATEGORIES_PATH", os.path.join(
        os.path.dirname(__file__), "..", "config", "categories.json"))
    import app.config  # noqa: F401 (ensures package importable)
    import app.main as main
    import app.worker as worker
    settings = main.S()
    yield {"settings": settings, "main": main, "worker": worker,
           "client": TestClient(main.app), "data": data}

@pytest.fixture()
def start_worker(env, monkeypatch):
    """Start a separate worker against the fixture's isolated data directory."""
    monkeypatch.setenv("LLM_MODE", "manual")

    @contextmanager
    def start():
        worker = subprocess.Popen(
            [sys.executable, "-m", "app.worker"],
            cwd=Path(__file__).resolve().parents[1] / "backend",
        )
        try:
            yield worker
        finally:
            worker.terminate()
            worker.wait(timeout=5)

    return start
