from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo

import aiosmtplib
import pytest

from aiops.core.ports import NotifyError
from aiops.notifiers.gmail.notifier import GmailNotifier
from tests.factories import new_alert

VN = ZoneInfo("Asia/Ho_Chi_Minh")


async def test_gmail_notifier_builds_message():
    sent: list[tuple[Any, dict[str, Any]]] = []

    async def fake_send(msg: Any, **kw: Any) -> None:
        sent.append((msg, kw))

    await GmailNotifier("me@gmail.com", "pw", send=fake_send, tz=VN).send(
        new_alert(), ["a@x.com", "b@x.com"]
    )
    msg, kw = sent[0]
    assert msg["To"] == "a@x.com, b@x.com" and msg["From"] == "me@gmail.com"
    assert kw["hostname"] == "smtp.gmail.com" and kw["port"] == 587
    assert kw["start_tls"] is True and kw["username"] == "me@gmail.com" and kw["password"] == "pw"
    assert [part.get_content_type() for part in msg.iter_parts()] == ["text/plain", "text/html"]


async def test_gmail_wraps_smtp_errors():
    async def boom(msg: Any, **kw: Any) -> None:
        raise aiosmtplib.SMTPAuthenticationError(535, "bad")

    with pytest.raises(NotifyError):
        await GmailNotifier("me", "pw", send=boom, tz=VN).send(new_alert(), ["a@x.com"])


async def test_gmail_wraps_connection_errors():
    async def down(msg: Any, **kw: Any) -> None:
        raise ConnectionRefusedError("refused")

    with pytest.raises(NotifyError):
        await GmailNotifier("me", "pw", send=down, tz=VN).send(new_alert(), ["a@x.com"])


@pytest.mark.parametrize(
    "error",
    [
        aiosmtplib.SMTPRecipientsRefused(
            [aiosmtplib.SMTPRecipientRefused(550, "<a@x.com> unknown", "a@x.com")] * 2
        ),
        aiosmtplib.SMTPRecipientRefused(550, "<a@x.com> unknown", "a@x.com"),
    ],
)
async def test_gmail_refused_recipients_error_hides_addresses(error):
    async def refuse(msg: Any, **kw: Any) -> None:
        raise error

    with pytest.raises(NotifyError) as caught:
        await GmailNotifier("me", "pw", send=refuse, tz=VN).send(new_alert(), ["a@x.com"])
    assert "@" not in str(caught.value) and "refused" in str(caught.value)
