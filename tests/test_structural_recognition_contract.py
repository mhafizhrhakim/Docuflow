from __future__ import annotations

from copy import deepcopy

from backend.engine.table_extraction.structural_recognition import annotate_table_structure


def _base_table():
    return {
        "source_page": 3,
        "table_index": 2,
        "headers": ["No.", "Description", "Qty"],
        "header_rows": [["No.", "Description", "Qty"]],
        "header_detected": True,
        "column_count": 3,
        "rows": [["1", "Valve assembly", "2"], ["2", "Gasket", "4"]],
        "row_source_bboxes": [[10, 90, 260, 110], [10, 130, 260, 150]],
        "cell_source_bboxes": [[None, None, None], [None, None, None]],
        "cell_ocr_data": [[
            {"status": "recognized", "confidence": 0.99, "source_bbox": [10, 90, 25, 110], "words": [{"text": "1", "confidence": 0.99, "source_bbox": [10, 90, 25, 110]}]},
            {"status": "recognized", "confidence": 0.91, "source_bbox": [30, 90, 190, 110], "words": [{"text": "Valve", "confidence": 0.91, "source_bbox": [30, 90, 70, 110]}]},
            {"status": "recognized", "confidence": 0.98, "source_bbox": [220, 90, 250, 110], "words": [{"text": "2", "confidence": 0.98, "source_bbox": [220, 90, 250, 110]}]},
        ], [
            {"status": "recognized", "confidence": 0.99, "source_bbox": [10, 130, 25, 150], "words": [{"text": "2", "confidence": 0.99, "source_bbox": [10, 130, 25, 150]}]},
            {"status": "recognized", "confidence": 0.91, "source_bbox": [30, 130, 190, 150], "words": [{"text": "Gasket", "confidence": 0.91, "source_bbox": [30, 130, 70, 150]}]},
            {"status": "recognized", "confidence": 0.98, "source_bbox": [220, 130, 250, 150], "words": [{"text": "4", "confidence": 0.98, "source_bbox": [220, 130, 250, 150]}]},
        ]],
        "row_continuations": [[], []],
        "row_continuation_evidence": [[], []],
        "context_rows": [],
        "row_parent_links": [],
        "review_issues": [],
    }


def test_structural_cells_expose_column_assignment_value_and_source_evidence():
    table = _base_table()
    original_rows = deepcopy(table["rows"])

    annotate_table_structure(table)

    first_cells = table["row_classifications"][0]["cells"]
    assert first_cells[1]["column_index"] == 1
    assert first_cells[1]["column_name"] == "Description"
    assert first_cells[1]["assignment_status"] == "mapped_by_header"
    assert first_cells[1]["value"] == "Valve assembly"
    assert first_cells[1]["source_bbox"] == [30.0, 90.0, 190.0, 110.0]
    assert first_cells[1]["bbox_source"] == "ocr_cell_evidence"
    assert first_cells[1]["ocr_words"][0]["text"] == "Valve"
    assert table["rows"] == original_rows
    assert table["structural_recognition"]["version"] == 1


def test_continuation_with_invalid_row_or_column_is_preserved_but_not_mislinked():
    table = _base_table()
    table["row_continuation_evidence"] = [
        [{"column_index": 1, "text": "valid continuation", "kind": "wrapped_continuation", "source_bbox": [30, 111, 180, 124]}],
        [{"column_index": 99, "text": "bad column", "kind": "wrapped_continuation", "source_bbox": [30, 151, 180, 164]}],
        [{"column_index": 1, "text": "orphan row", "kind": "wrapped_continuation", "source_bbox": [30, 165, 180, 178]}],
    ]

    annotate_table_structure(table)

    segments = table["continuation_segments"]
    assert segments[0]["attachment_status"] == "attached"
    assert segments[0]["row_number"] == 1
    assert segments[0]["column_name"] == "Description"
    assert segments[1]["attachment_status"] == "column_out_of_range"
    assert segments[1]["row_number"] == 2
    assert segments[1]["column_index"] is None
    assert segments[1]["source_column_index"] == 99
    assert segments[2]["attachment_status"] == "row_out_of_range"
    assert segments[2]["row_index"] is None
    assert segments[2]["row_number"] is None
    assert segments[2]["source_row_index"] == 2
    assert all(segment["review_required"] for segment in segments[1:])
    assert table["structural_review_required"] is True


def test_continuations_without_geometry_are_not_deduplicated_without_proof():
    table = _base_table()
    fragment = {"column_index": 1, "text": "same wording", "kind": "wrapped_continuation"}
    table["row_continuation_evidence"] = [[deepcopy(fragment), deepcopy(fragment)], []]

    annotate_table_structure(table)

    assert [segment["text"] for segment in table["continuation_segments"]] == [
        "same wording", "same wording",
    ]


def test_conflicting_parent_links_are_not_silently_overwritten():
    table = _base_table()
    table["row_parent_links"] = [
        {"row_index": 0, "parent_identifier": "A", "child_identifier": "1"},
        {"row_index": 0, "parent_identifier": "B", "child_identifier": "1"},
    ]

    annotate_table_structure(table)

    row = table["row_classifications"][0]
    assert row["parent_identifier"] is None
    assert row["parent_relation_status"] == "ambiguous"
    assert row["review_required"] is True
    assert any(
        issue["code"] == "parent_child_link_conflict" and issue["row_number"] == 1
        for issue in table["review_issues"]
    )
    assert len(table["structural_recognition"]["parent_child_links"]) == 2


def test_parent_link_to_missing_row_is_preserved_as_unresolved_evidence():
    table = _base_table()
    table["row_parent_links"] = [
        {"row_index": 99, "parent_identifier": "A", "child_identifier": "100"},
    ]

    annotate_table_structure(table)

    link = table["structural_recognition"]["parent_child_link_evidence"][0]
    assert link["link_status"] == "row_out_of_range"
    assert link["row_number"] is None
    assert link["review_required"] is True


def test_unknown_context_is_preserved_as_needs_review_and_continuation_is_not_assigned_to_row_zero():
    table = _base_table()
    table["context_rows"] = [
        {"type": "unknown_context_type", "text": "Unclassified source line", "source_bbox": [10, 70, 180, 85]},
        {"type": "item_attribute_continuation", "text": "orphan detail", "source_bbox": [30, 160, 180, 175]},
    ]

    annotate_table_structure(table)

    contexts = table["structural_recognition"]["context_elements"]
    assert contexts[0]["type"] == "needs_review"
    assert contexts[0]["review_required"] is True
    assert table["structural_review_required"] is True
    assert table["structural_review_required"] is True
    orphan = next(segment for segment in table["continuation_segments"] if segment["text"] == "orphan detail")
    assert orphan["row_index"] is None
    assert orphan["attachment_status"] == "row_unresolved"
    assert orphan["review_required"] is True
