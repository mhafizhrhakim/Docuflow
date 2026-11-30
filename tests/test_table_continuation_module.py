from __future__ import annotations

from types import SimpleNamespace

from backend.engine import table_extractor
from backend.engine.table_extraction import table_continuation


def _helpers():
    return {
        "_bbox_overlap_ratio": table_extractor._bbox_overlap_ratio,
        "_bbox_union": table_extractor._bbox_union,
        "_clean_cell": table_extractor._clean_cell,
        "_estimate_ocr_column_x_slope": table_extractor._estimate_ocr_column_x_slope,
        "_is_item_identifier": table_extractor._is_item_identifier,
        "_is_numeric_geometry_token": table_extractor._is_numeric_geometry_token,
        "_is_numeric_token": table_extractor._is_numeric_token,
        "_is_probable_column_header_line": table_extractor._is_probable_column_header_line,
        "_is_repeated_identifier_data_line": table_extractor._is_repeated_identifier_data_line,
        "_ocr_header_label_quality": table_extractor._ocr_header_label_quality,
        "_split_run_at_column_boundaries": table_extractor._split_run_at_column_boundaries,
        "_merge_adjacent_header_fragments": table_extractor._merge_adjacent_header_fragments,
    }


def test_broken_numeric_identifier_sequence_detects_gap_and_duplicate():
    services = table_continuation.build_table_continuation(_helpers())
    assert services["_table_has_broken_numeric_row_sequence"]({
        "rows": [["1", "A"], ["2", "B"], ["5", "C"], ["6", "D"]],
    }) is True
    assert services["_table_has_broken_numeric_row_sequence"]({
        "rows": [["1", "A"], ["2", "B"], ["3", "C"], ["4", "D"]],
    }) is False


def test_recovered_table_matching_uses_overlapping_row_geometry_not_only_table_box():
    services = table_continuation.build_table_continuation(_helpers())
    existing = {
        "source_bbox": [10, 10, 300, 300],
        "row_source_bboxes": [[20, 100, 280, 120], [20, 130, 280, 150], [20, 160, 280, 180]],
    }
    recovered = {
        "source_bbox": [250, 80, 500, 190],
        "row_source_bboxes": [[22, 101, 279, 119], [21, 131, 279, 149]],
    }
    assert services["_tables_share_recovered_row_geometry"](existing, recovered)


def test_recovered_table_matching_rejects_unrelated_rows():
    services = table_continuation.build_table_continuation(_helpers())
    existing = {"row_source_bboxes": [[20, 100, 280, 120], [20, 130, 280, 150]]}
    recovered = {"row_source_bboxes": [[20, 400, 280, 420], [20, 430, 280, 450]]}
    assert not services["_tables_share_recovered_row_geometry"](existing, recovered)


def test_header_fragment_merge_retains_source_geometry_for_attached_label():
    services = table_continuation.build_table_continuation(_helpers())
    primary_words = [[{"text": "Quantity", "x0": 100, "x1": 150}]]
    primary_line = {"y": 100}
    lines = [{
        "y": 110,
        "runs": [{"text": "Requested", "x0": 102, "x1": 148, "y0": 105, "y1": 115}],
    }]
    merged, boxes = services["_merge_adjacent_header_fragments"](
        ["Quantity"], primary_words, primary_line, lines, [], 600,
    )
    assert "Requested" in merged[0]
    assert boxes[0] == [[102.0, 105.0, 148.0, 115.0]]


def test_empty_or_invalid_page_input_returns_no_repeated_identifier_table():
    services = table_continuation.build_table_continuation(_helpers())
    page = SimpleNamespace(rect=SimpleNamespace(width=600, height=800))
    assert services["_extract_repeated_identifier_table"](page, []) == (None, None)


def test_legacy_facade_wrappers_call_module_services(monkeypatch):
    calls = []
    original_builder = table_continuation.build_table_continuation

    def fake_builder(helpers):
        calls.append(tuple(sorted(helpers)))
        return {
            "_table_has_broken_numeric_row_sequence": lambda table: True,
            "_tables_share_recovered_row_geometry": lambda *args, **kwargs: True,
            "_merge_adjacent_header_fragments": lambda *args: (["injected"], [[]]),
            "_extract_repeated_identifier_table": lambda page, lines: (None, None),
        }

    monkeypatch.setattr(table_continuation, "build_table_continuation", fake_builder)
    assert table_extractor._table_has_broken_numeric_row_sequence({}) is True
    assert table_extractor._tables_share_recovered_row_geometry({}, {}) is True
    assert table_extractor._merge_adjacent_header_fragments([], [], {}, [], [], 1)[0] == ["injected"]
    assert table_extractor._extract_repeated_identifier_table(object(), []) == (None, None)
    assert calls and "_clean_cell" in calls[0]
    monkeypatch.setattr(table_continuation, "build_table_continuation", original_builder)
