from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from aiops.core.models import Level, LogEvent


# Drop events from a logger and/or whose message matches a regex
@dataclass(frozen=True)
class IgnoreRule:
    logger: str | None
    message_regex: re.Pattern[str] | None


# True when some rule has a condition set and every set condition matches
def is_ignored(event: LogEvent, rules: Sequence[IgnoreRule]) -> bool:
    return any(
        (rule.logger is not None or rule.message_regex is not None)
        and (rule.logger is None or rule.logger == event.logger)
        and (rule.message_regex is None or rule.message_regex.search(event.message) is not None)
        for rule in rules
    )


# Keep warnings and above that no rule ignores
def should_store(event: LogEvent, rules: Sequence[IgnoreRule]) -> bool:
    return event.level >= Level.WARNING and not is_ignored(event, rules)


# Alert on errors and above
def should_alert(event: LogEvent) -> bool:
    return event.level >= Level.ERROR
