"""Dispatcher: take due outbox rows, apply the daily caps, redact, send, record the outcome."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from jinja2 import TemplateError
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from aiops.config.projects import ProjectConfig, recipients
from aiops.core.models import Alert, AlertKind
from aiops.core.policy import CapVerdict, cap_verdict, utc_day_start
from aiops.core.ports import Notifier, NotifyError
from aiops.core.redact import redact_payload
from aiops.settings import Settings
from aiops.storage.repositories import outbox

# Nine retries over about 2.5 hours, the last three at the 30-minute cap
MAX_ATTEMPTS = 10
# Rows handled per call; the rest wait for the next call
MAX_ROWS_PER_CALL = 50
BASE_BACKOFF = timedelta(seconds=30)
MAX_BACKOFF = timedelta(minutes=30)
MISSING_NOTIFIER_RETRY = timedelta(minutes=10)

logger = logging.getLogger(__name__)


# Wait before the next try after `attempts` failed ones: 30s, 1m, 2m, ... up to 30m
def backoff(attempts: int) -> timedelta:
    return min(BASE_BACKOFF * (1 << attempts), MAX_BACKOFF)


# Send due outbox rows of every project, one row per transaction; return how many were sent
async def dispatch_due(
    pool: AsyncConnectionPool[AsyncConnection[Any]],
    notifiers: Mapping[str, Notifier],
    projects: Mapping[str, ProjectConfig],
    env: Mapping[str, str],
    settings: Settings,
    now: datetime,
) -> int:
    sent = 0
    day_start = utc_day_start(now)
    for _ in range(MAX_ROWS_PER_CALL):
        # One row per transaction: its status commits right after its send, so a later
        # failure cannot roll it back and a crash resends at most this one email
        async with pool.connection() as conn, conn.transaction():
            claimed = await outbox.claim_due(conn, now, limit=1)
            if not claimed:
                break
            row = claimed[0]

            # A channel without credentials may be configured later, so wait for it
            notifier = notifiers.get(row.channel)
            if notifier is None:
                error = f"no notifier configured for channel {row.channel!r}"
                logger.warning("outbox %s waiting: %s", row.id, error)
                await outbox.mark_retry(conn, row.id, now + MISSING_NOTIFIER_RETRY, error)
                continue

            # Rows with no project or recipients can never be sent as configured
            project = projects.get(row.project_id)
            to = [] if project is None else recipients(project, row.channel, env)
            if project is None or not to:
                error = (
                    f"unknown project {row.project_id!r}"
                    if project is None
                    else f"no recipients for channel {row.channel!r}"
                )
                logger.error("outbox %s failed: %s", row.id, error)
                await outbox.mark_failed(conn, row.id, error)
                continue

            # Daily caps
            # ponytail: counts are read without a lock, so two workers can each send one
            # over the cap; take a per-project advisory lock if several dispatchers run.
            # ponytail: caps count messages, but Gmail's daily limit counts recipients;
            # count recipients per sent row if projects get long recipient lists
            verdict = cap_verdict(
                row.kind,
                project_sent=await outbox.sent_count_since(
                    conn, project.id, row.channel, day_start
                ),
                project_cap=project.policy.daily_cap,
                notice_sent=await outbox.cap_notice_sent_since(
                    conn, project.id, row.channel, day_start
                ),
                global_sent=await outbox.sent_count_since(conn, None, row.channel, day_start),
                global_cap=settings.global_daily_cap,
            )
            if verdict is CapVerdict.DROP:
                await outbox.mark_dropped(conn, row.id, "daily cap reached")
                continue
            if verdict is CapVerdict.SEND_CAP_NOTICE:
                await outbox.mark_dropped(conn, row.id, "daily cap reached")
                cap = project.policy.daily_cap
                notice = Alert(
                    project_id=project.id,
                    kind=AlertKind.CAP_REACHED,
                    payload={"project_id": project.id, "cap": cap},
                )
                await outbox.enqueue(conn, notice, [row.channel], now)
                logger.warning("project %s reached its daily cap of %s", project.id, cap)
                continue

            # Redact, send, record the outcome
            alert = Alert(
                project_id=row.project_id, kind=row.kind, payload=redact_payload(row.payload)
            )
            try:
                await notifier.send(alert, to)
            except NotifyError as exc:
                if row.attempts + 1 >= MAX_ATTEMPTS:
                    logger.error(
                        "outbox %s failed after %s attempts: %s", row.id, MAX_ATTEMPTS, exc
                    )
                    await outbox.mark_failed(conn, row.id, str(exc))
                else:
                    logger.warning("outbox %s send failed, retrying: %s", row.id, exc)
                    await outbox.mark_retry(conn, row.id, now + backoff(row.attempts), str(exc))
                continue
            except (ValueError, KeyError, TypeError, AttributeError, TemplateError) as exc:
                # The notifier renders the payload; a bad payload never renders, so no retry
                logger.exception("outbox %s render failed", row.id)
                await outbox.mark_failed(conn, row.id, f"render failed: {exc}")
                continue
            await outbox.mark_sent(conn, row.id, now)
            logger.info(
                "outbox %s sent: %s %s via %s", row.id, row.project_id, row.kind, row.channel
            )
            sent += 1
    return sent
