from __future__ import annotations

import hashlib
import re
from pathlib import PureWindowsPath

from aiops.core.models import LogEvent

UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
HEX_RE = re.compile(r"\b(?:0x)?(?=[0-9a-f]*[a-f])[0-9a-f]{8,}\b", re.I)
NUMBER_RE = re.compile(r"\d+")
MAX_NORMALIZED = 200
MAX_TITLE = 120


# Replace ids and numbers with placeholders so similar messages group together
def normalize_message(message: str) -> str:
    text = UUID_RE.sub("<uuid>", message)
    text = HEX_RE.sub("<hex>", text)
    text = NUMBER_RE.sub("<n>", text)
    return text[:MAX_NORMALIZED]


# Stable sha1 key that groups events into one issue
def fingerprint(event: LogEvent) -> str:
    exc = event.exception
    if exc is not None and (exc.file is not None or exc.function is not None):
        parts = [event.project_id, event.service, exc.type, exc.file, exc.function]
    elif exc is not None:
        # No frame to group by, so tell exceptions of one type apart by message
        parts = [event.project_id, event.service, exc.type, normalize_message(exc.message)]
    elif event.platform_kind is not None:
        parts = [event.project_id, event.service, f"platform:{event.platform_kind}"]
    else:
        parts = [event.project_id, event.service, event.logger, normalize_message(event.message)]
    key = "|".join(part or "" for part in parts)
    return hashlib.sha1(key.encode()).hexdigest()


# Short human title for the issue an event belongs to
def issue_title(event: LogEvent) -> str:
    exc = event.exception
    if exc is None:
        return event.message[:MAX_TITLE]
    title = (f"{exc.type}: {exc.message}" if exc.message else exc.type)[:MAX_TITLE]
    if exc.file and exc.function:
        # Windows paths split on both separators, so this covers Linux and Windows tracebacks
        title += f" ({PureWindowsPath(exc.file).name}:{exc.function})"
    return title
