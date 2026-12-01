from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from aiops.config.projects import HealthCheckConfig, ProjectConfig
from aiops.core.models import AlertKind
from aiops.sources.health.probe import HealthProbe

T0 = datetime(2026, 11, 30, tzinfo=UTC)
URL = "http://app.test/health"


# A probe whose HTTP calls answer in turn with a status code or raise an exception
def make_probe(
    pool: AsyncConnectionPool[AsyncConnection[Any]],
    project: ProjectConfig,
    responses: Sequence[int | Exception],
    failures_before_alert: int = 3,
    online: bool = True,
) -> HealthProbe:
    replies = iter(responses)

    # Answer the reference URL by `online`, the checked URL with the next canned reply
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "reference.test":
            if not online:
                raise httpx.ConnectError("no route", request=request)
            return httpx.Response(200)
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    check = HealthCheckConfig.model_validate(
        {"url": URL, "failures_before_alert": failures_before_alert}
    )
    return HealthProbe(
        http, pool, project, "production", check, reference_url="https://reference.test/"
    )


# Payloads of the outbox rows of one kind, oldest first
async def outbox_payloads(
    pool: AsyncConnectionPool[AsyncConnection[Any]], kind: str
) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT payload FROM alerts_outbox WHERE kind = %s ORDER BY id", (kind,)
        )
        return [row[0] for row in await cur.fetchall()]


# Run the probe once per minute from T0
async def run_minutes(probe: HealthProbe, count: int) -> list[AlertKind | None]:
    return [await probe.run_once(T0 + timedelta(minutes=i)) for i in range(count)]


async def test_down_after_three_failures_then_recovered(pool, project, projects):
    probe = make_probe(pool, project, [503, 503, 503, 503, 200])
    assert await run_minutes(probe, 5) == [None, None, AlertKind.DOWN, None, AlertKind.RECOVERED]

    [down] = await outbox_payloads(pool, "down")
    assert down["project_id"] == "p1" and down["environment"] == "production"
    assert down["url"] == URL and down["failures"] == 3
    assert down["since"] == T0.isoformat().replace("+00:00", "Z")
    assert down["last_error"] == "HTTP 503"

    [rec] = await outbox_payloads(pool, "recovered")
    assert rec["downtime_s"] == 240 and rec["url"] == URL


async def test_timeout_counts_as_failure(pool, project, projects):
    timeout = httpx.ReadTimeout("timed out")
    probe = make_probe(pool, project, [timeout, timeout, timeout])
    assert await run_minutes(probe, 3) == [None, None, AlertKind.DOWN]
    [down] = await outbox_payloads(pool, "down")
    assert "ReadTimeout" in down["last_error"]


async def test_single_blip_no_alert(pool, project, projects):
    probe = make_probe(pool, project, [503, 200, 503, 200])
    assert await run_minutes(probe, 4) == [None, None, None, None]
    assert await outbox_payloads(pool, "down") == []
    assert await outbox_payloads(pool, "recovered") == []


async def test_alert_after_one_failure(pool, project, projects):
    probe = make_probe(pool, project, [503, 503, 200], failures_before_alert=1)
    assert await run_minutes(probe, 3) == [AlertKind.DOWN, None, AlertKind.RECOVERED]


async def test_concurrent_probes_queue_one_down(pool, project, projects):
    probes = [make_probe(pool, project, [503], failures_before_alert=1) for _ in range(2)]
    kinds = await asyncio.gather(*(probe.run_once(T0) for probe in probes))
    assert sorted(kinds, key=str) == sorted([AlertKind.DOWN, None], key=str)
    assert len(await outbox_payloads(pool, "down")) == 1


async def test_offline_transport_errors_are_not_counted(pool, project, projects):
    refused = httpx.ConnectError("refused")
    probe = make_probe(pool, project, [refused] * 3, online=False)
    assert await run_minutes(probe, 3) == [None, None, None]
    assert await outbox_payloads(pool, "down") == []
    async with pool.connection() as conn:
        cur = await conn.execute("SELECT count(*) FROM health_state WHERE consecutive_failures > 0")
        assert await cur.fetchone() == (0,)


async def test_http_error_counts_even_when_offline_check_would_fail(pool, project, projects):
    probe = make_probe(pool, project, [503], failures_before_alert=1, online=False)
    assert await run_minutes(probe, 1) == [AlertKind.DOWN]
