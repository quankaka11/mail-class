"""Dépendances FastAPI partagées : contexte, utilisateur courant, langue, messages flash, rendu."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from config import SUPPORTED_LANGS, Settings
from db import Database, User, utcnow
from services.access import user_mailboxes
from services.documents import DocumentService
from services.runner import Runner
from services.secrets import AppSecrets

from .i18n import LANG_COOKIE, I18n, resolve_lang

DEV_USER_EMAIL = "admin@local"


@dataclass
class AppContext:
    settings: Settings
    db: Database
    i18n: I18n
    runner: Runner
    secrets: AppSecrets
    templates: Jinja2Templates
    documents: DocumentService

    def scope(self, user: "CurrentUser") -> list[str] | None:
        """Boîtes dont l'utilisateur peut voir les données (None = toutes, en mode test local)."""
        return user_mailboxes(self.settings, self.db, user.id, user.email)


@dataclass
class CurrentUser:
    id: int
    email: str
    name: str
    is_admin: bool
    lang: str | None


class LoginRequired(Exception):
    def __init__(self, next_path: str = "/"):
        self.next_path = next_path


class PageForbidden(Exception):
    pass


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def _to_current(u: User) -> CurrentUser:
    return CurrentUser(u.id, u.email, u.name, u.is_admin, u.lang)


def optional_user(request: Request, ctx: AppContext = Depends(get_ctx)) -> CurrentUser | None:
    if ctx.settings.auth_disabled:
        with ctx.db.session() as s:
            u = s.scalar(select(User).where(User.email == DEV_USER_EMAIL))
            if u is None:
                u = User(email=DEV_USER_EMAIL, name="Admin (local)", is_admin=True, last_login=utcnow())
                s.add(u)
                s.flush()
            return _to_current(u)
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    with ctx.db.session() as s:
        u = s.get(User, user_id)
        if u is None or not ctx.settings.is_email_allowed(u.email):
            request.session.clear()
            return None
        # Les droits admin suivent ADMIN_EMAILS (modifiable sans toucher à la base).
        u.is_admin = ctx.settings.is_admin(u.email)
        return _to_current(u)


def page_user(request: Request, user: CurrentUser | None = Depends(optional_user)) -> CurrentUser:
    if user is None:
        raise LoginRequired(request.url.path)
    return user


def page_admin(user: CurrentUser = Depends(page_user)) -> CurrentUser:
    if not user.is_admin:
        raise PageForbidden()
    return user


def api_user(user: CurrentUser | None = Depends(optional_user)) -> CurrentUser:
    if user is None:
        raise HTTPException(status_code=401, detail="authentication required")
    return user


def api_admin(user: CurrentUser = Depends(api_user)) -> CurrentUser:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="admin only")
    return user


# ------------------------------------------------------------------- langue
def current_lang(request: Request, ctx: AppContext, user: CurrentUser | None) -> str:
    query = request.query_params.get("lang")
    lang = resolve_lang(
        query,
        request.cookies.get(LANG_COOKIE),
        user.lang if user else None,
        request.headers.get("accept-language"),
        ctx.settings.default_lang,
    )
    if query in SUPPORTED_LANGS and user and user.lang != query and not ctx.settings.auth_disabled:
        with ctx.db.session() as s:
            u = s.get(User, user.id)
            if u:
                u.lang = query
        user.lang = query
    return lang


# -------------------------------------------------------------------- flash
def flash(request: Request, level: str, key: str, **params: Any) -> None:
    request.session.setdefault("_flashes", []).append({"level": level, "key": key, "params": params})
    request.session["_flashes"] = request.session["_flashes"]  # marque la session comme modifiée


def pop_flashes(request: Request) -> list[dict]:
    return request.session.pop("_flashes", []) if "session" in request.scope else []


# -------------------------------------------------------------------- rendu
def render(request: Request, template: str, user: CurrentUser | None, status_code: int = 200, **context: Any):
    ctx = get_ctx(request)
    lang = current_lang(request, ctx, user)
    t = ctx.i18n.translator(lang)
    base_query = [(k, v) for k, v in request.query_params.multi_items() if k != "lang"]

    def lang_url(code: str) -> str:
        return f"{request.url.path}?{urlencode(base_query + [('lang', code)])}"

    return ctx.templates.TemplateResponse(
        request,
        template,
        {
            "user": user,
            "lang": lang,
            "langs": SUPPORTED_LANGS,
            "t": t,
            "flashes": pop_flashes(request),
            "settings": ctx.settings,
            "path": request.url.path,
            "lang_url": lang_url,
            **context,
        },
        status_code=status_code,
    )
