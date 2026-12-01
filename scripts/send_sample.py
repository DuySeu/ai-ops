"""Push one fake Fly log event (NATS format) to POST /ingest/fly and print the response.

Run from the repo root: PYTHONPATH=src uv run python scripts/send_sample.py [--url URL] [--app APP]
[--level LEVEL]. The bearer token is the first of INGEST_TOKENS (environment or .env). Every run
gets a new source_id, but the same traceback, so repeated runs land on one issue.
"""

from __future__ import annotations

import argparse
import json
import secrets
from datetime import UTC, datetime

import httpx

from aiops.settings import load_settings

FAKE_TRACEBACK = """Traceback (most recent call last):
  File "/app/src/api/routes/trips.py", line 88, in create_trip
    plan = await planner.plan(request)
  File "/app/src/planner/service.py", line 142, in plan
    raise PlannerError("upstream model returned no itinerary")
src.planner.errors.PlannerError: upstream model returned no itinerary"""


# Build a NATS event whose message is a JSON log record like trip-planner writes
def sample_event(app: str, level: str) -> dict[str, object]:
    now = datetime.now(UTC)
    record = {
        "ts": now.isoformat(),
        "level": level,
        "logger": "src.api.routes.trips",
        "file": "src/api/routes/trips.py",
        "line": 88,
        "func": "create_trip",
        "msg": "send_sample: trip planning failed",
        "exc": FAKE_TRACEBACK,
        "ctx": {"request_id": secrets.token_hex(16)},
    }
    return {
        "event": {"provider": "app"},
        # A random instance makes the derived source_id unique per run
        "fly": {"app": {"instance": secrets.token_hex(7), "name": app}, "region": "sin"},
        "host": "0000",
        "log": {"level": "info"},
        "message": json.dumps(record),
        "timestamp": now.isoformat().replace("+00:00", "Z"),
    }


# Send one sample event and print the API's answer
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8100")
    parser.add_argument("--app", default="ai-trip-api")
    parser.add_argument("--level", default="ERROR")
    args = parser.parse_args()

    tokens = load_settings().ingest_tokens
    if not tokens:
        raise SystemExit("INGEST_TOKENS is empty")
    response = httpx.post(
        f"{args.url.rstrip('/')}/ingest/fly",
        json=[sample_event(args.app, args.level)],
        headers={"Authorization": f"Bearer {tokens[0]}"},
        timeout=10,
    )
    print(response.status_code, response.text)


if __name__ == "__main__":
    main()
