from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
import pytest_asyncio
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg_pool import AsyncConnectionPool

from aiops.config.projects import ProjectConfig
from aiops.settings import load_settings
from aiops.storage.db import MIGRATIONS_DIR, apply_migrations, open_pool
from aiops.storage.repositories.projects import upsert_projects

HERE = Path(__file__).resolve().parent


# Every test in this folder needs Postgres
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.path.is_relative_to(HERE):
            item.add_marker(pytest.mark.integration)


# Tests run in "<dbname>_test" on the same server, never in the main database
@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def migrated_db() -> AsyncIterator[str]:
    database_url = load_settings().database_url
    test_name = f"{conninfo_to_dict(database_url)['dbname']}_test"

    # Create the test database on first use
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as admin:
        cur = await admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (test_name,))
        if await cur.fetchone() is None:
            await admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(test_name)))

    # Start every session from an empty schema
    conninfo = make_conninfo(database_url, dbname=test_name)
    async with await psycopg.AsyncConnection.connect(conninfo, autocommit=True) as conn:
        await conn.execute("DROP SCHEMA public CASCADE")
        await conn.execute("CREATE SCHEMA public")
        await apply_migrations(conn, MIGRATIONS_DIR)
    yield conninfo


# An autocommit connection to the test database with every table emptied
@pytest_asyncio.fixture
async def conn(migrated_db: str) -> AsyncIterator[psycopg.AsyncConnection[Any]]:
    async with await psycopg.AsyncConnection.connect(migrated_db, autocommit=True) as connection:
        cur = await connection.execute(
            "SELECT tablename FROM pg_tables "
            "WHERE schemaname = 'public' AND tablename <> 'schema_migrations'"
        )
        tables = [row[0] for row in await cur.fetchall()]
        await connection.execute(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE")
        yield connection


# A pool on the emptied test database, for code that takes a pool or needs two connections
@pytest_asyncio.fixture
async def pool(
    migrated_db: str, conn: psycopg.AsyncConnection[Any]
) -> AsyncIterator[AsyncConnectionPool[psycopg.AsyncConnection[Any]]]:
    db_pool = await open_pool(migrated_db, max_size=4)
    async with db_pool:
        yield db_pool


# Two test projects, each alerting by gmail to its own recipients env var
@pytest.fixture
def projects() -> dict[str, ProjectConfig]:
    return {
        project_id: ProjectConfig.model_validate(
            {
                "id": project_id,
                "environments": {"production": {}},
                "notify": [{"channel": "gmail", "to_env": to_env}],
            }
        )
        for project_id, to_env in (("p1", "R_P1"), ("p2", "R_P2"))
    }


# Project p1 stored in the projects table
@pytest_asyncio.fixture
async def project(
    conn: psycopg.AsyncConnection[Any], projects: dict[str, ProjectConfig]
) -> ProjectConfig:
    await upsert_projects(conn, {"p1": projects["p1"]})
    return projects["p1"]


# Project p2 stored in the projects table
@pytest_asyncio.fixture
async def project2(
    conn: psycopg.AsyncConnection[Any], projects: dict[str, ProjectConfig]
) -> ProjectConfig:
    await upsert_projects(conn, {"p2": projects["p2"]})
    return projects["p2"]
