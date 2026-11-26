"""Pydantic contracts for API and classification.

This module is the typed API boundary: every response the frontend (or an
external agent) consumes is declared here, and FastAPI enforces it with
``response_model=``. Frontend types are derived from these schemas
(see scripts/gen_api_types.py) — never duplicated by hand.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DocumentStatus = Literal[
    "uploaded",
    "queued",
    "extracting",
    "classifying",
    "awaiting_review",
    "archiving",
    "archived",
    "failed",
]


class ClassificationSuggestion(BaseModel):
    title: str = ""
    document_type: str = ""
    summary: str = ""
    category_id: str = "other"
    keywords: list[str] = Field(default_factory=list)
    evidence_excerpt: str = ""
    needs_review: bool = True


class ApproveRequest(BaseModel):
    category_id: str
    title: str = ""
    summary: str = ""


class UploadedFile(BaseModel):
    id: str
    status: str


class UploadError(BaseModel):
    filename: str
    error: str


class UploadResponse(BaseModel):
    accepted: list[UploadedFile] = Field(default_factory=list)
    errors: list[UploadError] = Field(default_factory=list)


class DocumentPublic(BaseModel):
    """Exactly what GET /api/documents* returns (see main.public_doc)."""

    id: str
    batch_id: str
    original_name: str
    mime: str
    size: int
    created_at: float  # unix timestamp (dbmod.now()); carried through unchanged
    status: DocumentStatus
    extraction_status: str = ""
    warnings: list[str] = Field(default_factory=list)
    engine: str = ""
    llm_provider: str = ""
    llm_model: str = ""
    llm_mode: str = ""
    suggestion: ClassificationSuggestion | None = None
    approved_category: str = ""
    title: str = ""
    summary: str = ""
    last_error: str = ""
    preview: str = ""


class DocumentsListResponse(BaseModel):
    documents: list[DocumentPublic] = Field(default_factory=list)


class RetryResponse(BaseModel):
    id: str
    status: Literal["queued"]


class Category(BaseModel):
    id: str
    name_ru: str = ""
    description: str = ""


class CategoriesResponse(BaseModel):
    categories: list[Category] = Field(default_factory=list)
    llm_mode: str = ""


class HealthResponse(BaseModel):
    ok: bool
    worker_alive: bool
    worker_heartbeat_age_s: float | None = None
    llm_mode: str = ""


class IndexEntry(BaseModel):
    """One record of GET /api/index.json (see archive.regenerate_index)."""

    id: str
    title: str = ""
    document_type: str = ""
    summary: str = ""
    keywords: list[str] = Field(default_factory=list)
    category: str = ""
    original: str = ""
    content: str = ""


class RebuildIndexResponse(BaseModel):
    ok: bool
