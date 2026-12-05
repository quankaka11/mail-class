"""Vérifie .env avant le démarrage (appelé par start.bat / start.sh dans le conteneur).

Écrit data/start_info.env (BASE_URL, PORT) pour que le script de démarrage ouvre la bonne adresse.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import ConfigError, Settings  # noqa: E402


def main() -> int:
    try:
        settings = Settings()
        settings.validate_runtime()
    except ConfigError as exc:
        print("\n=== Configuration invalide dans .env / Cau hinh .env chua dung / Invalid .env ===")
        print(exc)
        print("\nCorrigez le fichier .env puis relancez. / Sua file .env roi chay lai. / Fix .env and retry.\n")
        return 1
    except Exception as exc:  # valeur mal formée (ex. port non numérique)
        print(f"\n=== Erreur de lecture du .env : {exc}\n")
        return 1

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "start_info.env").write_text(
        f"BASE_URL={settings.app_base_url}\nMAIL_SOURCE={settings.mail_source}\n", encoding="utf-8"
    )
    print("Configuration OK")
    print(f"  URL               : {settings.app_base_url}")
    print(f"  Source des mails  : {settings.mail_source}")
    print(f"  Langue par defaut : {settings.default_lang}")
    print(f"  Envoi d'e-mails   : {'ACTIVE' if settings.forward_enabled else 'simule (FORWARD_ENABLED=false)'}")
    print(f"  Tri automatique   : {settings.poll_interval_min} min" if settings.poll_interval_min else
          "  Tri automatique   : desactive")
    return 0


if __name__ == "__main__":
    sys.exit(main())
