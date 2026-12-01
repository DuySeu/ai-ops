"""HTTP clients for Fly's log API and Machines API (shapes in docs/sources/fly.md)."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

MACHINES_API_BASE = "https://api.machines.dev"
REQUEST_TIMEOUT_S = 30
MACHINES_TTL_S = 600

logger = logging.getLogger(__name__)


# One line as Fly's log API returns it
@dataclass(frozen=True)
class FlyLogLine:
    id: str
    timestamp: datetime
    message: str
    level: str | None
    instance: str | None
    region: str | None
    provider: str | None
    process_group: str | None


# One page of log lines; next_token is "" when there is nothing new
@dataclass(frozen=True)
class FlyLogPage:
    lines: list[FlyLogLine]
    next_token: str


# Read an app's logs page by page
class FlyLogsClient:
    # Keep the HTTP client; the token goes as-is into Authorization (it already starts with FlyV1)
    def __init__(self, http: httpx.AsyncClient, base_url: str, token: str) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": token}

    # Fetch the lines after next_token, or the newest page without one; raises on non-2xx
    async def fetch(self, app: str, next_token: str | None) -> FlyLogPage:
        response = await self._http.get(
            f"{self._base_url}/api/v1/apps/{app}/logs",
            params={"next_token": next_token} if next_token else None,
            headers=self._headers,
            timeout=REQUEST_TIMEOUT_S,
        )
        response.raise_for_status()
        return decode_page(response.json())


# Map machine ids to process groups, since log lines do not carry the group
class FlyMachinesClient:
    # Keep the HTTP client and an empty per-app cache
    def __init__(
        self,
        http: httpx.AsyncClient,
        token: str,
        base_url: str = MACHINES_API_BASE,
        ttl_s: float = MACHINES_TTL_S,
    ) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": token}
        self._ttl_s = ttl_s
        self._cache: dict[str, tuple[float, dict[str, str]]] = {}
        self._refreshed_for: set[tuple[str, str]] = set()

    # Machine id -> fly_process_group of an app, cached for ttl_s; raises on non-2xx
    async def process_groups(self, app: str, *, refresh: bool = False) -> dict[str, str]:
        cached = self._cache.get(app)
        if cached is not None and not refresh and time.monotonic() - cached[0] < self._ttl_s:
            return cached[1]
        response = await self._http.get(
            f"{self._base_url}/v1/apps/{app}/machines",
            headers=self._headers,
            timeout=REQUEST_TIMEOUT_S,
        )
        response.raise_for_status()
        groups: dict[str, str] = {}
        for machine in response.json():
            metadata = (machine.get("config") or {}).get("metadata") or {}
            if group := metadata.get("fly_process_group"):
                groups[str(machine["id"])] = str(group)
        self._cache[app] = (time.monotonic(), groups)
        return groups

    # Process group of one machine; an unknown id refreshes the cache once, then stays None
    async def group_of(self, app: str, instance: str | None) -> str | None:
        if instance is None:
            return None
        groups = await self.process_groups(app)
        if instance not in groups and (app, instance) not in self._refreshed_for:
            # Machines of old deploys and release commands are gone, so ask only once per id
            self._refreshed_for.add((app, instance))
            groups = await self.process_groups(app, refresh=True)
        return groups.get(instance)


# Decode a logs API body, skipping entries without an id or a readable timestamp
def decode_page(body: Mapping[str, Any]) -> FlyLogPage:
    lines: list[FlyLogLine] = []
    for entry in body.get("data") or []:
        attrs = entry.get("attributes") if isinstance(entry, Mapping) else None
        if not isinstance(attrs, Mapping) or not entry.get("id"):
            logger.warning("skipping a Fly log entry without id or attributes")
            continue
        try:
            timestamp = parse_timestamp(str(attrs.get("timestamp")))
        except ValueError:
            logger.warning("skipping Fly log entry %s: bad timestamp", entry["id"])
            continue
        meta = attrs.get("meta") or {}
        lines.append(
            FlyLogLine(
                id=str(entry["id"]),
                timestamp=timestamp,
                message=str(attrs.get("message") or ""),
                level=attrs.get("level"),
                instance=attrs.get("instance"),
                region=attrs.get("region"),
                provider=(meta.get("event") or {}).get("provider"),
                process_group=None,
            )
        )
    return FlyLogPage(lines=lines, next_token=str((body.get("meta") or {}).get("next_token") or ""))


# Parse an RFC 3339 time as aware (UTC when no offset); Fly's nanoseconds are cut to microseconds
def parse_timestamp(text: str) -> datetime:
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
