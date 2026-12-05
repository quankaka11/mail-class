"""Configuration chargée depuis .env (pydantic-settings).

Toutes les valeurs ont un défaut raisonnable ; `validate_runtime()` refuse de
démarrer l'application si la combinaison de paramètres est dangereuse
(ex. : exposition ngrok sans authentification).
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent

SUPPORTED_LANGS = ("fr", "vi", "en")


def _split_csv(value: str) -> list[str]:
    return [v.strip().lower() for v in value.split(",") if v.strip()]


class ConfigError(RuntimeError):
    """Configuration invalide : l'application ne doit pas démarrer."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    # --- Accès ---
    app_host: str = "0.0.0.0"
    app_port: int = 5000
    app_base_url: str = "http://localhost:5000"
    compose_profiles: str = ""
    ngrok_domain: str = ""
    default_lang: Literal["fr", "vi", "en"] = "fr"
    app_timezone: str = "Europe/Paris"
    debug: bool = False
    auth_disabled: bool = False

    # --- Google OAuth ---
    google_client_id: str = ""
    google_client_secret: str = ""
    allowed_domains: str = ""
    allowed_emails: str = ""
    admin_emails: str = ""

    # --- Secrets (vides → générés dans data/secrets.json) ---
    session_secret_key: str = ""
    token_enc_key: str = ""

    # --- Mail ---
    mail_source: Literal["gmail", "local"] = "gmail"
    local_inbox_dir: Path = BASE_DIR / "sample_inbox"
    gmail_query: str = "in:inbox is:unread -label:TRIE -label:A_VERIFIER"
    label_done: str = "TRIE"
    label_manual: str = "A_VERIFIER"
    max_messages_per_run: int = 100
    internal_domain: str = "ghezzimenuiserie.fr"
    compta_fournisseur_email: str = "k.tondeur@ghezzimenuiserie.fr"
    compta_client_email: str = "Comptaclients@ghezzimenuiserie.fr"
    forward_enabled: bool = False
    tech_alert_email: str = ""
    sav_alert_email: str = ""
    poll_interval_min: int = 10

    # --- Dossiers ---
    chantiers_root: Path | None = None
    chantiers_host_path: str = ""
    host_path_prefix_len: int = 60
    data_dir: Path = BASE_DIR / "data"
    aliases_file: Path = BASE_DIR / "rules" / "aliases.yaml"

    @model_validator(mode="after")
    def _resolve_paths(self) -> "Settings":
        # CHANTIERS_ROOT (Docker : /chantiers) > CHANTIERS_HOST_PATH (exécution locale) > mock.
        if self.chantiers_root is None:
            self.chantiers_root = Path(self.chantiers_host_path) if self.chantiers_host_path else Path("mock_onedrive")
        for name in ("chantiers_root", "local_inbox_dir", "data_dir", "aliases_file"):
            p: Path = getattr(self, name)
            if not p.is_absolute():
                setattr(self, name, (BASE_DIR / p).resolve())
        self.app_base_url = self.app_base_url.rstrip("/")
        self._load_google_credentials_file()
        return self

    def _load_google_credentials_file(self) -> None:
        """Si l'identifiant OAuth n'est pas dans .env, lit le JSON téléchargé depuis Google Cloud
        (data/credentials.json, ou credentials.json à la racine en exécution locale)."""
        if self.google_client_id and self.google_client_secret:
            return
        for path in (self.data_dir / "credentials.json", BASE_DIR / "credentials.json"):
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            client = data.get("web") or data.get("installed") or {}
            self.google_client_id = self.google_client_id or client.get("client_id", "")
            self.google_client_secret = self.google_client_secret or client.get("client_secret", "")
            if self.google_client_id and self.google_client_secret:
                return

    # --- Listes dérivées ---
    @property
    def allowed_domains_list(self) -> list[str]:
        return _split_csv(self.allowed_domains)

    @property
    def allowed_emails_list(self) -> list[str]:
        return _split_csv(self.allowed_emails)

    @property
    def admin_emails_list(self) -> list[str]:
        return _split_csv(self.admin_emails)

    @property
    def is_https(self) -> bool:
        return self.app_base_url.startswith("https://")

    @property
    def ngrok_enabled(self) -> bool:
        return "ngrok" in _split_csv(self.compose_profiles)

    @property
    def db_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'app.db').as_posix()}"

    def is_email_allowed(self, email: str) -> bool:
        email = email.strip().lower()
        if email in self.allowed_emails_list or email in self.admin_emails_list:
            return True
        domain = email.rsplit("@", 1)[-1]
        return domain in self.allowed_domains_list

    def is_admin(self, email: str) -> bool:
        return email.strip().lower() in self.admin_emails_list

    def validate_runtime(self) -> None:
        """Refuse les configurations dangereuses ou incomplètes."""
        errors: list[str] = []
        if self.auth_disabled:
            if self.ngrok_enabled or self.is_https:
                errors.append(
                    "AUTH_DISABLED=true est interdit quand l'application est exposée (ngrok/https). "
                    "Mettez AUTH_DISABLED=false ou videz COMPOSE_PROFILES."
                )
        else:
            if not self.google_client_id or not self.google_client_secret:
                errors.append("GOOGLE_CLIENT_ID et GOOGLE_CLIENT_SECRET sont obligatoires (ou AUTH_DISABLED=true en local).")
            if not (self.allowed_domains_list or self.allowed_emails_list or self.admin_emails_list):
                errors.append("Renseignez ALLOWED_DOMAINS et/ou ALLOWED_EMAILS : sinon personne ne peut se connecter.")
        if self.ngrok_enabled:
            domain = self.ngrok_domain.strip().removeprefix("https://").removeprefix("http://").strip("/")
            if not self.is_https:
                errors.append("Avec ngrok, APP_BASE_URL doit être l'URL https du domaine ngrok.")
            if not domain:
                errors.append("NGROK_DOMAIN est vide : copiez le domaine affiché sur https://dashboard.ngrok.com/domains.")
            elif urlparse(self.app_base_url).hostname != domain.lower():
                errors.append(
                    f"APP_BASE_URL ({self.app_base_url}) ne correspond pas à NGROK_DOMAIN ({domain}). "
                    f"Utilisez APP_BASE_URL=https://{domain} (et la même adresse + /auth/callback dans Google Cloud)."
                )
        if self.poll_interval_min < 0:
            errors.append("POLL_INTERVAL_MIN doit être >= 0.")
        if errors:
            raise ConfigError("\n".join(f"- {e}" for e in errors))


@lru_cache
def get_settings() -> Settings:
    return Settings()
