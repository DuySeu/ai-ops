"""Projects: mirror the yaml configs, remember the last digest."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from aiops.config.projects import ProjectConfig
from aiops.storage.db import QUERIES_DIR, load_queries

QUERIES = load_queries(QUERIES_DIR / "projects.sql")


# Insert or refresh every project's stored config
async def upsert_projects(
    conn: AsyncConnection[Any], projects: Mapping[str, ProjectConfig]
) -> None:
    params = [
        {"id": project_id, "config": Jsonb(project.model_dump(mode="json"))}
        for project_id, project in projects.items()
    ]
    async with conn.cursor() as cur:
        await cur.executemany(QUERIES["upsert_project"], params)


# When the project's last digest was queued, None if never
async def get_last_digest_at(conn: AsyncConnection[Any], project_id: str) -> datetime | None:
    cur = await conn.execute(QUERIES["get_last_digest_at"], {"project_id": project_id})
    row = await cur.fetchone()
    return None if row is None else row[0]


# Record when the project's digest was queued
async def set_last_digest_at(conn: AsyncConnection[Any], project_id: str, at: datetime) -> None:
    await conn.execute(QUERIES["set_last_digest_at"], {"project_id": project_id, "at": at})
