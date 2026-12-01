from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from psycopg import AsyncConnection

from aiops.config.projects import PolicyConfig
from aiops.core.models import Alert, AlertKind
from aiops.core.ports import NotifyError
from aiops.dispatch import MAX_ATTEMPTS, backoff, dispatch_due
from aiops.notifiers.gmail.notifier import GmailNotifier
from aiops.settings import Settings
from aiops.storage.repositories import outbox
from tests.factories import new_alert

T0 = datetime(2026, 11, 30, 3, tzinfo=UTC)
ENV = {"R_P1": "a@x.com", "R_P2": "b@x.com"}
SETTINGS = Settings(database_url="postgresql://unused", global_daily_cap=400)


# Records every alert it is asked to send, failing for the listed projects
class FakeNotifier:
    channel = "gmail"

    def __init__(self, fail_projects: Sequence[str] = ()) -> None:
        self.fail_projects = set(fail_projects)
        self.sent: list[tuple[Alert, list[str]]] = []

    # Record the alert or raise like a broken SMTP server
    async def send(self, alert: Alert, recipients: Sequence[str]) -> None:
        if alert.project_id in self.fail_projects:
            raise NotifyError("535 bad credentials")
        self.sent.append((alert, list(recipients)))


# Every outbox row as a dict, by id
async def outbox_rows(conn: AsyncConnection[Any]) -> list[dict[str, Any]]:
    cur = await conn.execute(
        "SELECT project_id, kind, status, attempts, next_attempt_at, error "
        "FROM alerts_outbox ORDER BY id"
    )
    names = [column.name for column in cur.description or []]
    return [dict(zip(names, row, strict=True)) for row in await cur.fetchall()]


async def test_dispatch_sends_redacted(pool, conn, project, projects):
    await outbox.enqueue(conn, new_alert(project_id="p1", message="token=abc"), ["gmail"], T0)
    fake = FakeNotifier()
    assert await dispatch_due(pool, {"gmail": fake}, projects, ENV, SETTINGS, T0) == 1
    [(alert, to)] = fake.sent
    assert alert.payload["message"] == "token=***" and to == ["a@x.com"]
    assert [r["status"] for r in await outbox_rows(conn)] == ["sent"]


async def test_send_failure_backs_off_then_fails(pool, conn, project, project2, projects):
    await outbox.enqueue(conn, new_alert(project_id="p1"), ["gmail"], T0)
    await outbox.enqueue(conn, new_alert(project_id="p2"), ["gmail"], T0)
    fake = FakeNotifier(fail_projects=["p1"])

    for attempt in range(MAX_ATTEMPTS):
        now = T0 + timedelta(hours=attempt)
        await dispatch_due(pool, {"gmail": fake}, projects, ENV, SETTINGS, now)
        p1, p2 = await outbox_rows(conn)
        assert p1["attempts"] == attempt + 1
        if attempt + 1 < MAX_ATTEMPTS:
            assert p1["status"] == "pending"
            assert p1["next_attempt_at"] == now + backoff(attempt)
        # The other project is unaffected by p1's failures from the first call on
        assert p2["status"] == "sent"

    assert p1["status"] == "failed" and "535" in p1["error"]
    assert [alert.project_id for alert, _ in fake.sent] == ["p2"]


async def test_project_cap_sends_one_notice_then_drops(pool, conn, project, projects):
    capped = {
        **projects,
        "p1": projects["p1"].model_copy(update={"policy": PolicyConfig(daily_cap=2)}),
    }
    for _ in range(4):
        await outbox.enqueue(conn, new_alert(project_id="p1"), ["gmail"], T0)
    fake = FakeNotifier()

    await dispatch_due(pool, {"gmail": fake}, capped, ENV, SETTINGS, T0)
    await dispatch_due(pool, {"gmail": fake}, capped, ENV, SETTINGS, T0 + timedelta(seconds=5))

    rows = [(r["kind"], r["status"]) for r in await outbox_rows(conn)]
    assert sorted(rows) == sorted(
        [("new", "sent")] * 2 + [("new", "dropped")] * 2 + [("cap_reached", "sent")]
    )
    assert [alert.kind for alert, _ in fake.sent].count(AlertKind.CAP_REACHED) == 1


async def test_missing_notifier_retries_and_missing_recipients_fail(
    pool, conn, project, project2, projects
):
    await outbox.enqueue(conn, new_alert(project_id="p1"), ["gmail"], T0)
    await outbox.enqueue(conn, new_alert(project_id="p2"), ["gmail"], T0)

    # No gmail notifier configured: rows wait 10 minutes with a clear error
    assert await dispatch_due(pool, {}, projects, ENV, SETTINGS, T0) == 0
    assert [(r["status"], r["next_attempt_at"], r["error"]) for r in await outbox_rows(conn)] == [
        ("pending", T0 + timedelta(minutes=10), "no notifier configured for channel 'gmail'")
    ] * 2

    # Recipients env var empty: the row fails
    await outbox.enqueue(conn, new_alert(project_id="p1"), ["gmail"], T0)
    fake = FakeNotifier()
    assert await dispatch_due(pool, {"gmail": fake}, projects, {}, SETTINGS, T0) == 0
    assert (await outbox_rows(conn))[-1]["status"] == "failed" and fake.sent == []


@pytest.mark.parametrize("bad", [{"first_seen": "not-a-date"}, {"context": None}])
async def test_bad_payload_is_failed_not_blocking(pool, conn, project, projects, bad):
    await outbox.enqueue(conn, new_alert(project_id="p1", **bad), ["gmail"], T0)
    await outbox.enqueue(conn, new_alert(project_id="p1"), ["gmail"], T0)
    delivered: list[Any] = []

    async def fake_send(msg: Any, **kw: Any) -> None:
        delivered.append(msg)

    gmail = GmailNotifier("me@gmail.com", "pw", send=fake_send, tz=ZoneInfo("Asia/Ho_Chi_Minh"))
    assert await dispatch_due(pool, {"gmail": gmail}, projects, ENV, SETTINGS, T0) == 1
    bad_row, good = await outbox_rows(conn)
    assert bad_row["status"] == "failed" and bad_row["error"].startswith("render failed: ")
    assert bad_row["attempts"] == 1 and good["status"] == "sent" and len(delivered) == 1


async def test_digest_dropped_first_near_global_cap(pool, conn, project, projects):
    settings = Settings(database_url="postgresql://unused", global_daily_cap=10)
    for _ in range(9):
        await outbox.enqueue(conn, new_alert(project_id="p1"), ["gmail"], T0)
    fake = FakeNotifier()
    assert await dispatch_due(pool, {"gmail": fake}, projects, ENV, settings, T0) == 9

    # 9 of 10 sent: a digest is dropped at 90% while an alert still goes out
    later = T0 + timedelta(minutes=1)
    digest = Alert(
        project_id="p1", kind=AlertKind.DIGEST, payload={"project_id": "p1", "issues": []}
    )
    await outbox.enqueue(conn, digest, ["gmail"], later)
    await outbox.enqueue(conn, new_alert(project_id="p1"), ["gmail"], later)
    assert await dispatch_due(pool, {"gmail": fake}, projects, ENV, settings, later) == 1
    rows = await outbox_rows(conn)
    assert [(r["kind"], r["status"]) for r in rows[-2:]] == [("digest", "dropped"), ("new", "sent")]


async def test_cap_notice_allowed_again_next_utc_day(pool, conn, project, projects):
    capped = {
        **projects,
        "p1": projects["p1"].model_copy(update={"policy": PolicyConfig(daily_cap=1)}),
    }
    fake = FakeNotifier()
    for day in range(2):
        now = T0 + timedelta(days=day)
        for _ in range(2):
            await outbox.enqueue(conn, new_alert(project_id="p1"), ["gmail"], now)
        await dispatch_due(pool, {"gmail": fake}, capped, ENV, SETTINGS, now)

    kinds = [alert.kind for alert, _ in fake.sent]
    assert kinds.count(AlertKind.CAP_REACHED) == 2 and kinds.count(AlertKind.NEW) == 2


def test_retries_reach_the_backoff_cap():
    waits = [backoff(attempts) for attempts in range(MAX_ATTEMPTS - 1)]
    assert MAX_ATTEMPTS == 10 and waits[-1] == timedelta(minutes=30)
    assert sum(waits, timedelta()) > timedelta(hours=2)
