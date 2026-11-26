"""File-first benchmark, checkpoint 2 (Issue #8): API search vs ugrep on demand.

Isolated: temp DATA_DIR, TestClient, real worker code, fixtures only.
No network, no Docker, no embeddings. Prints a JSON report to stdout.

Measures:
  - ingest latency: upload accept, extraction (worker), approve, approve->searchable
  - retrieval quality on frozen synthetic cases (top-1/top-3, link validity)
  - per-query latency: GET /api/search vs ugrep over the archive files
  - context volume: chars read per query
"""
import io
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

FIX = os.path.join(os.path.dirname(__file__), "..", "fixtures")

CORPUS = [
    # (fixture file, upload name, category, title)
    ("contract.docx", "contract.docx", "contracts", "Договор поставки"),
    ("spec.xlsx", "spec.xlsx", "projects", "Спецификация"),
    ("contract_text.pdf", "contract_text.pdf", "contracts", "Договор PDF"),
]

# (query, expected doc titles that must be in top-3, expected top-1 title or None)
CASES = [
    ("Насос НМ-100", ["Договор поставки", "Спецификация", "Договор PDF"], None),
    ("Клапан КД-50", ["Договор поставки"], "Договор поставки"),
    ("30 дней", ["Спецификация"], "Спецификация"),
    ("поставка оборудования", ["Договор PDF"], None),
]

NEGATIVE = "ИНН 0000000000 несуществующий"


def peak_mb():
    import resource
    self_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    child_kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return round(max(self_kb, child_kb) / 1024, 1)


def main():
    tmp = tempfile.mkdtemp(prefix="aiarch-filefirst-")
    os.environ["DATA_DIR"] = os.path.join(tmp, "data")
    os.environ["LLM_MODE"] = "stub"
    os.environ["CATEGORIES_PATH"] = os.path.join(
        os.path.dirname(__file__), "..", "config", "categories.json")
    from fastapi.testclient import TestClient
    import app.main as main_mod
    import app.worker as worker_mod
    from app import db as dbmod

    client = TestClient(main_mod.app)
    settings = main_mod.S()
    os.makedirs(settings.state_dir, exist_ok=True)
    os.makedirs(settings.inbox_dir, exist_ok=True)
    os.makedirs(settings.archive_dir, exist_ok=True)
    conn = dbmod.connect(settings.db_path)
    rep = {"corpus": [], "cases": [], "notes": []}
    t_ingest0 = time.perf_counter()

    doc_ids = {}
    for fname, uname, cat, title in CORPUS:
        path = os.path.join(FIX, fname)
        if not os.path.exists(path):
            rep["corpus"].append({"file": fname, "status": "NOT RUN", "reason": "missing"})
            continue
        with open(path, "rb") as f:
            payload = f.read()
        t0 = time.perf_counter()
        doc_id = client.post("/api/documents",
                             files={"files": (uname, payload)}).json()["accepted"][0]["id"]
        t_accept = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        job = dbmod.claim_next_job(conn)
        assert job is not None
        worker_mod.process_one(conn, settings, job)
        t_extract = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        r = client.post(f"/api/documents/{doc_id}/approve",
                        json={"category_id": cat, "title": title, "summary": title})
        assert r.status_code == 200, r.text
        t_approve = (time.perf_counter() - t0) * 1000
        # approve -> searchable without restart/reindex
        t0 = time.perf_counter()
        found, tries = False, 0
        while tries < 50:
            res = client.get("/api/search", params={"q": title}).json()
            if any(x["id"] == doc_id for x in res["results"]):
                found = True
                break
            tries += 1
        t_searchable = (time.perf_counter() - t0) * 1000
        doc_ids[title] = doc_id
        rep["corpus"].append({
            "file": fname, "status": "ok", "doc_id": doc_id,
            "upload_accept_ms": round(t_accept, 1),
            "extract_ms": round(t_extract, 1),
            "approve_ms": round(t_approve, 1),
            "approve_to_searchable_ms": round(t_searchable, 1),
            "polls": tries, "immediately_searchable": found,
        })
    rep["ingest_total_s"] = round(time.perf_counter() - t_ingest0, 2)
    rep["peak_rss_mb"] = peak_mb()

    have_ugrep = subprocess.run(["which", "ugrep"], capture_output=True).returncode == 0
    rep["ugrep_available"] = have_ugrep

    top1_ok = top3_ok = links_ok = 0
    for q, expect_top3, expect_top1 in CASES:
        api_lats, ug_lats, api_ids, ug_matched = [], [], [], False
        for _ in range(5):
            t0 = time.perf_counter()
            res = client.get("/api/search", params={"q": q}).json()
            api_lats.append((time.perf_counter() - t0) * 1000)
            api_ids = [x["id"] for x in res["results"][:3]]
        titles = [doc_ids.get(t, t) for t in expect_top3]
        got_titles = []
        res = client.get("/api/search", params={"q": q}).json()
        for x in res["results"][:3]:
            row = conn.execute("SELECT title FROM documents WHERE id=?", (x["id"],)).fetchone()
            got_titles.append(row[0] if row else "?")
        hit3 = all(t in got_titles for t in expect_top3)
        hit1 = (not expect_top1) or (got_titles and got_titles[0] == expect_top1)
        # link validity: every returned file exists; read endpoint serves
        links = True
        ctx_chars = 0
        for x in res["results"][:3]:
            for key in ("document", "content", "original"):
                p = os.path.join(settings.archive_dir, x[key])
                if not os.path.exists(p):
                    links = False
            rd = client.get(x["read"])
            if rd.status_code != 200:
                links = False
            ctx_chars += len(x.get("snippet", ""))
        if res["results"][:3]:
            top1_ok += 1 if hit1 else 0
            top3_ok += 1 if hit3 else 0
            links_ok += 1 if links else 0
        if have_ugrep:
            toks = [t for t in q.lower().replace("ё", "е") if t.strip()]
            import re as _re
            toks = [t for t in _re.split(r"[^a-zа-я0-9]+", q.lower()) if len(t) >= 2]
            for _ in range(5):
                cmd = (["ugrep", "-ril", "--no-messages"]
                       + [a for t in toks[:4] for a in ("-e", t)]
                       + ["--include=*.md", "--include=*.json", settings.archive_dir])
                t0 = time.perf_counter()
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                ug_lats.append((time.perf_counter() - t0) * 1000)
            out = p.stdout
            ug_matched = any(doc_ids.get(t, "")[:8] in out for t in expect_top3 if t in doc_ids)
        rep["cases"].append({
            "query": q, "top1_ok": hit1, "top3_ok": hit3, "links_ok": links,
            "api_ms_median": round(statistics.median(api_lats), 2),
            "ugrep_ms_median": round(statistics.median(ug_lats), 2) if ug_lats else None,
            "ugrep_matched_expected": ug_matched if have_ugrep else "NOT RUN",
            "context_chars_top3": ctx_chars,
        })
    # negative case: honest abstention
    neg = client.get("/api/search", params={"q": NEGATIVE}).json()
    ask_body = client.get("/api/ask", params={"q": NEGATIVE}).json().get("detail", {})
    ask_ev = ask_body.get("evidence", [])
    rep["negative"] = {
        "query": NEGATIVE,
        "search_count": neg["count"],
        "ask_evidence_empty": ask_ev == [],
        "abstains": neg["count"] == 0 and ask_ev == [],
    }
    rep["score"] = {
        "cases": len(CASES),
        "top1": f"{top1_ok}/{len(CASES)}",
        "top3": f"{top3_ok}/{len(CASES)}",
        "links": f"{links_ok}/{len(CASES)}",
    }
    rep["notes"] = [
        "synthetic micro-corpus (3 docs), NOT production accuracy",
        "ugrep = raw substring match over archive files; /api/search adds "
        "normalization, ranking, category filter, locators and links",
        "no new dependencies: ugrep used as external binary only, not in image",
    ]
    print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
