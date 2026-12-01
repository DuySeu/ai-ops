"""Turn Fly log lines (pulled or pushed) into LogEvents, recognising Fly's own platform lines."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from aiops.config.projects import ProjectConfig, route_app
from aiops.core.models import ExceptionInfo, Level, LogEvent
from aiops.core.traceback_parse import parse_python_traceback
from aiops.sources.fly.client import FlyLogLine, parse_timestamp

MAX_RAW = 16_384
# ponytail: exit codes are a heuristic for "planned stop"; if deploys produce others, add them here
PLANNED_EXIT_CODES = frozenset({0, 130, 143})
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# The first level word wins, so "| INFO | ... error" stays INFO; "pkg.SomeError: ..." is an error
LEVEL_WORD_RE = re.compile(
    r"\b(DEBUG|INFO|WARN(?:ING)?|ERROR|CRITICAL|FATAL)\b|\b[A-Za-z_][\w.]*(?:Error|Exception)(?=:)"
)
OOM_RE = re.compile(r"Out of memory: Killed process|Process appears to have been OOM killed")
RESTART_LIMIT_RE = re.compile(r"max restart count")
EXIT_RE = re.compile(
    r"Main child exited normally with code: (\d+)|machine exited with exit code (\d+)"
)
# Fly fails this check on every boot and passes seconds later, so it is a WARNING; the ai-ops
# health probe is what reports a real outage
HEALTH_FAILED_RE = re.compile(r"Health check .* has failed")

logger = logging.getLogger(__name__)


# Turns a list of NATS-format events (pushed by Vector) into LogEvents of the owning projects
class FlyPushParser:
    name = "fly"

    # Keep the projects, used to route each event's app to a project and environment
    def __init__(self, projects: Mapping[str, ProjectConfig]) -> None:
        self._projects = projects

    # Parse a pushed batch, skipping apps no project owns; raises ValueError on a bad shape
    def parse(self, payload: Any) -> Sequence[LogEvent]:
        if not isinstance(payload, list):
            raise ValueError("payload must be a list of events")
        events: list[LogEvent] = []
        for index, item in enumerate(payload):
            try:
                fly_app = item["fly"]["app"]
                app = str(fly_app["name"])
                stamp = item["timestamp"]
                timestamp = parse_timestamp(stamp)
                instance = fly_app.get("instance")
                message = str(item.get("message") or "")
                line = FlyLogLine(
                    # NATS events carry no id, so derive a stable one for deduplication
                    id=hashlib.sha1(f"{stamp}|{instance}|{message}".encode()).hexdigest(),
                    timestamp=timestamp,
                    message=message,
                    level=(item.get("log") or {}).get("level"),
                    instance=instance,
                    region=item["fly"].get("region"),
                    provider=(item.get("event") or {}).get("provider"),
                    process_group=None,
                )
            except (KeyError, TypeError, AttributeError, ValueError) as exc:
                raise ValueError(f"event {index}: {type(exc).__name__}: {exc}") from exc

            route = route_app(self._projects, "fly", app)
            if route is None:
                logger.debug("dropping pushed line of unowned Fly app %s", app)
                continue
            project_id, environment = route
            events.append(
                parse_fly_line(line, project_id=project_id, environment=environment, app=app)
            )
        return events


# Map one Fly line to a LogEvent: JSON app lines field by field, anything else as text
def parse_fly_line(line: FlyLogLine, *, project_id: str, environment: str, app: str) -> LogEvent:
    # Postgres text and jsonb reject NUL, so drop it from the line and from decoded JSON strings
    line = replace(line, message=_no_nul(line.message))
    base: dict[str, Any] = {
        "project_id": project_id,
        "source": "fly",
        "environment": environment,
        "service": f"{app}/{line.process_group or 'unknown'}",
        "instance": line.instance,
        "region": line.region,
        "raw": line.message[:MAX_RAW],
        "source_id": line.id,
        "hint": f"fly logs -a {app} -i {line.instance}" if line.instance else f"fly logs -a {app}",
    }

    # A JSON object from the app is a structured record (trip-planner's JSON log format)
    record = _json_object(line.message) if line.provider == "app" else None
    if record is not None:
        msg = record.get("msg")
        message = "" if msg is None else _no_nul(str(msg))
        exc = _text(record.get("exc"))
        exception = None
        if exc:
            exception = parse_python_traceback(exc) or ExceptionInfo(
                type="Exception", message=message, stacktrace=exc
            )
        line_no = record.get("line")
        ctx = record.get("ctx")
        return LogEvent(
            **base,
            timestamp=_record_time(record.get("ts"), line.timestamp),
            level=Level.parse(_text(record.get("level"))) or Level.INFO,
            logger=_text(record.get("logger")),
            file=_text(record.get("file")),
            line=line_no if isinstance(line_no, int) and not isinstance(line_no, bool) else None,
            function=_text(record.get("func")),
            message=message[:MAX_RAW],
            exception=exception,
            context=(
                {_no_nul(str(k)): _no_nul(str(v)) for k, v in ctx.items()}
                if isinstance(ctx, dict)
                else {}
            ),
        )

    # Text: Fly's platform lines first, on every provider, since init's exit/OOM lines say "app"
    text = ANSI_RE.sub("", line.message)[:MAX_RAW]
    level: Level | None
    kind: str | None = None
    exit_match = EXIT_RE.search(text)
    if OOM_RE.search(text):
        level, kind = Level.CRITICAL, "oom"
    elif RESTART_LIMIT_RE.search(text):
        level, kind = Level.CRITICAL, "restart_limit"
    elif exit_match is not None:
        code = int(exit_match[1] or exit_match[2])
        level, kind = (Level.INFO, None) if code in PLANNED_EXIT_CODES else (Level.CRITICAL, "exit")
    elif HEALTH_FAILED_RE.search(text):
        level, kind = Level.WARNING, "health_check"
    else:
        # Fly marks every app line "info", so only other providers' levels are trusted
        level = None if line.provider == "app" else Level.parse(line.level)
        if level is None:
            word = LEVEL_WORD_RE.search(text)
            level = Level.INFO if word is None else Level.parse(word[1]) or Level.ERROR
    return LogEvent(**base, timestamp=line.timestamp, level=level, message=text, platform_kind=kind)


# The message as a JSON object, None when it is not one
def _json_object(message: str) -> dict[str, Any] | None:
    if not message.lstrip().startswith("{"):
        return None
    try:
        value = json.loads(message)
    except (ValueError, RecursionError):  # JSONDecodeError is a ValueError
        return None
    return value if isinstance(value, dict) else None


# A record's ts as an aware datetime, falling back to Fly's timestamp when missing or invalid
def _record_time(value: object, fallback: datetime) -> datetime:
    if not isinstance(value, str):
        return fallback
    try:
        return parse_timestamp(value)
    except ValueError:
        return fallback


# A string field without NUL bytes, None for anything else
def _text(value: object) -> str | None:
    return _no_nul(value) if isinstance(value, str) else None


# The text with NUL bytes removed
def _no_nul(text: str) -> str:
    return text.replace("\x00", "")
