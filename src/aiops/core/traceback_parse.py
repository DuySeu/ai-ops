from __future__ import annotations

import re

from aiops.core.models import ExceptionInfo

TRACEBACK_HEADER = "Traceback (most recent call last):"
FRAME_RE = re.compile(r'^[\s|]*File "(?P<file>[^"]+)", line \d+, in (?P<function>\S+)')
GROUP_PREFIX_RE = re.compile(r"^\s*\| ?")
EXCEPTION_LINE_RE = re.compile(r"^(?P<type>[A-Za-z_][\w.]*)(?::\s?(?P<msg>.*))?$")
# Installed packages and the standard library, skipped when choosing the frame to report
LIBRARY_PATH_RE = re.compile(
    r"[/\\](?:site-packages|dist-packages|\.venv|lib[/\\]python3\.\d+)[/\\]"
)
MESSAGE_END_RE = re.compile(
    r"^\s*$|^\s*\+-|^\d{4}-\d{2}-\d{2}|^\[?(?:DEBUG|INFO|WARN(?:ING)?|ERROR|CRITICAL)\b"
)


# Extract type, message and the innermost frame from a Python traceback, None if not one
def parse_python_traceback(text: str) -> ExceptionInfo | None:
    start = text.find(TRACEBACK_HEADER)
    if start < 0:
        return None
    lines = text[text.rfind("\n", 0, start) + 1 :].splitlines()

    # The exception line follows the innermost frame, the last one listed
    frames = [(i, m) for i, line in enumerate(lines) if (m := FRAME_RE.match(line))]
    if not frames:
        return None
    frame_index = frames[-1][0]

    # Report the innermost app frame, not the library line that raised (e.g. raise_for_status)
    frame = next(
        (m for _, m in reversed(frames) if not LIBRARY_PATH_RE.search(m["file"])), frames[-1][1]
    )

    # The exception line is the first unindented "Type[: message]" after that frame
    found = next(
        (
            (i, m)
            for i in range(frame_index + 1, len(lines))
            if (m := EXCEPTION_LINE_RE.match(GROUP_PREFIX_RE.sub("", lines[i], count=1)))
        ),
        None,
    )
    if found is None:
        return None
    exc_index, exc_match = found

    # The message continues until a blank, group-border or log-looking line
    end = exc_index + 1
    while end < len(lines) and not MESSAGE_END_RE.match(lines[end]):
        end += 1
    message = "\n".join([exc_match["msg"] or "", *lines[exc_index + 1 : end]]).strip()

    return ExceptionInfo(
        type=exc_match["type"],
        message=message,
        stacktrace="\n".join(lines[:end]).strip(),
        file=frame["file"],
        function=frame["function"],
    )
