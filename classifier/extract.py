"""Préparation des pièces jointes : filtrage des fichiers parasites, dézippage, extraction de texte."""
from __future__ import annotations

import io
import logging
import re
import zipfile
from pathlib import PurePath, PurePosixPath

from .models import Attachment

log = logging.getLogger(__name__)

JUNK_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".svg", ".webp", ".p7s", ".vcf"}
JUNK_NAME = re.compile(r"(^|[\W_])(logo|favicon|signature|image\d{3,})([\W_]|$)|^outlook-", re.IGNORECASE)
JUNK_FILES = {"winmail.dat", "thumbs.db", ".ds_store", "desktop.ini"}

MAX_ZIP_DEPTH = 2
MAX_ZIP_MEMBERS = 200
MAX_UNZIPPED_BYTES = 200 * 1024 * 1024
PDF_PAGES = 3
XLSX_ROWS = 30
XLSX_SHEETS = 3


def is_junk(filename: str) -> bool:
    p = PurePath(filename)
    if not p.name or p.name.lower() in JUNK_FILES or p.name.startswith("._"):
        return True
    return p.suffix.lower() in JUNK_EXT or bool(JUNK_NAME.search(p.stem))


def _zip_member_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if not info.flag_bits & 0x800:  # pas de drapeau UTF-8 → nom en cp437 mal décodé
        try:
            name = name.encode("cp437").decode("utf-8")
        except UnicodeError:
            try:
                name = name.encode("cp437").decode("cp850")
            except UnicodeError:
                pass
    return name


def expand_attachments(attachments: list[Attachment], _depth: int = 0) -> tuple[list[Attachment], list[str]]:
    """Dézippe récursivement et sépare pièces utiles / ignorées. Retourne (utiles, noms ignorés)."""
    kept: list[Attachment] = []
    ignored: list[str] = []
    for att in attachments:
        if att.filename.lower().endswith(".zip") and _depth < MAX_ZIP_DEPTH:
            try:
                inner = _unzip(att.data)
            except (zipfile.BadZipFile, ValueError) as exc:
                log.warning("zip illisible %s : %s", att.filename, exc)
                kept.append(att)  # on garde l'archive telle quelle
                continue
            sub_kept, sub_ignored = expand_attachments(inner, _depth + 1)
            kept.extend(sub_kept)
            ignored.extend(sub_ignored)
        elif is_junk(att.filename):
            ignored.append(att.filename)
        else:
            kept.append(att)
    return kept, ignored


def _unzip(data: bytes) -> list[Attachment]:
    out: list[Attachment] = []
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        members = [i for i in zf.infolist() if not i.is_dir()]
        if len(members) > MAX_ZIP_MEMBERS:
            raise ValueError(f"trop de fichiers dans l'archive ({len(members)})")
        for info in members:
            total += info.file_size
            if total > MAX_UNZIPPED_BYTES:
                raise ValueError("archive trop volumineuse une fois décompressée")
            # Seul le nom de base est conservé : pas de chemin → pas de « zip slip ».
            name = PurePosixPath(_zip_member_name(info).replace("\\", "/")).name
            if name.startswith("__MACOSX") or not name:
                continue
            out.append(Attachment(filename=name, data=zf.read(info)))
    return out


def extract_text(filename: str, data: bytes) -> str:
    """Texte des 3 premières pages (PDF) ou 30 premières lignes (Excel). '' si illisible."""
    ext = PurePath(filename).suffix.lower()
    try:
        if ext == ".pdf":
            return _pdf_text(data)
        if ext in (".xlsx", ".xlsm"):
            return _xlsx_text(data)
        if ext in (".txt", ".csv"):
            return data[:20000].decode("utf-8", errors="ignore")
    except Exception as exc:  # fichier corrompu, chiffré… → on n'en déduit rien
        log.info("extraction impossible pour %s : %s", filename, exc)
    return ""


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            return ""
    parts = []
    for page in reader.pages[:PDF_PAGES]:
        parts.append(page.extract_text() or "")
    return "\n".join(parts)


def _xlsx_text(data: bytes) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    try:
        for ws in wb.worksheets[:XLSX_SHEETS]:
            for row in ws.iter_rows(max_row=XLSX_ROWS, values_only=True):
                parts.append(" ".join(str(v) for v in row if v is not None))
    finally:
        wb.close()
    return "\n".join(parts)
