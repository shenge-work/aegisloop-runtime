.PHONY: setup test lint run matrix

setup:
	python3 -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/pip install -e ".[dev]"

test:
	.venv/bin/pytest

lint:
	.venv/bin/ruff check src benchmark tests
	.venv/bin/ruff format --check src benchmark tests

run:
	.venv/bin/uvicorn aegisloop.api.app:create_app --factory --reload

matrix:
	PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.matrix
