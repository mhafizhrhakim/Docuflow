from __future__ import annotations

from backend.engine.table_extraction.structural_recognition import (
    annotate_table_structure,
    build_document_header_regions,
)


def _sample_table():
    return {
        "table_role": "line_items",
        "layout_type": "item_table",
        "headers": ["Item", "Description", "Qty"],
        "header_rows": [["Item", "Description", "Qty"]],
        "header_detected": True,
        "header_source_bbox": [10, 70, 260, 85],
        "header_source_bboxes": [[10, 70, 260, 85]],
        "header_cells": [
            {"row": 0, "column": 0, "text": "Item", "source_bbox": [10, 70, 25, 85]},
            {"row": 0, "column": 1, "text": "Description", "source_bbox": [30, 70, 190, 85]},
            {"row": 0, "column": 2, "text": "Qty", "source_bbox": [220, 70, 260, 85]},
        ],
        "column_count": 3,
        "rows": [
            ["1", "Safety valve", "2"],
            ["2", "Filter element", "4"],
        ],
        "row_source_bboxes": [[10, 90, 260, 110], [10, 130, 260, 150]],
        "cell_source_bboxes": [
            [[10, 90, 25, 110], [30, 90, 190, 110], [220, 90, 230, 110]],
            [[10, 130, 25, 150], [30, 130, 190, 150], [220, 130, 230, 150]],
        ],
        "rows_need_review": [False, True],
        "row_review_reasons": [[], ["row_alignment_uncertain"]],
        "row_continuations": [[
            {
                "column_index": 1,
                "text": "explicit marked continuation",
                "kind": "marked_continuation",
                "marker": "┗",
                "source_bbox": [32, 111, 145, 124],
            }
        ], []],
        "row_continuation_evidence": [[
            {
                "column_index": 1,
                "text": "including mounting gasket",
                "kind": "wrapped_continuation",
                "source_bbox": [32, 111, 145, 124],
            }
        ], []],
        "context_rows": [
            {"type": "section_context", "text": "SECTION A", "source_bbox": [30, 86, 100, 89]},
            {"type": "parent_item_heading", "text": "1) Valve assembly", "source_bbox": [10, 52, 190, 67]},
            {
                "type": "item_attribute_continuation",
                "row_index": 0,
                "column_index": 1,
                "text": "Part No: 615006",
                "source_bbox": [32, 112, 140, 124],
            },
            {"type": "unclassified_context", "text": "Check source", "source_bbox": [10, 155, 90, 168]},
        ],
        "row_parent_links": [
            {"row_index": 0, "child_identifier": "1.1", "parent_identifier": "1"},
            {"row_index": 1, "child_identifier": "1.2", "parent_identifier": "1"},
        ],
        "source_bbox": [10, 52, 260, 150],
    }


def test_structure_annotations_separate_header_data_section_and_continuation():
    table = _sample_table()
    original_rows = [list(row) for row in table["rows"]]
    original_legacy_continuations = [list(items) for items in table["row_continuations"]]
    original_continuation_evidence = [list(items) for items in table["row_continuation_evidence"]]

    annotate_table_structure(table)

    structure = table["structural_recognition"]
    assert structure["version"] == 1
    assert structure["header_elements"][0]["type"] == "table_header"
    assert [row["type"] for row in structure["row_classifications"]] == ["data_row", "data_row"]
    assert structure["context_elements"][0]["type"] == "section_context"
    assert structure["context_elements"][1]["type"] == "parent_item_context"
    assert structure["context_elements"][2]["type"] == "continuation"
    assert structure["context_elements"][3]["type"] == "needs_review"
    assert structure["continuation_segments"][0]["row_index"] == 0
    assert structure["continuation_segments"][0]["column_index"] == 1
    assert structure["continuation_segments"][0]["kind"] == "marked_continuation"
    assert structure["continuation_segments"][1]["text"] == "including mounting gasket"
    assert structure["continuation_segments"][2]["text"] == "Part No: 615006"
    assert structure["row_classifications"][1]["review_required"] is True
    assert structure["row_classifications"][0]["cells"][1]["source_bbox"] == [30.0, 90.0, 190.0, 110.0]
    assert structure["parent_child_links"] == table["row_parent_links"]
    assert table["rows"] == original_rows
    assert table["row_continuations"] == original_legacy_continuations
    assert table["row_continuation_evidence"] == original_continuation_evidence


def test_duplicate_header_inside_body_is_classified_not_silently_deleted():
    table = _sample_table()
    table["rows"].insert(1, ["Item", "Description", "Qty"])
    table["row_source_bboxes"].insert(1, [10, 111, 260, 125])
    table["cell_source_bboxes"].insert(1, [None, None, None])
    table["rows_need_review"].insert(1, False)

    annotate_table_structure(table)

    assert [row["type"] for row in table["row_classifications"]] == [
        "data_row", "table_header", "data_row",
    ]
    assert len(table["rows"]) == 3


def test_out_of_source_order_rows_are_flagged_without_reordering_values():
    table = _sample_table()
    table["row_source_bboxes"] = [[10, 130, 260, 150], [10, 90, 260, 110]]
    before = [list(row) for row in table["rows"]]

    annotate_table_structure(table)

    assert table["rows"] == before
    assert table["structural_review_required"] is True
    assert table["structural_recognition"]["summary"]["row_source_order_valid"] is False
    assert any(issue["code"] == "source_row_order_mismatch" for issue in table["review_issues"])


def test_missing_cell_geometry_is_reported_as_unavailable_not_empty_value():
    table = _sample_table()
    table["cell_source_bboxes"][0][1] = None

    annotate_table_structure(table)

    cell = table["row_classifications"][0]["cells"][1]
    assert cell["value_present"] is True
    assert cell["geometry_status"] == "unavailable"
    assert cell["source_bbox"] is None


def test_document_header_regions_are_separate_and_value_free():
    regions = build_document_header_regions([
        {
            "table_role": "document_header",
            "layout_type": "document_form",
            "source_bbox": [10, 10, 300, 60],
            "rows": [["Company", "ACME"]],
            "detection_strategy": "native_ruled_form_prefix",
            "detection_confidence": 0.82,
        },
        {
            "table_role": "line_items",
            "layout_type": "item_table",
            "source_bbox": [10, 100, 300, 300],
        },
        {
            "table_role": "source_grid",
            "layout_type": "document_form",
            "source_bbox": [10, 320, 300, 350],
        },
    ])

    assert len(regions) == 1
    assert regions[0]["type"] == "document_header"
    assert regions[0]["source_bbox"] == [10.0, 10.0, 300.0, 60.0]
    assert "rows" not in regions[0]
    assert "ACME" not in str(regions)


def test_native_digital_page_uses_the_shared_parent_context_pipeline():
    from types import SimpleNamespace

    from backend.engine.table_extraction import pipeline

    table = {
        "headers": ["Item", "Description", "Qty"],
        "header_rows": [["Item", "Description", "Qty"]],
        "header_detected": True,
        "column_count": 3,
        "row_count": 2,
        "rows": [["1.1", "Valve seal", "2"], ["1.2", "Gasket", "4"]],
        "source_bbox": [10, 70, 260, 180],
        "header_source_bbox": [10, 70, 260, 85],
        "row_source_bboxes": [[10, 90, 260, 110], [10, 150, 260, 170]],
        "cell_source_bboxes": [[None, None, None], [None, None, None]],
        "review_issues": [{
            "code": "possible_missing_numeric_cell",
            "message": "A numeric cell needs source verification.",
            "row_index": 1,
            "column_index": 2,
            "value": "",
        }],
    }
    calls = {"pre_row": 0, "parent": 0}
    helpers = {name: (lambda *args, **kwargs: None) for name in pipeline.PAGE_PIPELINE_HELPER_NAMES}
    helpers["_native_table_candidates"] = lambda *args, **kwargs: []
    helpers["_extract_from_native_candidates"] = lambda *args, **kwargs: ([], None)
    helpers["_bbox_overlap_ratio"] = __import__(
        "backend.engine.table_extractor", fromlist=["_bbox_overlap_ratio"]
    )._bbox_overlap_ratio
    helpers["_merge_native_row_fragments"] = lambda tables: tables
    helpers["_word_runs_on_visual_baselines"] = lambda *args, **kwargs: []
    helpers["_find_summary_candidates"] = lambda *args, **kwargs: []
    helpers["_extract_geometry_tables"] = lambda *args, **kwargs: ([table], 180.0)
    helpers["_extract_ruled_header_only_tables"] = lambda *args, **kwargs: []
    helpers["_split_repeated_quantity_measure"] = lambda *args, **kwargs: None
    helpers["_attach_pre_row_context"] = lambda page, target, lines: calls.__setitem__("pre_row", calls["pre_row"] + 1)
    helpers["_attach_parent_item_context"] = lambda page, target, lines: calls.__setitem__("parent", calls["parent"] + 1)
    helpers["_reconcile_overlapping_row_fragments"] = lambda tables, page, lines: tables
    helpers["classify_table_regions"] = lambda tables: {
        "physical_tables": tables,
        "review_candidates": [],
        "document_form_regions": [],
        "non_table_regions": [],
        "summary": {
            "candidate_count": len(tables),
            "document_form_region_count": 0,
            "non_table_region_count": 0,
        },
    }

    page = SimpleNamespace(
        rect=SimpleNamespace(width=300.0, height=240.0),
        number=0,
        ocr_word_count=0,
    )
    result = pipeline.run_page_extraction_pipeline(page, helpers=helpers)

    assert result["status"] == "table_found"
    assert calls == {"pre_row": 1, "parent": 1}
    assert result["tables"][0]["structural_recognition"]["summary"]["data_row_count"] == 2
    assert result["tables"][0]["smart_review_report"]["items"][0]["row_number"] == 2
    assert result["tables"][0]["smart_review_report"]["items"][0]["item_identifier"] == "1.2"
    assert result["smart_review_summary"]["review_item_count"] == 1
    assert result["smart_review_summary"]["finding_count"] == 1


def test_header_cell_geometry_and_spans_are_preserved_in_structural_header_elements():
    table = _sample_table()
    table["header_rows"] = [["Item", "Description", "Quantity"]]
    table["header_cells"] = [
        {
            "row": 0, "column": 0, "text": "Item", "rowspan": 1, "colspan": 1,
            "source_bbox": [10, 70, 25, 85],
        },
        {
            "row": 0, "column": 1, "text": "Description", "rowspan": 1, "colspan": 1,
            "source_bbox": [30, 70, 190, 85],
        },
        {
            "row": 0, "column": 2, "text": "Quantity", "rowspan": 1, "colspan": 1,
            "source_bbox": [220, 70, 260, 85],
        },
    ]

    annotate_table_structure(table)

    header_cells = table["structural_recognition"]["header_elements"][0]["cells"]
    assert [cell["text"] for cell in header_cells] == ["Item", "Description", "Quantity"]
    assert header_cells[1]["source_bbox"] == [30.0, 70.0, 190.0, 85.0]
    assert header_cells[1]["geometry_status"] == "available"
    assert header_cells[1]["colspan"] == 1


def test_cell_ocr_provenance_is_projected_without_copying_or_changing_values():
    table = _sample_table()
    original_rows = [list(row) for row in table["rows"]]
    table["cell_ocr_data"] = [
        [
            {"status": "recognized", "confidence": 0.99, "words": [{"text": "1"}]},
            {"status": "recognized", "confidence": 0.92, "words": [{"text": "Safety"}, {"text": "valve"}]},
            {"status": "recognized", "confidence": 0.88, "words": [{"text": "2"}]},
        ],
        [
            {"status": "recognized", "confidence": 0.98, "words": [{"text": "2"}]},
            {"status": "no_direct_ocr_word", "confidence": None, "words": []},
            {"status": "recognized", "confidence": 0.96, "words": [{"text": "4"}]},
        ],
    ]

    annotate_table_structure(table)

    cells = table["row_classifications"][0]["cells"]
    assert cells[1]["ocr_status"] == "recognized"
    assert cells[1]["ocr_confidence"] == 0.92
    assert cells[1]["ocr_word_count"] == 2
    assert table["rows"] == original_rows
    assert "raw_text" not in cells[1]


def test_partial_row_geometry_is_not_reported_as_verified_source_order():
    table = _sample_table()
    # Isolate the row-geometry condition: the shared fixture also contains an
    # intentionally unclassified context row, which independently requires
    # review and must not affect this partial-geometry assertion.
    table["context_rows"] = []
    table["row_source_bboxes"] = [[10, 90, 260, 110], None]

    annotate_table_structure(table)

    summary = table["structural_recognition"]["summary"]
    assert summary["row_source_order_valid"] is None
    assert summary["row_source_order_status"] == "partial"
    assert summary["row_source_order_coverage"] == 0.5
    assert table.get("structural_review_required") is not True


def test_structural_annotation_is_idempotent_for_continuations_and_order_issues():
    table = _sample_table()
    table["row_source_bboxes"] = [[10, 130, 260, 150], [10, 90, 260, 110]]

    annotate_table_structure(table)
    first = table["structural_recognition"]
    first_issue_count = len(table["review_issues"])
    annotate_table_structure(table)

    assert table["structural_recognition"] == first
    assert len(table["review_issues"]) == first_issue_count


def test_missing_all_row_geometry_is_reported_as_unavailable_not_partial():
    table = _sample_table()
    table["row_source_bboxes"] = []

    annotate_table_structure(table)

    summary = table["structural_recognition"]["summary"]
    assert summary["row_source_order_valid"] is None
    assert summary["row_source_order_status"] == "unavailable"
    assert summary["row_source_order_coverage"] == 0.0


def test_parent_item_context_description_details_and_source_are_exposed():
    table = _sample_table()
    table["parent_item_context"] = {
        "identifier": "1",
        "description": "Valve assembly",
        "detail_lines": ["Model: VX-20", "Size: DN50"],
        "source_bbox": [10, 48, 190, 86],
        "description_source_bbox": [30, 52, 190, 86],
        "column_index": 1,
        "identifier_column_index": 0,
        "child_item_ids": ["1.1", "1.2"],
        "source_page": 1,
        "identifier_needs_review": False,
    }

    annotate_table_structure(table)

    parent = next(
        item for item in table["structural_recognition"]["context_elements"]
        if item["type"] == "parent_item_context"
    )
    assert parent["text"] == "Valve assembly"
    assert parent["detail_lines"] == ["Model: VX-20", "Size: DN50"]
    assert parent["source_bbox"] == [10.0, 48.0, 190.0, 86.0]
    assert parent["child_item_ids"] == ["1.1", "1.2"]


def test_same_continuation_text_at_distinct_source_positions_is_not_discarded():
    table = _sample_table()
    table["row_continuations"] = [[], []]
    table["row_continuation_evidence"] = [[
        {
            "column_index": 1,
            "text": "continued specification",
            "kind": "wrapped_continuation",
            "source_bbox": [32, 111, 150, 124],
        },
        {
            "column_index": 1,
            "text": "continued specification",
            "kind": "wrapped_continuation",
            "source_bbox": [32, 125, 150, 138],
        },
    ], []]

    annotate_table_structure(table)

    matches = [
        item for item in table["continuation_segments"]
        if item["text"] == "continued specification"
    ]
    assert len(matches) == 2
