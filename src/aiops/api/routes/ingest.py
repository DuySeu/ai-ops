from __future__ import annotations

import hmac
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from aiops.api.envelope import ApiResponse
from aiops.config.projects import ProjectConfig
from aiops.core.ports import PushParser
from aiops.processing import ingest_events

MAX_BODY_BYTES = 5 * 1024 * 1024
BEARER = "Bearer "

router = APIRouter()


# What one push did
class IngestSummary(BaseModel):
    accepted: int
    stored: int
    duplicates: int


# POST /ingest/{source} - Parse a pushed batch of log lines and store its events
@router.post("/ingest/{source}")
async def ingest(source: str, request: Request) -> ApiResponse[IngestSummary]:
    state = request.app.state
    tokens: list[str] = state.settings.ingest_tokens
    parsers: Mapping[str, PushParser] = state.parsers
    projects: Mapping[str, ProjectConfig] = state.projects
    pool: AsyncConnectionPool[AsyncConnection[Any]] = state.pool

    # Check the bearer token against every configured one; no tokens means nobody gets in
    header = request.headers.get("authorization", "")
    given = header.removeprefix(BEARER).encode() if header.startswith(BEARER) else b""
    matches = [hmac.compare_digest(given, token.encode()) for token in tokens]
    if not given or not any(matches):
        raise HTTPException(status_code=401, detail="missing or invalid token")

    parser = parsers.get(source)
    if parser is None:
        raise HTTPException(status_code=404, detail=f"unknown source {source!r}")

    # Refuse a body over the limit, whether or not Content-Length declares it
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="body larger than 5 MB")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="body larger than 5 MB")

    # Parse JSON, then the source's own format
    try:
        events = parser.parse(json.loads(body))
    except ValueError as exc:  # json.JSONDecodeError is a ValueError
        raise HTTPException(status_code=422, detail=f"invalid payload: {exc}") from exc

    async with pool.connection() as conn:
        result = await ingest_events(conn, events, projects, datetime.now(UTC))
    return ApiResponse(
        success=True,
        data=IngestSummary(
            accepted=len(events), stored=result.stored, duplicates=result.duplicates
        ),
    )
