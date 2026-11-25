"""SQLite access: WAL, busy timeout, schema, lease-based job claim."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,
  batch_id TEXT NOT NULL,
  original_name TEXT NOT NULL,
  mime TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size INTEGER NOT NULL,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  status TEXT NOT NULL,
  extraction_status TEXT NOT NULL DEFAULT '',
  warnings TEXT NOT NULL DEFAULT '[]',
  engine TEXT NOT NULL DEFAULT '',
  llm_provider TEXT NOT NULL DEFAULT '',
  llm_model TEXT NOT NULL DEFAULT '',
  suggestion TEXT NOT NULL DEFAULT '',
  approved_category TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  rel_original TEXT NOT NULL DEFAULT '',
  rel_content TEXT NOT NULL DEFAULT '',
  last_error TEXT NOT NULL DEFAULT '',
  lease_until REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_sha ON documents(sha256);
"""

ACTIVE_STATUSES = ("queued", "extracting", "classifying")


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.executescript(SCHEMA)
    return conn


def now() -> float:
    return time.time()


def new_id() -> str:
    return str(uuid.uuid4())


def row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for k in ("warnings", "suggestion"):
        try:
            d[k] = json.loads(d[k]) if d[k] else ([] if k == "warnings" else None)
        except (ValueError, TypeError):
            d[k] = [] if k == "warnings" else None
    return d


@contextmanager
def tx(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
        conn.execute("COMMIT;")
    except Exception:
        conn.execute("ROLLBACK;")
        raise


def claim_next_job(conn: sqlite3.Connection, lease_seconds: int = 600) -> dict | None:
    """Atomically claim one queued (or abandoned) job. Returns row dict or None."""
    with tx(conn):
        row = conn.execute(
            """SELECT * FROM documents
               WHERE status = 'queued'
                  OR (status IN ('extracting','classifying') AND lease_until < ?)
               ORDER BY created_at ASC LIMIT 1""",
            (now(),),
        ).fetchone()
        if row is None:
            return None
        lease = now() + lease_seconds
        conn.execute(
            "UPDATE documents SET status='extracting', extraction_status='', "
            "last_error='', lease_until=?, updated_at=? WHERE id=?",
            (lease, now(), row["id"]),
        )
    return row_to_dict(conn.execute("SELECT * FROM documents WHERE id=?", (row["id"],)).fetchone())


def set_fields(conn: sqlite3.Connection, doc_id: str, **fields):
    fields["updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in fields)
    with tx(conn):
        conn.execute(f"UPDATE documents SET {cols} WHERE id=?", (*fields.values(), doc_id))


def recover_on_startup(conn: sqlite3.Connection) -> int:
    """Return abandoned active jobs to queued. Returns count."""
    with tx(conn):
        cur = conn.execute(
            "UPDATE documents SET status='queued', lease_until=0, updated_at=? "
            "WHERE status IN ('extracting','classifying')",
            (now(),),
        )
    # NOTE: 'archiving' is NOT reset here — it needs FS verification first
    # (see archive.verify_archiving in worker startup).
    return cur.rowcount
