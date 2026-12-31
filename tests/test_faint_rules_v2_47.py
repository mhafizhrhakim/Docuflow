"""v2.47: tables with faint, broken lines, registers with blank cells, and pen
writing that looks like a stamp. All names and amounts are made up."""
from __future__ import annotations

import io
import math

import cv2
import numpy as np
import pymupdf
import pytest
from PIL import Image

from backend.engine.ocr_adapter import OCRPageProxy, _remove_colored_stamp_ink
from backend.engine.table_extraction.faint_rules import find_faint_grid
from backend.engine.table_extraction.form_headers import agree_on_form_headers
from backend.engine.table_extraction.native_detector import _rows_with_blank_repeats
from backend.engine.table_extraction.validation import _has_ocr_text_in_bbox
from backend.engine.table_extractor import extract_tables_from_page

HEAD = ["Tanggal", "Vendor", "No. Ref", "Dokumen", "Nominal", "Paraf"]
ENTRIES = [
    ["02/03/26", "Toko Melati", "ABC", "Kertas dan amplop", "125.000", ""],
    ["", "Toko Melati", "ABC", "Tinta printer hitam", "310.500", ""],
    ["", "CV Contoh Jaya", "ABC", "Sewa kursi rapat", "1.250.000", ""],
    ["", "Sentosa", "", "", "", ""],
    ["03/03/26", "Bengkel Kenanga", "XYZ", "Ganti oli mesin", "275.000", ""],
    ["", "Hotel Angsana", "XYZ", "Kamar 2 malam", "1.480.000", ""],
    ["", "", "", "Kamar 1 malam tambahan", "740.000", ""],
    ["", "", "", "Makan siang tim", "215.000", ""],
    ["04/03/26", "Warung Dahlia", "ABC", "Air minum galon", "96.000", ""],
    ["", "Toko Seruni", "ABC", "Lampu dan kabel", "188.500", ""],
    ["", "Toko Seruni", "ABC", "Baterai cadangan", "64.000", ""],
    ["", "", "", "", "66.000", ""],
    ["05/03/26", "", "", "", "", ""],
]
COLUMNS = [60, 110, 210, 280, 560, 670, 770]
TOP, PITCH, LINES = 90, 15, 30


def _page(entries=ENTRIES, *, faint=True, tilt=1.0, dpi=150):
    """A landscape form with 29 equal lines; the entries fill the first ones."""
    document = pymupdf.open()
    page = document.new_page(width=842, height=595)
    for row, cells in enumerate([HEAD, *entries]):
        for column, text in enumerate(cells):
            if text:
                page.insert_text((COLUMNS[column] + 4, TOP + row * PITCH + 11), text, fontsize=8)
    pixmap = page.get_pixmap(dpi=dpi)
    picture = np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.height, pixmap.width, 3).copy()
    scale = dpi / 72.0
    ink = np.random.default_rng(7)

    def rule(x0, y0, x1, y1):
        length = int(round(max(x1 - x0, y1 - y0) * scale))
        for step in range(length):
            if faint and ink.random() < 0.28:
                continue  # the printer left a hole here
            x = int(round(x0 * scale + (step if y0 == y1 else 0)))
            y = int(round(y0 * scale + (step if x0 == x1 else 0)))
            picture[y, x] = int(ink.integers(165, 215)) if faint else 20
            if not faint:
                picture[y + 1, x + 1] = 20

    for line in range(LINES):
        rule(COLUMNS[0], TOP + line * PITCH, COLUMNS[-1], TOP + line * PITCH)
    for x in COLUMNS:
        rule(x, TOP, x, TOP + (LINES - 1) * PITCH)
    middle, turn = (pixmap.width / 2.0, pixmap.height / 2.0), math.radians(tilt)
    image = Image.fromarray(picture).rotate(tilt, resample=Image.BICUBIC, fillcolor="white")
    words = []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        points = []
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            dx, dy = x * scale - middle[0], y * scale - middle[1]
            points.append((middle[0] + dx * math.cos(turn) + dy * math.sin(turn), middle[1] - dx * math.sin(turn) + dy * math.cos(turn)))
        words.append({"text": text, "raw_text": text, "confidence": 0.99, "points": points})
    stream = io.BytesIO()
    image.save(stream, "PNG")
    scan = pymupdf.open()
    scan_page = scan.new_page(width=842, height=595)
    scan_page.insert_image(scan_page.rect, stream=stream.getvalue())
    proxy = OCRPageProxy(scan_page, words, pixmap.width, pixmap.height, 0.0, dpi=dpi, stamp_regions=[])
    return scan, proxy, np.asarray(image.convert("L"))


@pytest.mark.parametrize("tilt", [0.0, 1.0, -1.4])
def test_faint_broken_lines_are_found_on_a_tilted_page(tilt):
    scan, _proxy, gray = _page(tilt=tilt)
    scan.close()
    grid, _matrix = find_faint_grid(gray)
    assert abs(grid.angle + tilt) <= 0.15
    assert len(grid.rows) == LINES and len(grid.columns) == len(COLUMNS)
    pitches = np.diff(grid.rows)
    assert pitches.max() - pitches.min() <= 5
    widths = np.diff(grid.columns) / np.diff(np.array(COLUMNS) * 150 / 72.0)
    assert np.all(abs(widths - 1.0) < 0.03)


def test_a_page_of_text_is_not_a_grid():
    document = pymupdf.open()
    page = document.new_page()
    for line in range(48):
        page.insert_text((60, 60 + line * 15), "Contoh kalimat panjang yang mengisi satu baris penuh pada halaman ini.", fontsize=11)
    pixmap = page.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
    gray = np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.height, pixmap.width)
    assert find_faint_grid(gray) is None
    document.close()


@pytest.mark.parametrize("faint", [True, False], ids=["faint", "dark"])
def test_a_register_comes_out_as_one_table_with_every_written_line(faint):
    scan, proxy, _gray = _page(faint=faint)
    tables = [table for table in extract_tables_from_page(proxy)["tables"] if table.get("table_role") == "line_items"]
    scan.close()
    assert len(tables) == 1
    assert bool(tables[0].get("faint_rules")) is faint
    assert tables[0]["headers"] == HEAD
    assert [[cell.replace("\n", " ") for cell in row] for row in tables[0]["rows"]] == ENTRIES


def _candidate(rows, *, bands=0, heights=None):
    boxes = []
    top = 100.0
    for index in range(len(rows)):
        height = heights[index] if heights else 12.0
        boxes.append([50.0, top, 750.0, top + height])
        top += height
    return {
        "strategy": "ocr_raster_grid", "rows": rows, "row_bboxes": boxes,
        "empty_bands": [{"row_bbox": [50.0, top + i * 12.0, 750.0, top + (i + 1) * 12.0]} for i in range(bands)],
    }


FULL = [["1", f"BARANG {i}", "PCS", f"{i}.500.000"] for i in range(1, 7)]


def test_totals_and_headings_of_an_item_table_do_not_become_rows():
    items = [[str(i), *row[1:]] for i, row in enumerate(FULL, 1)]
    rows = [HEAD[:4], *items, ["", "Sub Total", "", "21.000.000"], ["", "PPN 11%", "", "2.310.000"],
            ["", "MESIN UTAMA", "", ""], ["", "TOTAL", "", "23.310.000"]]
    assert _rows_with_blank_repeats(_candidate(rows, bands=10), [], 1, 3) == set()


def test_one_row_with_only_a_text_and_an_amount_is_not_enough_outside_a_form():
    rows = [HEAD[:4], *FULL, ["", "Biaya kirim ke gudang", "", "150.000"]]
    assert _rows_with_blank_repeats(_candidate(rows), [], 1, 3) == set()
    rows.append(["", "Biaya bongkar muat", "", "250.000"])
    assert _rows_with_blank_repeats(_candidate(rows), [], 1, 3) == {7, 8}


def _pen_lines(color=(200, 60, 30)):
    page = np.full((900, 1200, 3), 255, np.uint8)
    for line, text in enumerate(["2.345.000", "678.900", "120.000", "4.560.000", "7.890.000", "230.000"]):
        cv2.putText(page, text, (820, 205 + line * 27), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.0, color, 2, cv2.LINE_AA)
    return page


def test_blue_pen_writing_close_together_is_never_erased():
    page = _pen_lines()
    assert _remove_colored_stamp_ink(page) is None


def test_a_round_stamp_is_still_taken_out():
    page = np.full((900, 1200, 3), 255, np.uint8)
    cv2.putText(page, "BAUT M8", (520, 420), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (10, 10, 10), 3, cv2.LINE_AA)
    cv2.circle(page, (590, 410), 85, (200, 60, 30), 4, cv2.LINE_AA)
    cv2.circle(page, (590, 410), 60, (200, 60, 30), 3, cv2.LINE_AA)
    cleaned = _remove_colored_stamp_ink(page)
    assert cleaned is not None
    hsv = cv2.cvtColor(cleaned, cv2.COLOR_BGR2HSV)
    assert int(((hsv[..., 1] > 90) & (hsv[..., 2] > 95)).sum()) < 100
    assert int((cleaned.max(axis=2) < 60).sum()) > 500


def _table(headers, faint):
    return {"table_role": "line_items", "header_detected": True, "headers": list(headers), "header_rows": [list(headers)],
            "header_cells": [{"row": 0, "column": i, "text": text, "colspan": 1} for i, text in enumerate(headers)],
            "faint_rules": faint}


def test_pale_column_names_are_completed_from_the_other_pages_of_the_form():
    pages = [{"page_number": 1, "tables": [_table(["Tanggal", "Vendler", "", "Dokunen", "", "Paraf"], True)]}]
    pages += [{"page_number": n, "tables": [_table(HEAD, False)]} for n in (2, 3, 4)]
    agree_on_form_headers(pages)
    table = pages[0]["tables"][0]
    assert table["headers"] == HEAD and table["header_rows"] == [HEAD]
    assert [cell["text"] for cell in table["header_cells"]] == HEAD
    assert [item["read_as"] for item in table["header_from_other_pages"]] == ["Vendler", "", "Dokunen", ""]
    assert table["review_issues"][-1]["code"] == "header_from_same_form"


def test_names_are_only_shared_between_pages_of_the_same_form():
    other = ["No", "Uraian", "Qty", "Unit", "Harga", "Jumlah"]
    pages = [{"page_number": 1, "tables": [_table(["Tanggal", "Vendor", "", "Dokumen", "", "Paraf"], True)]}]
    pages += [{"page_number": n, "tables": [_table(other, False)]} for n in (2, 3, 4)]
    agree_on_form_headers(pages)
    assert pages[0]["tables"][0]["headers"][2] == ""
    dark = [{"page_number": 1, "tables": [_table(["Tanggal", "Vendor", "", "Dokumen", "", "Paraf"], False)]}, *[
        {"page_number": n, "tables": [_table(HEAD, False)]} for n in (2, 3, 4)]]
    agree_on_form_headers(dark)
    assert dark[0]["tables"][0]["headers"][2] == "", "a table with clear lines keeps what was read"


def test_a_word_of_the_row_above_is_not_missing_text():
    class Page:
        items = [{"text": "Kenanga", "x0": 60.0, "y0": 98.0, "x1": 110.0, "y1": 114.0}]

    cell = [50.0, 112.0, 150.0, 124.0]
    assert _has_ocr_text_in_bbox(Page(), cell) is True
    assert _has_ocr_text_in_bbox(Page(), cell, centered=True) is False
    assert _has_ocr_text_in_bbox(Page(), [50.0, 100.0, 150.0, 112.0], centered=True) is True


def test_a_date_among_the_item_numbers_does_not_list_millions_of_numbers():
    from backend.engine.table_extraction.validation import _annotate_ocr_table_review

    class Page:
        items = []

    rows = [[str(number), "BARANG"] for number in (1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 15040126)]
    table = {"rows": rows, "headers": ["No", "Nama"], "header_detected": True, "column_count": 2}
    _annotate_ocr_table_review(Page(), table)
    gaps = [issue["identifiers"] for issue in table["review_issues"] if issue["code"] == "possible_sequence_gap"]
    assert gaps == [["10", "11"]]


def test_a_misread_amount_is_marked_in_a_column_of_dotted_amounts():
    from backend.engine.table_extraction.validation import _annotate_ocr_table_review, _is_grouped_amount

    class Page:
        items = []

    amounts = ["125.000", "310.500", "64.000", "12.345.678", "135. 250", "900.000", "2.400. C00", "76.540", "3.Qez.150", "Rp 1.250.000,-", "456.700", "3. 210", "250000", "850,00", "007.3", "286.", ""]
    table = {"rows": [["Toko", value] for value in amounts], "headers": ["Vendor", "Nominal"], "header_detected": True, "column_count": 2}
    _annotate_ocr_table_review(Page(), table)
    assert [value for value, flags in zip(amounts, table["cell_review_flags"]) if flags[1]] == ["2.400. C00", "3.Qez.150", "007.3", "286."]
    assert _is_grouped_amount("(1,250,000.00)") and not _is_grouped_amount("007.3") and not _is_grouped_amount("4.000 1")
