"""v2.42: ruled forms and lists stay as they are.

The rules for item tables without lines between the items must not touch a
form or a list that does have them. Each case here went wrong while v2.42 was
made. All texts are invented.
"""
from __future__ import annotations

import io

import pymupdf
import pytest
from PIL import Image

from backend.engine import document_parser as dp
from backend.engine.ocr_adapter import OCRPageProxy
from backend.engine.table_extractor import extract_tables_from_page


def _page(document):
    page = document.new_page(width=595, height=842)
    page.insert_text((40, 40), "EXAMPLE FORM", fontsize=13, fontname="hebo")
    return page


def _grid(page, xs, top, rows, *, size=8.0, pad=1.0, height=16.0, centred=()):
    """A list with a line around every cell; the text starts ``pad`` points
    behind the line, or stands in the middle in the header and in ``centred``
    columns."""
    ys = [top + height * index for index in range(len(rows) + 1)]
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.6)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.6)
    for index, row in enumerate(rows):
        for column, text in enumerate(row):
            font = "helv" if index else "hebo"
            x = xs[column] + pad
            if not index or column in centred:
                x = (xs[column] + xs[column + 1] - pymupdf.get_text_length(text, fontname=font, fontsize=size)) / 2.0
            page.insert_text((x, ys[index] + height * 0.69), text, fontsize=size, fontname=font)
    return ys[-1]


def _tables(document, scanned=False, dpi=150):
    if not scanned:
        return dp.inspect_pdf(document.tobytes(), run_ocr=False)["pages"][0]["tables"]
    page = document[0]
    pixmap = page.get_pixmap(dpi=dpi)
    stream = io.BytesIO()
    Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples).save(stream, "PNG")
    scan = pymupdf.open()
    scan_page = scan.new_page(width=page.rect.width, height=page.rect.height)
    scan_page.insert_image(scan_page.rect, stream=stream.getvalue())
    scale = dpi / 72.0
    entries = [
        {"text": text, "raw_text": text, "confidence": 0.99,
         "points": [(x * scale, y * scale) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]}
        for x0, y0, x1, y1, text, *_ in page.get_text("words")
    ]
    proxy = OCRPageProxy(scan_page, entries, pixmap.width, pixmap.height, 0.0, dpi=dpi, stamp_regions=[])
    try:
        return extract_tables_from_page(proxy)["tables"]
    finally:
        scan.close()


def _flat(rows):
    return [[" ".join(str(value or "").split()) for value in row] for row in rows]


def _all_rows(table):
    headers = [table["headers"]] if any(table.get("headers") or []) else []
    return _flat([*headers, *table["rows"]])


def test_a_label_that_ends_at_the_line_and_its_value_stay_two_cells():
    # The label fills its cell up to the line and the name starts right behind
    # it, one word space away. It was read as one text running over the line,
    # and the row then dropped out of the box as a heading.
    label, size = "SALES CONTACT", 8.0
    width = pymupdf.get_text_length(label, fontname="helv", fontsize=size) + 2.0
    xs = [40.0, 72.0, 300.0, 300.0 + width, 520.0]
    info = [("INVOICE NO.", "EX-0101"), ("YOUR REF NO.", "EX-REF-01"), ("DATE", "03 FEB. 2027"),
            ("PAYMENT TERM", "60 DAYS"), (label, "SAMPLE PERSON, ALEX"), ("CURRENCY", "AUSTRALIAN DOLL.")]
    document = pymupdf.open()
    page = _page(document)
    ys = [80.0 + 20.0 * index for index in range(len(info) + 1)]
    for index, y in enumerate(ys):
        page.draw_line((xs[0] if index in (0, len(info)) else xs[2], y), (xs[-1], y), width=0.6)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.6)
    page.insert_text((44, 92), "TO", fontsize=size, fontname="helv")
    address = ["PT CONTOH PELAYARAN", "MENARA CONTOH LT. 9", "JL. CONTOH NO. 1", "JAKARTA"]
    for index, line in enumerate(address):
        page.insert_text((74, 118 + index * 14), line, fontsize=size, fontname="helv")
    for index, (name, value) in enumerate(info):
        page.insert_text((xs[2] + 1, ys[index] + 13), name, fontsize=size, fontname="helv")
        page.insert_text((xs[3] + 1, ys[index] + 13), value, fontsize=size, fontname="helv")
    table, = _tables(document)
    assert [row[2:] for row in _all_rows(table)] == [list(pair) for pair in info]
    assert _all_rows(table)[0][:2] == ["TO", " ".join(address)]
    assert all(row[:2] == ["", ""] for row in _all_rows(table)[1:])


LIST = [
    ["Contact", "Rope", "Seal", "Contact Bridge Seal", "Kit Class", "NAME Chain Nama", "AGENT Swift"],
    ["CURRENCY", "623.22", "2596", "", "PUR", "Remarks Address", "Satuan Certificate"],
    ["Person Deck", "", "22/11/2", "871.62", "Class", "Total Deck Marine", "Manager"],
    ["Spare Person", "338.91", "626.33", "4428", "Project", "", ""],
    ["Deck Shift", "16/8/20", "947.35", "164.77", "Overtime", "", "Remarks"],
    ["Approved", "9145", "", "", "Filter", "CURRENCY Satuan", "Part"],
    ["TERM", "187", "760.47", "103", "Owner", "", "Jumlah Swift Kit"],
    ["Flag Room", "", "", "2382", "Marine", "Seal", ""],
    ["Owner INVOICE", "679.25", "4010", "906.66", "Bearing", "", "PIC Project"],
    ["Code Keterangan", "23/8/20", "254.39", "20/3/2026", "", "Bank", "Rate Project Survey"],
    ["Branch", "353.48", "20/6/20", "18/1/2026", "Branch", "Engine", "Galley Department"],
]


@pytest.mark.parametrize("scanned", [False, True], ids=["digital", "scan"])
@pytest.mark.parametrize("height", [13.2, 15.0, 22.0])
def test_a_ruled_list_is_not_replaced_by_readings_of_parts_of_it(scanned, height):
    # Rows a text line apart: some look like items, some like wrapped text. On
    # a scan, two partial readings from the text positions took the place of
    # the whole grid.
    document = pymupdf.open()
    xs = [40.0, 110.8, 144.7, 178.3, 267.0, 309.3, 397.8, 478.2]
    _grid(_page(document), xs, 70.0, LIST, pad=3.0, height=height, centred=(4, 5, 6))
    table, = _tables(document, scanned)
    assert _all_rows(table) == LIST


def test_a_form_row_that_starts_with_total_is_not_taken_out_of_its_form():
    rows = [["Payment", "Filter", "Flag Keterangan"], ["Remarks Engine Bearing", "3091", "Deck Alamat Project"],
            ["Total Engine Overtime", "145.99", "Pump Port Marine"], ["Gasket Date", "12", "Delivery Room"]]
    document = pymupdf.open()
    _grid(_page(document), [40.0, 190.0, 260.0, 440.0], 70.0, rows, height=18.0)
    tables = _tables(document)
    texts = [value for table in tables for row in _all_rows(table) for value in row]
    assert all(value in texts for row in rows for value in row)
