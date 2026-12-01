"""Alert outbox: queue alerts per channel, claim due ones, record the outcome, count for caps."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from psycopg import AsyncConnection
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from aiops.core.models import Alert, AlertKind
from aiops.storage.db import QUERIES_DIR, load_queries

QUERIES = load_queries(QUERIES_DIR / "outbox.sql")


# One queued alert for one channel
@dataclass(frozen=True)
class OutboxRow:
    id: int
    project_id: str
    channel: str
    kind: AlertKind
    payload: dict[str, Any]
    attempts: int


# Queue the alert once per channel, created and due at `now`
async def enqueue(
    conn: AsyncConnection[Any], alert: Alert, channels: Sequence[str], now: datetime
) -> None:
    # JSON mode turns datetimes and enums in the payload into strings
    payload = alert.model_dump(mode="json")["payload"]
    params = [
        {
            "project_id": alert.project_id,
            "channel": channel,
            "kind": alert.kind.value,
            "payload": Jsonb(payload),
            "now": now,
        }
        for channel in channels
    ]
    async with conn.cursor() as cur:
        await cur.executemany(QUERIES["enqueue"], params)


# Lock up to `limit` due pending rows of any project; call inside a transaction
async def claim_due(conn: AsyncConnection[Any], now: datetime, limit: int = 20) -> list[OutboxRow]:
    # Outside a transaction the row locks end with the statement, so two workers could send twice
    if conn.autocommit and conn.info.transaction_status == TransactionStatus.IDLE:
        raise RuntimeError("claim_due must run inside a transaction")
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(QUERIES["claim_due"], {"now": now, "limit": limit})
        rows = await cur.fetchall()
    return [OutboxRow(**{**row, "kind": AlertKind(row["kind"])}) for row in rows]


# Record a successful send
async def mark_sent(conn: AsyncConnection[Any], id: int, now: datetime) -> None:
    await conn.execute(QUERIES["mark_sent"], {"id": id, "now": now})


# Record a failed attempt and when to try again
async def mark_retry(
    conn: AsyncConnection[Any], id: int, next_attempt_at: datetime, error: str
) -> None:
    params = {"id": id, "next_attempt_at": next_attempt_at, "error": error}
    await conn.execute(QUERIES["mark_retry"], params)


# Give up on a row after its last failed attempt
async def mark_failed(conn: AsyncConnection[Any], id: int, error: str) -> None:
    await conn.execute(QUERIES["mark_failed"], {"id": id, "error": error})


# Skip a row without sending it, e.g. over a cap
async def mark_dropped(conn: AsyncConnection[Any], id: int, reason: str) -> None:
    await conn.execute(QUERIES["mark_dropped"], {"id": id, "reason": reason})


# Alerts sent on the channel since `since`, cap notices excluded; project_id None counts all
async def sent_count_since(
    conn: AsyncConnection[Any], project_id: str | None, channel: str, since: datetime
) -> int:
    params = {"project_id": project_id, "channel": channel, "since": since}
    cur = await conn.execute(QUERIES["sent_count_since"], params)
    row = await cur.fetchone()
    assert row is not None  # count(*) always returns a row
    return int(row[0])


# Whether a cap notice was queued or sent on the channel since `since`
async def cap_notice_sent_since(
    conn: AsyncConnection[Any], project_id: str, channel: str, since: datetime
) -> bool:
    params = {"project_id": project_id, "channel": channel, "since": since}
    cur = await conn.execute(QUERIES["cap_notice_sent_since"], params)
    row = await cur.fetchone()
    assert row is not None  # EXISTS always returns a row
    return bool(row[0])


# Delete sent, failed and dropped rows of every project created before `before`
async def delete_finished_older_than(conn: AsyncConnection[Any], before: datetime) -> int:
    return (await conn.execute(QUERIES["delete_finished_older_than"], {"before": before})).rowcount
