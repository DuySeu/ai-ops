from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from aiops.core.models import Alert, AlertKind
from aiops.storage.db import MIGRATIONS_DIR, apply_migrations
from aiops.storage.repositories import cursors, events, health_state, issues, outbox, projects
from tests.factories import make_event

T0 = datetime(2026, 11, 30, tzinfo=UTC)


# One alert for p1 with an empty payload
def alert(kind: AlertKind = AlertKind.NEW, project_id: str = "p1") -> Alert:
    return Alert(project_id=project_id, kind=kind, payload={})


# Claim every due row in its own transaction, as the dispatcher does
async def claim(conn: AsyncConnection[TupleRow], now: datetime) -> list[outbox.OutboxRow]:
    async with conn.transaction():
        return await outbox.claim_due(conn, now)


# Status and error of every outbox row, by id
async def outbox_states(conn: AsyncConnection[TupleRow]) -> list[tuple[Any, ...]]:
    cur = await conn.execute("SELECT status, attempts, error FROM alerts_outbox ORDER BY id")
    return await cur.fetchall()


async def test_migrations_are_idempotent(conn):
    assert await apply_migrations(conn, MIGRATIONS_DIR) == []


async def test_insert_event_dedupes_source_id(conn, project):
    e = make_event(source="fly", source_id="abc")
    assert await events.insert_event(conn, e, None) is not None
    assert await events.insert_event(conn, e, None) is None


async def test_take_pending_resets(conn, project):
    iid = await issues.create_issue(conn, "p1", "fp", make_event(), "t")
    await issues.record_repeat(conn, "p1", iid, make_event(), reopen=False)
    assert [r.pending_count for r in await issues.take_pending(conn, "p1")] == [1]
    assert await issues.take_pending(conn, "p1") == []


async def test_insert_event_keeps_meta(conn, project):
    e = make_event(instance="i1", region="sin", line=7, platform_kind="oom")
    event_id = await events.insert_event(conn, e, None)
    cur = await conn.execute("SELECT meta FROM events WHERE id = %s", (event_id,))
    assert await cur.fetchone() == (
        {"instance": "i1", "region": "sin", "line": 7, "platform_kind": "oom"},
    )


async def test_create_issue_twice_returns_same_id(conn, project):
    first = await issues.create_issue(conn, "p1", "fp", make_event(), "t")
    assert await issues.create_issue(conn, "p1", "fp", make_event(), "other") == first
    issue = await issues.get_issue(conn, "p1", "fp")
    assert issue is not None and (issue.title, issue.count) == ("t", 1)


async def test_out_of_order_repeat_keeps_latest(conn, project):
    iid = await issues.create_issue(conn, "p1", "fp", make_event(timestamp=T0, message="new"), "t")
    old = make_event(timestamp=T0 - timedelta(hours=1), message="old")
    await issues.record_repeat(conn, "p1", iid, old, reopen=False)

    cur = await conn.execute("SELECT count, last_seen, last_event->>'message' FROM issues")
    assert await cur.fetchone() == (2, T0, "new")


async def test_issue_is_scoped_by_project(conn, project, project2):
    await issues.create_issue(conn, "p1", "fp", make_event(), "t")
    assert await issues.get_issue(conn, "p2", "fp") is None


async def test_resolve_stale_then_reopen(conn, project):
    iid = await issues.create_issue(conn, "p1", "fp", make_event(timestamp=T0), "t")
    assert await issues.resolve_stale(conn, "p1", T0 + timedelta(hours=24)) == 1
    resolved = await issues.get_issue(conn, "p1", "fp")
    assert resolved is not None and resolved.status == "resolved"

    later = make_event(timestamp=T0 + timedelta(days=2))
    await issues.record_repeat(conn, "p1", iid, later, reopen=True)
    reopened = await issues.get_issue(conn, "p1", "fp")
    assert reopened is not None
    assert (reopened.status, reopened.count, reopened.pending_count) == ("open", 2, 0)
    assert reopened.last_seen == later.timestamp


async def test_claim_due_skips_future_and_locked(conn, pool, project):
    now = T0
    await outbox.enqueue(conn, alert(), ["gmail"], now)
    await outbox.enqueue(conn, alert(AlertKind.DOWN), ["gmail"], now)
    [future] = [r for r in await claim(conn, now) if r.kind is AlertKind.DOWN]
    await outbox.mark_retry(conn, future.id, now + timedelta(hours=1), "smtp down")

    # The due row is locked by this transaction, so a second connection claims nothing
    async with conn.transaction():
        claimed = await outbox.claim_due(conn, now)
        assert [(r.kind, r.channel, r.attempts) for r in claimed] == [(AlertKind.NEW, "gmail", 0)]
        async with pool.connection() as other:
            # A regression to plain FOR UPDATE fails here instead of hanging
            await other.execute("SET lock_timeout = '1s'")
            assert await outbox.claim_due(other, now) == []


async def test_claim_due_requires_transaction(conn, project):
    with pytest.raises(RuntimeError):
        await outbox.claim_due(conn, T0)


async def test_sent_count_excludes_cap_notice(conn, project, project2):
    now = T0
    await outbox.enqueue(conn, alert(), ["gmail"], now)
    await outbox.enqueue(conn, alert(AlertKind.CAP_REACHED), ["gmail"], now)
    await outbox.enqueue(conn, alert(project_id="p2"), ["gmail"], now)
    for row in await claim(conn, now):
        await outbox.mark_sent(conn, row.id, now)

    since = now - timedelta(minutes=1)
    assert await outbox.sent_count_since(conn, "p1", "gmail", since) == 1
    assert await outbox.sent_count_since(conn, None, "gmail", since) == 2
    assert await outbox.sent_count_since(conn, "p1", "gmail", now + timedelta(minutes=1)) == 0
    assert await outbox.cap_notice_sent_since(conn, "p1", "gmail", since)
    assert not await outbox.cap_notice_sent_since(conn, "p2", "gmail", since)


async def test_cap_notice_counts_while_pending(conn, project):
    await outbox.enqueue(conn, alert(AlertKind.CAP_REACHED), ["gmail"], T0)
    assert await outbox.cap_notice_sent_since(conn, "p1", "gmail", T0)
    assert not await outbox.cap_notice_sent_since(conn, "p1", "gmail", T0 + timedelta(seconds=1))


async def test_mark_failed_and_dropped(conn, project):
    await outbox.enqueue(conn, alert(), ["gmail"], T0)
    await outbox.enqueue(conn, alert(AlertKind.DIGEST), ["gmail"], T0)
    failed, dropped = await claim(conn, T0)
    await outbox.mark_failed(conn, failed.id, "auth error")
    await outbox.mark_dropped(conn, dropped.id, "global cap")

    assert await outbox_states(conn) == [("failed", 1, "auth error"), ("dropped", 0, "global cap")]
    assert await claim(conn, T0 + timedelta(days=1)) == []


async def test_retention_deletes(conn, project, project2):
    before = T0 + timedelta(days=1)

    # Events: only p1's old one goes
    await events.insert_event(conn, make_event(timestamp=T0), None)
    await events.insert_event(conn, make_event(timestamp=before), None)
    await events.insert_event(conn, make_event(project_id="p2", timestamp=T0), None)
    assert await events.delete_older_than(conn, "p1", before) == 1
    assert await events.delete_older_than(conn, "p1", before) == 0

    # Issues: only resolved and old ones go, and their events keep a null issue_id
    stale = await issues.create_issue(conn, "p1", "stale", make_event(timestamp=T0), "t")
    await issues.create_issue(conn, "p1", "open", make_event(timestamp=T0), "t")
    await events.insert_event(conn, make_event(timestamp=before, source_id="x"), stale)
    await conn.execute("UPDATE issues SET status = 'resolved' WHERE id = %s", (stale,))
    assert await issues.delete_resolved_older_than(conn, "p1", before) == 1
    assert await issues.get_issue(conn, "p1", "open") is not None
    cur = await conn.execute("SELECT issue_id FROM events WHERE source_id = 'x'")
    assert await cur.fetchone() == (None,)

    # Outbox: finished old rows go, pending and recent ones stay
    await outbox.enqueue(conn, alert(), ["gmail"], T0)
    await outbox.enqueue(conn, alert(AlertKind.DIGEST), ["gmail"], T0)
    await outbox.enqueue(conn, alert(project_id="p2"), ["gmail"], before)
    sent = (await claim(conn, T0))[0]
    await outbox.mark_sent(conn, sent.id, T0)
    assert await outbox.delete_finished_older_than(conn, before) == 1
    assert [s for s, _, _ in await outbox_states(conn)] == ["pending", "pending"]


async def test_kind_check_constraint(conn, project):
    with pytest.raises(psycopg.errors.CheckViolation):
        await conn.execute(
            "INSERT INTO alerts_outbox (project_id, channel, kind, payload) "
            "VALUES ('p1','gmail','bogus','{}')"
        )


async def test_last_digest_at_roundtrip(conn, project):
    assert await projects.get_last_digest_at(conn, "p1") is None
    await projects.set_last_digest_at(conn, "p1", T0)
    assert await projects.get_last_digest_at(conn, "p1") == T0


async def test_cursor_and_health_state_roundtrip(conn, project):
    assert await cursors.get_cursor(conn, "p1", "fly", "app") is None
    await cursors.set_cursor(conn, "p1", "fly", "app", "a")
    await cursors.set_cursor(conn, "p1", "fly", "app", "b")
    assert await cursors.get_cursor(conn, "p1", "fly", "app") == "b"

    row = health_state.HealthRow("p1", "https://x/ready", "production", 1, False, T0, T0)
    down = replace(row, consecutive_failures=3, is_down=True)
    await health_state.save(conn, row)
    await health_state.save(conn, down)
    assert await health_state.lock(conn, "p1", row.url, "production") == down
