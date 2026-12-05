"""Microsoft (Entra ID) : connexion utilisateur et autorisation de la boîte Outlook (Microsoft Graph).

Comme pour Google, deux flux séparés :
- connexion au tableau de bord : User.Read seulement (aucun accès au courrier) ;
- « Connecter ma boîte Outlook » : Mail.ReadWrite + Mail.Send + offline_access (jeton durable).

Le mot de passe de l'utilisateur ne transite jamais par l'application : il le saisit sur la page Microsoft.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import msal
import requests

from config import Settings

log = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN_SCOPES = ["User.Read"]
MAIL_SCOPES = [
    "https://graph.microsoft.com/Mail.ReadWrite",
    "https://graph.microsoft.com/Mail.Send",
    "https://graph.microsoft.com/User.Read",
]
CALLBACK_PATH = "/auth/microsoft/callback"


@dataclass
class MsResult:
    email: str
    name: str
    tenant_id: str
    refresh_token: str | None
    scopes: list[str]


def authority(settings: Settings) -> str:
    return f"https://login.microsoftonline.com/{settings.ms_tenant or 'organizations'}"


def build_app(settings: Settings) -> msal.ConfidentialClientApplication:
    return msal.ConfidentialClientApplication(
        settings.ms_client_id,
        client_credential=settings.ms_client_secret,
        authority=authority(settings),
    )


def authorization_url(settings: Settings, mode: str) -> tuple[str, dict]:
    """Retourne (url Microsoft, données à garder en session)."""
    scopes = MAIL_SCOPES if mode == "connect" else LOGIN_SCOPES
    flow = build_app(settings).initiate_auth_code_flow(
        scopes,
        redirect_uri=settings.app_base_url + CALLBACK_PATH,
        prompt="select_account",
    )
    url = flow.pop("auth_uri")  # inutile pour l'échange du code : on allège le cookie de session
    return url, {"mode": mode, "flow": flow}


def identity_from_claims(claims: dict, settings: Settings) -> tuple[str, str, str]:
    """(email, nom, tenant) à partir de l'id_token, avec contrôle du tenant.

    On utilise preferred_username (UPN) et non la claim « email » : l'UPN d'un compte pro doit
    appartenir à un domaine vérifié du tenant, alors que « email » peut être saisi librement
    par l'administrateur d'un autre tenant (attaque dite « nOAuth »).
    """
    email = str(claims.get("preferred_username") or "").strip().lower()
    tenant = str(claims.get("tid") or "")
    if "@" not in email:
        raise PermissionError("le compte Microsoft ne fournit pas d'adresse e-mail")
    allowed = settings.ms_allowed_tenant_ids_list
    if allowed and tenant.lower() not in allowed:
        raise PermissionError(f"tenant Microsoft non autorisé ({tenant})")
    return email, str(claims.get("name") or ""), tenant


def _mailbox_address(access_token: str) -> str | None:
    """Adresse SMTP principale de la boîte (peut différer de l'UPN)."""
    try:
        r = requests.get(f"{GRAPH}/me?$select=mail,userPrincipalName",
                         headers={"Authorization": f"Bearer {access_token}"}, timeout=20)
        r.raise_for_status()
        data = r.json()
        return (data.get("mail") or data.get("userPrincipalName") or "").lower() or None
    except requests.RequestException as exc:
        log.warning("Graph /me inaccessible : %s", exc)
        return None


def exchange_code(settings: Settings, pending: dict, query: dict[str, str]) -> MsResult:
    result = build_app(settings).acquire_token_by_auth_code_flow(pending["flow"], query)
    if "error" in result:
        raise RuntimeError(result.get("error_description") or result["error"])
    email, name, tenant = identity_from_claims(result.get("id_token_claims") or {}, settings)
    scopes = str(result.get("scope", "")).split()
    if pending.get("mode") == "connect" and result.get("access_token"):
        email = _mailbox_address(result["access_token"]) or email
    return MsResult(email=email, name=name, tenant_id=tenant,
                    refresh_token=result.get("refresh_token"), scopes=scopes)


def has_mail_scope(scopes: list[str]) -> bool:
    granted = {s.lower().rsplit("/", 1)[-1] for s in scopes}
    return "mail.readwrite" in granted
