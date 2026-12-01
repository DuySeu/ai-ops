from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg import AsyncConnection

from aiops.config.projects import PolicyConfig
from aiops.core.models import Level
from aiops.maintenance import apply_retention, resolve_stale, run_digests
from aiops.processing import ingest_events
from tests.factories import make_event

T0 = datetime(2026, 11, 30, tzinfo=UTC)


# Payloads of the queued digest rows, oldest first
async def digest_payloads(conn: AsyncConnection[Any]) -> list[dict[str, Any]]:
    cur = await conn.execute("SELECT payload FROM alerts_outbox WHERE kind = 'digest' ORDER BY id")
    return [row[0] for row in await cur.fetchall()]


# Status of every issue, by id
async def issue_statuses(conn: AsyncConnection[Any]) -> list[str]:
    cur = await conn.execute("SELECT status FROM issues ORDER BY id")
    return [row[0] for row in await cur.fetchall()]


# Project id of every stored event, by id
async def event_projects(conn: AsyncConnection[Any]) -> list[str]:
    cur = await conn.execute("SELECT project_id FROM events ORDER BY id")
    return [row[0] for row in await cur.fetchall()]


async def test_digest_lists_pending_and_respects_interval(conn, project, projects):
    # One NEW event and three repeats leave pending_count 3
    await ingest_events(conn, [make_event(source_id=str(i)) for i in range(4)], projects, T0)
    assert await run_digests(conn, projects, T0) == 1
    [payload] = await digest_payloads(conn)
    assert payload["project_id"] == "p1"
    [issue] = payload["issues"]
    assert (issue["new_count"], issue["total_count"]) == (3, 4)
    assert issue["service"] == "ai-trip-api/worker" and issue["title"]
    assert datetime.fromisoformat(issue["last_seen"]) == T0

    # Nothing pending -> no digest
    later = T0 + timedelta(minutes=10)
    assert await run_digests(conn, projects, later) == 0

    # New repeats 10 minutes later wait for the 30-minute interval
    await ingest_events(conn, [make_event(source_id="5")], projects, later)
    assert await run_digests(conn, projects, later) == 0
    assert await run_digests(conn, projects, T0 + timedelta(minutes=30)) == 1
    assert len(await digest_payloads(conn)) == 2


async def test_resolve_after_24h(conn, project, projects):
    await ingest_events(conn, [make_event(source_id="1")], projects, T0)
    assert await resolve_stale(conn, projects, T0 + timedelta(hours=23)) == 0
    assert await issue_statuses(conn) == ["open"]
    assert await resolve_stale(conn, projects, T0 + timedelta(hours=25)) == 1
    assert await issue_statuses(conn) == ["resolved"]


async def test_retention_is_per_project(conn, project, project2, projects):
    configs = {
        **projects,
        "p1": projects["p1"].model_copy(update={"policy": PolicyConfig(retention_days=1)}),
    }
    now = T0 + timedelta(days=2)
    events = [
        make_event(project_id=pid, source_id=pid, level=Level.WARNING, timestamp=T0)
        for pid in ("p1", "p2")
    ]
    await ingest_events(conn, events, configs, T0)

    assert await apply_retention(conn, configs, now) == 1
    assert await event_projects(conn) == ["p2"]
