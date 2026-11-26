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

Ограничения и измерения классификатора описаны в [classification-evaluation.md](classification-evaluation.md); приведённые там результаты на синтетических примерах не являются оценкой на отложенной выборке.

## Checkpoint для следующей сессии
См. конец README.md («Состояние») — что работает, что следующим.

## Изоляция проверок

`scripts/smoke.sh` использует `compose.smoke.yaml` поверх основного Compose:
оба сервиса принудительно работают в ручном режиме без ключа и разрешения
внешней LLM. `BASE` допускается только равным `http://127.0.0.1:$TEST_PORT`;
переадресация smoke на рабочий API отклоняется до запуска Docker.
Для браузерной проверки оставьте контур через `scripts/smoke.sh --keep-data`,
затем используйте имя проекта, выведенное smoke: `TEST_PROJECT=<имя> BASE_URL=http://127.0.0.1:18080 .venv/bin/python -m pytest tests/test_e2e.py -q`.
После проверки удалите только тестовый контур:
`[[ ${TEST_PROJECT:-} =~ ^aiarch-test-[0-9a-f]{16}$ ]] && env -u DOCKER_CONTEXT DOCKER_HOST=unix:///var/run/docker.sock docker compose -f compose.yaml -f compose.smoke.yaml -p "$TEST_PROJECT" down -v` (предварительно задайте `TEST_PROJECT` именем, выведенным smoke).
