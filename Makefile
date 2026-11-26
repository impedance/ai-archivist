# AI Archivist — thin harness wrapper (Issue #3).
# No logic lives here: every target delegates to an existing script/spec.
# Fast feedback: `make check` stays Docker/OCR-LLM/browser free.
VENV ?= .venv
PY := $(if $(wildcard $(VENV)/bin/python),$(VENV)/bin/python,python3)
RUFF := $(if $(wildcard $(VENV)/bin/ruff),$(VENV)/bin/ruff,ruff)
BASEDPY := $(if $(wildcard $(VENV)/bin/basedpyright),$(VENV)/bin/basedpyright,basedpyright)
DATA_DIR ?= /tmp/aiarch-data

.PHONY: up check verify doctor bench venv

venv:
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt

up:
	docker compose up -d --build
	docker compose ps

check:
	$(RUFF) check backend tests scripts
	$(PY) scripts/gen_api_types.py --check
	$(BASEDPY) backend/app/models.py backend/app/main.py backend/app/config.py scripts/gen_api_types.py tests/support.py
	DATA_DIR=$(DATA_DIR) $(PY) -m pytest tests/test_bdd.py tests/test_static.py tests/test_smoke_safety.py -q -p no:cacheprovider

verify:
	scripts/smoke.sh
	@$(PY) -c "import playwright" 2>/dev/null \
	  && echo "playwright present: run e2e per docs/development.md" \
	  || echo "e2e: NOT RUN (playwright not installed; isolated smoke above is the verify gate)"

doctor:
	@$(PY) scripts/doctor.py

bench:
	@OMP_THREAD_LIMIT=4 OPENBLAS_NUM_THREADS=4 $(PY) scripts/bench_baseline.py
