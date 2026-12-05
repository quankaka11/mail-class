"""Source Outlook / Microsoft 365 via Microsoft Graph (OAuth délégué).

- fetch : mails non lus de la Boîte de réception, plus anciens d'abord, au format MIME brut
  (/messages/{id}/$value) → le même parser et le même pipeline que Gmail.
- mark_done : marque comme lu + catégorie Outlook TRIE / A_VERIFIER (équivalent des libellés Gmail).
- send : envoi d'un MIME via /me/sendMail (transferts compta, alertes).

Microsoft renouvelle le refresh token à chaque rafraîchissement : le nouveau est remis à
`on_token_rotated` pour être enregistré (chiffré) en base.
"""
from __future__ import annotations

import base64
import logging
import threading
import time
from email.message import EmailMessage
from typing import Callable, Iterator

import requests

from classifier.models import EmailItem

from .base import MailboxAuthError, MessageUnavailable
from .parser import parse_eml

log = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_MAIL_SCOPES = ["https://graph.microsoft.com/Mail.ReadWrite", "https://graph.microsoft.com/Mail.Send"]
AUTH_ERRORS = {"invalid_grant", "interaction_required", "consent_required", "login_required", "invalid_client"}

# Jetons d'accès en mémoire, partagés entre le tri et le tableau de bord (évite un rafraîchissement par appel).
_TOKENS: dict[int, tuple[str, float]] = {}
_TOKENS_LOCK = threading.Lock()


class OutlookSource:
    def __init__(
        self,
        *,
        mailbox_id: int,
        email: str,
        refresh_token: str,
        msal_app,
        on_token_rotated: Callable[[int, str], None] | None = None,
        category_done: str = "TRIE",
        category_manual: str = "A_VERIFIER",
        session: requests.Session | None = None,
    ):
        self.mailbox_id = mailbox_id
        self.name = email
        self._refresh_token = refresh_token
        self._app = msal_app
        self._on_rotated = on_token_rotated
        self.categories = {"done": category_done, "manual": category_manual}
        self._http = session or requests.Session()

    # ------------------------------------------------------------------ jeton
    def _access_token(self, force: bool = False) -> str:
        with _TOKENS_LOCK:
            cached = _TOKENS.get(self.mailbox_id)
        if cached and not force and cached[1] - 120 > time.time():
            return cached[0]
        result = self._app.acquire_token_by_refresh_token(self._refresh_token, scopes=GRAPH_MAIL_SCOPES)
        if "access_token" not in result:
            err = result.get("error", "")
            msg = result.get("error_description") or err or "échec du rafraîchissement du jeton"
            if err in AUTH_ERRORS:
                raise MailboxAuthError(msg)
            raise RuntimeError(msg)
        new_rt = result.get("refresh_token")
        if new_rt and new_rt != self._refresh_token:
            self._refresh_token = new_rt
            if self._on_rotated:
                self._on_rotated(self.mailbox_id, new_rt)
        with _TOKENS_LOCK:
            _TOKENS[self.mailbox_id] = (result["access_token"], time.time() + int(result.get("expires_in", 3600)))
        return result["access_token"]

    def _request(self, method: str, url: str, *, retry_auth: bool = True, **kwargs) -> requests.Response:
        if not url.startswith("http"):
            url = GRAPH + url
        headers = {**kwargs.pop("headers", {}), "Authorization": f"Bearer {self._access_token()}"}
        for attempt in range(3):
            resp = self._http.request(method, url, headers=headers, timeout=60, **kwargs)
            if resp.status_code == 401 and retry_auth:
                headers["Authorization"] = f"Bearer {self._access_token(force=True)}"
                retry_auth = False
                continue
            if resp.status_code in (429, 503, 504) and attempt < 2:
                time.sleep(min(int(resp.headers.get("Retry-After", "5") or 5), 30))
                continue
            break
        if resp.status_code == 401:
            raise MailboxAuthError(f"Graph 401 : {resp.text[:200]}")
        if resp.status_code == 403:
            # Droits retirés ou consentement administrateur manquant : il faut reconnecter la boîte.
            raise MailboxAuthError(f"Graph 403 : {resp.text[:200]}")
        resp.raise_for_status()
        return resp

    # --------------------------------------------------------------- MailSource
    def _list_ids(self, limit: int) -> list[str]:
        # Graph impose que la propriété de tri figure aussi (en premier) dans le filtre.
        url: str | None = (
            "/me/mailFolders/inbox/messages"
            "?$filter=receivedDateTime ge 1900-01-01T00:00:00Z and isRead eq false"
            "&$orderby=receivedDateTime asc"
            f"&$select=id&$top={min(limit, 50)}"
        )
        ids: list[str] = []
        while url and len(ids) < limit:
            data = self._request("GET", url).json()
            ids.extend(m["id"] for m in data.get("value", []))
            url = data.get("@odata.nextLink")
        return ids[:limit]

    def get_raw(self, source_id: str) -> bytes:
        try:
            return self._request("GET", f"/me/messages/{source_id}/$value").content
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                raise MessageUnavailable(source_id) from exc
            raise

    def fetch(self, limit: int) -> Iterator[EmailItem]:
        for msg_id in self._list_ids(limit):
            yield parse_eml(self.get_raw(msg_id), source_id=msg_id)

    def mark_done(self, item: EmailItem, manual: bool) -> None:
        current = self._request("GET", f"/me/messages/{item.source_id}?$select=categories").json()
        categories = list(current.get("categories") or [])
        cat = self.categories["manual" if manual else "done"]
        if cat not in categories:
            categories.append(cat)
        self._request("PATCH", f"/me/messages/{item.source_id}", json={"isRead": True, "categories": categories})

    def send(self, msg: EmailMessage) -> None:
        payload = base64.b64encode(msg.as_bytes())
        self._request("POST", "/me/sendMail", data=payload, headers={"Content-Type": "text/plain"})

    def pending_count(self) -> int:
        data = self._request("GET", "/me/mailFolders/inbox?$select=unreadItemCount").json()
        return int(data.get("unreadItemCount", 0))


def forget_cached_token(mailbox_id: int) -> None:
    with _TOKENS_LOCK:
        _TOKENS.pop(mailbox_id, None)
