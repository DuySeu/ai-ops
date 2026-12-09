from __future__ import annotations

import re
from typing import Any

# Keys whose whole value is masked: secrets, auth headers, coordinates
MASKED_KEY_RE = re.compile(
    r"(?i)(key|token|password|secret|authorization|cookie)$|^(lat|lon|lng|latitude|longitude)$"
)
PATTERNS = [
    (
        re.compile(
            r"""(?i)\b(\w*(?:key|token|password|secret)["']?[ \t]*[=:][ \t]*)"""
            r"""(?:"[^"\n]*"|'[^'\n]*'|[^\s,;&}]+)"""
        ),
        r"\1***",
    ),
    (re.compile(r"sk-[A-Za-z0-9_-]{10,}"), "sk-***"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer ***"),
    (re.compile(r"(?i)(authorization:[ \t]*)basic[ \t]+\S+"), r"\1Basic ***"),
    # Query string, JSON and "key: value" forms: lat=*, "lat": *, "lat": "*"
    (
        re.compile(
            r"""(?i)\b((?:lat|lon|lng|latitude|longitude)["']?[ \t]*[=:][ \t]*["']?)"""
            r"""[^&\s"',}]+"""
        ),
        r"\1*",
    ),
    # Greedy up to the last @ of the authority, since a password may contain @
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*)://[^/?#\s]+@"), r"\1://***@"),
]


# Mask secrets, tokens, URL credentials and coordinates
def redact(text: str) -> str:
    for pattern, replacement in PATTERNS:
        text = pattern.sub(replacement, text)
    return text


# Redact nested dicts and lists, masking whole values under secret, auth and coordinate keys
def redact_payload(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {
            key: "***" if MASKED_KEY_RE.search(str(key)) else redact_payload(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact_payload(item) for item in value]
    return value
