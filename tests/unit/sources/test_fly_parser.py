from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from aiops.config.projects import ProjectConfig
from aiops.core.models import Level
from aiops.core.rules import should_alert
from aiops.sources.fly.client import FlyLogLine, FlyLogPage, decode_page
from aiops.sources.fly.parser import MAX_RAW, FlyPushParser, parse_fly_line

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "fly"
KW: dict[str, str] = {
    "project_id": "ai-trip-planner",
    "environment": "production",
    "app": "ai-trip-api",
}
TB = """Traceback (most recent call last):
  File "/app/src/planning/plan_generator.py", line 88, in generate
    route(plan)
  File "/app/src/orchestration/orchestrator.py", line 142, in route
    raise OpenRouterError("429 Too Many Requests")
models.errors.OpenRouterError: 429 Too Many Requests"""
OOM_MESSAGE = "\x1b[32m INFO\x1b[0m Process appears to have been OOM killed!"
KERNEL_OOM = "Out of memory: Killed process 318 (beam.smp) total-vm:1789260kB, anon-rss:83092kB"
HEALTH_FAILED = (
    "Health check 'servicecheck-00-http-8000' on port 8000 has failed. Your app is not "
    "responding properly."
)


# A Fly log line with test defaults, overriding any field
def fly_line(**overrides: Any) -> FlyLogLine:
    line = FlyLogLine(
        id="l1",
        timestamp=datetime(2026, 11, 30, 10, 0, tzinfo=UTC),
        message="hello",
        level="info",
        instance="080d700f256418",
        region="sin",
        provider="app",
        process_group=None,
    )
    return replace(line, **overrides)


# The init line Fly writes when the main process exits
def exit_message(code: int) -> str:
    return f"\x1b[32m INFO\x1b[0m Main child exited normally with code: {code}"


# A real page fixture decoded like FlyLogsClient.fetch does
def page_from_fixture(name: str) -> FlyLogPage:
    return decode_page(json.loads((FIXTURES / name).read_text(encoding="utf-8")))


def test_parse_trip_planner_json_line() -> None:
    message = json.dumps(
        {
            "ts": "2026-11-30T10:00:00Z",
            "level": "ERROR",
            "logger": "planning.plan_generator",
            "file": "src/planning/plan_generator.py",
            "line": 88,
            "func": "generate",
            "msg": "plan failed",
            "exc": TB,
            "ctx": {"job_id": "42", "attempt": 2},
        }
    )
    e = parse_fly_line(fly_line(process_group="worker", message=message), **KW)
    assert e.service == "ai-trip-api/worker" and e.level is Level.ERROR
    assert e.logger == "planning.plan_generator" and e.file == "src/planning/plan_generator.py"
    assert e.line == 88 and e.function == "generate" and e.message == "plan failed"
    assert e.timestamp == datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    assert e.exception is not None and e.exception.function == "route"
    assert e.exception.type == "models.errors.OpenRouterError"
    assert e.context == {"job_id": "42", "attempt": "2"}
    assert e.hint == "fly logs -a ai-trip-api -i 080d700f256418"
    assert e.source == "fly" and e.source_id == "l1" and e.raw == message


def test_json_exc_that_is_not_a_traceback_keeps_text() -> None:
    message = json.dumps({"level": "error", "msg": "boom", "exc": "no frames here"})
    e = parse_fly_line(fly_line(message=message), **KW)
    assert e.exception is not None
    assert (e.exception.type, e.exception.message, e.exception.stacktrace) == (
        "Exception",
        "boom",
        "no frames here",
    )


def test_json_with_odd_field_types_does_not_raise() -> None:
    message = json.dumps({"ts": "yesterday", "level": 5, "line": "x", "ctx": [1], "msg": None})
    e = parse_fly_line(fly_line(message=message), **KW)
    assert e.timestamp == fly_line().timestamp and e.level is Level.INFO
    assert e.line is None and e.context == {} and e.message == ""


def test_parse_malformed_and_huge_lines() -> None:
    e1 = parse_fly_line(fly_line(message='{"level": "ERROR", '), **KW)
    assert e1.level is Level.ERROR and e1.exception is None
    e2 = parse_fly_line(fly_line(message="x" * 70_000), **KW)
    assert len(e2.raw) == MAX_RAW == 16_384 and len(e2.message) == MAX_RAW
    assert e2.level is Level.INFO
    e3 = parse_fly_line(fly_line(message="{" + "x" * 70_000), **KW)
    assert len(e3.raw) == MAX_RAW
    e4 = parse_fly_line(fly_line(message="[1, 2]"), **KW)
    assert e4.message == "[1, 2]"


def test_planned_stops_are_info() -> None:
    for code in (0, 130, 143):
        e = parse_fly_line(fly_line(message=exit_message(code)), **KW)
        assert e.level is Level.INFO and e.platform_kind is None
    e = parse_fly_line(
        fly_line(provider="runner", message="machine exited with exit code 0, not restarting"), **KW
    )
    assert e.level is Level.INFO and e.platform_kind is None


def test_crash_exit_and_oom_are_critical() -> None:
    for message, kind in (
        (exit_message(1), "exit"),
        ("machine exited with exit code 137, not restarting", "exit"),
        (OOM_MESSAGE, "oom"),
        (KERNEL_OOM, "oom"),
        ("machine has reached its max restart count (10)", "restart_limit"),
    ):
        e = parse_fly_line(fly_line(provider="runner", message=message), **KW)
        assert (e.level, e.platform_kind) == (Level.CRITICAL, kind), message


def test_fly_health_check_failure_is_a_warning_only() -> None:
    e = parse_fly_line(fly_line(provider="health", level="error", message=HEALTH_FAILED), **KW)
    assert e.level is Level.WARNING and e.platform_kind == "health_check"
    assert not should_alert(e)


def test_app_level_is_ignored_and_keywords_decide() -> None:
    # Level of an app line that Fly marked "error"
    def level_of(message: str) -> Level:
        return parse_fly_line(fly_line(level="error", message=message), **KW).level

    assert level_of("11:19:18 | src/models/model_router.py | WARNING | quota") is Level.WARNING
    assert level_of("11:19:18 | httpx | INFO | got an error page") is Level.INFO
    assert level_of("plain text") is Level.INFO
    assert level_of("\x1b[33m WARN\x1b[0m could not enable checksum offload") is Level.WARNING


def test_non_app_lines_use_the_fly_level() -> None:
    e = parse_fly_line(fly_line(provider="proxy", level="warn", message="slow"), **KW)
    assert e.level is Level.WARNING


def test_missing_instance_and_group() -> None:
    e = parse_fly_line(fly_line(instance=None), **KW)
    assert e.service == "ai-trip-api/unknown" and e.hint == "fly logs -a ai-trip-api"


def test_fixture_pages_parse_without_error() -> None:
    for name in ("logs_page_app.json", "logs_page_platform.json"):
        page = page_from_fixture(name)
        assert len(page.lines) == 100 and page.next_token
        events = [parse_fly_line(line, **KW) for line in page.lines]
        assert all("\x1b" not in e.message for e in events)
        assert len({e.source_id for e in events}) == 100


def test_platform_fixture_expectations() -> None:
    events = [
        parse_fly_line(line, **KW) for line in page_from_fixture("logs_page_platform.json").lines
    ]
    exits = [e for e in events if "Main child exited" in e.message]
    assert [(e.level, e.platform_kind) for e in exits] == [
        (Level.CRITICAL, "exit"),
        (Level.INFO, None),
    ]
    assert exits[0].message == " INFO Main child exited normally with code: 1"
    assert exits[0].raw.startswith("\x1b[32m")

    # The migration traceback arrives one line per log line; its exception line is the error
    failed = [e for e in events if e.message.startswith("psycopg.OperationalError")]
    assert len(failed) == 1 and failed[0].level is Level.ERROR and should_alert(failed[0])

    health = [e for e in events if "has failed" in e.message]
    assert len(health) == 2
    assert all(e.level is Level.WARNING and not should_alert(e) for e in health)

    alerting = Counter((e.level, e.platform_kind) for e in events if should_alert(e))
    assert alerting == {(Level.CRITICAL, "exit"): 1, (Level.ERROR, None): 1}


def test_app_fixture_expectations() -> None:
    events = [parse_fly_line(line, **KW) for line in page_from_fixture("logs_page_app.json").lines]
    assert not [e for e in events if should_alert(e)]
    warnings = [e for e in events if e.level is Level.WARNING]
    assert {e.message.split(" | ")[1] for e in warnings if " | " in e.message} == {
        "src/models/model_router.py",
        "src/guardrail/pipeline.py",
    }
    exits = [e for e in events if "Main child exited" in e.message]
    assert [e.level for e in exits] == [Level.INFO]


# One project owning the Fly app ai-trip-api
@pytest.fixture
def push_projects() -> dict[str, ProjectConfig]:
    project = ProjectConfig.model_validate(
        {
            "id": "ai-trip-planner",
            "environments": {"production": {"sources": [{"type": "fly", "apps": ["ai-trip-api"]}]}},
            "notify": [{"channel": "gmail", "to_env": "R"}],
        }
    )
    return {project.id: project}


def test_push_parser_parses_nats_sample(push_projects: dict[str, ProjectConfig]) -> None:
    payload = json.loads((FIXTURES / "nats_event_sample.json").read_text(encoding="utf-8"))
    events = FlyPushParser(push_projects).parse(payload)
    assert [e.level for e in events] == [Level.WARNING, Level.CRITICAL, Level.INFO, Level.WARNING]
    assert {e.project_id for e in events} == {"ai-trip-planner"}
    assert {e.environment for e in events} == {"production"}
    assert events[1].platform_kind == "exit" and events[1].instance == "e820794ce74518"
    assert events[0].service == "ai-trip-api/unknown" and events[0].region == "sin"
    ids = [e.source_id for e in events]
    assert len(set(ids)) == 4 and ids == [
        e.source_id for e in FlyPushParser(push_projects).parse(payload)
    ]


def test_push_parser_skips_unknown_apps_and_rejects_bad_shapes(
    push_projects: dict[str, ProjectConfig],
) -> None:
    parser = FlyPushParser(push_projects)
    other = {
        "event": {"provider": "app"},
        "fly": {"app": {"instance": "i1", "name": "someone-else"}, "region": "sin"},
        "log": {"level": "info"},
        "message": "hi",
        "timestamp": "2026-11-30T11:19:18.771811512Z",
    }
    assert parser.parse([other]) == []
    for bad in (
        {"not": "a list"},
        ["text"],
        [{"fly": "x"}],
        [{**other, "fly": {"app": {"name": "ai-trip-api"}}, "timestamp": "nope"}],
    ):
        with pytest.raises(ValueError):
            parser.parse(bad)


# A JSON line and a text line carrying NUL bytes, which Postgres text and jsonb reject
NUL_LINES = [
    json.dumps(
        {
            "level": "ERROR",
            "msg": "bad\x00msg",
            "exc": TB.replace("429", "4\x0029"),
            "ctx": {"k\x00": "v\x00"},
        }
    ),
    "12:00:00 | jobs | ERROR | bad\x00byte",
]


@pytest.mark.parametrize("message", NUL_LINES)
def test_nul_bytes_are_stripped(message: str) -> None:
    e = parse_fly_line(fly_line(message=message), **KW)
    exc = e.exception
    fields = [e.raw, e.message, *e.context, *e.context.values()]
    if exc is not None:
        fields += [exc.type, exc.message, exc.stacktrace]
    assert e.level is Level.ERROR and not any("\x00" in field for field in fields)
