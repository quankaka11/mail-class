"""Tri automatique toutes les POLL_INTERVAL_MIN minutes (0 = désactivé)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from .runner import Runner

log = logging.getLogger(__name__)


def start_scheduler(runner: Runner, interval_min: int) -> BackgroundScheduler | None:
    if interval_min <= 0:
        log.info("tri automatique désactivé (POLL_INTERVAL_MIN=0)")
        return None
    sched = BackgroundScheduler(daemon=True)
    sched.add_job(
        runner.start,
        "interval",
        minutes=interval_min,
        args=["auto"],
        id="tri-auto",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now() + timedelta(minutes=1),
    )
    sched.start()
    log.info("tri automatique toutes les %s min", interval_min)
    return sched
