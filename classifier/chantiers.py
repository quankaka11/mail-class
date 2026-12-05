"""Tầng 2 — reconnaissance du chantier (two-phase scoring, cf. rule.md §3)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

import yaml

from .normalize import BASE_STOPWORDS, contains_phrase, meaningful_tokens, normalize, tokens

SUBTREE = (
    "040_PPSPS_DOE_VIC",
    "060_CORRESPONDANCES/PV",
    "060_CORRESPONDANCES/SAV",
    "060_CORRESPONDANCES/DEVIS",
    "080_COMMANDES/BL",
)
SPECIAL_DIRS = ("_A_VERIFIER_MANUEL", "_TRANSFERTS_COMPTA/FOURNISSEURS", "_TRANSFERTS_COMPTA/CLIENTS")

_LOT_SUFFIX = re.compile(r"[\s_-]+(MI|ME)$", re.IGNORECASE)
_LOT_HINTS = {
    "mi": {"mi", "interieure", "interieures", "interieur", "interieurs"},
    "me": {"me", "exterieure", "exterieures", "exterieur", "exterieurs"},
}

MIN_SCORE_CONTENT = 12
SCORE_EPS = 1e-6


@dataclass(frozen=True)
class Chantier:
    name: str                 # nom exact du dossier
    tokens: tuple[str, ...]   # jetons utiles du nom (sans MI/ME)
    phrase: str               # jetons joints par des espaces
    lot: str | None           # "mi" / "me" / None


@dataclass
class MatchResult:
    chantier: Chantier | None
    score: float = 0.0
    phase: str | None = None          # "filename" | "content" | "body"
    reason_code: str = "chantier_not_found"
    candidates: list[str] = field(default_factory=list)


@dataclass
class _Scored:
    chantier: Chantier
    score: float
    matched: list[str]


def load_rules(path: Path) -> tuple[dict[str, str], frozenset[str]]:
    aliases: dict[str, str] = {}
    stop: set[str] = set(BASE_STOPWORDS)
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for k, v in (data.get("aliases") or {}).items():
            nk, nv = normalize(str(k)), normalize(str(v))
            if nk and nv:
                aliases[nk] = nv
        stop.update(normalize(str(w)) for w in (data.get("stopwords") or []) if normalize(str(w)))
    return aliases, frozenset(stop)


def list_chantier_dirs(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))


def ensure_structure(root: Path, chantier_names: Iterable[str] = ()) -> None:
    """Crée les dossiers spéciaux, et l'arborescence standard des chantiers donnés."""
    for d in SPECIAL_DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    for name in chantier_names:
        for sub in SUBTREE:
            (root / name / sub).mkdir(parents=True, exist_ok=True)


class ChantierIndex:
    def __init__(self, names: Iterable[str], aliases: dict[str, str], stopwords: frozenset[str]):
        self.aliases = dict(sorted(aliases.items(), key=lambda kv: -len(kv[0])))
        self.stopwords = stopwords
        self.chantiers: list[Chantier] = []
        for name in names:
            m = _LOT_SUFFIX.search(name)
            lot = m.group(1).lower() if m else None
            base = name[: m.start()] if m else name
            toks = tuple(dict.fromkeys(meaningful_tokens(base, stopwords)))
            if toks:
                self.chantiers.append(Chantier(name, toks, " ".join(toks), lot))
        self.by_name = {c.name: c for c in self.chantiers}

    @classmethod
    def load(cls, root: Path, rules_file: Path) -> "ChantierIndex":
        aliases, stop = load_rules(rules_file)
        return cls(list_chantier_dirs(root), aliases, stop)

    # ------------------------------------------------------------------ texte
    def _prepare(self, text: str) -> tuple[set[str], str]:
        norm = normalize(text)
        for alias, target in self.aliases.items():
            if contains_phrase(norm, alias):
                norm = f" {norm} ".replace(f" {alias} ", f" {target} ").strip()
        toks = [t for t in norm.split() if t not in self.stopwords and not t.isdigit() and len(t) >= 2]
        return set(toks), " ".join(toks)

    @staticmethod
    def _score(ch: Chantier, text_tokens: set[str], text_phrase: str) -> _Scored | None:
        matched = [t for t in ch.tokens if t in text_tokens]
        if not matched:
            return None
        coverage = len(matched) / len(ch.tokens)
        full = 50 if contains_phrase(text_phrase, ch.phrase) else 0
        return _Scored(ch, len(matched) * 20 + coverage * 30 + full, matched)

    @staticmethod
    def _strong_enough(s: _Scored) -> bool:
        """Garde-fou anti faux positifs : 2 jetons, ou 1 jeton distinctif (>= 6 lettres), ou nom complet."""
        return len(s.matched) >= 2 or any(len(t) >= 6 for t in s.matched) or len(s.matched) == len(s.chantier.tokens)

    def _best(self, text: str, min_score: float) -> list[_Scored]:
        text_tokens, text_phrase = self._prepare(text)
        if not text_tokens:
            return []
        scored = [s for ch in self.chantiers if (s := self._score(ch, text_tokens, text_phrase))]
        scored = [s for s in scored if s.score >= min_score and self._strong_enough(s)]
        if not scored:
            return []
        top = max(s.score for s in scored)
        return [s for s in scored if abs(s.score - top) < SCORE_EPS]

    @staticmethod
    def _lot_hint(hint_text: str) -> str | None:
        toks = set(tokens(hint_text))
        found = [lot for lot, words in _LOT_HINTS.items() if toks & words]
        return found[0] if len(found) == 1 else None

    def _resolve(self, best: list[_Scored], phase: str, hint_text: str) -> MatchResult | None:
        if not best:
            return None
        if len(best) == 1:
            return MatchResult(best[0].chantier, best[0].score, phase, f"chantier_{phase}")
        # Égalité : souvent le même chantier en _MI et _ME → départage par l'indice de lot.
        lot = self._lot_hint(hint_text)
        if lot:
            same_lot = [s for s in best if s.chantier.lot == lot]
            if len(same_lot) == 1:
                return MatchResult(same_lot[0].chantier, same_lot[0].score, phase, f"chantier_{phase}")
        return MatchResult(None, best[0].score, phase, "chantier_tie", [s.chantier.name for s in best])

    # --------------------------------------------------------------- matching
    def match(
        self,
        filename: str,
        subject: str,
        content: Callable[[], str] | None = None,
        body: str = "",
    ) -> MatchResult:
        hint = f"{filename} {subject}"
        # Phase 1 : nom de fichier + objet du mail (priorité absolue).
        res = self._resolve(self._best(hint, 0), "filename", hint)
        if res:
            return res
        # Phase 2 : contenu du document (3 pages PDF / 30 lignes Excel), puis corps du mail.
        if content is not None:
            res = self._resolve(self._best(content() or "", MIN_SCORE_CONTENT), "content", hint)
            if res:
                return res
        if body:
            res = self._resolve(self._best(body, MIN_SCORE_CONTENT), "body", hint)
            if res:
                return res
        return MatchResult(None)
