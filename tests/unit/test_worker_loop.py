from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Any

import pytest

from aiops.workers import main as worker
from aiops.workers.main import run_every
from tests.factories import make_event


async def test_run_every_survives_exceptions():
    calls = 0

    # Fail on the first call, stop the loop on the third
    async def flaky() -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("x")
        if calls == 3:
            stop.set()

    stop = asyncio.Event()
    await asyncio.wait_for(run_every("t", 0.01, flaky, stop, max_backoff_s=0.02), 2)
    assert calls == 3


# A pull source that returns one event and records commits
class FakeSource:
    name = "fake"
    interval_s = 1.0

    def __init__(self) -> None:
        self.commits = 0

    async def poll(self) -> list[Any]:
        return [make_event()]

    async def commit(self) -> None:
        self.commits += 1


# A pool whose connections are placeholders; ingest_events is replaced in these tests
class FakePool:
    @contextlib.asynccontextmanager
    async def connection(self) -> AsyncIterator[object]:
        yield object()


@pytest.mark.parametrize("ingest_fails", [False, True])
async def test_pull_commits_only_after_ingest(monkeypatch, ingest_fails):
    async def fake_ingest(*args: Any) -> None:
        if ingest_fails:
            raise RuntimeError("db down")

    monkeypatch.setattr(worker, "ingest_events", fake_ingest)
    source = FakeSource()
    if ingest_fails:
        with pytest.raises(RuntimeError):
            await worker._pull(source, FakePool(), {})  # type: ignore[arg-type]
    else:
        await worker._pull(source, FakePool(), {})  # type: ignore[arg-type]
    assert source.commits == (0 if ingest_fails else 1)
