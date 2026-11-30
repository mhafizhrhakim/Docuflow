from __future__ import annotations

from types import SimpleNamespace

from backend.engine import table_extractor
from backend.engine.table_extraction import summary_extraction
from backend.engine.table_extraction.text_utils import _MONEY_TOKEN_RE, _clean_cell


def _helpers():
    return {
        "_MONEY_TOKEN_RE": _MONEY_TOKEN_RE,
        "_clean_cell": _clean_cell,
        "_word_runs_on_visual_baselines": lambda page: [],
        "_bbox_intersects": table_extractor._bbox_intersects,
        "_bbox_overlap_ratio": table_extractor._bbox_overlap_ratio,
        "_is_item_identifier": table_extractor._is_item_identifier,
    }


def test_currency_marker_classifier_handles_codes_and_symbols():
    services = summary_extraction.build_summary_extraction(_helpers())
    assert services["_is_currency_marker"]("(USD)") is True
    assert services["_is_currency_marker"]("€") is True
    assert services["_is_currency_marker"]("TOTAL") is False


def test_summary_candidates_preserve_original_amount_and_fold_currency_marker():
    page = SimpleNamespace(rect=SimpleNamespace(width=600), number=0)
    lines = [{
        "y": 120,
        "words": [
            {"y0": 115, "y1": 125}, {"y0": 115, "y1": 125},
            {"y0": 115, "y1": 125},
        ],
        "runs": [
            {"text": "Total Amount", "x0": 20, "x1": 110, "y0": 115, "y1": 125},
            {"text": "(USD)", "x0": 150, "x1": 185, "y0": 115, "y1": 125},
            {"text": "1,234.50", "x0": 420, "x1": 480, "y0": 115, "y1": 125},
        ],
    }]
    helpers = _helpers()
    helpers["_word_runs_on_visual_baselines"] = lambda page: lines
    services = summary_extraction.build_summary_extraction(helpers)
    found = services["_find_summary_candidates"](page)
    assert len(found) == 1
    assert found[0]["label"] == "Total Amount (USD)"
    assert found[0]["value"] == "1,234.50"
    assert found[0]["source_page"] == 1




def test_duplicate_header_suppression_only_checks_leading_rows():
    table = {
        "headers": ["Code", "Description"],
        "rows": [
            ["Code", "Description"], ["A-01", "Valve"],
            ["B-02", "Pump"], ["Code", "Description"],
        ],
        "row_source_bboxes": [
            [0, 0, 100, 10], [0, 10, 100, 20],
            [0, 20, 100, 30], [0, 30, 100, 40],
        ],
    }
    services = summary_extraction.build_summary_extraction(_helpers())
    services["_suppress_duplicate_ocr_header_rows"](table)
    assert table["rows"] == [
        ["A-01", "Valve"], ["B-02", "Pump"], ["Code", "Description"],
    ]
    assert table["duplicate_header_rows_removed"] == 1
    assert len(table["row_source_bboxes"]) == 3


def test_facade_wrappers_resolve_live_summary_module_services(monkeypatch):
    calls = []
    monkeypatch.setattr(
        summary_extraction, "build_summary_extraction",
        lambda helpers: {"_is_currency_marker": lambda value: calls.append((value, helpers)) or True,
                         "_find_summary_candidates": lambda page, lines=None: [],
                         "_detach_ocr_summary_candidates_from_item_rows": lambda *args: None,
                         "_suppress_duplicate_ocr_header_rows": lambda table: None},
    )
    assert table_extractor._is_currency_marker("XCU") is True
    assert calls and calls[0][0] == "XCU"
    assert "_clean_cell" in calls[0][1]


def test_duplicate_header_suppression_removes_collapsed_multi_cell_header_fragment():
    table = {
        "headers": ["NO.", "DESCRIPTION", "CODE", "Q'TY", "UNIT"],
        "rows": [
            ["", "NO.) DESCRIPTION", "", "", ""],
            ["68", "RULE SIX-FOLD WOODEN YELLOW", "A12", "1", "PCS"],
        ],
        "row_source_bboxes": [[0, 30, 500, 42], [0, 44, 500, 64]],
    }
    services = summary_extraction.build_summary_extraction(_helpers())
    services["_suppress_duplicate_ocr_header_rows"](table)
    assert table["rows"] == [["68", "RULE SIX-FOLD WOODEN YELLOW", "A12", "1", "PCS"]]
    assert table["row_count"] == 1
    assert table["duplicate_header_rows_removed"] == 1
    assert table["row_source_bboxes"] == [[0, 44, 500, 64]]


def test_duplicate_header_suppression_keeps_real_row_with_numeric_identifier_and_header_word():
    table = {
        "headers": ["ITEM", "DESCRIPTION", "QTY"],
        "rows": [["12", "ITEM DESCRIPTION PLATE", "1"]],
        "row_source_bboxes": [[0, 30, 300, 48]],
    }
    services = summary_extraction.build_summary_extraction(_helpers())
    services["_suppress_duplicate_ocr_header_rows"](table)
    assert table["rows"] == [["12", "ITEM DESCRIPTION PLATE", "1"]]
