"""v2.20: a text table whose header sits on a shaded band (no lines at all).

Fictional layout modelled on a user sample: "C. Ringkasan dan Tindak Lanjut"
with "Indikator | Hasil | Tindak Lanjut" on grey and rows of plain text
("Jumlah material dipantau | 6 jenis | Pemeriksaan rutin"), followed by a
signature line. Every row is text, so each one also looked like a header and
the table was cut after one row; the shaded band was not yet accepted as the
header's printed mark.
"""
from __future__ import annotations

import numpy as np
import pymupdf

from backend.engine.document_parser import inspect_pdf
from backend.engine.table_extraction.geometry_extraction import (
    _shaded_band_behind_header,
    _steady_pitch_rows,
)

HEADER = ["Indikator", "Hasil", "Tindak Lanjut"]
ROWS = [
    ["Jumlah material dipantau", "6 jenis", "Pemeriksaan rutin"],
    ["Material perlu verifikasi", "1 jenis", "Cek fisik selang udara"],
    ["Status persediaan", "Dalam kondisi terkendali", "Lanjutkan monitoring"],
]
COLUMNS = (52, 221, 401)


def _text(page, x, y, value, size=9, bold=False):
    page.insert_text((x, y), value, fontsize=size, fontname="hebo" if bold else "helv")


def _page(*, shade=True, row_pitch=20.0, band_over_rows=False, header=HEADER, rows=ROWS, signature=True):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _text(page, 49, 100, "B. CATATAN PEMERIKSAAN", 11, True)
    _text(page, 52, 118, "1. Stok bearing dan filter oli sesuai dengan kartu persediaan.")
    _text(page, 49, 170, "C. RINGKASAN DAN TINDAK LANJUT", 11, True)
    if shade:
        bottom = 202 + row_pitch * len(rows) + 6 if band_over_rows else 202
        page.draw_rect(pymupdf.Rect(49, 182, 547, bottom), color=None, fill=(0.886, 0.906, 0.925))
    for x, label in zip(COLUMNS, header):
        _text(page, x, 195, label, bold=True)
    y = 218.0
    for row in rows:
        for x, value in zip(COLUMNS, row):
            _text(page, x, y, value)
        y += row_pitch
    if signature:
        _text(page, 49, y + 12, "Disusun oleh: Admin Gudang")
        _text(page, 308, y + 12, "Diperiksa oleh: Supervisor Logistik")
    return doc.tobytes()


def _text_tables(pdf_bytes):
    tables = inspect_pdf(pdf_bytes, run_ocr=False)["pages"][0]["tables"]
    return [table for table in tables if "Indikator" in " ".join(table.get("headers") or [])]


def test_text_table_under_a_shaded_header_is_read_whole():
    tables = _text_tables(_page())
    assert len(tables) == 1
    assert tables[0]["headers"] == HEADER
    assert tables[0]["rows"] == ROWS  # the signature line under it is not a row


def test_same_rows_without_any_header_mark_stay_text():
    assert _text_tables(_page(shade=False)) == []


def test_single_spaced_block_on_a_shaded_band_is_not_a_table():
    assert _text_tables(_page(row_pitch=11.0)) == []


def test_a_box_shaded_behind_header_and_rows_is_not_a_header_band():
    assert _text_tables(_page(band_over_rows=True)) == []


def test_label_value_pairs_on_a_shaded_band_are_not_a_header():
    header = ["Nama: Gudang Timur", "Tanggal: 30 Nov", "Status: Aktif"]
    tables = inspect_pdf(_page(header=header), run_ocr=False)["pages"][0]["tables"]
    assert not any("Nama: Gudang Timur" in " ".join(table.get("headers") or []) for table in tables)


def test_rows_stop_where_the_row_pitch_widens():
    rows = [{"y": value} for value in (100.0, 120.0, 140.0, 172.0)]
    assert [row["y"] for row in _steady_pitch_rows(rows)] == [100.0, 120.0, 140.0]
    steady = [{"y": value} for value in (100.0, 120.0, 141.0, 161.0)]
    assert len(_steady_pitch_rows(steady)) == 4


class _ScanPage:
    """A scanned page whose grey raster is already cached (1 px = 1 pt)."""

    def __init__(self, gray):
        self._docuflow_gray_raster = (gray.astype(np.float32), 1.0, 1.0)


def _scan_with_band(shaded: bool):
    gray = np.full((300, 600), 247.0)
    if shaded:
        gray[180:205, 49:548] = 226.0
    gray[190:197, 60:110] = 30.0   # header text
    gray[212:219, 60:180] = 30.0   # first row text
    return _ScanPage(gray)


def test_shaded_band_is_measured_from_the_scan_raster():
    kwargs = dict(x_left=55.0, x_right=520.0, header_top=186.0, header_bottom=200.0,
                  row_top=209.0, row_bottom=222.0, is_ocr_page=True)
    assert _shaded_band_behind_header(_scan_with_band(True), **kwargs) is True
    assert _shaded_band_behind_header(_scan_with_band(False), **kwargs) is False
