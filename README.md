# AI Archivist (MVP v0.1)

Единое окно приёма документов: загрузка → конвертация в Markdown → классификация (LLM или вручную) → архив с `INDEX.md`, доступный людям и AI-агентам.

Требования и критерии приёмки: `records/rfc/rfc-001.md` (§9, AC01–AC11).
Продукт: `docs/product.md`. Архитектура: `docs/architecture.md`.

## Быстрый старт

Требования: Docker + Docker Compose. Больше ничего ставить не нужно.

```bash
cp .env.example .env
docker compose up -d --build
docker compose ps
# UI: http://localhost:8080
scripts/smoke.sh
```

Проверка поведения (чёрный ящик): `docker compose run --rm -e DATA_DIR=/tmp/t ...` — проще локально:
`pytest tests/ -q` (нужен venv по `docs/development.md`).

## Подключение бесплатной LLM

1. Получите бесплатный ключ (первый провайдер — OpenRouter).
2. В `.env`: `LLM_MODE=api`, `ALLOW_EXTERNAL_LLM=true`, `LLM_API_KEY=...`
   (опционально `LLM_MODEL=openrouter/free`, он же дефолт; только free-модели, платных fallback нет).
3. `docker compose up -d` и загрузите документ — предложение классификации появится автоматически.
4. Без ключа работает ручной режим: конвертация реальная, категорию выбираете вы.

Только синтетика или разрешённые документы; перед включением — проверка политики передачи данных организации.

## Данные и архив

- Данные: Docker volume `aiarch-data` (`/data`: `inbox/`, `archive/`, `state/archive.sqlite3`).
- Backup: `docker run --rm -v aiarch-data:/data -v $PWD:/b alpine tar czf /b/aiarch-backup.tgz /data`.
- Перегенерация каталога: `docker compose run --rm app python -m app.rebuild_index`.
- Внешний агент: читает `/api/agents.md` → `/api/index.json` → `content.md` нужного документа.

## Диагностика

- `GET /healthz` — готовность API и признак живости worker'а.
- Логи: `docker compose logs -f app worker` (структурированные, по этапам; содержимое документов не логируется).
- Частые случаи:worker не виден в healthz → `docker compose ps/logs worker`; DOC/XLS не конвертируются → проверить LibreOffice в образе; LLM 429/таймаут → документ остаётся на ручном подтверждении, это штатно.

## Ограничения v0.1

- Один worker, последовательная обработка; сервис на `127.0.0.1:8080` без аутентификации — для доступа извне нужны отдельные меры.
- Конвертер — лёгкий встроенный (pypdf/Tesseract/python-docx/openpyxl/LibreOffice), не Docling; таблицы и структура — базовые; точность OCR не гарантируется (см. `docs/architecture.md`).
- Платные LLM, RAG/embeddings, SSO — вне scope.

## Состояние

- [x] Walking skeleton: Compose (app+worker), загрузка batch, SQLite-очередь, статусы в UI, persistence после restart (проверено smoke).
- [x] Реальная конвертация DOCX/XLSX/PDF-текст/скан-PDF/PNG/DOC/XLS + preview + retry (pytest: AC05/AC06/AC08/AC10).
- [x] Классификатор: manual (дефолт) / api (OpenAI-compatible, free-only) / stub (тесты). AC04: без ключа — NOT RUN (честная ручная ветка, без имитации).
- [x] Архив: 4 артефакта, идемпотентный approve, INDEX.md/index.json/AGENTS.md, rebuild-index, read-only доступ агента (AC09 — по index.json; E2E-агент — следующий checkpoint).
- [x] Безопасность пилота (v0.2 checkpoint, issue #1): `scripts/smoke.sh` по умолчанию работает в изолированном проекте с уникальным именем `aiarch-test-*` (отдельный volume + порт 18080), live-volume `ai-archivist_aiarch-data` до/после сверяется по хешам и остаётся нетронутым; загрузка только из `fixtures/`.
- [x] File-first библиотека, checkpoint 1 (Issue #8, PR #9): `document.md`-паспорт при approve + backfill, `index.json`/`INDEX.md` ссылаются на паспорт, архивный `AGENTS.md`, read-only `GET /api/search` и `GET /api/documents/{id}/read` (только archived; unapproved → 404). Без embeddings/векторов/MCP.
- [x] File-first checkpoint 2 (Issue #8, та же ветка): общее ядро поиска для `/api/search` и нового `GET /api/ask` (всегда verified `evidence`; сгенерированный ответ только при разрешённом LLM, иначе честный 503 без stub-демо); тонкие формы поиска/вопроса на вкладке «Архив» (согласование не тронуто); `scripts/bench_filefirst.py` — ingest-латентности, frozen top-1/top-3, `/api/search` vs внешний `ugrep`, honest-abstention. Синтетика 3 документа: top-1 3/4, top-3 4/4, approve→searchable ~5 мс.
- [ ] Следующий checkpoint: Playwright E2E против изолированного проекта, AC04 с реальным ключом при наличии, передача bundle (AC11), замер длительности/числа действий на демо-наборе.
