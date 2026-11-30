"""Ruled boxes whose body cells hold several printed lines (QUOTATION TO case).

Regression for: body row of a 2-column box with a shaded header bar was dropped
(tall-row rule) on digital pages, and split mid-sentence on scans (OCR baseline
row inference treated stacked text lines as rows).
"""
from __future__ import annotations

import pymupdf
import pytest

from backend.engine.table_extractor import extract_tables_from_page

LEFT = ["PT CAKRAWALA MARITIM", "Jl. Pelabuhan Raya No. 28, Jakarta Utara 14440", "Attn: Procurement Department", "Vessel: MV ARUNIKA"]
RIGHT = ["Issue date: 10 November 2026", "Valid until: 24 November 2026", "Customer PO ref.: PO-CM-2026-044", "Delivery terms: To vessel / nominated port"]


def _box_page() -> tuple[pymupdf.Document, pymupdf.Page]:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    x0, xm, x1, y0, yh, y1 = 58, 302, 545, 140, 156, 215
    page.draw_rect(pymupdf.Rect(x0, y0, x1, yh), color=(0.6, 0.65, 0.7), fill=(0.85, 0.88, 0.92), width=0.5)
    page.draw_rect(pymupdf.Rect(x0, y0, x1, y1), color=(0.6, 0.65, 0.7), width=0.5)
    page.draw_line((xm, y0), (xm, y1), color=(0.6, 0.65, 0.7), width=0.5)
    page.insert_text((64, 151), "QUOTATION TO", fontsize=7, fontname="hebo")
    page.insert_text((308, 151), "QUOTE DETAILS", fontsize=7, fontname="hebo")
    for i, (left, right) in enumerate(zip(LEFT, RIGHT)):
        page.insert_text((64, 167 + i * 9), left, fontsize=6.5)
        page.insert_text((308, 167 + i * 9), right, fontsize=6.5)
    return doc, page


def _assert_box(table: dict) -> None:
    assert table["headers"] == ["QUOTATION TO", "QUOTE DETAILS"]
    assert len(table["rows"]) == 1
    left, right = table["rows"][0]
    assert [line.replace("JI.", "Jl.") for line in left.split("\n")] == LEFT
    assert right.split("\n") == RIGHT


def test_digital_box_keeps_tall_multiline_body_row_and_shaded_header():
    doc, page = _box_page()
    try:
        result = extract_tables_from_page(page)
    finally:
        doc.close()
    _assert_box(result["tables"][0])


def test_scanned_box_does_not_split_a_multiline_cell_into_rows():
    from backend.engine.ocr_adapter import ocr_dependencies_available, run_ocr_for_page

    if not ocr_dependencies_available():
        pytest.skip("RapidOCR + ONNX Runtime are not installed")
    doc, page = _box_page()
    pix = page.get_pixmap(dpi=200)
    scan = pymupdf.open()
    scan_page = scan.new_page(width=595, height=842)
    scan_page.insert_image(scan_page.rect, stream=pix.tobytes("png"))
    try:
        result = extract_tables_from_page(run_ocr_for_page(scan_page, dpi=200))
    finally:
        doc.close()
        scan.close()
    _assert_box(result["tables"][0])


def test_item_rows_with_wrapped_descriptions_stay_flattened_without_header():
    """Continuation page of an item table (no header row): numbered rows whose
    description wraps over two printed lines keep the established one-line
    description (regression of v2.3)."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xs = [40, 80, 380, 440, 520]
    ys = [100, 130, 160, 190]
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.5)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.5)
    rows = [
        ("8", ["FLANGE STAINLESS STEEL WELDING, SLIP-ON FLAT FACE", "10KG-100MM"], "4", "PCS"),
        ("9", ["GASKET SHEET NON-ASBESTOS 1.5MM", "1500X1500MM"], "2", "SHT"),
        ("10", ["BALL VALVE STAINLESS STEEL 316", "1 INCH BSP THREADED"], "6", "PCS"),
    ]
    for r, (number, lines, qty, unit) in enumerate(rows):
        top = ys[r]
        page.insert_text((xs[0] + 4, top + 12), number, fontsize=7)
        for k, line in enumerate(lines):
            page.insert_text((xs[1] + 4, top + 12 + k * 9), line, fontsize=7)
        page.insert_text((xs[2] + 4, top + 12), qty, fontsize=7)
        page.insert_text((xs[3] + 4, top + 12), unit, fontsize=7)
    try:
        result = extract_tables_from_page(page)
    finally:
        doc.close()
    table = result["tables"][0]
    descriptions = [row[1] for row in table["rows"]]
    assert all("\n" not in value for value in descriptions), descriptions
    assert descriptions[0] == "FLANGE STAINLESS STEEL WELDING, SLIP-ON FLAT FACE 10KG-100MM"
    assert table.get("multiline_cells") is False
