"""Pages HTML : tableau de bord, journal, vérification manuelle, boîtes mail."""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select

from classifier.chantiers import list_chantier_dirs
from classifier.doctype import MANUAL_DIR
from classifier.fsutil import safe_move
from classifier.models import DocType
from classifier.router import dest_for
from db import Event, Mailbox
from services import stats as st
from services.pipeline import host_prefix_len

from ..deps import AppContext, CurrentUser, flash, get_ctx, page_admin, page_user, render

router = APIRouter()

MANUAL_DOCTYPES = [d for d in DocType]


def _pending(ctx: AppContext, request: Request) -> list[dict]:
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

    return cache.get(compute)


@router.get("/")
def dashboard(request: Request, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    tz = ctx.settings.app_timezone
    since, _ = st.local_day_bounds_utc(st.today_local(tz), tz)
    return render(
        request, "dashboard.html", user,
        kpis=st.kpis(ctx.db, since),
        events=st.recent_events(ctx.db, 20),
        alerts=st.premier_pv_alerts(ctx.db),
        problems=st.mailbox_problems(ctx.db),
        pending=_pending(ctx, request),
        running=ctx.runner.is_running,
        current_run_id=ctx.runner.current_run_id,
    )


@router.post("/events/{event_id}/ack")
def ack_event(event_id: int, request: Request, user: CurrentUser = Depends(page_user),
              ctx: AppContext = Depends(get_ctx)):
    with ctx.db.session() as s:
        ev = s.get(Event, event_id)
        if ev:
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
    events, total = st.search_events(ctx.db, flt, ctx.settings.app_timezone, page=page)
    query = {k: v for k, v in request.query_params.items() if k not in ("page", "lang") and v}
    return render(
        request, "logs.html", user, events=events, total=total, page=page, per_page=50,
        flt=flt, query=query, statuses=st.STATUSES,
    )


@router.get("/logs.csv")
def logs_csv(request: Request, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    from ..deps import current_lang

    lang = current_lang(request, ctx, user)
    t = ctx.i18n.translator(lang)
    tz = ctx.settings.app_timezone
    events, _ = st.search_events(ctx.db, _filter_from(request), tz, limit=50000)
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


# ------------------------------------------------------------ vérification
def _manual_files(root: Path, tz: str) -> list[dict]:
    folder = root / MANUAL_DIR
    if not folder.is_dir():
        return []
    files = []
    for p in sorted(folder.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file():
            stat = p.stat()
            files.append({"name": p.name, "size": stat.st_size,
                          "mtime": datetime.fromtimestamp(stat.st_mtime, ZoneInfo(tz))})
    return files


@router.get("/manual")
def manual(request: Request, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    root = ctx.settings.chantiers_root
    return render(
        request, "manual.html", user,
        files=_manual_files(root, ctx.settings.app_timezone), chantiers=list_chantier_dirs(root), doctypes=MANUAL_DOCTYPES,
    )


@router.post("/manual/move")
def manual_move(
    request: Request,
    filename: str = Form(...),
    chantier: str = Form(""),
    doctype: str = Form(...),
    user: CurrentUser = Depends(page_user),
    ctx: AppContext = Depends(get_ctx),
):
    root = ctx.settings.chantiers_root
    folder = root / MANUAL_DIR
    src = folder / filename
    # Le nom doit désigner un fichier existant directement dans le dossier « à vérifier ».
    if Path(filename).name != filename or not src.is_file():
        flash(request, "error", "flash.manual_not_found", filename=filename)
        return RedirectResponse("/manual", status_code=303)
    try:
        dt = DocType(doctype)
    except ValueError:
        flash(request, "error", "flash.manual_bad_input")
        return RedirectResponse("/manual", status_code=303)
    if not dt.is_compta and chantier not in list_chantier_dirs(root):
        flash(request, "error", "flash.manual_bad_input")
        return RedirectResponse("/manual", status_code=303)

    dest_rel = dest_for(chantier, dt)
    result = safe_move(root, src, dest_rel, prefix_len=host_prefix_len(ctx.settings))
    with ctx.db.session() as s:
        s.add(Event(
            mailbox="manuel", filename=filename, chantier=chantier or None, doctype=dt.value,
            dest_path=result.path.relative_to(root).as_posix(), status="COMPTA" if dt.is_compta else "OK",
            reason_code="manual_move", reason_params_json=json.dumps({"user": user.email}),
            flags="DUPLICATE" if result.status == "duplicate" else "",
        ))
    flash(request, "success", "flash.manual_moved", filename=filename, dest=dest_rel)
    return RedirectResponse("/manual", status_code=303)


# --------------------------------------------------------------- boîtes mail
@router.get("/mailboxes")
def mailboxes(request: Request, user: CurrentUser = Depends(page_admin), ctx: AppContext = Depends(get_ctx)):
    with ctx.db.session() as s:
        boxes = list(s.scalars(select(Mailbox).order_by(Mailbox.email)))
    return render(request, "mailboxes.html", user, boxes=boxes)


@router.post("/mailboxes/{box_id}/toggle")
def mailbox_toggle(box_id: int, request: Request, user: CurrentUser = Depends(page_admin),
                   ctx: AppContext = Depends(get_ctx)):
    with ctx.db.session() as s:
        mb = s.get(Mailbox, box_id)
        if mb:
            mb.active = not mb.active
    request.app.state.pending_cache.invalidate()
    return RedirectResponse("/mailboxes", status_code=303)


@router.post("/mailboxes/{box_id}/delete")
def mailbox_delete(box_id: int, request: Request, user: CurrentUser = Depends(page_admin),
                   ctx: AppContext = Depends(get_ctx)):
    with ctx.db.session() as s:
        mb = s.get(Mailbox, box_id)
        if mb:
            email = mb.email
            s.delete(mb)
            flash(request, "success", "flash.mailbox_removed", email=email)
    request.app.state.pending_cache.invalidate()
    return RedirectResponse("/mailboxes", status_code=303)
