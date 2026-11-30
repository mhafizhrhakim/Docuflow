"""Regressions for geometry-based quantity and unit column assignment."""
from pathlib import Path
import importlib.util

import re

import pymupdf
import pytest

from backend.engine.ocr_adapter import run_ocr_for_page
from backend.engine.table_extractor import (
    _assign_run_to_geometry_column,
    _column_boundaries_from_header,
    _split_run_at_column_boundaries,
    extract_tables_from_page,
)


RAPIDOCR_RUNTIME_AVAILABLE = bool(
    importlib.util.find_spec("rapidocr") and importlib.util.find_spec("onnxruntime")
)


def test_tight_adjacent_word_boxes_follow_header_derived_boundary() -> None:
    header_runs = [
        {"x0": 363.03, "x1": 382.53},
        {"x0": 391.76, "x1": 411.26},
    ]
    boundaries = _column_boundaries_from_header(header_runs)
    # The quantity starts closer to the UNIT header's left edge, but its bbox
    # remains inside the Q'TY lane. Start-only assignment put it in UNIT.
    for value, unit in [("6", "PCS"), ("1", "LGH"), ("1,250.5", "PACK")]:
        words = [
            {"text": value, "x0": 377.65, "x1": 382.53, "y0": 100.0, "y1": 110.0},
            {"text": unit, "x0": 394.19, "x1": 408.82, "y0": 100.0, "y1": 110.0},
        ]
        run = {
            "text": f"{value} {unit}", "x0": words[0]["x0"],
            "x1": words[-1]["x1"], "y0": 100.0, "y1": 110.0,
            "words": words,
        }
        pieces = _split_run_at_column_boundaries(run, boundaries)
        if len(pieces) == 1:
            piece, _ = pieces[0]
            assert _assign_run_to_geometry_column(piece, [363.03, 391.76], boundaries) == 0
        else:
            assert [(piece["text"], column) for piece, column in pieces] == [
                (value, 0), (unit, 1),
            ]


