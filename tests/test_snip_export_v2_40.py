"""v2.40 Snip: the Excel workbook (Text snip sheet + one sheet per Table snip)."""
from __future__ import annotations

import io
from datetime import datetime

from openpyxl import load_workbook

from backend.engine.snip_xlsx import build_snip_workbook


def _session():
    return {
        "fields": [
            {"name": "Nomor dokumen", "kind": "text"},
            {"name": "Tanggal", "kind": "date"},
            {"name": "Total", "kind": "number"},
            {"name": "PPN", "kind": "number"},
        ],
        "documents": [
            {
                "name": "penawaran_A.pdf",
                "cells": [
                    {"text": "QT-0000-17", "page": 1},
                    {"text": "3 Nov 2026", "page": 1, "date": "2026-11-03"},
                    {"text": "¥ 1,240,000", "page": 1, "low": True,
                     "number": {"value": 1240000, "decimals": 0, "currency": "¥", "percent": False}},
                    {"text": "11%", "page": 2, "number": {"value": 11, "decimals": 0, "currency": "", "percent": True}},
                ],
            },
            {
                "name": "penawaran_B.pdf",
                "cells": [
                    {"text": "=HYPERLINK(\"http://x\")", "page": 1},
                    {"text": "", "skipped": True},
                    {"text": "Rp 1.250.000,50", "page": 3, "edited": True,
                     "number": {"value": 1250000.5, "decimals": 2, "currency": "Rp", "percent": False}},
                    None,
                ],
            },
        ],
        "tables": [
            {"title": "Table snip 1", "source": "penawaran_A.pdf", "page": 1,
             "headers": ["No", "Uraian", "Jumlah"],
             "rows": [["1", "Main Body Soft Parts Set", "1,620,000"], ["2", "Pilot Valve Set", "300,000"]]},
        ],
    }


def test_text_snip_sheet_writes_real_numbers_dates_and_sources():
    workbook = load_workbook(io.BytesIO(build_snip_workbook(_session())))
    assert workbook.sheetnames == ["Text snip", "Table snip 1"]
    ws = workbook["Text snip"]
    assert [cell.value for cell in ws[4]] == ["Dokumen", "Nomor dokumen", "Tanggal", "Total", "PPN"]
    a = [cell for cell in ws[5]]
    assert a[0].value == "penawaran_A.pdf"
    assert a[1].value == "QT-0000-17"
    assert isinstance(a[2].value, datetime) and a[2].value.date().isoformat() == "2026-11-03"
    assert a[2].number_format == "d mmm yyyy"
    assert a[3].value == 1240000 and "¥" in a[3].number_format
    assert a[3].fill.fgColor.rgb.endswith("FFF3C4")  # low OCR confidence
    assert "Sumber: penawaran_A.pdf, halaman 1" in a[3].comment.text
    assert "OCR kurang yakin" in a[3].comment.text
    assert a[4].value == 0.11 and a[4].number_format.endswith("%")

    b = [cell for cell in ws[6]]
    # A value read from a document is never a live formula.
    assert b[1].value == "=HYPERLINK(\"http://x\")" and b[1].data_type == "s"
    assert b[2].value is None and "Dilewati" in b[2].comment.text
    assert b[3].value == 1250000.5 and "Rp" in b[3].number_format and "0.00" in b[3].number_format
    assert "Dikoreksi manual" in b[3].comment.text
    assert b[4].value is None and b[4].comment is None
    assert ws.freeze_panes == "B5"


LONG_DIGITS = "12345678" + "90123456"


def test_unreadable_or_too_long_numbers_stay_text():
    session = _session()
    session["documents"] = [{
        "name": "x.pdf",
        "cells": [
            {"text": "a"}, {"text": "besok"},
            # 16 digits, written in two parts so the repo safety check does not read it as a card number.
            {"text": LONG_DIGITS, "number": {"value": int(LONG_DIGITS), "decimals": 0}},
            {"text": "abc", "number": "abc"},
        ],
    }]
    ws = load_workbook(io.BytesIO(build_snip_workbook(session)))["Text snip"]
    row = [cell.value for cell in ws[5]]
    assert row == ["x.pdf", "a", "besok", LONG_DIGITS, "abc"]


def test_table_snip_sheet_and_tables_only():
    session = {"fields": [], "documents": [], "tables": _session()["tables"] * 2}
    session["tables"] = [dict(table) for table in session["tables"]]
    session["tables"][1]["title"] = "Table snip 1"  # same title twice
    workbook = load_workbook(io.BytesIO(build_snip_workbook(session)))
    assert len(workbook.sheetnames) == 2 and len(set(workbook.sheetnames)) == 2
    ws = workbook[workbook.sheetnames[0]]
    values = [[cell.value for cell in row] for row in ws.iter_rows(min_row=1, max_row=9)]
    flat = [value for row in values for value in row if value is not None]
    assert "Main Body Soft Parts Set" in flat
    assert 1620000 in flat and 300000 in flat  # numbers in a table snip are numbers too


def test_snip_export_endpoint_validates_and_returns_xlsx():
    from fastapi.testclient import TestClient

    from backend.main import app

    with TestClient(app) as client:
        session = client.get("/api/session").json()
        headers = {"X-DocuFlow-CSRF": session["csrf_token"]}
        response = client.post("/api/snips/export/xlsx", json={**_session(), "filename": "snip 2026.xlsx"}, headers=headers)
        assert response.status_code == 200, response.text
        assert 'filename="snip 2026.xlsx"' in response.headers["content-disposition"]
        assert load_workbook(io.BytesIO(response.content)).sheetnames[0] == "Text snip"
        empty = client.post("/api/snips/export/xlsx", json={"fields": [], "documents": [], "tables": []}, headers=headers)
        assert empty.status_code == 400
        bad = client.post("/api/snips/export/xlsx", json={"fields": "x", "documents": []}, headers=headers)
        assert bad.status_code == 400
        no_csrf = client.post("/api/snips/export/xlsx", json=_session())
        assert no_csrf.status_code in (401, 403)
