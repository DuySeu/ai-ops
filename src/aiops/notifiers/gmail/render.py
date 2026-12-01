"""Turn an alert into an email subject plus text and HTML bodies (design 5.5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from aiops.core.models import Alert, AlertKind

TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates", encoding="utf-8"),
    autoescape=select_autoescape(enabled_extensions=("html.j2",), default_for_string=True),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)
MISSING = "-"


# A rendered email, ready to put in a message
@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    text: str
    html: str


# Build the subject and both bodies, showing times in `tz`
def render_email(alert: Alert, tz: ZoneInfo) -> RenderedEmail:
    p = alert.payload
    project = alert.project_id
    environment = p.get("environment", MISSING)
    fields: list[tuple[str, Any]] = [("Dự án", project), ("Môi trường", environment)]
    blocks: list[tuple[str, str]] = []
    issues: list[dict[str, Any]] = []

    # Subject, heading and body parts for each kind
    match alert.kind:
        case AlertKind.NEW | AlertKind.REOPENED:
            reopened = "[REOPENED] " if alert.kind is AlertKind.REOPENED else ""
            subject = (
                f"[ai-ops][{project}][{environment}][{p.get('service', MISSING)}]"
                f"[{p.get('level', MISSING)}] {reopened}{p.get('title', MISSING)}"
            )
            heading = f"{'Lỗi tái phát' if reopened else 'Lỗi mới'}: {p.get('title', MISSING)}"
            fields += [
                ("Service", p.get("service")),
                ("Instance", p.get("instance")),
                ("Region", p.get("region")),
                ("Mức", p.get("level")),
                ("Lần đầu", _local_time(p.get("first_seen"), tz)),
                ("Gần nhất", _local_time(p.get("last_seen"), tz)),
                ("Số lần", p.get("count")),
            ]
            fields += [(f"context.{key}", value) for key, value in p.get("context", {}).items()]
            blocks.append(("Message", str(p.get("message", ""))))
            exc = p.get("exception")
            if exc:
                blocks.append(
                    ("Stacktrace", exc.get("stacktrace") or f"{exc['type']}: {exc['message']}")
                )
            if p.get("hint"):
                blocks.append(("Xem thêm", p["hint"]))
        case AlertKind.DOWN:
            subject = f"[ai-ops][{project}][{environment}][DOWN] {p.get('url', MISSING)}"
            heading = f"Health check hỏng: {p.get('url', MISSING)}"
            fields += [
                ("URL", p.get("url")),
                ("Hỏng từ", _local_time(p.get("since"), tz)),
                ("Số lần hỏng liên tiếp", p.get("failures")),
                ("Lỗi gần nhất", p.get("last_error")),
            ]
        case AlertKind.RECOVERED:
            downtime = timedelta(seconds=int(p.get("downtime_s", 0)))
            subject = (
                f"[ai-ops][{project}][{environment}][RECOVERED] {p.get('url', MISSING)} "
                f"(down {downtime})"
            )
            heading = f"Health check đã hồi phục: {p.get('url', MISSING)}"
            fields += [("URL", p.get("url")), ("Thời gian down", downtime)]
        case AlertKind.DIGEST:
            issues = [
                {
                    "title": issue.get("title", MISSING),
                    "service": issue.get("service", MISSING),
                    "new_count": issue.get("new_count", MISSING),
                    "total_count": issue.get("total_count", MISSING),
                    "last_seen": _local_time(issue.get("last_seen"), tz),
                }
                for issue in p.get("issues", [])
            ]
            subject = f"[ai-ops][{project}][DIGEST] {len(issues)} issue có lần lặp mới"
            heading = f"{len(issues)} issue có lần lặp mới"
            fields = [("Dự án", project)]
        case AlertKind.CAP_REACHED:
            cap = p.get("cap", MISSING)
            subject = (
                f"[ai-ops][{project}][CAP] Đã chạm trần {cap} email/ngày, tạm dừng đến 00:00 UTC"
            )
            heading = f"Đã chạm trần {cap} email/ngày"
            fields = [("Dự án", project), ("Trần", cap)]
            blocks.append(("Ghi chú", "Cảnh báo của dự án tạm dừng đến 00:00 UTC."))

    # A header value must be one line
    subject = " ".join(subject.split())
    context = {
        "heading": heading,
        "fields": [(label, MISSING if value is None else value) for label, value in fields],
        "blocks": blocks,
        "issues": issues,
    }
    return RenderedEmail(
        subject=subject,
        text=TEMPLATES.get_template("alert.txt.j2").render(context),
        html=TEMPLATES.get_template("alert.html.j2").render(context),
    )


# Show an ISO timestamp from the payload as "YYYY-MM-DD HH:MM:SS (GMT+7)" in `tz`
def _local_time(value: str | None, tz: ZoneInfo) -> str:
    if not value:
        return MISSING
    parsed = datetime.fromisoformat(value)
    # A timestamp without an offset is taken as UTC, like everything stored
    local = (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(tz)
    offset = local.utcoffset() or timedelta()
    minutes = int(offset.total_seconds()) // 60
    sign = "-" if minutes < 0 else "+"
    hours, rest = divmod(abs(minutes), 60)
    gmt = f"GMT{sign}{hours}" + (f":{rest:02d}" if rest else "")
    return f"{local:%Y-%m-%d %H:%M:%S} ({gmt})"
