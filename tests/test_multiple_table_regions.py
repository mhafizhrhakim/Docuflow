"""Regression coverage for independent table regions on one PDF page.

These fixtures deliberately use arbitrary labels and coordinates. They verify
layout-based segmentation rather than document/vendor-specific vocabulary.
"""
from __future__ import annotations

import pymupdf

from backend.engine.table_extractor import (
    _merge_native_row_fragments,
    extract_tables_from_page,
)


def _insert_borderless_table(page, x_positions, header, rows, header_y):
    for x, value in zip(x_positions, header):
        page.insert_text((x, header_y), value, fontsize=9)
    for row_index, row in enumerate(rows, start=1):
        y = header_y + 22 + (row_index - 1) * 20
        for x, value in zip(x_positions, row):
            page.insert_text((x, y), value, fontsize=9)


def test_two_vertically_separated_borderless_tables_are_returned_independently():
    document = pymupdf.open()
    page = document.new_page(width=792, height=792)
    _insert_borderless_table(
        page,
        [40, 120, 250],
        ["Reference", "Component description", "Count"],
        [["A1", "First assembly", "2"], ["A2", "Second assembly", "4"]],
        100,
    )
    # A second table begins much lower and is horizontally offset. This makes
    # sure the first table's row search is bounded by page geometry, not a fixed
    # assumption that separate tables share identical x coordinates.
    _insert_borderless_table(
        page,
        [390, 470, 650],
        ["Code", "Service description", "Amount"],
        [["S1", "Inspection work", "100"], ["S2", "Testing work", "200"]],
        320,
    )

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["status"] == "table_found"
    assert result["source_table_count"] == 2
    assert [table["headers"] for table in result["tables"]] == [
        ["Reference", "Component description", "Count"],
        ["Code", "Service description", "Amount"],
    ]
    assert result["tables"][0]["rows"] == [
        ["A1", "First assembly", "2"],
        ["A2", "Second assembly", "4"],
    ]
    assert result["tables"][1]["rows"] == [
        ["S1", "Inspection work", "100"],
        ["S2", "Testing work", "200"],
    ]
    assert [table["table_index"] for table in result["tables"]] == [1, 2]


def test_ruled_and_borderless_tables_on_same_page_are_both_kept():
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)

    # First source table has physical rules.
    x_edges = [45, 135, 330, 430]
    y_edges = [70, 96, 122, 148]
    for y in y_edges:
        page.draw_line((x_edges[0], y), (x_edges[-1], y), width=0.6)
    for x in x_edges:
        page.draw_line((x, y_edges[0]), (x, y_edges[-1]), width=0.6)
    for x, value in zip([52, 142, 337], ["ID", "Description", "Quantity"]):
        page.insert_text((x, 88), value, fontsize=9)
    for y, row in [
        (114, ["R1", "Ruled part one", "3"]),
        (140, ["R2", "Ruled part two", "5"]),
    ]:
        for x, value in zip([52, 142, 337], row):
            page.insert_text((x, y), value, fontsize=9)

    # Second source table has no physical rules.
    _insert_borderless_table(
        page,
        [50, 160, 390],
        ["Code", "Work description", "Hours"],
        [["W1", "Inspection work", "4"], ["W2", "Testing work", "6"]],
        250,
    )

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 2
    assert [table["headers"] for table in result["tables"]] == [
        ["ID", "Description", "Quantity"],
        ["Code", "Work description", "Hours"],
    ]
    assert result["tables"][0]["rows"][0] == ["R1", "Ruled part one", "3"]
    assert result["tables"][1]["rows"][0] == ["W1", "Inspection work", "4"]


def test_independent_header_only_region_is_not_dropped_because_page_has_another_table():
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)

    # A physically ruled heading band without body rows is an independent
    # source region; it must not be mistaken for a header fragment belonging
    # to the unrelated borderless table lower on the page.
    x_edges = [45, 150, 330, 430]
    y_edges = [70, 98]
    for y in y_edges:
        page.draw_line((x_edges[0], y), (x_edges[-1], y), width=0.6)
    for x in x_edges:
        page.draw_line((x, y_edges[0]), (x, y_edges[-1]), width=0.6)
    for x, value in zip([52, 157, 337], ["Reference", "Description", "Quantity"]):
        page.insert_text((x, 88), value, fontsize=9)

    _insert_borderless_table(
        page,
        [50, 160, 390],
        ["Code", "Work description", "Hours"],
        [["W1", "Inspection work", "4"], ["W2", "Testing work", "6"]],
        250,
    )

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 2
    header_only = [table for table in result["tables"] if table["row_count"] == 0]
    data_tables = [table for table in result["tables"] if table["row_count"] > 0]
    assert len(header_only) == 1
    assert header_only[0]["headers"] == ["Reference", "Description", "Quantity"]
    assert len(data_tables) == 1
    assert data_tables[0]["headers"] == ["Code", "Work description", "Hours"]


def test_native_row_fragments_merge_only_when_physical_gap_is_nearby():
    first = {
        "headers": ["No", "Description", "Quantity"],
        "column_count": 3,
        "rows": [["1", "First component", "2"]],
        "row_count": 1,
        "detection_strategy": "lines",
        "source_bbox": [10, 10, 300, 30],
        "row_source_bboxes": [[10, 20, 300, 30]],
        "detection_confidence": 0.70,
    }
    adjacent = {
        "headers": [],
        "column_count": 3,
        "rows": [["2", "Second component", "4"]],
        "row_count": 1,
        "detection_strategy": "lines",
        "source_bbox": [10, 35, 300, 45],
        "row_source_bboxes": [[10, 35, 300, 45]],
        "detection_confidence": 0.60,
    }
    distant = {
        "headers": [],
        "column_count": 3,
        "rows": [["3", "Third component", "6"]],
        "row_count": 1,
        "detection_strategy": "lines",
        "source_bbox": [10, 100, 300, 110],
        "row_source_bboxes": [[10, 100, 300, 110]],
        "detection_confidence": 0.60,
    }

    merged = _merge_native_row_fragments([first, adjacent])
    assert len(merged) == 1
    assert merged[0]["rows"] == [
        ["1", "First component", "2"],
        ["2", "Second component", "4"],
    ]
    assert merged[0]["merged_fragment_count"] == 2

    separated = _merge_native_row_fragments([first, distant])
    assert len(separated) == 2
    assert separated[0]["row_count"] == 1
    assert separated[1]["row_count"] == 1


def test_header_only_candidate_overlapping_a_complete_table_is_not_duplicated():
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    x_edges = [45, 150, 350, 440]
    y_edges = [70, 96, 122, 148]
    for y in y_edges:
        page.draw_line((x_edges[0], y), (x_edges[-1], y), width=0.6)
    for x in x_edges:
        page.draw_line((x, y_edges[0]), (x, y_edges[-1]), width=0.6)
    for x, value in zip([52, 157, 357], ["Reference", "Description", "Quantity"]):
        page.insert_text((x, 88), value, fontsize=9)
    for y, row in [
        (114, ["A1", "First component", "2"]),
        (140, ["A2", "Second component", "3"]),
    ]:
        for x, value in zip([52, 157, 357], row):
            page.insert_text((x, y), value, fontsize=9)

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["source_table_count"] == 1
    assert result["tables"][0]["row_count"] == 2
