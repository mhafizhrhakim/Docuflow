from backend.engine.table_extraction.word_evidence import (
    document_dictionary_frequency,
    get_cell_evidence_rows,
    iter_table_words,
)


def test_canonical_word_evidence_is_preferred_with_legacy_fallback():
    canonical = [[{"raw_text": "invoice", "words": [{"text": "invoice", "source_method": "native_pdf"}]}]]
    table = {"cell_word_evidence": canonical, "cell_ocr_data": [[{"raw_text": "legacy"}]]}
    assert get_cell_evidence_rows(table) is canonical
    assert get_cell_evidence_rows({"cell_ocr_data": canonical}) is canonical


def test_word_normalization_preserves_native_source_bbox_and_cell_position():
    table = {
        "source_page": 3,
        "table_index": 2,
        "cell_word_evidence": [[{
            "raw_text": "Invoice received",
            "source_bbox": [10, 20, 100, 35],
            "source_method": "native_pdf",
            "words": [{"text": "Invoice", "confidence": None, "source_bbox": [10, 20, 40, 35], "source_method": "native_pdf"}],
        }]],
    }
    words = list(iter_table_words(table))
    assert len(words) == 1
    assert words[0]["text"] == "Invoice"
    assert words[0]["source_method"] == "native_pdf"
    assert words[0]["page_number"] == 3
    assert words[0]["row_index"] == 0
    assert words[0]["column_index"] == 0
    assert words[0]["source_bbox"] == [10.0, 20.0, 40.0, 35.0]


def test_document_repetition_frequency_counts_only_exact_known_terms():
    table = {
        "cell_word_evidence": [
            [{"raw_text": "invoice invoice INV0ICE", "words": [
                {"text": "invoice"}, {"text": "invoice"}, {"text": "INV0ICE"},
            ]}],
        ],
    }
    assert document_dictionary_frequency(table, {"invoice"})["invoice"] == 2
