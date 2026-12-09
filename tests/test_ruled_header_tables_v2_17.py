"""v2.17: every table in the file is extracted, including two-column ones.

Fictional layouts modelled on two scan complaints:
* a borderless two-column table ("Indikator | Hasil") whose only printed
  line is the rule under its header, after another table on the same page;
* a separate ruled "Ringkasan" table under the item table, which must stay
  its own table and not also be copied onto the item table as footer rows.
"""
from __future__ import annotations

import pymupdf

from backend.engine.document_parser import inspect_pdf


def _text(page, x, y, value, size=7.5, bold=False):
    page.insert_text((x, y), value, fontsize=size, fontname="hebo" if bold else "helv")


def _report_page(*, header_rule=True, row_pitch=23.0):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _text(page, 50, 60, "LAPORAN MUTASI PERSEDIAAN", 16, True)
    _text(page, 50, 126, "A. Pergerakan Barang", 11, True)
    columns = [80, 135, 265, 330, 385, 440, 495]
    for x, label in zip(columns, ["Kode", "Nama Barang", "Saldo Awal", "Masuk", "Keluar", "Saldo Akhir", "Satuan"]):
        _text(page, x, 148, label, bold=True)
    page.draw_line((75, 156), (540, 156), width=0.8)
    rows = [
        ["SP-001", "Filter oli mesin", "120", "50", "42", "128", "pcs"],
        ["SP-014", "V-belt tipe B-72", "85", "20", "31", "74", "pcs"],
        ["SP-026", "Seal hydraulic 32 mm", "64", "40", "18", "86", "pcs"],
    ]
    y = 176.0
    for row in rows:
        for x, value in zip(columns, row):
            _text(page, x, y, value)
        y += 23
    _text(page, 50, y + 20, "B. Catatan Pemeriksaan", 11, True)
    _text(page, 52, y + 35, "- Filter oli mesin: jumlah fisik sesuai kartu stok.", 8)
    _text(page, 50, y + 70, "C. Ringkasan", 11, True)
    top = y + 90
    _text(page, 85, top, "Indikator", bold=True)
    _text(page, 285, top, "Hasil", bold=True)
    if header_rule:
        page.draw_line((80, top + 9), (545, top + 9), width=0.8)
    y = top + 28
    for label, value in [("Total SKU dipantau", "6 SKU"), ("SKU dengan selisih", "1 SKU"),
                         ("SKU di bawah stok minimum", "0 SKU"), ("Tindak lanjut", "Verifikasi transaksi V-belt B-72")]:
        _text(page, 85, y, label)
        _text(page, 285, y, value)
        y += row_pitch
    _text(page, 50, y + 18, "Disusun oleh: Admin Persediaan Diperiksa: Kepala Gudang", 8)
    return doc.tobytes()


def _tables(pdf_bytes):
    return inspect_pdf(pdf_bytes, run_ocr=False)["pages"][0]["tables"]


def test_two_column_table_under_a_ruled_header_is_found_after_another_table():
    tables = _tables(_report_page())

    assert [table["headers"] for table in tables] == [
        ["Kode", "Nama Barang", "Saldo Awal", "Masuk", "Keluar", "Saldo Akhir", "Satuan"],
        ["Indikator", "Hasil"],
    ]
    assert tables[1]["rows"] == [
        ["Total SKU dipantau", "6 SKU"],
        ["SKU dengan selisih", "1 SKU"],
        ["SKU di bawah stok minimum", "0 SKU"],
        ["Tindak lanjut", "Verifikasi transaksi V-belt B-72"],
    ]


def test_aligned_text_without_a_header_rule_is_not_made_into_a_table():
    tables = _tables(_report_page(header_rule=False))

    assert [table["headers"][0] for table in tables] == ["Kode"]


def test_single_spaced_block_under_a_rule_is_not_rows():
    # "Bill To | Ship To" with one underline and single-spaced address lines.
    tables = _tables(_report_page(row_pitch=9.0))

    assert [table["headers"][0] for table in tables] == ["Kode"]


def _po_page():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    def grid(xs, top, rows, row_h=22):
        edges = [top + i * row_h for i in range(len(rows) + 1)]
        for y in edges:
            page.draw_line((xs[0], y), (xs[-1], y), width=0.7)
        for x in xs:
            page.draw_line((x, edges[0]), (x, edges[-1]), width=0.7)
        for r, cells in enumerate(rows):
            for c, cell in enumerate(cells):
                _text(page, xs[c] + 5, edges[r] + row_h * 0.62, cell, 8.5, bold=(r == 0))
        return edges[-1]

    bottom = grid([50, 84, 140, 300, 340, 395, 480, 560], 122, [
        ["No", "Kode", "Deskripsi Barang", "Qty", "Satuan", "Harga Satuan", "Jumlah"],
        ["1", "EL-204", "Kabel NYY 4 x 2,5 mm", "25", "roll", "1.250.000", "31.250.000"],
        ["2", "BR-110", "Bearing SKF 6204-2RS", "40", "pcs", "185.000", "7.400.000"],
        ["3", "SA-032", "Sarung tangan safety", "60", "pasang", "42.500", "2.550.000"],
    ])
    grid([140, 400, 530], bottom + 10, [
        ["Ringkasan", "Nilai (Rp)"],
        ["Subtotal", "41.200.000"],
        ["PPN 11%", "4.532.000"],
        ["Pengiriman", "350.000"],
        ["TOTAL", "46.082.000"],
    ])
    return doc.tobytes()


def test_separate_summary_table_is_not_copied_onto_the_item_table():
    items, summary = _tables(_po_page())

    assert items["headers"][0] == "No" and len(items["rows"]) == 3
    assert items.get("financial_summary_items") == []
    assert summary["headers"] == ["Ringkasan", "Nilai (Rp)"]
    assert [row[0] for row in summary["rows"]] == ["Subtotal", "PPN 11%", "Pengiriman", "TOTAL"]
