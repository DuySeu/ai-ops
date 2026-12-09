"""Source cursors: where each pull source left off."""

from __future__ import annotations

from typing import Any

from psycopg import AsyncConnection

from aiops.storage.db import QUERIES_DIR, load_queries

QUERIES = load_queries(QUERIES_DIR / "cursors.sql")


# The stored cursor, None before the first pull
async def get_cursor(
    conn: AsyncConnection[Any], project_id: str, source: str, key: str
) -> str | None:
    params = {"project_id": project_id, "source": source, "key": key}
    cur = await conn.execute(QUERIES["get_cursor"], params)
    row = await cur.fetchone()
    return None if row is None else str(row[0])


# Store the cursor, replacing any earlier one
async def set_cursor(
    conn: AsyncConnection[Any], project_id: str, source: str, key: str, cursor: str
) -> None:
    params = {"project_id": project_id, "source": source, "key": key, "cursor": cursor}
    await conn.execute(QUERIES["set_cursor"], params)
