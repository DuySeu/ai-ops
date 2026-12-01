from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

from dotenv import dotenv_values
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


# Typed runtime config, read from the environment and .env
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    fly_api_token: SecretStr | None = None
    fly_api_base: str = "https://api.fly.io"
    gmail_user: str | None = None
    gmail_app_password: SecretStr | None = None
    ingest_tokens: Annotated[list[str], NoDecode] = []
    projects_dir: Path = Path("projects")
    global_daily_cap: int = 400
    display_timezone: str = "Asia/Ho_Chi_Minh"
    log_level: str = "INFO"

    # Split a comma-separated token string, dropping blanks
    @field_validator("ingest_tokens", mode="before")
    @classmethod
    def _split_tokens(cls, value: object) -> object:
        if isinstance(value, str):
            return [token.strip() for token in value.split(",") if token.strip()]
        return value


# Load settings once at startup
def load_settings() -> Settings:
    return Settings()


# The process environment over .env, for per-project names like ALERT_RECIPIENTS_<PROJECT>
def runtime_env(env_file: Path = Path(".env")) -> dict[str, str]:
    from_file = {k: v for k, v in dotenv_values(env_file).items() if v is not None}
    return {**from_file, **os.environ}
