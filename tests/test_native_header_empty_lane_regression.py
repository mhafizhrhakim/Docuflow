"""Focused regression tests for native table header-lane preservation.

Run:
    python -m pytest -q /mnt/data/test_native_header_empty_lane_regression.py
"""
from __future__ import annotations

import importlib.util
import logging
import re
from pathlib import Path

import pytest

try:
    # In the DocuFlow repository, exercise the actual production module.
    from backend.engine.table_extraction.native_detector import build_native_detector
except ModuleNotFoundError:
    # Fallback for direct test execution when the repository package is not on
    # sys.path. Prefer the production path in the extracted repository; use the
    # adjacent V2 snapshot only for standalone validation outside the repository.
    REPO_MODULE_PATH = Path(__file__).resolve().parents[1] / "backend/engine/table_extraction/native_detector.py"
    MODULE_PATH = REPO_MODULE_PATH if REPO_MODULE_PATH.exists() else Path(__file__).with_name("native_detector_patched_v2.py")
    SPEC = importlib.util.spec_from_file_location("native_detector_v2_under_test", MODULE_PATH)
    assert SPEC and SPEC.loader
    MODULE = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(MODULE)
    build_native_detector = MODULE.build_native_detector


def _normalize(value):
    return str(value or "").strip()


def _clean_cell(value):
    return str(value or "").strip()


def _bbox_overlap_ratio(a, b):
    if not a or not b or len(a) != 4 or len(b) != 4:
        return 0.0
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = ix * iy
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    return intersection / max(1.0, min(area_a, area_b))


def _effective_column_count(candidate):
    rows = candidate.get("rows") or []
    cell_rows = candidate.get("cell_bboxes") or []
    count = int(candidate.get("column_count") or 0)
    count = max(count, max((len(row) for row in rows), default=0))
    count = max(count, max((len(row) for row in cell_rows), default=0))
    # Match the production helper's intended behavior for this fixture: discard
    # only trailing lanes that have neither text nor cell geometry anywhere.
    while count > 0:
        index = count - 1
        has_text = any(index < len(row) and _clean_cell(row[index]) for row in rows)
        has_geometry = any(
            index < len(row) and row[index] is not None
            for row in cell_rows
        )
        if has_text or has_geometry:
            break
        count -= 1
    return count


def _build_detector():
    helpers = {
        "_bbox_overlap_ratio": _bbox_overlap_ratio,
        "_clean_rows": lambda rows: rows,
        "logger": logging.getLogger("native_detector_regression"),
        "_candidate_header_records": lambda *_args, **_kwargs: [],
        "_is_probable_column_header_line": lambda *_args, **_kwargs: False,
        "_normalize_header_label": _normalize,
        "_is_numeric_token": lambda value: bool(re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", str(value or "").strip())),
        "_effective_candidate_column_count": _effective_column_count,
        "_find_header_index": lambda rows: 0 if rows else None,
        "_is_alternating_label_value_grid_candidate": lambda _candidate: False,
        "_looks_like_label_value_region": lambda _payload: False,
        "_looks_like_sparse_form_band": lambda *_args, **_kwargs: False,
        "_row_population_threshold": lambda _count: 2,
        "page_height_from_bbox": lambda bbox: float(bbox[3]) - float(bbox[1]),
        "_clean_cell": _clean_cell,
        "_cell_area": lambda bbox: max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1]),
        "_cluster_boundaries": lambda values: sorted(set(values)),
    }
    return build_native_detector(helpers)


def _make_five_column_candidate(*, missing_header_geometry=False, missing_qty_geometry=False):
    xs = [41.51, 86.85, 198.89, 388.91, 443.37, 547.74]
    ys = [114.67, 152.81, 190.71, 228.61, 266.51]
    rows = [
        ["No", "Part Nurber", "Descorption", "", "Arrourt"],
        ["1", "PUMP-AX17", "Hythauic purp", "2", "1250.00"],
        ["2", "SEAL-K0T9", "Seal kt", "5", "75.25"],
        ["3", "BRG-6204", "Bearing 6204", "3", "90.00"],
    ]
    cell_bboxes = []
    row_bboxes = []
    for row_index in range(4):
        row_bboxes.append((xs[0] - 1.2, ys[row_index], xs[-1] + 1.7, ys[row_index + 1]))
        cells = [
            (xs[col], ys[row_index], xs[col + 1], ys[row_index + 1])
            for col in range(5)
        ]
        cell_bboxes.append(cells)
    if missing_header_geometry:
        cell_bboxes[0][3] = None
    if missing_qty_geometry:
        for geometry_row in cell_bboxes:
            geometry_row[3] = None
    return {
        "bbox": (xs[0] - 1.2, ys[0], xs[-1] + 1.7, ys[-1]),
        "rows": rows,
        "row_bboxes": row_bboxes,
        "cell_bboxes": cell_bboxes,
        "strategy": "ocr_raster_grid",
        "column_count": 5,
    }


def test_blank_middle_header_preserves_physical_qty_lane_in_full_extraction():
    detector = _build_detector()
    candidate = _make_five_column_candidate()

    tables, _bottom = detector["_extract_from_native_candidates"]([candidate])

    assert len(tables) == 1
    table = tables[0]
    assert table["headers"] == ["No", "Part Nurber", "Descorption", "", "Arrourt"]
    assert table["column_count"] == 5
    assert table["rows"] == [
        ["1", "PUMP-AX17", "Hythauic purp", "2", "1250.00"],
        ["2", "SEAL-K0T9", "Seal kt", "5", "75.25"],
        ["3", "BRG-6204", "Bearing 6204", "3", "90.00"],
    ]
    assert [cell["column"] for cell in table["header_cells"]] == [0, 1, 2, 3, 4]
    assert table["header_cells"][3]["text"] == ""
    assert all(len(row) == 5 for row in table["cell_source_bboxes"])


def test_blank_raster_header_lane_keeps_source_index_when_header_cell_bbox_is_missing():
    detector = _build_detector()
    candidate = _make_five_column_candidate(missing_header_geometry=True)

    headers, source_indexes, data_start, header_rows, structured_cells = detector["_native_header_layout"](
        candidate, 0
    )

    assert headers == ["No", "Part Nurber", "Descorption", "", "Arrourt"]
    assert source_indexes == [0, 1, 2, 3, 4]
    assert data_start == 1
    assert header_rows[0][3] == ""
    # The raster detector declares the physical lane count. A missing header
    # bbox must not cause the lane to disappear or fabricate header geometry.
    qty_header_cell = next(cell for cell in structured_cells if cell["column"] == 3)
    assert qty_header_cell["text"] == ""
    assert qty_header_cell["source_bbox"] is None



def test_blank_raster_header_lane_keeps_declared_grid_slot_without_cell_geometry():
    detector = _build_detector()
    candidate = _make_five_column_candidate(missing_qty_geometry=True)

    headers, source_indexes, data_start, header_rows, structured_cells = detector["_native_header_layout"](
        candidate, 0
    )

    assert headers == ["No", "Part Nurber", "Descorption", "", "Arrourt"]
    assert source_indexes == [0, 1, 2, 3, 4]
    assert data_start == 1
    assert header_rows[0][3] == ""
    qty_header_cell = next(cell for cell in structured_cells if cell["column"] == 3)
    assert qty_header_cell["source_bbox"] is None

def test_multilevel_parent_child_header_does_not_duplicate_child_lane():
    detector = _build_detector()
    candidate = {
        "bbox": (0.0, 0.0, 160.0, 60.0),
        "strategy": "lines",
        "column_count": 4,
        "rows": [
            ["No", "Financials", "", "Description"],
            ["", "Budget", "Actual", ""],
            ["1", "100", "90", "Service"],
        ],
        "row_bboxes": [
            (0.0, 0.0, 160.0, 40.0),
            (0.0, 20.0, 160.0, 40.0),
            (0.0, 40.0, 160.0, 60.0),
        ],
        "cell_bboxes": [
            [(0.0, 0.0, 20.0, 40.0), (20.0, 0.0, 100.0, 20.0), None, (100.0, 0.0, 160.0, 40.0)],
            [None, (20.0, 20.0, 60.0, 40.0), (60.0, 20.0, 100.0, 40.0), None],
            [(0.0, 40.0, 20.0, 60.0), (20.0, 40.0, 60.0, 60.0), (60.0, 40.0, 100.0, 60.0), (100.0, 40.0, 160.0, 60.0)],
        ],
    }

    headers, source_indexes, data_start, header_rows, structured_cells = detector["_native_header_layout"](
        candidate, 0
    )

    assert headers == ["No", "Financials / Budget", "Financials / Actual", "Description"]
    assert source_indexes == [0, 1, 2, 3]
    assert data_start == 2
    assert header_rows == [
        ["No", "Financials", "Financials", "Description"],
        ["", "Budget", "Actual", ""],
    ]
    assert sum(cell["text"] == "Financials" for cell in structured_cells) == 1
    assert len(headers) == 4


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))


def test_native_candidates_do_not_promote_structural_blank_slots_to_columns():
    detector = _build_detector()
    candidate = {
        "bbox": (0.0, 0.0, 240.0, 60.0),
        "strategy": "lines",
        "column_count": 7,
        "rows": [
            ["L.no", "", "", "Qty", "", "UOM", "Description"],
            ["1", "", "", "2", "", "PCE", "Flame Detection Relay"],
        ],
        "row_bboxes": [(0.0, 0.0, 240.0, 30.0), (0.0, 30.0, 240.0, 60.0)],
        "cell_bboxes": [
            [
                (0.0, 0.0, 30.0, 30.0), None, None,
                (90.0, 0.0, 120.0, 30.0), None,
                (150.0, 0.0, 180.0, 30.0), (180.0, 0.0, 240.0, 30.0),
            ],
            [
                (0.0, 30.0, 30.0, 60.0), None, None,
                (90.0, 30.0, 120.0, 60.0), None,
                (150.0, 30.0, 180.0, 60.0), (180.0, 30.0, 240.0, 60.0),
            ],
        ],
    }

    headers, source_indexes, _data_start, _header_rows, _structured_cells = detector["_native_header_layout"](candidate, 0)

    # Native PyMuPDF lanes keep the pre-patch logical-column behavior. Empty
    # structural slots at indexes 1, 2, and 4 must not inflate the table.
    assert headers == ["L.no", "Qty", "UOM", "Description"]
    assert source_indexes == [0, 3, 5, 6]


def test_native_candidate_with_missing_header_geometry_keeps_original_filtering():
    detector = _build_detector()
    candidate = {
        "bbox": (0.0, 0.0, 120.0, 40.0),
        "strategy": "text",
        "column_count": 4,
        "rows": [["Item", "Qty", "", "Amount"], ["A", "2", "", "10.00"]],
        "row_bboxes": [(0.0, 0.0, 120.0, 20.0), (0.0, 20.0, 120.0, 40.0)],
        "cell_bboxes": [
            [(0.0, 0.0, 25.0, 20.0), None, None, (80.0, 0.0, 120.0, 20.0)],
            [(0.0, 20.0, 25.0, 40.0), (25.0, 20.0, 50.0, 40.0), None, (80.0, 20.0, 120.0, 40.0)],
        ],
    }

    headers, source_indexes, _data_start, _header_rows, _structured_cells = detector["_native_header_layout"](candidate, 0)
    assert headers == ["Item", "Amount"]
    assert source_indexes == [0, 3]
