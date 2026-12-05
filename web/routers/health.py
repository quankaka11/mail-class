from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from web.deps import CurrentUser, optional_user, render

router = APIRouter()


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    return RedirectResponse("/static/favicon.svg", status_code=301)


@router.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@router.get("/privacy", include_in_schema=False)
def privacy(request: Request, user: CurrentUser | None = Depends(optional_user)):
    """Page publique (sans connexion) : exigée par Google pour publier l'application OAuth."""
    return render(request, "privacy.html", user)
