"""Base SQLite (SQLAlchemy 2.x)."""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


def utcnow() -> datetime:
    """UTC naïf (SQLite ne stocke pas le fuseau)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    lang: Mapped[str | None] = mapped_column(String(5), nullable=True)
    last_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Mailbox(Base):
    __tablename__ = "mailboxes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    provider: Mapped[str] = mapped_column(String(20), default="gmail")   # gmail | outlook
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    enc_refresh_token: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(20), default="ok")     # ok | reauth | error
    status_detail: Mapped[str] = mapped_column(Text, default="")
    last_sync: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(20))                  # manual | auto
    started: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | done | error
    stats_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")

    @property
    def stats(self) -> dict[str, Any]:
        return json.loads(self.stats_json or "{}")


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"), nullable=True, index=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    mailbox: Mapped[str] = mapped_column(String(320), default="")
    message_id: Mapped[str] = mapped_column(String(500), default="")
    subject: Mapped[str] = mapped_column(Text, default="")
    sender: Mapped[str] = mapped_column(String(500), default="")
    filename: Mapped[str] = mapped_column(Text, default="")
    chantier: Mapped[str | None] = mapped_column(String(300), nullable=True, index=True)
    doctype: Mapped[str | None] = mapped_column(String(40), nullable=True)
    dest_path: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(20), index=True)
    reason_code: Mapped[str] = mapped_column(String(60), default="")
    reason_params_json: Mapped[str] = mapped_column(Text, default="{}")
    flags: Mapped[str] = mapped_column(String(300), default="")       # liste séparée par des virgules
    acked: Mapped[bool] = mapped_column(Boolean, default=False)

    @property
    def reason_params(self) -> dict[str, Any]:
        return json.loads(self.reason_params_json or "{}")

    @property
    def flag_list(self) -> list[str]:
        return [f for f in self.flags.split(",") if f]


class Document(Base):
    """Un document classé, en attente de validation par le propriétaire de la boîte.

    Le fichier n'est PAS stocké : seul de quoi le retrouver dans la boîte mail (source_id + empreinte).
    """
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"), nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    mailbox: Mapped[str] = mapped_column(String(320), index=True)          # adresse de la boîte, ou "local"
    message_id: Mapped[str] = mapped_column(String(500), default="")
    source_id: Mapped[str] = mapped_column(String(1000))                    # id Gmail / Graph / chemin .eml
    received: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    subject: Mapped[str] = mapped_column(Text, default="")
    sender: Mapped[str] = mapped_column(String(500), default="")
    kind: Mapped[str] = mapped_column(String(20))                            # attachment | eml
    filename: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    content_type: Mapped[str] = mapped_column(String(200), default="")
    # Proposition du système
    status: Mapped[str] = mapped_column(String(20))                          # OK | MANUEL | COMPTA
    chantier: Mapped[str | None] = mapped_column(String(300), nullable=True)
    doctype: Mapped[str | None] = mapped_column(String(40), nullable=True)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    reason_code: Mapped[str] = mapped_column(String(60), default="")
    reason_params_json: Mapped[str] = mapped_column(Text, default="{}")
    flags: Mapped[str] = mapped_column(String(300), default="")
    # Validation par l'utilisateur
    review: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending | approved | rejected
    final_chantier: Mapped[str | None] = mapped_column(String(300), nullable=True)
    final_doctype: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reviewed_by: Mapped[str] = mapped_column(String(320), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    forwarded: Mapped[str] = mapped_column(String(20), default="")            # "" | sent | dry_run | error
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    download_count: Mapped[int] = mapped_column(Integer, default=0)

    @property
    def reason_params(self) -> dict[str, Any]:
        return json.loads(self.reason_params_json or "{}")

    @property
    def flag_list(self) -> list[str]:
        return [f for f in self.flags.split(",") if f]

    @property
    def effective_chantier(self) -> str | None:
        return self.final_chantier if self.review == "approved" else self.chantier

    @property
    def effective_doctype(self) -> str | None:
        return self.final_doctype if self.review == "approved" else self.doctype


class ProcessedMessage(Base):
    __tablename__ = "processed_messages"
    __table_args__ = (UniqueConstraint("mailbox", "message_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mailbox: Mapped[str] = mapped_column(String(320))
    message_id: Mapped[str] = mapped_column(String(500))
    processed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Database:
    def __init__(self, url: str):
        self.engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(self.engine, "connect")
        def _pragmas(dbapi_conn, _):  # WAL : lectures du tableau de bord pendant un tri
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)
        self._migrate()

    # Colonnes ajoutées après la première version : ALTER TABLE si absentes (base SQLite existante).
    _ADDED_COLUMNS = {
        "mailboxes": {"provider": "VARCHAR(20) NOT NULL DEFAULT 'gmail'"},
    }

    def _migrate(self) -> None:
        with self.engine.begin() as conn:
            for table, columns in self._ADDED_COLUMNS.items():
                existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
                for name, ddl in columns.items():
                    if name not in existing:
                        conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self.Session()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()
