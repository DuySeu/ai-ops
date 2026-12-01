"""Worker process: pull sources, health probes, dispatcher and maintenance, each on its own loop.

Run with `python -m aiops.workers.main`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from functools import partial
from typing import Any

import httpx
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from aiops.config.projects import ConfigError, ProjectConfig, load_projects
from aiops.core.ports import PullSource
from aiops.dispatch import dispatch_due
from aiops.maintenance import apply_retention, resolve_stale, run_digests
from aiops.notifiers.registry import build_notifiers, known_channels
from aiops.processing import ingest_events
from aiops.settings import load_settings, runtime_env
from aiops.sources.health.probe import HealthProbe
from aiops.sources.registry import build_pull_sources
from aiops.storage.db import MIGRATIONS_DIR, apply_migrations, open_pool
from aiops.storage.repositories.projects import upsert_projects

DISPATCH_INTERVAL_S = 5
DIGEST_INTERVAL_S = 60
RESOLVE_INTERVAL_S = 300
RETENTION_INTERVAL_S = 3600

logger = logging.getLogger(__name__)

type Pool = AsyncConnectionPool[AsyncConnection[Any]]
type DbJob = Callable[[AsyncConnection[Any], Mapping[str, ProjectConfig], datetime], Awaitable[int]]


# Call fn every interval_s until stop is set, backing off after failures; never raises
async def run_every(
    name: str,
    interval_s: float,
    fn: Callable[[], Awaitable[object]],
    stop: asyncio.Event,
    max_backoff_s: float = 60,
) -> None:
    logger.info("loop %s every %ss", name, interval_s)
    failures = 0
    while not stop.is_set():
        # One crashing job must not take the other loops down, so catch everything here
        try:
            await fn()
            failures = 0
        except Exception:
            failures += 1
            logger.exception("loop %s failed (%s in a row)", name, failures)

        # Wait for the next run, waking early on stop
        delay = interval_s if failures == 0 else min(interval_s * 2**failures, max_backoff_s)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), delay)
    logger.info("loop %s stopped", name)


# Start every loop and run until SIGINT or SIGTERM
async def main() -> None:
    settings = load_settings()
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    # httpx logs every request at INFO, one line per poll and probe
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    env = runtime_env()
    projects = load_projects(settings.projects_dir, env, known_channels())

    # Fail fast when a project alerts on a channel without credentials
    notifiers = build_notifiers(settings)
    missing = sorted(
        f"{project.id} -> {notify.channel}"
        for project in projects.values()
        for notify in project.notify
        if notify.channel not in notifiers
    )
    if missing:
        raise ConfigError(f"no notifier configured (credentials missing?): {', '.join(missing)}")

    # Stop on SIGINT/SIGTERM; Windows loops lack add_signal_handler, so fall back to signal.signal
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            signal.signal(sig, lambda _sig, _frame: loop.call_soon_threadsafe(stop.set))

    pool = await open_pool(settings.database_url)
    async with pool, httpx.AsyncClient() as http:
        # Bring the schema and stored project configs up to date
        async with pool.connection() as conn:
            await apply_migrations(conn, MIGRATIONS_DIR)
            await upsert_projects(conn, projects)

        sources = build_pull_sources(projects, settings, pool, http)
        probes = [
            (
                f"health {project.id}/{env_name} {check.url}",
                HealthProbe(http, pool, project, env_name, check),
            )
            for project in projects.values()
            for env_name, environment in project.environments.items()
            for check in environment.health_checks
        ]

        async with asyncio.TaskGroup() as tg:
            for source in sources:
                job = partial(_pull, source, pool, projects)
                tg.create_task(run_every(source.name, source.interval_s, job, stop))
            for name, probe in probes:
                tg.create_task(run_every(name, probe.interval_s, partial(_probe, probe), stop))
            tg.create_task(
                run_every(
                    "dispatch",
                    DISPATCH_INTERVAL_S,
                    lambda: dispatch_due(
                        pool, notifiers, projects, env, settings, datetime.now(UTC)
                    ),
                    stop,
                )
            )
            for name, db_job, interval_s in (
                ("digests", run_digests, DIGEST_INTERVAL_S),
                ("resolve", resolve_stale, RESOLVE_INTERVAL_S),
                ("retention", apply_retention, RETENTION_INTERVAL_S),
            ):
                upkeep = partial(_run_db_job, pool, db_job, projects)
                tg.create_task(run_every(name, interval_s, upkeep, stop))
    logger.info("worker stopped")


# Poll a source, ingest what it returned in one transaction, then commit the source's cursor
async def _pull(source: PullSource, pool: Pool, projects: Mapping[str, ProjectConfig]) -> None:
    events = await source.poll()
    if events:
        async with pool.connection() as conn:
            await ingest_events(conn, events, projects, datetime.now(UTC))
    await source.commit()


# Probe once at the current time
async def _probe(probe: HealthProbe) -> None:
    await probe.run_once(datetime.now(UTC))


# Run a maintenance job in its own transaction at the current time
async def _run_db_job(pool: Pool, job: DbJob, projects: Mapping[str, ProjectConfig]) -> int:
    async with pool.connection() as conn:
        return await job(conn, projects, datetime.now(UTC))


if __name__ == "__main__":
    try:
        asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
    except ConfigError as exc:
        sys.exit(f"ai-ops worker: config error: {exc}")
