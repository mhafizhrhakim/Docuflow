"""'Perlu diperiksa' must always say what to check; a header-less unit lane keeps
an empty header as printed (digital PO)."""
from __future__ import annotations

import pymupdf

from backend.engine.table_extraction.structural_recognition import annotate_table_structure
from backend.engine.table_extractor import extract_tables_from_page


def _table_with_context(context_type: str, box: list[float]) -> dict:
    return {
        "headers": ["#", "Description", "Qty"],
        "rows": [["1", "Rags", "300"], ["2", "Hoist", "2"]],
        "row_count": 2,
        "column_count": 3,
        "source_bbox": [10, 100, 580, 200],
        "row_source_bboxes": [[10, 120, 580, 140], [10, 160, 580, 180]],
        "context_rows": [{"type": context_type, "text": "# Description Qty", "row_index": 1, "source_bbox": box}],
    }


def test_repeated_header_banner_and_short_section_heading_are_not_review_items() -> None:
    for context_type, box in (
        ("repeated_header", [10, 140, 580, 158]),
        ("possible_section_heading", [10, 140, 560, 158]),
        ("possible_section_heading", [12, 140, 120, 158]),  # "Chain Hoists Spur-gear"
    ):
        table = _table_with_context(context_type, box)
        annotate_table_structure(table)
        assert not table.get("review_required"), context_type


def test_uncertain_context_is_explained_in_the_review_list() -> None:
    table = _table_with_context("unclassified_context", [300, 140, 580, 158])
    annotate_table_structure(table)

    assert table["review_required"] is True
    codes = [issue["code"] for issue in table["review_issues"]]
    assert "context_row_needs_review" in codes
    assert all(issue.get("message") for issue in table["review_issues"])


def test_unit_lane_without_header_sits_under_the_quantity_header() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(pymupdf.Rect(80, 200, 560, 214), color=None, fill=(0.75, 0.75, 0.75))
    for x, text in ((84, "L.no"), (140, "Qty"), (200, "Description"), (440, "Unit price"), (510, "Total price")):
        page.insert_text((x, 211), text, fontsize=9)
    y = 235
    for row in (("1", "300", "KGM", "Wiping Rags"), ("2", "2", "SET", "Hoist chain"),
                ("3", "10", "PCS", "Shackle bow type"), ("4", "4", "SET", "Wire rope clip")):
        page.insert_text((96, y), row[0], fontsize=9)
        page.insert_text((160 - pymupdf.get_text_length(row[1], fontsize=9), y), row[1], fontsize=9)
        page.insert_text((165, y), row[2], fontsize=8)
        page.insert_text((200, y), row[3], fontsize=9)
        page.insert_text((470, y), "0.00", fontsize=9)
        page.insert_text((540, y), "0.00", fontsize=9)
        y += 34
    try:
        table = extract_tables_from_page(page)["tables"][0]
    finally:
        doc.close()

    assert table["headers"] == ["L.no", "Qty", "Qty unit", "Description", "Unit price", "Total price"]
    # As printed: "Qty" only over the numbers, the unit lane has no label.
    assert table["header_rows"] == [["L.no", "Qty", "", "Description", "Unit price", "Total price"]]
    assert [cell["text"] for cell in table["header_cells"]] == ["L.no", "Qty", "", "Description", "Unit price", "Total price"]
    assert all(cell["colspan"] == 1 for cell in table["header_cells"])
    assert table["rows"][0][:4] == ["1", "300", "KGM", "Wiping Rags"]


def test_heading_like_line_with_an_amount_stays_a_marked_review_item() -> None:
    table = _table_with_context("possible_section_heading", [300, 140, 400, 158])
    table["context_rows"][0]["text"] = "Freight 1,250.00"
    annotate_table_structure(table)

    assert table["review_required"] is True
    assert table["context_rows"][0]["review_required"] is True
    assert any(issue["code"] == "context_row_needs_review" for issue in table["review_issues"])
