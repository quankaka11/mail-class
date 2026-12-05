"""Combine les 3 tầng et produit des Decision. Fonction pure : aucune écriture disque ni réseau.

Point d'extension LLM : un futur classifieur pourra reprendre les Decision au statut
MANUEL (et seulement celles-ci) — les règles sur le nom de fichier restent prioritaires.
"""
from __future__ import annotations

from dataclasses import dataclass

from .chantiers import ChantierIndex, MatchResult
from .doctype import COMPTA_SUBDIR, DEST_SUBDIR, classify_doctype
from .extract import expand_attachments, extract_text
from .fsutil import sanitize_filename
from .models import Attachment, Decision, DocType, EmailItem


@dataclass(frozen=True)
class RouterConfig:
    internal_domain: str
    compta_fournisseur_email: str
    compta_client_email: str


def is_internal(item: EmailItem, internal_domain: str) -> bool:
    domain = item.sender_email.rsplit("@", 1)[-1].lower() if "@" in item.sender_email else ""
    return bool(internal_domain) and domain == internal_domain.lower()


def eml_filename(item: EmailItem) -> str:
    date = item.date.strftime("%Y-%m-%d_%H%M") if item.date else "sans-date"
    subject = item.subject.strip() or "sans objet"
    return sanitize_filename(f"{date} - {item.sender_email or 'inconnu'} - {subject}.eml")


def _phase_param(m: MatchResult) -> str:
    return f"@phase.{m.phase}" if m.phase else ""


class Router:
    def __init__(self, index: ChantierIndex, config: RouterConfig):
        self.index = index
        self.config = config

    def decide_email(self, item: EmailItem) -> list[tuple[Attachment | None, Decision]]:
        """Liste de (pièce, décision). pièce=None → la décision concerne le .eml complet."""
        if is_internal(item, self.config.internal_domain):
            # Tầng 1 : mail interne → .eml seulement, jamais les pièces (évite les doublons).
            return [(None, self._decide_eml(item, "internal_eml"))]

        kept, ignored = expand_attachments(item.attachments)
        out: list[tuple[Attachment | None, Decision]] = [
            (None, Decision(kind="attachment", filename=name, status="IGNORED", reason_code="junk_file"))
            for name in ignored
        ]
        if not kept:
            out.append((None, self._decide_eml(item, "external_no_attachment")))
            return out
        for att in kept:
            out.append((att, self.decide_attachment(att, item)))
        return out

    # ------------------------------------------------------------------ .eml
    def _decide_eml(self, item: EmailItem, reason: str) -> Decision:
        name = eml_filename(item)
        m = self.index.match("", item.subject, content=None, body=item.body)
        if m.chantier is None:
            return self._manual("eml", name, m)
        return Decision(
            kind="eml", filename=name, status="OK", chantier=m.chantier.name, doctype=DocType.AUTRE,
            dest_rel=f"{m.chantier.name}/{DEST_SUBDIR[DocType.AUTRE]}", score=round(m.score, 1),
            reason_code=reason, reason_params={"phase": _phase_param(m)},
        )

    # ----------------------------------------------------------- pièce jointe
    def decide_attachment(self, att: Attachment, item: EmailItem) -> Decision:
        dt = classify_doctype(att.filename, item.subject)

        cache: dict[str, str] = {}

        def content() -> str:
            if "text" not in cache:
                cache["text"] = extract_text(att.filename, att.data)
            return cache["text"]

        m = self.index.match(att.filename, item.subject, content=content, body=item.body)

        if dt.doctype.is_compta:
            # Tầng 3 n°4 : comptabilité → hors chantier, transfert par mail.
            recipient = (
                self.config.compta_fournisseur_email
                if dt.doctype == DocType.COMPTA_FOURNISSEUR
                else self.config.compta_client_email
            )
            return Decision(
                kind="attachment", filename=att.filename, status="COMPTA", doctype=dt.doctype,
                chantier=m.chantier.name if m.chantier else None, dest_rel=COMPTA_SUBDIR[dt.doctype],
                score=round(m.score, 1), reason_code="compta",
                reason_params={"keyword": dt.keyword or "", "recipient": recipient},
                forward_to=recipient or None,
            )

        if m.chantier is None:
            # Fail-safe : jamais de devinette.
            d = self._manual("attachment", att.filename, m)
            d.doctype = dt.doctype
            return d

        flags = ["SAV_ALERT"] if dt.doctype == DocType.SAV else []
        if dt.doctype == DocType.AUTRE:
            reason, params = "ok_default", {"phase": _phase_param(m)}
        else:
            reason = "ok_routed"
            params = {
                "doctype": dt.doctype.value,
                "keyword": dt.keyword or "",
                "dt_source": f"@source.{dt.source}",
                "phase": _phase_param(m),
            }
        return Decision(
            kind="attachment", filename=att.filename, status="OK", chantier=m.chantier.name,
            doctype=dt.doctype, dest_rel=f"{m.chantier.name}/{DEST_SUBDIR[dt.doctype]}",
            score=round(m.score, 1), reason_code=reason, reason_params=params, flags=flags,
        )

    @staticmethod
    def _manual(kind: str, filename: str, m: MatchResult) -> Decision:
        params = {"candidates": ", ".join(m.candidates)} if m.candidates else {}
        return Decision(
            # Pas de destination : l'utilisateur choisira le chantier sur l'écran de validation.
            kind=kind, filename=filename, status="MANUEL", dest_rel=None, score=round(m.score, 1),
            reason_code=m.reason_code if m.reason_code == "chantier_tie" else "chantier_not_found",
            reason_params=params,
        )


def dest_for(chantier: str, doctype: DocType) -> str:
    """Destination d'un classement manuel (page « À vérifier »)."""
    if doctype.is_compta:
        return COMPTA_SUBDIR[doctype]
    return f"{chantier}/{DEST_SUBDIR[doctype]}"
