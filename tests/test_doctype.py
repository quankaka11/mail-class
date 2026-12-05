import pytest

from classifier.doctype import classify_doctype
from classifier.models import DocType


@pytest.mark.parametrize("filename, expected", [
    ("PV 12 HOTEL MERCURE.pdf", DocType.PV),
    ("CR13.pdf", DocType.PV),
    ("Compte-rendu réunion de chantier.pdf", DocType.PV),
    ("Avenant n°2.pdf", DocType.PV),
    ("OS 4 - ordre de service.pdf", DocType.PV),
    ("PPSPS lot04.pdf", DocType.SECURITE),
    ("VIC grue.pdf", DocType.SECURITE),
    ("PLANNING EXE.pdf", DocType.PLANNING),
    ("Recherche de fuite.pdf", DocType.SAV),
    ("BL 4521.pdf", DocType.BL),
    ("ARC commande 88.pdf", DocType.BL),
    ("Facture F2026-118.pdf", DocType.COMPTA_FOURNISSEUR),
    ("Situation n3.xlsx", DocType.COMPTA_CLIENT),
    ("DGD final.pdf", DocType.COMPTA_CLIENT),
    ("Devis TS 03.pdf", DocType.DEVIS),
    ("Plans indice B.pdf", DocType.AUTRE),
])
def test_filename_patterns(filename, expected):
    assert classify_doctype(filename).doctype == expected


def test_pv_beats_security_keywords():
    # Piège n°1 : un PV qui mentionne le CSPS reste un PV.
    assert classify_doctype("PV 12 - présence CSPS.pdf").doctype == DocType.PV


def test_planning_beats_sav_keywords():
    # Piège n°3 : « intervention » dans un planning ne doit pas partir en SAV.
    assert classify_doctype("PLANNING interventions.pdf").doctype == DocType.PLANNING


def test_no_substring_matching():
    # « pv » dans « pvc », « arc » dans « marche », « rg » dans « orge » : pas de faux positifs.
    assert classify_doctype("Fenetres PVC marche orge.pdf").doctype == DocType.AUTRE


def test_subject_is_fallback_only():
    m = classify_doctype("scan0001.pdf", "PV de chantier n°3")
    assert (m.doctype, m.source) == (DocType.PV, "subject")
    m = classify_doctype("Facture 12.pdf", "PV de chantier n°3")
    assert (m.doctype, m.source) == (DocType.COMPTA_FOURNISSEUR, "filename")
