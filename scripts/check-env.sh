#!/usr/bin/env bash
# AegisLoop environment preflight.
# Exit code 0 = ready for development, 1 = blocked.
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BLOCKERS=0
WARNINGS=0

ok()   { printf '  [ok]      %s\n' "$1"; }
warn() { printf '  [optional] %s\n' "$1"; WARNINGS=$((WARNINGS + 1)); }
fail() { printf '  [blocked] %s\n' "$1"; BLOCKERS=$((BLOCKERS + 1)); }

echo "AegisLoop environment check"
echo "root: $ROOT"
echo

echo "Runtime"
PY="$ROOT/.venv/bin/python"
if [ -x "$PY" ]; then
  PYVER="$("$PY" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  if "$PY" -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3, 12) else 1)'; then
    ok "project interpreter ${PYVER} ($PY)"
  else
    fail "project interpreter ${PYVER} is below 3.12"
  fi
else
  fail "missing .venv; run: uv venv .venv && uv pip install -e '.[dev]'"
fi

echo
echo "Python dependencies"
if [ -x "$PY" ]; then
  for mod in fastapi pydantic settings sqlalchemy asyncpg alembic; do
    case "$mod" in
      settings) import="pydantic_settings" ;;
      *) import="$mod" ;;
    esac
    if "$PY" -c "import $import" 2>/dev/null; then
      ok "$import"
    else
      fail "cannot import $import; run: uv pip install -e '.[dev]'"
    fi
  done
  if "$PY" -c "import pgserver" 2>/dev/null; then
    ok "pgserver (embedded PostgreSQL + pgvector)"
  else
    warn "pgserver unavailable (Python 3.13+ has no wheel); use Docker Compose or an external PostgreSQL"
  fi
fi

echo
echo "Database"
if [ -n "${DATABASE_URL:-}" ]; then
  ok "DATABASE_URL is set"
  if [ -x "$PY" ]; then
    if "$PY" -c "
import asyncio, os
from sqlalchemy.ext.asyncio import create_async_engine
async def main():
    engine = create_async_engine(os.environ['DATABASE_URL'])
    async with engine.connect() as conn:
        await conn.execute(__import__('sqlalchemy').text('select 1'))
    await engine.dispose()
asyncio.run(main())
" 2>/dev/null; then
      ok "DATABASE_URL accepts a live connection"
    else
      fail "DATABASE_URL is set but unreachable"
    fi
  fi
else
  warn "DATABASE_URL not set; API still runs with the in-memory adapter"
fi

echo
echo "Optional infrastructure"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  ok "docker daemon reachable (docker compose available)"
else
  warn "docker daemon unavailable; use: make db-up (embedded PostgreSQL)"
fi

for key in DEEPSEEK_API_KEY ANTHROPIC_API_KEY; do
  if [ -n "${!key:-}" ]; then
    ok "$key is set"
  else
    warn "$key is not set; real-model benchmark runs will be skipped"
  fi
done

echo
if [ "$BLOCKERS" -gt 0 ]; then
  echo "Result: BLOCKED ($BLOCKERS blocker(s), $WARNINGS optional)"
  exit 1
fi
echo "Result: READY ($WARNINGS optional item(s) missing)"
