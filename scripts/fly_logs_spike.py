"""One-off spike: probe Fly's log API and Machines API for an app (Task 1).

Run from the repo root: PYTHONPATH=src uv run python scripts/fly_logs_spike.py <app> [--dump DIR]
Prints only HTTP status, JSON structure and scrubbed samples. Never prints the token.
--dump writes the raw (unscrubbed) pages to DIR so fixtures can be scrubbed from them by hand.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from aiops.settings import load_settings

LOGS_URL = "https://api.fly.io/api/v1/apps/{app}/logs"
MACHINES_URL = "https://api.machines.dev/v1/apps/{app}/machines"
ROUNDS = 3
PAUSE_S = 5.0
SAMPLE_LINES = 5
# IPv4 plus Fly's private 6PN IPv6 (fdaa::/16); a generic IPv6 pattern also eats "12:21:48" clocks
IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|\bfdaa(?::[0-9a-f]{0,4}){2,7}", re.I)

logger = logging.getLogger(__name__)


# Try each Authorization form and return the label and headers of the first that is accepted
def pick_auth(http: httpx.Client, app: str, token: str) -> tuple[str, dict[str, str]]:
    bare = token.removeprefix("FlyV1 ").removeprefix("Bearer ")
    forms = {
        "as-is": token,
        "Bearer <token>": f"Bearer {bare}",
        "FlyV1 <token>": f"FlyV1 {bare}",
    }
    for label, value in forms.items():
        headers = {"Authorization": value}
        status = http.get(LOGS_URL.format(app=app), headers=headers).status_code
        logger.info("auth form %-16s -> HTTP %d", label, status)
        if status == 200:
            return label, headers
    raise SystemExit("no Authorization form was accepted")


# Describe a JSON value as nested key -> type names, without its contents
def shape(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    return type(value).__name__


# Blank out IP addresses in a log message
def scrub(text: str) -> str:
    return IP_RE.sub("<ip>", text)


# Pull three log pages, chaining next_token, and report their structure
def probe_logs(http: httpx.Client, app: str, headers: dict[str, str], dump: Path | None) -> None:
    next_token: str | None = None
    for round_no in range(1, ROUNDS + 1):
        params = {"next_token": next_token} if next_token else {}
        resp = http.get(LOGS_URL.format(app=app), headers=headers, params=params)
        body = resp.json()
        lines = body.get("data", [])
        # An empty page returns next_token "", so keep the previous cursor
        next_token = body.get("meta", {}).get("next_token") or next_token
        logger.info(
            "round %d: HTTP %d, %d lines, next_token %s",
            round_no,
            resp.status_code,
            len(lines),
            next_token or "absent",
        )
        if round_no == 1:
            logger.info("page shape: %s", json.dumps(shape(body)))
        times = [ln.get("attributes", {}).get("timestamp") for ln in lines]
        if times:
            logger.info("  timestamps: first=%s last=%s", times[0], times[-1])
        providers = Counter(
            ln.get("attributes", {}).get("meta", {}).get("event", {}).get("provider")
            for ln in lines
        )
        logger.info("  providers: %s", dict(providers))
        for ln in lines[:SAMPLE_LINES]:
            attrs = ln.get("attributes", {})
            logger.info("  sample: %s", scrub(str(attrs.get("message", ""))[:200]))
        if dump:
            (dump / f"logs_round{round_no}.json").write_text(json.dumps(body, indent=2))
        if round_no < ROUNDS:
            time.sleep(PAUSE_S)


# List machines with id, region, state and process group only
def probe_machines(http: httpx.Client, app: str, headers: dict[str, str]) -> None:
    resp = http.get(MACHINES_URL.format(app=app), headers=headers)
    logger.info("machines: HTTP %d", resp.status_code)
    if resp.status_code != 200:
        return
    for machine in resp.json():
        metadata = machine.get("config", {}).get("metadata", {})
        logger.info(
            "  id=%s region=%s state=%s fly_process_group=%s metadata_keys=%s",
            machine.get("id"),
            machine.get("region"),
            machine.get("state"),
            metadata.get("fly_process_group"),
            sorted(metadata),
        )


# Probe both APIs for the app given on the command line
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("app")
    parser.add_argument("--dump", type=Path)
    args = parser.parse_args()

    secret = load_settings().fly_api_token
    if secret is None:
        raise SystemExit("FLY_API_TOKEN is not set")
    with httpx.Client(timeout=30) as http:
        label, headers = pick_auth(http, args.app, secret.get_secret_value())
        logger.info("working auth form: %s", label)
        probe_logs(http, args.app, headers, args.dump)
        probe_machines(http, args.app, headers)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
