from __future__ import annotations

from aiops.core.fingerprint import fingerprint, issue_title, normalize_message
from tests.factories import info_with, make_event


def test_fingerprint_ignores_line_number():
    a = make_event(exception=info_with(file="o.py", function="route"), line=10)
    b = make_event(exception=info_with(file="o.py", function="route"), line=99)
    assert fingerprint(a) == fingerprint(b)


def test_fingerprint_differs_by_project_and_service():
    e = make_event()
    assert fingerprint(e) != fingerprint(e.model_copy(update={"project_id": "other"}))
    assert fingerprint(e) != fingerprint(e.model_copy(update={"service": "ai-trip-api/app"}))


def test_normalize_message_strips_ids():
    m = "trip 123 job 9f1c2e3a-0000-4000-8000-000000000000 failed after 45s"
    assert normalize_message(m) == "trip <n> job <uuid> failed after <n>s"


def test_normalize_message_hex_needs_letter():
    assert normalize_message("ptr 0x7f3a2b1c4d50") == "ptr <hex>"
    assert normalize_message("user 10000000") == "user <n>"


def test_fingerprint_without_frame_uses_message():
    a = make_event(exception=info_with(type="ValueError", message="bad trip 1"))
    b = make_event(exception=info_with(type="ValueError", message="bad trip 2"))
    c = make_event(exception=info_with(type="ValueError", message="missing city"))
    assert fingerprint(a) == fingerprint(b)
    assert fingerprint(a) != fingerprint(c)


def test_issue_title_without_message_is_type():
    assert issue_title(make_event(exception=info_with(type="KeyboardInterrupt", message=""))) == (
        "KeyboardInterrupt"
    )


def test_issue_title_uses_the_file_basename():
    exc = info_with(type="ValueError", message="bad", file="/app/src/planning/x.py", function="go")
    assert issue_title(make_event(exception=exc)) == "ValueError: bad (x.py:go)"
