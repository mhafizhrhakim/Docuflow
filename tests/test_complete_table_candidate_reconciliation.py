"""Regression tests for duplicate complete interpretations of physical tables."""
from __future__ import annotations

import pymupdf

from backend.engine.table_extractor import _reconcile_overlapping_row_fragments, extract_tables_from_page


def _complete_candidate(headers, rows, column_boxes, *, confidence, strategy="lines"):
    row_boxes = [[40.0, 130.0 + index * 30.0, 570.0, 150.0 + index * 30.0] for index in range(len(rows))]
    cell_boxes = [
        [[column_boxes[col], row_box[1], column_boxes[col + 1], row_box[3]] for col in range(len(headers))]
        for row_box in row_boxes
    ]
    header_cells = [
        {
            "row": 0,
            "column": index,
            "text": header,
            "rowspan": 1,
            "colspan": 1,
            "source_bbox": [column_boxes[index], 100.0, column_boxes[index + 1], 120.0],
        }
        for index, header in enumerate(headers)
    ]
    return {
        "source_bbox": [40.0, 100.0, 570.0, 240.0],
        "row_source_bboxes": row_boxes,
        "cell_source_bboxes": cell_boxes,
        "header_cells": header_cells,
        "headers": list(headers),
        "header_rows": [list(headers)],
        "header_detected": True,
        "rows": [list(row) for row in rows],
        "row_count": len(rows),
        "column_count": len(headers),
        "detection_strategy": strategy,
        "detection_confidence": confidence,
    }


def test_complete_same_region_candidates_publish_once_and_preserve_alternative():
    page = pymupdf.open().new_page()
    compact = _complete_candidate(
        ["No.", "Description", "Qty", "Unit Price (IDR)", "Amount (IDR)"],
        [
            ["1", "Wireless Router", "2", "1,250,000", "2,500,000"],
            ["2", "Network Switch 8-Port", "1", "1,800,000", "1,800,000"],
            ["3", "Installation Service", "1", "500,000", "500,000"],
        ],
        [40, 75, 300, 345, 445, 570],
        confidence=0.84,
        strategy="lines",
    )
    split_lane = {
        "source_bbox": list(compact["source_bbox"]),
        "row_source_bboxes": [list(box) for box in compact["row_source_bboxes"]],
        "headers": ["No.", "Description", "Qty", "Unit", "Price (IDR)", "Amount (IDR)"],
        "header_rows": [["No.", "Description", "Qty", "Unit", "Price (IDR)", "Amount (IDR)"]],
        "header_cells": [],
        "header_detected": True,
        "rows": [
            ["1", "Wireless Router", "", "2", "1,250,000", "2,500,000"],
            ["2", "Network Switch 8-Port", "", "1", "1,800,000", "1,800,000"],
            ["3", "Installation Service", "", "1", "500,000", "500,000"],
        ],
        "row_count": 3,
        "column_count": 6,
        "detection_strategy": "geometry_header_anchored",
        "detection_confidence": 0.98,
    }

    try:
        result = _reconcile_overlapping_row_fragments([compact, split_lane], page, [])
    finally:
        page.parent.close()

    assert len(result) == 1
    assert result[0]["column_count"] == 5
    assert result[0]["rows"][0] == ["1", "Wireless Router", "2", "1,250,000", "2,500,000"]
    assert result[0]["source_candidate_count"] == 2
    assert result[0]["candidate_reconciliation"]["status"] == "duplicate_complete_candidates_collapsed"
    assert result[0]["review_required"] is True
    assert result[0]["review_issues"][0]["code"] == "duplicate_full_table_interpretation"
    assert result[0]["candidate_alternatives"][0]["column_count"] == 6
    assert result[0]["candidate_alternatives"][0]["rows"][0][3] == "2"


def test_same_bbox_different_row_content_is_not_collapsed():
    page = pymupdf.open().new_page()
    first = _complete_candidate(
        ["ID", "Description", "Qty"],
        [["A1", "Router assembly", "2"], ["A2", "Switch assembly", "1"]],
        [40, 90, 400, 570], confidence=0.90,
    )
    second = _complete_candidate(
        ["ID", "Description", "Qty"],
        [["B1", "Cable assembly", "2"], ["B2", "Panel assembly", "1"]],
        [40, 90, 400, 570], confidence=0.88,
    )

    try:
        result = _reconcile_overlapping_row_fragments([first, second], page, [])
    finally:
        page.parent.close()

    assert len(result) == 2
    assert result[0]["rows"][0][0] == "A1"
    assert result[1]["rows"][0][0] == "B1"


def _insert_ruled_table(page, x0, y0, widths, headers, rows):
    x_edges = [x0]
    for width in widths:
        x_edges.append(x_edges[-1] + width)
    row_height = 24
    y_edges = [y0 + index * row_height for index in range(len(rows) + 2)]
    for y in y_edges:
        page.draw_line((x_edges[0], y), (x_edges[-1], y), width=0.6)
    for x in x_edges:
        page.draw_line((x, y_edges[0]), (x, y_edges[-1]), width=0.6)
    for index, header in enumerate(headers):
        page.insert_text((x_edges[index] + 4, y0 + 16), header, fontsize=8)
    for row_index, row in enumerate(rows, start=1):
        for column_index, value in enumerate(row):
            page.insert_text((x_edges[column_index] + 4, y0 + row_index * row_height + 16), value, fontsize=8)


def test_three_independent_ruled_tables_with_different_column_counts_stay_separate():
    document = pymupdf.open()
    page = document.new_page(width=612, height=842)
    _insert_ruled_table(
        page, 40, 60, [45, 150, 75],
        ["ID", "Description", "Qty"],
        [["A1", "Router assembly", "2"], ["A2", "Switch assembly", "1"], ["A3", "Install service", "1"]],
    )
    _insert_ruled_table(
        page, 40, 240, [50, 150, 70, 70],
        ["Code", "Service", "Hours", "Rate"],
        [["B1", "Inspection", "2", "100"], ["B2", "Testing", "3", "200"], ["B3", "Setup", "1", "300"]],
    )
    _insert_ruled_table(
        page, 40, 450, [50, 180, 70, 70, 70],
        ["Ref", "Material", "Count", "Unit", "Amount"],
        [["C1", "Cable kit", "2", "EA", "50"], ["C2", "Patch panel", "1", "EA", "80"], ["C3", "Connector", "10", "EA", "5"]],
    )

    try:
        result = extract_tables_from_page(page, timing_metrics={})
    finally:
        document.close()

    assert result["source_table_count"] == 3
    assert [table["column_count"] for table in result["tables"]] == [3, 4, 5]
    assert [table["rows"][0][0] for table in result["tables"]] == ["A1", "B1", "C1"]
    assert result["tables"][2]["rows"][-1] == ["C3", "Connector", "10", "EA", "5"]


def test_same_region_incomplete_candidate_is_not_collapsed_as_duplicate():
    page = pymupdf.open().new_page()
    complete = _complete_candidate(
        ["No.", "Description", "Qty", "Unit Price", "Amount"],
        [["1", "Wireless Router", "2", "1250000", "2500000"],
         ["2", "Network Switch", "1", "1800000", "1800000"]],
        [40, 75, 300, 345, 445, 570], confidence=0.90,
    )
    incomplete = _complete_candidate(
        ["No.", "Description", "Qty", "Unit Price", "Amount"],
        [["1", "Wireless Router", "2", "1250000", ""],
         ["2", "Network Switch", "1", "1800000", "1800000"]],
        [40, 75, 300, 345, 445, 570], confidence=0.95,
    )

    try:
        result = _reconcile_overlapping_row_fragments([complete, incomplete], page, [])
    finally:
        page.parent.close()

    assert len(result) == 2
    assert any(row[-1] == "2500000" for table in result for row in table["rows"])


def test_small_text_disagreement_is_preserved_as_candidate_alternative():
    page = pymupdf.open().new_page()
    original = _complete_candidate(
        ["No.", "Description", "Qty"],
        [
            ["A1", "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau", "2"],
            ["A2", "second group of descriptor tokens one two three four five six seven eight nine ten eleven twelve thirteen fourteen", "3"],
        ],
        [40, 75, 500, 570], confidence=0.94,
    )
    ocr_variant = _complete_candidate(
        ["No.", "Description", "Qty"],
        [
            ["A1", "alpha beta gamma delta epsilon zeta eta theta iota kapppa lambda mu nu xi omicron pi rho sigma tau", "2"],
            ["A2", "second group of descriptor tokens one two three four five six seven eight nine ten eleven twelve thirteen fourteen", "3"],
        ],
        [40, 75, 500, 570], confidence=0.95,
    )

    try:
        result = _reconcile_overlapping_row_fragments([original, ocr_variant], page, [])
    finally:
        page.parent.close()

    assert len(result) == 1
    assert result[0]["review_required"] is True
    assert result[0]["review_issues"][0]["code"] == "duplicate_full_table_interpretation"
    assert len(result[0]["candidate_alternatives"]) == 1
    preserved_rows = result[0]["candidate_alternatives"][0]["rows"]
    assert "kappa" in preserved_rows[0][1]
