"""Environment-based configuration (no extra deps)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    app_port: int = int(_get("APP_PORT", "8080"))
    data_dir: str = _get("DATA_DIR", "/data")
    llm_mode: str = _get("LLM_MODE", "manual")  # manual | api | stub
    llm_base_url: str = _get("LLM_BASE_URL", "https://openrouter.ai/api/v1")
    llm_model: str = _get("LLM_MODEL", "openrouter/free")
    llm_api_key: str = _get("LLM_API_KEY", "")
    allow_external_llm: bool = _get("ALLOW_EXTERNAL_LLM", "false").lower() == "true"
    llm_timeout_seconds: int = int(_get("LLM_TIMEOUT_SECONDS", "45"))
    max_llm_input_chars: int = int(_get("MAX_LLM_INPUT_CHARS", "24000"))
    max_upload_mb: int = int(_get("MAX_UPLOAD_MB", "25"))
    max_batch_files: int = int(_get("MAX_BATCH_FILES", "20"))
    ocr_langs: str = _get("OCR_LANGS", "rus,eng")
    categories_path: str = _get("CATEGORIES_PATH", "config/categories.json")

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
