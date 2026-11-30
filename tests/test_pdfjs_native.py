"""Regression coverage for the fast PDF.js source-grid path."""
from pathlib import Path
import io
import json
import shutil

import pytest
import pymupdf

from backend.engine import pdfjs_native
from backend.engine.pdfjs_native import extract_grid_table, inspect_with_pdfjs
from backend.engine.document_parser import inspect_pdf

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PDFJS_AVAILABLE = bool(
    shutil.which("node")
    and (PROJECT_ROOT / "node_modules" / "pdfjs-dist" / "package.json").is_file()
)


def test_pdfjs_bridge_stream_preserves_page_indexes_and_reports_only_selected_pages(monkeypatch):
    records = [
        {"type": "start", "total_pages": 3},
        {"type": "page", "page_number": 1, "data": {"page_number": 1, "text_items": [], "rectangles": []}},
        {"type": "page", "page_number": 2, "data": {"page_number": 2, "text_items": [], "rectangles": [], "operators_skipped": True}},
        {"type": "page", "page_number": 3, "data": {"page_number": 3, "text_items": [{"text": "native"}], "rectangles": []}},
        {"type": "complete", "total_pages": 3},
    ]
    output = "".join(json.dumps(record) + "\n" for record in records).encode("utf-8")
    commands = []
    progress = []

    class FakeProcess:
        def __init__(self, command, **_kwargs):
            commands.append(command)
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(output)

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

        def kill(self):
            return None

    monkeypatch.setattr(pdfjs_native.shutil, "which", lambda _name: "node")
    monkeypatch.setattr(pdfjs_native.subprocess, "Popen", FakeProcess)
    result = inspect_with_pdfjs(
        b"sample-pdf", page_numbers=[1, 3],
        progress_callback=lambda completed, total, page: progress.append((completed, total, page)),
    )

    assert result is not None
    pages, _elapsed = result
    assert len(pages) == 3
    assert pages[0]["page_number"] == 1
    assert pages[1]["page_number"] == 2
    assert pages[1]["operators_skipped"] is True
    assert pages[2]["page_number"] == 3
    assert progress == [(1, 3, 1), (2, 3, 2), (3, 3, 3)]
    assert commands[0][-1] == "--pages=1,3"


def test_pdfjs_fast_grid_never_assigns_pre_row_header_echo_to_first_data_row():
    headers = ["#", "Description", "Qty", "Amount"]
    edges = [0.0, 60.0, 250.0, 310.0, 420.0]
    rectangles = []
    band_specs = [(10.0, 20.0), (30.0, 40.0), (50.0, 60.0), (70.0, 80.0)]
    for top, bottom in band_specs:
        for left, right in zip(edges, edges[1:]):
            rectangles.append([left, top, right, bottom])
        # Repeated full-row bounds represent the source table's outer frame;
        # they give the outer boundaries equal geometric support.
        rectangles.append([edges[0], top, edges[-1], bottom])

    text_items = []
    for left, right, label in zip(edges, edges[1:], headers):
        text_items.append({
            "text": label, "x0": left + 5, "y0": 11, "x1": right - 5, "y1": 19,
        })
    # A standalone header marker is just below the ruled header band and close
    # to the first item row. It must not be attached to that row as source data.
    text_items.append({"text": "#", "x0": 8, "y0": 21, "x1": 15, "y1": 28})

    rows = [
        ("173", "Valve assembly", "2", "125.00", 30.0, 38.0),
        ("174", "Filter element", "4", "18.50", 50.0, 58.0),
        ("175", "Gasket kit", "6", "7.25", 70.0, 78.0),
    ]
    for row_id, description, quantity, amount, top, bottom in rows:
        values = [row_id, description, quantity, amount]
        for left, right, value in zip(edges, edges[1:], values):
            text_items.append({
                "text": value,
                "x0": left + 5,
                "y0": top,
                "x1": min(right - 5, left + 5 + max(8, len(value) * 5)),
                "y1": bottom,
            })

    # A genuine continuation below the first row must still attach to it.
    text_items.append({
        "text": "including mounting hardware",
        "x0": 70, "y0": 41, "x1": 220, "y1": 47,
    })

    table = extract_grid_table({
        "page_number": 1,
        "rectangles": rectangles,
        "text_items": text_items,
    })

    assert table is not None
    assert table["rows"][0][0] == "173"
    assert table["rows"][0][1] == "Valve assembly including mounting hardware"
    assert table["rows"][1][0] == "174"
    assert table["rows"][2][0] == "175"


def test_pdfjs_fast_grid_excludes_cross_column_form_metadata_between_item_rows():
    """Multi-field section metadata must not become an item description or code."""
    edges = [0.0, 60.0, 250.0, 310.0, 420.0]
    rectangles = []
    for top, bottom in ((10.0, 20.0), (30.0, 40.0), (70.0, 80.0), (110.0, 120.0)):
        for left, right in zip(edges, edges[1:]):
            rectangles.append([left, top, right, bottom])
        rectangles.append([edges[0], top, edges[-1], bottom])

    text_items = [
        {"text": label, "x0": left + 4, "y0": 11.0, "x1": right - 4, "y1": 19.0}
        for left, right, label in zip(edges, edges[1:], ["No.", "Description", "Qty", "Amount"])
    ]
    rows = [
        ("173", "Valve assembly", "2", "125.00", 30.0),
        ("174", "Filter element", "4", "18.50", 70.0),
        ("175", "Gasket kit", "6", "7.25", 110.0),
    ]
    for row_id, description, quantity, amount, top in rows:
        values = [row_id, description, quantity, amount]
        for left, right, value in zip(edges, edges[1:], values):
            text_items.append({
                "text": value,
                "x0": left + 4,
                "y0": top,
                "x1": min(right - 4, left + 4 + max(8, len(value) * 5)),
                "y1": top + 8,
            })

    # A genuine one-column continuation belongs to item 173.
    text_items.append({
        "text": "including mounting hardware",
        "x0": 70.0, "y0": 43.0, "x1": 220.0, "y1": 49.0,
    })
    # A form-like band with multiple labels across three source columns is not
    # part of the previous item's description or code.
    text_items.extend([
        {"text": "Name:", "x0": 65.0, "y0": 53.0, "x1": 91.0, "y1": 59.0},
        {"text": "Serial #:", "x0": 255.0, "y0": 53.0, "x1": 292.0, "y1": 59.0},
        {"text": "Description:", "x0": 315.0, "y0": 53.0, "x1": 385.0, "y1": 59.0},
    ])

    table = extract_grid_table({
        "page_number": 15,
        "rectangles": rectangles,
        "text_items": text_items,
    })

    assert table is not None
    assert table["rows"][0][0] == "173"
    assert table["rows"][0][1] == "Valve assembly including mounting hardware"
    assert "Name" not in table["rows"][0][1]
    assert "Serial" not in table["rows"][0][1]
