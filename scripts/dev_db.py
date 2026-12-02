#!/usr/bin/env python3
"""Start an embedded PostgreSQL (with pgvector) for local development.

This is the zero-dependency alternative to Docker Compose on machines without a
container runtime or Homebrew. It runs a real PostgreSQL server from the
`pgserver` wheel, so migrations, transactions and the `vector` extension behave
the same as in production.

Usage:
    python scripts/dev_db.py                 # start and print connection info
    python scripts/dev_db.py --url-only      # print only the SQLAlchemy URL
    python scripts/dev_db.py --sql "select 1"

The data directory defaults to `.dev/pgdata` and is reused across runs.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import asyncpg
import pgserver

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = ROOT / ".dev" / "pgdata"
DATABASE_NAME = "aegisloop"


def ensure_database(server: pgserver.PostgresServer) -> None:
    databases = server.psql("SELECT datname FROM pg_database;")
    if DATABASE_NAME not in databases:
        server.psql(f'CREATE DATABASE "{DATABASE_NAME}";')


def pgvector_uri(server: pgserver.PostgresServer) -> str:
    return server.get_uri(DATABASE_NAME)


def sqlalchemy_url(server: pgserver.PostgresServer) -> str:
    socket_dir = server.get_uri().split("host=", 1)[1]
    return f"postgresql+asyncpg://postgres@/{DATABASE_NAME}?host={socket_dir}"


async def enable_vector(uri: str) -> str:
    conn = await asyncpg.connect(uri)
    try:
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        return await conn.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    finally:
        await conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Start embedded PostgreSQL for AegisLoop")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--url-only", action="store_true")
    parser.add_argument("--sql", help="Run a SQL statement against the AegisLoop database")
    args = parser.parse_args()

    args.data_dir.mkdir(parents=True, exist_ok=True)
    # Keep the server running after this script exits so the API, Alembic and
    # test runs in other processes can share the same instance.
    server = pgserver.get_server(args.data_dir, cleanup_mode=None)
    ensure_database(server)
    vector_version = asyncio.run(enable_vector(pgvector_uri(server)))

    if args.sql:
        print(server.psql(args.sql))
        return 0

    url = sqlalchemy_url(server)
    if args.url_only:
        print(url)
        return 0

    version_line = server.psql("SELECT version();").strip().splitlines()[2].strip()
    print(f"PostgreSQL: {version_line}")
    print(f"pgvector: {vector_version}")
    print(f"Data directory: {args.data_dir}")
    print("\nExport before running the API, migrations or tests:")
    print(f'  export DATABASE_URL="{url}"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
