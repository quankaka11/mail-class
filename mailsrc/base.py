"""Interface commune des sources de mails (Gmail, dossier local)."""
from __future__ import annotations

from email.message import EmailMessage
from typing import Iterator, Protocol

from classifier.models import EmailItem


class MailboxAuthError(RuntimeError):
    """Jeton expiré/révoqué : la boîte doit être reconnectée."""


class MailSource(Protocol):
    name: str          # adresse de la boîte, ou "local"
    mailbox_id: int | None

    def fetch(self, limit: int) -> Iterator[EmailItem]: ...

    def mark_done(self, item: EmailItem, manual: bool) -> None: ...

    def send(self, msg: EmailMessage) -> None: ...

    def pending_count(self) -> int: ...
