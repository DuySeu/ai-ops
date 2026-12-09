"""The HTTP API: health, readiness and push ingest.

Run: `uvicorn aiops.api.main:app_factory --factory --port 8100`. On Windows add
`--loop asyncio:SelectorEventLoop`, because psycopg async cannot run on the Proactor loop.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI

from aiops.api.envelope import register_error_handlers
from aiops.api.routes import health, ingest
from aiops.config.projects import ProjectConfig, load_projects
from aiops.core.ports import PushParser
from aiops.notifiers.registry import known_channels
from aiops.settings import Settings, load_settings, runtime_env
from aiops.sources.registry import build_push_parsers
from aiops.storage.db import open_pool


# Build the app; tests inject settings, projects and parsers, production loads them at startup
def app_factory(
    *,
    settings: Settings | None = None,
    projects: Mapping[str, ProjectConfig] | None = None,
    parsers: Mapping[str, PushParser] | None = None,
) -> FastAPI:
    # Load config, open the pool and build parsers once, closing the pool on shutdown
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app_settings = settings or load_settings()
        logging.basicConfig(level=app_settings.log_level)
        # httpx logs every request at INFO; keep its warnings only
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
        app_projects = (
            projects
            if projects is not None
            else load_projects(app_settings.projects_dir, runtime_env(), known_channels())
        )
        app.state.settings = app_settings
        app.state.projects = app_projects
        app.state.parsers = parsers if parsers is not None else build_push_parsers(app_projects)
        async with await open_pool(app_settings.database_url) as pool:
            app.state.pool = pool
            yield

    app = FastAPI(title="ai-ops", lifespan=lifespan)
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(ingest.router)
    return app
