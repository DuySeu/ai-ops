from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest_asyncio

from aiops.api.main import app_factory
from aiops.config.projects import ProjectConfig
from aiops.core.models import LogEvent
from aiops.core.ports import PushParser
from aiops.settings import Settings
from aiops.storage.repositories.projects import upsert_projects
from tests.factories import make_event

AUTH = {"Authorization": "Bearer t1"}
NATS_SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "fly" / "nats_event_sample.json"


# Stands in for the Fly parser until Task 7: a list payload becomes one ERROR event of p1
class FakeFlyParser:
    name = "fly"

    # Reject anything but a list, like the real parser
    def parse(self, payload: Any) -> Sequence[LogEvent]:
        if not isinstance(payload, list):
            raise ValueError("payload must be a list")
        return [make_event(source="fly", source_id=str(i)) for i, _ in enumerate(payload)]


# An API client on the test database, with the lifespan running and token t1 accepted
@asynccontextmanager
async def api_client(
    database_url: str,
    projects: Mapping[str, ProjectConfig],
    parsers: Mapping[str, PushParser] | None,
) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(database_url=database_url, ingest_tokens=["t1"])
    app = app_factory(settings=settings, projects=projects, parsers=parsers)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as http,
    ):
        yield http


# The API with the fake parser standing in for fly
@pytest_asyncio.fixture
async def client(
    migrated_db: str, project: ProjectConfig, projects: dict[str, ProjectConfig]
) -> AsyncIterator[httpx.AsyncClient]:
    async with api_client(migrated_db, projects, {"fly": FakeFlyParser()}) as http:
        yield http


# The API with the real push parsers, project p1 owning the Fly app ai-trip-api
@pytest_asyncio.fixture
async def fly_client(
    migrated_db: str, conn: psycopg.AsyncConnection[Any]
) -> AsyncIterator[httpx.AsyncClient]:
    project = ProjectConfig.model_validate(
        {
            "id": "p1",
            "environments": {"production": {"sources": [{"type": "fly", "apps": ["ai-trip-api"]}]}},
            "notify": [{"channel": "gmail", "to_env": "R_P1"}],
        }
    )
    await upsert_projects(conn, {"p1": project})
    async with api_client(migrated_db, {"p1": project}, None) as http:
        yield http


async def test_health(client: httpx.AsyncClient) -> None:
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"success": True, "data": {"status": "ok"}, "error": None}


async def test_ready(client: httpx.AsyncClient) -> None:
    r = await client.get("/ready")
    assert r.status_code == 200
    assert r.json()["data"] == {"status": "ready"}


async def test_ingest_requires_token(client: httpx.AsyncClient) -> None:
    r = await client.post("/ingest/fly", json=[])
    assert r.status_code == 401 and r.json()["success"] is False and r.json()["error"]


async def test_ingest_rejects_wrong_token(client: httpx.AsyncClient) -> None:
    r = await client.post("/ingest/fly", json=[], headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


async def test_ingest_unknown_source(client: httpx.AsyncClient) -> None:
    r = await client.post("/ingest/nope", json=[], headers=AUTH)
    assert r.status_code == 404 and r.json()["success"] is False


async def test_ingest_bad_payload(client: httpx.AsyncClient) -> None:
    r = await client.post("/ingest/fly", json={"not": "a list"}, headers=AUTH)
    assert r.status_code == 422 and r.json()["error"]


async def test_ingest_invalid_json(client: httpx.AsyncClient) -> None:
    r = await client.post("/ingest/fly", content=b"{not json", headers=AUTH)
    assert r.status_code == 422


async def test_ingest_too_large(client: httpx.AsyncClient) -> None:
    r = await client.post("/ingest/fly", content=b"x" * (5 * 1024 * 1024 + 1), headers=AUTH)
    assert r.status_code == 413 and r.json()["success"] is False


# The NATS sample has a WARNING, a crash exit, an INFO (not stored) and a Fly health WARNING
async def test_ingest_fly_sample_stores(fly_client: httpx.AsyncClient) -> None:
    sample = json.loads(NATS_SAMPLE.read_text(encoding="utf-8"))
    r = await fly_client.post("/ingest/fly", json=sample, headers=AUTH)
    assert r.status_code == 200
    assert r.json()["data"] == {"accepted": 4, "stored": 3, "duplicates": 0}

    # Shippers retry, so the same batch again is all duplicates
    r = await fly_client.post("/ingest/fly", json=sample, headers=AUTH)
    assert r.json()["data"] == {"accepted": 4, "stored": 0, "duplicates": 3}


async def test_ingest_fly_rejects_non_list(fly_client: httpx.AsyncClient) -> None:
    r = await fly_client.post("/ingest/fly", json={"not": "a list"}, headers=AUTH)
    assert r.status_code == 422


async def test_ingest_with_fake_parser_stores(client: httpx.AsyncClient) -> None:
    r = await client.post("/ingest/fly", json=[{"line": 1}], headers=AUTH)
    assert r.status_code == 200
    assert r.json()["data"] == {"accepted": 1, "stored": 1, "duplicates": 0}


async def test_unknown_route_uses_envelope(client: httpx.AsyncClient) -> None:
    r = await client.get("/nowhere")
    assert r.status_code == 404 and r.json()["success"] is False
