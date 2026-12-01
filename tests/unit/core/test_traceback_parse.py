from __future__ import annotations

from aiops.core.traceback_parse import parse_python_traceback

TB = """Traceback (most recent call last):
  File "/app/src/api/routes/chat.py", line 40, in post_message
    reply = orchestrate(msg)
  File "/app/src/orchestration/orchestrator.py", line 142, in route
    raise OpenRouterError("429 Too Many Requests")
models.errors.OpenRouterError: 429 Too Many Requests"""


def test_parse_takes_last_frame():
    info = parse_python_traceback(TB)
    assert info is not None
    assert info.type == "models.errors.OpenRouterError"
    assert info.message == "429 Too Many Requests"
    assert info.file == "/app/src/orchestration/orchestrator.py"
    assert info.function == "route"


def test_parse_non_traceback_is_none():
    assert parse_python_traceback("just text") is None


FRAME = 'Traceback (most recent call last):\n  File "/app/x.py", line 3, in run\n    do()\n'


def test_parse_multiline_message():
    info = parse_python_traceback(FRAME + "ValueError: line one\nline two")
    assert info is not None
    assert info.type == "ValueError"
    assert info.message == "line one\nline two"


def test_parse_pydantic_validation_error():
    text = (
        FRAME + "pydantic_core._pydantic_core.ValidationError: 1 validation error for Trip\n"
        "name\n  Field required [type=missing]\n"
        "    For further information visit https://errors.pydantic.dev/2/v/missing"
    )
    info = parse_python_traceback(text)
    assert info is not None
    assert info.type == "pydantic_core._pydantic_core.ValidationError"
    assert info.message.startswith("1 validation error for Trip")


def test_parse_ignores_trailing_log_lines():
    info = parse_python_traceback(FRAME + "ValueError: bad\nINFO:  127.0.0.1 - GET / 200")
    assert info is not None
    assert info.type == "ValueError"
    assert info.message == "bad"
    assert "127.0.0.1" not in info.stacktrace


def test_parse_truncated_traceback_is_none():
    assert parse_python_traceback(FRAME + "    raise ValueError(") is None


def test_parse_no_message_and_caret_lines():
    info = parse_python_traceback(FRAME + "    ^^^^\nKeyboardInterrupt")
    assert info is not None
    assert info.type == "KeyboardInterrupt"
    assert info.message == ""


def test_parse_chained_takes_final_exception():
    text = (
        FRAME
        + "KeyError: 'a'\n\nDuring handling of the above exception, another exception occurred:\n\n"
        'Traceback (most recent call last):\n  File "/app/y.py", line 9, in handle\n    raise X\n'
        "RuntimeError: wrapped"
    )
    info = parse_python_traceback(text)
    assert info is not None
    assert (info.type, info.message, info.file, info.function) == (
        "RuntimeError",
        "wrapped",
        "/app/y.py",
        "handle",
    )


def test_parse_exception_group():
    text = (
        "  + Exception Group Traceback (most recent call last):\n"
        '  |   File "/app/g.py", line 1, in main\n'
        '  |     raise ExceptionGroup("eg", [ValueError(1)])\n'
        "  | ExceptionGroup: eg (1 sub-exception)\n"
        "  +-+---------------- 1 ----------------\n"
        "    | ValueError: 1\n"
        "    +------------------------------------"
    )
    info = parse_python_traceback(text)
    assert info is not None
    assert (info.type, info.message, info.function) == (
        "ExceptionGroup",
        "eg (1 sub-exception)",
        "main",
    )


def test_parse_add_note_goes_into_message():
    info = parse_python_traceback(FRAME + "ValueError: bad\nnote: check config")
    assert info is not None
    assert info.type == "ValueError"
    assert "check config" in info.message


HTTPX_TB = """Traceback (most recent call last):
  File "/app/src/planning/places.py", line 31, in fetch_places
    response.raise_for_status()
  File "/opt/venv/lib/python3.12/site-packages/httpx/_models.py", line 829, in raise_for_status
    raise HTTPStatusError(message, request=request, response=self)
httpx.HTTPStatusError: Server error '503 Service Unavailable' for url 'https://x.test/'"""


def test_parse_prefers_the_innermost_app_frame():
    info = parse_python_traceback(HTTPX_TB)
    assert info is not None and info.type == "httpx.HTTPStatusError"
    assert (info.file, info.function) == ("/app/src/planning/places.py", "fetch_places")


def test_parse_library_only_traceback_takes_innermost():
    lib_only = HTTPX_TB.replace("/app/src/planning/places.py", "/usr/lib/python3.12/asyncio/x.py")
    info = parse_python_traceback(lib_only)
    assert info is not None and info.function == "raise_for_status"
