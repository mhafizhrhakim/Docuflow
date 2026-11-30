from __future__ import annotations

from backend.engine.table_extraction import ocr_correction


def _stub_hunspell(monkeypatch, suggestions):
    monkeypatch.setattr(ocr_correction, "is_hunspell_available", lambda _language="auto": True)
    monkeypatch.setattr(ocr_correction, "is_hunspell_word", lambda _word, language="auto": False)
    monkeypatch.setattr(
        ocr_correction,
        "get_hunspell_suggestions",
        lambda word, language="auto", max_suggestions=16: suggestions.get(word.casefold(), ()),
    )


def test_domain_term_breaks_hunspell_tie_with_generic_neighbor(monkeypatch):
    # Hunspell can suggest both words at equal character similarity. The
    # selected invoice domain should make INVOICE the stronger candidate.
    _stub_hunspell(monkeypatch, {"involce": ("invoice", "involve")})

    suggestions = ocr_correction.suggest_ocr_corrections(
        "INVOlCE", confidence=0.62, dictionary_language="en", dictionary_domains=("invoice",)
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "INVOICE"
    assert suggestions[0]["dictionary_source"] == "builtin_local_dictionary"
    assert suggestions[0]["requires_approval"] is True
    assert suggestions[0]["auto_applied"] is False


def test_procurement_term_breaks_hunspell_tie_with_generic_neighbor(monkeypatch):
    _stub_hunspell(monkeypatch, {"gaskt": ("gasket", "gask")})

    suggestions = ocr_correction.suggest_ocr_corrections(
        "GASKT", confidence=0.50, dictionary_language="en", dictionary_domains=("procurement",)
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "GASKET"


def test_custom_dictionary_winner_keeps_request_dictionary_source(monkeypatch):
    _stub_hunspell(monkeypatch, {"widgtt": ("widget", "widow")})

    suggestions = ocr_correction.suggest_ocr_corrections(
        "WIDGTT", confidence=0.55, dictionary_terms=["widget"], dictionary_language="auto"
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "WIDGET"
    assert suggestions[0]["dictionary_source"] == "provided_dictionary"


def test_domain_lexicon_beats_noisy_hunspell_neighbors(monkeypatch):
    # Real Hunspell dictionaries may return many valid neighboring words.
    # The domain lexicon should disambiguate INVOICE from generic neighbors
    # without lowering the raw spelling threshold.
    _stub_hunspell(
        monkeypatch,
        {
            "involce": (
                "invoice", "involve", "involcs", "involves", "involute",
                "invoked", "involver", "invoiced",
            )
        },
    )

    suggestions = ocr_correction.suggest_ocr_corrections(
        "INVOlCE", confidence=0.62, dictionary_language="en",
        dictionary_domains=("invoice", "procurement", "shipping"),
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "INVOICE"
    assert suggestions[0]["candidate_source_tier"] == "domain"
    assert suggestions[0]["dictionary_source"] == "builtin_local_dictionary"
    assert suggestions[0]["requires_approval"] is True
    assert suggestions[0]["auto_applied"] is False


def test_ambiguous_domain_terms_are_still_rejected_with_hunspell_noise(monkeypatch):
    _stub_hunspell(
        monkeypatch,
        {"pengirimn": ("pengirim", "pengiriman", "pengiring", "pengirimin")},
    )

    suggestions = ocr_correction.suggest_ocr_corrections(
        "PENGIRIMN", confidence=0.55, dictionary_language="id",
        dictionary_domains=("shipping",),
    )

    assert suggestions == []


def test_custom_dictionary_candidate_can_use_two_ocr_edits_without_hunspell_override(monkeypatch):
    _stub_hunspell(monkeypatch, {"widgtt": ("widow", "widget", "widgit")})

    suggestions = ocr_correction.suggest_ocr_corrections(
        "WIDGTT", confidence=0.55, dictionary_terms=("widget", "gasket"),
        dictionary_language="en",
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "WIDGET"
    assert suggestions[0]["dictionary_source"] == "provided_dictionary"
    assert suggestions[0]["candidate_source_tier"] == "provided"


def test_hunspell_word_suggestion_is_available_without_request_dictionary(monkeypatch):
    # Hunspell is an independent language-wide source, not leaked state from a
    # previous request-scoped dictionary. A valid general word may be offered
    # even when the caller does not provide custom vocabulary.
    _stub_hunspell(monkeypatch, {"widgtt": ("widget",)})

    suggestions = ocr_correction.suggest_ocr_corrections(
        "WIDGTT", confidence=0.55, dictionary_language="en"
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "WIDGET"
    assert suggestions[0]["candidate_source_tier"] == "hunspell"
    assert suggestions[0]["requires_approval"] is True
    assert suggestions[0]["auto_applied"] is False
