"""Connexion (Google / Microsoft) et autorisation des boîtes mail (Gmail / Outlook).

Chaque utilisateur connecté peut relier SA propre boîte ; un administrateur peut relier n'importe quelle boîte.
"""
from __future__ import annotations

import logging
import secrets as pysecrets

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from db import Mailbox, User, utcnow
from mailsrc.gmail_source import GMAIL_SCOPE
from services import oauth, oauth_ms

from ..deps import AppContext, CurrentUser, flash, get_ctx, optional_user, page_user, render

log = logging.getLogger(__name__)
router = APIRouter()

PROVIDERS = ("gmail", "outlook")


def _safe_next(path: str | None) -> str:
    return path if path and path.startswith("/") and not path.startswith("//") else "/"


@router.get("/login")
def login_page(request: Request, user: CurrentUser | None = Depends(optional_user)):
    if user is not None:
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html", None, next=_safe_next(request.query_params.get("next")))


# ------------------------------------------------------------------ démarrage
@router.get("/auth/google")
def auth_google(request: Request, next: str = "/", ctx: AppContext = Depends(get_ctx)):
    if not ctx.settings.google_enabled:
        flash(request, "error", "flash.provider_not_configured", provider="Google")
        return RedirectResponse("/login", status_code=303)
    url, pending = oauth.authorization_url(ctx.settings, "login")
    request.session["oauth"] = {**pending, "next": _safe_next(next)}
    return RedirectResponse(url, status_code=303)


@router.get("/auth/microsoft")
def auth_microsoft(request: Request, next: str = "/", ctx: AppContext = Depends(get_ctx)):
    if not ctx.settings.microsoft_enabled:
        flash(request, "error", "flash.provider_not_configured", provider="Microsoft")
        return RedirectResponse("/login", status_code=303)
    url, pending = oauth_ms.authorization_url(ctx.settings, "login")
    request.session["oauth_ms"] = {**pending, "next": _safe_next(next)}
    return RedirectResponse(url, status_code=303)


@router.get("/mailboxes/connect")
def mailbox_connect_legacy():
    return RedirectResponse("/mailboxes/connect/gmail", status_code=303)


@router.get("/mailboxes/connect/{provider}")
def mailbox_connect(provider: str, request: Request, user: CurrentUser = Depends(page_user),
                    ctx: AppContext = Depends(get_ctx)):
    if provider == "outlook" and ctx.settings.microsoft_enabled:
        url, pending = oauth_ms.authorization_url(ctx.settings, "connect")
        request.session["oauth_ms"] = {**pending, "next": "/mailboxes"}
        return RedirectResponse(url, status_code=303)
    if provider == "gmail" and ctx.settings.google_enabled:
        url, pending = oauth.authorization_url(ctx.settings, "connect")
        request.session["oauth"] = {**pending, "next": "/mailboxes"}
        return RedirectResponse(url, status_code=303)
    flash(request, "error", "flash.provider_not_configured", provider=provider)
    return RedirectResponse("/mailboxes", status_code=303)


# ------------------------------------------------------------------- retours
def _check_return(request: Request, key: str) -> tuple[dict | None, RedirectResponse | None]:
    pending = request.session.pop(key, None)
    qp = request.query_params
    expected = (pending or {}).get("state") or (pending or {}).get("flow", {}).get("state", "")
    if not pending or not qp.get("state") or not pysecrets.compare_digest(qp["state"], expected):
        flash(request, "error", "flash.oauth_state")
        return None, RedirectResponse("/login", status_code=303)
    if qp.get("error"):
        flash(request, "error", "flash.oauth_denied", error=qp.get("error_description") or qp["error"])
        return None, RedirectResponse("/mailboxes" if pending["mode"] == "connect" else "/login", status_code=303)
    return pending, None


@router.get("/auth/callback")
def auth_callback(request: Request, ctx: AppContext = Depends(get_ctx),
                  user: CurrentUser | None = Depends(optional_user)):
    pending, redirect = _check_return(request, "oauth")
    if redirect:
        return redirect
    fallback = "/mailboxes" if pending["mode"] == "connect" else "/login"
    try:
        result = oauth.exchange_code(ctx.settings, pending, request.url.query)
    except Exception as exc:
        log.warning("échec OAuth Google : %s", exc)
        flash(request, "error", "flash.oauth_failed", error=str(exc)[:200])
        return RedirectResponse(fallback, status_code=303)
    if pending["mode"] == "connect":
        if GMAIL_SCOPE not in result.scopes:
            flash(request, "error", "flash.gmail_scope_missing")
            return RedirectResponse("/mailboxes", status_code=303)
        return _finish_connect(request, ctx, user, "gmail", result.email, result.refresh_token)
    return _finish_login(request, ctx, result.email, result.name, pending.get("next", "/"))


@router.get("/auth/microsoft/callback")
def auth_microsoft_callback(request: Request, ctx: AppContext = Depends(get_ctx),
                            user: CurrentUser | None = Depends(optional_user)):
    pending, redirect = _check_return(request, "oauth_ms")
    if redirect:
        return redirect
    fallback = "/mailboxes" if pending["mode"] == "connect" else "/login"
    try:
        result = oauth_ms.exchange_code(ctx.settings, pending, dict(request.query_params))
    except PermissionError as exc:
        flash(request, "error", "flash.ms_denied", error=str(exc)[:200])
        return RedirectResponse(fallback, status_code=303)
    except Exception as exc:
        log.warning("échec OAuth Microsoft : %s", exc)
        flash(request, "error", "flash.oauth_failed", error=str(exc)[:200])
        return RedirectResponse(fallback, status_code=303)
    log.info("connexion Microsoft : tenant %s", result.tenant_id)
    if pending["mode"] == "connect":
        if not oauth_ms.has_mail_scope(result.scopes):
            flash(request, "error", "flash.outlook_scope_missing")
            return RedirectResponse("/mailboxes", status_code=303)
        return _finish_connect(request, ctx, user, "outlook", result.email, result.refresh_token)
    return _finish_login(request, ctx, result.email, result.name, pending.get("next", "/"))


def _finish_login(request: Request, ctx: AppContext, email: str, name: str, next_path: str):
    if not ctx.settings.is_email_allowed(email):
        flash(request, "error", "flash.not_allowed", email=email)
        return RedirectResponse("/login", status_code=303)
    with ctx.db.session() as s:
        u = s.scalar(select(User).where(User.email == email))
        if u is None:
            u = User(email=email)
            s.add(u)
        u.name = name or u.name
        u.is_admin = ctx.settings.is_admin(email)
        u.last_login = utcnow()
        s.flush()
        user_id = u.id
    request.session.clear()  # nouvelle session après connexion
    request.session["user_id"] = user_id
    return RedirectResponse(_safe_next(next_path), status_code=303)


def can_connect(user: CurrentUser, mailbox_email: str) -> bool:
    """Un utilisateur ne relie que sa propre boîte ; un administrateur, n'importe laquelle."""
    return user.is_admin or mailbox_email.strip().lower() == user.email.strip().lower()


def _finish_connect(request: Request, ctx: AppContext, user: CurrentUser | None, provider: str,
                    email: str, refresh_token: str | None):
    if user is None:
        flash(request, "error", "flash.oauth_state")
        return RedirectResponse("/login", status_code=303)
    if not can_connect(user, email):
        flash(request, "error", "flash.mailbox_not_own", email=email, own=user.email)
        return RedirectResponse("/mailboxes", status_code=303)
    if not refresh_token:
        flash(request, "error", "flash.no_refresh_token")
        return RedirectResponse("/mailboxes", status_code=303)
    with ctx.db.session() as s:
        mb = s.scalar(select(Mailbox).where(Mailbox.email == email))
        if mb is None:
            mb = Mailbox(email=email)
            s.add(mb)
        mb.provider = provider
        mb.enc_refresh_token = ctx.secrets.encrypt(refresh_token)
        mb.user_id = user.id if not ctx.settings.auth_disabled else None
        mb.active = True
        mb.status = "ok"
        mb.status_detail = ""
        s.flush()
        mailbox_id = mb.id
    if provider == "outlook" and mailbox_id:
        from mailsrc.outlook_source import forget_cached_token

        forget_cached_token(mailbox_id)
    request.app.state.pending_cache.invalidate()
    flash(request, "success", "flash.mailbox_connected", email=email)
    return RedirectResponse("/mailboxes", status_code=303)


@router.api_route("/logout", methods=["GET", "POST"])
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
