from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, model_validator

from aiops.core.rules import IgnoreRule


# Raised when a projects/*.yaml file is invalid; the message starts with the file name
class ConfigError(Exception):
    pass


# Base for every config model: unknown keys are errors
class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# Pull logs of one or more Fly apps
class FlySourceConfig(_StrictModel):
    type: Literal["fly"]
    apps: list[str] = Field(min_length=1)
    poll_interval_s: float = Field(default=5, gt=0)


# Union of all source configs; add new source types here
SourceConfig = Annotated[FlySourceConfig, Field(discriminator="type")]


# Probe an HTTP endpoint and alert after repeated failures
class HealthCheckConfig(_StrictModel):
    url: HttpUrl
    interval_s: float = Field(default=60, gt=0)
    timeout_s: float = Field(default=10, gt=0)
    failures_before_alert: int = Field(default=3, ge=1)


# Sources and health checks of one deployment environment
class EnvironmentConfig(_StrictModel):
    sources: list[SourceConfig] = []
    health_checks: list[HealthCheckConfig] = []


# One alert channel and the env var holding its recipients
class NotifyConfig(_StrictModel):
    channel: str
    to_env: str


# Per-project alerting and retention limits
class PolicyConfig(_StrictModel):
    daily_cap: int = Field(default=100, ge=1)
    digest_interval_min: int = Field(default=30, ge=1)
    retention_days: int = Field(default=30, ge=1)
    resolve_after_h: int = Field(default=24, ge=1)


# Drop events by logger and/or message regex
class IgnoreConfig(_StrictModel):
    logger: str | None = None
    message_regex: str | None = None

    # Require at least one condition and a regex that compiles
    @model_validator(mode="after")
    def _check(self) -> IgnoreConfig:
        if self.logger is None and self.message_regex is None:
            raise ValueError("ignore entry needs logger or message_regex")
        if self.message_regex is not None:
            try:
                re.compile(self.message_regex)
            except re.error as exc:
                raise ValueError(f"invalid message_regex {self.message_regex!r}: {exc}") from exc
        return self

    # Convert to the core rule used by the pipeline
    def to_rule(self) -> IgnoreRule:
        pattern = re.compile(self.message_regex) if self.message_regex is not None else None
        return IgnoreRule(logger=self.logger, message_regex=pattern)


# One monitored project, loaded from projects/<id>.yaml
class ProjectConfig(_StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    environments: dict[str, EnvironmentConfig] = Field(min_length=1)
    notify: list[NotifyConfig] = Field(min_length=1)
    policy: PolicyConfig = PolicyConfig()
    ignore: list[IgnoreConfig] = []


# Load and validate every projects/*.yaml, failing fast on any bad file
def load_projects(
    projects_dir: Path, env: Mapping[str, str], channels: Collection[str]
) -> dict[str, ProjectConfig]:
    projects: dict[str, ProjectConfig] = {}
    app_owners: dict[tuple[str, str], str] = {}
    for path in sorted(projects_dir.glob("*.yaml")):
        # Parse and validate the schema
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            project = ProjectConfig.model_validate(data)
        except (yaml.YAMLError, ValidationError) as exc:
            raise ConfigError(f"{path.name}: {exc}") from exc

        # Check rules that span the file name, the environment and other projects
        if path.stem != project.id:
            raise ConfigError(f"{path.name}: file name must match id {project.id!r}")
        for notify in project.notify:
            if notify.channel not in channels:
                raise ConfigError(f"{path.name}: unknown notify channel {notify.channel!r}")
            if not _split_addresses(env.get(notify.to_env, "")):
                raise ConfigError(f"{path.name}: env var {notify.to_env} is missing or empty")
        for environment in project.environments.values():
            for source in environment.sources:
                for app in source.apps:
                    owner = app_owners.setdefault((source.type, app), project.id)
                    if owner != project.id:
                        raise ConfigError(
                            f"{path.name}: {source.type} app {app!r} already used by {owner!r}"
                        )
        projects[project.id] = project
    return projects


# Recipient addresses of a project's channel, read from its env var
def recipients(project: ProjectConfig, channel: str, env: Mapping[str, str]) -> list[str]:
    return [
        address
        for notify in project.notify
        if notify.channel == channel
        for address in _split_addresses(env.get(notify.to_env, ""))
    ]


# Find which (project_id, environment) owns an app of a source type
def route_app(
    projects: Mapping[str, ProjectConfig], source: str, app: str
) -> tuple[str, str] | None:
    return next(
        (
            (project.id, env_name)
            for project in projects.values()
            for env_name, environment in project.environments.items()
            for src in environment.sources
            if src.type == source and app in src.apps
        ),
        None,
    )


# Split a comma-separated address list, dropping blanks
def _split_addresses(value: str) -> list[str]:
    return [address.strip() for address in value.split(",") if address.strip()]
