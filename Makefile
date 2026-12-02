.PHONY: setup test lint run matrix env db-up db-url migrate

PY := .venv/bin/python

setup:
	uv venv .venv --python 3.12
	uv pip install --python $(PY) -e ".[dev,local-db]"

env:
	scripts/check-env.sh

test:
	$(PY) -m pytest

lint:
	.venv/bin/ruff check src benchmark tests scripts
	.venv/bin/ruff format --check src benchmark tests scripts

run:
	$(PY) -m uvicorn aegisloop.api.app:create_app --factory --reload

matrix:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.matrix

# Embedded PostgreSQL + pgvector; no Docker or Homebrew required.
db-up:
	$(PY) scripts/dev_db.py

db-url:
	@$(PY) scripts/dev_db.py --url-only

migrate:
	DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" .venv/bin/alembic upgrade head
