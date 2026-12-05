from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from config import ConfigError
from main import create_app
from scripts.sample_data import sample_emails


def _client(settings) -> TestClient:
    return TestClient(create_app(settings, start_background=False))


@pytest.fixture
def local_client(make_settings):
    settings = make_settings()
    settings.local_inbox_dir.mkdir(parents=True, exist_ok=True)
    for name, raw in sample_emails():
        (settings.local_inbox_dir / name).write_bytes(raw)
    with _client(settings) as client:
        yield client


def _wait(client: TestClient, run_id: int) -> dict:
    for _ in range(200):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("tri trop long")


def test_healthz(local_client):
    assert local_client.get("/healthz").json() == {"status": "ok"}


def test_requires_login_when_auth_enabled(make_settings):
    settings = make_settings(auth_disabled=False, google_client_id="id", google_client_secret="secret",
                             allowed_domains="ghezzimenuiserie.fr")
    with _client(settings) as client:
        assert client.get("/api/stats").status_code == 401
        assert client.post("/api/run").status_code == 401
        r = client.get("/", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/login")
        assert client.get("/login").status_code == 200
        assert client.get("/docs").status_code == 401


def test_privacy_page_is_public(make_settings):
    settings = make_settings(auth_disabled=False, google_client_id="id", google_client_secret="secret",
                             allowed_domains="ghezzimenuiserie.fr", admin_emails="admin@ghezzimenuiserie.fr")
    with _client(settings) as client:
        for lang, title in (("fr", "Politique de confidentialité"), ("vi", "Chính sách quyền riêng tư"),
                            ("en", "Privacy policy")):
            r = client.get(f"/privacy?lang={lang}", follow_redirects=False)
            assert r.status_code == 200 and title in r.text and "Limited Use" in r.text
            assert "admin@ghezzimenuiserie.fr" in r.text
        assert 'href="/privacy"' in client.get("/login").text


def test_login_page_shows_configured_providers(make_settings):
    settings = make_settings(auth_disabled=False, ms_client_id="ms-id", ms_client_secret="ms-secret",
                             google_client_id="", google_client_secret="", allowed_domains="ghezzimenuiserie.fr")
    with _client(settings) as client:
        html = client.get("/login?lang=fr").text
        assert "Se connecter avec Microsoft" in html
        assert "Se connecter avec Google" not in html
        # Fournisseur non configuré : retour à la page de connexion avec un message.
        r = client.get("/auth/google", follow_redirects=True)
        assert "Google" in r.text and "configur" in r.text


def test_run_and_stats(local_client):
    r = local_client.post("/api/run")
    assert r.status_code == 202
    run = _wait(local_client, r.json()["run_id"])
    assert run["status"] == "done"
    assert run["stats"]["messages"] == 15
    today = local_client.get("/api/stats").json()["today"]
    assert (today["OK"], today["MANUEL"], today["COMPTA"]) == (12, 2, 2)
    events = local_client.get("/api/events?status=MANUEL").json()
    assert {e["filename"] for e in events} == {"scan0012.pdf", "Devis TS 03 Terrasses du Lez.pdf"}


def test_second_run_while_running_is_409(local_client):
    runner = local_client.app.state.ctx.runner
    assert runner._lock.acquire(blocking=False)
    try:
        r = local_client.post("/api/run")
        assert r.status_code == 409
        assert r.json()["detail"] == "run_in_progress"
    finally:
        runner._lock.release()


def test_dashboard_languages(local_client):
    assert "Lancer le tri maintenant" in local_client.get("/?lang=fr").text
    r = local_client.get("/?lang=vi")
    assert "Chạy phân loại ngay" in r.text
    assert r.cookies.get("lang") == "vi"
    # La langue est mémorisée par cookie.
    assert "Chạy phân loại ngay" in local_client.get("/").text
    assert "Run sorting now" in local_client.get("/?lang=en").text


def test_pages_render_after_run(local_client):
    run_id = local_client.post("/api/run").json()["run_id"]
    _wait(local_client, run_id)
    for path in ("/", "/logs", "/logs?status=MANUEL", "/review", "/review?tab=approved&new=1",
                 "/review?tab=rejected", "/review?status=MANUEL", "/mailboxes"):
        r = local_client.get(path)
        assert r.status_code == 200, path
    csv = local_client.get("/logs.csv?lang=en")
    assert csv.status_code == 200 and "Filed" in csv.text


def _doc_ids(client, **filters) -> dict[str, int]:
    from sqlalchemy import select

    from db import Document

    with client.app.state.ctx.db.session() as s:
        return {d.filename: d.id for d in s.scalars(select(Document).filter_by(**filters))}


def test_review_flow_over_http(local_client):
    import io
    import zipfile

    _wait(local_client, local_client.post("/api/run").json()["run_id"])
    ids = _doc_ids(local_client)
    page = local_client.get("/review?lang=fr").text
    assert "PV 12 HOTEL MERCURE.pdf" in page and "Valider la sélection" in page

    # Aperçu d'un PDF : relu depuis la boîte, affiché dans le navigateur.
    r = local_client.get(f"/documents/{ids['PV 12 HOTEL MERCURE.pdf']}/file?inline=1")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")

    # Validation : le document sans chantier est corrigé dans le formulaire.
    pv, scan = ids["PV 12 HOTEL MERCURE.pdf"], ids["scan0012.pdf"]
    r = local_client.post("/review/action", data={
        "action": "approve", "tab": "pending", "sel": [str(pv), str(scan)],
        f"chantier_{scan}": "ECOLE PASTEUR_MI", f"doctype_{scan}": "DEVIS",
    }, follow_redirects=True)
    assert "2 document(s) validé(s)" in r.text

    # Téléchargement ZIP des nouveaux documents validés.
    r = local_client.get("/review/download")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert sorted(zf.namelist()) == [
            "ECOLE PASTEUR_MI/060_CORRESPONDANCES/DEVIS/scan0012.pdf",
            "HOTEL MERCURE_ME/060_CORRESPONDANCES/PV/PV 12 HOTEL MERCURE.pdf",
        ]
    # Plus rien de nouveau à télécharger.
    r = local_client.get("/review/download", follow_redirects=True)
    assert "Aucun nouveau document" in r.text


def test_users_only_see_their_own_documents(make_settings):
    """Cloisonnement : Alice ne voit ni les documents, ni le journal, ni les fichiers de Bob."""
    from db import Document, Event, Mailbox, User
    from web.deps import CurrentUser, optional_user

    settings = make_settings(auth_disabled=False, mail_source="gmail", google_client_id="id",
                             google_client_secret="s", allowed_domains="ghezzimenuiserie.fr",
                             admin_emails="admin@ghezzimenuiserie.fr")
    app = create_app(settings, start_background=False)
    db = app.state.ctx.db
    with db.session() as s:
        for uid, email in ((1, "alice@ghezzimenuiserie.fr"), (2, "bob@ghezzimenuiserie.fr"),
                           (3, "admin@ghezzimenuiserie.fr")):
            s.add(User(id=uid, email=email, name=email))
        s.flush()
        s.add_all([Mailbox(email="alice@ghezzimenuiserie.fr", user_id=1, provider="outlook"),
                   Mailbox(email="bob@ghezzimenuiserie.fr", user_id=2, provider="gmail")])
        for owner in ("alice", "bob"):
            s.add(Document(mailbox=f"{owner}@ghezzimenuiserie.fr", source_id="x", kind="attachment",
                           filename=f"secret-{owner}.pdf", sha256=owner, status="OK", chantier="HOTEL MERCURE_ME",
                           doctype="PV", subject=f"objet-{owner}"))
            s.add(Event(mailbox=f"{owner}@ghezzimenuiserie.fr", filename=f"secret-{owner}.pdf", status="OK",
                        reason_code="ok_default", subject=f"objet-{owner}"))
    current = {"user": CurrentUser(1, "alice@ghezzimenuiserie.fr", "Alice", False, None)}
    app.dependency_overrides[optional_user] = lambda: current["user"]
    with TestClient(app) as client:
        review, logs, home = client.get("/review").text, client.get("/logs").text, client.get("/").text
        assert "secret-alice.pdf" in review and "secret-bob.pdf" not in review
        assert "objet-alice" in logs and "objet-bob" not in logs
        assert "secret-bob.pdf" not in home
        bob_doc = _doc_ids(client)["secret-bob.pdf"]
        assert client.get(f"/documents/{bob_doc}/file").status_code == 404
        r = client.post("/review/action", data={"action": "reject", "tab": "pending", "sel": str(bob_doc)},
                        follow_redirects=True)
        assert _doc_ids(client, review="pending").get("secret-bob.pdf") == bob_doc  # inchangé
        assert client.get("/api/events").json()[0]["filename"] == "secret-alice.pdf"
        # L'administrateur ne voit pas non plus les fichiers des autres, seulement des totaux.
        current["user"] = CurrentUser(3, "admin@ghezzimenuiserie.fr", "Admin", True, None)
        review, home = client.get("/review").text, client.get("/?lang=fr").text
        assert "secret-alice.pdf" not in review and "secret-bob.pdf" not in review
        assert "secret-" not in home and "Ensemble des utilisateurs" in home


def test_config_refuses_auth_disabled_with_ngrok(make_settings):
    with pytest.raises(ConfigError):
        make_settings(compose_profiles="ngrok", app_base_url="https://x.ngrok-free.app").validate_runtime()


def test_config_ngrok_domain_must_match_base_url(make_settings):
    base = dict(auth_disabled=False, google_client_id="id", google_client_secret="s",
                allowed_domains="ghezzimenuiserie.fr", compose_profiles="ngrok")
    with pytest.raises(ConfigError, match="NGROK_DOMAIN"):
        make_settings(**base, app_base_url="https://abc.ngrok-free.dev", ngrok_domain="").validate_runtime()
    with pytest.raises(ConfigError, match="ne correspond pas"):
        make_settings(**base, app_base_url="https://ghezzi-tri.ngrok-free.app",
                      ngrok_domain="abc.ngrok-free.dev").validate_runtime()
    make_settings(**base, app_base_url="https://abc.ngrok-free.dev",
                  ngrok_domain="https://abc.ngrok-free.dev/").validate_runtime()


def test_config_requires_allowlist(make_settings):
    with pytest.raises(ConfigError):
        make_settings(auth_disabled=False, google_client_id="id", google_client_secret="s").validate_runtime()


def test_allowlist_wildcard_opens_signup(make_settings):
    closed = make_settings(allowed_domains="ghezzimenuiserie.fr", allowed_emails="", admin_emails="")
    assert closed.is_email_allowed("a.b@ghezzimenuiserie.fr")
    assert not closed.is_email_allowed("someone@gmail.com")
    opened = make_settings(auth_disabled=False, google_client_id="id", google_client_secret="s",
                           allowed_domains="*", allowed_emails="", admin_emails="")
    opened.validate_runtime()
    assert opened.is_email_allowed("someone@gmail.com")
    assert not opened.is_email_allowed("")
    assert not opened.is_admin("someone@gmail.com")
