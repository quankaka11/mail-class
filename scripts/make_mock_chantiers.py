"""Crée une arborescence OneDrive fictive pour tester le tri.

    python scripts/make_mock_chantiers.py              # dans CHANTIERS_ROOT (.env) ou ./mock_onedrive
    python scripts/make_mock_chantiers.py --root D:/test
    python scripts/make_mock_chantiers.py --if-empty   # ne fait rien si des chantiers existent déjà
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from classifier.chantiers import ensure_structure, list_chantier_dirs  # noqa: E402
from config import Settings  # noqa: E402
from scripts.sample_data import MOCK_CHANTIERS  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, help="dossier racine des chantiers")
    parser.add_argument("--if-empty", action="store_true", help="ne rien faire si des chantiers existent déjà")
    parser.add_argument("--only-mock", action="store_true",
                        help="ne rien faire si CHANTIERS_HOST_PATH pointe vers un vrai dossier (OneDrive)")
    args = parser.parse_args()

    settings = Settings()
    host = settings.chantiers_host_path.strip()
    if args.only_mock and host and "mock_onedrive" not in host:
        print(f"Dossier reel configure ({host}) : aucun chantier fictif cree.")
        return
    root: Path = args.root or settings.chantiers_root
    existing = list_chantier_dirs(root)
    if args.if_empty and existing:
        print(f"{root} contient déjà {len(existing)} chantier(s) : rien à faire.")
        return
    ensure_structure(root, MOCK_CHANTIERS)
    print(f"{len(MOCK_CHANTIERS)} chantiers fictifs créés dans {root}")


if __name__ == "__main__":
    main()
