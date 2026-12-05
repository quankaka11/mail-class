"""Noms de fichiers sûrs pour le ZIP téléchargé par l'utilisateur.

Plus rien n'est écrit sur la machine qui fait tourner le système : les fichiers sont reconstitués
depuis la boîte mail et livrés dans un ZIP. Le piège n°4 (MAX_PATH 260 de Windows/OneDrive) se
pose désormais au moment où l'utilisateur extrait le ZIP dans son dossier Chantiers : on raccourcit
donc les noms pour que « dossier local + chemin dans le ZIP » reste sous la limite.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import PurePath

PATH_BUDGET = 255           # longueur max visée pour le chemin complet sur le PC (Windows/OneDrive : 260)
MAX_NAME_BYTES = 255        # limite des systèmes de fichiers (octets UTF-8)
MIN_STEM = 12

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def sanitize_filename(name: str, default: str = "fichier") -> str:
    name = PurePath(name.replace("\\", "/")).name if name else ""
    name = _INVALID.sub("_", name)
    name = " ".join(name.split())          # espaces multiples / insécables
    name = name.strip(" .")                 # Windows refuse les espaces/points finaux
    if not name:
        return default
    stem, ext = split_ext(name)
    if stem.upper() in _RESERVED:
        stem += "_"
    return stem + ext


def split_ext(name: str) -> tuple[str, str]:
    p = PurePath(name)
    ext = p.suffix if len(p.suffix) <= 10 else ""
    stem = name[: len(name) - len(ext)] if ext else name
    return stem, ext


def _truncate_stem(stem: str, max_chars: int, max_bytes: int) -> str:
    stem = stem[: max(max_chars, 1)]
    while len(stem.encode("utf-8")) > max_bytes and stem:
        stem = stem[:-1]
    return stem.rstrip(" ._-") or "f"


def fit_name(name: str, dir_len: int, prefix_len: int) -> str:
    """Raccourcit le nom pour que prefix_len + dossier + nom tienne dans PATH_BUDGET et 255 octets."""
    stem, ext = split_ext(name)
    room = PATH_BUDGET - prefix_len - dir_len - 1 - len(ext) - 3  # -3 : réserve pour un suffixe « _NN »
    room = max(room, MIN_STEM)
    max_bytes = MAX_NAME_BYTES - len(ext.encode("utf-8")) - 3
    if len(stem) <= room and len(stem.encode("utf-8")) <= max_bytes:
        return stem + ext
    return _truncate_stem(stem, room, max_bytes) + ext


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ZipNamer:
    """Chemins uniques dans un ZIP : « dossier/nom.pdf », puis « dossier/nom_2.pdf »…"""

    def __init__(self, prefix_len: int):
        self.prefix_len = prefix_len
        self.used: set[str] = set()

    def path(self, folder: str, filename: str) -> str:
        folder = "/".join(sanitize_filename(p) for p in folder.split("/") if p.strip())
        name = fit_name(sanitize_filename(filename), len(folder), self.prefix_len)
        stem, ext = split_ext(name)
        candidate = f"{folder}/{name}" if folder else name
        i = 2
        while candidate.lower() in self.used:
            candidate = f"{folder}/{stem}_{i}{ext}" if folder else f"{stem}_{i}{ext}"
            i += 1
        self.used.add(candidate.lower())
        return candidate
