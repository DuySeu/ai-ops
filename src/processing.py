"""Pipeline: store log events, group errors into issues, queue alerts for new and reopened ones."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg import AsyncConnection

from aiops.config.projects import ProjectConfig
from aiops.core.fingerprint import fingerprint, issue_title
from aiops.core.models import Alert, AlertKind, LogEvent
from aiops.core.policy import Decision, decide
from aiops.core.rules import should_alert, should_store
from aiops.storage.repositories import events as events_repo
from aiops.storage.repositories import issues, outbox

MAX_STACKTRACE_LINES = 50


# What one ingest call did
@dataclass(frozen=True)
class IngestResult:
    stored: int
    duplicates: int
    alerts: int


# Store each event once, update its issue and queue an alert when the issue is new or reopened
async def ingest_events(
    conn: AsyncConnection[Any],
    events: Sequence[LogEvent],
    projects: Mapping[str, ProjectConfig],
    now: datetime,
) -> IngestResult:
    rules = {pid: [entry.to_rule() for entry in p.ignore] for pid, p in projects.items()}
    stored = duplicates = alerts = 0
    for event in events:
        project = projects.get(event.project_id)
        if project is None or not should_store(event, rules[event.project_id]):
            continue

        # One savepoint per event, so a duplicate undoes its issue changes too
        async with conn.transaction():
            issue_id: int | None = None
            alert: Alert | None = None
            if should_alert(event):
                fp = fingerprint(event)
                title = issue_title(event)
                existing = await issues.get_issue(conn, project.id, fp)
                decision = decide(None if existing is None else existing.status)
                if existing is None:
                    # ponytail: two ingesters racing on a new fingerprint both enqueue NEW;
                    # have create_issue report whether it inserted once several ingest at once
                    issue_id = await issues.create_issue(conn, project.id, fp, event, title)
                    first_seen, last_seen, count = event.timestamp, event.timestamp, 1
                else:
                    issue_id = existing.id
                    reopen = decision is Decision.REOPENED
                    await issues.record_repeat(conn, project.id, issue_id, event, reopen=reopen)
                    first_seen = existing.first_seen
                    last_seen = max(existing.last_seen, event.timestamp)
                    count = existing.count + 1
                if decision is not Decision.REPEAT:
                    exc = event.exception
                    payload = {
                        "project_id": project.id,
                        "environment": event.environment,
                        "service": event.service,
                        "level": event.level.name,
                        "title": title,
                        "message": event.message,
                        # Keep the innermost frames and the exception line, which come last
                        "exception": None
                        if exc is None
                        else {
                            "type": exc.type,
                            "message": exc.message,
                            "stacktrace": "\n".join(
                                exc.stacktrace.splitlines()[-MAX_STACKTRACE_LINES:]
                            ),
                        },
                        "context": event.context,
                        "instance": event.instance,
                        "region": event.region,
                        "first_seen": first_seen,
                        "last_seen": last_seen,
                        "count": count,
                        "hint": event.hint,
                        "issue_id": issue_id,
                    }
                    kind = AlertKind.NEW if decision is Decision.NEW else AlertKind.REOPENED
                    alert = Alert(project_id=project.id, kind=kind, payload=payload)

            # A seen source_id means a re-read line: undo this event's issue changes, no alert
            if await events_repo.insert_event(conn, event, issue_id) is None:
                duplicates += 1
                raise psycopg.Rollback()
            stored += 1

            if alert is not None:
                await outbox.enqueue(conn, alert, [n.channel for n in project.notify], now)
                alerts += 1
    return IngestResult(stored=stored, duplicates=duplicates, alerts=alerts)
