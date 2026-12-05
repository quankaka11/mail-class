"""Source de test : lit les .eml d'un dossier (aucune connexion Google nécessaire).

- mark_done déplace le fichier dans _traite/ ou _a_verifier/ (équivalent des libellés Gmail).
- send écrit le mail sortant dans _outbox/ pour inspection.
"""
from __future__ import annotations

import time
from email.message import EmailMessage
from pathlib import Path
from typing import Iterator

from classifier.models import EmailItem

from .base import MessageUnavailable
from .parser import parse_eml


class LocalSource:
    mailbox_id = None

    def __init__(self, inbox: Path):
        self.inbox = inbox
        self.name = "local"

    def _files(self) -> list[Path]:
        if not self.inbox.is_dir():
            return []
        return sorted(p for p in self.inbox.iterdir() if p.is_file() and p.suffix.lower() == ".eml")

    def fetch(self, limit: int) -> Iterator[EmailItem]:
        for path in self._files()[:limit]:
            yield parse_eml(path.read_bytes(), source_id=str(path))

    def mark_done(self, item: EmailItem, manual: bool) -> None:
        src = Path(item.source_id)
        if not src.exists():
            return
        target_dir = self.inbox / ("_a_verifier" if manual else "_traite")
        target_dir.mkdir(exist_ok=True)
        target = target_dir / src.name
        if target.exists():
            target = target_dir / f"{src.stem}_{int(time.time() * 1000)}{src.suffix}"
        src.rename(target)

    def send(self, msg: EmailMessage) -> None:
        outbox = self.inbox / "_outbox"
        outbox.mkdir(parents=True, exist_ok=True)
        (outbox / f"{int(time.time() * 1000)}.eml").write_bytes(msg.as_bytes())

    def pending_count(self) -> int:
        return len(self._files())

    def get_raw(self, source_id: str) -> bytes:
        # Après traitement, le fichier a été rangé dans _traite/ ou _a_verifier/.
        path = Path(source_id)
        for candidate in (path, self.inbox / "_traite" / path.name, self.inbox / "_a_verifier" / path.name):
            if candidate.is_file():
                return candidate.read_bytes()
        raise MessageUnavailable(source_id)
