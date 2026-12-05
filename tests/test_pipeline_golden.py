"""Jeu de référence (golden set) : les pièges de docs/rule.md, de bout en bout.

Tri → documents « à valider » (rien n'est écrit sur le serveur) → validation → ZIP.
"""
from __future__ import annotations

import io
import zipfile
from email import message_from_bytes
from pathlib import Path

import pytest
from sqlalchemy import select

from classifier.fsutil import PATH_BUDGET
from classifier.models import DocType
from classifier.router import dest_for
from db import Database, Document, ProcessedMessage
from mailsrc.local_source import LocalSource
from scripts.sample_data import sample_emails
from services.documents import DocumentService
from services.pipeline import Pipeline
from services.runner import Runner
from services.secrets import load_or_create_secrets


@pytest.fixture
def env(make_settings, tmp_path):
    def _env(**overrides):
        settings = make_settings(**overrides)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.local_inbox_dir.mkdir(parents=True, exist_ok=True)
        for name, raw in sample_emails():
            (settings.local_inbox_dir / name).write_bytes(raw)
        db = Database(settings.db_url)
        db.create_all()
        stats = Pipeline(settings, db).run(None, [LocalSource(settings.local_inbox_dir)])
        service = DocumentService(settings, db, Runner(settings, db, load_or_create_secrets(settings)))
        with db.session() as s:
            docs = {d.filename: d for d in s.scalars(select(Document).order_by(Document.id))}
        return settings, db, stats, docs, service
    return _env


def proposed(doc: Document) -> str | None:
    if doc.status == "MANUEL":
        return None
    return dest_for(doc.chantier or "", DocType(doc.doctype))


def test_counts_and_nothing_written_on_server(env, tmp_path):
    settings, _, stats, docs, _ = env()
    assert stats["messages"] == 15 and stats["ERROR"] == 0
    assert (stats["OK"], stats["MANUEL"], stats["COMPTA"], stats["IGNORED"]) == (12, 2, 2, 3)
    assert len(docs) == 16
    assert all(d.review == "pending" for d in docs.values())
    # Aucun fichier de document hors de la boîte de test et de la base.
    written = [p for p in tmp_path.rglob("*") if p.is_file()
               and settings.local_inbox_dir not in p.parents and settings.data_dir not in p.parents
               and p.name != "chantiers.yaml"]
    assert written == []


def test_pv_with_csps_content_stays_pv_and_first_pv_flag(env):
    _, _, _, docs, _ = env()
    first, second = docs["PV 12 HOTEL MERCURE.pdf"], docs["CR 13 Hotel Mercure.pdf"]
    assert proposed(first) == "HOTEL MERCURE_ME/060_CORRESPONDANCES/PV"
    assert "PREMIER_PV" in first.flag_list
    assert proposed(second) == "HOTEL MERCURE_ME/060_CORRESPONDANCES/PV"
    assert "PREMIER_PV" not in second.flag_list


def test_traps_from_rule_md(env):
    _, _, _, docs, _ = env()
    assert proposed(docs["PLANNING EXE.pdf"]) == "EGERIE BEZIERS_MI/060_CORRESPONDANCES"
    assert proposed(docs["ZAC DU JAS DE BEAUMONT - LOT A - Livret opération.pdf"]) == "JAS DE BEAUMONT_MI/060_CORRESPONDANCES"
    assert proposed(docs["PPSPS lot04.pdf"]) == "HOTEL MERCURE_ME/040_PPSPS_DOE_VIC"
    assert proposed(docs["BL 4521 Croix d'Argent.pdf"]) == "CROIX D ARGENT_MI/080_COMMANDES/BL"
    assert proposed(docs["CR reunion 45.pdf"]) == "ECOLE PASTEUR_MI/060_CORRESPONDANCES/PV"
    assert docs["CR reunion 45.pdf"].reason_params["phase"] == "@phase.content"
    assert proposed(docs["Recherche de fuite - Caserne Massena.pdf"]) == "CASERNE MASSENA_ME/060_CORRESPONDANCES/SAV"
    assert proposed(docs["Devis TS 04 Terrasses du Lez MI.pdf"]) == "LES TERRASSES DU LEZ_MI/060_CORRESPONDANCES/DEVIS"


def test_internal_mail_only_eml_and_junk_ignored(env):
    _, _, _, docs, _ = env()
    assert "Plans MI indice B.pdf" not in docs and "logo.png" not in docs
    internal = [d for d in docs.values() if d.reason_code == "internal_eml"]
    assert len(internal) == 1 and internal[0].kind == "eml"
    assert proposed(internal[0]) == "CLOS DES SAGNES_ME/060_CORRESPONDANCES"


def test_compta_and_manual(env):
    _, _, _, docs, _ = env()
    assert docs["Facture F2026-118.pdf"].status == "COMPTA"
    assert docs["Situation n3 Croix Argent.xlsx"].doctype == DocType.COMPTA_CLIENT.value
    assert docs["scan0012.pdf"].status == "MANUEL"
    tie = docs["Devis TS 03 Terrasses du Lez.pdf"]
    assert tie.status == "MANUEL" and tie.reason_code == "chantier_tie"


def test_approve_then_zip_rebuilds_files_from_mailbox(env):
    settings, db, _, docs, service = env()
    chosen = [docs[n] for n in ("PV 12 HOTEL MERCURE.pdf", "BL 4521 Croix d'Argent.pdf", "CR reunion 45.pdf")]
    out = service.approve(chosen, {}, "alice@ghezzimenuiserie.fr")
    assert out.done == 3 and not out.errors
    tmp, out = service.build_zip(service.owned([d.id for d in chosen], None))
    with zipfile.ZipFile(io.BytesIO(tmp.read())) as zf:
        names = sorted(zf.namelist())
        assert names == sorted([
            "CROIX D ARGENT_MI/080_COMMANDES/BL/BL 4521 Croix d'Argent.pdf",
            "ECOLE PASTEUR_MI/060_CORRESPONDANCES/PV/CR reunion 45.pdf",
            "HOTEL MERCURE_ME/060_CORRESPONDANCES/PV/PV 12 HOTEL MERCURE.pdf",
        ])
        assert zf.read(names[2]).startswith(b"%PDF")
    with db.session() as s:
        assert all(s.get(Document, d.id).downloaded_at for d in chosen)


def test_manual_document_needs_a_chantier(env):
    _, _, _, docs, service = env()
    scan = docs["scan0012.pdf"]
    out = service.approve([scan], {}, "alice@x")
    assert out.done == 0 and out.errors == [("scan0012.pdf", "chantier_required")]
    out = service.approve([scan], {scan.id: ("HOTEL MERCURE_ME", "BL")}, "alice@x")
    assert out.done == 1
    approved = service.owned([scan.id], None)[0]
    assert (approved.final_chantier, approved.final_doctype) == ("HOTEL MERCURE_ME", "BL")
    assert dest_for(approved.final_chantier, DocType(approved.final_doctype)) == "HOTEL MERCURE_ME/080_COMMANDES/BL"


def test_unknown_chantier_name_refused(env):
    _, _, _, docs, service = env()
    doc = docs["PV 12 HOTEL MERCURE.pdf"]
    out = service.approve([doc], {doc.id: ("CHANTIER INVENTE", "PV")}, "alice@x")
    assert out.errors == [("PV 12 HOTEL MERCURE.pdf", "chantier_required")]


def test_compta_forward_only_after_approval(env):
    settings, _, _, docs, service = env(forward_enabled=True)
    outbox = settings.local_inbox_dir / "_outbox"
    assert not outbox.exists()  # rien n'est envoyé pendant le tri
    out = service.approve([docs["Facture F2026-118.pdf"], docs["Situation n3 Croix Argent.xlsx"]], {}, "alice@x")
    assert out.done == 2
    sent = [message_from_bytes(p.read_bytes()) for p in outbox.glob("*.eml")]
    assert sorted(m["To"] for m in sent) == sorted([settings.compta_fournisseur_email, settings.compta_client_email])
    facture = service.owned([docs["Facture F2026-118.pdf"].id], None)[0]
    assert facture.forwarded == "sent" and "FORWARD_SENT" in facture.flag_list


def test_compta_forward_dry_run_by_default(env):
    settings, _, _, docs, service = env()
    service.approve([docs["Facture F2026-118.pdf"]], {}, "alice@x")
    facture = service.owned([docs["Facture F2026-118.pdf"].id], None)[0]
    assert facture.forwarded == "dry_run" and "FORWARD_DRY_RUN" in facture.flag_list
    assert not (settings.local_inbox_dir / "_outbox").exists()


def test_reject_and_reset(env):
    _, _, _, docs, service = env()
    doc = docs["PLANNING EXE.pdf"]
    assert service.set_review([doc], "rejected", "alice@x") == 1
    assert service.owned([doc.id], None)[0].review == "rejected"
    assert service.set_review(service.owned([doc.id], None), "pending", "alice@x") == 1
    assert service.owned([doc.id], None)[0].review == "pending"


def test_deleted_mail_is_reported_in_zip(env):
    settings, _, _, docs, service = env()
    doc = docs["PLANNING EXE.pdf"]
    service.approve([doc], {}, "alice@x")
    for p in settings.local_inbox_dir.rglob("03_planning_egerie.eml"):
        p.unlink()
    tmp, out = service.build_zip(service.owned([doc.id], None))
    assert out.done == 0 and out.errors == [("PLANNING EXE.pdf", "message_unavailable")]
    with zipfile.ZipFile(io.BytesIO(tmp.read())) as zf:
        assert zf.namelist() == ["_NON_INCLUS.txt"]


def test_long_name_shortened_in_zip(env):
    settings, _, _, docs, service = env()
    doc = next(d for name, d in docs.items() if name.startswith("PV n°7"))
    service.approve([doc], {}, "alice@x")
    tmp, _ = service.build_zip(service.owned([doc.id], None))
    with zipfile.ZipFile(io.BytesIO(tmp.read())) as zf:
        [name] = zf.namelist()
    assert name.startswith("COLLEGE JEAN MOULIN_MI/060_CORRESPONDANCES/PV/") and name.endswith(".pdf")
    assert settings.host_path_prefix_len + len(name) <= PATH_BUDGET


def test_mails_marked_and_not_reprocessed(env):
    settings, db, _, _, _ = env()
    inbox: Path = settings.local_inbox_dir
    assert not list(inbox.glob("*.eml"))
    assert len(list((inbox / "_traite").glob("*.eml"))) == 13
    assert len(list((inbox / "_a_verifier").glob("*.eml"))) == 2
    with db.session() as s:
        assert len(list(s.scalars(select(ProcessedMessage)))) == 15
    stats = Pipeline(settings, db).run(None, [LocalSource(inbox)])
    assert stats.get("messages", 0) == 0


def test_same_file_resent_is_not_proposed_twice(env):
    settings, db, _, _, _ = env()
    # Le même mail renvoyé (nouveau Message-ID) : la pièce identique n'est pas reproposée.
    raw = dict(sample_emails())["01_premier_pv_mercure.eml"].replace(b"Message-ID: <", b"Message-ID: <resend-")
    (settings.local_inbox_dir / "99_resend.eml").write_bytes(raw)
    stats = Pipeline(settings, db).run(None, [LocalSource(settings.local_inbox_dir)])
    assert stats["duplicates"] == 1
    with db.session() as s:
        assert len(list(s.scalars(select(Document).where(Document.filename == "PV 12 HOTEL MERCURE.pdf")))) == 1
