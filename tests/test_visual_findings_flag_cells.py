"""Coloured regions listed in the page review panel are marked on the cells too
(digital pages included), so the yellow labels match the panel."""
from __future__ import annotations

import pymupdf

from backend.engine.table_extractor import extract_tables_from_page


def _page_with_stamp_over_info_box():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    xs, ys = [40, 140, 320], [60, 80, 100]
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.6)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.6)
    page.insert_text((44, 74), "Supplier", fontsize=8)
    page.insert_text((144, 74), "PT SAMUDRA Komplek Industri", fontsize=8)
    page.insert_text((44, 94), "PO No", fontsize=8)
    page.insert_text((144, 94), "PO-2026-001", fontsize=8)
    xs, ys = [40, 80, 300, 360, 440], [140, 158, 176, 194, 212, 230]
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.6)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.6)
    for column, label in enumerate(["No", "Description", "Qty", "Amount"]):
        page.insert_text((xs[column] + 3, ys[0] + 13), label, fontsize=8)
    for row in range(4):
        for column, value in enumerate([str(row + 1), f"Item {row + 1} spare part", "2", "1,000"]):
            page.insert_text((xs[column] + 3, ys[row + 1] + 13), value, fontsize=8)
    page.draw_circle((230, 72), 26, color=(0.1, 0.2, 0.9), fill=(0.3, 0.4, 1.0), fill_opacity=0.35, width=2)
    return doc, page


def test_digital_stamp_finding_marks_the_cells_it_covers() -> None:
    doc, page = _page_with_stamp_over_info_box()
    try:
        result = extract_tables_from_page(page)
    finally:
        doc.close()

    info = next(table for table in result["tables"] if table.get("table_role") == "document_info")
    items = next(table for table in result["tables"] if table.get("table_role") == "line_items")
    assert info["rows"][0][1] == "PT SAMUDRA Komplek Industri"  # text never changed
    assert info["cell_review_flags"][0][1] is True
    assert info["cell_review_flags"][0][0] is False  # label cell outside the stamp
    assert "visual_annotation_overlap" in info["row_review_reasons"][0]
    assert not any(any(row) for row in items.get("cell_review_flags") or [])
    finding = next(issue for issue in result["page_review_issues"] if issue["code"] == "possible_visual_annotation_region")
    assert {"table_index": info["table_index"], "row_index": 0, "column_index": 1} in finding["linked_cells"]


def test_finding_outside_every_table_links_no_cells() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 60), "PT SAMUDRA letterhead", fontsize=10)
    page.draw_circle((110, 57), 20, color=(0.9, 0.1, 0.1), fill=(1.0, 0.3, 0.3), fill_opacity=0.35, width=2)
    try:
        result = extract_tables_from_page(page)
    finally:
        doc.close()

    findings = [issue for issue in result["page_review_issues"] if issue["code"] == "possible_visual_annotation_region"]
    assert findings and all(issue.get("linked_cells") == [] for issue in findings)
