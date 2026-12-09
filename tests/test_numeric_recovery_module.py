from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from backend.engine import table_extractor
from backend.engine.table_extraction import numeric_recovery
from backend.engine.table_extraction.text_utils import (
    _OCR_NUMERIC_EDGE_QUOTES,
    _clean_cell,
    _is_numeric_token,
    _ocr_numeric_recovery_candidate,
)
from backend.engine.table_extraction.validation import _ocr_confidence_for_bbox


def _helpers():
    return {
        "_OCR_NUMERIC_EDGE_QUOTES": _OCR_NUMERIC_EDGE_QUOTES,
        "_bbox_overlap_ratio": table_extractor._bbox_overlap_ratio,
        "_clean_cell": _clean_cell,
        "_is_numeric_token": _is_numeric_token,
        "_ocr_confidence_for_bbox": _ocr_confidence_for_bbox,
        "_ocr_numeric_recovery_candidate": _ocr_numeric_recovery_candidate,
        "_stamp_numeric_crop_bbox_from_ocr_lanes": lambda *args: None,
        "_stamp_numeric_cell_crop_bbox": lambda *args: None,
        "_read_stamp_occluded_numeric_value": lambda *args: None,
        "_parse_arithmetic_numeric_cell": lambda value: None,
        "_format_recovered_decimal": lambda value: str(value),
    }


def test_arithmetic_parser_accepts_unambiguous_grouping_and_parentheses():
    services = numeric_recovery.build_numeric_recovery(_helpers())
    parse = services["_parse_arithmetic_numeric_cell"]
    assert parse("1,234.50") == Decimal("1234.50")
    assert parse("1,234") == Decimal("1234")
    assert parse("(25.75)") == Decimal("-25.75")
    assert parse("1,23") is None
    assert parse("date-01") is None


def test_recovered_decimal_format_is_stable_without_trailing_zero_noise():
    services = numeric_recovery.build_numeric_recovery(_helpers())
    format_value = services["_format_recovered_decimal"]
    assert format_value(Decimal("12.000")) == "12"
    assert format_value(Decimal("12.3400")) == "12.34"


def test_numeric_lane_normalization_keeps_original_value_in_review_issue():
    page = SimpleNamespace(ocr_word_count=1)
    table = {
        "column_count": 1,
        "rows": [["O5"], ["10"], ["20"], ["30"], ["40"]],
        "cell_source_bboxes": [
            [[0, index * 10, 20, index * 10 + 8]] for index in range(5)
        ],
    }
    # The production confidence helper accepts positioned OCR words; replace it
    # with a deterministic value so this fixture does not need an OCR engine.
    helpers = _helpers()
    helpers["_ocr_confidence_for_bbox"] = lambda page, bbox: 0.99
    services = numeric_recovery.build_numeric_recovery(helpers)
    services["_normalize_confusable_numeric_ocr_cells"](page, table)
    assert table["rows"][0][0] == "05"
    issue = next(item for item in table["review_issues"] if item["code"] == "ocr_numeric_confusable_normalized")
    assert issue["raw_text"] == "O5"
    assert issue["normalized_text"] == "05"
    assert table["review_required"] is True


def test_numeric_lane_normalization_does_not_guess_without_source_bbox():
    helpers = _helpers()
    helpers["_ocr_confidence_for_bbox"] = lambda page, bbox: 0.99
    services = numeric_recovery.build_numeric_recovery(helpers)
    table = {"column_count": 1, "rows": [["O5"], ["10"], ["20"], ["30"], ["40"]]}
    services["_normalize_confusable_numeric_ocr_cells"](SimpleNamespace(ocr_word_count=1), table)
    assert table["rows"][0][0] == "O5"
    assert not table.get("review_issues")


def test_facade_numeric_parser_wrapper_resolves_live_module_services(monkeypatch):
    seen = []
    def fake_build(helpers):
        seen.append(helpers)
        return {name: (lambda value: Decimal("7")) for name in (
            "_parse_arithmetic_numeric_cell",
        )}

    monkeypatch.setattr(numeric_recovery, "build_numeric_recovery", fake_build)
    assert table_extractor._parse_arithmetic_numeric_cell("anything") == Decimal("7")
    assert seen and "_clean_cell" in seen[0]


def test_native_digital_stamp_overlap_is_review_only_and_never_rewrites_cells(monkeypatch):
    import backend.engine.ocr_adapter as adapter

    recovery_calls = []
    helpers = _helpers()
    helpers["_read_stamp_occluded_numeric_value"] = lambda *args: recovery_calls.append(args) or {
        "text": "999", "confidence": 0.99, "crop_bbox": [0, 0, 10, 10],
    }
    monkeypatch.setattr(adapter, "get_page_stamp_regions", lambda _page: [[0, 0, 40, 40]])
    page = SimpleNamespace(ocr_word_count=0, items=[])
    original_rows = [[str(value)] for value in ("12", "14", "16", "18", "20")]
    table = {
        "column_count": 1,
        "rows": [list(row) for row in original_rows],
        "cell_source_bboxes": [[[2, 2, 30, 14]] for _ in original_rows],
        "row_source_bboxes": [[0, 0, 40, 18] for _ in original_rows],
    }

    services = numeric_recovery.build_numeric_recovery(helpers)
    services["_annotate_colored_stamp_overlaps"](page, table)

    assert table["rows"] == original_rows
    assert recovery_calls == []
    assert table["review_required"] is True
    issue = next(item for item in table["review_issues"] if item["code"] == "possible_colored_stamp_overlap")
    assert issue["stamp_bbox"] == [0, 0, 40, 40]
