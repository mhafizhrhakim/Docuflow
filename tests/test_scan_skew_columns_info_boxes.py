"""Tilted scans, stamps touching tables, merged columns, and ruled info boxes."""
from __future__ import annotations

import math

import pymupdf
import pytest

from backend.engine.ocr_adapter import OCRPageProxy
from backend.engine.table_extractor import extract_tables_from_page

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

ITEMS = [
    ("1", "RUBBER SHEET NATURAL 1000 X 1000", "15"),
    ("3", "EYEWEAR PROTECTIVE ANTIFOG CLEAR LENS", "25"),
    ("4", "GOGGLE ULTRASONIC UVEX ORANGE FRAME", "25"),
    ("5", "SPARE BLADE WOOD PLASTIC JIGSAW", "5"),
    ("6", "WIRE CUP BRUSH KNOT TYPE 75MM", "30"),
    ("7", "SELF-LOCKING LIFELINE 20MTR", "1"),
    ("9", "RAG COTTON OVER 60% STERILIZED", "200"),
    ("10", "SIGNAL HALYARD FLAG LINE COTTON", "2"),
    ("13", "WIRE GAUZE WITH FURTHER DETAIL", "15"),
    ("14", "HEXAGON NUT BRASS M20", "30"),
]


def _grid(page, x0, y0, widths, rows, row_height=20, bold_first=False):
    xs = [x0]
    for width in widths:
        xs.append(xs[-1] + width)
    shape = page.new_shape()
    for r, row in enumerate(rows):
        y = y0 + r * row_height
        for c, text in enumerate(row):
            shape.draw_rect(pymupdf.Rect(xs[c], y, xs[c + 1], y + row_height))
            page.insert_text((xs[c] + 4, y + row_height - 6), text, fontsize=8,
                             fontname="hebo" if bold_first and r == 0 else "helv")
    shape.finish(color=(0, 0, 0), width=0.8)
    shape.commit()
    return xs[-1], y0 + len(rows) * row_height


def _digital_page():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    _grid(page, 60, 80, [60, 260, 150], [
        ["TO :", "MASTER AND OWNER OF THE VESSEL", "DATE : 06/07/2026"],
        ["C/O", "PT CONTOH MEGA LAUTAN JAKARTA", "ORD BY :"],
        ["PORT :", "NORTH HARBOUR", "PO N XQ10-0004"],
    ])
    right, bottom = _grid(page, 60, 170, [55, 275, 70],
                          [["Line No.", "Item", "Quantity"]] + [list(item) for item in ITEMS], bold_first=True)
    # A stamp touching the table's right border near the bottom.
    page.draw_rect(pymupdf.Rect(right - 12, bottom - 95, right + 110, bottom - 25), color=(0.2, 0.2, 0.6), width=2.2)
    page.insert_text((right + 4, bottom - 60), "RECEIVED", fontsize=11, fontname="hebo", color=(0.2, 0.2, 0.6))
    return document, page


def _tilted_scan(digital_page, angle_degrees=-1.0, dpi=150):
    pixmap = digital_page.get_pixmap(dpi=dpi)
    image = np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.h, pixmap.w, pixmap.n)[:, :, :3].copy()
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle_degrees, 1.0)
    rotated = cv2.warpAffine(image, matrix, (width, height), borderValue=(255, 255, 255))
    ok, encoded = cv2.imencode(".png", rotated)
    assert ok
    scan = pymupdf.open()
    scan_page = scan.new_page(width=digital_page.rect.width, height=digital_page.rect.height)
    scan_page.insert_image(scan_page.rect, stream=encoded.tobytes())
    scale = dpi / 72.0
    entries = []
    for x0, y0, x1, y1, text, *_ in digital_page.get_text("words"):
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        points = []
        for px, py in corners:
            ix, iy = px * scale, py * scale
            points.append((
                matrix[0][0] * ix + matrix[0][1] * iy + matrix[0][2],
                matrix[1][0] * ix + matrix[1][1] * iy + matrix[1][2],
            ))
        entries.append({"text": text, "raw_text": text, "confidence": 0.99, "points": points})
    proxy = OCRPageProxy(scan_page, entries, width, height, 0.0, dpi=dpi, stamp_regions=[])
    return scan, proxy


def test_tilted_scan_with_stamp_keeps_header_rows_and_columns():
    digital, page = _digital_page()
    scan, proxy = _tilted_scan(page, angle_degrees=-1.0)
    try:
        assert abs(proxy.skew_slope) > 0.008  # the proxy levels word rows itself
        result = extract_tables_from_page(proxy)
        data = [t for t in result["tables"] if t.get("table_role") != "document_info"]
        assert len(data) == 1
        table = data[0]
        assert table["headers"] == ["Line No.", "Item", "Quantity"]
        assert [row[0] for row in table["rows"]] == [item[0] for item in ITEMS]
        assert [row[2] for row in table["rows"]] == [item[2] for item in ITEMS]
        assert table["rows"][0][1] == ITEMS[0][1]
        # The ruled TO / C/O box above is its own information table and never
        # becomes the item table's header.
        boxes = [t for t in result["tables"] if t.get("table_role") == "document_info"]
        assert len(boxes) == 1 and boxes[0]["rows"][0][0].startswith("TO")
    finally:
        scan.close()
        digital.close()


def _merged_columns_page(date_rows=False):
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)

    def right(text, x_right, y, font="helv"):
        width = pymupdf.get_text_length(text, fontname=font, fontsize=8)
        page.insert_text((x_right - width, y), text, fontsize=8, fontname=font)

    y = 120
    if date_rows:
        page.insert_text((40, y), "Term", fontsize=8, fontname="hebo")
        right("Due Date", 357, y, "hebo")
        right("Amount", 542, y, "hebo")
        for i, (term, date, amount) in enumerate([("DP 30%", "01 Dec 2026", "15.000.000"),
                                                  ("Final 70%", "15 Jan 2027", "35.000.000"),
                                                  ("Retention", "20 Feb 2027", "5.000.000")]):
            yy = y + 16 * (i + 1)
            page.insert_text((40, yy), term, fontsize=8)
            right(date, 357, yy)
            right(amount, 542, yy)
        page.draw_line((40, y + 4), (545, y + 4), width=0.6)
        return document, page
    page.insert_text((132, y - 10), "Order", fontsize=8, fontname="hebo")
    page.insert_text((174, y - 10), "Invoice", fontsize=8, fontname="hebo")
    page.insert_text((40, y), "Line", fontsize=8, fontname="hebo")
    right("quantity", 160, y, "hebo")
    right("quantity", 205, y, "hebo")
    page.insert_text((208, y), "Unit", fontsize=8, fontname="hebo")
    page.insert_text((240, y), "Description", fontsize=8, fontname="hebo")
    right("Amount", 542, y, "hebo")
    for i, (qty, unit, desc, amount) in enumerate([("3.00", "PCK", "DETECTOR TUBES BENZENE", "620.10"),
                                                   ("3.00", "PCK", "DETECTOR TUBES CARBON", "522.60"),
                                                   ("1.00", "SET", "GAS DETECTION TUBE", "169.00"),
                                                   ("2.00", "PCK", "DETECTOR TUBES MONOXIDE", "466.12")]):
        yy = y + 20 * (i + 1)
        page.insert_text((40, yy), f"{i + 1}.00", fontsize=8)
        right(qty, 160, yy)
        right(qty, 205, yy)
        page.insert_text((208, yy), unit, fontsize=8)
        page.insert_text((240, yy), desc, fontsize=8)
        right(amount, 542, yy)
    page.draw_line((30, y + 4), (550, y + 4), width=0.6)
    return document, page


def test_adjacent_quantity_and_unit_columns_are_split():
    document, page = _merged_columns_page()
    try:
        result = extract_tables_from_page(page)
        table = next(t for t in result["tables"] if t["headers"] and t["headers"][0] == "Line")
        assert "Unit" in table["headers"]
        unit = table["headers"].index("Unit")
        assert table["headers"][unit - 1].endswith("quantity")
        assert [row[unit] for row in table["rows"]] == ["PCK", "PCK", "SET", "PCK"]
        assert [row[unit - 1] for row in table["rows"]] == ["3.00", "3.00", "1.00", "2.00"]
    finally:
        document.close()


def test_equal_width_dates_under_two_word_header_are_not_split():
    document, page = _merged_columns_page(date_rows=True)
    try:
        result = extract_tables_from_page(page)
        table = next(t for t in result["tables"] if t["headers"] and t["headers"][0] == "Term")
        assert table["headers"] == ["Term", "Due Date", "Amount"]
        assert table["rows"][0] == ["DP 30%", "01 Dec 2026", "15.000.000"]
    finally:
        document.close()


def test_ruled_key_value_grid_is_its_own_info_table_not_part_of_item_table():
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    _grid(page, 60, 80, [110, 130, 110, 130], [
        ["Invoice Number", "INV-2026-001", "Invoice Date", "14 October 2026"],
        ["Due Date", "28 October 2026", "Customer", "PT Contoh"],
        ["PO Number", "PO-0087", "Payment Terms", "14 days"],
    ])
    _grid(page, 60, 200, [40, 220, 60, 160], [
        ["No.", "Description", "Qty", "Amount (IDR)"],
        ["1", "Wireless Router", "2", "2,500,000"],
        ["2", "Network Switch", "1", "1,800,000"],
        ["3", "Installation Service", "1", "500,000"],
    ], bold_first=True)
    try:
        result = extract_tables_from_page(page)
        assert [t.get("table_role") for t in result["tables"]] == ["document_info", "line_items"]
        info, items = result["tables"]
        assert items["headers"] == ["No.", "Description", "Qty", "Amount (IDR)"]
        assert info["headers"] == []
        assert info["rows"][0] == ["Invoice Number", "INV-2026-001", "Invoice Date", "14 October 2026"]
    finally:
        document.close()


def test_ocr_descender_word_stays_on_its_printed_line_but_wrapped_lines_stay_apart():
    """'Charge' (descender g) sits ~4pt lower than 'Basis'/'Amount' in OCR
    boxes; it is the same printed header line. A wrapped line 11pt below must
    remain a separate baseline."""
    from types import SimpleNamespace

    from backend.engine.table_extraction.page_analysis import word_runs_on_visual_baselines

    class Page:
        ocr_word_count = 6
        rect = SimpleNamespace(x0=0.0, y0=0.0, x1=595.0, y1=842.0, width=595.0, height=842.0)

        def get_text(self, option, sort=True):
            words = [
                (41, 286.5, 75, 299.5, "Charge"),
                (335, 283.5, 357, 294.5, "Basis"),
                (456, 283.5, 487, 294.5, "Amount"),
                (41, 301, 80, 312, "Freight"),
                (331, 301, 357, 312, "per kg"),
                (451, 301, 487, 312, "1.250.000"),
            ]
            return [(*w, 0, i, i) for i, w in enumerate(words)]

    lines = word_runs_on_visual_baselines(
        Page(), is_item_identifier_fn=lambda text: False,
        is_numeric_token_fn=lambda text: text.replace(".", "").isdigit(), logger=None,
    )
    texts = [[run["text"] for run in line["runs"]] for line in lines]
    assert texts == [["Charge", "Basis", "Amount"], ["Freight", "per kg", "1.250.000"]]


def test_tall_ocr_box_on_tight_scan_does_not_pull_next_item_into_previous_row():
    """Tightly spaced scan rows (pitch ~10pt). One OCR box spans two printed
    lines; it must not widen the tolerance so that the next item's number
    ("101.") is pulled into the previous item's continuation line."""
    from types import SimpleNamespace

    from backend.engine.table_extraction.page_analysis import word_runs_on_visual_baselines

    class Page:
        ocr_word_count = 6
        rect = SimpleNamespace(x0=0.0, y0=0.0, x1=595.0, y1=842.0, width=595.0, height=842.0)

        def get_text(self, option, sort=True):
            words = [
                (40, 300, 60, 309, "100."),
                (80, 300, 300, 309, "JOINT SHEET COTTON"),
                (80, 310, 300, 319, "ORDERED FROM CATALOG"),
                (420, 309, 450, 334, "811289"),  # tall box covering two printed lines
                (40, 320, 60, 329, "101."),
                (80, 320, 300, 329, "JOINT SHEET NON-ASBESTOS"),
            ]
            return [(*w, 0, i, i) for i, w in enumerate(words)]

    lines = word_runs_on_visual_baselines(
        Page(), is_item_identifier_fn=lambda text: text.rstrip(".").isdigit(),
        is_numeric_token_fn=lambda text: text.replace(".", "").isdigit(), logger=None,
    )
    texts = [" ".join(run["text"] for run in line["runs"]) for line in lines]
    assert not any("ORDERED" in text and "101." in text for text in texts), texts
