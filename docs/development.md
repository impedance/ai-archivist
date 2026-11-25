# Development (проверенные команды)

```bash
cp .env.example .env
docker compose up -d --build
docker compose ps
# UI: http://localhost:8080
scripts/smoke.sh            # health → upload → review → approve → archive → persistence
docker compose run --rm app python -m app.rebuild_index   # перегенерация INDEX.md/index.json
docker compose logs -f app worker
```

## Локально без Docker (быстрые проверки)
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt
DATA_DIR=/tmp/aiarch-data pytest tests/ -x -q
```

## Диагностика
- `GET /healthz` различает готовность API и возможность обработки (`worker_alive`, возраст последнего heartbeat).
- Логи — структурированные, по этапам обработки; содержимое документов не логируется.
- Данные: `${DATA_DIR:-./data}/state/archive.sqlite3`, inbox `/data/inbox`, архив `/data/archive`.

## Фикстуры
Синтетические документы генерируются `scripts/make_fixtures.py` в `fixtures/` (DOCX, XLSX, текстовый PDF, скан-PDF, PNG, DOC, XLS). Реальные пользовательские документы в Git не коммитятся.

## Checkpoint для следующей сессии
См. конец README.md («Состояние») — что работает, что следующим.
