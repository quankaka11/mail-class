from classifier.fsutil import PATH_BUDGET, ZipNamer, fit_name, sanitize_filename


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


def test_zip_namer_keeps_folder_and_dedupes():
    namer = ZipNamer(prefix_len=60)
    a = namer.path("HOTEL MERCURE_ME/060_CORRESPONDANCES/PV", "PV 12.pdf")
    b = namer.path("HOTEL MERCURE_ME/060_CORRESPONDANCES/PV", "pv 12.pdf")   # même nom (insensible à la casse)
    assert a == "HOTEL MERCURE_ME/060_CORRESPONDANCES/PV/PV 12.pdf"
    assert b == "HOTEL MERCURE_ME/060_CORRESPONDANCES/PV/pv 12_2.pdf"


def test_zip_namer_shortens_long_names_for_windows():
    # Piège n°4 : une fois extrait dans C:\Users\…\OneDrive\Chantiers, le chemin doit rester < 260.
    namer = ZipNamer(prefix_len=80)
    path = namer.path("COLLEGE JEAN MOULIN_MI/060_CORRESPONDANCES/PV", "Compte rendu " * 30 + ".pdf")
    assert path.endswith(".pdf")
    assert 80 + len(path) <= PATH_BUDGET
    assert not any(c in path for c in '<>:"\\|?*')
