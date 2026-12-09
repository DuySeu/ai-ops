"""Events: store each log event once, drop old ones."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from aiops.core.models import LogEvent
from aiops.storage.db import QUERIES_DIR, load_queries

QUERIES = load_queries(QUERIES_DIR / "events.sql")
# LogEvent fields without a column of their own, kept in events.meta
META_FIELDS = {"instance", "region", "logger", "file", "line", "function", "hint", "platform_kind"}


# Store an event; None when its (project_id, source, source_id) was already stored
async def insert_event(
    conn: AsyncConnection[Any], event: LogEvent, issue_id: int | None
) -> int | None:
    params = {
        "project_id": event.project_id,
        "issue_id": issue_id,
        "source": event.source,
        "source_id": event.source_id,
        "environment": event.environment,
        "service": event.service,
        "ts": event.timestamp,
        "level": int(event.level),
        "message": event.message,
        "exception": None if event.exception is None else Jsonb(event.exception.model_dump()),
        "context": Jsonb(event.context),
        "meta": Jsonb(event.model_dump(mode="json", include=META_FIELDS, exclude_none=True)),
        "raw": event.raw,
    }
    cur = await conn.execute(QUERIES["insert_event"], params)
    row = await cur.fetchone()
    return None if row is None else int(row[0])


# Delete the project's events older than `before`; return how many
async def delete_older_than(conn: AsyncConnection[Any], project_id: str, before: datetime) -> int:
    params = {"project_id": project_id, "before": before}
    return (await conn.execute(QUERIES["delete_older_than"], params)).rowcount
