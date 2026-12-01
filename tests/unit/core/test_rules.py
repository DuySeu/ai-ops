from __future__ import annotations

import re

from aiops.core.models import Level
from aiops.core.rules import IgnoreRule, is_ignored, should_alert, should_store
from tests.factories import make_event


def test_should_store_and_alert_levels():
    assert not should_store(make_event(level=Level.INFO), [])
    assert should_store(make_event(level=Level.WARNING), [])
    assert not should_alert(make_event(level=Level.WARNING))
    assert should_alert(make_event(level=Level.ERROR))


def test_ignore_by_logger_and_regex():
    rules = [
        IgnoreRule(logger="uvicorn.access", message_regex=None),
        IgnoreRule(logger=None, message_regex=re.compile("client disconnected")),
    ]
    assert is_ignored(make_event(logger="uvicorn.access"), rules)
    assert is_ignored(make_event(message="x client disconnected"), rules)
    assert not is_ignored(make_event(), rules)
