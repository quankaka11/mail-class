"""Tầng 3 — type de document, par ordre de priorité strict.

Règle d'or (piège n°1 de rule.md) : on ne regarde QUE le nom du fichier, puis
l'objet du mail en secours. Jamais le contenu : tous les PV citent « CSPS » ou
« PPSPS » dans leur feuille de présence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePath

from .models import DocType
from .normalize import normalize

# (type, expressions). Les expressions sont des mots ou suites de mots normalisés,
# testés sur des frontières de mots (jamais en sous-chaîne).
RULES: list[tuple[DocType, list[str]]] = [
    (DocType.PV, [
        r"pv", r"cr", r"crr", r"bct", r"compte rendu", r"comptes rendus", r"proces verbal", r"proces verbaux",
        r"reunion de chantier", r"reunion chantier", r"avenant", r"avenants", r"ordre de service",
        r"ordres de service", r"os n", r"os \d+",
    ]),
    (DocType.SECURITE, [
        r"ppsps", r"csps", r"doe", r"vic", r"inspection commune", r"visite d inspection commune",
        r"visite du site", r"plan de securite",
    ]),
    # Piège n°3 : un planning cite « réparation » ou « intervention » → il doit rester en correspondance.
    (DocType.PLANNING, [r"planning", r"plannings"]),
    (DocType.SAV, [
        r"sav", r"fuite", r"fuites", r"recherche de fuite", r"depannage", r"reparation", r"reparations",
        r"reclamation", r"reclamations", r"intervention",
    ]),
    (DocType.BL, [
        r"bl", r"bon de livraison", r"bons de livraison", r"arc", r"accuse de reception",
    ]),
    (DocType.COMPTA_FOURNISSEUR, [r"facture", r"factures", r"avoir"]),
    (DocType.COMPTA_CLIENT, [
        r"situation", r"situations", r"dgd", r"retenue de garantie", r"rg", r"prorata", r"cie",
        r"decompte", r"virement",
    ]),
    (DocType.DEVIS, [r"devis", r"tarif", r"tarifs", r"consultation", r"chiffrage", r"tma", r"ts"]),
]

_COMPILED: list[tuple[DocType, list[tuple[str, re.Pattern[str]]]]] = [
    (dt, [(p, re.compile(rf"(?:^| ){p}(?: |$)")) for p in patterns]) for dt, patterns in RULES
]

# Sous-dossier de destination (relatif au dossier chantier) par type.
DEST_SUBDIR: dict[DocType, str] = {
    DocType.PV: "060_CORRESPONDANCES/PV",
    DocType.SECURITE: "040_PPSPS_DOE_VIC",
    DocType.PLANNING: "060_CORRESPONDANCES",
    DocType.SAV: "060_CORRESPONDANCES/SAV",
    DocType.BL: "080_COMMANDES/BL",
    DocType.DEVIS: "060_CORRESPONDANCES/DEVIS",
    DocType.AUTRE: "060_CORRESPONDANCES",
}

# Dossiers hors chantier.
MANUAL_DIR = "_A_VERIFIER_MANUEL"
COMPTA_DIR = "_TRANSFERTS_COMPTA"
COMPTA_SUBDIR: dict[DocType, str] = {
    DocType.COMPTA_FOURNISSEUR: f"{COMPTA_DIR}/FOURNISSEURS",
    DocType.COMPTA_CLIENT: f"{COMPTA_DIR}/CLIENTS",
}


@dataclass(frozen=True)
class DocTypeMatch:
    doctype: DocType
    source: str | None      # "filename" | "subject" | None
    keyword: str | None


def _match(normalized: str) -> tuple[DocType, str] | None:
    for dt, patterns in _COMPILED:
        for raw, rx in patterns:
            if rx.search(normalized):
                return dt, raw.replace(r" \d+", " <n>")
    return None


def classify_doctype(filename: str, subject: str = "") -> DocTypeMatch:
    stem = PurePath(filename).stem if filename else ""
    hit = _match(normalize(stem))
    if hit:
        return DocTypeMatch(hit[0], "filename", hit[1])
    hit = _match(normalize(subject))
    if hit:
        return DocTypeMatch(hit[0], "subject", hit[1])
    return DocTypeMatch(DocType.AUTRE, None, None)
