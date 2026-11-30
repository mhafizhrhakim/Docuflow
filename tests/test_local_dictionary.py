from __future__ import annotations

import pytest

from backend.engine.table_extraction.local_dictionary import (
    DICTIONARY_VERSION,
    get_local_dictionary_metadata,
    get_local_dictionary_terms,
    is_local_dictionary_word,
)
from backend.engine.table_extraction.ocr_correction import suggest_ocr_corrections


def test_auto_dictionary_combines_indonesian_and_english_terms():
    terms = get_local_dictionary_terms()

    assert "invoice" in terms
    assert "alamat" in terms
    assert "pengiriman" in terms
    assert "description" in terms
    assert tuple(sorted(set(terms))) == terms


def test_language_filter_returns_only_selected_language_vocabulary():
    english = get_local_dictionary_terms(language="en")
    indonesian = get_local_dictionary_terms(language="id")

    assert "invoice" in english
    assert "alamat" not in english
    assert "alamat" in indonesian
    assert "invoice" not in indonesian


def test_language_aliases_are_supported():
    assert get_local_dictionary_terms(language="english") == get_local_dictionary_terms(language="en")
    assert get_local_dictionary_terms(language="indonesian") == get_local_dictionary_terms(language="id")


def test_domain_filter_limits_domain_specific_vocabulary():
    procurement = get_local_dictionary_terms(language="en", domains=("procurement",))
    shipping = get_local_dictionary_terms(language="en", domains=("shipping",))
    invoice = get_local_dictionary_terms(language="en", domains=("invoice",))

    assert "gasket" in procurement
    assert "gasket" not in shipping
    assert "vessel" in shipping
    assert "vessel" not in invoice
    assert "invoice" in invoice


def test_additional_terms_are_request_scoped_and_do_not_mutate_bundled_terms():
    baseline = get_local_dictionary_terms(language="en")
    extended = get_local_dictionary_terms(
        language="en", additional_terms=["HafizhTerm", "custom", "1234", "two words"]
    )

    assert "hafizhterm" not in baseline
    assert "hafizhterm" in extended
    assert "custom" in extended
    assert "1234" not in extended
    assert "two words" not in extended
    assert "hafizhterm" not in get_local_dictionary_terms(language="en")


def test_exact_lookup_is_case_insensitive_and_does_not_fuzzy_match():
    assert is_local_dictionary_word("INVOICE")
    assert is_local_dictionary_word("pengiriman", language="id")
    assert not is_local_dictionary_word("invo1ce")
    assert not is_local_dictionary_word("")


def test_local_dictionary_metadata_is_versioned_and_offline():
    metadata = get_local_dictionary_metadata()

    assert metadata["version"] == DICTIONARY_VERSION
    assert metadata["languages"] == ["id", "en"]
    assert metadata["external_network_required"] is False
    assert metadata["first_time_dictionary_setup_network_required"] is True
    assert metadata["runtime_network_required"] is False
    assert metadata["term_count"] > 100
    assert metadata["source"] == "docuflow_curated_business_domain_lexicon"
    assert metadata["coverage"] == "curated_domain_vocabulary_complemented_by_hunspell"
    assert metadata["language_term_counts"]["en"] >= 850
    assert metadata["language_term_counts"]["id"] >= 500


def test_invalid_language_and_domain_fail_clearly():
    with pytest.raises(ValueError, match="language"):
        get_local_dictionary_terms(language="fr")
    with pytest.raises(ValueError, match="domain"):
        get_local_dictionary_terms(domains=("legal",))


def test_ocr_correction_uses_selected_local_language_dictionary():
    suggestions = suggest_ocr_corrections(
        "PENGIRIMANN",
        confidence=0.50,
        dictionary_language="id",
        dictionary_domains=("shipping",),
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "PENGIRIMAN"
    assert suggestions[0]["dictionary_source"] == "builtin_local_dictionary"


def test_ocr_correction_uses_selected_domain_vocabulary():
    suggestions = suggest_ocr_corrections(
        "GASKT",
        confidence=0.50,
        dictionary_language="en",
        dictionary_domains=("procurement",),
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "GASKET"


def test_custom_dictionary_still_overrides_bundled_dictionary():
    suggestions = suggest_ocr_corrections(
        "WIDGTT",
        confidence=0.55,
        dictionary_terms=["widget"],
        dictionary_language="id",
        dictionary_domains=("invoice",),
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "WIDGET"
    assert suggestions[0]["dictionary_source"] == "provided_dictionary"


def test_invalid_language_is_reported_by_correction_engine():
    with pytest.raises(ValueError, match="language"):
        suggest_ocr_corrections("INVOlCE", confidence=0.4, dictionary_language="fr")


@pytest.mark.parametrize(
    ("word", "language", "domain", "expected"),
    [
        ("DESCRIPTON", "en", "invoice", "DESCRIPTION"),
        ("QUANITY", "en", "procurement", "QUANTITY"),
        ("CONSIGNEA", "en", "shipping", "CONSIGNEE"),
        ("SHIPPMENT", "en", "shipping", "SHIPMENT"),
        ("PEMBAYRAN", "id", "invoice", "PEMBAYARAN"),
        ("PENAWARN", "id", "procurement", "PENAWARAN"),
        ("SPESIFIKAS", "id", "procurement", "SPESIFIKASI"),
    ],
)
def test_extended_domain_lexicon_supports_common_ocr_typos(word, language, domain, expected):
    suggestions = suggest_ocr_corrections(
        word, confidence=0.55, dictionary_language=language, dictionary_domains=(domain,)
    )
    assert suggestions
    assert suggestions[0]["suggestion"] == expected
    assert suggestions[0]["requires_approval"] is True
    assert suggestions[0]["auto_applied"] is False


def test_ambiguous_indonesian_sender_vs_shipping_term_is_not_forced():
    suggestions = suggest_ocr_corrections(
        "PENGIRIMN", confidence=0.55, dictionary_language="id", dictionary_domains=("shipping",)
    )
    assert suggestions == []


def test_domain_lexicon_covers_accounting_and_engineering_terms():
    invoice_terms = get_local_dictionary_terms(language="en", domains=("invoice",))
    procurement_terms = get_local_dictionary_terms(language="en", domains=("procurement",))
    assert {"accrual", "receivable", "reconciliation", "withholding"}.issubset(invoice_terms)
    assert {"gasket", "compressor", "specification", "tolerance"}.issubset(procurement_terms)
