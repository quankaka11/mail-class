"""API JSON (utilisée par le bouton « Lancer le tri » et réutilisable par de futurs agents)."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from db import Run
from services import stats as st

from ..deps import AppContext, CurrentUser, api_user, get_ctx

router = APIRouter(prefix="/api", tags=["api"])


class RunOut(BaseModel):
    id: int
    trigger: str
    status: str
    started: datetime
    finished: datetime | None
    stats: dict
    error: str = ""


class EventOut(BaseModel):
    id: int
    created: datetime
    mailbox: str
    filename: str
    chantier: str | None
    doctype: str | None
    dest_path: str
    status: str
    reason_code: str
    reason_params: dict
    flags: list[str]
    subject: str
    sender: str


@router.post("/run", status_code=202)
def start_run(request: Request, user: CurrentUser = Depends(api_user), ctx: AppContext = Depends(get_ctx)):
    run_id = ctx.runner.start("manual")
    if run_id is None:
        return JSONResponse({"detail": "run_in_progress", "run_id": ctx.runner.current_run_id}, status_code=409)
    request.app.state.pending_cache.invalidate()
    return {"run_id": run_id}


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, user: CurrentUser = Depends(api_user), ctx: AppContext = Depends(get_ctx)):
    with ctx.db.session() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        return RunOut(id=run.id, trigger=run.trigger, status=run.status, started=run.started,
                      finished=run.finished, stats=run.stats, error=run.error)


@router.get("/stats")
def get_stats(user: CurrentUser = Depends(api_user), ctx: AppContext = Depends(get_ctx)):
    tz = ctx.settings.app_timezone
    since, _ = st.local_day_bounds_utc(st.today_local(tz), tz)
    scope = ctx.scope(user)
    return {"today": st.kpis(ctx.db, since, scope), "review": ctx.documents.counts(scope),
            "running": ctx.runner.is_running, "run_id": ctx.runner.current_run_id}


@router.get("/events", response_model=list[EventOut])
def get_events(limit: int = 50, status: str | None = None, user: CurrentUser = Depends(api_user),
               ctx: AppContext = Depends(get_ctx)):
    events, _ = st.search_events(ctx.db, st.EventFilter(status=status), ctx.settings.app_timezone,
                                 limit=max(1, min(limit, 500)), mailboxes=ctx.scope(user))
    return [
        EventOut(id=e.id, created=e.created, mailbox=e.mailbox, filename=e.filename, chantier=e.chantier,
                 doctype=e.doctype, dest_path=e.dest_path, status=e.status, reason_code=e.reason_code,
                 reason_params=e.reason_params, flags=e.flag_list, subject=e.subject, sender=e.sender)
        for e in events
    ]
