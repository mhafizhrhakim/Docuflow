"""Regression: document totals never become item rows of the item table.

A totals block with two or more label/value lines is published as its own
summary table (role "summary"), directly after the item table, with the source
labels and values unchanged. It is never merged into the item table."""
from __future__ import annotations

import pymupdf

from backend.engine.table_extractor import (
    _suppress_duplicate_ocr_header_rows,
    extract_tables_from_page,
)


def _make_invoice_page_with_free_form_totals() -> tuple[pymupdf.Document, pymupdf.Page]:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)

    # One physically ruled item table.
    x_edges = [42, 92, 320, 390, 460, 570]
    y_edges = [100, 124, 148, 172]
    for y in y_edges:
        page.draw_line((x_edges[0], y), (x_edges[-1], y), width=0.6)
    for x in x_edges:
        page.draw_line((x, y_edges[0]), (x, y_edges[-1]), width=0.6)

    rows = [
        ["No.", "Description", "Qty", "Unit Price", "Amount"],
        ["1", "Marine valve assembly", "2", "125.00", "250.00"],
        ["2", "Filter element", "4", "25.00", "100.00"],
    ]
    for row_index, row in enumerate(rows):
        for column_index, value in enumerate(row):
            page.insert_text(
                (x_edges[column_index] + 3, y_edges[row_index] + 17),
                value,
                fontsize=8,
            )

    # Amount-like information outside the physical item grid. It is deliberately
    # plain text, not another ruled table.
    page.insert_text((70, 225), "Subtotal:", fontsize=9)
    page.insert_text((490, 225), "350.00", fontsize=9)
    page.insert_text((70, 249), "Tax:", fontsize=9)
    page.insert_text((490, 249), "35.00", fontsize=9)
    page.insert_text((70, 273), "Grand total:", fontsize=9)
    page.insert_text((490, 273), "385.00", fontsize=9)
    return document, page


def test_free_form_totals_stay_out_of_item_rows_and_form_a_separate_summary_table():
    document, page = _make_invoice_page_with_free_form_totals()
    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["status"] == "table_found"
    assert result["source_table_count"] == 2
    assert len(result["tables"]) == 2
    table, summary = result["tables"]
    assert summary["table_role"] == "summary"
    assert summary["rows"] == [["Subtotal", "350.00"], ["Tax", "35.00"], ["Grand total", "385.00"]]
    assert table.get("financial_summary_items") == []
    assert table["headers"] == ["No.", "Description", "Qty", "Unit Price", "Amount"]
    assert table["rows"] == [
        ["1", "Marine valve assembly", "2", "125.00", "250.00"],
        ["2", "Filter element", "4", "25.00", "100.00"],
    ]
    assert table.get("table_role") != "summary"
    assert table.get("layout_type") != "borderless_summary"
    assert result["summary_items"] == []
    assert result["metadata_groups"] == []
    assert result["metadata_items"] == []


def test_suppresses_only_exact_duplicate_ocr_header_rows():
    table = {
        "headers": ["Code", "Description", "Amount"],
        "rows": [
            ["Code", "Description", "Amount"],
            ["A-01", "Marine valve", "100.00"],
        ],
        "row_source_bboxes": [[10, 20, 200, 30], [10, 40, 200, 50]],
    }
    _suppress_duplicate_ocr_header_rows(table)
    assert table["rows"] == [["A-01", "Marine valve", "100.00"]]
    assert table["row_count"] == 1
    assert table["duplicate_header_rows_removed"] == 1


def test_keeps_data_row_that_only_shares_one_header_term():
    table = {
        "headers": ["Code", "Description", "Amount"],
        "rows": [["A-01", "Amount adjustment component", "100.00"]],
    }
    _suppress_duplicate_ocr_header_rows(table)
    assert len(table["rows"]) == 1


def test_duplicate_header_suppression_does_not_delete_later_matching_data():
    table = {
        "headers": ["Code", "Description", "Amount"],
        "rows": [
            ["Code", "Description", "Amount"],
            ["A-01", "Marine valve", "100.00"],
            ["A-02", "Another valve", "200.00"],
            ["Code", "Description", "Amount"],
        ],
    }
    _suppress_duplicate_ocr_header_rows(table)
    assert table["rows"] == [
        ["A-01", "Marine valve", "100.00"],
        ["A-02", "Another valve", "200.00"],
        ["Code", "Description", "Amount"],
    ]
