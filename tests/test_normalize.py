from classifier.normalize import BASE_STOPWORDS, meaningful_tokens, normalize, strip_accents


def test_strip_accents_and_ligatures():
    assert strip_accents("Réunion Œuvre Béziers") == "Reunion OEuvre Beziers"


def test_normalize_splits_letters_and_digits():
    assert normalize("lot04") == "lot 04"
    assert normalize("PV12bis") == "pv 12 bis"


def test_normalize_splits_camel_case():
    assert normalize("batA") == "bat a"


def test_normalize_punctuation_and_apostrophes():
    assert normalize("Croix d’Argent – PV n°12_final.pdf") == "croix d argent pv n 12 final pdf"


def test_meaningful_tokens_drop_stopwords_numbers_and_letters():
    stop = BASE_STOPWORDS | {"lot", "residence"}
    assert meaningful_tokens("Résidence Les Oliviers - LOT 04 - bat A", stop) == ["oliviers", "bat"]
