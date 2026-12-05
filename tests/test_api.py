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
    for path in ("/", "/logs", "/logs?status=MANUEL", "/manual", "/mailboxes"):
        r = local_client.get(path)
        assert r.status_code == 200, path
    csv = local_client.get("/logs.csv?lang=en")
    assert csv.status_code == 200 and "Filed" in csv.text


def test_manual_move(local_client):
    run_id = local_client.post("/api/run").json()["run_id"]
    _wait(local_client, run_id)
    root = local_client.app.state.ctx.settings.chantiers_root
    r = local_client.post("/manual/move", data={"filename": "scan0012.pdf", "chantier": "HOTEL MERCURE_ME",
                                                "doctype": "BL"}, follow_redirects=False)
    assert r.status_code == 303
    assert (root / "HOTEL MERCURE_ME/080_COMMANDES/BL/scan0012.pdf").exists()
    assert not (root / "_A_VERIFIER_MANUEL/scan0012.pdf").exists()
    # Tentative de traversée de répertoire refusée.
    r = local_client.post("/manual/move", data={"filename": "../HOTEL MERCURE_ME", "chantier": "HOTEL MERCURE_ME",
                                                "doctype": "BL"}, follow_redirects=True)
    assert "introuvable" in r.text or "not found" in r.text or "Không tìm thấy" in r.text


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
