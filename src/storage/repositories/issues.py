"""Issues: group repeated errors, track pending repeats, resolve and retire them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from psycopg import AsyncConnection
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from aiops.core.models import LogEvent
from aiops.storage.db import QUERIES_DIR, load_queries

QUERIES = load_queries(QUERIES_DIR / "issues.sql")


# The fields of an issue the pipeline and digest need
@dataclass(frozen=True)
class IssueRow:
    id: int
    status: Literal["open", "resolved"]
    count: int
    pending_count: int
    first_seen: datetime
    last_seen: datetime
    title: str
    service: str


# The project's issue with this fingerprint, None if there is none yet
async def get_issue(
    conn: AsyncConnection[Any], project_id: str, fingerprint: str
) -> IssueRow | None:
    params = {"project_id": project_id, "fingerprint": fingerprint}
    async with conn.cursor(row_factory=class_row(IssueRow)) as cur:
        await cur.execute(QUERIES["get_issue"], params)
        return await cur.fetchone()


# Open a new issue from its first event; return its id, or the existing one if another worker won
async def create_issue(
    conn: AsyncConnection[Any], project_id: str, fingerprint: str, event: LogEvent, title: str
) -> int:
    if event.project_id != project_id:
        raise ValueError(f"event of {event.project_id!r} given for project {project_id!r}")
    params = {
        "project_id": project_id,
        "fingerprint": fingerprint,
        "environment": event.environment,
        "service": event.service,
        "title": title,
        "level": int(event.level),
        "ts": event.timestamp,
        "last_event": Jsonb(event.model_dump(mode="json")),
    }
    cur = await conn.execute(QUERIES["create_issue"], params)
    row = await cur.fetchone()
    if row is not None:
        return int(row[0])

    # Lost the race: ON CONFLICT waited for the winner to commit, so a new statement sees its row
    existing = await get_issue(conn, project_id, fingerprint)
    assert existing is not None  # the conflicting row is committed and visible
    return existing.id


# Count another event of the issue; reopen it, or leave the repeat pending for the digest
async def record_repeat(
    conn: AsyncConnection[Any], project_id: str, issue_id: int, event: LogEvent, *, reopen: bool
) -> None:
    params = {
        "project_id": project_id,
        "id": issue_id,
        "ts": event.timestamp,
        "last_event": Jsonb(event.model_dump(mode="json")),
        "reopen": reopen,
    }
    await conn.execute(QUERIES["record_repeat"], params)


# The project's issues with pending repeats, their pending_count reset to 0 in the same statement
async def take_pending(conn: AsyncConnection[Any], project_id: str) -> list[IssueRow]:
    async with conn.cursor(row_factory=class_row(IssueRow)) as cur:
        await cur.execute(QUERIES["take_pending"], {"project_id": project_id})
        return await cur.fetchall()


# Resolve the project's open issues not seen since `before`; return how many
async def resolve_stale(conn: AsyncConnection[Any], project_id: str, before: datetime) -> int:
    params = {"project_id": project_id, "before": before}
    return (await conn.execute(QUERIES["resolve_stale"], params)).rowcount


# Delete the project's resolved issues not seen since `before`; return how many
async def delete_resolved_older_than(
    conn: AsyncConnection[Any], project_id: str, before: datetime
) -> int:
    params = {"project_id": project_id, "before": before}
    return (await conn.execute(QUERIES["delete_resolved_older_than"], params)).rowcount
