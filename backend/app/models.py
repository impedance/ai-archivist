"""Pydantic contracts for API and classification."""
from __future__ import annotations

from pydantic import BaseModel, Field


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
