"""Source Gmail via l'API officielle (OAuth, scope gmail.modify)."""
from __future__ import annotations

import base64
import logging
from email.message import EmailMessage
from typing import Iterator

from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from classifier.models import EmailItem

from .base import MailboxAuthError, MessageUnavailable
from .parser import parse_eml

log = logging.getLogger(__name__)

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
TOKEN_URI = "https://oauth2.googleapis.com/token"


class GmailSource:
    def __init__(
        self,
        *,
        mailbox_id: int,
        email: str,
        refresh_token: str,
        client_id: str,
        client_secret: str,
        query: str,
        label_done: str,
        label_manual: str,
    ):
        self.mailbox_id = mailbox_id
        self.name = email
        self.query = query
        self.label_names = {"done": label_done, "manual": label_manual}
        creds = Credentials(
            None,
            refresh_token=refresh_token,
            token_uri=TOKEN_URI,
            client_id=client_id,
            client_secret=client_secret,
            scopes=[GMAIL_SCOPE],
        )
        self.service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self._label_ids: dict[str, str] = {}

    # ------------------------------------------------------------------ outils
    @staticmethod
    def _exec(request):
        try:
            return request.execute(num_retries=2)
        except RefreshError as exc:
            raise MailboxAuthError(str(exc)) from exc
        except HttpError as exc:
            if exc.resp is not None and exc.resp.status == 401:
                raise MailboxAuthError(str(exc)) from exc
            raise

    def _users(self):
        return self.service.users()

    def _label_id(self, key: str) -> str:
        if key in self._label_ids:
            return self._label_ids[key]
        name = self.label_names[key]
        labels = self._exec(self._users().labels().list(userId="me")).get("labels", [])
        for lab in labels:
            if lab["name"].lower() == name.lower():
                self._label_ids[key] = lab["id"]
                return lab["id"]
        created = self._exec(
            self._users().labels().create(
                userId="me",
                body={"name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"},
            )
        )
        self._label_ids[key] = created["id"]
        return created["id"]

    # --------------------------------------------------------------- MailSource
    def _list_ids(self, limit: int) -> list[str]:
        ids: list[str] = []
        token = None
        while len(ids) < limit:
            resp = self._exec(
                self._users().messages().list(
                    userId="me", q=self.query, maxResults=min(100, limit - len(ids)), pageToken=token
                )
            )
            ids.extend(m["id"] for m in resp.get("messages", []))
            token = resp.get("nextPageToken")
            if not token:
                break
        return ids[:limit]

    def get_raw(self, source_id: str) -> bytes:
        try:
            resp = self._exec(self._users().messages().get(userId="me", id=source_id, format="raw"))
        except HttpError as exc:
            if exc.resp is not None and exc.resp.status == 404:
                raise MessageUnavailable(source_id) from exc
            raise
        raw_b64 = resp["raw"]
        return base64.urlsafe_b64decode(raw_b64 + "=" * (-len(raw_b64) % 4))

    def fetch(self, limit: int) -> Iterator[EmailItem]:
        # Plus anciens d'abord : l'ordre d'arrivée compte pour détecter le premier PV.
        for msg_id in reversed(self._list_ids(limit)):
            yield parse_eml(self.get_raw(msg_id), source_id=msg_id)

    def mark_done(self, item: EmailItem, manual: bool) -> None:
        label = self._label_id("manual" if manual else "done")
        self._exec(
            self._users().messages().modify(
                userId="me", id=item.source_id, body={"addLabelIds": [label], "removeLabelIds": ["UNREAD"]}
            )
        )

    def send(self, msg: EmailMessage) -> None:
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
        self._exec(self._users().messages().send(userId="me", body={"raw": raw}))

    def pending_count(self) -> int:
        resp = self._exec(self._users().messages().list(userId="me", q=self.query, maxResults=1))
        return int(resp.get("resultSizeEstimate", 0))
