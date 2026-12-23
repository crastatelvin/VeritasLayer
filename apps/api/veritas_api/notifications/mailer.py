"""Transactional email delivery (M5.3).

Backends:

- ``console`` (default): logs the message and its first link - used in
  development and tests so invite/reset flows work without a mail server.
- ``smtp``: STARTTLS submission via :mod:`smtplib` in a worker thread.
- ``postmark``: the Postmark HTTP API via httpx.

Messages are plain text plus optional HTML, with header values validated against
CR/LF injection. Callers treat delivery as best effort: a mail outage must not
fail the API request that triggered it.
"""

from __future__ import annotations

import asyncio
import html
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage as MimeMessage
from email.utils import formatdate, make_msgid
from typing import Protocol

import httpx

from ..log import get_logger
from ..settings import Settings

log = get_logger("notifications")

_LINK_RE = re.compile(r"https?://\S+")


@dataclass(frozen=True)
class OutboundEmail:
    to: str
    subject: str
    text: str
    html_body: str | None = None
    category: str = "transactional"

    def __post_init__(self) -> None:
        for field in (self.to, self.subject):
            if "\r" in field or "\n" in field:
                raise ValueError("email header values must not contain newlines")


class EmailSender(Protocol):
    name: str

    async def send(self, message: OutboundEmail) -> None: ...


class ConsoleSender:
    """Development backend: logs the recipient, subject and first link."""

    name = "console"

    async def send(self, message: OutboundEmail) -> None:
        link = _LINK_RE.search(message.text)
        log.info(
            "email (console backend) to=%s subject=%s link=%s",
            message.to,
            message.subject,
            link.group(0) if link else "-",
        )


def _mime(sender: str, message: OutboundEmail) -> MimeMessage:
    mime = MimeMessage()
    mime["From"] = sender
    mime["To"] = message.to
    mime["Subject"] = message.subject
    mime["Date"] = formatdate(localtime=False)
    mime["Message-ID"] = make_msgid(domain="veritaslayer.dev")
    mime["X-Mailer"] = "VeritasLayer"
    mime["Auto-Submitted"] = "auto-generated"
    mime.set_content(message.text)
    if message.html_body is not None:
        mime.add_alternative(message.html_body, subtype="html")
    return mime


class SmtpSender:
    name = "smtp"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _send_sync(self, message: OutboundEmail) -> None:
        mime = _mime(self.settings.email_from, message)
        with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=15) as smtp:
            if self.settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if self.settings.smtp_username:
                smtp.login(self.settings.smtp_username, self.settings.smtp_password)
            smtp.send_message(mime)

    async def send(self, message: OutboundEmail) -> None:
        await asyncio.to_thread(self._send_sync, message)


class PostmarkSender:
    name = "postmark"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def send(self, message: OutboundEmail) -> None:
        payload = {
            "From": self.settings.email_from,
            "To": message.to,
            "Subject": message.subject,
            "TextBody": message.text,
            "MessageStream": "outbound",
        }
        if message.html_body is not None:
            payload["HtmlBody"] = message.html_body
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                "https://api.postmarkapp.com/email",
                json=payload,
                headers={"X-Postmark-Server-Token": self.settings.postmark_token},
            )
        if response.status_code >= 300:
            raise RuntimeError(f"Postmark delivery failed with {response.status_code}")


def build_email_sender(settings: Settings) -> EmailSender:
    if settings.email_backend == "smtp":
        return SmtpSender(settings)
    if settings.email_backend == "postmark":
        return PostmarkSender(settings)
    return ConsoleSender()


def web_base(settings: Settings) -> str:
    """Base URL for links in emails: explicit setting, first CORS origin, or public URL."""
    if settings.email_web_url:
        return settings.email_web_url.rstrip("/")
    origins = settings.cors_origin_list
    return (origins[0] if origins else settings.public_url).rstrip("/")


async def send_email(sender: EmailSender, message: OutboundEmail) -> bool:
    """Best-effort delivery. Returns success instead of raising on transport errors."""
    try:
        await sender.send(message)
    except Exception as exc:
        log.warning(
            "email delivery failed",
            extra={"event": "email_failed", "error": type(exc).__name__},
        )
        return False
    return True


def text_with_link(body: str, link: str) -> str:
    return f"{body}\n\n{link}\n"


def html_with_link(body: str, link: str, label: str) -> str:
    escaped = html.escape(body)
    return f'<p>{escaped}</p><p><a href="{html.escape(link)}">{html.escape(label)}</a></p>'


__all__ = [
    "ConsoleSender",
    "EmailSender",
    "OutboundEmail",
    "PostmarkSender",
    "SmtpSender",
    "build_email_sender",
    "html_with_link",
    "send_email",
    "text_with_link",
    "web_base",
]
