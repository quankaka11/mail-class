"""Exécution du tri : récupération → décision → écriture → transfert → libellé → journal."""
from __future__ import annotations

import json
import logging
from collections import Counter
from email.message import EmailMessage
from pathlib import Path, PurePath, PureWindowsPath
from typing import Callable, Iterable

from sqlalchemy import select

from classifier.chantiers import ChantierIndex, ensure_structure
from classifier.doctype import DEST_SUBDIR
from classifier.fsutil import dir_has_files, safe_write
from classifier.models import Attachment, Decision, DocType, EmailItem
from classifier.router import Router, RouterConfig
from config import Settings
from db import Database, Event, Mailbox, ProcessedMessage, Run, utcnow
from mailsrc.base import MailboxAuthError, MailSource

log = logging.getLogger(__name__)

ProgressFn = Callable[[dict], None]


def host_prefix_len(settings: Settings) -> int | None:
    """Longueur du chemin racine tel que Windows/OneDrive le verra.

    Hors Docker : None → longueur réelle. Sous Docker la racine est /chantiers, mais les
    fichiers finissent dans CHANTIERS_HOST_PATH côté Windows : c'est cette longueur qui compte.
    """
    if not Path("/.dockerenv").exists():
        return None
    host = settings.chantiers_host_path.strip()
    if host and (PureWindowsPath(host).is_absolute() or host.startswith("/")):
        return len(host.rstrip("/\\")) + 1
    return settings.host_path_prefix_len


def build_forward(item: EmailItem, att: Attachment, to: str) -> EmailMessage:
    """Mail de transfert vers la comptabilité (toujours en français)."""
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = f"TR: {item.subject or att.filename}"
    date = item.date.strftime("%d/%m/%Y %H:%M") if item.date else "?"
    msg.set_content(
        "Bonjour,\n\n"
        f"Veuillez trouver ci-joint le document « {att.filename} »,\n"
        f"reçu de {item.sender or item.sender_email} le {date}.\n\n"
        f"Objet d'origine : {item.subject}\n\n"
        "-- Transfert automatique du système de tri Menuiserie Ghezzi."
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
        self.root = settings.chantiers_root
        self.prefix_len = host_prefix_len(settings)

    def _router(self) -> Router:
        ensure_structure(self.root)
        index = ChantierIndex.load(self.root, self.settings.aliases_file)
        return Router(index, RouterConfig(
            internal_domain=self.settings.internal_domain,
            compta_fournisseur_email=self.settings.compta_fournisseur_email,
            compta_client_email=self.settings.compta_client_email,
        ))

    # ------------------------------------------------------------------- run
    def run(self, run_id: int, sources: Iterable[MailSource], progress: ProgressFn | None = None) -> Counter:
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

    def _handle_message(self, run_id: int, src: MailSource, item: EmailItem, router: Router, stats: Counter) -> None:
        if self._already_processed(src.name, item.message_id):
            # Fichiers déjà écrits lors d'un tri interrompu : on termine juste le marquage.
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

    def process_item(self, run_id: int, src: MailSource, item: EmailItem, router: Router, stats: Counter) -> bool:
        """Traite un mail. Retourne True si au moins un élément part en vérification manuelle."""
        manual = False
        for att, decision in router.decide_email(item):
            stats[decision.status] += 1
            if decision.status == "IGNORED":
                self._log(run_id, src.name, item, decision)
                continue
            manual |= decision.status == "MANUEL"
            data = att.data if att is not None else item.raw

            if decision.doctype == DocType.PV and decision.status == "OK" and decision.chantier:
                pv_dir = self.root / decision.chantier / DEST_SUBDIR[DocType.PV]
                if not dir_has_files(pv_dir):
                    decision.flags.append("PREMIER_PV")

            result = safe_write(self.root, decision.dest_rel or "", decision.filename, data, self.prefix_len)
            if result.status == "duplicate":
                decision.flags.append("DUPLICATE")
                stats["duplicates"] += 1
            dest = result.path.relative_to(self.root).as_posix()

            if decision.status == "COMPTA" and decision.forward_to and att is not None and result.status != "duplicate":
                self._send(src, build_forward(item, att, decision.forward_to), decision)
            if "PREMIER_PV" in decision.flags and self.settings.tech_alert_email:
                self._send(src, build_alert(
                    self.settings.tech_alert_email,
                    f"[PREMIER PV] {decision.chantier}",
                    [f"Premier procès-verbal reçu pour le chantier {decision.chantier}.",
                     f"Fichier : {dest}", f"Expéditeur : {item.sender}", f"Objet : {item.subject}"],
                ), decision, flag_prefix="ALERT")
            if "SAV_ALERT" in decision.flags and self.settings.sav_alert_email and result.status != "duplicate":
                self._send(src, build_alert(
                    self.settings.sav_alert_email,
                    f"[SAV] {decision.chantier} — {PurePath(decision.filename).stem}",
                    [f"Demande SAV reçue pour le chantier {decision.chantier}.",
                     f"Fichier : {dest}", f"Expéditeur : {item.sender}", f"Objet : {item.subject}"],
                ), decision, flag_prefix="ALERT")

            self._log(run_id, src.name, item, decision, dest=dest)
        return manual

    def _send(self, src: MailSource, msg: EmailMessage, decision: Decision, flag_prefix: str = "FORWARD") -> None:
        if not self.settings.forward_enabled:
            decision.flags.append(f"{flag_prefix}_DRY_RUN")
            return
        src.send(msg)
        decision.flags.append(f"{flag_prefix}_SENT")

    # ---------------------------------------------------------------- journal
    def _log(self, run_id: int | None, mailbox: str, item: EmailItem | None, decision: Decision | None, *,
             dest: str = "", status: str | None = None, reason_code: str | None = None,
             params: dict | None = None) -> None:
        with self.db.session() as s:
            s.add(Event(
                run_id=run_id,
                mailbox=mailbox,
                message_id=item.message_id if item else "",
                subject=item.subject if item else "",
                sender=item.sender if item else "",
                filename=decision.filename if decision else "",
                chantier=decision.chantier if decision else None,
                doctype=decision.doctype.value if decision and decision.doctype else None,
                dest_path=dest,
                score=decision.score if decision else 0.0,
                status=status or (decision.status if decision else "ERROR"),
                reason_code=reason_code or (decision.reason_code if decision else "error"),
                reason_params_json=json.dumps(params if params is not None else (decision.reason_params if decision else {}),
                                              ensure_ascii=False),
                flags=",".join(dict.fromkeys(decision.flags)) if decision else "",
            ))

    def _set_mailbox_status(self, src: MailSource, status: str, detail: str) -> None:
        if src.mailbox_id is None:
            return
        with self.db.session() as s:
            mb = s.get(Mailbox, src.mailbox_id)
            if mb:
                mb.status = status
                mb.status_detail = detail
                mb.last_sync = utcnow()


def finish_run(db: Database, run_id: int, stats: dict, status: str = "done", error: str = "") -> None:
    with db.session() as s:
        run = s.get(Run, run_id)
        if run:
            run.finished = utcnow()
            run.status = status
            run.stats_json = json.dumps(stats)
            run.error = error
