"""Real-PDF regression tests for duplicate native/geometry table candidates.

The fixture has one physical seven-column item table per listed page. PyMuPDF's
line strategy can emit the first row, later rows, and a longer geometry
reconstruction as overlapping candidates. Production code must reconcile those
interpretations into one source table without using document/vendor-specific
rules.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import pymupdf

from backend.engine.table_extractor import extract_tables_from_page


EXPECTED_HEADERS = [
    "L.no",
    "Qty",
    "UOM",
    "Description",
    "DC%",
    "Item Price",
    "Line Total",
]


def test_labelled_continuation_matching_its_column_header_stays_in_that_cell() -> None:
    from backend.engine.table_extractor import _append_source_continuations_to_rows

    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    table = {
        "headers": ["L.no", "Description", "Qty"],
        "header_cells": [
            {"column": 0, "colspan": 1, "source_bbox": [20, 100, 60, 112]},
            {"column": 1, "colspan": 1, "source_bbox": [100, 100, 400, 112]},
            {"column": 2, "colspan": 1, "source_bbox": [450, 100, 490, 112]},
        ],
        "rows": [["1", "Valve", "2"], ["2", "Pump", "1"]],
        "row_source_bboxes": [[20, 150, 490, 165], [20, 220, 490, 235]],
        "source_bbox": [20, 100, 490, 250],
        "context_rows": [],
    }
    visual_lines = [
        {
            "y": 180,
            "runs": [{"text": "Description: Extended actuator details", "x0": 105, "x1": 290}],
        },
        {
            "y": 190,
            "runs": [{"text": "Part No: 752238", "x0": 105, "x1": 175}],
        },
        {
            "y": 200,
            "runs": [{"text": "Description:", "x0": 105, "x1": 165}],
        },
    ]

    try:
        _append_source_continuations_to_rows(page, table, visual_lines)
    finally:
        document.close()

    assert "Description: Extended actuator details" in table["rows"][0][1]
    assert "Part No: 752238" not in table["rows"][0][1]
    assert table["rows"][0][1].count("Description:") == 1
    assert any(item["text"] == "Part No: 752238" for item in table["context_rows"])
    assert any(item["text"] == "Description:" for item in table["context_rows"])


def test_two_aligned_tables_with_a_new_header_remain_separate() -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)

    def insert_table(header_y: float, prefix: str) -> None:
        x_positions = [40, 130, 370]
        for x, value in zip(x_positions, ["Code", "Description", "Amount"]):
            page.insert_text((x, header_y), value, fontsize=9)
        for row_index, row in enumerate(
            [[f"{prefix}1", "First table item", "10"], [f"{prefix}2", "Second table item", "20"]],
            start=1,
        ):
            y = header_y + 22 + (row_index - 1) * 20
            for x, value in zip(x_positions, row):
                page.insert_text((x, y), value, fontsize=9)

    insert_table(100, "A")
    insert_table(300, "B")
    try:
        result = extract_tables_from_page(page, timing_metrics={})
    finally:
        document.close()

    assert result["source_table_count"] == 2
    assert [table["rows"][0][0] for table in result["tables"]] == ["A1", "B1"]


def test_identifier_led_item_baseline_is_not_treated_as_a_header() -> None:
    from backend.engine.table_extractor import _is_identifier_led_data_line

    data_line = {
        "runs": [
            {"text": "57K4022", "x0": 40.0, "x1": 75.0},
            {"text": "SOCKET FOR CONTROL BOX 99K4012", "x0": 130.0, "x1": 280.0},
            {"text": "2 PC", "x0": 390.0, "x1": 420.0},
        ]
    }
    header_line = {
        "runs": [
            {"text": "Item No.", "x0": 40.0, "x1": 78.0},
            {"text": "Description", "x0": 130.0, "x1": 190.0},
            {"text": "Qty. Unit", "x0": 390.0, "x1": 440.0},
        ]
    }

    assert _is_identifier_led_data_line(data_line) is True
    assert _is_identifier_led_data_line(header_line) is False


def test_page_counter_band_is_suppressed_only_when_stronger_header_follows() -> None:
    from backend.engine.table_extractor import _suppress_page_identity_header_bands

    page_band = {
        "y": 80.0,
        "x0": 20.0,
        "x1": 570.0,
        "runs": [
            {"text": "VESSEL NAME", "x0": 20.0, "x1": 80.0},
            {"text": "DOC-123456", "x0": 300.0, "x1": 370.0},
            {"text": "Page: 3/9", "x0": 520.0, "x1": 570.0},
        ],
    }
    real_header = {
        "y": 101.0,
        "x0": 20.0,
        "x1": 570.0,
        "runs": [
            {"text": "NO.", "x0": 20.0, "x1": 35.0},
            {"text": "DESCRIPTION", "x0": 55.0, "x1": 120.0},
            {"text": "CODE", "x0": 430.0, "x1": 460.0},
            {"text": "Q'TY UNIT", "x0": 520.0, "x1": 570.0},
        ],
    }

    assert _suppress_page_identity_header_bands([page_band, real_header], 588.0) == [real_header]
    assert _suppress_page_identity_header_bands([page_band], 588.0) == [page_band]


def test_aligned_single_numeric_lane_row_fragment_can_match_expanded_geometry_row() -> None:
    from backend.engine.table_extractor import _find_matching_table_row

    fragment_row = ["2", "2", "PCE", "Flame Detection Relay"]
    fragment_bbox = [29.7, 207.5, 566.0, 220.3]
    expanded_table = {
        "rows": [["2", "2 PCE", "Flame Detection Relay Maker: CONTOH INSINERATOR"]],
        "row_source_bboxes": [[43.7, 208.9, 273.5, 263.5]],
    }

    match = _find_matching_table_row(fragment_row, fragment_bbox, expanded_table)
    assert match is not None
    assert match[0] == 0
