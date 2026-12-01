from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from aiops.core.models import AlertKind
from aiops.core.policy import CapVerdict, Decision, cap_verdict, decide, utc_day_start


@pytest.mark.parametrize(
    "status,expected",
    [(None, Decision.NEW), ("resolved", Decision.REOPENED), ("open", Decision.REPEAT)],
)
def test_decide(status, expected):
    assert decide(status) is expected


def test_cap_project_reached_sends_one_notice():
    assert cap_verdict(AlertKind.NEW, 100, 100, False, 100, 400) is CapVerdict.SEND_CAP_NOTICE
    assert cap_verdict(AlertKind.NEW, 100, 100, True, 101, 400) is CapVerdict.DROP


def test_cap_global_drops_digest_first():
    assert cap_verdict(AlertKind.DIGEST, 0, 100, False, 360, 400) is CapVerdict.DROP
    assert cap_verdict(AlertKind.NEW, 0, 100, False, 360, 400) is CapVerdict.SEND
    assert cap_verdict(AlertKind.DOWN, 0, 100, False, 400, 400) is CapVerdict.DROP


def test_cap_notice_itself_only_respects_global_cap():
    assert cap_verdict(AlertKind.CAP_REACHED, 100, 100, True, 399, 400) is CapVerdict.SEND
    assert cap_verdict(AlertKind.CAP_REACHED, 0, 100, False, 400, 400) is CapVerdict.DROP


def test_utc_day_start_uses_utc_midnight():
    vn = timezone(timedelta(hours=7))
    assert utc_day_start(datetime(2026, 12, 1, 3, 0, tzinfo=vn)) == datetime(
        2026, 11, 30, tzinfo=UTC
    )
