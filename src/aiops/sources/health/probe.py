"""Health probe: poll an HTTP endpoint, alert DOWN after repeated failures and RECOVERED after."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime
from typing import Any

import httpx
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from aiops.config.projects import HealthCheckConfig, ProjectConfig
from aiops.core.models import Alert, AlertKind
from aiops.storage.repositories import health_state, outbox

# Checked when a probe cannot connect: if this is unreachable too, the local network is down
REFERENCE_URL = "https://api.fly.io"
REFERENCE_TIMEOUT_S = 5

logger = logging.getLogger(__name__)


# Probe one health check URL of one project environment
class HealthProbe:
    # Keep the dependencies and the check settings
    def __init__(
        self,
        http: httpx.AsyncClient,
        pool: AsyncConnectionPool[AsyncConnection[Any]],
        project: ProjectConfig,
        environment: str,
        check: HealthCheckConfig,
        reference_url: str = REFERENCE_URL,
    ) -> None:
        self._http = http
        self._pool = pool
        self._project = project
        self._environment = environment
        self._check = check
        self._url = str(check.url)
        self._reference_url = reference_url
        self.interval_s = check.interval_s

    # Probe once, update the stored state and queue DOWN or RECOVERED when the status flips;
    # a connection failure while the reference URL is unreachable too is not counted
    async def run_once(self, now: datetime) -> AlertKind | None:
        # Call the endpoint outside any transaction; only a 2xx in time counts as healthy
        error: str | None
        try:
            response = await self._http.get(self._url, timeout=self._check.timeout_s)
            error = None if response.is_success else f"HTTP {response.status_code}"
        except httpx.TransportError as exc:
            # No connection at all: count it only if the internet is reachable
            try:
                await self._http.head(self._reference_url, timeout=REFERENCE_TIMEOUT_S)
            except httpx.TransportError:
                logger.warning(
                    "health %s unreachable and so is %s, local network down? not counted",
                    self._url,
                    self._reference_url,
                )
                return None
            error = f"{type(exc).__name__}: {exc}"
        except httpx.HTTPError as exc:
            error = f"{type(exc).__name__}: {exc}"

        async with self._pool.connection() as conn, conn.transaction():
            # Lock the stored state so two workers probing the same URL cannot both alert
            prev = await health_state.lock(conn, self._project.id, self._url, self._environment)
            payload: dict[str, Any] = {
                "project_id": self._project.id,
                "environment": self._environment,
                "url": self._url,
            }

            if error is None:
                # Healthy: reset, and report recovery if it was down
                row = replace(prev, consecutive_failures=0, is_down=False, first_failure_at=None)
                kind = AlertKind.RECOVERED if prev.is_down else None
                if kind is not None and prev.first_failure_at is not None:
                    payload["downtime_s"] = int((now - prev.first_failure_at).total_seconds())
            else:
                # Failed: count it, and report DOWN once when the threshold is reached
                failures = prev.consecutive_failures + 1
                since = prev.first_failure_at or now
                is_down = failures >= self._check.failures_before_alert
                row = replace(
                    prev, consecutive_failures=failures, is_down=is_down, first_failure_at=since
                )
                kind = AlertKind.DOWN if is_down and not prev.is_down else None
                payload |= {"since": since, "failures": failures, "last_error": error}

            # Save the new state and queue the alert in the same transaction
            await health_state.save(
                conn, replace(row, environment=self._environment, last_checked_at=now)
            )
            if kind is not None:
                alert = Alert(project_id=self._project.id, kind=kind, payload=payload)
                channels = [notify.channel for notify in self._project.notify]
                await outbox.enqueue(conn, alert, channels, now)
        return kind
