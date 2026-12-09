"""Health state: consecutive probe failures and down status per checked URL."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import class_row

from aiops.storage.db import QUERIES_DIR, load_queries

QUERIES = load_queries(QUERIES_DIR / "health_state.sql")


# Probe state of one URL
@dataclass(frozen=True)
class HealthRow:
    project_id: str
    url: str
    environment: str
    consecutive_failures: int
    is_down: bool
    first_failure_at: datetime | None
    last_checked_at: datetime | None


# Lock the URL's state row for this transaction, creating a healthy one on the first probe
async def lock(
    conn: AsyncConnection[Any], project_id: str, url: str, environment: str
) -> HealthRow:
    params = {"project_id": project_id, "url": url, "environment": environment}
    await conn.execute(QUERIES["ensure"], params)
    async with conn.cursor(row_factory=class_row(HealthRow)) as cur:
        await cur.execute(QUERIES["get_for_update"], params)
        row = await cur.fetchone()
    assert row is not None  # ensured above, and rows are only deleted with their project
    return row


# Insert or replace the URL's state
async def save(conn: AsyncConnection[Any], row: HealthRow) -> None:
    await conn.execute(QUERIES["save"], asdict(row))
