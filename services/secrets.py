"""Clés secrètes : depuis .env, sinon générées une fois dans data/secrets.json."""
from __future__ import annotations

import json
import os
import secrets as pysecrets
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from config import Settings


@dataclass(frozen=True)
class AppSecrets:
    session_key: str
    token_key: str

    def fernet(self) -> Fernet:
        return Fernet(self.token_key.encode())

    def encrypt(self, value: str) -> str:
        return self.fernet().encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str | None:
        try:
            return self.fernet().decrypt(value.encode()).decode()
        except (InvalidToken, ValueError):
            return None


def load_or_create_secrets(settings: Settings) -> AppSecrets:
    path: Path = settings.data_dir / "secrets.json"
    stored: dict[str, str] = {}
    if path.exists():
        stored = json.loads(path.read_text(encoding="utf-8"))

    session_key = settings.session_secret_key or stored.get("session_secret_key") or pysecrets.token_urlsafe(48)
    token_key = settings.token_enc_key or stored.get("token_enc_key") or Fernet.generate_key().decode()
    Fernet(token_key.encode())  # lève une erreur claire si TOKEN_ENC_KEY est mal formée

    wanted = {"session_secret_key": session_key, "token_enc_key": token_key}
    to_store = {k: v for k, v in wanted.items() if not getattr(settings, k)}
    if to_store and to_store != {k: stored.get(k) for k in to_store}:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**stored, **to_store}, indent=2), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return AppSecrets(session_key, token_key)
