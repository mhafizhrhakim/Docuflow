"""Regression tests for geometry-guided recovery of blank OCR table headers."""
from __future__ import annotations

from types import SimpleNamespace

from backend.engine.table_extraction.ocr_text_recovery import build_ocr_text_recovery


def _bbox_overlap_ratio(a, b):
    ax0, ay0, ax1, ay1 = map(float, a)
    bx0, by0, bx1, by1 = map(float, b)
    intersection = max(0.0, min(ax1, bx1) - max(ax0, bx0)) * max(
        0.0, min(ay1, by1) - max(ay0, by0)
    )
    area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
    area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    return intersection / max(1.0, min(area_a, area_b))


def _build_recovery(reader, header_reader=None):
    helpers = {
        "_bbox_overlap_ratio": _bbox_overlap_ratio,
        "_clean_cell": lambda value: " ".join(str(value or "").split()),
        "_is_numeric_token": lambda value: str(value).replace(".", "", 1).isdigit(),
        "recognize_ocr_text_line_crop": reader,
    }
    if header_reader is not None:
        helpers["recognize_ocr_header_crop"] = header_reader
    return build_ocr_text_recovery(helpers)


def _make_case(*, header_height=38.0, multiline=False, missing_bbox=False, body_geometry=False):
    headers = ["No", "Part Number", "Description", "", "Amount"]
    source_boxes = [
        [10.0, 20.0, 55.0, 58.0],
        [55.0, 20.0, 170.0, 58.0],
        [170.0, 20.0, 330.0, 58.0],
        [330.0, 20.0, 390.0, 20.0 + header_height],
        [390.0, 20.0, 510.0, 58.0],
    ]
    header_cells = [
        {
            "row": 0,
            "column": index,
            "text": label,
            "rowspan": 1,
            "colspan": 1,
            "source_bbox": None if (missing_bbox and index == 3) else box,
        }
        for index, (label, box) in enumerate(zip(headers, source_boxes))
    ]
    rows = [
        ["1", "PUMP-AX17", "Hydraulic pump", "2", "1250.00"],
        ["2", "SEAL-KIT9", "Seal kit", "5", "75.25"],
        ["3", "BRG-6204", "Bearing 6204", "3", "90.00"],
    ]
    header_rows = [headers.copy()]
    if multiline:
        header_rows = [headers.copy(), ["", "", "", "", ""]]
    table = {
        "table_role": "line_items",
        "layout_type": "item_table",
        "detection_strategy": "ocr_raster_grid",
        "column_count": 5,
        "headers": headers.copy(),
        "header_rows": header_rows,
        "header_cells": header_cells,
        "header_source_bbox": [10.0, 20.0, 510.0, 58.0],
        "header_source_bboxes": [[10.0, 20.0, 510.0, 58.0]],
        "rows": [row.copy() for row in rows],
        "row_count": len(rows),
    }
    if body_geometry:
        table["cell_source_bboxes"] = [
            [
                [10.0, 60.0 + index * 25.0, 55.0, 80.0 + index * 25.0],
                [55.0, 60.0 + index * 25.0, 170.0, 80.0 + index * 25.0],
                [170.0, 60.0 + index * 25.0, 330.0, 80.0 + index * 25.0],
                [330.0, 60.0 + index * 25.0, 390.0, 80.0 + index * 25.0],
                [390.0, 60.0 + index * 25.0, 510.0, 80.0 + index * 25.0],
            ]
            for index in range(len(rows))
        ]
    page = SimpleNamespace(
        rect=SimpleNamespace(x0=0.0, y0=0.0, x1=595.0, y1=842.0),
        ocr_word_count=18,
        items=[],
    )
    return page, table, rows


def test_blank_header_is_recovered_from_its_physical_cell_crop():
    captured = []

    def read_crop(_page, bbox):
        captured.append(bbox)
        return {"text": "Qty", "confidence": 0.97}

    recovery = _build_recovery(read_crop)
    page, table, original_rows = _make_case(header_height=38.0)

    # Exercise the same entry point that the existing table-extraction pipeline
    # already invokes for OCR pages. Header recovery runs before body-line gates.
    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"] == ["No", "Part Number", "Description", "Qty", "Amount"]
    assert table["header_rows"][0][3] == "Qty"
    header_cell = next(cell for cell in table["header_cells"] if cell["column"] == 3)
    assert header_cell["text"] == "Qty"
    assert table["rows"] == original_rows
    assert captured and len(captured) == 1
    crop = captured[0]
    assert 330.0 < crop[0] < crop[2] < 390.0
    assert 20.0 < crop[1] < crop[3] < 58.0
    assert crop[3] - crop[1] <= 34.0
    assert table["header_review_flags"][3] is True
    assert table["review_required"] is True
    assert table["validation_status"] == "needs_review"
    issue = next(item for item in table["review_issues"] if item["code"] == "ocr_header_recovered")
    assert issue["column_index"] == 3
    assert issue["recovered_value"] == "Qty"
    assert issue["confidence"] == 0.97


def test_low_confidence_header_crop_keeps_header_blank_and_flags_review():
    recovery = _build_recovery(lambda *_args: {"text": "Oty", "confidence": 0.61})
    page, table, original_rows = _make_case()

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == ""
    assert table["header_rows"][0][3] == ""
    assert table["rows"] == original_rows
    assert table["header_review_flags"][3] is True
    issue = next(
        item for item in table["review_issues"]
        if item["code"] == "possible_missing_ocr_header"
    )
    assert issue["recovered_candidate"] == "Oty"
    assert issue["confidence"] == 0.61
    assert table["review_required"] is True


def test_header_without_per_cell_geometry_is_not_guessed_or_ocr_retried():
    calls = []
    recovery = _build_recovery(lambda *_args: calls.append(_args))
    page, table, _rows = _make_case(missing_bbox=True)

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == ""
    assert calls == []
    assert "review_issues" not in table


def test_missing_header_cell_bbox_uses_stable_raster_body_lane_and_header_band():
    captured = []

    def read_crop(_page, bbox):
        captured.append(bbox)
        return {"text": "Qty", "confidence": 0.96}

    recovery = _build_recovery(read_crop)
    page, table, _rows = _make_case(missing_bbox=True, body_geometry=True)

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == "Qty"
    assert len(captured) == 1
    crop = captured[0]
    assert 330.0 < crop[0] < crop[2] < 390.0
    assert 20.0 < crop[1] < crop[3] < 58.0
    issue = next(item for item in table["review_issues"] if item["code"] == "ocr_header_recovered")
    assert issue["geometry_source"] == "body_column_cells_plus_header_band"
    assert issue["source_bbox"] is None
    assert issue["geometry_bbox"] == [330.0, 20.0, 390.0, 58.0]


def test_unstable_body_lane_geometry_does_not_trigger_a_header_crop():
    calls = []
    recovery = _build_recovery(lambda *_args: calls.append(_args))
    page, table, _rows = _make_case(missing_bbox=True, body_geometry=True)
    table["cell_source_bboxes"][2][3] = [350.0, 110.0, 410.0, 130.0]

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == ""
    assert calls == []
    assert "review_issues" not in table


def test_multilevel_header_placeholders_are_not_rewritten():
    calls = []
    recovery = _build_recovery(lambda *_args: calls.append(_args))
    page, table, _rows = _make_case(multiline=True)

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == ""
    assert calls == []
    assert "review_issues" not in table


def test_non_ocr_page_does_not_trigger_header_crop_recovery():
    calls = []
    recovery = _build_recovery(lambda *_args: calls.append(_args))
    page, table, _rows = _make_case()
    page.ocr_word_count = 0

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == ""
    assert calls == []
    assert "review_issues" not in table


def test_sparse_data_column_is_not_used_as_evidence_for_a_missing_header():
    calls = []
    recovery = _build_recovery(lambda *_args: calls.append(_args))
    page, table, _rows = _make_case()
    table["rows"][1][3] = ""
    table["rows"][2][3] = ""

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == ""
    assert calls == []
    assert "review_issues" not in table


def test_low_confidence_crop_is_not_retried_on_a_second_validation_pass():
    calls = []

    def read_crop(_page, bbox):
        calls.append(bbox)
        return {"text": "Oty", "confidence": 0.61}

    recovery = _build_recovery(read_crop)
    page, table, _rows = _make_case()

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)
    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert len(calls) == 1
    assert table["headers"][3] == ""
    assert sum(issue["code"] == "possible_missing_ocr_header" for issue in table["review_issues"]) == 1


def test_missing_header_cell_record_is_recovered_from_raster_body_lanes():
    captured = []

    def read_crop(_page, bbox):
        captured.append(bbox)
        return {"text": "Qty", "confidence": 0.96}

    recovery = _build_recovery(lambda *_args: None, header_reader=read_crop)
    page, table, _rows = _make_case(missing_bbox=True, body_geometry=True)
    table["header_cells"] = [
        cell for cell in table["header_cells"] if cell["column"] != 3
    ]

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == "Qty"
    assert len(captured) == 1
    recovered_cell = next(cell for cell in table["header_cells"] if cell["column"] == 3)
    assert recovered_cell["text"] == "Qty"
    assert recovered_cell["source_bbox"] is None
    assert recovered_cell["geometry_source"] == "body_column_cells_plus_header_band"
    diagnostic = next(item for item in table["header_ocr_diagnostics"] if item["column_index"] == 3)
    assert diagnostic["status"] == "recovered"


def test_header_variant_consensus_accepts_agreement_below_single_read_threshold():
    reading = {
        "text": "Qty",
        "confidence": 0.86,
        "variant_readings": [
            {"variant": "grayscale", "text": "Qty", "confidence": 0.86},
            {"variant": "clahe_sharpened", "text": "QTY", "confidence": 0.83},
            {"variant": "rule_removed_otsu", "text": "Oty", "confidence": 0.73},
        ],
    }
    recovery = _build_recovery(
        lambda *_args: None,
        header_reader=lambda *_args: reading,
    )
    page, table, _rows = _make_case()

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == "Qty"
    issue = next(item for item in table["review_issues"] if item["code"] == "ocr_header_recovered")
    assert issue["agreement_count"] == 2
    assert table["header_ocr_data"][3]["variant_readings"] == reading["variant_readings"]


def test_disagreeing_header_variants_do_not_force_a_label():
    reading = {
        "text": "Oty",
        "confidence": 0.84,
        "variant_readings": [
            {"variant": "grayscale", "text": "Oty", "confidence": 0.84},
            {"variant": "clahe_sharpened", "text": "Qly", "confidence": 0.81},
            {"variant": "rule_removed_otsu", "text": "Qty", "confidence": 0.76},
        ],
    }
    recovery = _build_recovery(
        lambda *_args: None,
        header_reader=lambda *_args: reading,
    )
    page, table, _rows = _make_case()

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == ""
    issue = next(item for item in table["review_issues"] if item["code"] == "possible_missing_ocr_header")
    assert issue["agreement_count"] == 1
    diagnostic = next(item for item in table["header_ocr_diagnostics"] if item["column_index"] == 3)
    assert diagnostic["status"] == "ocr_not_confident_or_no_text"


def test_missing_header_cells_collection_can_be_rebuilt_after_raster_recovery():
    recovery = _build_recovery(
        lambda *_args: None,
        header_reader=lambda *_args: {"text": "Qty", "confidence": 0.97},
    )
    page, table, _rows = _make_case(missing_bbox=True, body_geometry=True)
    del table["header_cells"]

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == "Qty"
    assert table["header_cells"] == [{
        "row": 0,
        "column": 3,
        "text": "Qty",
        "rowspan": 1,
        "colspan": 1,
        "source_bbox": None,
        "geometry_bbox": [330.0, 20.0, 390.0, 58.0],
        "geometry_source": "body_column_cells_plus_header_band",
    }]


def test_body_lane_fallback_remains_disabled_for_native_line_candidates():
    calls = []
    recovery = _build_recovery(lambda *_args: calls.append(_args))
    page, table, _rows = _make_case(missing_bbox=True, body_geometry=True)
    table["detection_strategy"] = "lines"

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][3] == ""
    assert calls == []
    diagnostic = next(item for item in table["header_ocr_diagnostics"] if item["column_index"] == 3)
    assert diagnostic["status"] == "skipped_no_usable_geometry"


def test_low_confidence_populated_header_can_be_corrected_by_strong_crop_consensus():
    reading = {
        "text": "Part Number",
        "confidence": 0.91,
        "variant_readings": [
            {"variant": "grayscale", "text": "Part Number", "confidence": 0.91},
            {"variant": "clahe_sharpened", "text": "PART NUMBER", "confidence": 0.90},
            {"variant": "rule_removed_otsu", "text": "Part Number", "confidence": 0.88},
            {"variant": "rule_removed_adaptive", "text": "Part Nurber", "confidence": 0.79},
        ],
    }
    calls = []

    def read_header(_page, bbox):
        calls.append(bbox)
        return reading

    recovery = _build_recovery(lambda *_args: None, header_reader=read_header)
    page, table, _rows = _make_case()
    table["headers"][1] = "Part Nurber"
    table["header_rows"][0][1] = "Part Nurber"
    next(cell for cell in table["header_cells"] if cell["column"] == 1)["text"] = "Part Nurber"
    table["headers"][3] = "Qty"
    table["header_rows"][0][3] = "Qty"
    table["header_cells"] = [
        cell for cell in table["header_cells"] if cell["column"] != 3
    ] + [{
        "row": 0, "column": 3, "text": "Qty", "rowspan": 1,
        "colspan": 1, "source_bbox": [330.0, 20.0, 390.0, 58.0],
    }]
    page.items = [
        {"text": "Part", "x0": 62.0, "y0": 29.0, "x1": 83.0, "y1": 42.0, "confidence": 0.70},
        {"text": "Nurber", "x0": 86.0, "y0": 29.0, "x1": 131.0, "y1": 42.0, "confidence": 0.72},
        {"text": "Qty", "x0": 340.0, "y0": 29.0, "x1": 360.0, "y1": 42.0, "confidence": 0.98},
    ]

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][1] == "Part Number"
    assert table["header_rows"][0][1] == "Part Number"
    assert len(calls) == 1
    issue = next(item for item in table["review_issues"] if item["code"] == "ocr_header_corrected_from_crop")
    assert issue["raw_ocr_value"] == "Part Nurber"
    assert issue["recovered_value"] == "Part Number"
    assert issue["source_confidence"] == 0.71
    diagnostic = next(item for item in table["header_ocr_diagnostics"] if item["column_index"] == 1)
    assert diagnostic["status"] == "corrected_low_confidence_header"


def test_populated_header_with_sufficient_source_confidence_is_not_recropped():
    calls = []
    recovery = _build_recovery(
        lambda *_args: None,
        header_reader=lambda *_args: calls.append(_args),
    )
    page, table, _rows = _make_case()
    table["headers"][3] = "Qty"
    table["header_rows"][0][3] = "Qty"
    page.items = [
        {"text": "Part", "x0": 62.0, "y0": 29.0, "x1": 83.0, "y1": 42.0, "confidence": 0.98},
        {"text": "Nurber", "x0": 86.0, "y0": 29.0, "x1": 131.0, "y1": 42.0, "confidence": 0.97},
    ]

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert calls == []
    diagnostic = next(item for item in table["header_ocr_diagnostics"] if item["column_index"] == 1)
    assert diagnostic["status"] == "skipped_source_confidence_sufficient"


def test_weak_crop_does_not_overwrite_a_low_confidence_existing_header():
    reading = {
        "text": "Oty",
        "confidence": 0.84,
        "variant_readings": [
            {"variant": "grayscale", "text": "Oty", "confidence": 0.84},
            {"variant": "clahe_sharpened", "text": "Qly", "confidence": 0.81},
            {"variant": "rule_removed_otsu", "text": "Qty", "confidence": 0.76},
        ],
    }
    recovery = _build_recovery(
        lambda *_args: None,
        header_reader=lambda *_args: reading,
    )
    page, table, _rows = _make_case()
    table["headers"][1] = "Part Nurber"
    table["header_rows"][0][1] = "Part Nurber"
    next(cell for cell in table["header_cells"] if cell["column"] == 1)["text"] = "Part Nurber"
    page.items = [
        {"text": "Part", "x0": 62.0, "y0": 29.0, "x1": 83.0, "y1": 42.0, "confidence": 0.70},
        {"text": "Nurber", "x0": 86.0, "y0": 29.0, "x1": 131.0, "y1": 42.0, "confidence": 0.72},
    ]

    recovery["_recover_missing_ocr_text_line_from_geometry"](page, table)

    assert table["headers"][1] == "Part Nurber"
    issue = next(item for item in table["review_issues"] if item["code"] == "possible_low_confidence_ocr_header")
    assert issue["raw_ocr_value"] == "Part Nurber"
    diagnostic = next(item for item in table["header_ocr_diagnostics"] if item["column_index"] == 1)
    assert diagnostic["status"] == "retained_low_confidence_header"
