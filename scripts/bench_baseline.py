"""Synthetic baseline benchmark for the ACTUAL v0.1 Extractor (issue #1).

Same corpus, same machine, 1 cold + 2 warm runs per document, one document
at a time, CPU only, OMP_THREAD_LIMIT=4. No external calls, no real docs.
Prints a JSON report to stdout (redirect to records/experiments/).

Control checks are fixed strings baked by scripts/make_fixtures.py.
JPEG is converted at runtime from fixtures/act_scan.png (Pillow) into a
temp dir — no binary committed.
"""
import json
import os
import statistics
import sys
import tempfile
import time

os.environ.setdefault("OMP_THREAD_LIMIT", "4")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "4")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.extractor import Extractor  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "..", "fixtures")

CORPUS = [
    ("contract.docx", ".docx", ["Насос НМ-100", "150000", "Клапан КД-50"]),
    ("spec.xlsx", ".xlsx", ["Насос НМ-100", "Спецификация", "30 дней"]),
    ("contract_text.pdf", ".pdf", ["Насос НМ-100", "поставка оборудования"]),
    ("act_scan.png", ".png", ["Акт выполненных работ", "Насос НМ-100"]),
    ("act_scan.pdf", ".pdf", ["Акт выполненных работ", "Насос НМ-100"]),
    ("__JPEG_GEN__", ".jpg", ["Акт выполненных работ", "Насос НМ-100"]),
]


def peak_mb():
    import resource
    self_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    child_kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return round(max(self_kb, child_kb) / 1024, 1)


def run_once(ex, path, ext):
    t0 = time.perf_counter()
    res = ex.extract(path, ext)
    dt = time.perf_counter() - t0
    return res, dt


def main():
    import shutil
    tmp = tempfile.mkdtemp(prefix="aiarch-bench-")
    try:
        from PIL import Image
        jpg = os.path.join(tmp, "act_scan.jpg")
        Image.open(os.path.join(FIX, "act_scan.png")).convert("RGB").save(jpg, "JPEG", quality=90)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"jpeg generation failed: {e}"}))
        return 1

    ex = Extractor()
    docs = []
    for name, ext, controls in CORPUS:
        path = jpg if name == "__JPEG_GEN__" else os.path.join(FIX, name)
        label = "act_scan.jpg (generated from PNG)" if name == "__JPEG_GEN__" else name
        if not os.path.exists(path):
            docs.append({"file": label, "status": "NOT RUN", "reason": "missing file"})
            continue
        lats, statuses, missing_any = [], [], []
        last_len = 0
        try:
            for i in range(3):
                res, dt = run_once(ex, path, ext)
                lats.append(round(dt, 3))
                statuses.append(res.status)
                if i == 0:
                    last_len = len(res.markdown)
                    missing_any = [c for c in controls if c not in res.markdown]
            err = ""
        except Exception as e:  # noqa: BLE001
            docs.append({"file": label, "status": "ERROR", "error": str(e)[:200]})
            continue
        # cold = run 0, warm = runs 1-2
        docs.append({
            "file": label,
            "cold_s": lats[0],
            "warm_s": [lats[1], lats[2]],
            "median_s": round(statistics.median(lats), 3),
            "statuses": statuses,
            "markdown_chars": last_len,
            "controls_missing": missing_any,
            "controls_ok": not missing_any,
        })

    rep = {
        "engine": "ACTUAL v0.1 Extractor (pypdf/Tesseract/python-docx/openpyxl/Pillow)",
        "host": {
            "omp_thread_limit": os.environ.get("OMP_THREAD_LIMIT"),
            "openblas_num_threads": os.environ.get("OPENBLAS_NUM_THREADS"),
            "max_individual_rss_high_water_mb": peak_mb(),
        },
        "runs_per_doc": 3,
        "documents": docs,
    }
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
