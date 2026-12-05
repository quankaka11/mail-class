"""Requêtes du tableau de bord et du journal."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import Select, func, or_, select

from db import Database, Event, Mailbox

STATUSES = ("OK", "MANUEL", "COMPTA", "IGNORED", "ERROR")


def local_day_bounds_utc(day: date, tz: str) -> tuple[datetime, datetime]:
    zone = ZoneInfo(tz)
    start = datetime.combine(day, dtime.min, tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)
    end = datetime.combine(day + timedelta(days=1), dtime.min, tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)
    return start, end


def today_local(tz: str) -> date:
    return datetime.now(ZoneInfo(tz)).date()


def to_local(dt: datetime | None, tz: str) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz))


def kpis(db: Database, since: datetime) -> dict[str, int]:
    with db.session() as s:
        rows = s.execute(
            select(Event.status, func.count()).where(Event.created >= since).group_by(Event.status)
        ).all()
    counts = {st: 0 for st in STATUSES}
    counts.update({st: n for st, n in rows})
    counts["total"] = sum(n for st, n in counts.items() if st not in ("IGNORED", "total"))
    return counts


def recent_events(db: Database, limit: int = 20) -> list[Event]:
    with db.session() as s:
        return list(s.scalars(
            select(Event).where(Event.status != "IGNORED").order_by(Event.id.desc()).limit(limit)
        ))


def premier_pv_alerts(db: Database, days: int = 30) -> list[Event]:
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    with db.session() as s:
        return list(s.scalars(
            select(Event).where(Event.flags.contains("PREMIER_PV"), Event.acked.is_(False), Event.created >= since)
            .order_by(Event.id.desc())
        ))


def mailbox_problems(db: Database) -> list[Mailbox]:
    with db.session() as s:
        return list(s.scalars(select(Mailbox).where(Mailbox.active.is_(True), Mailbox.status != "ok")))


@dataclass
class EventFilter:
    date_from: date | None = None
    date_to: date | None = None
    status: str | None = None
    chantier: str | None = None
    q: str | None = None

    def apply(self, stmt: Select, tz: str) -> Select:
        if self.date_from:
            stmt = stmt.where(Event.created >= local_day_bounds_utc(self.date_from, tz)[0])
        if self.date_to:
            stmt = stmt.where(Event.created < local_day_bounds_utc(self.date_to, tz)[1])
        if self.status in STATUSES:
            stmt = stmt.where(Event.status == self.status)
        if self.chantier:
            stmt = stmt.where(Event.chantier.contains(self.chantier))
        if self.q:
            like = f"%{self.q}%"
            stmt = stmt.where(or_(Event.filename.like(like), Event.subject.like(like), Event.sender.like(like)))
        return stmt


def search_events(db: Database, flt: EventFilter, tz: str, page: int = 1, per_page: int = 50,
                  limit: int | None = None) -> tuple[list[Event], int]:
    with db.session() as s:
        base = flt.apply(select(Event), tz)
        total = s.scalar(flt.apply(select(func.count(Event.id)), tz)) or 0
        stmt = base.order_by(Event.id.desc())
        stmt = stmt.limit(limit) if limit else stmt.offset((page - 1) * per_page).limit(per_page)
        return list(s.scalars(stmt)), total


class PendingCache:
    """Nombre de mails en attente par boîte (appel réseau → mis en cache 60 s)."""

    def __init__(self, ttl: float = 60):
        self.ttl = ttl
        self._lock = threading.Lock()
        self._value: list[dict] | None = None
        self._at = 0.0

    def get(self, compute) -> list[dict]:
        with self._lock:
            if self._value is not None and time.monotonic() - self._at < self.ttl:
                return self._value
        value = compute()
        with self._lock:
            self._value, self._at = value, time.monotonic()
        return value

    def invalidate(self) -> None:
        with self._lock:
            self._value = None
