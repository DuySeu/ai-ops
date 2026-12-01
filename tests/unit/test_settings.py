from __future__ import annotations

import pytest
from pydantic import ValidationError

from aiops.settings import Settings, load_settings, runtime_env


def test_ingest_tokens_split_on_comma(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    monkeypatch.setenv("INGEST_TOKENS", "a, b")
    assert load_settings().ingest_tokens == ["a", "b"]


def test_defaults(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    s = load_settings()
    assert s.global_daily_cap == 400
    assert s.display_timezone == "Asia/Ho_Chi_Minh"


def test_missing_database_url_fails(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_runtime_env_prefers_process_env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("ALERT_RECIPIENTS_X=file@x.com\nONLY_FILE=1\n", encoding="utf-8")
    monkeypatch.setenv("ALERT_RECIPIENTS_X", "proc@x.com")
    env = runtime_env(env_file)
    assert env["ALERT_RECIPIENTS_X"] == "proc@x.com"
    assert env["ONLY_FILE"] == "1"
