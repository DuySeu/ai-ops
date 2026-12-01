from __future__ import annotations

from pathlib import Path

import pytest

from aiops.config.projects import ConfigError, load_projects, recipients, route_app

ENV = {"ALERT_RECIPIENTS_AI_TRIP_PLANNER": "a@gmail.com, b@gmail.com"}
CHANNELS = {"gmail"}
DEMO_ENV = {"ALERT_RECIPIENTS_DEMO": "x@gmail.com"}


# Build a minimal valid project yaml, letting a test swap parts of it
def project_yaml(
    project_id: str = "demo",
    app: str = "demo-api",
    channel: str = "gmail",
    to_env: str = "ALERT_RECIPIENTS_DEMO",
    extra: str = "",
) -> str:
    return f"""\
id: {project_id}
environments:
  production:
    sources:
      - type: fly
        apps: [{app}]
notify:
  - channel: {channel}
    to_env: {to_env}
{extra}"""


# Write one project file into a temp projects dir
def write_yaml(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_repo_project_file():
    projects = load_projects(Path("projects"), ENV, channels=CHANNELS)
    p = projects["ai-trip-planner"]
    assert p.environments["production"].sources[0].apps == ["ai-trip-api"]
    assert p.policy.daily_cap == 100
    assert recipients(p, "gmail", ENV) == ["a@gmail.com", "b@gmail.com"]
    assert [rule.logger for rule in (i.to_rule() for i in p.ignore)] == ["uvicorn.access"]


def test_loads_valid_tmp_project(tmp_path):
    write_yaml(tmp_path, "demo.yaml", project_yaml())
    projects = load_projects(tmp_path, DEMO_ENV, channels=CHANNELS)
    assert list(projects) == ["demo"]
    assert projects["demo"].policy.resolve_after_h == 24


def test_file_name_must_match_id(tmp_path):
    write_yaml(tmp_path, "other.yaml", project_yaml())
    with pytest.raises(ConfigError, match="other.yaml"):
        load_projects(tmp_path, DEMO_ENV, channels=CHANNELS)


def test_unknown_channel_fails(tmp_path):
    write_yaml(tmp_path, "demo.yaml", project_yaml(channel="slack"))
    with pytest.raises(ConfigError, match="slack"):
        load_projects(tmp_path, DEMO_ENV, channels=CHANNELS)


@pytest.mark.parametrize("env", [{}, {"ALERT_RECIPIENTS_DEMO": " , "}])
def test_missing_recipient_env_fails(tmp_path, env):
    write_yaml(tmp_path, "demo.yaml", project_yaml())
    with pytest.raises(ConfigError, match="ALERT_RECIPIENTS_DEMO"):
        load_projects(tmp_path, env, channels=CHANNELS)


def test_same_app_in_two_projects_fails(tmp_path):
    write_yaml(tmp_path, "demo.yaml", project_yaml())
    write_yaml(tmp_path, "demo-two.yaml", project_yaml(project_id="demo-two"))
    with pytest.raises(ConfigError, match="demo-api"):
        load_projects(tmp_path, DEMO_ENV, channels=CHANNELS)


def test_bad_regex_fails(tmp_path):
    extra = 'ignore:\n  - message_regex: "("\n'
    write_yaml(tmp_path, "demo.yaml", project_yaml(extra=extra))
    with pytest.raises(ConfigError, match="demo.yaml"):
        load_projects(tmp_path, DEMO_ENV, channels=CHANNELS)


def test_empty_ignore_entry_fails(tmp_path):
    write_yaml(tmp_path, "demo.yaml", project_yaml(extra="ignore:\n  - {}\n"))
    with pytest.raises(ConfigError, match="demo.yaml"):
        load_projects(tmp_path, DEMO_ENV, channels=CHANNELS)


def test_unknown_key_fails(tmp_path):
    write_yaml(tmp_path, "demo.yaml", project_yaml(extra="colour: blue\n"))
    with pytest.raises(ConfigError, match="colour"):
        load_projects(tmp_path, DEMO_ENV, channels=CHANNELS)


def test_invalid_yaml_fails(tmp_path):
    write_yaml(tmp_path, "demo.yaml", "id: [unclosed\n")
    with pytest.raises(ConfigError, match="demo.yaml"):
        load_projects(tmp_path, DEMO_ENV, channels=CHANNELS)


def test_route_app():
    projects = load_projects(Path("projects"), ENV, channels=CHANNELS)
    assert route_app(projects, "fly", "ai-trip-api") == ("ai-trip-planner", "production")
    assert route_app(projects, "fly", "nope") is None
