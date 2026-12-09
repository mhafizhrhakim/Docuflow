"""Server-side layout Excel export endpoint."""
from __future__ import annotations

import io

from openpyxl import load_workbook


def _table():
    return {
        "headers": ["No", "Description", "Amount"],
        "header_cells": [
            {"row": 0, "column": 0, "text": "No", "colspan": 1, "source_bbox": [40, 100, 70, 116]},
            {"row": 0, "column": 1, "text": "Description", "colspan": 1, "source_bbox": [70, 100, 270, 116]},
            {"row": 0, "column": 2, "text": "Amount", "colspan": 1, "source_bbox": [270, 100, 370, 116]},
        ],
        # Second row carries a user-approved correction already applied in the browser.
        "rows": [["1", "Seal kit", "1.375.000"], ["2", "Bearing 6204", "150.000"]],
        "cell_source_bboxes": [
            [[40, 116, 70, 132], [70, 116, 270, 132], [270, 116, 370, 132]],
            [[40, 132, 70, 148], [70, 132, 270, 148], [270, 132, 370, 148]],
        ],
        "source_bbox": [40, 100, 370, 148],
    }


def test_layout_export_returns_workbook_with_replica_and_data(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/export/xlsx",
        json={"source_name": "inv.pdf", "filename": "inv-halaman-1.xlsx",
              "pages": [{"page_number": 1, "tables": [_table()]}]},
        headers=csrf,
    )
    assert response.status_code == 200, response.text
    assert "inv-halaman-1.xlsx" in response.headers["content-disposition"]
    workbook = load_workbook(io.BytesIO(response.content))
    assert "Tampilan Hal 1" in workbook.sheetnames
    data = workbook[[name for name in workbook.sheetnames if name.startswith("Data H1-T1")][0]]
    assert data["B3"].value == "Bearing 6204"
    assert data["C2"].value == 1375000


def test_layout_export_requires_csrf_and_tables(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    assert client.post("/api/documents/export/xlsx", json={"pages": [{"tables": [_table()]}]}).status_code in {401, 403}
    empty = client.post("/api/documents/export/xlsx", json={"pages": [{"tables": []}]}, headers=csrf)
    assert empty.status_code == 400
