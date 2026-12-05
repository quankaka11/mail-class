"""Normalisation du texte français pour le rapprochement des noms de chantiers."""
from __future__ import annotations

import re
import unicodedata

# Mots vides génériques (articles, prépositions) + vocabulaire documentaire qui
# ne permet jamais d'identifier un chantier. Les mots métier (lot, residence…)
# viennent de rules/aliases.yaml et s'ajoutent à cette liste.
BASE_STOPWORDS: frozenset[str] = frozenset(
    """
    a au aux avec ce ces d de des du en et l la le les ou par pour sur un une
    n no num numero ref re tr fw fwd objet
    pdf xlsx xls docx doc eml zip jpg png
    pv cr crr compte comptes rendu rendus reunion proces verbal
    facture factures devis situation planning plan plans indice ind rev version
    """.split()
)

_LIGATURES = str.maketrans({"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "’": "'", "ß": "ss"})
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_ALNUM_SPLIT = re.compile(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def strip_accents(text: str) -> str:
    text = text.translate(_LIGATURES)
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def normalize(text: str) -> str:
    """'Réunion lot04 batA – Croix d’Argent' → 'reunion lot 04 bat a croix d argent'."""
    if not text:
        return ""
    s = strip_accents(text)
    s = _CAMEL.sub(" ", s)          # batA → bat A (avant la mise en minuscules)
    s = s.lower()
    s = _NON_ALNUM.sub(" ", s)       # ponctuation, _, -, ', ° → espace
    s = _ALNUM_SPLIT.sub(" ", s)     # lot04 → lot 04 ; 12bis → 12 bis
    return " ".join(s.split())


def tokens(text: str) -> list[str]:
    return normalize(text).split()


def meaningful_tokens(text: str, stopwords: frozenset[str] | set[str]) -> list[str]:
    """Jetons utiles à l'identification : sans mots vides, nombres, ni lettres isolées."""
    out = []
    for tok in tokens(text):
        if tok in stopwords or tok.isdigit() or len(tok) < 2:
            continue
        out.append(tok)
    return out


def contains_phrase(normalized_text: str, normalized_phrase: str) -> bool:
    """Recherche d'une expression sur des frontières de mots (texte déjà normalisé)."""
    if not normalized_phrase:
        return False
    return f" {normalized_phrase} " in f" {normalized_text} "
