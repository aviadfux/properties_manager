"""Sending email. The system sends payment requests and reminders itself (spec §5); WhatsApp is not
integrated and never goes through here.

No provider is chosen yet, so sending goes through one small interface with these backends:

- "folder" (development only): each email is written as an .eml file to EMAIL_FOLDER (git-ignored),
  to open and read locally. It holds personal data, like the development database.
- "memory" (tests): kept in a list.
- "none" (default on a server until a provider is configured): nothing is sent; the message is marked
  failed with "email_not_configured", visible on the request, so a missing set-up is never silent.

A provider (Postmark, Resend…) is added as one more backend, with its key in the environment only.
Errors carry a short code, never the provider's text, which may quote the address.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Protocol

from app.config import get_settings

API_DIR = Path(__file__).resolve().parent.parent.parent


class SendError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Email:
    message_id: uuid.UUID  # ours: also the provider's idempotency key later
    to: str
    subject: str
    body: str
    from_name: str


class Sender(Protocol):
    def send(self, email: Email) -> None: ...


def _mime(email: Email, sender_address: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((email.from_name, sender_address))
    msg["To"] = email.to
    msg["Subject"] = email.subject
    msg["Message-ID"] = f"<{email.message_id}@{sender_address.split('@')[-1]}>"
    msg.set_content(email.body)
    return msg


@dataclass
class FolderSender:
    folder: Path
    sender_address: str

    def send(self, email: Email) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        # The file name says when and which message, never to whom.
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        (self.folder / f"{stamp}-{email.message_id}.eml").write_bytes(bytes(_mime(email, self.sender_address)))


@dataclass
class MemorySender:
    sent: list[Email] = field(default_factory=list)
    fail_with: str | None = None

    def send(self, email: Email) -> None:
        if self.fail_with:
            raise SendError(self.fail_with)
        self.sent.append(email)


class NotConfigured:
    def send(self, email: Email) -> None:
        raise SendError("email_not_configured")


_memory = MemorySender()


def get_sender() -> Sender:
    settings = get_settings()
    default = {"development": "folder", "test": "memory"}.get(settings.environment, "none")
    backend = settings.email_backend or default
    if backend in ("folder", "memory") and not settings.is_local:
        raise RuntimeError(f"EMAIL_BACKEND={backend} is for development only")
    if backend == "folder":
        return FolderSender(API_DIR / settings.email_folder, settings.email_from)
    if backend == "memory":
        return _memory
    if backend == "none":
        return NotConfigured()
    raise RuntimeError(f"Unknown EMAIL_BACKEND: {backend}")


def memory_sender() -> MemorySender:
    """The test backend's outbox."""
    return _memory
