.PHONY: setup test lint run matrix benchmark benchmark-live benchmark-agent check-provider demo soak soak-single scan env db-up db-url migrate

PY := .venv/bin/python

setup:
	uv venv .venv --python 3.12
	uv pip install --python $(PY) -e ".[dev,local-db]"

env:
	scripts/check-env.sh

test:
	$(PY) -m pytest

lint:
	.venv/bin/ruff check src benchmark demo tests scripts
	.venv/bin/ruff format --check src benchmark demo tests scripts

run:
	$(PY) -m uvicorn aegisloop.api.app:create_app --factory --reload

matrix:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.matrix

# Deterministic calibration run: proves the pipeline, not model quality.
benchmark:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.execute --repetitions 1

# Real model through an OpenAI-compatible relay. Needs LLM_API_KEY.
check-provider:
	PYTHONPATH=src:. $(PY) scripts/check_provider.py --prompt "Reply with pong"

benchmark-live:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.live --repetitions 1

benchmark-agent:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.live_agent

# Real worker processes against the local PostgreSQL: five shots, no clicks.
demo:
	PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" $(PY) -m demo.run_demo

# One worker killed with SIGKILL from outside: lease expires, reaper resumes it.
kill-demo:
	PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" $(PY) -m demo.external_kill

# 30 minutes of real tasks with periodic crashes, races and duplicate deliveries.
soak:
	PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" $(PY) scripts/soak.py --minutes 30

# One task continuously above 30 minutes with a long lease and periodic heartbeats.
soak-single:
	PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" $(PY) scripts/soak_single_task.py --minutes 31 --step-seconds 75

# Secrets, local paths and private identifiers, current tree and history.
scan:
	$(PY) scripts/scan_public.py --history

# Embedded PostgreSQL + pgvector; no Docker or Homebrew required.
db-up:
	$(PY) scripts/dev_db.py

db-url:
	@$(PY) scripts/dev_db.py --url-only

migrate:
	DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" .venv/bin/alembic upgrade head
