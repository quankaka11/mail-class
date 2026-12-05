"""Exécution du tri : récupération → décision → enregistrement « à valider » → libellé → journal.

Aucun fichier n'est écrit sur la machine qui fait tourner le système : chaque pièce devient une
ligne `Document` (proposition de chantier/type + empreinte pour la retrouver dans la boîte mail).
Les transferts compta et les alertes partent seulement quand l'utilisateur valide (services/documents.py).
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Callable, Iterable

from sqlalchemy import select

from classifier.chantiers import ChantierIndex
from classifier.fsutil import sha256_bytes
from classifier.models import Attachment, Decision, DocType, EmailItem
from classifier.router import Router, RouterConfig
from config import Settings
from db import Database, Document, Event, Mailbox, ProcessedMessage, Run, utcnow
from mailsrc.base import MailboxAuthError, MailSource

log = logging.getLogger(__name__)

ProgressFn = Callable[[dict], None]


def _utc_naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def build_forward(item_sender: str, item_subject: str, item_date: str, att: Attachment, to: str) -> EmailMessage:
    """Mail de transfert vers la comptabilité (toujours en français)."""
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = f"TR: {item_subject or att.filename}"
    msg.set_content(
        "Bonjour,\n\n"
        f"Veuillez trouver ci-joint le document « {att.filename} »,\n"
        f"reçu de {item_sender} le {item_date}.\n\n"
        f"Objet d'origine : {item_subject}\n\n"
        "-- Transfert automatique du système de tri Menuiserie Ghezzi (après validation)."
    )
    maintype, _, subtype = (att.content_type or "application/octet-stream").partition("/")
    msg.add_attachment(att.data, maintype=maintype or "application", subtype=subtype or "octet-stream",
                       filename=att.filename)
    return msg


def build_alert(to: str, subject: str, lines: list[str]) -> EmailMessage:
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content("\n".join(lines) + "\n\n-- Système de tri Menuiserie Ghezzi.")
    return msg


class Pipeline:
    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db

    def _router(self) -> Router:
        index = ChantierIndex.load(self.settings.chantiers_file, self.settings.aliases_file)
        if not index.chantiers:
            log.warning("aucun chantier dans %s : tous les documents iront en vérification", self.settings.chantiers_file)
        return Router(index, RouterConfig(
            internal_domain=self.settings.internal_domain,
            compta_fournisseur_email=self.settings.compta_fournisseur_email,
            compta_client_email=self.settings.compta_client_email,
        ))

    # ------------------------------------------------------------------- run
    def run(self, run_id: int | None, sources: Iterable[MailSource], progress: ProgressFn | None = None) -> Counter:
        stats: Counter = Counter()
        router = self._router()
        for src in sources:
            try:
                for item in src.fetch(self.settings.max_messages_per_run):
                    self._handle_message(run_id, src, item, router, stats)
                    if progress:
                        progress(dict(stats))
                self._set_mailbox_status(src, "ok", "")
            except MailboxAuthError as exc:
                log.warning("boîte %s : reconnexion requise (%s)", src.name, exc)
                stats["ERROR"] += 1
                self._set_mailbox_status(src, "reauth", str(exc)[:500])
                self._log(run_id, src.name, None, None, status="ERROR", reason_code="mailbox_reauth",
                          params={"mailbox": src.name})
            except Exception as exc:  # erreur réseau/API : on passe à la boîte suivante
                log.exception("boîte %s : erreur", src.name)
                stats["ERROR"] += 1
                self._set_mailbox_status(src, "error", str(exc)[:500])
                self._log(run_id, src.name, None, None, status="ERROR", reason_code="error",
                          params={"error": str(exc)[:300]})
        return stats

    def _already_processed(self, mailbox: str, message_id: str) -> bool:
        with self.db.session() as s:
            return s.scalar(select(ProcessedMessage.id).where(
                ProcessedMessage.mailbox == mailbox, ProcessedMessage.message_id == message_id)) is not None

    def _handle_message(self, run_id: int | None, src: MailSource, item: EmailItem, router: Router,
                        stats: Counter) -> None:
        if self._already_processed(src.name, item.message_id):
            # Documents déjà enregistrés lors d'un tri interrompu : on termine juste le marquage.
            src.mark_done(item, manual=False)
            stats["skipped"] += 1
            return
        try:
            manual = self.process_item(run_id, src, item, router, stats)
        except MailboxAuthError:
            raise
        except Exception as exc:
            # Pas de libellé → le message sera retenté au prochain tri.
            log.exception("message %s : erreur", item.message_id)
            stats["ERROR"] += 1
            self._log(run_id, src.name, item, None, status="ERROR", reason_code="error",
                      params={"error": str(exc)[:300]})
            return
        src.mark_done(item, manual=manual)
        with self.db.session() as s:
            s.add(ProcessedMessage(mailbox=src.name, message_id=item.message_id))
        stats["messages"] += 1

    def process_item(self, run_id: int | None, src: MailSource, item: EmailItem, router: Router,
                     stats: Counter) -> bool:
        """Enregistre les documents d'un mail. True si au moins un doit être vérifié (chantier inconnu)."""
        manual = False
        for att, decision in router.decide_email(item):
            if decision.status == "IGNORED":
                stats["IGNORED"] += 1
                self._log(run_id, src.name, item, decision)
                continue
            data = att.data if att is not None else item.raw
            digest = sha256_bytes(data)
            with self.db.session() as s:
                if s.scalar(select(Document.id).where(Document.mailbox == src.name, Document.sha256 == digest,
                                                      Document.review != "rejected")):
                    # Même fichier déjà proposé pour cette boîte (renvoi, relance…) : pas de doublon à valider.
                    decision.flags.append("DUPLICATE")
                    stats["duplicates"] += 1
                    self._log(run_id, src.name, item, decision, dest=decision.dest_rel or "")
                    continue
                if (decision.doctype == DocType.PV and decision.status == "OK" and decision.chantier
                        and not s.scalar(select(Document.id).where(
                            Document.chantier == decision.chantier, Document.doctype == DocType.PV.value,
                            Document.review != "rejected"))):
                    # Premier PV connu du système pour ce chantier.
                    decision.flags.append("PREMIER_PV")
                s.add(Document(
                    run_id=run_id, mailbox=src.name, message_id=item.message_id, source_id=item.source_id,
                    received=_utc_naive(item.date),
                    subject=item.subject, sender=item.sender, kind=decision.kind, filename=decision.filename,
                    size=len(data), sha256=digest,
                    content_type=(att.content_type if att is not None else "message/rfc822") or "",
                    status=decision.status, chantier=decision.chantier,
                    doctype=decision.doctype.value if decision.doctype else None, score=decision.score,
                    reason_code=decision.reason_code,
                    reason_params_json=json.dumps(decision.reason_params, ensure_ascii=False),
                    flags=",".join(dict.fromkeys(decision.flags)),
                ))
            stats[decision.status] += 1
            manual |= decision.status == "MANUEL"
            self._log(run_id, src.name, item, decision, dest=decision.dest_rel or "")
        return manual

    # ---------------------------------------------------------------- journal
    def _log(self, run_id: int | None, mailbox: str, item: EmailItem | None, decision: Decision | None, *,
             dest: str = "", status: str | None = None, reason_code: str | None = None,
             params: dict | None = None) -> None:
        log_event(self.db, run_id=run_id, mailbox=mailbox,
                  message_id=item.message_id if item else "", subject=item.subject if item else "",
                  sender=item.sender if item else "", filename=decision.filename if decision else "",
                  chantier=decision.chantier if decision else None,
                  doctype=decision.doctype.value if decision and decision.doctype else None,
                  dest=dest, score=decision.score if decision else 0.0,
                  status=status or (decision.status if decision else "ERROR"),
                  reason_code=reason_code or (decision.reason_code if decision else "error"),
                  params=params if params is not None else (decision.reason_params if decision else {}),
                  flags=decision.flags if decision else [])

    def _set_mailbox_status(self, src: MailSource, status: str, detail: str) -> None:
        if src.mailbox_id is None:
            return
        with self.db.session() as s:
            mb = s.get(Mailbox, src.mailbox_id)
            if mb:
                mb.status = status
                mb.status_detail = detail
                mb.last_sync = utcnow()


def log_event(db: Database, *, run_id: int | None = None, mailbox: str, message_id: str = "", subject: str = "",
              sender: str = "", filename: str = "", chantier: str | None = None, doctype: str | None = None,
              dest: str = "", score: float = 0.0, status: str, reason_code: str, params: dict | None = None,
              flags: list[str] | None = None) -> None:
    with db.session() as s:
        s.add(Event(
            run_id=run_id, mailbox=mailbox, message_id=message_id, subject=subject, sender=sender,
            filename=filename, chantier=chantier, doctype=doctype, dest_path=dest, score=score, status=status,
            reason_code=reason_code, reason_params_json=json.dumps(params or {}, ensure_ascii=False),
            flags=",".join(dict.fromkeys(flags or [])),
        ))


def finish_run(db: Database, run_id: int, stats: dict, status: str = "done", error: str = "") -> None:
    with db.session() as s:
        run = s.get(Run, run_id)
        if run:
            run.finished = utcnow()
            run.status = status
            run.stats_json = json.dumps(stats)
            run.error = error
