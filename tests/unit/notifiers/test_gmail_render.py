from __future__ import annotations

from zoneinfo import ZoneInfo

from aiops.core.models import Alert, AlertKind
from aiops.notifiers.gmail.render import render_email
from tests.factories import new_alert

VN = ZoneInfo("Asia/Ho_Chi_Minh")


def test_subject_new_and_reopened():
    e = render_email(new_alert(title="OpenRouterError: 429 (orchestrator.py:route)"), VN)
    assert e.subject == (
        "[ai-ops][ai-trip-planner][production][ai-trip-api/worker][ERROR] "
        "OpenRouterError: 429 (orchestrator.py:route)"
    )
    assert "[REOPENED]" in render_email(new_alert(kind=AlertKind.REOPENED), VN).subject


def test_body_contains_hint_and_vn_time():
    e = render_email(new_alert(first_seen="2026-11-30T03:00:00+00:00"), VN)
    assert "fly logs -a ai-trip-api" in e.text and "2026-11-30 10:00:00" in e.text
    assert "2026-11-30 10:00:00 (GMT+7)" in e.html


def test_naive_timestamp_is_utc():
    assert (
        "2026-11-30 10:00:00 (GMT+7)"
        in render_email(new_alert(first_seen="2026-11-30T03:00:00"), VN).text
    )


def test_html_escapes_message():
    assert "<script>" not in render_email(new_alert(message="<script>x</script>"), VN).html


def test_subjects_of_health_digest_and_cap():
    down = {"project_id": "p1", "environment": "production", "url": "https://a.dev/ready"}
    cases = [
        (AlertKind.DOWN, down, "[ai-ops][p1][production][DOWN] https://a.dev/ready"),
        (
            AlertKind.RECOVERED,
            {**down, "downtime_s": 240},
            "[ai-ops][p1][production][RECOVERED] https://a.dev/ready (down 0:04:00)",
        ),
        (
            AlertKind.DIGEST,
            {"project_id": "p1", "issues": [{"title": "a"}, {"title": "b"}]},
            "[ai-ops][p1][DIGEST] 2 issue có lần lặp mới",
        ),
        (
            AlertKind.CAP_REACHED,
            {"project_id": "p1", "cap": 100},
            "[ai-ops][p1][CAP] Đã chạm trần 100 email/ngày, tạm dừng đến 00:00 UTC",
        ),
    ]
    for kind, payload, subject in cases:
        assert render_email(Alert(project_id="p1", kind=kind, payload=payload), VN).subject == (
            subject
        )


def test_digest_body_lists_issues():
    issue = {
        "title": "KeyError: x",
        "service": "api",
        "new_count": 3,
        "total_count": 9,
        "last_seen": "2026-11-30T03:00:00+00:00",
    }
    e = render_email(Alert(project_id="p1", kind=AlertKind.DIGEST, payload={"issues": [issue]}), VN)
    assert "KeyError: x" in e.text and "2026-11-30 10:00:00" in e.text and "KeyError: x" in e.html
