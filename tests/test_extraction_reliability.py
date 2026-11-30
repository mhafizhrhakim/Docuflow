"""Source-backed regression coverage for confirmed extraction failures."""
from pathlib import Path
import hashlib
import importlib.util
import json
import re
from typing import Any

import pymupdf
import pytest

from backend.engine.ocr_adapter import run_ocr_for_page
from backend.engine.document_parser import inspect_pdf
from backend.engine.table_extractor import _extract_from_native_candidates, extract_tables_from_page


RAPIDOCR_RUNTIME_AVAILABLE = bool(
    importlib.util.find_spec("rapidocr") and importlib.util.find_spec("onnxruntime")
)


def test_repeated_native_headers_and_section_rows_are_context_not_item_rows() -> None:
    # Two item rows separated by a repeated header and a section line (fictional
    # values modelled on a long multi-page PO).
    header = ["#", "Part Type", "Part Number", "Description", "UoM", "Qty"]
    candidate = {
        "bbox": (10.0, 10.0, 400.0, 180.0),
        "column_count": 6,
        "strategy": "lines",
        "rows": [
            header,
            ["173", "", "900620", "SENTER KEPALA LED CONTOH HT-400", "SET", "6"],
            ["Equipment Section Name: PART INFORMATION Serial #: 900906", "", "", "", "", ""],
            header,
            ["174", "", "900906", "BOR LISTRIK CONTOH", "PCE", "1"],
        ],
        "row_bboxes": [
            (10, 10, 400, 20), (10, 20, 400, 35), (10, 35, 400, 45),
            (10, 45, 400, 55), (10, 55, 400, 70),
        ],
        "cell_bboxes": [
            [(10,10,40,20),(40,10,70,20),(70,10,130,20),(130,10,300,20),(300,10,350,20),(350,10,400,20)],
            [(10,20,40,35),(40,20,70,35),(70,20,130,35),(130,20,300,35),(300,20,350,35),(350,20,400,35)],
            [(10,35,400,45),None,None,None,None,None],
            [(10,45,40,55),(40,45,70,55),(70,45,130,55),(130,45,300,55),(300,45,350,55),(350,45,400,55)],
            [(10,55,40,70),(40,55,70,70),(70,55,130,70),(130,55,300,70),(300,55,350,70),(350,55,400,70)],
        ],
    }
    tables, _ = _extract_from_native_candidates([candidate])
    table = next(item for item in tables if item.get("table_role") == "line_items")
    assert [row[0] for row in table["rows"]] == ["173", "174"]
    assert len([row for row in table["context_rows"] if row["type"] == "repeated_header"]) == 1
    assert any(row["type"] == "possible_section_heading" and "PART INFORMATION" in row["text"] for row in table["context_rows"])


