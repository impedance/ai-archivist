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
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
DATA_DIR=/tmp/aiarch-data pytest tests/ -x -q
```

Путь `-r requirements.txt` внутри `backend/requirements-dev.txt` резолвится
относительно самого файла — не `-r backend/requirements.txt`, иначе pip ищет
`backend/backend/requirements.txt` и `make venv` ставит только продуктовые зависимости.

`basedpyright` через pip тянет `nodejs-wheel` (~206 МБ). Если Node уже есть в системе,
экономнее поставить его через npm (`npm i -g basedpyright@1.25.0`) — Makefile берёт
`.venv/bin/basedpyright`, иначе `basedpyright` из `PATH`; версия должна совпадать с пином.

## Стандартные команды (Issue #3)

```bash
make check   # быстро (~8 c): ruff + basedpyright + дрейф api-типов + быстрые продуктовые спеки, без Docker/OCR/LLM/браузера
make verify  # изолированно (~45 c): scripts/smoke.sh в отдельном проекте/порту/volum'е + статус e2e
make doctor  # read-only JSON-диагностика: api/worker/SQLite/LLM-доступность/ресурсы/docker
make bench   # scripts/bench_baseline.py (~7 c, CPU-only, синтетика)
make up      # docker compose up -d --build (рабочий стек)
```

Замеры (2026-11-26, dev-машина): `check` 8 c, `doctor` 0.3 c,
`bench` 7 c, `verify`/smoke 44 c (образ закэширован), e2e — NOT RUN
(playwright не установлен; гейт verify — изолированный smoke).

## Диагностика
- `GET /healthz` различает готовность API и возможность обработки (`worker_alive`, возраст последнего heartbeat).
- Логи — структурированные, по этапам обработки; содержимое документов не логируется.
- Данные: `${DATA_DIR:-./data}/state/archive.sqlite3`, inbox `/data/inbox`, архив `/data/archive`.

## Фикстуры
Синтетические документы генерируются `scripts/make_fixtures.py` в `fixtures/` (DOCX, XLSX, текстовый PDF, скан-PDF, PNG, DOC, XLS). Реальные пользовательские документы в Git не коммитятся.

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
