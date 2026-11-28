#!/usr/bin/env python3
"""Compare the configured generative classifier with Codiv decision models.

Only the ten synthetic, labelled examples below are sent to external APIs.
The script makes no request unless both Codiv and the configured generator
are explicitly enabled and have local API keys.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

MODELS = ("openjev-0.1", "laya-1.0")
CODIV_URL = "https://api.codiv.ai/v1/systemone"

# These are synthetic extracted-text examples, not source documents. Each
# category has two examples so the tiny benchmark does not favor one folder.
CORPUS = (
    {"id": "contract-01", "gold": "contracts", "text": "Договор поставки оборудования № 42. Поставщик обязуется передать насосы, покупатель принимает и оплачивает товар в течение 30 дней."},
    {"id": "contract-02", "gold": "contracts", "text": "Соглашение о конфиденциальности между заказчиком и исполнителем. Стороны обязуются не раскрывать коммерческую тайну третьим лицам."},
    {"id": "finance-01", "gold": "finance", "text": "Счёт на оплату № 318 от 12.11.2026. Итого к оплате 245 000 рублей, включая НДС. Срок оплаты — пять рабочих дней."},
    {"id": "finance-02", "gold": "finance", "text": "Акт выполненных работ за октябрь 2026 года. Стоимость услуг составляет 87 500 рублей. Просим подписать акт и вернуть экземпляр."},
    {"id": "regulations-01", "gold": "regulations", "text": "Приказ № 17. Утвердить правила хранения и обработки документов организации. Контроль исполнения настоящего приказа возложить на руководителей подразделений."},
    {"id": "regulations-02", "gold": "regulations", "text": "Положение о командировках устанавливает порядок согласования поездок, выплаты суточных и представления авансового отчёта."},
    {"id": "projects-01", "gold": "projects", "text": "План проекта модернизации архива: этапы внедрения, ответственные, сроки поставки оборудования и критерии завершения работ."},
    {"id": "projects-02", "gold": "projects", "text": "Еженедельный статус проекта цифровизации. Выполнены интеграционные испытания, следующий этап — миграция тестового набора и проверка каталога."},
    {"id": "other-01", "gold": "other", "text": "Приглашение на открытый семинар по истории городской архитектуры. Вход свободный, регистрация участников проводится до пятницы."},
    {"id": "other-02", "gold": "other", "text": "Инструкция по уходу за офисным кофейным оборудованием: очищайте поддон ежедневно и используйте только фильтрованную воду."},
)


def load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE entries without overriding the caller's env."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def load_categories() -> list[dict[str, str]]:
    payload = json.loads((ROOT / "config/categories.json").read_text(encoding="utf-8"))
    categories = payload["categories"]
    if not categories or any(not c.get("id") or not c.get("description") for c in categories):
        raise ValueError("config/categories.json must define category ids and descriptions")
    return categories


def preflight(settings: Any) -> tuple[str | None, list[str]]:
    codiv_key = os.environ.get("CODIV_API_KEY") or os.environ.get("TYPESAFE_API_KEY")
    blockers = []
    if not codiv_key:
        blockers.append("Codiv API key missing: set CODIV_API_KEY or TYPESAFE_API_KEY locally")
    if settings.llm_mode != "api":
        blockers.append("current generative classifier is not configured: set LLM_MODE=api")
    if not settings.allow_external_llm:
        blockers.append("external generative calls are disabled: set ALLOW_EXTERNAL_LLM=true")
    if not settings.llm_api_key:
        blockers.append("current generative LLM API key missing: set LLM_API_KEY locally")
    return codiv_key, blockers


def codiv_decision(client: Any, key: str, model: str, text: str,
                   categories: list[dict[str, str]]) -> tuple[str, float, str]:
    criteria = {c["id"]: c["description"] for c in categories}
    response = client.post(
        CODIV_URL,
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": model,
            "state": text,
            "questions": {
                "folder": {
                    "type": "choice",
                    "instructions": "В какую папку архива следует поместить этот документ? Выбери категорию по основному назначению документа.",
                    "criteria": criteria,
                }
            },
        },
    )
    response.raise_for_status()
    payload = response.json()
    answer = payload["answers"]["folder"]
    return str(answer["choice"]), float(answer["confidence"]), str(payload.get("model", model))


def run_benchmark(settings: Any, categories: list[dict[str, str]], codiv_key: str) -> dict[str, Any]:
    import httpx
    from app.classifier import classify

    summary: dict[str, dict[str, Any]] = {}
    cases: list[dict[str, Any]] = []
    models = ("configured-generative", *MODELS)
    # The existing classifier prompt reads `name_ru`, while Codiv receives
    # option descriptions. Use the same category definition in both paths.
    generation_categories = [{**c, "name_ru": c["description"]} for c in categories]
    client = httpx.Client(timeout=settings.llm_timeout_seconds)
    try:
        for doc in CORPUS:
            row: dict[str, Any] = {"id": doc["id"], "gold": doc["gold"], "results": {}}
            for model in models:
                started = time.perf_counter()
                try:
                    if model == "configured-generative":
                        suggestion, warnings, provider, actual_model, error = classify(
                            doc["text"], settings, generation_categories
                        )
                        if error or not suggestion:
                            raise RuntimeError("classifier returned no suggestion")
                        choice = str(suggestion.get("category_id", ""))
                        confidence = None  # The current generation API exposes no calibrated confidence.
                        reported_model = actual_model or settings.llm_model
                    else:
                        choice, confidence, reported_model = codiv_decision(
                            client, codiv_key, model, doc["text"], categories
                        )
                    error_name = None
                except Exception as exc:  # record a failed observation without response bodies or credentials
                    choice, confidence, reported_model = None, None, model
                    error_name = (
                        f"HTTP {exc.response.status_code}"
                        if isinstance(exc, httpx.HTTPStatusError)
                        else type(exc).__name__
                    )
                latency_ms = round((time.perf_counter() - started) * 1000, 1)
                row["results"][model] = {
                    "choice": choice,
                    "correct": choice == doc["gold"] if choice is not None else False,
                    "confidence": confidence,
                    "latency_ms": latency_ms,
                    "model": reported_model,
                    "error": error_name,
                }
            cases.append(row)
    finally:
        client.close()

    for model in models:
        results = [case["results"][model] for case in cases]
        latencies = [result["latency_ms"] for result in results]
        confidences = [result["confidence"] for result in results if result["confidence"] is not None]
        correct = sum(bool(result["correct"]) for result in results)
        summary[model] = {
            "n": len(results),
            "correct": correct,
            "accuracy": round(correct / len(results), 3),
            "errors": sum(result["error"] is not None for result in results),
            "mean_latency_ms": round(statistics.mean(latencies), 1),
            "median_latency_ms": round(statistics.median(latencies), 1),
            "mean_confidence": round(statistics.mean(confidences), 3) if confidences else None,
            "confidence_available": bool(confidences),
        }
    return {
        "status": "COMPLETE",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "endpoint": CODIV_URL,
        "documents": len(CORPUS),
        "categories": [c["id"] for c in categories],
        "models": summary,
        "cases": cases,
        "notes": ["Synthetic extracted-text corpus; no source documents were sent.",
                  "Generative API does not expose calibrated confidence; confidence is null."],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path,
        default=ROOT / "records/experiments/decision-models-latest.json",
        help="JSON report destination (default: records/experiments/decision-models-latest.json)",
    )
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    try:
        from app.config import Settings
        settings = Settings()
        categories = load_categories()
    except Exception as exc:  # noqa: BLE001
        print(f"BLOCKED: cannot load benchmark configuration ({type(exc).__name__})", file=sys.stderr)
        return 2

    codiv_key, blockers = preflight(settings)
    if blockers:
        report = {
            "status": "BLOCKED",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "documents": len(CORPUS),
            "models": ["configured-generative", *MODELS],
            "api_calls_made": 0,
            "blockers": blockers,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    report = run_benchmark(settings, categories, codiv_key)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
