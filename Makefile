VENV ?= venv
PY = $(VENV)/bin/python

.PHONY: install test lint typecheck run cases baseline benchmark

install:
	pip install -r requirements.txt

test:
	$(PY) -m pytest -q

lint:
	$(PY) -m ruff check src tests config.py evals scripts
	$(PY) -m ruff format --check src tests config.py evals scripts

typecheck:
	$(PY) -m mypy src

run:
	$(PY) src/app.py

cases:
	$(PY) scripts/generate_messy_data.py

baseline:
	$(PY) evals/run_cases.py

benchmark:
	$(PY) evals/run_benchmark.py

serve:
	venv/bin/gunicorn -b 127.0.0.1:8000 "src.app:create_app()"
