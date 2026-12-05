"""Lance un tri dans un thread de fond ; un seul tri à la fois (verrou)."""
from __future__ import annotations

import json
import logging
import threading

from sqlalchemy import select

from config import Settings
from db import Database, Mailbox, Run
from mailsrc.base import MailSource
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
        from mailsrc.gmail_source import GmailSource  # import tardif : inutile en mode local

        sources: list[MailSource] = []
        with self.db.session() as s:
            for mb in s.scalars(select(Mailbox).where(Mailbox.active.is_(True))):
                token = self.secrets.decrypt(mb.enc_refresh_token) if mb.enc_refresh_token else None
                if not token:
                    mb.status = "reauth"
                    continue
                sources.append(GmailSource(
                    mailbox_id=mb.id, email=mb.email, refresh_token=token,
                    client_id=self.settings.google_client_id, client_secret=self.settings.google_client_secret,
                    query=self.settings.gmail_query, label_done=self.settings.label_done,
                    label_manual=self.settings.label_manual,
                ))
        return sources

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
