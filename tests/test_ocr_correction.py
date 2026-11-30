from __future__ import annotations

from copy import deepcopy

from backend.engine.table_extraction.ocr_correction import (
    suggest_ocr_corrections,
    suggest_table_cell_corrections,
)


def test_low_confidence_invoice_word_gets_non_destructive_suggestion():
    raw = "INVOlCE"
    suggestions = suggest_ocr_corrections(raw, confidence=0.62)

    assert suggestions
    assert suggestions[0]["original"] == "INVOlCE"
    assert suggestions[0]["suggestion"] == "INVOICE"
    assert suggestions[0]["requires_approval"] is True
    assert suggestions[0]["auto_applied"] is False
    assert raw == "INVOlCE"


def test_high_confidence_text_is_not_second_guessed():
    assert suggest_ocr_corrections("INVOlCE", confidence=0.98) == []


def test_unknown_confidence_uses_stricter_matching_threshold():
    assert suggest_ocr_corrections("INVOlCE") == []


def test_numeric_and_mixed_alphanumeric_tokens_are_preserved():
    value = "INV0ICE PO-2026 ABC123 1,250.00"
    assert suggest_ocr_corrections(value, confidence=0.40) == []


def test_identifier_and_quantity_contexts_are_never_suggested():
    for context in ("Invoice No", "Part Code", "Q'TY", "Unit", "Serial Number"):
        assert suggest_ocr_corrections(
            "INVOlCE", confidence=0.30, column_context=context
        ) == []


def test_exact_dictionary_words_are_not_suggested():
    assert suggest_ocr_corrections("INVOICE", confidence=0.20) == []


def test_custom_dictionary_is_supported_without_mutable_global_state(monkeypatch):
    # Isolate the request-scoped dictionary contract from the independent
    # Hunspell vocabulary. "widget" is a valid English word and may therefore
    # be suggested by an installed Hunspell dictionary even when no custom
    # terms are supplied. Disable that independent source here so this test
    # proves that the caller-provided terms do not leak into the next request.
    from backend.engine.table_extraction import ocr_correction

    monkeypatch.setattr(ocr_correction, "is_hunspell_available", lambda _language="auto": False)
    monkeypatch.setattr(ocr_correction, "is_hunspell_word", lambda _word, language="auto": False)
    monkeypatch.setattr(
        ocr_correction,
        "get_hunspell_suggestions",
        lambda _word, language="auto", max_suggestions=16: (),
    )

    suggestions = suggest_ocr_corrections(
        "WIDGTT", confidence=0.55, dictionary_terms=["widget", "gasket"]
    )
    assert suggestions and suggestions[0]["suggestion"] == "WIDGET"
    assert suggestions[0]["dictionary_source"] == "provided_dictionary"
    assert suggest_ocr_corrections("WIDGTT", confidence=0.55) == []


def test_table_suggestions_use_cell_evidence_and_do_not_mutate_table():
    table = {
        "headers": ["DESCRIPTION", "Q'TY"],
        "rows": [["INVOICE", "20"]],
        "cell_ocr_data": [[
            {
                "raw_text": "INVOlCE",
                "confidence": 0.62,
                "source_bbox": [10, 20, 100, 35],
                "final_value": "INVOlCE",
            },
            {
                "raw_text": "2O",
                "confidence": 0.40,
                "source_bbox": [110, 20, 130, 35],
                "final_value": "20",
            },
        ]],
    }
    original = deepcopy(table)

    results = suggest_table_cell_corrections(table)

    assert len(results) == 1
    assert results[0]["row_index"] == 0
    assert results[0]["column_index"] == 0
    assert results[0]["suggestions"][0]["suggestion"] == "INVOICE"
    assert table == original


def test_table_without_cell_evidence_returns_no_suggestions():
    assert suggest_table_cell_corrections({"headers": ["DESCRIPTION"], "rows": [["INVOlCE"]]}) == []


def test_empty_or_invalid_inputs_are_safe():
    assert suggest_ocr_corrections("") == []
    assert suggest_ocr_corrections("123456", confidence=0.2) == []
    assert suggest_ocr_corrections("INVOlCE", confidence=0.2, max_suggestions=0) == []


def test_table_suggestions_use_per_word_confidence_over_cell_average():
    table = {
        "headers": ["DESCRIPTION"],
        "cell_ocr_data": [[{
            "raw_text": "ITEM INVOlCE",
            "confidence": 0.97,
            "words": [
                {"text": "ITEM", "confidence": 0.99, "source_bbox": [1, 1, 20, 10]},
                {"text": "INVOlCE", "confidence": 0.40, "source_bbox": [22, 1, 80, 10]},
            ],
            "source_bbox": [1, 1, 80, 10],
            "final_value": "ITEM INVOlCE",
        }]],
    }

    results = suggest_table_cell_corrections(table)

    assert len(results) == 1
    suggestion = results[0]["suggestions"][0]
    assert suggestion["original"] == "INVOlCE"
    assert suggestion["suggestion"] == "INVOICE"
    assert suggestion["confidence"] == 0.40
    assert suggestion["start"] == 5
    assert suggestion["end"] == 12


def test_high_confidence_word_is_not_suggested_even_if_cell_average_is_low():
    table = {
        "headers": ["DESCRIPTION"],
        "cell_ocr_data": [[{
            "raw_text": "INVOlCE",
            "confidence": 0.30,
            "words": [{"text": "INVOlCE", "confidence": 0.99}],
            "final_value": "INVOlCE",
        }]],
    }
    assert suggest_table_cell_corrections(table) == []


def test_dictionary_generator_is_reusable_across_words_in_a_table():
    table = {
        "headers": ["DESCRIPTION"],
        "cell_ocr_data": [[{
            "raw_text": "INVOlCE DESCRIPTON",
            "confidence": 0.40,
            "words": [
                {"text": "INVOlCE", "confidence": 0.40},
                {"text": "DESCRIPTON", "confidence": 0.40},
            ],
        }]],
    }
    terms = (term for term in ["invoice", "description"])
    results = suggest_table_cell_corrections(table, dictionary_terms=terms)

    assert len(results) == 1
    assert [item["suggestion"] for item in results[0]["suggestions"]] == [
        "INVOICE", "DESCRIPTION"
    ]


def test_user_approved_correction_is_reused_only_in_matching_column_context():
    accepted_rules = [{
        "original": "INVOlCE",
        "suggestion": "INVOICE",
        "column_context": "DESCRIPTION",
        "language": "en",
        "domains": ["invoice"],
    }]
    matching = suggest_ocr_corrections(
        "INVOlCE", confidence=0.62, column_context="DESCRIPTION",
        accepted_corrections=accepted_rules,
    )
    assert len(matching) == 1
    assert matching[0]["suggestion"] == "INVOICE"
    assert matching[0]["dictionary_source"] == "user_approved_correction_library"
    assert matching[0]["requires_approval"] is True
    assert matching[0]["auto_applied"] is False

    wrong_context = suggest_ocr_corrections(
        "INVOlCE", confidence=0.62, column_context="VESSEL",
        accepted_corrections=accepted_rules,
    )
    assert not any(item["dictionary_source"] == "user_approved_correction_library" for item in wrong_context)


def test_user_approved_corrections_do_not_override_protected_columns_or_high_confidence():
    accepted_rules = [{
        "original": "INVOlCE",
        "suggestion": "INVOICE",
        "column_context": "DESCRIPTION",
    }]
    assert suggest_ocr_corrections(
        "INVOlCE", confidence=0.4, column_context="Q'TY",
        accepted_corrections=accepted_rules,
    ) == []
    assert suggest_ocr_corrections(
        "INVOlCE", confidence=0.98, column_context="DESCRIPTION",
        accepted_corrections=accepted_rules,
    ) == []


def test_conflicting_user_approved_rules_are_not_guessed():
    accepted_rules = [
        {"original": "INVOlCE", "suggestion": "INVOICE", "column_context": "DESCRIPTION"},
        {"original": "INVOlCE", "suggestion": "INVOICES", "column_context": "DESCRIPTION"},
    ]
    suggestions = suggest_ocr_corrections(
        "INVOlCE", confidence=0.4, column_context="DESCRIPTION",
        accepted_corrections=accepted_rules,
    )
    assert not any(item["dictionary_source"] == "user_approved_correction_library" for item in suggestions)


def test_table_suggestions_use_document_wide_frequency_without_mutating_evidence():
    table = {
        "headers": ["DESCRIPTION"],
        "cell_word_evidence": [[{
            "raw_text": "INVOlCE",
            "source_method": "rapidocr",
            "words": [{
                "text": "INVOlCE",
                "confidence": 0.62,
                "source_bbox": [10, 20, 70, 34],
                "source_method": "rapidocr",
            }],
        }]],
    }
    original = deepcopy(table)
    results = suggest_table_cell_corrections(
        table,
        document_term_frequency={"invoice": 4, "unrelated": 900},
    )

    assert results[0]["suggestions"][0]["supporting_evidence"]["document_repeat_count"] == 4
    assert table == original


def test_hunspell_inflected_word_is_treated_as_valid(monkeypatch):
    from backend.engine.table_extraction import ocr_correction

    monkeypatch.setattr(ocr_correction, "is_hunspell_available", lambda _language="auto": True)
    monkeypatch.setattr(
        ocr_correction,
        "is_hunspell_word",
        lambda word, language="auto": word.casefold() in {"membaca", "pembacaan"},
    )

    assert suggest_ocr_corrections(
        "PEMBACAAN", confidence=0.35, dictionary_language="id"
    ) == []


def test_hunspell_suggestions_join_symspell_candidates_without_auto_applying(monkeypatch):
    from backend.engine.table_extraction import ocr_correction

    monkeypatch.setattr(ocr_correction, "is_hunspell_available", lambda _language="auto": True)
    monkeypatch.setattr(ocr_correction, "is_hunspell_word", lambda _word, language="auto": False)
    monkeypatch.setattr(
        ocr_correction,
        "get_hunspell_suggestions",
        lambda _word, language="auto", max_suggestions=16: ("invoice",),
    )

    suggestions = suggest_ocr_corrections(
        "INVOlCE", confidence=0.62, dictionary_terms=["unrelated"],
        dictionary_language="en",
    )

    assert suggestions
    assert suggestions[0]["suggestion"] == "INVOICE"
    assert suggestions[0]["dictionary_source"] == "hunspell+symspell+provided_dictionary"
    assert suggestions[0]["requires_approval"] is True
    assert suggestions[0]["auto_applied"] is False
