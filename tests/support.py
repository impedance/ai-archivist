"""Shared black-box helpers for product specs (not specs themselves).

Step definitions import from here; fixtures stay in tests/conftest.py.
"""
from __future__ import annotations

import io


def make_docx_bytes() -> bytes:
    from docx import Document
    doc = Document()
    doc.add_heading("Договор поставки № 1", level=1)
    doc.add_paragraph("Предмет договора — поставка оборудования.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def upload(client, name, content, mime="application/octet-stream"):
    return client.post("/api/documents", files={"files": (name, content, mime)})


def process_all(env):
    """Drive the worker over all queued jobs (same code as the container)."""
    from app import db as dbmod  # pyright: ignore[reportMissingImports] - sys.path in conftest
    conn = dbmod.connect(env["settings"].db_path)
    while True:
        job = dbmod.claim_next_job(conn)
        if job is None:
            break
        env["worker"].process_one(conn, env["settings"], job)
