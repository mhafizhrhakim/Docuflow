"""v2.18: table names read from the document, export-everything workbook,
and a missed number in a scanned numeric column is never silent."""
from __future__ import annotations

import io

import pymupdf
import pytest
from openpyxl import load_workbook

from backend.engine.book_xlsx import build_book_workbook, safe_sheet_names
from backend.engine.document_parser import inspect_pdf
from backend.engine.table_extraction.table_titles import caption_text


def _text(page, x, y, value, size=8.0, bold=False):
    page.insert_text((x, y), value, fontsize=size, fontname="hebo" if bold else "helv")


def _grid(page, xs, top, rows, row_h=18.0):
    edges = [top + index * row_h for index in range(len(rows) + 1)]
    for y in edges:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.7)
    for x in xs:
        page.draw_line((x, edges[0]), (x, edges[-1]), width=0.7)
    for r, cells in enumerate(rows):
        for c, cell in enumerate(cells):
            _text(page, xs[c] + 4, edges[r] + row_h * 0.65, cell, 7.5, bold=(r == 0))
    return edges[-1]


ITEMS = [
    ["No", "Kode", "Barang", "Qty", "Harga"],
    ["1", "LP-01", "Laptop 14 inci", "5", "12.500.000"],
    ["2", "PR-07", "Printer laser", "2", "3.400.000"],
]


def _tables(doc):
    return [page["tables"] for page in inspect_pdf(doc.tobytes(), run_ocr=False)["pages"]]


# --- titles -------------------------------------------------------------------

def test_heading_printed_above_a_table_becomes_its_title():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _text(page, 50, 60, "PT CONTOH KARYA", 16, True)
    _text(page, 50, 100, "A. Tiket Berdasarkan Kategori", 11, True)
    bottom = _grid(page, [100, 140, 220, 380, 420, 515], 108, ITEMS)
    _text(page, 50, bottom + 30, "B. Inventaris Perangkat", 11, True)
    _grid(page, [100, 140, 220, 380, 420, 515], bottom + 38, ITEMS)

    first, second = _tables(doc)[0]
    assert (first["table_title"], first["table_title_source"]) == ("A. Tiket Berdasarkan Kategori", "document")
    assert second["table_title"] == "B. Inventaris Perangkat"


@pytest.mark.parametrize("line", [
    "Supplier PT Contoh Abadi Sentosa",      # label and value, no colon (separate runs below)
    "Member No KC-000123",                    # document number
    "Valid until 31 Dec 2026",                # date
    "Lokasi: Gudang Bekasi",                  # label: value
    "Departemen IT | Referensi ITSD/RPT/1126",
    "keperluan rekonsiliasi dengan bagian keuangan.",
])
def test_document_details_above_a_table_are_not_titles(line):
    assert caption_text(line) is None or line.startswith("Supplier")
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    if line.startswith("Supplier"):
        _text(page, 50, 100, "Supplier", 9)
        _text(page, 130, 100, "PT Contoh Abadi Sentosa", 9)
    else:
        _text(page, 50, 100, line, 9)
    _grid(page, [100, 140, 220, 380, 420, 515], 108, ITEMS)

    (table,) = _tables(doc)[0]
    assert "table_title" not in table


def test_caption_rules_keep_real_captions():
    assert caption_text("C. Ringkasan") == "C. Ringkasan"
    assert caption_text("Tabel 3: Rincian Biaya") is None  # label: value shape
    assert caption_text("Tabel 3 Rincian Biaya") == "Tabel 3 Rincian Biaya"
    assert caption_text("2) Parts used") == "2) Parts used"
    assert caption_text("Rincian pembelian:") == "Rincian pembelian"


def test_last_line_of_a_paragraph_is_not_a_title():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _text(page, 50, 80, "Lampiran ini memuat rincian pembelian perangkat selama periode laporan dan disusun untuk", 9)
    _text(page, 50, 91, "Bagian Keuangan Pusat", 9)
    _grid(page, [100, 140, 220, 380, 420, 515], 100, ITEMS)

    (table,) = _tables(doc)[0]
    assert "table_title" not in table


def test_continued_table_keeps_the_title_from_the_previous_page():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _text(page, 50, 100, "A. Daftar Barang", 11, True)
    _grid(page, [100, 140, 220, 380, 420, 515], 108, ITEMS)
    page2 = doc.new_page(width=595, height=842)
    _grid(page2, [100, 140, 220, 380, 420, 515], 60, [ITEMS[0], ["3", "MS-02", "Mouse", "9", "150.000"],
                                                      ["4", "KB-01", "Keyboard", "9", "250.000"]])

    first_page, second_page = _tables(doc)
    assert first_page[0]["table_title"] == "A. Daftar Barang"
    assert second_page[0]["table_title"] == "A. Daftar Barang"
    assert second_page[0]["table_title_source"] == "continued"
    assert second_page[0]["table_title_page"] == 1


# --- export-everything workbook ------------------------------------------------

def _book(mode="pages"):
    block = {
        "title": "Tabel 1 · A. Tiket Berdasarkan Kategori",
        "subtitle": "Halaman 1 · 2 baris · judul tercetak di dokumen",
        "header": ["Kategori", "Masuk", "Nilai"],
        "rows": [["Akses akun", "42", "1.250.000"], ["Jaringan", "36", "3.400.000"]],
    }
    return {
        "mode": mode,
        "sheets": [
            {"name": "Halaman 1", "heading": "Halaman 1 — laporan.pdf", "info": "1 tabel · 2 baris", "blocks": [block]},
            {"name": "Laporan: November/2026 [final] versi sangat panjang", "heading": "x", "info": "", "blocks": [block]},
            {"name": "Kosong", "heading": "kosong.pdf", "info": "tidak ada tabel", "blocks": []},
        ],
        "contents": [
            {"sheet": "Halaman 1", "label": "Halaman 1", "pages": 1, "tables": 1, "rows": 2, "note": ""},
            {"sheet": None, "label": "Halaman 2", "pages": 1, "tables": 0, "rows": 0, "note": "tidak ada tabel terdeteksi"},
        ],
    }


def test_book_workbook_has_contents_links_and_a_sheet_per_page():
    workbook = load_workbook(io.BytesIO(build_book_workbook(_book(), source_name="laporan.pdf")))

    assert workbook.sheetnames[0] == "Daftar Isi"
    assert workbook.sheetnames[1] == "Halaman 1"
    assert len(workbook.sheetnames[2]) <= 31 and not set("[]:*?/\\") & set(workbook.sheetnames[2])
    sheet = workbook["Halaman 1"]
    assert sheet["A1"].value == "Halaman 1 — laporan.pdf"
    assert sheet["A4"].value == "Tabel 1 · A. Tiket Berdasarkan Kategori"
    values = [[cell.value for cell in row] for row in sheet.iter_rows(min_row=6, max_row=8, max_col=3)]
    assert values == [["Kategori", "Masuk", "Nilai"], ["Akses akun", 42, 1250000], ["Jaringan", 36, 3400000]]
    contents = workbook["Daftar Isi"]
    links = [cell.hyperlink.location if cell.hyperlink and cell.hyperlink.location else (cell.hyperlink.target if cell.hyperlink else None)
             for row in contents.iter_rows() for cell in row if cell.hyperlink]
    assert any("Halaman 1" in str(link) for link in links)
    assert any(str(link).endswith("!A4") for link in links)  # straight to the table
    assert workbook["Kosong"]["A4"].value == "Tidak ada tabel terdeteksi."


def test_sheet_names_are_excel_safe_and_unique():
    names = safe_sheet_names(["Daftar Isi", "PO: 2026/11", "PO  2026 11", "", "x" * 40])
    assert names[0] != "Daftar Isi"
    assert len(set(name.casefold() for name in names)) == len(names)
    assert all(len(name) <= 31 and not set("[]:*?/\\") & set(name) for name in names)


def test_export_workbook_endpoint(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app

    with TestClient(app) as client:
        session = client.get("/api/session").json()
        response = client.post(
            "/api/documents/export/workbook",
            json={**_book("documents"), "filename": "hasil.xlsx", "source_name": "2 dokumen"},
            headers={"X-DocuFlow-CSRF": session["csrf_token"]},
        )
        assert response.status_code == 200, response.text
        workbook = load_workbook(io.BytesIO(response.content))
        assert workbook.sheetnames[0] == "Daftar Isi"
        empty = client.post(
            "/api/documents/export/workbook",
            json={"sheets": [{"name": "a", "blocks": []}]},
            headers={"X-DocuFlow-CSRF": session["csrf_token"]},
        )
        assert empty.status_code == 400


# --- a number OCR missed in a numeric column -------------------------------------

class _ScanPage:
    """Scanned page stand-in: page image with ink only where a value is printed."""

    ocr_word_count = 40

    def __init__(self, ink_cells):
        import cv2
        import numpy as np

        self.rect = pymupdf.Rect(0, 0, 595, 842)
        image = np.full((842, 595), 255, dtype=np.uint8)
        for x0, y0, x1, y1 in ink_cells:
            image[y0:y1, x0:x1] = 20
        self._png = cv2.imencode(".png", image)[1].tobytes()

    def get_table_image_bytes(self):
        return self._png


def _numeric_table():
    rows = [["Laptop", "86", ""], ["Desktop", "44", "2"], ["Printer", "21", "3"], ["Access point", "16", "1"]]
    return {
        "table_role": "line_items",
        "headers": ["Perangkat", "Jumlah", "Servis"],
        "rows": rows,
        "source_bbox": [100, 100, 400, 190],
        "column_source_bounds": [[100, 200], [200, 300], [300, 400]],
        "row_source_bboxes": [[100, 110 + 20 * i, 400, 124 + 20 * i] for i in range(4)],
    }


def test_missed_digit_is_read_again_and_flagged(monkeypatch):
    from backend.engine import ocr_adapter
    from backend.engine.table_extraction.pipeline import _recover_empty_cells_by_crop

    monkeypatch.setattr(ocr_adapter, "recognize_ocr_text_line_crop", lambda page, crop, **_: {"text": "8", "confidence": 0.95})
    table = _numeric_table()
    _recover_empty_cells_by_crop(_ScanPage([(340, 113, 346, 122)]), table)

    assert table["rows"][0][2] == "8"
    assert table["cell_review_flags"][0][2] is True
    assert table["review_issues"][-1]["code"] == "cell_recovered_by_crop_ocr"


def test_unreadable_number_is_flagged_not_silent(monkeypatch):
    from backend.engine import ocr_adapter
    from backend.engine.table_extraction.pipeline import _recover_empty_cells_by_crop

    monkeypatch.setattr(ocr_adapter, "recognize_ocr_text_line_crop", lambda page, crop, **_: {"text": "日", "confidence": 0.64})
    table = _numeric_table()
    _recover_empty_cells_by_crop(_ScanPage([(340, 113, 346, 122)]), table)

    assert table["rows"][0][2] == ""
    assert table["cell_review_flags"][0][2] is True
    assert table["review_issues"][-1]["code"] == "empty_cell_in_numeric_column"


def test_really_empty_cell_on_blank_paper_is_left_alone(monkeypatch):
    from backend.engine import ocr_adapter
    from backend.engine.table_extraction.pipeline import _recover_empty_cells_by_crop

    calls = []
    monkeypatch.setattr(ocr_adapter, "recognize_ocr_text_line_crop", lambda *args, **kwargs: calls.append(1))
    table = _numeric_table()
    _recover_empty_cells_by_crop(_ScanPage([]), table)

    assert calls == []
    assert not table.get("review_issues")
