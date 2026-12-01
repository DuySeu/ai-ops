"""Apply sql/migrations/*.sql in order, each once, recording them in schema_migrations.

Run from the repo root: PYTHONPATH=src uv run python scripts/migrate.py (reads DATABASE_URL from
the environment or .env).
"""

from __future__ import annotations

import asyncio
import logging

import psycopg

from aiops.settings import load_settings
from aiops.storage.db import MIGRATIONS_DIR, apply_migrations

logger = logging.getLogger(__name__)


# Migrate the database named by DATABASE_URL
async def main() -> None:
    database_url = load_settings().database_url
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as conn:
        versions = await apply_migrations(conn, MIGRATIONS_DIR)
    logger.info("%d migration(s) applied", len(versions))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # psycopg async cannot run on Windows' default ProactorEventLoop
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
