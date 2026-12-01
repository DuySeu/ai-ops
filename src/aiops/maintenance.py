"""Periodic upkeep: digests of pending repeats, auto-resolve of quiet issues, retention."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from psycopg import AsyncConnection

from aiops.config.projects import ProjectConfig
from aiops.core.models import Alert, AlertKind
from aiops.storage.repositories import events, issues, outbox
from aiops.storage.repositories.projects import get_last_digest_at, set_last_digest_at

OUTBOX_RETENTION = timedelta(days=7)


# Queue a digest for each project due one and holding pending repeats; return how many
async def run_digests(
    conn: AsyncConnection[Any], projects: Mapping[str, ProjectConfig], now: datetime
) -> int:
    created = 0
    for project in projects.values():
        # Skip projects whose last digest is younger than their interval
        last = await get_last_digest_at(conn, project.id)
        interval = timedelta(minutes=project.policy.digest_interval_min)
        if last is not None and now - last < interval:
            continue

        pending = await issues.take_pending(conn, project.id)
        if not pending:
            continue
        payload = {
            "project_id": project.id,
            "issues": [
                {
                    "title": issue.title,
                    "service": issue.service,
                    "new_count": issue.pending_count,
                    "total_count": issue.count,
                    "last_seen": issue.last_seen,
                }
                for issue in pending
            ],
        }
        alert = Alert(project_id=project.id, kind=AlertKind.DIGEST, payload=payload)
        await outbox.enqueue(conn, alert, [n.channel for n in project.notify], now)
        await set_last_digest_at(conn, project.id, now)
        created += 1
    return created


# Resolve each project's open issues quiet for its resolve_after_h; return how many
async def resolve_stale(
    conn: AsyncConnection[Any], projects: Mapping[str, ProjectConfig], now: datetime
) -> int:
    resolved = 0
    for project in projects.values():
        before = now - timedelta(hours=project.policy.resolve_after_h)
        resolved += await issues.resolve_stale(conn, project.id, before)
    return resolved


# Delete events and resolved issues past each project's retention, and old finished outbox rows
async def apply_retention(
    conn: AsyncConnection[Any], projects: Mapping[str, ProjectConfig], now: datetime
) -> int:
    deleted = 0
    for project in projects.values():
        before = now - timedelta(days=project.policy.retention_days)
        deleted += await events.delete_older_than(conn, project.id, before)
        deleted += await issues.delete_resolved_older_than(conn, project.id, before)
    deleted += await outbox.delete_finished_older_than(conn, now - OUTBOX_RETENTION)
    return deleted
