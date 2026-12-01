from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool
from pydantic import SecretStr

from aiops.config.projects import ConfigError, ProjectConfig
from aiops.core.models import LogEvent
from aiops.settings import Settings
from aiops.sources.fly.client import FlyLogsClient, FlyMachinesClient
from aiops.sources.fly.puller import FlyPuller
from aiops.sources.registry import build_pull_sources
from aiops.storage.repositories.cursors import get_cursor, set_cursor

type Pool = AsyncConnectionPool[AsyncConnection[Any]]
type Handler = Callable[[httpx.Request], httpx.Response]

APP = "ai-trip-api"
MACHINES = [
    {"id": "m-app", "config": {"metadata": {"fly_process_group": "app"}}},
    {"id": "m-worker", "config": {"metadata": {"fly_process_group": "worker"}}},
]


# A logs page body with n lines from the given machine
def page(n: int, next_token: str, instance: str = "m-worker", start: int = 0) -> dict[str, Any]:
    return {
        "data": [
            {
                "id": f"id-{next_token}-{start + i}",
                "type": "logs",
                "attributes": {
                    "timestamp": "2026-11-30T10:53:34.599463182Z",
                    "message": f"12:00:00 | jobs | ERROR | failed {start + i}",
                    "level": "info",
                    "instance": instance,
                    "region": "sin",
                    "meta": {"event": {"provider": "app"}},
                },
            }
            for i in range(n)
        ],
        "meta": {"next_token": next_token},
    }


# Serve logs pages from logs_handler and the fixed machine list for the Machines API
def transport(logs_handler: Handler, log: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        log.append(request)
        if request.url.host == "api.machines.dev":
            return httpx.Response(200, json=MACHINES)
        return logs_handler(request)

    return httpx.MockTransport(handler)


# A puller for project p1 whose HTTP calls go to the handler
def make_puller(http: httpx.AsyncClient, pool: Pool) -> FlyPuller:
    client = FlyLogsClient(http, "https://api.fly.io", "FlyV1 t")
    machines = FlyMachinesClient(http, "FlyV1 t")
    return FlyPuller(client, machines, pool, "p1", "production", APP, interval_s=5)


# The stored cursor of the test app
async def cursor_of(pool: Pool) -> str | None:
    async with pool.connection() as conn:
        return await get_cursor(conn, "p1", "fly", APP)


# Store a cursor for the test app
async def store_cursor(pool: Pool, value: str) -> None:
    async with pool.connection() as conn:
        await set_cursor(conn, "p1", "fly", APP, value)


# Logs requests only, without Machines API calls
def logs_calls(log: list[httpx.Request]) -> list[httpx.Request]:
    return [r for r in log if r.url.host == "api.fly.io"]


# Poll, then commit the cursor as the worker does after a successful ingest
async def poll_and_commit(puller: FlyPuller) -> list[LogEvent]:
    events = await puller.poll()
    await puller.commit()
    return events


async def test_cursor_moves_only_on_commit(pool: Pool, project: ProjectConfig) -> None:
    await store_cursor(pool, "t1")
    async with httpx.AsyncClient(
        transport=transport(lambda r: httpx.Response(200, json=page(2, "t2")), [])
    ) as http:
        puller = make_puller(http, pool)
        assert len(await puller.poll()) == 2
        # Not committed yet, as when the ingest failed: the next poll re-reads from t1
        assert await cursor_of(pool) == "t1"
        await puller.commit()
    assert await cursor_of(pool) == "t2"


async def test_failed_poll_discards_the_pending_cursor(pool: Pool, project: ProjectConfig) -> None:
    await store_cursor(pool, "t1")
    responses = iter([httpx.Response(200, json=page(2, "t2")), httpx.Response(503)])
    async with httpx.AsyncClient(transport=transport(lambda r: next(responses), [])) as http:
        puller = make_puller(http, pool)
        await puller.poll()
        with pytest.raises(httpx.HTTPStatusError):
            await puller.poll()
        await puller.commit()
    assert await cursor_of(pool) == "t1"


async def test_first_poll_skips_backlog_and_saves_cursor(
    pool: Pool, project: ProjectConfig
) -> None:
    log: list[httpx.Request] = []
    async with httpx.AsyncClient(
        transport=transport(lambda r: httpx.Response(200, json=page(3, "t1")), log)
    ) as http:
        assert await poll_and_commit(make_puller(http, pool)) == []
    assert await cursor_of(pool) == "t1"
    assert "next_token" not in logs_calls(log)[0].url.params


async def test_first_poll_of_an_empty_app_saves_nothing(pool: Pool, project: ProjectConfig) -> None:
    log: list[httpx.Request] = []
    async with httpx.AsyncClient(
        transport=transport(lambda r: httpx.Response(200, json=page(0, "")), log)
    ) as http:
        assert await poll_and_commit(make_puller(http, pool)) == []
    assert await cursor_of(pool) is None


async def test_next_poll_returns_lines_and_advances(pool: Pool, project: ProjectConfig) -> None:
    await store_cursor(pool, "t1")
    log: list[httpx.Request] = []
    async with httpx.AsyncClient(
        transport=transport(lambda r: httpx.Response(200, json=page(2, "t2")), log)
    ) as http:
        events = await poll_and_commit(make_puller(http, pool))
    assert logs_calls(log)[0].url.params["next_token"] == "t1"
    assert [e.source_id for e in events] == ["id-t2-0", "id-t2-1"]
    assert {(e.project_id, e.environment, e.service) for e in events} == {
        ("p1", "production", "ai-trip-api/worker")
    }
    assert await cursor_of(pool) == "t2"


async def test_empty_page_keeps_cursor(pool: Pool, project: ProjectConfig) -> None:
    await store_cursor(pool, "t1")
    log: list[httpx.Request] = []
    async with httpx.AsyncClient(
        transport=transport(lambda r: httpx.Response(200, json=page(0, "")), log)
    ) as http:
        assert await poll_and_commit(make_puller(http, pool)) == []
    assert await cursor_of(pool) == "t1"


async def test_full_pages_are_fetched_in_the_same_poll(pool: Pool, project: ProjectConfig) -> None:
    await store_cursor(pool, "t0")

    # Each request gets a full page whose token is one more than the one asked for
    def full_pages(request: httpx.Request) -> httpx.Response:
        asked = int(request.url.params["next_token"].removeprefix("t"))
        return httpx.Response(200, json=page(100, f"t{asked + 1}", start=asked * 100))

    log: list[httpx.Request] = []
    async with httpx.AsyncClient(transport=transport(full_pages, log)) as http:
        events = await poll_and_commit(make_puller(http, pool))
    assert [r.url.params["next_token"] for r in logs_calls(log)] == [f"t{i}" for i in range(10)]
    assert len(events) == 1000 and await cursor_of(pool) == "t10"


async def test_short_page_ends_the_poll(pool: Pool, project: ProjectConfig) -> None:
    await store_cursor(pool, "t0")
    pages = iter([page(100, "t1"), page(4, "t2", start=100)])
    log: list[httpx.Request] = []
    async with httpx.AsyncClient(
        transport=transport(lambda r: httpx.Response(200, json=next(pages)), log)
    ) as http:
        events = await poll_and_commit(make_puller(http, pool))
    assert len(logs_calls(log)) == 2 and len(events) == 104
    assert await cursor_of(pool) == "t2"


@pytest.mark.parametrize("status", [401, 429, 503])
async def test_puller_keeps_cursor_on_http_error(
    pool: Pool, project: ProjectConfig, status: int
) -> None:
    await store_cursor(pool, "t1")
    async with httpx.AsyncClient(transport=transport(lambda r: httpx.Response(status), [])) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await make_puller(http, pool).poll()
    assert await cursor_of(pool) == "t1"


async def test_puller_keeps_cursor_on_timeout(pool: Pool, project: ProjectConfig) -> None:
    await store_cursor(pool, "t1")

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with httpx.AsyncClient(transport=transport(timeout, [])) as http:
        with pytest.raises(httpx.TimeoutException):
            await make_puller(http, pool).poll()
    assert await cursor_of(pool) == "t1"


async def test_error_on_a_later_page_keeps_cursor(pool: Pool, project: ProjectConfig) -> None:
    await store_cursor(pool, "t0")
    responses = iter([httpx.Response(200, json=page(100, "t1")), httpx.Response(500)])
    async with httpx.AsyncClient(transport=transport(lambda r: next(responses), [])) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await make_puller(http, pool).poll()
    assert await cursor_of(pool) == "t0"


async def test_unknown_machine_refreshes_once_then_is_unknown(
    pool: Pool, project: ProjectConfig
) -> None:
    await store_cursor(pool, "t1")
    log: list[httpx.Request] = []
    body = page(2, "t2", instance="m-gone")
    async with httpx.AsyncClient(
        transport=transport(lambda r: httpx.Response(200, json=body), log)
    ) as http:
        events = await poll_and_commit(make_puller(http, pool))
    assert {e.service for e in events} == {"ai-trip-api/unknown"}
    assert len([r for r in log if r.url.host == "api.machines.dev"]) == 2


# Settings with or without a Fly token
def settings_with(token: str | None) -> Settings:
    return Settings(database_url="", fly_api_token=None if token is None else SecretStr(token))


# Project p1 with three Fly apps over two environments
def fly_projects() -> dict[str, ProjectConfig]:
    project = ProjectConfig.model_validate(
        {
            "id": "p1",
            "environments": {
                "production": {
                    "sources": [{"type": "fly", "apps": ["a1", "a2"], "poll_interval_s": 7}]
                },
                "staging": {"sources": [{"type": "fly", "apps": ["a3"]}]},
            },
            "notify": [{"channel": "gmail", "to_env": "R"}],
        }
    )
    return {project.id: project}


@pytest.mark.parametrize("token", [None, "", "  "])
async def test_build_pull_sources_requires_token(pool: Pool, token: str | None) -> None:
    async with httpx.AsyncClient() as http:
        with pytest.raises(ConfigError):
            build_pull_sources(fly_projects(), settings_with(token), pool, http)


async def test_build_pull_sources_one_per_app(
    pool: Pool, projects: dict[str, ProjectConfig]
) -> None:
    async with httpx.AsyncClient() as http:
        sources = build_pull_sources(fly_projects(), settings_with("FlyV1 t"), pool, http)
        assert [(s.name, s.interval_s) for s in sources] == [
            ("fly p1/a1", 7),
            ("fly p1/a2", 7),
            ("fly p1/a3", 5),
        ]
        # Projects without a fly source need no token
        assert build_pull_sources(projects, settings_with(None), pool, http) == []
