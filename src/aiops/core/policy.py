from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from aiops.core.models import AlertKind

# Digests stop once the global count reaches this share of the global cap
DIGEST_GLOBAL_SHARE = 0.9


# What a new error event means for its issue
class Decision(StrEnum):
    NEW = "new"
    REOPENED = "reopened"
    REPEAT = "repeat"


# Whether a queued alert may be sent under the daily caps
class CapVerdict(StrEnum):
    SEND = "send"
    SEND_CAP_NOTICE = "send_cap_notice"
    DROP = "drop"


# New issue, reopened resolved issue, or a repeat of an open one
def decide(existing_status: Literal["open", "resolved"] | None) -> Decision:
    if existing_status is None:
        return Decision.NEW
    return Decision.REOPENED if existing_status == "resolved" else Decision.REPEAT


# Apply the project and global daily caps; digests are dropped first as the global cap nears
def cap_verdict(
    kind: AlertKind,
    project_sent: int,
    project_cap: int,
    notice_sent: bool,
    global_sent: int,
    global_cap: int,
) -> CapVerdict:
    if kind == AlertKind.CAP_REACHED:
        return CapVerdict.DROP if global_sent >= global_cap else CapVerdict.SEND
    if kind == AlertKind.DIGEST and global_sent >= global_cap * DIGEST_GLOBAL_SHARE:
        return CapVerdict.DROP
    if global_sent >= global_cap:
        return CapVerdict.DROP
    if project_sent >= project_cap:
        return CapVerdict.DROP if notice_sent else CapVerdict.SEND_CAP_NOTICE
    return CapVerdict.SEND


# 00:00 UTC of the day `now` falls on in UTC, where the daily caps reset
def utc_day_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
