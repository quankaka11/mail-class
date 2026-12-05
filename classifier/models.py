"""Modèles de données partagés (Pydantic)."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class Attachment(BaseModel):
    filename: str
    data: bytes = Field(repr=False)
    content_type: str = ""


class EmailItem(BaseModel):
    message_id: str
    source_id: str                     # id Gmail ou chemin du fichier .eml
    sender: str = ""                   # "Nom <adresse>"
    sender_email: str = ""
    to: list[str] = []
    cc: list[str] = []
    subject: str = ""
    body: str = ""
    date: datetime | None = None
    attachments: list[Attachment] = []
    raw: bytes = Field(default=b"", repr=False)


class DocType(str, Enum):
    PV = "PV"
    SECURITE = "SECURITE"
    PLANNING = "PLANNING"
    SAV = "SAV"
    BL = "BL"
    COMPTA_FOURNISSEUR = "COMPTA_FOURNISSEUR"
    COMPTA_CLIENT = "COMPTA_CLIENT"
    DEVIS = "DEVIS"
    AUTRE = "AUTRE"

    @property
    def is_compta(self) -> bool:
        return self in (DocType.COMPTA_FOURNISSEUR, DocType.COMPTA_CLIENT)


Status = Literal["OK", "MANUEL", "COMPTA", "IGNORED", "ERROR"]


class Decision(BaseModel):
    """Résultat du routage d'une pièce (ou du mail .eml lui-même). Aucun effet de bord."""

    kind: Literal["attachment", "eml"]
    filename: str
    status: Status
    chantier: str | None = None
    doctype: DocType | None = None
    dest_rel: str | None = None        # relatif à CHANTIERS_ROOT, séparateur "/"
    score: float = 0.0
    reason_code: str
    reason_params: dict[str, str | int | float] = {}
    flags: list[str] = []
    forward_to: str | None = None
