"""Regression checks for explicit extraction roles and unified metadata layout."""
from __future__ import annotations

from backend.engine.table_extractor import (
    _extract_from_native_candidates,
)



def test_native_item_table_has_explicit_role_without_fixed_header_schema() -> None:
    box = lambda x0, y0, x1, y1: (float(x0), float(y0), float(x1), float(y1))
    rows = [
        ["Reference", "Units", "Description"],
        ["PX-17", "2", "Pressure relief assembly"],
        ["PX-18", "1", "Spare valve kit"],
    ]
    cell_bboxes = [
        [box(40, 100, 105, 115), box(110, 100, 150, 115), box(160, 100, 310, 115)],
        [box(40, 130, 105, 145), box(110, 130, 150, 145), box(160, 130, 310, 145)],
        [box(40, 152, 105, 167), box(110, 152, 150, 167), box(160, 152, 310, 167)],
    ]
    candidate = {
        "strategy": "lines",
        "rows": rows,
        "row_bboxes": [box(40, 100, 310, 115), box(40, 130, 310, 145), box(40, 152, 310, 167)],
        "cell_bboxes": cell_bboxes,
        "bbox": box(40, 100, 310, 167),
        "column_count": 3,
    }

    tables, data_bottom = _extract_from_native_candidates([candidate])

    assert data_bottom is not None
    assert len(tables) == 1
    assert tables[0]["table_role"] == "line_items"
    assert tables[0]["layout_type"] == "item_table"
    assert tables[0]["is_source_table"] is True
    assert tables[0]["headers"] == ["Reference", "Units", "Description"]
    assert tables[0]["rows"] == rows[1:]


def test_metadata_only_page_stays_separate_from_native_table_count() -> None:
    import pymupdf

    from backend.engine.table_extractor import extract_tables_from_page

    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    for label_x, value_x, y, label, value in [
        (48, 180, 80, "Fabricator", "Northwind Industrial Ltd."),
        (48, 180, 104, "Asset", "Vessel 17"),
        (48, 180, 128, "Requested by", "Technical Operations"),
    ]:
        page.insert_text((label_x, y), label, fontsize=10)
        page.insert_text((value_x, y), value, fontsize=10)

    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["status"] == "no_table_detected"
    assert result["source_table_count"] == 0
    assert result["tables"] == []
    assert result["metadata_items"] == []
    assert result["document_metadata_table"] is None
    assert result["summary_items"] == []


def test_sentence_fragment_is_not_misclassified_as_document_metadata() -> None:
    import pymupdf

    from backend.engine.table_extractor import extract_tables_from_page

    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((24, 90), "with all applicable provisions.", fontsize=9)
    page.insert_text(
        (310, 90),
        "For full details, please refer to the complete document available at Standard Terms and",
        fontsize=9,
    )
    try:
        result = extract_tables_from_page(page)
    finally:
        document.close()

    assert result["status"] == "no_table_detected"
    assert result["tables"] == []
    assert result["metadata_items"] == []
    assert result["document_metadata_table"] is None


def test_sparse_unheaded_label_band_is_not_classified_as_line_items() -> None:
    from backend.engine.table_extractor import _looks_like_sparse_form_band

    assert _looks_like_sparse_form_band(
        [], [["Component Info :", "", "", "Specification :"]], 4
    ) is True
    assert _looks_like_sparse_form_band(
        [], [["PX-17", "2", "", "Pressure relief assembly"]], 4
    ) is False
    assert _looks_like_sparse_form_band(
        ["Code", "Description"], [["PX-17", "Pressure relief assembly"]], 2
    ) is False
