"""Build the configured alert channels; add a new channel here."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from aiops.core.ports import Notifier
from aiops.notifiers.gmail.notifier import GmailNotifier
from aiops.settings import Settings


# Channel names a project yaml may use, configured or not
def known_channels() -> set[str]:
    return {GmailNotifier.channel}


# One notifier per channel whose credentials are set
def build_notifiers(settings: Settings) -> dict[str, Notifier]:
    notifiers: dict[str, Notifier] = {}
    if settings.gmail_user and settings.gmail_app_password:
        notifiers[GmailNotifier.channel] = GmailNotifier(
            settings.gmail_user,
            settings.gmail_app_password.get_secret_value(),
            tz=ZoneInfo(settings.display_timezone),
        )
    return notifiers
