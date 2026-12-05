"""Validation par l'utilisateur et téléchargement (ZIP) des documents classés.

Les fichiers ne sont jamais conservés sur le serveur : au téléchargement (ou au transfert compta),
la pièce est relue dans la boîte mail de l'utilisateur et retrouvée grâce à son empreinte SHA-256.
"""
from __future__ import annotations

import logging
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import Select, func, or_, select

from classifier.chantiers import load_chantier_names
from classifier.extract import expand_attachments
from classifier.fsutil import ZipNamer, sha256_bytes
from classifier.models import Attachment, DocType
from classifier.router import dest_for
from config import Settings
from db import Database, Document, utcnow
from mailsrc.base import MailboxAuthError, MailSource, MessageUnavailable
from mailsrc.parser import parse_eml

from .pipeline import build_alert, build_forward
from .runner import Runner

log = logging.getLogger(__name__)

REVIEW_STATES = ("pending", "approved", "rejected")
SPOOL_MAX = 50 * 1024 * 1024  # au-delà, le ZIP en cours de construction passe par un fichier temporaire


@dataclass
class DocFilter:
    review: str = "pending"
    status: str | None = None
    chantier: str | None = None
    q: str | None = None
    not_downloaded: bool = False

    def apply(self, stmt: Select, mailboxes: list[str] | None) -> Select:
        if mailboxes is not None:
            stmt = stmt.where(Document.mailbox.in_(mailboxes))
        if self.review in REVIEW_STATES:
            stmt = stmt.where(Document.review == self.review)
        if self.status in ("OK", "MANUEL", "COMPTA"):
            stmt = stmt.where(Document.status == self.status)
        if self.chantier:
            like = f"%{self.chantier}%"
            stmt = stmt.where(or_(Document.chantier.like(like), Document.final_chantier.like(like)))
        if self.q:
            like = f"%{self.q}%"
            stmt = stmt.where(or_(Document.filename.like(like), Document.subject.like(like), Document.sender.like(like)))
        if self.not_downloaded:
            stmt = stmt.where(Document.downloaded_at.is_(None))
        return stmt


@dataclass
class Outcome:
    done: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)   # (nom de fichier, code d'erreur)


class DocumentService:
    def __init__(self, settings: Settings, db: Database, runner: Runner):
        self.settings = settings
        self.db = db
        self.runner = runner

    # ------------------------------------------------------------- lecture
    def chantier_names(self) -> list[str]:
        return load_chantier_names(self.settings.chantiers_file)

    def search(self, mailboxes: list[str] | None, flt: DocFilter, page: int = 1, per_page: int = 100):
        with self.db.session() as s:
            total = s.scalar(flt.apply(select(func.count(Document.id)), mailboxes)) or 0
            docs = list(s.scalars(flt.apply(select(Document), mailboxes)
                                  .order_by(Document.received.asc().nulls_last(), Document.id.asc())
                                  .offset((page - 1) * per_page).limit(per_page)))
        return docs, total

    def counts(self, mailboxes: list[str] | None) -> dict[str, int]:
        with self.db.session() as s:
            stmt = select(Document.review, func.count()).group_by(Document.review)
            if mailboxes is not None:
                stmt = stmt.where(Document.mailbox.in_(mailboxes))
            out = {k: 0 for k in REVIEW_STATES}
            out.update(dict(s.execute(stmt).all()))
            stmt = select(func.count()).select_from(Document).where(
                Document.review == "approved", Document.downloaded_at.is_(None))
            if mailboxes is not None:
                stmt = stmt.where(Document.mailbox.in_(mailboxes))
            out["to_download"] = s.scalar(stmt) or 0
            stmt = select(func.count()).select_from(Document).where(
                Document.review == "pending", Document.status == "MANUEL")
            if mailboxes is not None:
                stmt = stmt.where(Document.mailbox.in_(mailboxes))
            out["pending_manual"] = s.scalar(stmt) or 0
        return out

    def owned(self, ids: list[int], mailboxes: list[str] | None) -> list[Document]:
        if not ids:
            return []
        with self.db.session() as s:
            stmt = select(Document).where(Document.id.in_(ids))
            if mailboxes is not None:
                stmt = stmt.where(Document.mailbox.in_(mailboxes))
            return list(s.scalars(stmt.order_by(Document.id)))

    # --------------------------------------------------- relecture du fichier
    def _fetch(self, doc: Document, sources: dict[str, MailSource], raws: dict[tuple[str, str], bytes]) -> Attachment:
        key = (doc.mailbox, doc.source_id)
        if key not in raws:
            if doc.mailbox not in sources:
                sources[doc.mailbox] = self.runner.source_for(doc.mailbox)
            raws[key] = sources[doc.mailbox].get_raw(doc.source_id)
        raw = raws[key]
        if doc.kind == "eml":
            return Attachment(filename=doc.filename, data=raw, content_type="message/rfc822")
        kept, _ = expand_attachments(parse_eml(raw, doc.source_id).attachments)
        for att in kept:
            if sha256_bytes(att.data) == doc.sha256:
                return att
        raise MessageUnavailable(f"pièce jointe introuvable dans le mail ({doc.filename})")

    def fetch_one(self, doc: Document) -> Attachment:
        return self._fetch(doc, {}, {})

    # ------------------------------------------------------------ validation
    def approve(self, docs: list[Document], edits: dict[int, tuple[str, str]], user_email: str) -> Outcome:
        out = Outcome()
        names = set(self.chantier_names())
        sources: dict[str, MailSource] = {}
        raws: dict[tuple[str, str], bytes] = {}
        for doc in docs:
            if doc.review != "pending":
                continue
            chantier, doctype = edits.get(doc.id, (doc.chantier or "", doc.doctype or DocType.AUTRE.value))
            try:
                dt = DocType(doctype)
            except ValueError:
                out.errors.append((doc.filename, "bad_doctype"))
                continue
            if not dt.is_compta and chantier not in names:
                out.errors.append((doc.filename, "chantier_required"))
                continue
            forwarded = doc.forwarded
            flags = doc.flag_list
            try:
                forwarded, flags = self._after_approval(doc, dt, chantier, flags, sources, raws)
            except MailboxAuthError:
                out.errors.append((doc.filename, "mailbox_reauth"))
                continue
            except Exception as exc:  # transfert impossible : on valide quand même, l'erreur est signalée
                log.warning("actions après validation impossibles pour %s : %s", doc.filename, exc)
                forwarded, flags = "error", flags + ["FORWARD_ERROR"]
                out.errors.append((doc.filename, "forward_failed"))
            with self.db.session() as s:
                d = s.get(Document, doc.id)
                d.final_chantier = chantier or None
                d.final_doctype = dt.value
                d.review = "approved"
                d.reviewed_by = user_email
                d.reviewed_at = utcnow()
                d.forwarded = forwarded
                d.flags = ",".join(dict.fromkeys(flags))
            out.done += 1
        return out

    def _after_approval(self, doc: Document, dt: DocType, chantier: str, flags: list[str],
                        sources: dict[str, MailSource], raws: dict[tuple[str, str], bytes]) -> tuple[str, list[str]]:
        """Transfert compta et alertes : seulement maintenant que l'utilisateur a confirmé."""
        st = self.settings
        forwarded = doc.forwarded
        messages = []
        if dt.is_compta and not forwarded:
            to = st.compta_fournisseur_email if dt == DocType.COMPTA_FOURNISSEUR else st.compta_client_email
            if to:
                att = self._fetch(doc, sources, raws)
                date = doc.received.strftime("%d/%m/%Y %H:%M") if doc.received else "?"
                messages.append(("FORWARD", build_forward(doc.sender, doc.subject, date, att, to)))
        dest = dest_for(chantier, dt)
        if dt == DocType.PV and "PREMIER_PV" in flags and st.tech_alert_email:
            messages.append(("ALERT", build_alert(st.tech_alert_email, f"[PREMIER PV] {chantier}", [
                f"Premier procès-verbal reçu pour le chantier {chantier}.", f"Fichier : {doc.filename}",
                f"Dossier : {dest}", f"Expéditeur : {doc.sender}", f"Objet : {doc.subject}"])))
        if dt == DocType.SAV and st.sav_alert_email:
            messages.append(("ALERT", build_alert(st.sav_alert_email, f"[SAV] {chantier} — {doc.filename}", [
                f"Demande SAV pour le chantier {chantier}.", f"Fichier : {doc.filename}",
                f"Expéditeur : {doc.sender}", f"Objet : {doc.subject}"])))
        for kind, msg in messages:
            if not st.forward_enabled:
                flags.append(f"{kind}_DRY_RUN")
                if kind == "FORWARD":
                    forwarded = "dry_run"
                continue
            if doc.mailbox not in sources:
                sources[doc.mailbox] = self.runner.source_for(doc.mailbox)
            sources[doc.mailbox].send(msg)
            flags.append(f"{kind}_SENT")
            if kind == "FORWARD":
                forwarded = "sent"
        return forwarded, flags

    def set_review(self, docs: list[Document], review: str, user_email: str) -> int:
        n = 0
        with self.db.session() as s:
            for doc in docs:
                d = s.get(Document, doc.id)
                if review == "rejected" and d.review == "pending":
                    d.review, d.reviewed_by, d.reviewed_at = "rejected", user_email, utcnow()
                    n += 1
                elif review == "pending" and d.review in ("approved", "rejected"):
                    # Les transferts déjà envoyés ne sont pas renvoyés (champ forwarded conservé).
                    d.review, d.final_chantier, d.final_doctype = "pending", None, None
                    n += 1
        return n

    # ------------------------------------------------------------------- ZIP
    def build_zip(self, docs: list[Document]):
        """ZIP reproduisant l'arborescence des dossiers chantier. Retourne (fichier, nb, erreurs)."""
        namer = ZipNamer(self.settings.host_path_prefix_len)
        tz = ZoneInfo(self.settings.app_timezone)
        tmp = tempfile.SpooledTemporaryFile(max_size=SPOOL_MAX)
        sources: dict[str, MailSource] = {}
        raws: dict[tuple[str, str], bytes] = {}
        out = Outcome()
        delivered: list[int] = []
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for doc in docs:
                if doc.review != "approved":
                    continue
                try:
                    att = self._fetch(doc, sources, raws)
                except MessageUnavailable:
                    out.errors.append((doc.filename, "message_unavailable"))
                    continue
                except MailboxAuthError:
                    out.errors.append((doc.filename, "mailbox_reauth"))
                    continue
                except Exception as exc:
                    log.warning("téléchargement impossible pour %s : %s", doc.filename, exc)
                    out.errors.append((doc.filename, "fetch_failed"))
                    continue
                folder = dest_for(doc.final_chantier or "", DocType(doc.final_doctype or DocType.AUTRE.value))
                info = zipfile.ZipInfo(namer.path(folder, doc.filename))
                when = (doc.received or doc.created).replace(tzinfo=timezone.utc).astimezone(tz)
                info.date_time = when.timetuple()[:6] if when.year >= 1980 else (1980, 1, 1, 0, 0, 0)
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, att.data)
                delivered.append(doc.id)
                out.done += 1
            if out.errors:
                lines = ["Documents non inclus (mail supprimé de la boîte ou accès expiré) :", ""]
                lines += [f"- {name} ({code})" for name, code in out.errors]
                zf.writestr("_NON_INCLUS.txt", "\r\n".join(lines))
        now = utcnow()
        with self.db.session() as s:
            for doc_id in delivered:
                d = s.get(Document, doc_id)
                d.downloaded_at = now
                d.download_count = (d.download_count or 0) + 1
        tmp.seek(0)
        return tmp, out


def zip_filename() -> str:
    return f"tri_ghezzi_{datetime.now():%Y%m%d_%H%M}.zip"
