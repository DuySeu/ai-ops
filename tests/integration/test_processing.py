from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg import AsyncConnection

from aiops.config.projects import ProjectConfig
from aiops.core.fingerprint import fingerprint
from aiops.core.models import Level
from aiops.processing import ingest_events
from aiops.sources.fly.client import FlyLogLine
from aiops.sources.fly.parser import parse_fly_line
from aiops.storage.repositories import issues
from tests.factories import info_with, make_event

T0 = datetime(2026, 11, 30, tzinfo=UTC)


# Kind, channel and payload of every outbox row, by id
async def outbox_rows(conn: AsyncConnection[Any]) -> list[tuple[Any, ...]]:
    cur = await conn.execute("SELECT kind, channel, payload FROM alerts_outbox ORDER BY id")
    return await cur.fetchall()


# Number of stored events
async def event_count(conn: AsyncConnection[Any]) -> int:
    cur = await conn.execute("SELECT count(*) FROM events")
    row = await cur.fetchone()
    assert row is not None
    return int(row[0])


async def test_burst_of_identical_errors_enqueues_one_alert(conn, project, projects):
    evs = [make_event(source_id=str(i)) for i in range(50)]
    r = await ingest_events(conn, evs, projects, T0)
    assert (r.stored, r.alerts) == (50, 1)
    issue = await issues.get_issue(conn, "p1", fingerprint(evs[0]))
    assert issue is not None and issue.pending_count == 49


async def test_new_alert_payload(conn, project, projects):
    stack = "\n".join(f"line {i}" for i in range(80))
    e = make_event(
        source_id="1",
        environment="production",
        instance="i1",
        region="sin",
        hint="fly logs -a app",
        context={"trip_id": "t1"},
        exception=info_with(stacktrace=stack),
    )
    await ingest_events(conn, [e], projects, T0)
    [(kind, channel, payload)] = await outbox_rows(conn)
    issue = await issues.get_issue(conn, "p1", fingerprint(e))
    assert issue is not None
    assert (kind, channel) == ("new", "gmail")
    assert payload["level"] == "ERROR" and payload["issue_id"] == issue.id
    assert payload["count"] == 1 and payload["first_seen"] == payload["last_seen"]
    assert payload["hint"] == "fly logs -a app" and payload["context"] == {"trip_id": "t1"}
    assert payload["exception"]["stacktrace"].splitlines() == [f"line {i}" for i in range(30, 80)]


async def test_duplicate_source_id_is_ignored(conn, project, projects):
    e = make_event(source_id="x")
    await ingest_events(conn, [e], projects, T0)
    r = await ingest_events(conn, [e], projects, T0)
    assert (r.stored, r.duplicates, r.alerts) == (0, 1, 0)
    issue = await issues.get_issue(conn, "p1", fingerprint(e))
    assert issue is not None and (issue.count, issue.pending_count) == (1, 0)
    assert len(await outbox_rows(conn)) == 1


async def test_duplicate_of_first_event_rolls_back_new_issue(conn, project, projects):
    # The event was stored before its issue existed (e.g. issue retired), so the duplicate
    # must not leave a fresh issue or alert behind
    e = make_event(source_id="x")
    await ingest_events(conn, [e.model_copy(update={"level": Level.WARNING})], projects, T0)
    r = await ingest_events(conn, [e], projects, T0)
    assert (r.stored, r.duplicates, r.alerts) == (0, 1, 0)
    assert await issues.get_issue(conn, "p1", fingerprint(e)) is None
    assert await outbox_rows(conn) == []


async def test_resolved_issue_reopens(conn, project, projects):
    first = make_event(source_id="1")
    await ingest_events(conn, [first], projects, T0)
    assert await issues.resolve_stale(conn, "p1", T0 + timedelta(hours=25)) == 1

    later = make_event(source_id="2", timestamp=T0 + timedelta(hours=26))
    r = await ingest_events(conn, [later], projects, T0 + timedelta(hours=26))
    assert (r.stored, r.alerts) == (1, 1)
    issue = await issues.get_issue(conn, "p1", fingerprint(first))
    assert issue is not None and (issue.status, issue.count, issue.pending_count) == ("open", 2, 0)
    rows = await outbox_rows(conn)
    assert [(kind, payload["count"]) for kind, _, payload in rows] == [("new", 1), ("reopened", 2)]
    reopened = rows[1][2]
    assert datetime.fromisoformat(reopened["first_seen"]) == T0
    assert datetime.fromisoformat(reopened["last_seen"]) == later.timestamp


async def test_warning_stored_without_issue_or_alert(conn, project, projects):
    e = make_event(source_id="w", level=Level.WARNING)
    r = await ingest_events(conn, [e], projects, T0)
    assert (r.stored, r.duplicates, r.alerts) == (1, 0, 0)
    assert await issues.get_issue(conn, "p1", fingerprint(e)) is None
    assert await outbox_rows(conn) == []
    cur = await conn.execute("SELECT issue_id FROM events")
    assert await cur.fetchall() == [(None,)]


async def test_info_and_ignored_events_are_not_stored(conn, project, projects):
    config = {**projects["p1"].model_dump(mode="json"), "ignore": [{"message_regex": "noise"}]}
    ignoring = {"p1": ProjectConfig.model_validate(config)}
    evs = [make_event(source_id="1", level=Level.INFO), make_event(source_id="2", message="noise")]
    r = await ingest_events(conn, evs, ignoring, T0)
    assert (r.stored, r.alerts) == (0, 0)
    assert await event_count(conn) == 0


async def test_unknown_project_is_skipped(conn, project, projects):
    r = await ingest_events(conn, [make_event(project_id="nope", source_id="1")], projects, T0)
    assert (r.stored, r.duplicates, r.alerts) == (0, 0, 0)
    assert await event_count(conn) == 0


async def test_duplicate_inside_caller_transaction_rolls_back_only_itself(conn, project, projects):
    e = make_event(source_id="x")
    async with conn.transaction():
        r = await ingest_events(conn, [e, e], projects, T0)
    assert (r.stored, r.duplicates, r.alerts) == (1, 1, 1)
    issue = await issues.get_issue(conn, "p1", fingerprint(e))
    assert issue is not None and (issue.count, issue.pending_count) == (1, 0)


async def test_line_with_nul_bytes_is_stored(conn, project, projects):
    line = FlyLogLine(
        id="nul",
        timestamp=T0,
        message='{"level": "ERROR", "msg": "a\u0000b", "ctx": {"k": "\u0000"}}',
        level="info",
        instance=None,
        region=None,
        provider="app",
        process_group=None,
    )
    event = parse_fly_line(line, project_id="p1", environment="production", app="api")
    r = await ingest_events(conn, [event], projects, T0)
    assert (r.stored, r.alerts) == (1, 1)
