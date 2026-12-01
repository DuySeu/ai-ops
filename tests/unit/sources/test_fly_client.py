from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from aiops.sources.fly.client import FlyLogsClient, FlyMachinesClient, decode_page

TOKEN = "FlyV1 test-token"


def test_decode_page_maps_fields_and_skips_broken_entries() -> None:
    body = {
        "data": [
            {
                "id": "a-1",
                "attributes": {
                    "timestamp": "2026-11-30T11:00:48.92388817Z",
                    "message": "hi",
                    "level": "info",
                    "instance": "i1",
                    "region": "sin",
                    "meta": {"event": {"provider": "runner"}},
                },
            },
            {"id": "a-2", "attributes": {"timestamp": "garbage", "message": "x"}},
            {"attributes": {"timestamp": "2026-11-30T11:00:48Z"}},
            "not an object",
        ],
        "meta": {"next_token": "123"},
    }
    page = decode_page(body)
    assert page.next_token == "123" and len(page.lines) == 1
    line = page.lines[0]
    assert line.timestamp == datetime(2026, 11, 30, 11, 0, 48, 923888, tzinfo=UTC)
    assert (line.id, line.message, line.level, line.instance, line.region, line.provider) == (
        "a-1",
        "hi",
        "info",
        "i1",
        "sin",
        "runner",
    )
    assert line.process_group is None


async def test_fetch_sends_token_as_is_and_next_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": [], "meta": {"next_token": ""}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FlyLogsClient(http, "https://api.fly.io", TOKEN)
        first = await client.fetch("ai-trip-api", None)
        await client.fetch("ai-trip-api", "t1")
    assert first.lines == [] and first.next_token == ""
    assert seen[0].url == "https://api.fly.io/api/v1/apps/ai-trip-api/logs"
    assert seen[0].headers["authorization"] == TOKEN
    assert seen[1].url.params["next_token"] == "t1"


async def test_fetch_raises_on_http_error() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(401))
    async with httpx.AsyncClient(transport=transport) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await FlyLogsClient(http, "https://api.fly.io", TOKEN).fetch("a", None)


async def test_machines_cache_and_one_refresh_for_unknown_instance() -> None:
    calls: list[httpx.Request] = []
    machines = [
        {"id": "m1", "config": {"metadata": {"fly_process_group": "app"}}},
        {"id": "m2", "config": {}},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=machines)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FlyMachinesClient(http, TOKEN)
        assert await client.process_groups("ai-trip-api") == {"m1": "app"}
        assert await client.group_of("ai-trip-api", "m1") == "app"
        assert len(calls) == 1

        # A new machine appears: an unknown id refreshes once and finds it
        machines.append({"id": "m3", "config": {"metadata": {"fly_process_group": "worker"}}})
        assert await client.group_of("ai-trip-api", "m3") == "worker"
        assert len(calls) == 2

        # A destroyed machine stays unknown, and asking again does not refresh again
        assert await client.group_of("ai-trip-api", "gone") is None
        assert await client.group_of("ai-trip-api", "gone") is None
        assert await client.group_of("ai-trip-api", None) is None
        assert len(calls) == 3
    assert calls[0].url == "https://api.machines.dev/v1/apps/ai-trip-api/machines"
    assert calls[0].headers["authorization"] == TOKEN


async def test_machines_cache_expires() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=[])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FlyMachinesClient(http, TOKEN, ttl_s=0)
        await client.process_groups("a")
        await client.process_groups("a")
    assert calls == 2
