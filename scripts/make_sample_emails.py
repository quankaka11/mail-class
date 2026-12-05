"""Écrit des mails .eml de démonstration (pièges de rule.md) pour MAIL_SOURCE=local.

    python scripts/make_sample_emails.py            # dans LOCAL_INBOX_DIR (.env) ou ./sample_inbox
    python scripts/make_sample_emails.py --out D:/inbox --clean
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Settings  # noqa: E402
from scripts.sample_data import sample_emails  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help="dossier de destination")
    parser.add_argument("--clean", action="store_true", help="vider le dossier avant")
    args = parser.parse_args()

    out: Path = args.out or Settings().local_inbox_dir
    if args.clean and out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    emails = sample_emails()
    for name, raw in emails:
        (out / name).write_bytes(raw)
    print(f"{len(emails)} mails de démonstration écrits dans {out}")


if __name__ == "__main__":
    main()
