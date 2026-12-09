"""v2.26: code and description columns stay apart, digital and scanned. Invented data.

Two invoice layouts seen in user testing:

* an invoice with a Code column and a Description column whose lines are
  centered and wrapped; a long first line starts one space after the code;
* a delivery note with a CODE column and a "Description" label centered over
  a wide column of left-aligned text, a bold "Remarks:" line under each item.

A separator placed halfway between two header labels cut through the text in
both: the first words of each description landed in the code column. The
body's own blank strip between the columns now decides. Scanned rows are also
split at the widest blank gap between items, so "Remarks:" stays with its item.
"""
from __future__ import annotations

import pymupdf
import pytest

from backend.engine import document_parser as dp
from backend.engine.ocr_adapter import OCRPageProxy
from backend.engine.table_extractor import extract_tables_from_page

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

INVOICE_ITEMS = [
    ("31000000012", ["PAIL GALVANISED 12LTR,", "Ordered from catalog IMPA:", "990112, IMPA no: 990112"], "8", "PC", "2.40", "0", "19.20"),
    ("31000000027", ["Hull survey kit , Ordered from", "catalog IMPA: 990127, IMPA no:", "990127"], "5", "PC", "0.90", "0", "4.50"),
    ("62100000004", ["SCRAPER BLADE ANGLED", "(SHORT), 30MM WIDTH,", "Ordered from catalog IMPA:", "990204, IMPA no: 990204"], "50", "PC", "0.35", "0", "17.50"),
    ("62100000011", ["SCRAPER FLAT 8MM WIDTH,", "Ordered from catalog IMPA:", "990211, IMPA no: 990211"], "12", "PC", "0.28", "0", "3.36"),
    ("44002000310", ["SEALINE NYLON 3STRAND, GREY/BLUE 2-", "1/2\"CIRX150MTR, Ordered from", "catalog IMPA: 990310, IMPA no:", "990310"], "2", "COIL", "86.00", "0", "172.00"),
    ("44002000318", ["MOORING LINE HOLDER STEEL", "Ordered from catalog IMPA:", "990318, IMPA no: 990318"], "4", "PC", "12.50", "0", "50.00"),
    ("51800000077", ["GLOVES COTTON KNITTED, Ordered", "from catalog IMPA: 990377,", "IMPA no: 990377"], "120", "PR", "0.30", "0", "36.00"),
]
NOTE_ITEMS = [
    ("990401", ["COUPLER QUICK-JOINT, STAINLESS STEEL", "25SH 3/8\", Ordered from catalog IMPA: 990401, IMPA", "no: 990401"], "12", "PC"),
    ("990402", ["COUPLER QUICK-JOINT, STAINLESS STEEL", "35SH 1/2\", Ordered from catalog IMPA: 990402, IMPA", "no: 990402"], "12", "PC"),
    ("990415", ["HOSE CLAMP WORM DRIVE 20-32MM, Ordered", "from catalog IMPA: 990415, IMPA no: 990415"], "40", "PC"),
    ("990420", ["VALVE BALL BRASS 1\", Ordered from catalog", "IMPA: 990420, IMPA no: 990420"], "6", "PC"),
]


def _centered(page, text, cx, y, size, font="tiro"):
    width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
    page.insert_text((cx - width / 2, y), text, fontsize=size, fontname=font)


def _right(page, text, x1, y, size, font="tiro"):
    width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
    page.insert_text((x1 - width, y), text, fontsize=size, fontname=font)


def _rule(page, a, b):
    shape = page.new_shape()
    shape.draw_line(a, b)
    shape.finish(color=(0, 0, 0), width=0.8)
    shape.commit()


def _invoice_document():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((40, 60), "EXAMPLE SHIP SUPPLY PTE LTD", fontsize=13, fontname="tibo")
    page.insert_text((40, 140), "C/O:EXAMPLE SHIP MANAGEMENT PTE LTD", fontsize=8.5, fontname="tiro")
    page.insert_text((360, 140), "CURRENCY:SGD", fontsize=8.5, fontname="tiro")
    top = 200.0
    _rule(page, (36, top), (556, top))
    hy = top + 13
    page.insert_text((42, hy), "No", fontsize=8.5, fontname="hebo")
    page.insert_text((84, hy), "Code", fontsize=8.5, fontname="hebo")
    for label, cx in (("Description", 211), ("Qty", 302), ("Unit", 340), ("Unit Price", 389), ("Disc%", 449), ("Amount", 514)):
        _centered(page, label, cx, hy, 8.5, "hebo")
    _rule(page, (36, hy + 8), (556, hy + 8))
    y = hy + 22
    _centered(page, "SO.NO.SXO-00012345", 157, y, 8.5, "tibo")
    y += 16
    for number, (code, desc, qty, unit, price, disc, amount) in enumerate(INVOICE_ITEMS, 1):
        page.insert_text((44, y), str(number), fontsize=8.5, fontname="tiro")
        page.insert_text((64, y), code, fontsize=8.5, fontname="tiro")
        for index, text in enumerate(desc):
            _centered(page, text, 205, y + index * 10.5, 8.5)
        for value, cx in ((qty, 302), (unit, 340), (price, 389), (disc, 449)):
            _centered(page, value, cx, y, 8.5)
        _right(page, amount, 530, y, 8.5)
        y += len(desc) * 10.5 + 8
    return document


def _delivery_note_document():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((150, 55), "EXAMPLE MARINE SERVICE PTE. LTD.", fontsize=13, fontname="tibo")
    _centered(page, "DELIVERY NOTE", 297, 140, 14, "tibo")
    page.insert_text((40, 170), "TO:THE MASTER & OWNER OF M/V CONTOH SATU", fontsize=9, fontname="tiro")
    page.insert_text((40, 202), "DELIVERY AT: Example Port", fontsize=9, fontname="tiro")
    top = 210.0
    shape = page.new_shape()
    shape.draw_rect(pymupdf.Rect(36, top, 550, top + 17))
    shape.finish(color=(0, 0, 0), width=0.9)
    shape.commit()
    hy = top + 12
    page.insert_text((46, hy), "NO", fontsize=9, fontname="tibo")
    page.insert_text((80, hy), "CODE", fontsize=9, fontname="tibo")
    for label, cx in (("Description", 236), ("Qty", 396), ("Unit", 496)):
        _centered(page, label, cx, hy, 9, "tibo")
    y = top + 30
    for offset, (code, desc, qty, unit) in enumerate(NOTE_ITEMS):
        page.insert_text((47, y), str(9 + offset), fontsize=9, fontname="tiro")
        page.insert_text((80, y), code, fontsize=9, fontname="tiro")
        for index, text in enumerate(desc):
            page.insert_text((126, y + index * 10.0), text, fontsize=9, fontname="tiro")
        _centered(page, qty, 396, y, 9)
        _centered(page, unit, 496, y, 9)
        remarks_y = y + len(desc) * 10.0 + 4
        page.insert_text((126, remarks_y), "Remarks:", fontsize=9, fontname="tibo")
        y = remarks_y + 18
    return document


def _scan(document, angle_degrees, dpi=200):
    """Rendered, tilted page with OCR-like word boxes (taller than the glyphs)."""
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
        pad = (y1 - y0) * 0.18
        points = []
        for px, py in [(x0, y0 - pad), (x1, y0 - pad), (x1, y1 + pad), (x0, y1 + pad)]:
            ix, iy = px * scale, py * scale
            points.append((
                matrix[0][0] * ix + matrix[0][1] * iy + matrix[0][2],
                matrix[1][0] * ix + matrix[1][1] * iy + matrix[1][2],
            ))
        entries.append({"text": text, "raw_text": text, "confidence": 0.99, "points": points})
    return scan, OCRPageProxy(scan_page, entries, width, height, 0.0, dpi=dpi, stamp_regions=[])


def _invoice_rows():
    return [
        [str(number), code, " ".join(desc), qty, unit, price, disc, amount]
        for number, (code, desc, qty, unit, price, disc, amount) in enumerate(INVOICE_ITEMS, 1)
    ]


def _note_rows():
    return [
        [str(9 + offset), code, " ".join(desc + ["Remarks:"]), qty, unit]
        for offset, (code, desc, qty, unit) in enumerate(NOTE_ITEMS)
    ]


def _compact(rows):
    return [[" ".join(str(cell).split()) for cell in row] for row in rows]


def _item_table(tables):
    data = [table for table in tables if table.get("detection_strategy") != "financial_summary_block"]
    assert len(data) == 1
    return data[0]


def test_digital_centered_descriptions_stay_out_of_the_code_column():
    document = _invoice_document()
    try:
        result = dp.inspect_pdf(document.tobytes(), run_ocr=False)
    finally:
        document.close()
    table = _item_table(result["pages"][0]["tables"])
    assert table["headers"] == ["No", "Code", "Description", "Qty", "Unit", "Unit Price", "Disc%", "Amount"]
    # Includes "SEALINE" (one space after its code) and the lone "990127" /
    # "990310" lines that end two descriptions.
    assert _compact(table["rows"]) == _invoice_rows()


def test_digital_left_aligned_text_under_a_centered_label_is_one_column():
    document = _delivery_note_document()
    try:
        result = dp.inspect_pdf(document.tobytes(), run_ocr=False)
    finally:
        document.close()
    table = _item_table(result["pages"][0]["tables"])
    assert table["headers"] == ["NO", "CODE", "Description", "Qty", "Unit"]
    assert _compact(table["rows"]) == _note_rows()


@pytest.mark.parametrize("angle", [0.0, -1.2])
def test_scanned_invoice_rows_keep_their_last_lines_and_the_section_line_stays_out(angle):
    document = _invoice_document()
    scan, proxy = _scan(document, angle)
    try:
        table = _item_table(extract_tables_from_page(proxy)["tables"])
        assert _compact(table["rows"]) == _invoice_rows()
        assert ["SO.NO.SXO-00012345"] == [
            row["text"] for row in table.get("context_rows") or [] if row.get("type") == "section_context"
        ]
    finally:
        scan.close()
        document.close()


@pytest.mark.parametrize("angle", [0.0, -1.5])
def test_scanned_delivery_note_keeps_code_description_and_remarks_in_place(angle):
    document = _delivery_note_document()
    scan, proxy = _scan(document, angle)
    try:
        table = _item_table(extract_tables_from_page(proxy)["tables"])
        assert table["headers"] == ["NO", "CODE", "Description", "Qty", "Unit"]
        assert _compact(table["rows"]) == _note_rows()
    finally:
        scan.close()
        document.close()


def test_item_numbers_in_the_middle_of_their_lines_keep_all_lines():
    """Numbers printed on the middle line of each item, blank gaps between items."""
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    top = 140
    _rule(page, (36, top), (556, top))
    hy = top + 13
    page.insert_text((44, hy), "Item", fontsize=9, fontname="hebo")
    page.insert_text((110, hy), "Description", fontsize=9, fontname="hebo")
    _centered(page, "Qty", 330, hy, 9, "hebo")
    _right(page, "Amount", 540, hy, 9, "hebo")
    _rule(page, (36, hy + 6), (556, hy + 6))
    items = [
        ("A-101", ["HEAVY DUTY GLOVES", "LEATHER, SIZE L", "PACK OF 12"], "3", "45.00"),
        ("A-102", ["SAFETY HELMET WHITE", "WITH CHIN STRAP", "EN397 APPROVED"], "10", "120.00"),
        ("A-103", ["EAR PLUG FOAM", "BOX OF 200 PAIRS", "DISPOSABLE"], "2", "38.00"),
    ]
    y = hy + 24
    for code, desc, qty, amount in items:
        for index, text in enumerate(desc):
            page.insert_text((110, y + index * 10), text, fontsize=9, fontname="helv")
        page.insert_text((44, y + 10), code, fontsize=9, fontname="helv")
        _centered(page, qty, 330, y + 10, 9, "helv")
        _right(page, amount, 540, y + 10, 9, "helv")
        y += 44
    try:
        result = dp.inspect_pdf(document.tobytes(), run_ocr=False)
    finally:
        document.close()
    table = _item_table(result["pages"][0]["tables"])
    assert _compact(table["rows"]) == [
        [code, " ".join(desc), qty, amount] for code, desc, qty, amount in items
    ]
