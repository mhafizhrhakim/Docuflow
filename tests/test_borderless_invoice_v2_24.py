"""v2.24: a dense borderless invoice table, digital and scanned. Invented data.

The layout: no cell borders, a rule under the header, a column labelled only
"%" with "Discount" stacked above it, "Type: ..." lines that open a group of
items (also between two items), a subtotal/total block whose total sits lower,
a caption printed just above a second table, and a letterhead footer with phone
and bank numbers on every page. Rows are one text line apart.
"""
from __future__ import annotations

import pymupdf
import pytest

from backend.engine import document_parser as dp
from backend.engine.ocr_adapter import OCRPageProxy, page_shear_offset, render_source_crop
from backend.engine.table_extraction import pipeline
from backend.engine.table_extractor import extract_tables_from_page

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

HEADERS = ["No.", "Description", "Quantity", "Unit Price", "Discount %", "Net Price", "Amount"]
GROUP_A = "Type: Hydraulic Pump Model K-40"
GROUP_B = "Type: Freight"
ITEMS = [
    ("5101", "Bearing housing, front", "2", "1200,00", "10", "1080,00", "2160,00"),
    ("5102", "Shaft seal kit", "4", "85,00", "10", "76,50", "306,00"),
    ("7720KT", "7720KT Overhaul kit piston", "1", "15400,00", "10", "13860,00", "13860,00"),
    ("5108", "O-ring 120", "8", "12,00", "10", "10,80", "86,40"),
    ("5110", "Filter element, suction", "3", "640,00", "10", "576,00", "1728,00"),
    ("6031", "Valve plate, HP", "2", "2210,00", "10", "1989,00", "3978,00"),
    ("6032", "Valve spring set", "2", "315,00", "10", "283,50", "567,00"),
    ("6040", "Gasket, cylinder head", "6", "48,00", "10", "43,20", "259,20"),
    ("6041", "Stud M10x60 coated", "12", "22,00", "10", "19,80", "237,60"),
    ("6050", "Copper washer 3/4\"", "10", "9,00", "10", "8,10", "81,00"),
]
FREIGHT = ("F1", "Freight charge", "1", "350,00", "", "350,00", "350,00")
# Right edges of the numeric columns and left edges of the text columns.
TEXT_X = {0: 30.0, 1: 90.0}
RIGHT_X = {2: 368.0, 3: 411.5, 4: 448.0, 5: 489.5, 6: 540.0}
FONT = 7.0
PITCH = 10.0


def _right(page, text, x_right, y, font="helv", size=FONT):
    width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
    page.insert_text((x_right - width, y), text, fontsize=size, fontname=font)


def _row(page, values, y):
    for column, value in enumerate(values):
        if not value:
            continue
        if column in TEXT_X:
            page.insert_text((TEXT_X[column], y), value, fontsize=FONT, fontname="helv")
        else:
            _right(page, value, RIGHT_X[column], y)


def _letterhead_footer(page):
    rule = page.new_shape()
    rule.draw_line((30, 765), (565, 765))
    rule.finish(color=(0, 0, 0), width=0.6)
    rule.commit()
    lines = [
        ("Nordvik Kompressor AS", "Tel. +00 55 01 23 45", "Fjordbank ASA"),
        ("Kaiveien 12", "service@nordvik.example", "Account: 9710 05 12345"),
        ("5003 BERGEN", "www.nordvik.example", "BIC: FJORNO22XXX"),
        ("NORWAY", "NO 912 345 678 VAT", "IBAN: NO93 9710 0512 345"),
    ]
    for index, (left, middle, right) in enumerate(lines):
        y = 780 + index * 11.0
        page.insert_text((30, y), left, fontsize=8, fontname="hebo" if index == 0 else "helv")
        page.insert_text((270, y), middle, fontsize=8, fontname="helv")
        page.insert_text((381, y), right, fontsize=8, fontname="helv")


def _invoice_document(discount_caption=True):
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((350, 110), "Invoice", fontsize=16, fontname="hebo")
    page.insert_text((350, 130), "880042", fontsize=16, fontname="hebo")
    page.insert_text((30, 330), "Shipped from Warehouse Nordvik, NORWAY:", fontsize=7, fontname="hebo")
    page.insert_text((30, 342), "1 CS. gross/net 20/18 kg", fontsize=7, fontname="helv")
    header_y = 370.0
    if discount_caption:
        _right(page, "Discount", 446.0, header_y - 9.3, font="hebo")
    page.insert_text((TEXT_X[0], header_y), "No.", fontsize=FONT, fontname="hebo")
    page.insert_text((TEXT_X[1], header_y), "Description", fontsize=FONT, fontname="hebo")
    for column, label in ((2, "Quantity"), (3, "Unit Price"), (4, "%"), (5, "Net Price"), (6, "Amount")):
        _right(page, label, RIGHT_X[column], header_y, font="hebo")
    rule = page.new_shape()
    for left, right in ((29, 88), (88, 220), (220, 335), (335, 370), (370, 414), (414, 450), (450, 491), (491, 540)):
        rule.draw_line((left, header_y + 3.5), (right, header_y + 3.5))
    rule.finish(color=(0, 0, 0), width=0.5)
    rule.commit()
    y = header_y + 20.0
    page.insert_text((TEXT_X[1], y), GROUP_A, fontsize=FONT, fontname="helv")
    for item in ITEMS:
        y += PITCH
        _row(page, item, y)
    y += PITCH
    page.insert_text((TEXT_X[1], y), GROUP_B, fontsize=FONT, fontname="helv")
    y += PITCH
    _row(page, FREIGHT, y)
    total_rule = page.new_shape()
    total_rule.draw_line((335, y + 7), (540, y + 7))
    total_rule.finish(color=(0, 0, 0), width=0.6)
    total_rule.commit()
    _right(page, "Subtotal NOK Excl. VAT", 448.0, y + 17, font="hebo")
    _right(page, "23 613,20", 538.0, y + 17, font="hebo")
    _right(page, "Total NOK", 447.0, y + 51, font="hebo")
    _right(page, "23 613,20", 540.0, y + 51, font="hebo")
    _letterhead_footer(page)

    second = document.new_page(width=595, height=842)
    second.insert_text((350, 110), "Invoice", fontsize=16, fontname="hebo")
    second.insert_text((30, 207), "VAT Amount Specification", fontsize=8, fontname="hebo")
    second.insert_text((30, 218), "VAT Identifier", fontsize=8, fontname="hebo")
    for label, x_right in (("VAT %", 211.0), ("Line Amount", 283.0), ("VAT Base", 358.5), ("VAT Amount", 439.5)):
        _right(second, label, x_right, 218, font="hebo", size=8)
    for y, values in ((238, ("EXEMPT", "0", "23 613,20", "23 613,20", "0,00")),
                      (258, ("Total", "", "23 613,20", "23 613,20", "0,00"))):
        second.insert_text((30, y), values[0], fontsize=8, fontname="helv")
        for value, x_right in zip(values[1:], (211.0, 283.0, 358.5, 439.5)):
            if value:
                _right(second, value, x_right, y, size=8)
    _letterhead_footer(second)
    return document


def _data_tables(page_result):
    return [table for table in page_result["tables"] if table.get("detection_strategy") != "financial_summary_block"]


def _expected_rows():
    return [list(item) for item in ITEMS] + [list(FREIGHT)]


def _assert_invoice_table(table, headers=HEADERS):
    assert table["headers"] == headers
    assert table["rows"] == _expected_rows()
    sections = [row for row in table.get("context_rows") or [] if row.get("type") == "section_context"]
    assert [row["text"] for row in sections] == [GROUP_A, GROUP_B]
    # The second group heading sits between the last pump item and the freight row.
    row_tops = [box[1] for box in table["row_source_bboxes"]]
    group_b_middle = (sections[1]["source_bbox"][1] + sections[1]["source_bbox"][3]) / 2
    assert row_tops[-2] < group_b_middle < row_tops[-1]
    assert not any("Type:" in row[1] for row in table["rows"])
    assert not any(
        row.get("type") == "item_attribute_continuation" for row in table.get("context_rows") or []
    )


@pytest.fixture(scope="module")
def digital_result():
    document = _invoice_document()
    try:
        return dp.inspect_pdf(document.tobytes(), run_ocr=False)
    finally:
        document.close()


def test_digital_discount_column_under_a_stacked_label_is_kept(digital_result):
    tables = _data_tables(digital_result["pages"][0])
    assert len(tables) == 1
    _assert_invoice_table(tables[0])


def test_digital_footer_total_printed_lower_is_still_the_tables_total(digital_result):
    summary = [
        table for table in digital_result["pages"][0]["tables"]
        if table.get("detection_strategy") == "financial_summary_block"
    ]
    assert len(summary) == 1
    assert summary[0]["rows"] == [["Subtotal NOK Excl. VAT", "23 613,20"], ["Total NOK", "23 613,20"]]


def test_digital_caption_above_the_header_is_the_title_not_a_label(digital_result):
    tables = _data_tables(digital_result["pages"][1])
    assert len(tables) == 1
    assert tables[0]["headers"][0] == "VAT Identifier"
    assert tables[0]["table_title"] == "VAT Amount Specification"
    assert [row[0] for row in tables[0]["rows"]] == ["EXEMPT", "Total"]


def test_digital_symbol_column_without_a_caption_is_kept_by_its_numbers():
    # v2.25: "%" alone over its own column of numbers.
    document = _invoice_document(discount_caption=False)
    try:
        result = dp.inspect_pdf(document.tobytes(), run_ocr=False)
    finally:
        document.close()
    tables = _data_tables(result["pages"][0])
    assert len(tables) == 1
    _assert_invoice_table(tables[0], HEADERS[:4] + ["%"] + HEADERS[5:])


def _scan(document, angle_degrees, dpi=200):
    """A rendered, tilted page and OCR-like word boxes for it.

    OCR boxes are taller than the glyphs (about 1.6x the font size), so on
    rows one line apart the boxes of neighbouring lines overlap, as on real
    scans of this layout.
    """
    page = document[0]
    pixmap = page.get_pixmap(dpi=dpi)
    image = np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.h, pixmap.w, pixmap.n)[:, :, :3].copy()
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle_degrees, 1.0)
    rotated = cv2.warpAffine(image, matrix, (width, height), borderValue=(255, 255, 255))
    ok, encoded = cv2.imencode(".png", rotated)
    assert ok
    scan = pymupdf.open()
    scan_page = scan.new_page(width=page.rect.width, height=page.rect.height)
    scan_page.insert_image(scan_page.rect, stream=encoded.tobytes())
    scale = dpi / 72.0
    entries = []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        pad = (y1 - y0) * 0.32
        corners = [(x0, y0 - pad), (x1, y0 - pad), (x1, y1 + pad), (x0, y1 + pad)]
        points = []
        for px, py in corners:
            ix, iy = px * scale, py * scale
            points.append((
                matrix[0][0] * ix + matrix[0][1] * iy + matrix[0][2],
                matrix[1][0] * ix + matrix[1][1] * iy + matrix[1][2],
            ))
        entries.append({"text": text, "raw_text": text, "confidence": 0.99, "points": points})
    return scan, OCRPageProxy(scan_page, entries, width, height, 0.0, dpi=dpi, stamp_regions=[])


@pytest.mark.parametrize("angle,caption", [(0.0, True), (-1.5, True), (-1.5, False)])
def test_scanned_dense_rows_keep_every_item_and_column(angle, caption):
    document = _invoice_document(discount_caption=caption)
    scan, proxy = _scan(document, angle)
    try:
        result = extract_tables_from_page(proxy)
        tables = _data_tables(result)
        # The letterhead footer (phone, bank numbers) is page furniture.
        assert len(tables) == 1
        _assert_invoice_table(tables[0], HEADERS if caption else HEADERS[:4] + ["%"] + HEADERS[5:])
        freight = len(ITEMS)
        assert tables[0]["rows"][freight][4] == ""
    finally:
        scan.close()
        document.close()


def _tilted_cells_page(angle_degrees=-2.5, dpi=200):
    """Two value cells far right on a tilted scan; one row has no value."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    for index in range(8):
        y = 200 + index * 12
        page.insert_text((40, y), f"{100 + index}", fontsize=8, fontname="helv")
        page.insert_text((90, y), f"Spare part steel grade {index} long", fontsize=8, fontname="helv")
        _right(page, str(index + 2), 400, y, size=8)
        if index != 4:
            _right(page, f"{(index + 1) * 11},00", 540, y, size=8)
    scan_document = document
    result = _scan_page(scan_document[0], angle_degrees, dpi)
    return document, result


def _scan_page(page, angle_degrees, dpi, detect_stamps=False):
    pixmap = page.get_pixmap(dpi=dpi)
    image = np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.h, pixmap.w, pixmap.n)[:, :, :3].copy()
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle_degrees, 1.0)
    rotated = cv2.warpAffine(image, matrix, (width, height), borderValue=(255, 255, 255))
    ok, encoded = cv2.imencode(".png", rotated)
    assert ok
    scan = pymupdf.open()
    scan_page = scan.new_page(width=page.rect.width, height=page.rect.height)
    scan_page.insert_image(scan_page.rect, stream=encoded.tobytes())
    scale = dpi / 72.0
    entries = []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        points = []
        for px, py in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]:
            ix, iy = px * scale, py * scale
            points.append((
                matrix[0][0] * ix + matrix[0][1] * iy + matrix[0][2],
                matrix[1][0] * ix + matrix[1][1] * iy + matrix[1][2],
            ))
        entries.append({"text": text, "raw_text": text, "confidence": 0.99, "points": points})
    return scan, OCRPageProxy(
        scan_page, entries, width, height, 0.0, dpi=dpi,
        stamp_regions=None if detect_stamps else [],
    )


def test_cell_images_follow_the_tilt_of_the_scan():
    document, (scan, proxy) = _tilted_cells_page()
    try:
        assert abs(page_shear_offset(proxy, 520.0)) > 12.0  # more than a row on the right
        lines = [item for item in proxy.items if item["text"].endswith(",00")]
        assert len(lines) == 7
        blank_row = [item for item in proxy.items if item["text"] == "104"][0]
        filled = lines[0]
        filled_cell = [500.0, filled["y0"], 545.0, filled["y1"]]
        blank_cell = [500.0, blank_row["y0"], 545.0, blank_row["y1"]]
        assert isinstance(pipeline._ink_extent(proxy, filled_cell), list)
        assert pipeline._ink_extent(proxy, blank_cell) is False
        assert pipeline._cell_is_blank_paper(proxy, blank_cell)
        crop = render_source_crop(proxy, filled_cell, 300 / 72)
        assert crop is not None and int((crop < 140).sum()) > 30
    finally:
        scan.close()
        document.close()


def test_a_total_below_the_subtotal_joins_the_same_footer():
    class Page:
        rect = pymupdf.Rect(0, 0, 595, 842)

    table = {
        "source_bbox": [30, 360, 540, 640],
        "row_source_bboxes": [[30, 360 + 10 * i, 540, 367 + 10 * i] for i in range(28)],
    }
    evidence = [
        {"label": "Total NOK", "value": "10,00", "source_bbox": [400, 685, 540, 693],
         "eligible_for_financial_summary": True},
        {"label": "Subtotal", "value": "10,00", "source_bbox": [370, 652, 538, 659],
         "eligible_for_financial_summary": True},
        {"label": "Bank charges", "value": "5,00", "source_bbox": [370, 790, 538, 797],
         "eligible_for_financial_summary": True},
    ]
    pipeline._attach_financial_summaries_to_tables(Page(), evidence, [table])
    assert [item["label"] for item in table["financial_summary_items"]] == ["Subtotal", "Total NOK"]


def test_a_cell_under_a_colored_stamp_is_not_filled_with_the_stamp_text():
    """v2.25: re-reading an empty cell under a stamp must not copy the stamp."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    units = ["KG", "PCS", "LTR", "", "KG", "PCS", "TIN", "KG"]
    for index, unit in enumerate(units):
        y = 200 + index * 18
        page.insert_text((40, y), f"{300 + index}", fontsize=9, fontname="helv")
        page.insert_text((90, y), f"Frozen goods item {index}", fontsize=9, fontname="helv")
        if unit:
            page.insert_text((300, y), unit, fontsize=9, fontname="helv")
        _right(page, f"{(index + 2) * 5}", 450, y, size=9)
    stamp = page.new_shape()
    stamp.draw_circle((318, 256), 30)
    stamp.finish(color=(0.1, 0.2, 0.85), width=2.5)
    stamp.commit()
    page.insert_text((288, 259), "RECEIVED", fontsize=11, fontname="hebo", color=(0.1, 0.2, 0.85))
    scan, proxy = _scan_page(page, 0.0, 200, detect_stamps=True)
    try:
        rows = [[f"{300 + i}", f"Frozen goods item {i}", unit, f"{(i + 2) * 5}"] for i, unit in enumerate(units)]
        table = {
            "table_role": "line_items",
            "rows": rows,
            "row_source_bboxes": [[38, 191 + 18 * i, 452, 203 + 18 * i] for i in range(len(rows))],
            "source_bbox": [38, 185, 452, 335],
            "column_source_bounds": [[38, 80], [88, 280], [290, 345], [400, 452]],
            "cell_review_flags": [[False] * 4 for _ in rows],
            "rows_need_review": [False] * len(rows),
        }
        assert proxy.get_stamp_regions()
        pipeline._recover_empty_cells_by_crop(proxy, table)
        assert table["rows"][3][2] == ""
        assert table["cell_review_flags"][3][2] is True
    finally:
        scan.close()
        document.close()
