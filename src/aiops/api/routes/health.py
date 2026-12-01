from __future__ import annotations

import logging
from typing import Any

import psycopg
from fastapi import APIRouter, HTTPException, Request
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from aiops.api.envelope import ApiResponse

READY_TIMEOUT_S = 5.0

logger = logging.getLogger(__name__)
router = APIRouter()


# Liveness or readiness of the process
class Status(BaseModel):
    status: str


# GET /health - Report that the process is up
@router.get("/health")
async def health() -> ApiResponse[Status]:
    return ApiResponse(success=True, data=Status(status="ok"))


# GET /ready - Report whether the database answers
@router.get("/ready")
async def ready(request: Request) -> ApiResponse[Status]:
    pool: AsyncConnectionPool[AsyncConnection[Any]] = request.app.state.pool
    try:
        async with pool.connection(timeout=READY_TIMEOUT_S) as conn:
            await conn.execute("SELECT 1")
    # PoolTimeout is a psycopg.OperationalError, so this covers an unreachable server too
    except psycopg.Error as exc:
        logger.warning("readiness check failed: %s", exc)
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return ApiResponse(success=True, data=Status(status="ready"))
