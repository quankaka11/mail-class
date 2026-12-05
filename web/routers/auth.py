"""Connexion Google et autorisation des boîtes Gmail."""
from __future__ import annotations

import logging
import secrets as pysecrets

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from db import Mailbox, User, utcnow
from mailsrc.gmail_source import GMAIL_SCOPE
from services import oauth

from ..deps import AppContext, CurrentUser, flash, get_ctx, optional_user, page_admin, render

log = logging.getLogger(__name__)
router = APIRouter()


def _safe_next(path: str | None) -> str:
    return path if path and path.startswith("/") and not path.startswith("//") else "/"


@router.get("/login")
def login_page(request: Request, user: CurrentUser | None = Depends(optional_user)):
    if user is not None:
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html", None, next=_safe_next(request.query_params.get("next")))


@router.get("/auth/google")
def auth_google(request: Request, next: str = "/", ctx: AppContext = Depends(get_ctx)):
    url, pending = oauth.authorization_url(ctx.settings, "login")
    request.session["oauth"] = {**pending, "next": _safe_next(next)}
    return RedirectResponse(url, status_code=303)


@router.get("/mailboxes/connect")
def mailbox_connect(request: Request, user: CurrentUser = Depends(page_admin), ctx: AppContext = Depends(get_ctx)):
    if not ctx.settings.google_client_id or not ctx.settings.google_client_secret:
        flash(request, "error", "flash.oauth_not_configured")
        return RedirectResponse("/mailboxes", status_code=303)
    url, pending = oauth.authorization_url(ctx.settings, "connect")
    request.session["oauth"] = {**pending, "next": "/mailboxes"}
    return RedirectResponse(url, status_code=303)


@router.get("/auth/callback")
def auth_callback(request: Request, ctx: AppContext = Depends(get_ctx),
                  user: CurrentUser | None = Depends(optional_user)):
    pending = request.session.pop("oauth", None)
    qp = request.query_params
    if not pending or not qp.get("state") or not pysecrets.compare_digest(qp["state"], pending.get("state", "")):
        flash(request, "error", "flash.oauth_state")
        return RedirectResponse("/login", status_code=303)
    fallback = "/mailboxes" if pending["mode"] == "connect" else "/login"
    if qp.get("error"):
        flash(request, "error", "flash.oauth_denied", error=qp["error"])
        return RedirectResponse(fallback, status_code=303)

    try:
        result = oauth.exchange_code(ctx.settings, pending, request.url.query)
    except Exception as exc:
        log.warning("échec OAuth : %s", exc)
        flash(request, "error", "flash.oauth_failed", error=str(exc)[:200])
        return RedirectResponse(fallback, status_code=303)

    if pending["mode"] == "connect":
        return _finish_connect(request, ctx, user, result)
    return _finish_login(request, ctx, result, pending.get("next", "/"))


def _finish_login(request: Request, ctx: AppContext, result: oauth.OAuthResult, next_path: str):
    if not ctx.settings.is_email_allowed(result.email):
        flash(request, "error", "flash.not_allowed", email=result.email)
        return RedirectResponse("/login", status_code=303)
    with ctx.db.session() as s:
        u = s.scalar(select(User).where(User.email == result.email))
        if u is None:
            u = User(email=result.email)
            s.add(u)
        u.name = result.name
        u.is_admin = ctx.settings.is_admin(result.email)
        u.last_login = utcnow()
        s.flush()
        user_id = u.id
    request.session.clear()  # nouvelle session après connexion
    request.session["user_id"] = user_id
    return RedirectResponse(_safe_next(next_path), status_code=303)


def _finish_connect(request: Request, ctx: AppContext, user: CurrentUser | None, result: oauth.OAuthResult):
    if user is None or not user.is_admin:
        flash(request, "error", "flash.admin_only")
        return RedirectResponse("/login", status_code=303)
    if GMAIL_SCOPE not in result.scopes:
        flash(request, "error", "flash.gmail_scope_missing")
        return RedirectResponse("/mailboxes", status_code=303)
    if not result.refresh_token:
        flash(request, "error", "flash.no_refresh_token")
        return RedirectResponse("/mailboxes", status_code=303)
    with ctx.db.session() as s:
        mb = s.scalar(select(Mailbox).where(Mailbox.email == result.email))
        if mb is None:
            mb = Mailbox(email=result.email)
            s.add(mb)
        mb.enc_refresh_token = ctx.secrets.encrypt(result.refresh_token)
        mb.user_id = user.id if not ctx.settings.auth_disabled else None
        mb.active = True
        mb.status = "ok"
        mb.status_detail = ""
    request.app.state.pending_cache.invalidate()
    flash(request, "success", "flash.mailbox_connected", email=result.email)
    return RedirectResponse("/mailboxes", status_code=303)


@router.api_route("/logout", methods=["GET", "POST"])
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
