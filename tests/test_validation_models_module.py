from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from backend.engine.table_extraction.models import PageExtractionResult, TableResult
from backend.engine.table_extraction.validation import (
    _annotate_ocr_table_review,
    _attach_ocr_cell_evidence,
    _attach_native_cell_evidence,
    _ocr_cell_evidence,
    _ocr_confidence_for_bbox,
    validate_table_structure,
)
from backend.engine.table_extractor import (
    _annotate_ocr_table_review as legacy_annotate_ocr_table_review,
    _attach_ocr_cell_evidence as legacy_attach_ocr_cell_evidence,
    _attach_native_cell_evidence as legacy_attach_native_cell_evidence,
    _ocr_cell_evidence as legacy_ocr_cell_evidence,
    _ocr_confidence_for_bbox as legacy_ocr_confidence_for_bbox,
    validate_table_structure as legacy_validate_table_structure,
)


def test_validation_helpers_remain_available_from_legacy_extractor_facade():
    assert legacy_annotate_ocr_table_review is _annotate_ocr_table_review
    assert legacy_attach_ocr_cell_evidence is _attach_ocr_cell_evidence
    assert legacy_attach_native_cell_evidence is _attach_native_cell_evidence
    assert legacy_ocr_cell_evidence is _ocr_cell_evidence
    assert legacy_ocr_confidence_for_bbox is _ocr_confidence_for_bbox
    assert legacy_validate_table_structure is validate_table_structure


def test_models_are_typeddict_contracts_without_changing_dict_runtime_shape():
    table: TableResult = {
        "headers": ["Item", "Qty"],
        "rows": [["A", "2"]],
        "row_count": 1,
        "column_count": 2,
    }
    page_result: PageExtractionResult = {
        "status": "table_found",
        "tables": [table],
        "source_table_count": 1,
    }
    assert isinstance(table, dict)
    assert isinstance(page_result, dict)


def test_validate_table_structure_reports_row_width_mismatch_without_mutating_input():
    table = {
        "headers": ["Item", "Qty", "Unit"],
        "column_count": 3,
        "rows": [["A", "2", "PCE"], ["B", "4"]],
        "row_count": 2,
    }
    before = deepcopy(table)

    findings = validate_table_structure(table)

    assert any(item["code"] == "row_width_mismatch" for item in findings)
    assert all("path" in item and "message" in item for item in findings)
    assert table == before


def test_validate_table_structure_accepts_valid_headerless_continuation_rows():
    table = {
        "headers": [],
        "column_count": 3,
        "rows": [["3", "2 PCE", "Valve"], ["4", "1 PCE", "Pump"]],
        "row_count": 2,
    }

    assert validate_table_structure(table) == []


def test_validate_table_structure_reports_misaligned_row_metadata():
    table = {
        "headers": ["Item", "Qty"],
        "column_count": 2,
        "rows": [["A", "2"], ["B", "1"]],
        "row_count": 2,
        "row_source_bboxes": [[0.0, 0.0, 10.0, 10.0]],
    }

    findings = validate_table_structure(table)

    assert [item["code"] for item in findings] == ["row_metadata_length_mismatch"]


def test_ocr_cell_evidence_and_confidence_keep_existing_semantics():
    page = SimpleNamespace(items=[
        {"text": "VALVE", "raw_text": "VALVE.", "confidence": 0.92,
         "x0": 1, "y0": 1, "x1": 8, "y1": 5},
    ])
    bbox = [0, 0, 10, 10]

    evidence = _ocr_cell_evidence(page, bbox, "VALVE.")

    assert evidence["raw_text"] == "VALVE."
    assert evidence["status"] == "recognized"
    assert evidence["confidence"] == 0.92
    assert _ocr_confidence_for_bbox(page, bbox) == 0.92


def test_native_cell_word_evidence_uses_source_words_and_keeps_confidence_unknown():
    class NativePage:
        number = 1
        def get_text(self, mode, sort=True):
            assert mode == "words"
            return [
                (5, 5, 35, 15, "Invoice", 0, 0, 0),
                (55, 5, 80, 15, "20", 0, 0, 1),
                (45, 5, 55, 15, "AMBIG", 0, 0, 2),
            ]

    table = {
        "headers": ["Description", "Qty"],
        "rows": [["Invoice", "20"]],
        "column_count": 2,
        "cell_source_bboxes": [[[0, 0, 45, 20], [55, 0, 100, 20]]],
    }
    _attach_native_cell_evidence(NativePage(), table)

    evidence = table["cell_word_evidence"]
    assert evidence[0][0]["raw_text"] == "Invoice"
    assert evidence[0][1]["raw_text"] == "20"
    assert evidence[0][0]["words"][0]["source_method"] == "native_pdf"
    assert evidence[0][0]["words"][0]["page_number"] == 2
    assert evidence[0][0]["confidence"] is None
    assert table["cell_ocr_data"] is evidence
