"""Google OAuth : connexion utilisateur (openid) et autorisation Gmail (gmail.modify).

Deux flux séparés : se connecter au tableau de bord ne donne PAS accès à sa boîte mail.
Seul le bouton « Connecter cette boîte au tri » demande le scope Gmail.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from google_auth_oauthlib.flow import Flow

from config import Settings
from mailsrc.gmail_source import GMAIL_SCOPE

LOGIN_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]
CONNECT_SCOPES = LOGIN_SCOPES + [GMAIL_SCOPE]
CALLBACK_PATH = "/auth/callback"


@dataclass
class OAuthResult:
    email: str
    name: str
    refresh_token: str | None
    scopes: list[str]


def configure_oauthlib(settings: Settings) -> None:
    # Google peut renvoyer des scopes déjà accordés en plus → on ne le traite pas comme une erreur.
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
    if settings.app_base_url.startswith("http://"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"  # localhost uniquement


def _flow(settings: Settings, scopes: list[str], state: str | None = None, code_verifier: str | None = None) -> Flow:
    redirect_uri = settings.app_base_url + CALLBACK_PATH
    config = {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri],
        }
    }
    flow = Flow.from_client_config(
        config, scopes=scopes, state=state, code_verifier=code_verifier, autogenerate_code_verifier=False
    )
    flow.redirect_uri = redirect_uri
    return flow


def authorization_url(settings: Settings, mode: str, login_hint: str | None = None) -> tuple[str, dict]:
    """Retourne (url Google, données à garder en session)."""
    scopes = CONNECT_SCOPES if mode == "connect" else LOGIN_SCOPES
    code_verifier = secrets.token_urlsafe(64)
    flow = _flow(settings, scopes, code_verifier=code_verifier)
    kwargs = {"include_granted_scopes": "true"}
    if mode == "connect":
        # offline + consent : garantit un refresh_token pour le tri en arrière-plan.
        kwargs.update(access_type="offline", prompt="consent")
        if login_hint:
            kwargs["login_hint"] = login_hint
    else:
        kwargs.update(prompt="select_account")
    url, state = flow.authorization_url(**kwargs)
    return url, {"state": state, "mode": mode, "code_verifier": code_verifier}


def exchange_code(settings: Settings, pending: dict, callback_query: str) -> OAuthResult:
    scopes = CONNECT_SCOPES if pending.get("mode") == "connect" else LOGIN_SCOPES
    flow = _flow(settings, scopes, state=pending["state"], code_verifier=pending["code_verifier"])
    flow.fetch_token(authorization_response=f"{settings.app_base_url}{CALLBACK_PATH}?{callback_query}")
    creds = flow.credentials
    # Tolérance d'horloge : une horloge locale (ou Docker/WSL) en retard de quelques secondes
    # fait échouer la vérification (« Token used too early »).
    info = id_token.verify_oauth2_token(
        creds.id_token,
        google_requests.Request(),
        settings.google_client_id,
        clock_skew_in_seconds=60,
    )
    if not info.get("email_verified", False):
        raise PermissionError("adresse e-mail Google non vérifiée")
    granted = list(creds.scopes or flow.oauth2session.token.get("scope", "").split())
    return OAuthResult(
        email=str(info["email"]).lower(),
        name=str(info.get("name", "")),
        refresh_token=creds.refresh_token,
        scopes=granted,
    )
