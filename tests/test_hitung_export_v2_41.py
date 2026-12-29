"""v2.41 🧮 Hitung: the "Pengecekan" sheet keeps real Excel formulas."""
from __future__ import annotations

import io

from openpyxl import load_workbook

from backend.engine.book_xlsx import build_book_workbook
from backend.engine.snip_xlsx import build_snip_workbook

# The same shape the browser sends (hitung-panel.js exportChecks), for an
# invented invoice whose row 3 is wrong (3 × 45,000 printed as 145,000).
ROWS = [("Sample gasket set", 4, 12500, 50000, "ok"), ("Example seal kit", 2, 88000, 176000, "ok"),
        ("Test valve spring", 3, 45000, 145000, "bad"), ("Demo hose clamp", 10, 2150, 21500, "ok")]


def _checks():
    per_row = {
        "title": "A × B = C", "left": ["A", "*", "B"], "right": ["C"], "mode": "rows", "compare": "number",
        "status": "bad", "summary": "per baris · 3 dari 4 cocok",
        "labels": [{"letter": "A", "name": "Kolom Qty · Tabel 1 · hal. 1"}, {"letter": "B", "name": "Kolom Unit price · Tabel 1 · hal. 1"},
                   {"letter": "C", "name": "Kolom Amount · Tabel 1 · hal. 1"}],
        "scalars": {}, "sums": [],
        "rows": [{"label": f"Baris {i + 1} · {name}", "values": {"A": {"t": str(q), "n": q}, "B": {"t": f"{u:,}", "n": u}, "C": {"t": f"{a:,}", "n": a}},
                  "status": status, "excluded": False, "tolerance": 1} for i, (name, q, u, a, status) in enumerate(ROWS)],
    }
    total = {
        "title": "Σ(C) = D", "left": ["Σ", "(", "C", ")"], "right": ["D"], "mode": "total", "compare": "number",
        "status": "ok", "summary": "392,500 = 392,500", "tolerance": 1,
        "labels": [{"letter": "C", "name": "Kolom Amount"}, {"letter": "D", "name": "Subtotal: 392,500"}],
        "scalars": {"D": {"t": "392,500", "n": 392500, "label": "Subtotal"}},
        "sums": [{"tokens": ["C"], "labels": ["C"], "items": [
            {"label": f"Baris {i + 1}", "excluded": False, "values": {"C": {"t": f"{a:,}", "n": a}}} for i, (_n, _q, _u, a, _s) in enumerate(ROWS)]}],
        "rows": [], "result": {"left": 392500, "right": 392500, "status": "ok"},
    }
    product_sum = {
        "title": "Σ(A × B) = D", "left": ["Σ", "(", "A", "*", "B", ")"], "right": ["D"], "mode": "total", "compare": "number",
        "status": "bad", "summary": "382,500 ≠ 392,500", "tolerance": 1,
        "labels": [], "scalars": {"D": {"t": "392,500", "n": 392500}},
        "sums": [{"tokens": ["A", "*", "B"], "labels": ["A", "B"], "items": [
            {"label": f"Baris {i + 1}", "excluded": i == 3, "values": {"A": {"t": str(q), "n": q}, "B": {"t": str(u), "n": u}}}
            for i, (_n, q, u, _a, _s) in enumerate(ROWS)]}],
        "rows": [], "result": {"left": 382500, "right": 392500, "status": "bad"},
    }
    text = {
        "title": "P = Q", "left": ["P"], "right": ["Q"], "mode": "rows", "compare": "mixed", "status": "bad",
        "summary": "per baris · 1 dari 3 cocok",
        "labels": [{"letter": "P", "name": "Kolom No. PO · Text snip"}, {"letter": "Q", "name": "Kolom PO · Text snip"}],
        "scalars": {}, "sums": [],
        "rows": [
            {"label": "a.pdf", "values": {"P": {"t": "=HYPERLINK(\"x\")"}, "Q": {"t": "=HYPERLINK(\"x\")"}}, "status": "ok"},
            {"label": "b.pdf", "values": {"P": {"t": "PT. Contoh"}, "Q": {"t": "PT CONTOH"}}, "status": "similar"},
            {"label": "c.pdf", "values": {"P": {"t": "14 Nov 2026", "d": "2026-11-14"}, "Q": {"t": "15/11/2026", "d": "2026-11-15"}}, "status": "bad"},
        ],
    }
    broken = {"title": "Σ(G) = D", "left": ["Σ", "(", "G", ")"], "right": ["D"], "mode": "total", "compare": "number",
              "status": "error", "summary": "\"N/A\" bukan angka", "scalars": {}, "sums": [], "rows": [],
              "result": {"status": "error", "note": "\"N/A\" bukan angka"}}
    return [per_row, total, product_sum, text, broken]


def _rows(ws):
    return {row[0].row: [cell for cell in row] for row in ws.iter_rows() if any(cell.value is not None for cell in row)}


def _find(ws, text):
    for row in ws.iter_rows():
        for cell in row:
            if cell.value == text:
                return cell
    raise AssertionError(f"{text!r} not in sheet")


def test_pengecekan_sheet_has_live_formulas():
    book = {"mode": "pages", "sheets": [{"name": "Halaman 1", "heading": "Halaman 1", "blocks": [
        {"title": "Tabel 1", "header": ["Qty"], "rows": [["=1+1"]]}]}],
        "contents": [{"sheet": "Halaman 1", "label": "Halaman 1", "tables": 1, "rows": 1}], "checks": _checks()}
    workbook = load_workbook(io.BytesIO(build_book_workbook(book, source_name="invoice_demo.pdf")))
    assert workbook.sheetnames == ["Daftar Isi", "Halaman 1", "Pengecekan"]
    # Document values elsewhere are still never formulas.
    assert workbook["Halaman 1"]["A6"].data_type != "f"
    contents = workbook["Daftar Isi"]
    links = [str(cell.hyperlink.location or cell.hyperlink.target) for row in contents.iter_rows() for cell in row if cell.hyperlink]
    assert any("Pengecekan" in link for link in links)

    ws = workbook["Pengecekan"]
    third = _find(ws, "Baris 3 · Test valve spring").row
    row = [cell.value for cell in ws[third]]
    assert row[1:4] == [3, 45000, 145000]
    assert row[4] == f"=B{third}*C{third}"
    assert row[5] == f"=D{third}"
    assert row[6] == f'=IF(ROUND(ABS(F{third}-E{third}),8)<=1,"✓","✗")'
    assert row[7] == f"=F{third}-E{third}"
    assert ws.cell(row=third, column=5).data_type == "f"

    # Σ(C) = D: values listed with Ikut, then SUMPRODUCT, and D as a fixed cell.
    jumlah = [cell for cell in ws["A"] if cell.value == "Jumlah"]
    assert jumlah and str(ws.cell(row=jumlah[0].row, column=2).value).startswith("=SUMPRODUCT(B")
    result = _find(ws, "Σ(C) = D").row
    assert str(ws.cell(row=result, column=2).value).startswith("=SUMPRODUCT(")
    assert str(ws.cell(row=result, column=3).value).startswith("=$C$")

    # Σ(A × B): one formula per value, the unticked one has Ikut 0.
    product = _find(ws, "Σ(A × B) = D").row
    assert "SUMPRODUCT(D" in str(ws.cell(row=product, column=2).value)
    ikut = [ws.cell(row=cell.row, column=5).value for cell in ws["A"] if str(cell.value).startswith("Baris ") and ws.cell(row=cell.row, column=4).data_type == "f"]
    assert ikut[-4:] == [1, 1, 1, 0]

    # Text: DocuFlow's verdict, the document text stays text; dates get a formula.
    link = _find(ws, "a.pdf").row
    assert ws.cell(row=link, column=2).value == '=HYPERLINK("x")' and ws.cell(row=link, column=2).data_type == "s"
    assert ws.cell(row=link + 1, column=4).value == "≈ mirip"
    assert ws.cell(row=link + 2, column=4).value == f'=IF(B{link + 2}=C{link + 2},"✓","✗")'

    broken = _find(ws, "Σ(G) = D").row
    assert ws.cell(row=broken, column=2).value == '"N/A" bukan angka'


def test_snip_workbook_gets_pengecekan_too():
    snip = {"fields": [{"name": "Total", "kind": "number"}], "documents": [{"name": "a.pdf", "cells": [{"text": "1", "number": {"value": 1, "decimals": 0}}]}],
            "tables": [], "checks": _checks()[:2]}
    workbook = load_workbook(io.BytesIO(build_snip_workbook(snip)))
    assert workbook.sheetnames == ["Text snip", "Pengecekan"]
    only_checks = load_workbook(io.BytesIO(build_snip_workbook({"fields": [], "documents": [], "tables": [], "checks": _checks()[:1]})))
    assert only_checks.sheetnames == ["Pengecekan"]


def test_export_routes_accept_checks():
    from fastapi.testclient import TestClient

    from backend.main import app

    with TestClient(app) as client:
        session = client.get("/api/session").json()
        headers = {"X-DocuFlow-CSRF": session["csrf_token"]}
        book = {"mode": "pages", "sheets": [{"name": "Halaman 1", "blocks": [{"title": "T", "header": ["A"], "rows": [["1"]]}]}],
                "contents": [], "checks": _checks()}
        response = client.post("/api/documents/export/workbook", json=book, headers=headers)
        assert response.status_code == 200, response.text
        assert "Pengecekan" in load_workbook(io.BytesIO(response.content)).sheetnames
        # Junk in "checks" is ignored, not an error.
        junk = client.post("/api/documents/export/workbook", json={**book, "checks": ["x", 3, {"left": "nope"}, {"labels": 5, "rows": 7, "mode": "rows", "sums": "x"}]}, headers=headers)
        assert junk.status_code == 200, junk.text
