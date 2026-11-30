"""Regression tests for the public document-metadata extraction contract.

Free-form label/value text is context, not a source-backed table. The public
page extractor therefore keeps its compatibility metadata fields empty and
must not synthesize a table from those text pairs.
"""
from __future__ import annotations

import pymupdf

from backend.engine.table_extractor import extract_tables_from_page


def _assert_no_synthetic_metadata(result: dict) -> None:
    assert result["metadata_items"] == []
    assert result["document_metadata_table"] is None
    assert result["summary_items"] == []


def test_multiple_explicit_label_value_pairs_are_not_promoted_to_tables() -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((32, 210), "Customer reference:", fontsize=10)
    page.insert_text((123, 210), "Gastec Tube", fontsize=10)
    page.insert_text((421, 210), "Delivery:", fontsize=10)
    page.insert_text((491, 210), "Houston", fontsize=10)
    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    _assert_no_synthetic_metadata(result)
    assert result["tables"] == []


def test_currency_note_and_numbered_subfields_are_not_synthetic_tables() -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((57, 100), "Currency", fontsize=10)
    page.insert_text((157, 100), "All prices are quoted in Japanese Yen", fontsize=10)
    page.insert_text((488, 100), "ex works Singapore", fontsize=10)
    page.insert_text((57, 130), "Remarks", fontsize=10)
    page.insert_text((158, 130), "1) Maker", fontsize=10)
    page.insert_text((279, 130), "Fukui Seisakusho", fontsize=10)
    page.insert_text((158, 145), "2) Origin", fontsize=10)
    page.insert_text((279, 145), "Japan", fontsize=10)
    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    _assert_no_synthetic_metadata(result)
    assert result["tables"] == []


def test_explicit_pair_in_single_text_run_is_not_promoted_to_a_table() -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((50, 100), "Delivery date: 13 May 2026", fontsize=10)
    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    _assert_no_synthetic_metadata(result)
    assert result["tables"] == []


def test_url_protocol_is_not_misclassified_as_document_metadata_or_table() -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text(
        (50, 100),
        "All invoices to be uploaded via https://supplier.example/tenant",
        fontsize=10,
    )
    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    _assert_no_synthetic_metadata(result)
    assert result["tables"] == []


def test_metadata_near_a_real_table_does_not_hide_or_join_the_table() -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((421, 100), "Delivery date:", fontsize=10)
    page.insert_text((491, 100), "13 May 2026", fontsize=10)

    # A separate, physically ruled item table below the metadata line.
    x_edges = [52, 180, 380, 560]
    y_edges = [180, 205, 230]
    for y in y_edges:
        page.draw_line((x_edges[0], y), (x_edges[-1], y), color=(0, 0, 0), width=0.7)
    for x in x_edges:
        page.draw_line((x, y_edges[0]), (x, y_edges[-1]), color=(0, 0, 0), width=0.7)
    for x, text in [(58, "Item"), (186, "Description"), (386, "Amount")]:
        page.insert_text((x, 197), text, fontsize=9)
    for x, text in [(58, "A-01"), (186, "Valve assembly"), (386, "125.00")]:
        page.insert_text((x, 222), text, fontsize=9)

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    _assert_no_synthetic_metadata(result)
    assert result["tables"], "The physical item table must remain extractable"
