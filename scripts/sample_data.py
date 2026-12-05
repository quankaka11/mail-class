"""Données de démonstration : chantiers fictifs et mails reprenant les pièges de docs/rule.md.

Utilisé par scripts/make_sample_emails.py et les tests (MOCK_CHANTIERS = même liste que rules/chantiers.yaml).
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid

MOCK_CHANTIERS = [
    "HOTEL MERCURE_ME",
    "EGERIE BEZIERS_MI",
    "JAS DE BEAUMONT_MI",
    "CRECHE DE MARSILLARGUES_MI",
    "CLOS DES SAGNES_ME",
    "CROIX D ARGENT_MI",
    "RESIDENCE LES OLIVIERS_MI",
    "HOPITAL CAREMEAU_ME",
    "COLLEGE JEAN MOULIN_MI",
    "CASERNE MASSENA_ME",
    "ZAC PORT MARIANNE_MI",
    "LES TERRASSES DU LEZ_MI",
    "LES TERRASSES DU LEZ_ME",
    "ECOLE PASTEUR_MI",
    "DOMAINE DE LA GARRIGUE_ME",
]

# PNG 1x1 transparent (logo de signature)
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)

LONG_PV_NAME = (
    "PV n°7 - Compte rendu de la réunion de chantier hebdomadaire du mardi 8 décembre 2026 - "
    "Collège Jean Moulin - lots menuiseries intérieures et extérieures - diffusion générale "
    "à tous les intervenants du chantier - version définitive signée par la maîtrise d'œuvre.pdf"
)


def make_pdf(lines: list[str]) -> bytes:
    """PDF minimal (1 page, Helvetica) dont le texte est extractible par pypdf."""
    def esc(s: str) -> bytes:
        raw = s.encode("cp1252", errors="replace")
        return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")

    stream = b"BT /F1 11 Tf 50 800 Td 14 TL\n" + b"".join(b"(" + esc(l) + b") Tj T*\n" for l in lines) + b"ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def make_xlsx(rows: list[list[object]]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


MIME = {
    ".pdf": ("application", "pdf"),
    ".xlsx": ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".zip": ("application", "zip"),
    ".png": ("image", "png"),
    ".jpg": ("image", "jpeg"),
}


def build_email(sender: str, subject: str, body: str, attachments: list[tuple[str, bytes]], date: datetime,
                to: str = "accueil@ghezzimenuiserie.fr", cc: str | None = None) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subject
    msg["Date"] = format_datetime(date)
    msg["Message-ID"] = make_msgid(domain="demo.ghezzi.local")
    msg.set_content(body)
    for name, data in attachments:
        ext = "." + name.rsplit(".", 1)[-1].lower()
        maintype, subtype = MIME.get(ext, ("application", "octet-stream"))
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    return msg.as_bytes()


def sample_emails(start: datetime | None = None) -> list[tuple[str, bytes]]:
    """(nom de fichier .eml, contenu brut), dans l'ordre d'arrivée."""
    t0 = start or datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    moe = "Cabinet Archi Sud <moe@archi-sud.fr>"
    cases: list[tuple[str, str, str, str, list[tuple[str, bytes]], dict]] = [
        ("01_premier_pv_mercure", moe, "PV de chantier n°12 - Hôtel Mercure",
         "Bonjour, veuillez trouver le PV de la réunion de chantier n°12.",
         [("PV 12 HOTEL MERCURE.pdf", make_pdf([
             "COMPTE RENDU DE REUNION DE CHANTIER N 12", "Hotel Mercure - La Grande Motte",
             "Coordonnateur SPS (CSPS) : Present", "PPSPS : RAS", "Menuiserie Ghezzi : C (convoque)",
             "Prochaine reunion : mardi 08/12/2026 a 09h30"])),
          ("logo.png", TINY_PNG), ("image001.jpg", TINY_PNG)], {}),
        ("02_second_pv_mercure", moe, "CR 13 - Hôtel Mercure", "CR n°13 en pièce jointe.",
         [("CR 13 Hotel Mercure.pdf", make_pdf(["Compte rendu n 13", "CSPS : Present"]))], {}),
        ("03_planning_egerie", "OPC Méditerranée <opc@opc-med.fr>", "Egerie Béziers - planning d'exécution",
         "Planning mis à jour.",
         [("PLANNING EXE.pdf", make_pdf(["Planning d execution", "Reparation enduits S12",
                                         "Intervention menuisier S14"]))], {}),
        ("04_livret_jas", "Promoteur Sud <contact@promo-sud.fr>", "Livret opération",
         "Merci de prendre connaissance du livret.",
         [("ZAC DU JAS DE BEAUMONT - LOT A - Livret opération.pdf", make_pdf([
             "Livret d accueil", "Recrutement, candidature, CV, entretien d embauche", "Reglement interieur"]))], {}),
        ("05_ppsps_alias", "CSPS Prevention <csps@prev-btp.fr>", "Chantier La Grande Motte - PPSPS",
         "PPSPS à compléter.", [("PPSPS lot04.pdf", make_pdf(["Plan particulier de securite"]))], {}),
        ("06_interne_sagnes", "Julien Martin <j.martin@ghezzimenuiserie.fr>",
         "Clos des Sagnes - envoi plans menuiseries", "Bonjour, ci-joint nos plans indice B.",
         [("Plans MI indice B.pdf", make_pdf(["Plans menuiseries interieures"]))],
         {"to": "client@promo-sud.fr", "cc": "accueil@ghezzimenuiserie.fr"}),
        ("07_facture_fournisseur", "Bois Négoce <compta@bois-negoce.fr>", "Votre facture F2026-118",
         "Veuillez trouver votre facture.",
         [("Facture F2026-118.pdf", make_pdf(["FACTURE F2026-118", "Montant TTC : 4 820,00 EUR"])),
          ("logo.png", TINY_PNG)], {}),
        ("08_zip_croix_argent", "Gros Oeuvre Sud <conduite@go-sud.fr>", "Documents Croix d'Argent",
         "Documents en pièce jointe.",
         [("documents.zip", make_zip({
             "BL 4521 Croix d'Argent.pdf": make_pdf(["Bon de livraison 4521"]),
             "Situation n3 Croix Argent.xlsx": make_xlsx([["Situation de travaux n 3"], ["Croix d Argent", 12500]]),
         }))], {}),
        ("09_inconnu", "Scanner <scan@copieur.local>", "Document", "Document numérisé.",
         [("scan0012.pdf", make_pdf(["Lorem ipsum dolor sit amet"]))], {}),
        ("10_devis_ambigu", "Promoteur Sud <contact@promo-sud.fr>", "Devis TS",
         "Merci de chiffrer.", [("Devis TS 03 Terrasses du Lez.pdf", make_pdf(["Devis travaux supplementaires"]))], {}),
        ("11_devis_mi", "Promoteur Sud <contact@promo-sud.fr>", "Devis TS",
         "Merci de chiffrer.", [("Devis TS 04 Terrasses du Lez MI.pdf", make_pdf(["Devis TS 04"]))], {}),
        ("12_pv_par_contenu", moe, "Compte rendu", "Ci-joint le compte rendu.",
         [("CR reunion 45.pdf", make_pdf(["Compte rendu de reunion n 45", "Chantier : Ecole Pasteur - Montpellier",
                                          "Coordonnateur SPS (CSPS) : Excuse"]))], {}),
        ("13_sav_massena", "Syndic Azur <syndic@azur-immo.fr>", "Recherche de fuite - Caserne Masséna",
         "Fuite constatée sur menuiserie extérieure.",
         [("Recherche de fuite - Caserne Massena.pdf", make_pdf(["Rapport de recherche de fuite"]))], {}),
        ("14_pv_nom_long", moe, "PV 7 Collège Jean Moulin", "PV en PJ.",
         [(LONG_PV_NAME, make_pdf(["Compte rendu n 7"]))], {}),
        ("15_sans_piece_jointe", moe, "Réunion annulée - Domaine de la Garrigue",
         "La réunion de chantier de jeudi est annulée.", [], {}),
    ]
    out = []
    for i, (name, sender, subject, body, atts, extra) in enumerate(cases):
        raw = build_email(sender, subject, body, atts, t0 + timedelta(minutes=10 * i), **extra)
        out.append((f"{name}.eml", raw))
    return out
