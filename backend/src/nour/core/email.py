"""Email adapters: console (dev), mailpit (SMTP dev), brevo/resend (HTTP, P11). Never logs bodies."""

from __future__ import annotations

import asyncio
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

import structlog

from nour.config import Settings

log = structlog.get_logger("nour.email")


@dataclass
class Email:
    to: str
    subject: str
    text: str
    tag: str = "generic"


class EmailSender(Protocol):
    async def send(self, email: Email) -> None: ...


@dataclass
class MemoryEmail:
    """Test/console outbox. Console mode prints only in APP_ENV=local so developers can click links."""

    print_to_console: bool = False
    outbox: list[Email] = field(default_factory=list)

    async def send(self, email: Email) -> None:
        self.outbox.append(email)
        log.info("email_queued", tag=email.tag)
        if self.print_to_console:  # pragma: no cover - developer convenience only
            print(f"\n--- DEV EMAIL ({email.tag}) ---\n{email.subject}\n{email.text}\n---\n", flush=True)


@dataclass
class MailpitEmail:
    host: str
    port: int
    sender: str = "Noor <no-reply@nour.local>"

    async def send(self, email: Email) -> None:
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = email.to
        msg["Subject"] = email.subject
        msg.set_content(email.text)

        def _send() -> None:
            with smtplib.SMTP(self.host, self.port, timeout=5) as smtp:
                smtp.send_message(msg)

        await asyncio.to_thread(_send)
        log.info("email_sent", tag=email.tag, provider="mailpit")


def make_email_sender(settings: Settings) -> EmailSender:
    if settings.email_provider == "mailpit":
        return MailpitEmail(settings.mailpit_host, settings.mailpit_port)
    return MemoryEmail(print_to_console=settings.app_env == "local")
