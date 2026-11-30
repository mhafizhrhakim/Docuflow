from __future__ import annotations

import pytest

from backend.engine.table_extraction.hunspell_adapter import (
    get_hunspell_dictionary_status,
    get_hunspell_suggestions,
    is_hunspell_word,
)


def _require_locale(locale: str):
    status = get_hunspell_dictionary_status()
    if not status["engine_available"]:
        pytest.skip("Spylls is not installed; run pip install -r backend/requirements.txt")
    if not status["dictionaries"].get(locale, {}).get("loaded"):
        pytest.skip("Hunspell dictionary files are not installed; run scripts/install-hunspell-dictionaries.ps1")


def test_indonesian_affix_forms_are_recognized():
    _require_locale("id_ID")
    for word in ("baca", "membaca", "dibaca", "bacaan", "pembacaan", "mengirim", "pengiriman"):
        assert is_hunspell_word(word, language="id"), f"Expected Indonesian Hunspell lookup to accept {word!r}"


def test_english_us_affix_forms_are_recognized():
    _require_locale("en_US")
    for word in ("receive", "received", "receiving", "companies", "payments"):
        assert is_hunspell_word(word, language="en_us"), f"Expected en_US Hunspell lookup to accept {word!r}"


def test_hunspell_produces_ocr_candidate_from_english_dictionary():
    _require_locale("en_US")
    candidates = get_hunspell_suggestions("involce", language="en_us", max_suggestions=16)
    assert "invoice" in candidates


def test_integrated_ocr_correction_uses_domain_evidence_with_real_hunspell():
    _require_locale("en_US")
    from backend.engine.table_extraction.ocr_correction import (
        suggest_ocr_corrections,
        suggest_table_cell_corrections,
    )

    # Verify the actual installed dictionaries produce the disputed OCR token
    # as a suggestion, and that domain-aware ranking selects INVOICE rather
    # than discarding it among generic Hunspell neighbors.
    assert not is_hunspell_word("involce", language="en_us")
    assert "invoice" in get_hunspell_suggestions("involce", language="en_us")

    direct = suggest_ocr_corrections(
        "INVOlCE", confidence=0.62, dictionary_language="auto"
    )
    assert direct
    assert direct[0]["suggestion"] == "INVOICE"
    assert direct[0]["dictionary_source"] == "builtin_local_dictionary"

    table = {
        "headers": ["DESCRIPTION"],
        "cell_ocr_data": [[{
            "raw_text": "INVOlCE",
            "confidence": 0.62,
            "source_bbox": [10, 20, 100, 35],
            "final_value": "INVOlCE",
        }]],
    }
    table_results = suggest_table_cell_corrections(table)
    assert len(table_results) == 1
    assert table_results[0]["suggestions"][0]["suggestion"] == "INVOICE"
