"""Send alerts as multipart emails through Gmail SMTP with an App Password."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from email.message import EmailMessage
from typing import Any
from zoneinfo import ZoneInfo

import aiosmtplib

from aiops.core.models import Alert
from aiops.core.ports import NotifyError
from aiops.notifiers.gmail.render import render_email

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
SMTP_TIMEOUT_S = 30

# Same call shape as aiosmtplib.send, so tests can pass a fake
type SendFn = Callable[..., Awaitable[Any]]


# Gmail delivery channel
class GmailNotifier:
    channel = "gmail"

    # Keep the Gmail credentials, the SMTP send function and the display timezone
    def __init__(
        self, user: str, app_password: str, *, send: SendFn = aiosmtplib.send, tz: ZoneInfo
    ) -> None:
        self._user = user
        self._app_password = app_password
        self._send = send
        self._tz = tz

    # Render the alert and send it to every recipient in one message
    async def send(self, alert: Alert, recipients: Sequence[str]) -> None:
        email = render_email(alert, self._tz)
        msg = EmailMessage()
        msg["Subject"] = email.subject
        msg["From"] = self._user
        msg["To"] = ", ".join(recipients)
        msg.set_content(email.text)
        msg.add_alternative(email.html, subtype="html")

        try:
            await self._send(
                msg,
                hostname=SMTP_HOST,
                port=SMTP_PORT,
                start_tls=True,
                username=self._user,
                password=self._app_password,
                timeout=SMTP_TIMEOUT_S,
            )
        except aiosmtplib.SMTPRecipientsRefused as exc:
            # The server's reply names the addresses, which must not reach logs or the outbox
            count = len(exc.recipients)
            raise NotifyError(f"gmail send failed: {count} recipients refused") from exc
        except aiosmtplib.SMTPRecipientRefused as exc:
            raise NotifyError("gmail send failed: 1 recipient refused") from exc
        except (aiosmtplib.SMTPException, OSError) as exc:
            raise NotifyError(f"gmail send failed: {exc}") from exc
