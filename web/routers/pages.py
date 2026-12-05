"""Pages HTML : tableau de bord, journal, boîtes mail. Tout est limité aux boîtes de l'utilisateur."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select

from db import Event, Mailbox
from services import stats as st

from ..deps import AppContext, CurrentUser, current_lang, flash, get_ctx, page_user, render

router = APIRouter()


def _pending(ctx: AppContext, request: Request, scope: list[str] | None) -> list[dict]:
    cache: st.PendingCache = request.app.state.pending_cache

    def compute() -> list[dict]:
        out = []
        try:
            sources = ctx.runner.build_sources()
        except Exception:
            return out
        for src in sources:
            try:
                out.append({"name": src.name, "count": src.pending_count()})
            except Exception:
                out.append({"name": src.name, "count": None})
        return out

    return [p for p in cache.get(compute) if scope is None or p["name"] in scope]


@router.get("/")
def dashboard(request: Request, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    tz = ctx.settings.app_timezone
    since, _ = st.local_day_bounds_utc(st.today_local(tz), tz)
    scope = ctx.scope(user)
    return render(
        request, "dashboard.html", user,
        kpis=st.kpis(ctx.db, since, scope),
        # Administrateur : chiffres globaux seulement (aucun nom de fichier des autres utilisateurs).
        system_kpis=st.kpis(ctx.db, since, None) if user.is_admin and scope is not None else None,
        review=ctx.documents.counts(scope),
        events=st.recent_events(ctx.db, 20, scope),
        alerts=st.premier_pv_alerts(ctx.db, mailboxes=scope),
        problems=st.mailbox_problems(ctx.db, None if user.is_admin else scope),
        pending=_pending(ctx, request, scope),
        has_mailbox=scope is None or bool(scope),
        running=ctx.runner.is_running,
        current_run_id=ctx.runner.current_run_id,
    )


@router.post("/events/{event_id}/ack")
def ack_event(event_id: int, request: Request, user: CurrentUser = Depends(page_user),
              ctx: AppContext = Depends(get_ctx)):
    scope = ctx.scope(user)
    with ctx.db.session() as s:
        ev = s.get(Event, event_id)
        if ev and (scope is None or ev.mailbox in scope):
            ev.acked = True
    return RedirectResponse("/", status_code=303)


# --------------------------------------------------------------------- journal
def _parse_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _filter_from(request: Request) -> st.EventFilter:
    qp = request.query_params
    return st.EventFilter(
        date_from=_parse_date(qp.get("date_from")),
        date_to=_parse_date(qp.get("date_to")),
        status=qp.get("status") or None,
        chantier=(qp.get("chantier") or "").strip() or None,
        q=(qp.get("q") or "").strip() or None,
    )


@router.get("/logs")
def logs(request: Request, page: int = 1, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    flt = _filter_from(request)
    page = max(page, 1)
    events, total = st.search_events(ctx.db, flt, ctx.settings.app_timezone, page=page, mailboxes=ctx.scope(user))
    query = {k: v for k, v in request.query_params.items() if k not in ("page", "lang") and v}
    return render(
        request, "logs.html", user, events=events, total=total, page=page, per_page=50,
        flt=flt, query=query, statuses=st.STATUSES,
    )


@router.get("/logs.csv")
def logs_csv(request: Request, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    lang = current_lang(request, ctx, user)
    t = ctx.i18n.translator(lang)
    tz = ctx.settings.app_timezone
    events, _ = st.search_events(ctx.db, _filter_from(request), tz, limit=50000, mailboxes=ctx.scope(user))
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([t(f"col.{c}") for c in
                ("date", "status", "chantier", "doctype", "filename", "dest", "reason", "flags", "sender", "subject", "mailbox")])
    for e in events:
        w.writerow([
            st.to_local(e.created, tz).strftime("%Y-%m-%d %H:%M:%S"), t(f"status.{e.status}"), e.chantier or "",
            e.doctype or "", e.filename, e.dest_path, t(f"reason.{e.reason_code}", **e.reason_params),
            e.flags, e.sender, e.subject, e.mailbox,
        ])
    data = "﻿" + buf.getvalue()  # BOM : Excel ouvre correctement l'UTF-8
    name = f"journal_tri_{datetime.now():%Y%m%d_%H%M}.csv"
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --------------------------------------------------------------- boîtes mail
def can_manage(user: CurrentUser, mb: Mailbox) -> bool:
    """Un administrateur gère toutes les boîtes ; un utilisateur, seulement celles qu'il a reliées."""
    return user.is_admin or mb.user_id == user.id or mb.email.lower() == user.email.lower()


@router.get("/mailboxes")
def mailboxes(request: Request, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    with ctx.db.session() as s:
        boxes = [mb for mb in s.scalars(select(Mailbox).order_by(Mailbox.email)) if can_manage(user, mb)]
    return render(request, "mailboxes.html", user, boxes=boxes)


def _owned_box(s, box_id: int, user: CurrentUser) -> Mailbox | None:
    mb = s.get(Mailbox, box_id)
    return mb if mb and can_manage(user, mb) else None


@router.post("/mailboxes/{box_id}/toggle")
def mailbox_toggle(box_id: int, request: Request, user: CurrentUser = Depends(page_user),
                   ctx: AppContext = Depends(get_ctx)):
    with ctx.db.session() as s:
        mb = _owned_box(s, box_id, user)
        if mb:
            mb.active = not mb.active
    request.app.state.pending_cache.invalidate()
    return RedirectResponse("/mailboxes", status_code=303)


@router.post("/mailboxes/{box_id}/delete")
def mailbox_delete(box_id: int, request: Request, user: CurrentUser = Depends(page_user),
                   ctx: AppContext = Depends(get_ctx)):
    with ctx.db.session() as s:
        mb = _owned_box(s, box_id, user)
        if mb:
            email = mb.email
            s.delete(mb)
            flash(request, "success", "flash.mailbox_removed", email=email)
    from mailsrc.outlook_source import forget_cached_token

    forget_cached_token(box_id)
    request.app.state.pending_cache.invalidate()
    return RedirectResponse("/mailboxes", status_code=303)
