import json
import re

from config import BASE_DIR, SUPPORTED_LANGS
from web.i18n import I18n, parse_accept_language, resolve_lang

LOCALES = BASE_DIR / "locales"


def catalog(lang):
    return json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))


def test_all_languages_have_same_keys():
    ref = set(catalog("fr"))
    for lang in SUPPORTED_LANGS:
        assert set(catalog(lang)) == ref, f"clés différentes dans {lang}.json"


def test_placeholders_match_between_languages():
    fr = catalog("fr")
    for lang in SUPPORTED_LANGS:
        for key, text in catalog(lang).items():
            assert set(re.findall(r"\{(\w+)\}", text)) == set(re.findall(r"\{(\w+)\}", fr[key])), (lang, key)


def test_template_keys_exist():
    keys = set(catalog("fr"))
    # Clés littérales complètes uniquement (les clés dynamiques « 'status.' ~ s » sont testées à part).
    literal = re.compile(r"""\bt\(\s*['"]([a-zA-Z0-9_.]+)['"]\s*[,)]""")
    for tpl in (BASE_DIR / "web" / "templates").glob("*.html"):
        for key in literal.findall(tpl.read_text(encoding="utf-8")):
            assert key in keys, f"{tpl.name}: clé manquante {key}"


def test_dynamic_keys_exist():
    keys = set(catalog("fr"))
    from classifier.models import DocType
    from services.stats import STATUSES

    expected = {f"status.{s}" for s in STATUSES} | {f"doctype.{d.value}" for d in DocType}
    expected |= {f"reason.{r}" for r in ("ok_routed", "ok_default", "internal_eml", "external_no_attachment", "compta",
                                         "chantier_not_found", "chantier_tie", "junk_file", "error",
                                         "mailbox_reauth", "manual_move")}
    expected |= {f"flag.{f}" for f in ("PREMIER_PV", "SAV_ALERT", "DUPLICATE", "FORWARD_SENT", "FORWARD_DRY_RUN",
                                        "ALERT_SENT", "ALERT_DRY_RUN")}
    expected |= {f"phase.{p}" for p in ("filename", "content", "body")} | {"source.filename", "source.subject"}
    expected |= {f"mailboxes.status_{s}" for s in ("ok", "reauth", "error")}
    expected |= {"mailboxes.intro_admin", "mailboxes.intro_user"}
    expected |= {f"review.{k}" for k in ("approved", "rejected", "reset", "downloaded", "none_selected",
                                          "nothing_to_download", "empty_pending", "empty_approved", "empty_rejected")}
    expected |= {f"review.err.{c}" for c in ("chantier_required", "bad_doctype", "mailbox_reauth", "forward_failed",
                                              "message_unavailable", "fetch_failed")}
    expected |= {"flag.FORWARD_ERROR"}
    # Messages flash émis par le code Python
    flash_keys = set()
    for py in (BASE_DIR / "web").rglob("*.py"):
        flash_keys |= set(re.findall(r"""flash\([^)]*?["'](flash\.[a-z_]+)["']""", py.read_text(encoding="utf-8")))
    assert flash_keys, "aucun message flash trouvé"
    expected |= flash_keys
    assert expected <= keys, expected - keys


def test_nested_translation_of_params():
    i18n = I18n(LOCALES)
    text = i18n.t("vi", "reason.ok_default", phase="@phase.content")
    assert "nội dung tài liệu" in text


def test_lang_resolution_order():
    assert resolve_lang("vi", "en", "fr", "en", "fr") == "vi"
    assert resolve_lang(None, "en", "vi", None, "fr") == "en"
    assert resolve_lang(None, None, None, "vi-VN,vi;q=0.9,en;q=0.5", "fr") == "vi"
    assert resolve_lang("xx", None, None, "de-DE", "fr") == "fr"
    assert parse_accept_language("en;q=0.2, fr;q=0.8") == "fr"
