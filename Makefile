.PHONY: setup test lint run matrix benchmark benchmark-live benchmark-agent check-provider cost-gate recompute-stats check-bailian check-modelscope benchmark-bailian demo soak soak-single scan env db-up db-url migrate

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
	PYTHONPATH=src:. $(PY) -m benchmark.runners.execute --repeat 3

# Real model through an OpenAI-compatible endpoint. Presets pick the key env.
# Bailian (DashScope) is the default benchmark provider.
check-provider:
	PYTHONPATH=src:. $(PY) scripts/check_provider.py --prompt "Reply with pong"

# Probe every planned model, then project the full-grid cost band. Stops on quota.
cost-gate:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.cost_gate --historical benchmark/results/matrix-live-32.json

# Recompute mean / bootstrap CI / cost table from raw JSON:
#   make recompute-stats INPUT=benchmark/results/dev-run.json MODE=calibration
recompute-stats:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.recompute --input $(INPUT) --mode $(MODE) \
		--output-json docs/evidence/raw/stats-$(MODE).json --output-md docs/evidence/raw/stats-$(MODE).md

check-bailian:
	PYTHONPATH=src:. $(PY) scripts/check_provider.py --provider bailian --prompt "Reply with pong"

# ModelScope API-Inference is free but non-commercial and has no SLA: smoke only,
# never an evidence source.
check-modelscope:
	PYTHONPATH=src:. $(PY) scripts/check_provider.py --provider modelscope --prompt "Reply with pong"

benchmark-live:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.live --repetitions 1

benchmark-bailian:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.live_agent --provider bailian

benchmark-agent:
	PYTHONPATH=src:. $(PY) -m benchmark.runners.live_agent

# Real worker processes against the local PostgreSQL: five shots, no clicks.
demo:
	PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" $(PY) -m demo.run_demo

# One worker killed with SIGKILL from outside: lease expires, reaper resumes it.
kill-demo:
	PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" $(PY) -m demo.external_kill

# 演示录屏授权只读探测：屏幕录制 / 麦克风 / 终端自动化，不弹窗、不绕过。
check-demo-perms:
	$(PY) scripts/check_demo_permissions.py

# Dry-run：真实连库跑五镜头 + external-kill，事件逐条上屏，落 transcript 与 manifest；不录屏幕。
demo-video-dryrun:
	PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" $(PY) -m demo.recorder --mode dry-run

# 正式录制：三类授权就绪后开录真实终端会话，再装配正片与竖版；未授权时拒绝开录。
demo-video:
	PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$$($(PY) scripts/dev_db.py --url-only)" $(PY) -m demo.recorder --mode capture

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
