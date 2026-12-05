"""Écriture/déplacement de fichiers sûrs (piège n°4 : chemins longs Windows, noms bizarres, doublons)."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path, PurePath

IS_WINDOWS = sys.platform == "win32"

PATH_BUDGET = 255           # longueur max visée pour le chemin complet côté hôte (Windows/OneDrive : 260)
MAX_NAME_BYTES = 255        # limite des systèmes de fichiers Linux (octets UTF-8)
MIN_STEM = 12

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


@dataclass
class WriteResult:
    path: Path
    status: str            # "written" | "duplicate"


def long_path(p: Path | str) -> str:
    """Sous Windows, préfixe \\\\?\\ pour dépasser MAX_PATH (32 767 caractères)."""
    s = os.path.abspath(str(p))
    if not IS_WINDOWS or s.startswith("\\\\?\\"):
        return s
    if s.startswith("\\\\"):
        return "\\\\?\\UNC\\" + s[2:]
    return "\\\\?\\" + s


def sanitize_filename(name: str, default: str = "fichier") -> str:
    name = PurePath(name.replace("\\", "/")).name if name else ""
    name = _INVALID.sub("_", name)
    name = " ".join(name.split())          # espaces multiples / insécables
    name = name.strip(" .")                 # Windows refuse les espaces/points finaux
    if not name:
        return default
    stem, ext = _split_ext(name)
    if stem.upper() in _RESERVED:
        stem += "_"
    return stem + ext


def _split_ext(name: str) -> tuple[str, str]:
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
    stem, ext = _split_ext(name)
    room = PATH_BUDGET - prefix_len - dir_len - 1 - len(ext) - 3  # -3 : réserve pour un suffixe « _NN »
    room = max(room, MIN_STEM)
    max_bytes = MAX_NAME_BYTES - len(ext.encode("utf-8")) - 3
    if len(stem) <= room and len(stem.encode("utf-8")) <= max_bytes:
        return stem + ext
    return _truncate_stem(stem, room, max_bytes) + ext


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(long_path(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _host_prefix_len(root: Path, prefix_len: int | None) -> int:
    if prefix_len is not None:
        return prefix_len
    return len(os.path.abspath(str(root))) + 1


def _target(root: Path, dest_rel: str, filename: str, prefix_len: int | None) -> tuple[Path, str, str]:
    dest_dir = root.joinpath(*[p for p in dest_rel.split("/") if p])
    rel_len = len(dest_rel)
    name = fit_name(sanitize_filename(filename), rel_len, _host_prefix_len(root, prefix_len))
    stem, ext = _split_ext(name)
    return dest_dir, stem, ext


def _exists(p: Path) -> bool:
    return os.path.exists(long_path(p))


def safe_write(root: Path, dest_rel: str, filename: str, data: bytes, prefix_len: int | None = None) -> WriteResult:
    """Écrit `data` dans root/dest_rel. Même contenu déjà présent → 'duplicate' ; nom pris → suffixe _2, _3…

    prefix_len : longueur du chemin racine côté hôte (Docker). None → longueur réelle de `root`.
    """
    dest_dir, stem, ext = _target(root, dest_rel, filename, prefix_len)
    os.makedirs(long_path(dest_dir), exist_ok=True)
    digest = sha256_bytes(data)
    for i in range(1, 1000):
        candidate = dest_dir / (f"{stem}{ext}" if i == 1 else f"{stem}_{i}{ext}")
        if _exists(candidate):
            if sha256_file(candidate) == digest:
                return WriteResult(candidate, "duplicate")
            continue
        with open(long_path(candidate), "xb") as fh:
            fh.write(data)
        return WriteResult(candidate, "written")
    raise FileExistsError(f"trop de fichiers homonymes pour {stem}{ext}")


def safe_move(root: Path, src: Path, dest_rel: str, filename: str | None = None, prefix_len: int | None = None) -> WriteResult:
    """Déplace src vers root/dest_rel avec les mêmes règles que safe_write."""
    dest_dir, stem, ext = _target(root, dest_rel, filename or src.name, prefix_len)
    os.makedirs(long_path(dest_dir), exist_ok=True)
    digest = sha256_file(src)
    for i in range(1, 1000):
        candidate = dest_dir / (f"{stem}{ext}" if i == 1 else f"{stem}_{i}{ext}")
        if _exists(candidate):
            if sha256_file(candidate) == digest:
                os.remove(long_path(src))
                return WriteResult(candidate, "duplicate")
            continue
        shutil.move(long_path(src), long_path(candidate))
        return WriteResult(candidate, "written")
    raise FileExistsError(f"trop de fichiers homonymes pour {stem}{ext}")


def dir_has_files(path: Path) -> bool:
    lp = long_path(path)
    if not os.path.isdir(lp):
        return False
    with os.scandir(lp) as it:
        return any(e.is_file() for e in it)
