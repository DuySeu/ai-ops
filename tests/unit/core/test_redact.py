from __future__ import annotations

from aiops.core.redact import redact, redact_payload


def test_redact_secrets():
    s = redact(
        "OPENROUTER_API_KEY=sk-or-abcdefghijk Authorization: Bearer eyJabc.def "
        "url=postgresql://u:p@db:5432/x lat=21.02&lon=105.8"
    )
    assert "sk-or-abcdefghijk" not in s and "eyJabc" not in s and "u:p@" not in s
    assert "lat=*" in s and "lon=*" in s


def test_redact_payload_recurses():
    assert redact_payload({"a": ["token=abc"]}) == {"a": ["token=***"]}


def test_redact_payload_masks_secret_keys():
    payload = {"context": {"api_key": "abc", "password": "hunter2", "Token": 5, "city": "Hanoi"}}
    assert redact_payload(payload) == {
        "context": {"api_key": "***", "password": "***", "Token": "***", "city": "Hanoi"}
    }


def test_redact_quoted_keys():
    s = redact("{\"api_key\": \"abc\"} {'password': 'hunter2'}")
    assert "abc" not in s and "hunter2" not in s


def test_redact_basic_auth():
    s = redact("Authorization: Basic dXNlcjpwYXNz")
    assert "dXNlcjpwYXNz" not in s


def test_redact_url_credentials_any_scheme():
    s = redact("redis://admin:pw@cache:6379 https://u:p@host/x")
    assert "admin:pw" not in s and "u:p@" not in s
    assert "redis://***@cache" in s


def test_redact_key_does_not_cross_newline():
    assert redact("api_key=\nkeep me") == "api_key=\nkeep me"


def test_redact_payload_masks_coordinate_and_auth_keys():
    payload = {"context": {"lat": "21.02", "lon": "105.8", "Authorization": "Basic abc"}}
    assert redact_payload(payload) == {
        "context": {"lat": "***", "lon": "***", "Authorization": "***"}
    }
    assert redact_payload({"Cookie": "sid=1", "plate": "29A"}) == {"Cookie": "***", "plate": "29A"}


def test_redact_json_coordinates():
    s = redact('{"lat": 21.02, "lon": 105.8} {"latitude": "21.02", "lng": "105.8"}')
    assert "21.02" not in s and "105.8" not in s


def test_redact_url_password_containing_at():
    assert redact("postgres://user:pa@ss@host/db") == "postgres://***@host/db"
