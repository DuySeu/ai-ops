from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from aiops.core.models import Alert, LogEvent


# Raised by a Notifier when delivery fails
class NotifyError(Exception):
    pass


# A source the worker polls on an interval
class PullSource(Protocol):
    name: str
    interval_s: float

    # Fetch events produced since the last commit
    async def poll(self) -> Sequence[LogEvent]: ...

    # Record that the last poll's events are stored, so the next poll starts after them
    async def commit(self) -> None: ...


# Turns a pushed payload into events, raising ValueError when invalid
class PushParser(Protocol):
    name: str

    # Parse one pushed payload
    def parse(self, payload: Any) -> Sequence[LogEvent]: ...


# A delivery channel for alerts
class Notifier(Protocol):
    channel: str

    # Deliver one alert, raising NotifyError on failure
    async def send(self, alert: Alert, recipients: Sequence[str]) -> None: ...
