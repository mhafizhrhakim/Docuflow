"""Regression coverage for source-grounded key/value panel extraction."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pymupdf

from backend.engine.table_extractor import (
    _word_runs_on_visual_baselines,
    extract_tables_from_page,
)
from backend.engine.table_extraction.key_value_extraction import (
    extract_key_value_groups,
    is_consumed_key_value_title_strip,
)


def _draw_invoice_panels(page: pymupdf.Page, *, bordered: bool = True) -> None:
    panels = [(65, 145, 290, 280), (305, 145, 530, 280)]
    if bordered:
        for rect in panels:
            page.draw_rect(rect, color=(0.55, 0.70, 0.68), width=0.8)
            page.draw_rect(
                (rect[0], rect[1], rect[2], rect[1] + 25),
                color=(0.55, 0.70, 0.68),
                fill=(0.90, 0.95, 0.93),
                width=0.5,
            )

    page.insert_text((75, 162), "BILL TO", fontsize=10, fontname="hebo")
    page.insert_text((315, 162), "INVOICE INFORMATION", fontsize=10, fontname="hebo")
    page.insert_text((75, 190), "PT CAKRAWALA MARITIM", fontsize=8)
    page.insert_text(
        (75, 210),
        "Jl. Pelabuhan Raya No. 28, Jakarta Utara 14440, Indonesia",
        fontsize=7,
    )
    page.insert_text((75, 230), "Vessel: MV ARUNIKA", fontsize=8)
    page.insert_text((315, 190), "Invoice date: 10 November 2026", fontsize=8)
    page.insert_text((315, 210), "Reference quotation: QTN-STP-2026-118", fontsize=8)
    page.insert_text((315, 230), "Customer PO: PO-CM-2026-044", fontsize=8)
    page.insert_text((315, 250), "Payment terms: 30 days from invoice date", fontsize=8)


def _draw_item_table(page: pymupdf.Page) -> None:
    rows = [
        ["NO.", "PRODUCT / SERVICE DESCRIPTION", "SKU", "QTY", "UOM", "UNIT PRICE (IDR)", "AMOUNT (IDR)"],
        ["01", "Marine fuel filter element", "STP-FLT-220", "10", "PCS", "185.000", "1.850.000"],
        ["02", "Ball valve stainless steel", "STP-VLV-316", "4", "PCS", "725.000", "2.900.000"],
    ]
    xs = [65, 100, 280, 350, 390, 425, 480, 530]
    ys = [340, 365, 390, 415]
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), color=(0.2, 0.3, 0.3), width=0.5)
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), color=(0.2, 0.3, 0.3), width=0.5)
    for row_index, row in enumerate(rows):
        for column_index, text in enumerate(row):
            page.insert_text(
                (xs[column_index] + 3, ys[row_index] + 16),
                text,
                fontsize=5.8,
            )


def _make_invoice_page(*, bordered: bool = True) -> tuple[pymupdf.Document, pymupdf.Page]:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    _draw_invoice_panels(page, bordered=bordered)
    _draw_item_table(page)
    return document, page



def test_bordered_invoice_panels_are_not_published_as_document_information() -> None:
    document, page = _make_invoice_page(bordered=True)
    try:
        result = extract_tables_from_page(page)
        assert result["status"] == "table_found"
        assert result["metadata_groups"] == []
        assert result["metadata_items"] == []
        assert result["key_value_group_count"] == 0
        assert result["summary_items"] == []
        # The actual item table is unaffected by disabling document-info output.
        assert len(result["tables"]) == 1
        assert result["tables"][0]["headers"][0] == "NO."
        assert result["tables"][0]["rows"][0][0] == "01"
    finally:
        document.close()


def test_unbordered_invoice_panels_are_not_published_as_document_information() -> None:
    document, page = _make_invoice_page(bordered=False)
    try:
        result = extract_tables_from_page(page)
        assert result["metadata_groups"] == []
        assert result["metadata_items"] == []
        assert result["key_value_group_count"] == 0
        assert len(result["tables"]) == 1
        assert result["tables"][0]["headers"][0] == "NO."
        assert result["tables"][0]["rows"][0][0] == "01"
    finally:
        document.close()


def test_unbordered_address_blocks_are_not_promoted_to_metadata_groups() -> None:
    """Two uppercase recipient/company headings do not prove key/value panels."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((65, 162), "TO MASTER OF GAS QUILA", fontsize=10, fontname="hebo")
    page.insert_text((320, 162), "OSM SHIP MANAGEMENT AS", fontsize=10, fontname="hebo")
    for index, text in enumerate((
        "C/O PAL OCEAN PTE LTD",
        "CARGO AGENT BUILDING C",
        "115 AIRPORT CARGO ROAD #02-27/28",
        "SINGAPORE, 819466",
    )):
        page.insert_text((65, 190 + index * 18), text, fontsize=8)
    for index, text in enumerate((
        "PO BOX 1684",
        "SVINODDVEIEN 12",
        "4857 ARENDAL",
        "Norway",
    )):
        page.insert_text((320, 190 + index * 18), text, fontsize=8)
    _draw_item_table(page)

    try:
        result = extract_tables_from_page(page)
        assert result["metadata_groups"] == []
        assert result["metadata_items"] == []
        assert len(result["tables"]) == 1
        assert result["tables"][0]["headers"][0] == "NO."
    finally:
        document.close()


def test_total_amount_summary_label_is_not_a_panel_heading() -> None:
    """A total row followed by remittance prose is not a headed metadata panel."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((70, 162), "TOTAL AMOUNT", fontsize=10, fontname="hebo")
    page.insert_text((440, 162), "USD", fontsize=10, fontname="hebo")
    page.insert_text((70, 190), "Please remit the total amount shown above to EXAMPLE TRADE BANK", fontsize=8)
    page.insert_text((70, 208), "HARBOUR ROAD BRANCH, Sample City. (ACCOUNT NO : 000-XYZ-000000-0)", fontsize=8)
    page.insert_text((70, 226), "by the date of: 28 JUNE", fontsize=8)
    page.insert_text((70, 244), "SWIFT CODE: EXMPXXXX", fontsize=8)
    _draw_item_table(page)

    try:
        result = extract_tables_from_page(page)
        assert result["metadata_groups"] == []
        assert result["metadata_items"] == []
        assert len(result["tables"]) == 1
        assert result["tables"][0]["headers"][0] == "NO."
    finally:
        document.close()


def test_ocr_position_fallback_preserves_whole_long_values_without_panel_borders() -> None:
    document, page = _make_invoice_page(bordered=False)
    try:
        # Mimic an OCR page proxy: source text is represented as positioned
        # words, while the original vector panel borders are unavailable.
        ocr_proxy = SimpleNamespace(
            rect=page.rect,
            number=page.number,
            ocr_word_count=len(page.get_text("words")),
            get_drawings=lambda: [],
        )
        visual_lines = _word_runs_on_visual_baselines(page)
        groups = extract_key_value_groups(
            ocr_proxy,
            visual_lines,
            existing_tables=[{"source_bbox": [65, 340, 530, 415]}],
        )
        by_title = {group["group_title"]: group for group in groups}
        assert set(by_title) == {"BILL TO", "INVOICE INFORMATION"}
        assert "Jl. Pelabuhan Raya No. 28, Jakarta Utara 14440, Indonesia" in [
            row[1] for row in by_title["BILL TO"]["rows"]
        ]
        assert by_title["BILL TO"]["extraction_method"] == "paired_heading_ocr_geometry"
    finally:
        document.close()


def test_key_value_detection_does_not_create_groups_from_a_regular_grid() -> None:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    _draw_item_table(page)
    try:
        result = extract_tables_from_page(page)
        assert not [table for table in result["tables"] if table.get("layout_type") == "key_value_group"]
        assert len(result["tables"]) == 1
    finally:
        document.close()


def test_only_matching_one_row_title_strip_is_consumed() -> None:
    groups = [
        {"group_title": "BILL TO"},
        {"group_title": "INVOICE INFORMATION"},
    ]
    title_strip = {
        "row_count": 1,
        "header_detected": True,
        "headers": ["BILL TO", "INVOICE INFORMATION"],
    }
    unrelated = {
        "row_count": 1,
        "header_detected": True,
        "headers": ["DATE", "REFERENCE"],
    }
    multirow = {
        "row_count": 2,
        "header_detected": False,
        "rows": [["BILL TO", "INVOICE INFORMATION"], ["A", "B"]],
    }
    assert is_consumed_key_value_title_strip(title_strip, groups)
    assert not is_consumed_key_value_title_strip(unrelated, groups)
    assert not is_consumed_key_value_title_strip(multirow, groups)


def test_unlabelled_source_lines_are_not_published_as_document_information() -> None:
    document, page = _make_invoice_page(bordered=True)
    try:
        result = extract_tables_from_page(page)
        assert result["metadata_groups"] == []
        assert result["metadata_items"] == []
        assert result["key_value_group_count"] == 0
        assert len(result["tables"]) == 1
        assert result["tables"][0]["headers"][0] == "NO."
    finally:
        document.close()


def test_vector_panel_geometry_inside_an_existing_grid_is_not_reclassified() -> None:
    document, page = _make_invoice_page(bordered=True)
    try:
        visual_lines = _word_runs_on_visual_baselines(page)
        # These source rectangles represent a reconstructed grid/header region
        # occupying the top strip of each panel. The larger vector rectangles
        # must not be reinterpreted as separate key/value panels.
        existing_tables = [
            {"source_bbox": [65, 145, 290, 185], "column_count": 2, "headers": ["A", "B"]},
            {"source_bbox": [305, 145, 530, 185], "column_count": 2, "headers": ["A", "B"]},
        ]
        groups = extract_key_value_groups(page, visual_lines, existing_tables)
        assert groups == []
    finally:
        document.close()


def test_title_case_field_labels_are_not_promoted_to_overlapping_panel_titles() -> None:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)

    # Two top information regions contain title-case field labels with body-size
    # typography. Nested rectangles around these fields must not create two
    # overlapping key/value groups per lane.
    for outer, inner in (
        ((42.5, 210.0, 177.1, 266.1), (42.5, 232.8, 177.1, 266.1)),
        ((322.2, 210.0, 566.5, 266.4), (322.2, 233.1, 566.5, 266.4)),
    ):
        page.draw_rect(outer, color=(0.3, 0.3, 0.3), width=0.5)
        page.draw_rect(inner, color=(0.3, 0.3, 0.3), width=0.5)

    page.insert_text((49, 222), "Your Order No.", fontsize=8, fontname="hebo")
    page.insert_text((49, 241), "PO-2026-001", fontsize=8)
    page.insert_text((49, 254), "Hull No.", fontsize=8, fontname="hebo")
    page.insert_text((49, 264), "HULL-001", fontsize=8)
    page.insert_text((329, 222), "Payment Terms", fontsize=8, fontname="hebo")
    page.insert_text((329, 241), "30 days", fontsize=8)
    page.insert_text((329, 254), "Our Order No.", fontsize=8, fontname="hebo")
    page.insert_text((329, 264), "OUR-2026-001", fontsize=8)

    # Genuine section titles use uppercase typography and remain eligible.
    # Panel bounds include the full heading extents as well as body lines.
    for rect in ((42.5, 343.0, 190.0, 421.7), (321.9, 343.0, 480.0, 410.4)):
        page.draw_rect(rect, color=(0.3, 0.3, 0.3), width=0.5)
    page.insert_text((49, 360), "TO MASTER OF GAS QUILA", fontsize=10, fontname="hebo")
    page.insert_text((49, 380), "Vessel contact", fontsize=8)
    page.insert_text((49, 397), "Operations department", fontsize=8)
    page.insert_text((49, 414), "Jakarta", fontsize=8)
    page.insert_text((329, 360), "OSM SHIP MANAGEMENT AS", fontsize=10, fontname="hebo")
    page.insert_text((329, 380), "Ship manager", fontsize=8)
    page.insert_text((329, 397), "Purchasing department", fontsize=8)
    page.insert_text((329, 407), "Oslo", fontsize=8)

    try:
        visual_lines = _word_runs_on_visual_baselines(page)
        groups = extract_key_value_groups(
            page,
            visual_lines,
            existing_tables=[{"source_bbox": [42.5, 274.0, 566.7, 290.9]}],
        )
        assert {group["group_title"] for group in groups} == {
            "TO MASTER OF GAS QUILA",
            "OSM SHIP MANAGEMENT AS",
        }
    finally:
        document.close()


def test_aligned_metadata_headings_without_a_source_grid_are_not_synthetic_tables() -> None:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((70, 100), "PURCHASE DETAILS", fontsize=10, fontname="hebo")
    page.insert_text((320, 100), "SUPPLIER INFORMATION", fontsize=10, fontname="hebo")
    page.insert_text((70, 130), "Order reference: PO-2026-001", fontsize=8)
    page.insert_text((70, 150), "Requested by: Operations", fontsize=8)
    page.insert_text((70, 170), "Delivery location: Jakarta", fontsize=8)
    page.insert_text((320, 130), "Supplier: Example Vendor", fontsize=8)
    page.insert_text((320, 150), "Contact: Purchasing Team", fontsize=8)
    page.insert_text((320, 170), "Email: vendor@example.invalid", fontsize=8)
    try:
        result = extract_tables_from_page(page)
        assert result["status"] == "no_table_detected"
        assert result["source_table_count"] == 0
        assert result["tables"] == []
    finally:
        document.close()
