#!/usr/bin/env python3
"""Read-only system diagnostics for AI Archivist (used by `make doctor`).

Never writes, never sends secrets: LLM reachability is a bare TCP connect to
the configured base host (no key, no HTTP request, no document content).
SQLite is opened read-only. Machine-readable JSON on stdout; exit 0 unless
the report itself could not be produced.

Usage:
    python scripts/doctor.py [--base-url URL] [--data-dir DIR] [--llm-base-url URL]
Defaults: BASE_URL env / http://127.0.0.1:8080, DATA_DIR env / ./data.
"""
import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import time
import urllib.parse
import urllib.request


def _http_get(url: str, timeout: float = 3.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read(4096)
    except Exception as e:  # noqa: BLE001 - diagnostics must not crash
        return None, f"{type(e).__name__}: {e}"


def check_api(base_url: str) -> dict:
    status, body = _http_get(f"{base_url.rstrip('/')}/healthz")
    if status != 200:
        return {"reachable": False, "detail": str(body)[:200]}
    try:
        hz = json.loads(body)
    except ValueError:
        return {"reachable": False, "detail": "healthz is not JSON"}
    return {
        "reachable": True,
        "worker_alive": bool(hz.get("worker_alive")),
        "worker_heartbeat_age_s": hz.get("worker_heartbeat_age_s"),
        "llm_mode": hz.get("llm_mode"),
    }


def check_sqlite(data_dir: str) -> dict:
    db_path = os.path.join(data_dir, "state", "archive.sqlite3")
    if not os.path.exists(db_path):
        return {"available": False,
                "detail": f"no sqlite at {db_path} (pass --data-dir or run make up)"}
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        try:
            rows = conn.execute(
                "SELECT status, COUNT(*) FROM documents GROUP BY status").fetchall()
            queued = conn.execute(
                "SELECT COUNT(*) FROM documents WHERE status IN "
                "('queued','extracting','classifying','archiving')").fetchone()[0]
            failed = conn.execute(
                "SELECT id, original_name, last_error, updated_at FROM documents "
                "WHERE status='failed' ORDER BY updated_at DESC LIMIT 5").fetchall()
            ids = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        return {"available": False, "detail": f"{type(e).__name__}: {e}"[:200]}
    return {
        "available": True,
        "path": db_path,
        "documents_total": ids,
        "by_status": {s: n for s, n in rows},
        "queue_depth": queued,
        "recent_failures": [
            {"id": i, "name": n, "error": (err or "")[:200]} for i, n, err, _ in failed
        ],
    }


def check_llm(llm_base_url: str) -> dict:
    """TCP-only reachability of the LLM base host. No key is read or sent."""
    if not llm_base_url:
        return {"configured": False, "detail": "LLM_BASE_URL not set (manual mode)"}
    try:
        parts = urllib.parse.urlparse(llm_base_url)
        host, port = parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
        t0 = time.perf_counter()
        with socket.create_connection((host, port), timeout=5):
            pass
        return {"configured": True, "host": host, "port": port,
                "reachable": True, "connect_ms": round((time.perf_counter() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"configured": True, "reachable": False, "detail": f"{type(e).__name__}"[:120]}


def check_resources(data_dir: str) -> dict:
    mem = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                k, _, v = line.partition(":")
                if k.strip() in ("MemTotal", "MemAvailable"):
                    mem[k.strip()] = int(v.split()[0]) // 1024
    except OSError:
        pass
    try:
        load = os.getloadavg()
    except OSError:
        load = None
    try:
        du = shutil.disk_usage(data_dir if os.path.isdir(data_dir) else "/")
        disk = {"total_mb": du.total // 2**20, "free_mb": du.free // 2**20}
    except OSError:
        disk = {}
    return {"loadavg_1_5_15": load, "mem_mb": mem, "disk": disk}


def check_docker() -> dict:
    try:
        r = subprocess.run(["docker", "compose", "ps", "--format", "json"],
                           capture_output=True, text=True, timeout=15)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return {"available": False, "detail": "docker compose not available"}
    if r.returncode != 0:
        return {"available": False, "detail": (r.stderr or "compose ps failed")[:200]}
    containers = []
    for line in r.stdout.splitlines():
        try:
            c = json.loads(line)
            containers.append({"service": c.get("Service"), "state": c.get("State"),
                               "health": c.get("Health")})
        except ValueError:
            continue
    return {"available": True, "containers": containers}


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only AI Archivist diagnostics")
    ap.add_argument("--base-url", default=os.environ.get("BASE_URL", "http://127.0.0.1:8080"))
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "./data"))
    ap.add_argument("--llm-base-url", default=os.environ.get("LLM_BASE_URL", ""))
    args = ap.parse_args()
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "api": check_api(args.base_url),
        "sqlite": check_sqlite(args.data_dir),
        "llm": check_llm(args.llm_base_url),
        "resources": check_resources(args.data_dir),
        "docker": check_docker(),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
