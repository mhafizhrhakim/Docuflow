"""Phase 5B regressions for region separation and cross-detector candidates.

Synthetic PDFs deliberately combine ruled and borderless physical tables with
nearby regions and different column layouts. No vendor/document vocabulary is
used as detection logic; assertions rely on source layout and cell content.
"""
from __future__ import annotations

import pymupdf

from backend.engine.table_extractor import extract_tables_from_page


def _insert_ruled_table(page, x0, y0, widths, headers, rows, *, row_height=22):
    x_edges = [float(x0)]
    for width in widths:
        x_edges.append(x_edges[-1] + float(width))
    y_edges = [float(y0) + index * row_height for index in range(len(rows) + 2)]
    for y in y_edges:
        page.draw_line((x_edges[0], y), (x_edges[-1], y), width=0.6)
    for x in x_edges:
        page.draw_line((x, y_edges[0]), (x, y_edges[-1]), width=0.6)
    for column, value in enumerate(headers):
        page.insert_text((x_edges[column] + 3, y0 + 15), value, fontsize=7)
    for row_index, row in enumerate(rows, start=1):
        for column, value in enumerate(row):
            page.insert_text(
                (x_edges[column] + 3, y0 + row_index * row_height + 15),
                value,
                fontsize=7,
            )


def _insert_borderless_table(page, x_positions, header, rows, header_y):
    for x, value in zip(x_positions, header):
        page.insert_text((x, header_y), value, fontsize=7)
    for row_index, row in enumerate(rows, start=1):
        for x, value in zip(x_positions, row):
            page.insert_text((x, header_y + row_index * 18), value, fontsize=7)


def test_four_mixed_physical_tables_do_not_publish_geometry_duplicate_of_ruled_table():
    document = pymupdf.open()
    page = document.new_page(width=612, height=842)
    _insert_ruled_table(
        page, 40, 45, [55, 210, 75],
        ["ID", "Description", "Qty"],
        [["A1", "Router alpha", "2"], ["A2", "Router beta", "3"]],
    )
    _insert_borderless_table(
        page, [40, 130, 390], ["Code", "Service description", "Hours"],
        [["B1", "Inspection service", "2"], ["B2", "Testing service", "3"]],
        220,
    )
    # The long header phrase is one native cell, but the geometry detector may
    # split it into two adjacent text lanes. Both interpretations describe the
    # same physical region and rows, so only one public table should remain.
    _insert_ruled_table(
        page, 40, 405, [55, 210, 75],
        ["Ref", "Material description", "Count"],
        [["C1", "Cable kit", "4"], ["C2", "Patch panel", "1"]],
    )
    _insert_borderless_table(
        page, [40, 130, 390], ["Key", "Activity", "Amount"],
        [["D1", "Setup service", "100"], ["D2", "Repair service", "200"]],
        620,
    )

    try:
        result = extract_tables_from_page(page, timing_metrics={})
    finally:
        document.close()

    assert result["source_table_count"] == 4
    assert [table["rows"][0][0] for table in result["tables"]] == ["A1", "B1", "C1", "D1"]
    assert [table["column_count"] for table in result["tables"]] == [3, 3, 3, 3]
    assert result["tables"][2]["rows"] == [
        ["C1", "Cable kit", "4"],
        ["C2", "Patch panel", "1"],
    ]
    assert result["tables"][2]["candidate_reconciliation"]["candidate_count"] == 2
    assert result["tables"][2]["review_required"] is True
    assert len(result["tables"][2]["candidate_alternatives"]) == 1
    assert result["tables"][2]["candidate_alternatives"][0]["column_count"] == 4


def test_close_ruled_tables_with_same_column_grid_and_new_header_stay_separate():
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    _insert_ruled_table(
        page, 40, 70, [65, 220, 75],
        ["Ref", "Description", "Qty"],
        [["A1", "First component", "2"], ["A2", "Second component", "3"]],
        row_height=20,
    )
    # New table begins shortly after the previous bottom edge and deliberately
    # reuses the same column boundaries. The repeated header is the physical
    # region break; row-shape similarity must not merge the two tables.
    _insert_ruled_table(
        page, 40, 180, [65, 220, 75],
        ["Ref", "Description", "Qty"],
        [["B1", "Third component", "4"], ["B2", "Fourth component", "5"]],
        row_height=20,
    )

    try:
        result = extract_tables_from_page(page, timing_metrics={})
    finally:
        document.close()

    assert result["source_table_count"] == 2
    assert [table["rows"][0][0] for table in result["tables"]] == ["A1", "B1"]
    assert [table["rows"][-1][0] for table in result["tables"]] == ["A2", "B2"]
