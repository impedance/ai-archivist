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

## Ограничения (проверенные)
- SQLite и `/data` — один локальный volume, не сетевая ФС.
- Один worker, последовательная обработка; один классификационный LLM-запрос на документ, без бесконечных ретраев.
- Документы — недоверенные данные: расширения/MIME/сигнатуры/размер проверяются, макросы не выполняются, URLs не открываются, HTML из документов не рендерится как активный, содержимое документов не логируется, у LLM нет инструментов записи/shell.
- Сервис по умолчанию на `127.0.0.1:8080`.

## PDF: постраничный текст и выборочный OCR

PDF сначала извлекается постранично через pypdf. Страницы с текстовым слоем короче 300 символов распознаются Tesseract по одной; OCR дополняет короткий текстовый слой, а не заменяет его. Страницы с более длинным слоем сохраняют исходный текст и повторно не рендерятся. Номера успешно распознанных страниц (с единицы) сохраняются в `extraction.json` как `data.ocr_pages`; неудачные попытки отмечаются в `data.ocr_failed_pages`. Сбой OCR одной страницы не отменяет текст остальных страниц: результат получает статус `partial`, если доступен хотя бы какой-то текст. Порог — эвристика: короткая, но полноценная текстовая страница тоже может пройти OCR. Исходный PDF при этом не меняется.

Синтетические API-проверки подтверждают, что текст со сканированных страниц попадает в `content.md`, текстовая страница сохраняется, сбой OCR отдельной страницы не отбрасывает уже извлечённый текст, а оригинал скачивается побайтно без изменений. Локальная проверка пользовательской выборки подтвердила, что короткий текстовый слой может скрывать основное содержимое скана; сами файлы и их текст в Git не сохраняются.
