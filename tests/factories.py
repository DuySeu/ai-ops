from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from aiops.core.models import Alert, AlertKind, ExceptionInfo, Level, LogEvent


# Build a LogEvent with test defaults, overriding any field
def make_event(**overrides: Any) -> LogEvent:
    defaults: dict[str, Any] = {
        "project_id": "p1",
        "source": "",
        "environment": "",
        "service": "ai-trip-api/worker",
        "instance": None,
        "region": None,
        "timestamp": datetime(2026, 11, 30, tzinfo=UTC),
        "level": Level.ERROR,
        "logger": None,
        "file": None,
        "line": None,
        "function": None,
        "message": "boom",
        "exception": None,
        "context": {},
        "raw": "",
        "source_id": None,
        "hint": None,
        "platform_kind": None,
    }
    return LogEvent(**{**defaults, **overrides})


# Build an ExceptionInfo with test defaults, overriding any field
def info_with(**overrides: Any) -> ExceptionInfo:
    defaults: dict[str, Any] = {
        "type": "ValueError",
        "message": "boom",
        "stacktrace": "",
        "file": None,
        "function": None,
    }
    return ExceptionInfo(**{**defaults, **overrides})


# Build a NEW alert shaped like processing.ingest_events queues it, overriding any payload field
def new_alert(kind: AlertKind = AlertKind.NEW, **overrides: Any) -> Alert:
    payload: dict[str, Any] = {
        "project_id": "ai-trip-planner",
        "environment": "production",
        "service": "ai-trip-api/worker",
        "level": "ERROR",
        "title": "ValueError: boom (orchestrator.py:route)",
        "message": "boom",
        "exception": {
            "type": "ValueError",
            "message": "boom",
            "stacktrace": 'Traceback (most recent call last):\n  File "x.py"\nValueError: boom',
        },
        "context": {"trip_id": "t1"},
        "instance": "i1",
        "region": "sin",
        "first_seen": "2026-11-30T03:00:00+00:00",
        "last_seen": "2026-11-30T03:05:00+00:00",
        "count": 1,
        "hint": "fly logs -a ai-trip-api -i i1",
        "issue_id": 1,
    }
    project_id = overrides.get("project_id", payload["project_id"])
    return Alert(project_id=project_id, kind=kind, payload={**payload, **overrides})
