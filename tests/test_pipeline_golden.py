"""Jeu de référence (golden set) : les pièges de docs/rule.md, de bout en bout."""
from __future__ import annotations

from email import message_from_bytes
from pathlib import Path

import pytest
from sqlalchemy import select

from classifier.fsutil import PATH_BUDGET
from db import Database, Event, ProcessedMessage
from mailsrc.local_source import LocalSource
from scripts.sample_data import sample_emails
from services.pipeline import Pipeline


@pytest.fixture
def run(make_settings):
    def _run(**overrides):
        settings = make_settings(**overrides)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.local_inbox_dir.mkdir(parents=True, exist_ok=True)
        for name, raw in sample_emails():
            (settings.local_inbox_dir / name).write_bytes(raw)
        db = Database(settings.db_url)
        db.create_all()
        stats = Pipeline(settings, db).run(None, [LocalSource(settings.local_inbox_dir)])
        with db.session() as s:
            events = list(s.scalars(select(Event).order_by(Event.id)))
        by_file = {e.filename: e for e in events if e.filename}
        return settings, db, stats, events, by_file
    return _run


def test_counts(run):
    _, _, stats, _, _ = run()
    assert stats["messages"] == 15
    assert stats["ERROR"] == 0
    assert (stats["OK"], stats["MANUEL"], stats["COMPTA"], stats["IGNORED"]) == (12, 2, 2, 3)


def test_pv_with_csps_content_stays_pv_and_first_pv_flag(run):
    _, _, _, _, ev = run()
    first = ev["PV 12 HOTEL MERCURE.pdf"]
    assert first.dest_path == "HOTEL MERCURE_ME/060_CORRESPONDANCES/PV/PV 12 HOTEL MERCURE.pdf"
    assert "PREMIER_PV" in first.flag_list
    second = ev["CR 13 Hotel Mercure.pdf"]
    assert second.dest_path.startswith("HOTEL MERCURE_ME/060_CORRESPONDANCES/PV/")
    assert "PREMIER_PV" not in second.flag_list


def test_planning_stays_in_correspondance(run):
    _, _, _, _, ev = run()
    assert ev["PLANNING EXE.pdf"].dest_path == "EGERIE BEZIERS_MI/060_CORRESPONDANCES/PLANNING EXE.pdf"


def test_livret_goes_to_its_chantier_not_rh(run):
    _, _, _, _, ev = run()
    e = ev["ZAC DU JAS DE BEAUMONT - LOT A - Livret opération.pdf"]
    assert e.dest_path.startswith("JAS DE BEAUMONT_MI/060_CORRESPONDANCES/")


def test_alias_and_security_folder(run):
    _, _, _, _, ev = run()
    assert ev["PPSPS lot04.pdf"].dest_path == "HOTEL MERCURE_ME/040_PPSPS_DOE_VIC/PPSPS lot04.pdf"


def test_internal_mail_only_eml(run):
    settings, _, _, events, ev = run()
    internal = [e for e in events if e.sender.endswith("<j.martin@ghezzimenuiserie.fr>")]
    assert len(internal) == 1 and internal[0].reason_code == "internal_eml"
    assert internal[0].dest_path.startswith("CLOS DES SAGNES_ME/060_CORRESPONDANCES/")
    assert internal[0].dest_path.endswith(".eml")
    assert "Plans MI indice B.pdf" not in ev
    assert not list(settings.chantiers_root.rglob("Plans MI indice B.pdf"))


def test_junk_ignored_and_not_written(run):
    settings, _, _, events, _ = run()
    assert sum(1 for e in events if e.status == "IGNORED") == 3
    assert not list(settings.chantiers_root.rglob("*.png"))


def test_compta_forward_dry_run(run):
    settings, _, _, _, ev = run()
    facture = ev["Facture F2026-118.pdf"]
    assert facture.status == "COMPTA"
    assert facture.dest_path == "_TRANSFERTS_COMPTA/FOURNISSEURS/Facture F2026-118.pdf"
    assert "FORWARD_DRY_RUN" in facture.flag_list
    assert not (settings.local_inbox_dir / "_outbox").exists()


def test_compta_forward_enabled_sends_to_right_recipient(run):
    settings, _, _, _, ev = run(forward_enabled=True)
    assert "FORWARD_SENT" in ev["Facture F2026-118.pdf"].flag_list
    sent = [message_from_bytes(p.read_bytes()) for p in (settings.local_inbox_dir / "_outbox").glob("*.eml")]
    recipients = sorted(m["To"] for m in sent)
    assert recipients == sorted([settings.compta_fournisseur_email, settings.compta_client_email])


def test_zip_is_extracted(run):
    _, _, _, _, ev = run()
    assert ev["BL 4521 Croix d'Argent.pdf"].dest_path.startswith("CROIX D ARGENT_MI/080_COMMANDES/BL/")
    situation = ev["Situation n3 Croix Argent.xlsx"]
    assert situation.status == "COMPTA" and situation.dest_path.startswith("_TRANSFERTS_COMPTA/CLIENTS/")


def test_unknown_and_tie_go_manual(run):
    _, _, _, _, ev = run()
    assert ev["scan0012.pdf"].status == "MANUEL"
    assert ev["scan0012.pdf"].dest_path == "_A_VERIFIER_MANUEL/scan0012.pdf"
    tie = ev["Devis TS 03 Terrasses du Lez.pdf"]
    assert tie.status == "MANUEL" and tie.reason_code == "chantier_tie"
    assert ev["Devis TS 04 Terrasses du Lez MI.pdf"].dest_path.startswith("LES TERRASSES DU LEZ_MI/060_CORRESPONDANCES/DEVIS/")


def test_pv_found_by_content(run):
    _, _, _, _, ev = run()
    e = ev["CR reunion 45.pdf"]
    assert e.dest_path.startswith("ECOLE PASTEUR_MI/060_CORRESPONDANCES/PV/")
    assert e.reason_params["phase"] == "@phase.content"


def test_sav_flag(run):
    _, _, _, _, ev = run()
    e = ev["Recherche de fuite - Caserne Massena.pdf"]
    assert e.dest_path.startswith("CASERNE MASSENA_ME/060_CORRESPONDANCES/SAV/")
    assert "SAV_ALERT" in e.flag_list


def test_long_name_fits_path_budget(run):
    settings, _, _, events, _ = run()
    e = next(e for e in events if e.filename.startswith("PV n°7"))
    full = settings.chantiers_root / e.dest_path
    assert full.exists()
    assert len(str(full)) <= PATH_BUDGET + 1


def test_mail_without_attachment_archived_as_eml(run):
    _, _, _, events, _ = run()
    e = next(e for e in events if e.reason_code == "external_no_attachment")
    assert e.dest_path.startswith("DOMAINE DE LA GARRIGUE_ME/060_CORRESPONDANCES/")


def test_mails_marked_and_not_reprocessed(run):
    settings, db, _, _, _ = run()
    inbox: Path = settings.local_inbox_dir
    assert not list(inbox.glob("*.eml"))
    assert len(list((inbox / "_traite").glob("*.eml"))) == 13
    assert len(list((inbox / "_a_verifier").glob("*.eml"))) == 2
    with db.session() as s:
        assert len(list(s.scalars(select(ProcessedMessage)))) == 15
    # Deuxième passage : plus rien à traiter.
    stats = Pipeline(settings, db).run(None, [LocalSource(inbox)])
    assert stats.get("messages", 0) == 0
