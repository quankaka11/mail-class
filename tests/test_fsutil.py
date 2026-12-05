import os

import pytest

from classifier.fsutil import (
    IS_WINDOWS,
    PATH_BUDGET,
    fit_name,
    long_path,
    safe_move,
    safe_write,
    sanitize_filename,
)


def test_sanitize_filename():
    assert sanitize_filename('a<b>:c"d|e?f*.pdf') == "a_b__c_d_e_f_.pdf"
    assert sanitize_filename("  rapport final .  ") == "rapport final"
    assert sanitize_filename("CON.pdf") == "CON_.pdf"
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("") == "fichier"


def test_fit_name_respects_chars_and_bytes():
    name = "é" * 300 + ".pdf"
    fitted = fit_name(name, dir_len=40, prefix_len=60)
    assert fitted.endswith(".pdf")
    assert 60 + 40 + 1 + len(fitted) <= PATH_BUDGET
    assert len(fitted.encode("utf-8")) <= 255


def test_safe_write_duplicate_and_suffix(tmp_path):
    r1 = safe_write(tmp_path, "A/B", "doc.pdf", b"one")
    r2 = safe_write(tmp_path, "A/B", "doc.pdf", b"one")
    r3 = safe_write(tmp_path, "A/B", "doc.pdf", b"two")
    assert r1.status == "written" and r2.status == "duplicate" and r2.path == r1.path
    assert r3.status == "written" and r3.path.name == "doc_2.pdf"


def test_safe_write_truncates_long_names(tmp_path):
    long = "Compte rendu " * 30 + ".pdf"
    res = safe_write(tmp_path, "CHANTIER_MI/060_CORRESPONDANCES/PV", long, b"x", prefix_len=80)
    rel = res.path.relative_to(tmp_path).as_posix()
    assert 80 + len(rel) <= PATH_BUDGET
    assert res.path.suffix == ".pdf"


def test_safe_move(tmp_path):
    src = tmp_path / "in.pdf"
    src.write_bytes(b"data")
    res = safe_move(tmp_path, src, "X/Y")
    assert res.status == "written" and not src.exists() and res.path.read_bytes() == b"data"


@pytest.mark.skipif(not IS_WINDOWS, reason="limite MAX_PATH propre à Windows")
def test_windows_paths_beyond_max_path(tmp_path):
    # Piège n°4 : arborescence > 260 caractères → le préfixe \\?\ évite WinError 3.
    deep = tmp_path.joinpath(*["dossier_tres_long_" + str(i) * 20 for i in range(8)])
    assert len(str(deep)) > 260
    os.makedirs(long_path(deep), exist_ok=True)
    res = safe_write(deep, "PV", "PV 12.pdf", b"x", prefix_len=0)
    assert os.path.exists(long_path(res.path))
