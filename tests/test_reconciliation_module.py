from __future__ import annotations

from backend.engine import table_extractor
from backend.engine.table_extraction import reconciliation


def test_reconciliation_primitives_are_exposed_from_dedicated_module() -> None:
    assert callable(reconciliation._merge_native_row_fragments)
    assert callable(reconciliation._reconcile_overlapping_row_fragments)
    assert callable(reconciliation._append_source_continuations_to_rows)


def test_legacy_table_extractor_names_remain_compatible() -> None:
    names = (
        "_merge_native_row_fragments",
        "_reconcile_overlapping_row_fragments",
        "_append_source_continuations_to_rows",
        "_find_matching_table_row",
        "_row_token_coverage",
    )
    for name in names:
        assert getattr(table_extractor, name) is getattr(reconciliation, name)


def test_row_token_coverage_supports_fragment_to_reconstructed_row_direction() -> None:
    fragment = ["195", "2", "PCE", 'ACTUATOR 8"']
    reconstructed = ["195", "2", "PCE", 'ACTUATOR 8" Center Handle Actuator']
    assert reconciliation._row_token_coverage(fragment, reconstructed) == 1.0


def test_rows_share_identifier_and_multiple_numeric_values() -> None:
    source = ["195", "2 PCE", '8"', "12.50"]
    target = ["195", "2 PCE", '8 inch actuator', "12.50 USD"]
    assert reconciliation._rows_share_identifier_and_numeric_values(source, target)


def test_table_row_boxes_preserves_missing_geometry_slots() -> None:
    table = {
        "rows": [["1", "A"], ["2", "B"]],
        "row_source_bboxes": [[1, 2, 3, 4]],
    }
    assert reconciliation._table_row_boxes(table) == [[1.0, 2.0, 3.0, 4.0], None]
