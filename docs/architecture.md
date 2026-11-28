# Architecture (фактическая v0.1)

## Контур (соответствует RFC §3)
Browser → FastAPI (`app`) → SQLite (статусы/метаданные) + `/data` (файлы). Отдельный процесс `worker` (тот же образ, команда `worker`) последовательно забирает задания из SQLite (WAL, busy timeout, lease) → `Extractor` → `Classifier` → `awaiting_review`. Подтверждение (`app`) → staging → atomic move → `archiving` → `archived` + регенерация `INDEX.md`/`index.json` (atomic replace). API не блокируется на обработке.

## Отклонения от RFC (обратимые, зафиксированы)
1. **Extractor без Docling в v0.1.** Причина: размер образа/сборка Docling (torch, веса) против цели «быстрый рабочий продукт». Реализован интерфейс `Extractor` (`backend/app/extractor.py`): pypdf (PDF-текст) → `pdf2image`+Tesseract (сканы, `rus+eng`), python-docx (DOCX incl. таблицы), openpyxl (XLSX), Pillow+Tesseract (PNG/JPEG), LibreOffice headless (DOC/XLS → конвертация, исходник неизменен). Замена на Docling — за тем же интерфейсом, когда будет измеримая необходимость.
2. **Frontend без сборки.** Причина: скорость walking skeleton. Вместо React/TS/shadcn — одна статическая страница (`backend/app/static/index.html`, ванильный JS, русский UI), отдаётся FastAPI с того же origin. Три состояния (Загрузка / На согласовании / Архив) реализованы. Переход на React — обратим.
3. **Трекинг — GitHub Issues** (`impedance/ai-archivist`; контракт задачи — тело issue, checkpoint — комментарий в issue + draft PR без self-merge). Локальный git — только транспорт веток; checkpoint для следующей сессии — раздел 6 `docs/development.md` + issue.

## Данные
SQLite: `documents(uuid, batch_id, original_name, mime, sha256, size, created_at, updated_at, status, extraction_status, warnings(json), engine, llm_provider, llm_model, suggestion(json), approved_category, title, summary, rel paths, last_error)`. SHA-256 одинаковых байтов = индикатор дубликата (повторная загрузка ссылается на существующий документ, копии не создаются).

Состояния: `uploaded → queued → extracting → classifying → awaiting_review → archiving → archived`; ошибки: `failed` (retry доступен). Пустой слепок ≠ успех. Restart: `queued/extracting/classifying/archiving` (с истёкшим lease) возвращаются в `queued`; повторное подтверждение идемпотентно.

## Архив (`/data/archive/`)
`AGENTS.md`, `INDEX.md`, `index.json` (только `archived`, детерминированная генерация), `<category>/<uuid>/{original.*, content.md, extraction.json, metadata.json}`. Пути — только из allowlist категорий + UUID (защита от traversal). Перезаписи исходных байтов нет. Файловая операция + SQLite не одна транзакция → staging + `archiving` + recovery при старте + `rebuild-index`.

## Типизированные контракты (Issue #3)

Единственный источник типов API — `backend/app/models.py` (Pydantic):
`DocumentPublic`, `DocumentsListResponse`, `RetryResponse`, `HealthResponse`,
`CategoriesResponse`, `IndexEntry`. Эндпоинты в `backend/app/main.py` несут
`response_model=` и не могут молча изменить форму (доказано negative control:
смена типа ломает 8/9 BDD-сценариев). Frontend-типы не дублируются вручную:
`scripts/gen_api_types.py` выводит их из живого OpenAPI в
`backend/app/static/api-types.d.ts`; `make check` падает при дрейфе.
Статика: `ruff` на всём дереве + `basedpyright` на типизированной границе
(models/main/config/generator/steps-хелпер); остальной legacy-backend вне
strict до измеримой необходимости. Вынос инлайн-JS и TS-check отложены:
тот же файл переписывает неслитый PR #4 — вмешательство создало бы конфликт.

## Диагностика (Issue #3)

`scripts/doctor.py` (read-only, JSON): healthz (api/worker), SQLite
read-only (`mode=ro`: счётчики по статусам, глубина очереди, последние failed
с причинами без содержимого документов), TCP-доступность LLM-хоста без ключа
и запросов, loadavg/mem/disk, `docker compose ps`. Без графаны/прометея.

## Ограничения (проверенные)
- SQLite и `/data` — один локальный volume, не сетевая ФС.
- Один worker, последовательная обработка; один классификационный LLM-запрос на документ, без бесконечных ретраев.
- Документы — недоверенные данные: расширения/MIME/сигнатуры/размер проверяются, макросы не выполняются, URLs не открываются, HTML из документов не рендерится как активный, содержимое документов не логируется, у LLM нет инструментов записи/shell.
- Сервис по умолчанию на `127.0.0.1:8080`.
