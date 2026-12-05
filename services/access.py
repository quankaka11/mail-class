"""Cloisonnement des données : chaque utilisateur ne voit que les documents de SES boîtes mail.

Les administrateurs gèrent la configuration (chantiers, état des boîtes) et voient des chiffres
globaux, mais pas les fichiers ni les objets de mail des autres utilisateurs.
"""
from __future__ import annotations

from sqlalchemy import func, or_, select

from config import Settings
from db import Database, Mailbox

LOCAL_MAILBOX = "local"


def user_mailboxes(settings: Settings, db: Database, user_id: int, user_email: str) -> list[str] | None:
    """Adresses des boîtes visibles par l'utilisateur. None = pas de filtre (mode test local / sans connexion)."""
    if settings.mail_source == "local" or settings.auth_disabled:
        return None
    with db.session() as s:
        rows = s.scalars(select(Mailbox.email).where(or_(
            Mailbox.user_id == user_id, func.lower(Mailbox.email) == user_email.lower(),
        )))
        return sorted(set(rows))
