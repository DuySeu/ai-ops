"""Build the configured log sources: pull sources for the worker, push parsers for the API."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from aiops.config.projects import ConfigError, ProjectConfig
from aiops.core.ports import PullSource, PushParser
from aiops.settings import Settings
from aiops.sources.fly.client import FlyLogsClient, FlyMachinesClient
from aiops.sources.fly.parser import FlyPushParser
from aiops.sources.fly.puller import FlyPuller


# One pull source per (project, environment, source, app); Fly sources need FLY_API_TOKEN
def build_pull_sources(
    projects: Mapping[str, ProjectConfig],
    settings: Settings,
    pool: AsyncConnectionPool[AsyncConnection[Any]],
    http: httpx.AsyncClient,
) -> list[PullSource]:
    fly_apps = [
        (project.id, env_name, app, source.poll_interval_s)
        for project in projects.values()
        for env_name, environment in project.environments.items()
        for source in environment.sources
        if source.type == "fly"
        for app in source.apps
    ]
    if not fly_apps:
        return []
    token = "" if settings.fly_api_token is None else settings.fly_api_token.get_secret_value()
    if not token.strip():
        raise ConfigError("FLY_API_TOKEN is required by the fly sources in projects/*.yaml")

    # One client pair shared by every puller, so the machines cache is shared too
    logs = FlyLogsClient(http, settings.fly_api_base, token)
    machines = FlyMachinesClient(http, token)
    return [
        FlyPuller(logs, machines, pool, project_id, env_name, app, interval_s)
        for project_id, env_name, app, interval_s in fly_apps
    ]


# Parsers for POST /ingest/{source}
def build_push_parsers(projects: Mapping[str, ProjectConfig]) -> Mapping[str, PushParser]:
    return {"fly": FlyPushParser(projects)}
