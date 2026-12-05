"""Lance un tri dans un thread de fond ; un seul tri à la fois (verrou)."""
from __future__ import annotations

import json
import logging
import threading

from sqlalchemy import select

from config import Settings
from db import Database, Mailbox, Run
from mailsrc.base import MailboxAuthError, MailSource, MessageUnavailable
from mailsrc.local_source import LocalSource

from .pipeline import Pipeline, finish_run
from .secrets import AppSecrets

log = logging.getLogger(__name__)


class Runner:
    def __init__(self, settings: Settings, db: Database, secrets: AppSecrets):
        self.settings = settings
        self.db = db
        self.secrets = secrets
        self._lock = threading.Lock()
        self.current_run_id: int | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._lock.locked()

    # ----------------------------------------------------------------- sources
    def build_sources(self) -> list[MailSource]:
        if self.settings.mail_source == "local":
            return [LocalSource(self.settings.local_inbox_dir)]
        sources: list[MailSource] = []
        with self.db.session() as s:
            for mb in s.scalars(select(Mailbox).where(Mailbox.active.is_(True))):
                token = self.secrets.decrypt(mb.enc_refresh_token) if mb.enc_refresh_token else None
                if not token:
                    mb.status = "reauth"
                    continue
                try:
                    sources.append(self._make_source(mb, token))
                except Exception as exc:  # fournisseur non configuré, etc.
                    log.warning("boîte %s ignorée : %s", mb.email, exc)
                    mb.status, mb.status_detail = "error", str(exc)[:500]
        return sources

    def source_for(self, mailbox: str) -> MailSource:
        """Source d'une boîte précise (relecture d'une pièce au téléchargement, envoi après validation)."""
        if mailbox == "local" or self.settings.mail_source == "local":
            return LocalSource(self.settings.local_inbox_dir)
        with self.db.session() as s:
            mb = s.scalar(select(Mailbox).where(Mailbox.email == mailbox))
            if mb is None:
                raise MessageUnavailable(f"boîte {mailbox} non connectée")
            token = self.secrets.decrypt(mb.enc_refresh_token) if mb.enc_refresh_token else None
            if not token:
                raise MailboxAuthError(f"boîte {mailbox} : reconnexion requise")
            return self._make_source(mb, token)

    def _make_source(self, mb: Mailbox, token: str) -> MailSource:
        st = self.settings
        if mb.provider == "outlook":
            if not st.microsoft_enabled:
                raise RuntimeError("MS_CLIENT_ID / MS_CLIENT_SECRET non configurés")
            from mailsrc.outlook_source import OutlookSource  # imports tardifs : inutiles en mode local
            from services.oauth_ms import build_app

            return OutlookSource(
                mailbox_id=mb.id, email=mb.email, refresh_token=token, msal_app=build_app(st),
                on_token_rotated=self._save_rotated_token,
                category_done=st.label_done, category_manual=st.label_manual,
            )
        if not st.google_enabled:
            raise RuntimeError("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET non configurés")
        from mailsrc.gmail_source import GmailSource

        return GmailSource(
            mailbox_id=mb.id, email=mb.email, refresh_token=token,
            client_id=st.google_client_id, client_secret=st.google_client_secret,
            query=st.gmail_query, label_done=st.label_done, label_manual=st.label_manual,
        )

    def _save_rotated_token(self, mailbox_id: int, refresh_token: str) -> None:
        """Microsoft renouvelle le refresh token : on garde toujours le plus récent (chiffré)."""
        with self.db.session() as s:
            mb = s.get(Mailbox, mailbox_id)
            if mb:
                mb.enc_refresh_token = self.secrets.encrypt(refresh_token)

    # --------------------------------------------------------------------- run
    def start(self, trigger: str, wait: bool = False) -> int | None:
        """Démarre un tri. None si un tri est déjà en cours."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            with self.db.session() as s:
                run = Run(trigger=trigger, status="running")
                s.add(run)
                s.flush()
                run_id = run.id
        except Exception:
            self._lock.release()
            raise
        self.current_run_id = run_id
        self._thread = threading.Thread(target=self._run, args=(run_id,), name=f"tri-{run_id}", daemon=True)
        self._thread.start()
        if wait:
            self._thread.join()
        return run_id

    def _progress(self, run_id: int):
        def update(stats: dict) -> None:
            with self.db.session() as s:
                run = s.get(Run, run_id)
                if run:
                    run.stats_json = json.dumps(stats)
        return update

    def _run(self, run_id: int) -> None:
        stats: dict = {}
        try:
            sources = self.build_sources()
            stats = dict(Pipeline(self.settings, self.db).run(run_id, sources, self._progress(run_id)))
            finish_run(self.db, run_id, stats)
        except Exception as exc:
            log.exception("tri %s en échec", run_id)
            finish_run(self.db, run_id, stats, status="error", error=str(exc)[:500])
        finally:
            self.current_run_id = None
            self._lock.release()
