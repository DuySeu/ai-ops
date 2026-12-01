from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

LEVEL_ALIASES = {"WARN": "WARNING", "FATAL": "CRITICAL"}


# Log severity, ordered so levels compare numerically
class Level(IntEnum):
    DEBUG = 10
    INFO = 20
    WARNING = 30
    ERROR = 40
    CRITICAL = 50

    # Map a level name (any case, WARN/FATAL aliases) to a Level, None if unknown
    @classmethod
    def parse(cls, name: str | None) -> Level | None:
        if name is None:
            return None
        key = name.strip().upper()
        key = LEVEL_ALIASES.get(key, key)
        return cls.__members__.get(key)


# Kind of notification sent to a project's recipients
class AlertKind(StrEnum):
    NEW = "new"
    REOPENED = "reopened"
    DIGEST = "digest"
    DOWN = "down"
    RECOVERED = "recovered"
    CAP_REACHED = "cap_reached"


# Exception extracted from a log line or traceback
class ExceptionInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: str
    message: str
    stacktrace: str
    file: str | None = None
    function: str | None = None


# One normalized log event from any source
class LogEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_id: str
    source: str
    environment: str
    service: str
    instance: str | None = None
    region: str | None = None
    timestamp: AwareDatetime
    level: Level
    logger: str | None = None
    file: str | None = None
    line: int | None = None
    function: str | None = None
    message: str
    exception: ExceptionInfo | None = None
    context: dict[str, str] = Field(default_factory=dict)
    raw: str
    source_id: str | None = None
    hint: str | None = None
    platform_kind: str | None = None


# A notification waiting to be rendered and sent
class Alert(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_id: str
    kind: AlertKind
    payload: dict[str, Any]
