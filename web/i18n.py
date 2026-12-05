"""Traductions FR / VI / EN (fichiers locales/*.json à clés plates)."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from config import SUPPORTED_LANGS

log = logging.getLogger(__name__)

LANG_COOKIE = "lang"


class I18n:
    def __init__(self, locales_dir: Path, default: str = "fr"):
        self.default = default
        self.catalogs: dict[str, dict[str, str]] = {}
        for lang in SUPPORTED_LANGS:
            path = locales_dir / f"{lang}.json"
            self.catalogs[lang] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def t(self, lang: str, key: str, **params: Any) -> str:
        """Traduit `key`. Un paramètre dont la valeur commence par « @ » est lui-même une clé traduite."""
        text = self.catalogs.get(lang, {}).get(key) or self.catalogs.get(self.default, {}).get(key)
        if text is None:
            log.debug("clé de traduction manquante : %s", key)
            return key
        if not params:
            return text
        resolved = {k: (self.t(lang, v[1:]) if isinstance(v, str) and v.startswith("@") else v) for k, v in params.items()}
        try:
            return text.format(**resolved)
        except (KeyError, IndexError, ValueError):
            return text

    def translator(self, lang: str):
        def _t(key: str, **params: Any) -> str:
            return self.t(lang, key, **params)
        return _t


def parse_accept_language(header: str | None) -> str | None:
    if not header:
        return None
    weighted = []
    for part in header.split(","):
        piece = part.strip().split(";")
        code = piece[0].strip().lower()[:2]
        q = 1.0
        for p in piece[1:]:
            if p.strip().startswith("q="):
                try:
                    q = float(p.strip()[2:])
                except ValueError:
                    q = 0.0
        if code in SUPPORTED_LANGS:
            weighted.append((q, code))
    return max(weighted)[1] if weighted else None


def resolve_lang(query_lang: str | None, cookie_lang: str | None, user_lang: str | None,
                 accept_language: str | None, default: str) -> str:
    for candidate in (query_lang, cookie_lang, user_lang, parse_accept_language(accept_language)):
        if candidate in SUPPORTED_LANGS:
            return candidate  # type: ignore[return-value]
    return default
