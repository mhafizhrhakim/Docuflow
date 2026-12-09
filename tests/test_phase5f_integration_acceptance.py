"""Phase 5F end-to-end acceptance corpus, generated from scratch.

The fixtures exercise the public document-inspection route and compare every
published physical table against known source cells.  No supplier template,
customer PDF, OCR runtime, or external model is required for these digital-PDF
acceptance cases.
"""
from __future__ import annotations

import pymupdf

from backend.engine.document_parser import inspect_pdf


def _draw_table(page, x, y, widths, rows, *, row_height=24, ruled=True):
    x_positions = [float(x)]
    for width in widths:
        x_positions.append(x_positions[-1] + float(width))
    y_positions = [float(y) + index * float(row_height) for index in range(len(rows) + 1)]

    if ruled:
        shape = page.new_shape()
        for x_pos in x_positions:
            shape.draw_line((x_pos, y_positions[0]), (x_pos, y_positions[-1]))
        for y_pos in y_positions:
            shape.draw_line((x_positions[0], y_pos), (x_positions[-1], y_pos))
        shape.finish(color=(0, 0, 0), width=0.65)
        shape.commit()

    for row_index, row in enumerate(rows):
        for column_index, value in enumerate(row):
            if value:
                page.insert_text(
                    (x_positions[column_index] + 4, y_positions[row_index] + 16),
                    str(value),
                    fontsize=8,
                    fontname="helv",
                )


def _inspect(document: pymupdf.Document):
    payload = document.tobytes()
    document.close()
    result = inspect_pdf(payload, run_ocr=False)
    assert result.get("table_extraction_status") == "completed"
    assert len(result.get("pages") or []) == 1
    return result["pages"][0]


def _table_content(table):
    return table.get("headers", []), table.get("rows", [])


def test_phase5f_mixed_three_table_page_matches_every_ground_truth_cell_and_excludes_prose():
    ruled_a = (
        ["No", "Part description", "Qty", "Unit"],
        [["1", "Valve assembly", "2", "PCS"], ["2", "Pump assembly", "1", "SET"]],
    )
    borderless_b = (
        ["Code", "Service description", "Hours", "Rate"],
        [["S-01", "Inspection work", "3", "45.00"], ["S-02", "Pressure testing", "2", "60.00"]],
    )
    ruled_c = (
        ["Ref", "Material", "Count"],
        [["M-11", "Copper gasket", "12"], ["M-12", "Steel washer", "24"]],
    )

    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((40, 34), "PURCHASE ORDER - SYNTHETIC ACCEPTANCE", fontsize=12)
    page.insert_text((40, 58), "Supplier: Example Industrial Ltd", fontsize=8)
    page.insert_text((40, 72), "Delivery address: 18 Harbor Road, Singapore", fontsize=8)

    _draw_table(page, 40, 105, [38, 235, 55, 65], [ruled_a[0], *ruled_a[1]], ruled=True)
    _draw_table(page, 40, 260, [55, 240, 65, 70], [borderless_b[0], *borderless_b[1]], ruled=False)
    _draw_table(page, 90, 420, [55, 270, 70], [ruled_c[0], *ruled_c[1]], ruled=True)

    # Free-form total and approval/footer prose must not be promoted to tables.
    page.insert_text((360, 710), "Grand Total: USD 1,234.56", fontsize=9)
    page.insert_text((40, 760), "Approved by: Synthetic Test Operator", fontsize=8)

    result_page = _inspect(document)
    tables = result_page["tables"]

    assert len(tables) == 3
    assert [_table_content(table) for table in tables] == [ruled_a, borderless_b, ruled_c]
    assert [table["table_index"] for table in tables] == [1, 2, 3]
    assert all(table.get("table_role") == "line_items" for table in tables)
    assert result_page["region_classification"]["physical_table_count"] == 3
    assert result_page["table_extraction_status"] == "table_found"

    published_text = " ".join(
        str(value)
        for table in tables
        for row in ([table.get("headers", [])] + table.get("rows", []))
        for value in row
    )
    assert "Grand Total" not in published_text
    assert "Example Industrial" not in published_text


def test_phase5f_no_table_page_with_metadata_prose_and_total_returns_no_table():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((42, 45), "DELIVERY INFORMATION", fontsize=13)
    page.insert_text((42, 90), "SHIP TO", fontsize=9)
    page.insert_text((42, 110), "Acme Marine Ltd", fontsize=9)
    page.insert_text((42, 125), "18 Harbor Road, Singapore 048582", fontsize=9)
    page.insert_text((320, 90), "DELIVERY REFERENCES", fontsize=9)
    page.insert_text((320, 110), "Delivery date: 18 November 2026", fontsize=9)
    page.insert_text((320, 125), "Purchase order: PO-2026-118", fontsize=9)
    page.insert_text((42, 220), "All goods remain subject to the standard terms and conditions.", fontsize=9)
    page.insert_text((360, 760), "Grand Total USD 1,234.56", fontsize=9)

    result_page = _inspect(document)

    assert result_page["tables"] == []
    assert result_page["source_table_count"] == 0
    assert result_page["table_extraction_status"] == "no_table_detected"
    assert result_page["region_classification"]["physical_table_count"] == 0


def test_phase5f_single_data_row_ruled_table_is_not_a_false_negative():
    expected = (
        ["Item", "Quantity", "Unit"],
        [["Emergency gasket kit", "1", "SET"]],
    )
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((40, 40), "SINGLE-ROW PHYSICAL GRID", fontsize=12)
    _draw_table(page, 60, 120, [260, 100, 100], [expected[0], *expected[1]], ruled=True)

    result_page = _inspect(document)

    assert len(result_page["tables"]) == 1
    assert _table_content(result_page["tables"][0]) == expected


def test_phase5f_horizontally_adjacent_ruled_tables_remain_two_physical_regions():
    left = (
        ["Item", "Description", "Qty"],
        [["A-01", "Hydraulic pump", "2"], ["A-02", "Seal kit", "5"]],
    )
    right = (
        ["Code", "Work scope", "Hours"],
        [["W-01", "Inspection", "3"], ["W-02", "Load testing", "4"]],
    )
    document = pymupdf.open()
    page = document.new_page(width=792, height=612)
    _draw_table(page, 30, 100, [42, 155, 50], [left[0], *left[1]], ruled=True)
    _draw_table(page, 410, 100, [50, 155, 60], [right[0], *right[1]], ruled=True)

    result_page = _inspect(document)

    assert len(result_page["tables"]) == 2
    assert [_table_content(table) for table in result_page["tables"]] == [left, right]
    assert [table["table_index"] for table in result_page["tables"]] == [1, 2]
    assert result_page["region_classification"]["physical_table_count"] == 2
    assert result_page["region_classification"]["non_table_region_count"] == 1
    assert result_page["region_non_table_candidates"][0]["reason_codes"] == [
        "composite_candidate_spans_multiple_ruled_regions"
    ]
