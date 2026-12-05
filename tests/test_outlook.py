"""Source Outlook (Microsoft Graph) avec un faux serveur HTTP, et règles d'accès Microsoft."""
from __future__ import annotations

import base64
from email import message_from_bytes

import pytest
from sqlalchemy import select

from db import Database, Mailbox
from mailsrc.base import MailboxAuthError
from mailsrc.outlook_source import OutlookSource, forget_cached_token
from scripts.sample_data import sample_emails
from services.oauth_ms import has_mail_scope, identity_from_claims
from web.deps import CurrentUser
from web.routers.auth import can_connect
from web.routers.pages import can_manage


class FakeResp:
    def __init__(self, status=200, json_data=None, content=b"", headers=None):
        self.status_code = status
        self._json = json_data
        self.content = content
        self.text = str(json_data or content[:50])
        self.headers = headers or {}

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class FakeGraph:
    """Simule /me/mailFolders/inbox/messages, $value, PATCH, sendMail."""

    def __init__(self, messages: dict[str, bytes]):
        self.messages = messages
        self.calls: list[tuple[str, str, dict]] = []
        self.categories: dict[str, list[str]] = {k: ["Rouge"] for k in messages}
        self.read: set[str] = set()
        self.sent: list[bytes] = []
        self.fail_401_once = False

    def request(self, method, url, headers=None, timeout=None, **kw):
        self.calls.append((method, url, kw))
        if self.fail_401_once:
            self.fail_401_once = False
            return FakeResp(401, {"error": "expired"})
        path = url.split("graph.microsoft.com/v1.0", 1)[-1]
        if method == "GET" and path.startswith("/me/mailFolders/inbox/messages"):
            ids = [k for k in self.messages if k not in self.read]
            if "skip=" not in path:
                return FakeResp(json_data={"value": [{"id": i} for i in ids[:2]],
                                           "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages?skip=2"})
            return FakeResp(json_data={"value": [{"id": i} for i in ids[2:]]})
        if method == "GET" and path.endswith("/$value"):
            msg_id = path.split("/")[3]
            if msg_id not in self.messages:
                return FakeResp(404, {"error": {"code": "ErrorItemNotFound"}})
            return FakeResp(content=self.messages[msg_id])
        if method == "GET" and "$select=categories" in path:
            return FakeResp(json_data={"categories": self.categories[path.split("/")[3].split("?")[0]]})
        if method == "PATCH":
            msg_id = path.split("/")[3]
            body = kw["json"]
            self.categories[msg_id] = body["categories"]
            if body.get("isRead"):
                self.read.add(msg_id)
            return FakeResp(json_data={})
        if method == "POST" and path == "/me/sendMail":
            self.sent.append(base64.b64decode(kw["data"]))
            return FakeResp(202)
        if method == "GET" and path.startswith("/me/mailFolders/inbox?"):
            return FakeResp(json_data={"unreadItemCount": len(self.messages) - len(self.read)})
        return FakeResp(404, {"error": path})


class FakeMsal:
    def __init__(self, error: str | None = None):
        self.error = error
        self.n = 0

    def acquire_token_by_refresh_token(self, rt, scopes):
        self.n += 1
        if self.error:
            return {"error": self.error, "error_description": "AADSTS70000 revoked"}
        return {"access_token": f"at{self.n}", "refresh_token": f"rt{self.n}", "expires_in": 3600}


@pytest.fixture
def graph():
    raws = dict(sample_emails()[:3])
    return FakeGraph({f"id{i}": raw for i, raw in enumerate(raws.values())})


def _source(graph, msal=None, rotated=None, box_id=1):
    forget_cached_token(box_id)
    return OutlookSource(mailbox_id=box_id, email="d.nguyen@ghezzimenuiserie.fr", refresh_token="rt0",
                         msal_app=msal or FakeMsal(), on_token_rotated=rotated, session=graph)


def test_fetch_paginates_and_parses_mime(graph):
    items = list(_source(graph).fetch(limit=10))
    assert [i.source_id for i in items] == ["id0", "id1", "id2"]
    assert items[0].subject.startswith("PV de chantier")
    assert items[0].attachments[0].filename == "PV 12 HOTEL MERCURE.pdf"


def test_get_raw_and_deleted_message(graph):
    from mailsrc.base import MessageUnavailable

    src = _source(graph)
    assert src.get_raw("id0").startswith(b"From:") or b"Subject:" in src.get_raw("id0")
    with pytest.raises(MessageUnavailable):
        src.get_raw("deleted-id")


def test_mark_done_adds_category_and_marks_read(graph):
    src = _source(graph)
    item = next(src.fetch(limit=1))
    src.mark_done(item, manual=True)
    assert graph.categories["id0"] == ["Rouge", "A_VERIFIER"]
    assert "id0" in graph.read
    assert src.pending_count() == 2


def test_send_posts_base64_mime(graph):
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["To"] = "k.tondeur@ghezzimenuiserie.fr"
    msg["Subject"] = "TR: Facture"
    msg.set_content("test")
    _source(graph).send(msg)
    assert message_from_bytes(graph.sent[0])["To"] == "k.tondeur@ghezzimenuiserie.fr"


def test_refresh_token_rotation_is_saved(graph):
    saved = []
    src = _source(graph, rotated=lambda box, rt: saved.append((box, rt)))
    src.pending_count()
    src.pending_count()  # jeton d'accès en cache : pas de nouveau rafraîchissement
    assert saved == [(1, "rt1")]


def test_401_triggers_one_refresh(graph):
    msal = FakeMsal()
    src = _source(graph, msal=msal)
    src.pending_count()
    graph.fail_401_once = True
    assert src.pending_count() == 3
    assert msal.n == 2


def test_revoked_token_raises_auth_error(graph):
    with pytest.raises(MailboxAuthError):
        _source(graph, msal=FakeMsal(error="invalid_grant"), box_id=99).pending_count()


def test_identity_uses_upn_and_checks_tenant(make_settings):
    s = make_settings(ms_allowed_tenant_ids="tenant-ghezzi")
    claims = {"preferred_username": "D.Nguyen@GhezziMenuiserie.fr", "email": "boss@ghezzimenuiserie.fr",
              "name": "Nguyen Dinh Duc", "tid": "tenant-ghezzi"}
    assert identity_from_claims(claims, s) == ("d.nguyen@ghezzimenuiserie.fr", "Nguyen Dinh Duc", "tenant-ghezzi")
    with pytest.raises(PermissionError):
        identity_from_claims({**claims, "tid": "tenant-pirate"}, s)
    with pytest.raises(PermissionError):
        identity_from_claims({"tid": "tenant-ghezzi", "name": "x"}, s)


def test_has_mail_scope():
    assert has_mail_scope(["https://graph.microsoft.com/Mail.ReadWrite", "openid"])
    assert has_mail_scope(["Mail.ReadWrite"])
    assert not has_mail_scope(["User.Read", "openid"])


def test_self_service_rules():
    alice = CurrentUser(2, "alice@ghezzimenuiserie.fr", "Alice", False, None)
    admin = CurrentUser(1, "admin@ghezzimenuiserie.fr", "Admin", True, None)
    assert can_connect(alice, "Alice@GhezziMenuiserie.fr")
    assert not can_connect(alice, "accueil@ghezzimenuiserie.fr")
    assert can_connect(admin, "accueil@ghezzimenuiserie.fr")
    mine = Mailbox(email="alice@ghezzimenuiserie.fr", user_id=2)
    other = Mailbox(email="bob@ghezzimenuiserie.fr", user_id=3)
    assert can_manage(alice, mine) and not can_manage(alice, other) and can_manage(admin, other)


def test_existing_database_gets_provider_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE mailboxes (id INTEGER PRIMARY KEY, email VARCHAR(320) UNIQUE, user_id INTEGER, "
                "enc_refresh_token TEXT, active BOOLEAN, status VARCHAR(20), status_detail TEXT, last_sync DATETIME)")
    con.execute("INSERT INTO mailboxes (email, enc_refresh_token, active, status, status_detail) "
                "VALUES ('old@gmail.com', 'x', 1, 'ok', '')")
    con.commit()
    con.close()
    db = Database(f"sqlite:///{path.as_posix()}")
    db.create_all()
    with db.session() as s:
        mb = s.scalar(select(Mailbox))
        assert mb.provider == "gmail"
