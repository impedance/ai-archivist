"""Single background worker: sequential job processing, polling loop.

Extract -> classify -> awaiting_review. API never blocks on processing.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("archivist.worker")


def process_one(conn, settings, doc: dict) -> None:
    from . import db as dbmod
    from .classifier import classify
    from .extractor import Extractor

    doc_id = doc["id"]
    inbox = os.path.join(settings.inbox_dir, doc_id)
    log.info("processing doc=%s name=%s", doc_id, doc["original_name"])
    try:
        files = os.listdir(inbox)
    except OSError as e:
        dbmod.set_fields(conn, doc_id, status="failed",
                         last_error=f"inbox недоступен: {e}")
        return
    originals = [f for f in files if f.startswith("original.")]
    if not originals:
        dbmod.set_fields(conn, doc_id, status="failed",
                         last_error="исходный файл не найден")
        return
    src = os.path.join(inbox, originals[0])
    ext = os.path.splitext(doc["original_name"])[1].lower()

    dbmod.set_fields(conn, doc_id, status="extracting",
                     lease_until=time.time() + 600)
    extraction_started = time.perf_counter()
    extractor = Extractor(ocr_langs=settings.ocr_langs)
    res = extractor.extract(src, ext)
    log.info("doc=%s extraction status=%s engine=%s elapsed_s=%.3f",
             doc_id, res.status, res.engine, time.perf_counter() - extraction_started)

    with open(os.path.join(inbox, "content.md"), "w", encoding="utf-8") as f:
        f.write(res.markdown)
    with open(os.path.join(inbox, "extraction.json"), "w", encoding="utf-8") as f:
        json.dump({"engine": res.engine, "status": res.status,
                   "data": res.data, "error": res.error},
                  f, ensure_ascii=False, indent=2)

    if res.status == "failed":
        dbmod.set_fields(conn, doc_id, status="failed",
                         extraction_status="failed", engine=res.engine,
                         warnings=json.dumps(res.warnings, ensure_ascii=False),
                         last_error=res.error or "конвертация не удалась")
        log.warning("extraction failed doc=%s: %s", doc_id, res.error)
        return

    dbmod.set_fields(conn, doc_id, extraction_status=res.status,
                     engine=res.engine,
                     warnings=json.dumps(res.warnings, ensure_ascii=False))
    categories = settings.categories()
    if settings.llm_mode == "api" and settings.allow_external_llm and settings.llm_api_key:
        dbmod.set_fields(conn, doc_id, status="classifying")
    classification_started = time.perf_counter()
    suggestion, cls_warnings, provider, model_name, llm_error = classify(
        res.markdown, settings, categories)
    classification_elapsed = time.perf_counter() - classification_started
    all_warnings = res.warnings + cls_warnings
    if llm_error:
        all_warnings = all_warnings + [f"LLM недоступна ({llm_error}) — заполните вручную"]
    dbmod.set_fields(
        conn, doc_id, status="awaiting_review",
        suggestion=json.dumps(suggestion or {}, ensure_ascii=False),
        warnings=json.dumps(all_warnings, ensure_ascii=False),
        llm_provider=provider, llm_model=model_name,
        last_error=llm_error)
    log.info("doc=%s awaiting_review engine=%s llm=%s classification_elapsed_s=%.3f",
             doc_id, res.engine, provider or "manual", classification_elapsed)


def heartbeat(settings) -> None:
    with open(settings.heartbeat_path, "w") as f:
        f.write(str(time.time()))


def main() -> None:
    from . import db as dbmod
    from .archive import regenerate_index, verify_archiving
    from .config import Settings

    settings = Settings()
    os.makedirs(settings.state_dir, exist_ok=True)
    os.makedirs(settings.inbox_dir, exist_ok=True)
    os.makedirs(settings.archive_dir, exist_ok=True)
    conn = dbmod.connect(settings.db_path)
    n = dbmod.recover_on_startup(conn)
    archived, reverted = verify_archiving(conn, settings)
    regenerate_index(conn, settings)
    log.info("worker start: %d jobs requeued, %d archiving verified, %d reverted",
             n, archived, reverted)
    # Claim loop with short-lease handling inside db.claim_next_job
    import sqlite3
    while True:
        try:
            heartbeat(settings)
            job = dbmod.claim_next_job(conn)
            if job is None:
                time.sleep(2)
                continue
            try:
                process_one(conn, settings, job)
            except Exception:  # noqa: BLE001 - one doc must not kill worker
                log.exception("worker error on doc=%s", job["id"])
                try:
                    dbmod.set_fields(conn, job["id"], status="failed",
                                     last_error="внутренняя ошибка обработки, попробуйте retry")
                except sqlite3.Error:
                    log.exception("cannot mark doc failed")
        except Exception:  # noqa: BLE001 - keep loop alive
            log.exception("worker loop error")
            time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
