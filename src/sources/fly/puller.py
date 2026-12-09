"""Pull one Fly app's logs on an interval, resuming from the stored cursor."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from aiops.core.models import LogEvent
from aiops.sources.fly.client import FlyLogLine, FlyLogsClient, FlyMachinesClient
from aiops.sources.fly.parser import parse_fly_line
from aiops.storage.repositories.cursors import get_cursor, set_cursor

PAGE_SIZE = 100
MAX_PAGES = 10


# A PullSource for one (project, environment, Fly app)
class FlyPuller:
    # Keep the clients, the pool and which app this puller follows
    def __init__(
        self,
        client: FlyLogsClient,
        machines: FlyMachinesClient,
        pool: AsyncConnectionPool[AsyncConnection[Any]],
        project_id: str,
        environment: str,
        app: str,
        interval_s: float,
    ) -> None:
        self._client = client
        self._machines = machines
        self._pool = pool
        self._project_id = project_id
        self._environment = environment
        self._app = app
        self.name = f"fly {project_id}/{app}"
        self.interval_s = interval_s
        # The cursor after the last poll, saved by commit() once its events are ingested
        self._pending: str | None = None

    # Fetch lines since the stored cursor, keeping the new cursor for commit(); raises on HTTP
    # errors or timeouts
    async def poll(self) -> list[LogEvent]:
        self._pending = None
        async with self._pool.connection() as conn:
            cursor = await get_cursor(conn, self._project_id, "fly", self._app)

        # First run: start from now, skipping the backlog
        if cursor is None:
            page = await self._client.fetch(self._app, None)
            self._pending = page.next_token or None
            return []

        # A full page means more may be waiting, so keep reading up to MAX_PAGES
        lines: list[FlyLogLine] = []
        token = cursor
        for _ in range(MAX_PAGES):
            page = await self._client.fetch(self._app, token)
            lines.extend(page.lines)
            # An empty page has next_token "", which must not overwrite the cursor
            token = page.next_token or token
            if len(page.lines) < PAGE_SIZE:
                break

        events = [
            parse_fly_line(
                replace(
                    line, process_group=await self._machines.group_of(self._app, line.instance)
                ),
                project_id=self._project_id,
                environment=self._environment,
                app=self._app,
            )
            for line in lines
        ]
        if token != cursor:
            self._pending = token
        return events

    # Save the cursor of the last poll in its own transaction; call it after the events are stored
    async def commit(self) -> None:
        if self._pending is None:
            return
        async with self._pool.connection() as conn:
            await set_cursor(conn, self._project_id, "fly", self._app, self._pending)
        self._pending = None
