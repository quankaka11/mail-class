from classifier.chantiers import ChantierIndex


def name(result):
    return result.chantier.name if result.chantier else None


def test_phase1_filename(index: ChantierIndex):
    res = index.match("PV 12 HOTEL MERCURE.pdf", "")
    assert name(res) == "HOTEL MERCURE_ME"
    assert res.phase == "filename"


def test_alias_grande_motte(index: ChantierIndex):
    assert name(index.match("PPSPS lot04.pdf", "Chantier La Grande Motte")) == "HOTEL MERCURE_ME"


def test_alias_croix_argent(index: ChantierIndex):
    assert name(index.match("Situation Croix Argent.xlsx", "")) == "CROIX D ARGENT_MI"


def test_phase1_stops_before_content(index: ChantierIndex):
    called = []
    res = index.match("CR Egerie Beziers.pdf", "", content=lambda: called.append(1) or "Ecole Pasteur")
    assert name(res) == "EGERIE BEZIERS_MI"
    assert called == []


def test_phase2_content(index: ChantierIndex):
    res = index.match("CR reunion 45.pdf", "Compte rendu", content=lambda: "Chantier : Ecole Pasteur")
    assert name(res) == "ECOLE PASTEUR_MI"
    assert res.phase == "content"


def test_phase2_requires_distinctive_tokens(index: ChantierIndex):
    # Un seul jeton court (« port ») dans le contenu ne suffit pas.
    res = index.match("scan.pdf", "", content=lambda: "livraison au port")
    assert res.chantier is None


def test_body_fallback(index: ChantierIndex):
    res = index.match("", "Réunion annulée", body="Concerne le chantier Domaine de la Garrigue")
    assert name(res) == "DOMAINE DE LA GARRIGUE_ME"
    assert res.phase == "body"


def test_mi_me_tie_goes_manual(index: ChantierIndex):
    res = index.match("Devis TS 03 Terrasses du Lez.pdf", "")
    assert res.chantier is None
    assert res.reason_code == "chantier_tie"
    assert set(res.candidates) == {"LES TERRASSES DU LEZ_MI", "LES TERRASSES DU LEZ_ME"}


def test_mi_me_tie_broken_by_hint(index: ChantierIndex):
    assert name(index.match("Devis Terrasses du Lez MI.pdf", "")) == "LES TERRASSES DU LEZ_MI"
    assert name(index.match("Devis Terrasses du Lez.pdf", "menuiseries extérieures")) == "LES TERRASSES DU LEZ_ME"


def test_unknown(index: ChantierIndex):
    assert index.match("scan0012.pdf", "Document", content=lambda: "Lorem ipsum").chantier is None


def test_stopwords_do_not_match(index: ChantierIndex):
    # « résidence », « chantier », « Montpellier » sont des mots vides : aucun rapprochement.
    assert index.match("Résidence chantier Montpellier.pdf", "").chantier is None
