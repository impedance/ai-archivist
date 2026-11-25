"""Environment-based configuration. Env is read per-instance (__post_init__),
so tests can point each instance at its own DATA_DIR via monkeypatch."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    app_port: int = 8080
    data_dir: str = "/data"
    llm_mode: str = "manual"
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "openrouter/free"
    llm_api_key: str = ""
    allow_external_llm: bool = False
    llm_timeout_seconds: int = 45
    max_llm_input_chars: int = 24000
    max_upload_mb: int = 25
    max_batch_files: int = 20
    ocr_langs: str = "rus,eng"
    categories_path: str = "config/categories.json"

    def __post_init__(self):
        self.app_port = int(_get("APP_PORT", str(self.app_port)))
        self.data_dir = _get("DATA_DIR", self.data_dir)
        self.llm_mode = _get("LLM_MODE", self.llm_mode)
        self.llm_base_url = _get("LLM_BASE_URL", self.llm_base_url)
        self.llm_model = _get("LLM_MODEL", self.llm_model)
        self.llm_api_key = _get("LLM_API_KEY", self.llm_api_key)
        self.allow_external_llm = _get("ALLOW_EXTERNAL_LLM",
                                       str(self.allow_external_llm)).lower() == "true"
        self.llm_timeout_seconds = int(_get("LLM_TIMEOUT_SECONDS",
                                            str(self.llm_timeout_seconds)))
        self.max_llm_input_chars = int(_get("MAX_LLM_INPUT_CHARS",
                                            str(self.max_llm_input_chars)))
        self.max_upload_mb = int(_get("MAX_UPLOAD_MB", str(self.max_upload_mb)))
        self.max_batch_files = int(_get("MAX_BATCH_FILES", str(self.max_batch_files)))
        self.ocr_langs = _get("OCR_LANGS", self.ocr_langs)
        self.categories_path = _get("CATEGORIES_PATH", self.categories_path)

    @property
    def state_dir(self) -> str:
        return os.path.join(self.data_dir, "state")

    @property
    def inbox_dir(self) -> str:
        return os.path.join(self.data_dir, "inbox")

    @property
    def archive_dir(self) -> str:
        return os.path.join(self.data_dir, "archive")

    @property
    def db_path(self) -> str:
        return os.path.join(self.state_dir, "archive.sqlite3")

    @property
    def heartbeat_path(self) -> str:
        return os.path.join(self.state_dir, "worker.heartbeat")

    def categories(self) -> list[dict]:
        with open(self.categories_path, encoding="utf-8") as f:
            data = json.load(f)
        return data["categories"] if isinstance(data, dict) else data
