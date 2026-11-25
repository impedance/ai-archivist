"""Regenerate INDEX.md / index.json / AGENTS.md from SQLite (archived rows).

Run: python -m app.rebuild_index  (cwd = backend/)
"""
import os


def main() -> int:
    from app import db as dbmod
    from app.archive import regenerate_index
    from app.config import Settings

    settings = Settings()
    os.makedirs(settings.archive_dir, exist_ok=True)
    conn = dbmod.connect(settings.db_path)
    regenerate_index(conn, settings)
    print(f"index regenerated in {settings.archive_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
