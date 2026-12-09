"""Postgres access: named SQL queries, migrations, the connection pool.

Use `async with pool.connection() as conn:` for a unit of work: it commits when the block ends
and rolls back if it raises.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

ROOT = Path(__file__).resolve().parents[2]
QUERIES_DIR = ROOT / "sql" / "queries"
MIGRATIONS_DIR = ROOT / "sql" / "migrations"
NAME_LINE = re.compile(r"^--\s*name:\s*(\w+)\s*$", re.MULTILINE)
# Any fixed number; serializes concurrent runs (api and worker starting together)
LOCK_ID = 7_420_101

logger = logging.getLogger(__name__)


# Split a file into {name: sql} on "-- name: <query_name>" header lines
def load_queries(path: Path) -> Mapping[str, str]:
    text = path.read_text(encoding="utf-8")
    parts = NAME_LINE.split(text)

    # parts = [before_first_name, name1, body1, name2, body2, ...]
    if parts[0].strip():
        raise ValueError(f"{path}: SQL found before the first '-- name:' line")

    queries: dict[str, str] = {}
    for name, body in zip(parts[1::2], parts[2::2], strict=True):
        if name in queries:
            raise ValueError(f"{path}: duplicate query name {name!r}")
        if not body.strip():
            raise ValueError(f"{path}: query {name!r} is empty")
        queries[name] = body.strip()
    return queries


# Apply every migration not yet recorded; return the versions applied
async def apply_migrations(conn: AsyncConnection[Any], migrations_dir: Path) -> list[str]:
    applied: list[str] = []
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        cur = await conn.execute("SELECT version FROM schema_migrations")
        done = {row[0] for row in await cur.fetchall()}

        # Each file runs inside a savepoint so a failure leaves nothing half-applied
        for path in sorted(migrations_dir.glob("*.sql")):
            if path.stem in done:
                continue
            async with conn.transaction():
                await conn.execute(path.read_text(encoding="utf-8"))
                await conn.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,)
                )
            applied.append(path.stem)
            logger.info("applied migration %s", path.stem)
    return applied


# Open the shared pool; the caller closes it on shutdown
async def open_pool(
    database_url: str, max_size: int = 10
) -> AsyncConnectionPool[AsyncConnection[Any]]:
    pool: AsyncConnectionPool[AsyncConnection[Any]] = AsyncConnectionPool(
        database_url, min_size=1, max_size=max_size, open=False
    )
    await pool.open()
    return pool
