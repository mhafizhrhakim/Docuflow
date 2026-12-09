"""Focused tests for the extracted parent/child context module."""
from types import SimpleNamespace

from backend.engine.table_extraction import parent_child
from backend.engine.table_extractor import (
    _attach_parent_item_context,
    _infer_context_column_index,
    _infer_item_identifier_column_index,
    _infer_text_column_index,
    _is_compact_item_identifier,
)


def _sample_table():
    return {
        "column_count": 5,
        "headers": ["", "", "", "", ""],
        "rows": [
            ["2.1", "2 sets", "Main valve soft parts sets", "320,000", "640,000"],
            ["2.2", "2 sets", "Pilot valve soft parts sets", "160,000", "320,000"],
        ],
        "source_bbox": [40, 140, 450, 260],
        "row_source_bboxes": [[40, 200, 450, 220], [40, 240, 450, 260]],
        "cell_source_bboxes": [
            [[40, 200, 52, 212], [70, 200, 96, 212], [120, 200, 270, 212], [320, 200, 360, 212], [400, 200, 450, 212]],
            [[40, 240, 52, 252], [70, 240, 96, 252], [120, 240, 278, 252], [320, 240, 360, 252], [400, 240, 450, 252]],
        ],
    }


def test_parent_child_helpers_are_available_from_new_module_and_legacy_facade():
    for name in (
        "_attach_parent_item_context",
        "_attach_pre_row_context",
        "_attach_repeated_numeric_parent_context",
        "_infer_context_column_index",
        "_infer_item_identifier_column_index",
        "_infer_text_column_index",
    ):
        assert getattr(parent_child, name) is getattr(__import__("backend.engine.table_extractor", fromlist=[name]), name)


def test_identifier_and_description_lanes_are_inferred_from_content_and_geometry():
    table = _sample_table()
    assert parent_child._table_column_count_for_context(table) == 5
    assert parent_child._infer_item_identifier_column_index(table) == 0
    assert parent_child._infer_text_column_index(table) == 2
    assert parent_child._infer_context_column_index(table, [120, 150, 290, 165]) == 2
    assert parent_child._table_column_geometry(table)[0] == (40.0, 52.0)


def test_compact_identifier_normalization_remains_generic():
    assert _is_compact_item_identifier("2.1")
    assert _is_compact_item_identifier("AB-42")
    assert not _is_compact_item_identifier("Main valve assembly")


def test_legacy_imports_retain_same_helpers_after_extraction():
    assert _infer_item_identifier_column_index(_sample_table()) == 0
    assert _infer_text_column_index(_sample_table()) == 2
    assert _infer_context_column_index(_sample_table(), [120, 150, 290, 165]) == 2
