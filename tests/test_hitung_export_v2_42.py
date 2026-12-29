"""v2.42 🧮 Hitung: per-row checks as formula columns next to their table.

Invented invoice continued over two pages: rows 1-3 on page 1 (table key
"t1"), rows 4-5 on page 2 ("t2"). Row 3 is wrong (3 × 45,000 printed as
145,000) and row 5 is unticked in DocuFlow.
"""
from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from openpyxl import load_workbook

from backend.api.routes.export import _row_refs, _validate_book
from backend.engine.book_xlsx import build_book_workbook
from backend.engine.layout_xlsx import build_layout_workbook

PAGE1 = [("1", "Sample gasket set", "4", "12,500", "50,000"), ("2", "Example seal kit", "2", "88,000", "176,000"),
         ("3", "Test valve spring", "3", "45,000", "145,000")]
PAGE2 = [("4", "Example bearing", "8", "61,000", "488,000"), ("5", "Demo pressure gauge", "2", "74,500", "149,000")]
HEADERS = ["No", "Description", "Qty", "Unit price", "Amount"]


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def _row_check():
    rows = []
    for key, part in (("t1", PAGE1), ("t2", PAGE2)):
        for row, (_no, name, qty, unit, amount) in enumerate(part):
            bad = _number(qty) * _number(unit) != _number(amount)
            rows.append({
                "label": f"Baris {len(rows) + 1} · {name} · hal. {1 if key == 't1' else 2}",
                "cells": {letter: {"table": key, "row": row, "column": column} for letter, column in (("A", 2), ("B", 3), ("C", 4))},
                "values": {"A": {"t": qty, "n": _number(qty)}, "B": {"t": unit, "n": _number(unit)}, "C": {"t": amount, "n": _number(amount)}},
                "status": "skip" if len(rows) == 4 else "bad" if bad else "ok",
                "excluded": len(rows) == 4,
                "tolerance": 1,
            })
    return {
        "title": "A × B = C", "left": ["A", "*", "B"], "right": ["C"], "mode": "rows", "compare": "number",
        "status": "bad", "summary": "per baris · 3 dari 4 cocok · halaman 1–2",
        "labels": [{"letter": "A", "name": "Kolom Qty · Tabel 1 · hal. 1–2"}], "scalars": {}, "sums": [], "rows": rows,
    }


def _other_checks():
    # Not placed next to the table: a Σ check, a text check, and a per-row
    # check with a typed rate and a cell label (the rate is a constant).
    sum_check = {"title": "Σ(C) = D", "left": ["Σ", "(", "C", ")"], "right": ["D"], "mode": "total", "compare": "number",
                 "status": "ok", "scalars": {"D": {"t": "1,008,000", "n": 1008000}}, "sums": [], "rows": []}
    text_check = {"title": "P = Q", "left": ["P"], "right": ["Q"], "mode": "rows", "compare": "text", "status": "ok",
                  "rows": [{"label": "x", "cells": {"P": {"table": "t1", "row": 0, "column": 1}, "Q": {"table": "t1", "row": 0, "column": 1}},
                            "values": {}, "status": "ok"}]}
    rate = {"title": "C × 11%", "left": ["C", "*", "11", "%"], "right": [], "mode": "rows", "compare": "calc", "status": "calc",
            "scalars": {}, "sums": [],
            "rows": [{"label": f"Baris {row + 1}", "cells": {"C": {"table": "t1", "row": row, "column": 4}},
                      "values": {"C": {"t": amount, "n": _number(amount)}}, "status": "calc"} for row, (*_rest, amount) in enumerate(PAGE1)]}
    return [sum_check, text_check, rate]


def _table(key, rows):
    return {"hitung_key": key, "headers": HEADERS, "rows": [list(row) for row in rows], "table_role": "line_items", "column_count": 5}


def _recalculate(content: bytes) -> dict[str, list[list[str]]]:
    """Values after LibreOffice recalculates the formulas (CSV of every sheet)."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        pytest.skip("LibreOffice is not installed")
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "book.xlsx"
        source.write_bytes(content)
        subprocess.run([soffice, "--headless", "--calc", "--convert-to",
                        "csv:Text - txt - csv (StarCalc):44,34,UTF8,1,,0,false,true,false,false,false,-1",
                        "--outdir", folder, str(source)], check=True, capture_output=True, timeout=120)
        sheets = {}
        for path in Path(folder).glob("book-*.csv"):
            sheets[path.stem.removeprefix("book-")] = [line.split(",") for line in path.read_text(encoding="utf-8").splitlines()]
        return sheets


def test_page_workbook_gets_formula_columns_and_numbers():
    checks = [_row_check(), *_other_checks()]
    content = build_layout_workbook({"pages": [{"page_number": 1, "tables": [_table("t1", PAGE1)]}]}, source_name="contoh.pdf", checks=checks)
    wb = load_workbook(io.BytesIO(content))
    assert "Pengecekan" in wb.sheetnames
    ws = wb["Data H1-T1"]
    heads = [cell.value for cell in ws[1]]
    assert heads[:5] == ["No", "Description", "Qty (A)", "Unit price (B)", "Amount (C)"]
    # The per-row check, then the rate check ("calc": one column, no Cek).
    assert heads[5:] == ["A × B", "Cek 1", "Selisih 1", "C × 11%"]
    assert ws["F2"].value == "=C2*D2"
    assert ws["G4"].value == '=IF(ROUND(ABS(E4-F4),8)<=1,"✓","✗")'
    assert ws["H4"].value == "=E4-F4"
    assert ws["I2"].value == "=E2*11%"
    # "12,500" was text (ambiguous separator); the labelled cells now hold
    # the number Hitung read, so the formulas do not depend on Excel's language.
    assert ws["D2"].value == 12500 and ws["E4"].value == 145000
    assert ws["B2"].value == "Sample gasket set"
    assert ws.auto_filter.ref == "A1:I4"
    # Rows of page 2 are not in this workbook; the Daftar Isi links Pengecekan.
    assert ws.max_row == 4
    assert any(cell.value == "Pengecekan" for cell in wb["Daftar Isi"]["A"])

    values = _recalculate(content)["Data H1-T1"]
    assert values[1][5:9] == ["50000", "✓", "0", "5500"]
    assert values[3][5:8] == ["135000", "✗", "10000"]


def test_decimal_amounts_get_the_same_mark_as_in_the_app():
    # 3 x 33.33 = 99.99 against 100.00: the difference is exactly the allowed
    # 0.01, but Excel stores a hair more than that and printed a cross where the
    # app shows a tick. The real difference in the second row stays a cross.
    printed = [("1", "Example hose", "3", "33.33", "100.00"), ("2", "Test clamp", "3", "33.33", "100.01")]
    rows = [
        {
            "label": f"Baris {index + 1}",
            "cells": {letter: {"table": "t1", "row": index, "column": column} for letter, column in (("A", 2), ("B", 3), ("C", 4))},
            "values": {letter: {"t": row[column], "n": float(row[column])} for letter, column in (("A", 2), ("B", 3), ("C", 4))},
            "status": status, "tolerance": 0.01,
        }
        for index, (row, status) in enumerate(zip(printed, ("ok", "bad")))
    ]
    check = {**_row_check(), "rows": rows}
    content = build_layout_workbook({"pages": [{"page_number": 1, "tables": [_table("t1", printed)]}]}, source_name="contoh.pdf", checks=[check])
    values = _recalculate(content)
    assert [row[6] for row in values["Data H1-T1"][1:3]] == ["✓", "✗"]
    marks = [cell for row in values["Pengecekan"] for cell in row if cell in {"✓", "✗"}]
    assert marks[:2] == ["✓", "✗"]


def test_document_workbook_places_rows_of_a_continued_table():
    # One block for the table continued over two pages, with a section row
    # (not a table row) between the parts.
    block_rows = [list(row) for row in PAGE1] + [["", "Section B", "", "", ""]] + [list(row) for row in PAGE2]
    refs = [["t1", 0], ["t1", 1], ["t1", 2], None, ["t2", 0], ["t2", 1]]
    book = {
        "mode": "pages",
        "sheets": [{"name": "Halaman 1-2", "heading": "Halaman 1-2", "info": "", "blocks": [
            {"title": "Tabel 1", "subtitle": "", "header": HEADERS, "rows": block_rows, "row_refs": refs}]}],
        "contents": [],
        "checks": [_row_check()],
    }
    content = build_book_workbook(book, source_name="contoh.pdf")
    ws = load_workbook(io.BytesIO(content))["Halaman 1-2"]
    header_row = next(row for row in range(1, 10) if ws.cell(row=row, column=1).value == "No")
    first = header_row + 1
    assert [ws.cell(row=header_row, column=c).value for c in range(6, 9)] == ["A × B", "Cek", "Selisih"]
    assert ws.cell(row=first, column=6).value == f"=C{first}*D{first}"
    assert ws.cell(row=first + 3, column=6).value is None  # the section row
    assert ws.cell(row=first + 4, column=6).value == f"=C{first + 4}*D{first + 4}"
    assert ws.cell(row=first + 5, column=7).value == "tidak ikut"  # unticked in DocuFlow
    assert ws.cell(row=first + 5, column=6).value is None

    values = _recalculate(content)["Halaman 1-2"]
    rows = {row[1]: row for row in values if len(row) > 7}
    assert rows["Test valve spring"][6:8] == ["✗", "10000"]
    assert rows["Example bearing"][5:8] == ["488000", "✓", "0"]


def test_without_checks_the_export_is_unchanged():
    page = {"pages": [{"page_number": 1, "tables": [_table("t1", PAGE1)]}]}
    wb = load_workbook(io.BytesIO(build_layout_workbook(page, source_name="contoh.pdf")))
    assert "Pengecekan" not in wb.sheetnames
    ws = wb["Data H1-T1"]
    assert [cell.value for cell in ws[1]] == HEADERS
    assert ws["D2"].value == "12,500"


def test_row_refs_are_validated():
    assert _row_refs([["t1", 0], ["t1", "x"], None, ["t1", True], [5, 1], ["t1", 2, 3]], 4) == [["t1", 0], None, None, None]
    assert _row_refs("nope", 3) == []
    assert _row_refs([None, None], 2) == []
    payload = {"sheets": [{"name": "S", "blocks": [{"header": ["a"], "rows": [["1"], ["2"]], "row_refs": [["k", 1], ["k", 0], ["k", 9]]}]}]}
    _source, book, _name = _validate_book(payload)
    assert book["sheets"][0]["blocks"][0]["row_refs"] == [["k", 1], ["k", 0]]


def test_malformed_cells_are_skipped():
    check = _row_check()
    check["rows"][0]["cells"] = {"A": {"table": "t1", "row": "zero", "column": 2}}
    check["rows"][1]["cells"] = {"A": {"table": "t1", "row": 1, "column": 99}, "B": {"table": "t1", "row": 1, "column": 3}, "C": {"table": "t1", "row": 1, "column": 4}}
    check["rows"][2]["cells"]["C"] = {"table": "t2", "row": 2, "column": 4}  # cells of two table rows
    content = build_layout_workbook({"pages": [{"page_number": 1, "tables": [_table("t1", PAGE1)]}]}, checks=[check, "junk", {"mode": "rows"}])
    ws = load_workbook(io.BytesIO(content))["Data H1-T1"]
    assert [cell.value for cell in ws[1]] == HEADERS  # nothing placeable
    assert ws["D2"].value == "12,500"
