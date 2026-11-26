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
`AGENTS.md`, `INDEX.md`, `index.json` (только `archived`, детерминированная генерация), `<category>/<uuid>/{original.*, document.md, content.md, extraction.json, metadata.json}`. Пути — только из allowlist категорий + UUID (защита от traversal). Перезаписи исходных байтов нет. Файловая операция + SQLite не одна транзакция → staging + `archiving` + recovery при старте + `rebuild-index`.

### Паспорт документа (checkpoint 1, Issue #8)
`document.md` — OKF-inspired минималистичный паспорт (не полный OKF):
YAML frontmatter (`type/title/description/category/tags`, стабильный `doc_id`,
ссылки `original/content/self`, `original_sha256`, движок/статус извлечения,
найденные даты/номера, `coverage_warnings`, `verified_by: human:reviewer`,
пометка «папка подтверждена, факты — нет») + компактное тело (содержание,
карта разделов/страниц/листов, происхождение, покрытие, правило цитирования).
Значения заземлены в `content.md`/`extraction.json`; неизвестное — пусто.
Генерируется при подтверждении (`backend/app/passport.py`), старые архивы
добираются backfill'ом в `regenerate_index`. `INDEX.md`/`index.json`
ссылаются на паспорт первым; `index.json` дополнительно несёт `document`,
`engine`, `extraction_status` без выноса длинных текстов.

### Read-only доступ агентов (checkpoint 1, Issue #8)
Только подтверждённые документы: `GET /api/search` (лексический поиск
с нормализацией ё/пунктуации по метаданным + ограниченному префиксу
`content.md`), `GET /api/documents/{id}/read` (ограниченный фрагмент по
локатору: PDF-страница / XLSX-лист / DOCX-раздел, лимиты размера),
`GET /api/documents/{id}/files/{kind}` (`document|content|extraction|
metadata|original`). Неподтверждённые через эти пути не видны (404).
Без embeddings/внешних вызовов; документы — недоверенные данные.

### Тонкий Q&A поверх того же поиска (checkpoint 2, Issue #8)
Общее ядро `_search_archived()` используют и `/api/search`, и `GET /api/ask`,
поэтому обе выдачи видят одни и те же доказательства. `/api/ask` возвращает
проверенные фрагменты (`evidence`: цитата — дословный срез `content.md`,
флаг `verified`, ссылки на паспорт/чтение/оригинал). Сгенерированный ответ
добавляется только при разрешённом внешнем LLM (`LLM_MODE=api` +
`ALLOW_EXTERNAL_LLM=true` + ключ): модель получает только evidence,
цитаты в ответе проверяются против retrieved-источников (ID из выдачи,
дословное вхождение), непроверенные отбрасываются со счётчиком. Без ключа —
честный 503 с тем же evidence, без stub-демо и без фактов из памяти модели.
В UI — та же выдача в тонкой форме «Спросить» на вкладке архива
(без редизайна, вкладка согласования не тронута — см. PR #4).
Замер: `scripts/bench_filefirst.py` (ingest-латентности, approve→searchable,
`/api/search` vs внешний `ugrep` по файлам архива, frozen-кейсы top-1/top-3,
валидность ссылок, honest-abstention). `ugrep` — только внешний бинарник
для сравнения, в образ не входит, зависимости не добавляет.

## Ограничения (проверенные)
- SQLite и `/data` — один локальный volume, не сетевая ФС.
- Один worker, последовательная обработка; один классификационный LLM-запрос на документ, без бесконечных ретраев.
- Документы — недоверенные данные: расширения/MIME/сигнатуры/размер проверяются, макросы не выполняются, URLs не открываются, HTML из документов не рендерится как активный, содержимое документов не логируется, у LLM нет инструментов записи/shell.
- Сервис по умолчанию на `127.0.0.1:8080`.
