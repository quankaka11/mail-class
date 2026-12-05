"""Point d'entrée : `python main.py` (ou `uvicorn main:create_app --factory`)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from config import BASE_DIR, SUPPORTED_LANGS, ConfigError, Settings, get_settings
from db import Database
from services import stats as st
from services.oauth import configure_oauthlib
from services.documents import DocumentService
from services.runner import Runner
from services.scheduler import start_scheduler
from services.secrets import load_or_create_secrets
from web.deps import AppContext, CurrentUser, LoginRequired, PageForbidden, api_admin, render
from web.i18n import LANG_COOKIE, I18n
from web.routers import api, auth, health, pages, review

log = logging.getLogger("tri")


def _templates(i18n: I18n, settings: Settings) -> Jinja2Templates:
    templates = Jinja2Templates(directory=str(BASE_DIR / "web" / "templates"))
    tz = settings.app_timezone

    def localtime(dt, fmt: str = "%d/%m/%Y %H:%M"):
        local = st.to_local(dt, tz)
        return local.strftime(fmt) if local else ""

    def filesize(n: int) -> str:
        for unit in ("o", "Ko", "Mo", "Go"):
            if n < 1024:
                return f"{n:.0f} {unit}"
            n /= 1024
        return f"{n:.1f} To"

    templates.env.filters["localtime"] = localtime
    templates.env.filters["filesize"] = filesize
    return templates


def create_app(settings: Settings | None = None, *, start_background: bool = True) -> FastAPI:
    settings = settings or get_settings()
    settings.validate_runtime()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    configure_oauthlib(settings)

    secrets = load_or_create_secrets(settings)
    db = Database(settings.db_url)
    db.create_all()
    i18n = I18n(BASE_DIR / "locales", settings.default_lang)
    runner = Runner(settings, db, secrets)
    ctx = AppContext(settings=settings, db=db, i18n=i18n, runner=runner, secrets=secrets,
                     templates=_templates(i18n, settings), documents=DocumentService(settings, db, runner))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = start_scheduler(runner, settings.poll_interval_min) if start_background else None
        try:
            yield
        finally:
            if scheduler:
                scheduler.shutdown(wait=False)

    app = FastAPI(
        title="Tri des mails — Menuiserie Ghezzi",
        lifespan=lifespan,
        docs_url="/docs" if settings.debug else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.debug else None,
    )
    app.state.ctx = ctx
    app.state.pending_cache = st.PendingCache()

    app.add_middleware(
        SessionMiddleware,
        secret_key=secrets.session_key,
        session_cookie="tri_session",
        max_age=14 * 24 * 3600,
        same_site="lax",
        https_only=settings.is_https,
    )

    @app.middleware("http")
    async def remember_lang(request: Request, call_next):
        response = await call_next(request)
        lang = request.query_params.get("lang")
        if lang in SUPPORTED_LANGS:
            response.set_cookie(LANG_COOKIE, lang, max_age=365 * 24 * 3600, samesite="lax",
                                secure=settings.is_https)
        return response

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired):
        return RedirectResponse(f"/login?next={exc.next_path}", status_code=303)

    @app.exception_handler(PageForbidden)
    async def _forbidden(request: Request, exc: PageForbidden):
        return render(request, "error.html", None, status_code=403, code=403, message_key="error.forbidden")

    if not settings.debug:
        # Swagger réservé aux administrateurs en production.
        @app.get("/openapi.json", include_in_schema=False)
        def openapi_json(user: CurrentUser = Depends(api_admin)):
            return JSONResponse(app.openapi())

        @app.get("/docs", include_in_schema=False)
        def docs(user: CurrentUser = Depends(api_admin)) -> HTMLResponse:
            return get_swagger_ui_html(openapi_url="/openapi.json", title=app.title)

    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "web" / "static")), name="static")
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(pages.router)
    app.include_router(review.router)
    app.include_router(api.router)
    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = get_settings()
    try:
        settings.validate_runtime()
    except ConfigError as exc:
        raise SystemExit(f"\nConfiguration invalide (.env) :\n{exc}\n")
    log.info("Démarrage sur %s:%s — URL publique : %s", settings.app_host, settings.app_port, settings.app_base_url)
    # 1 seul worker : sinon le planificateur et le verrou de tri seraient dupliqués.
    uvicorn.run(
        "main:create_app",
        factory=True,
        host=settings.app_host,
        port=settings.app_port,
        workers=1,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


if __name__ == "__main__":
    main()
