from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from backend.engine import table_extractor
from backend.engine.table_extraction import ocr_raster_detector


def test_cluster_pixel_positions_groups_nearby_edges_and_keeps_separate_lanes() -> None:
    assert ocr_raster_detector._cluster_pixel_positions([21, 20, 3, 4, 22, 80], 2) == [3.5, 21.0, 80.0]


def test_extract_ocr_raster_grid_tables_uses_injected_stage_dependencies() -> None:
    page = SimpleNamespace(ocr_word_count=7)
    samples = np.zeros((20, 30), dtype=np.uint8)
    calls: list[str] = []

    def scan(_page):
        calls.append("scan")
        return samples, 1.0, 1.0

    def detect(image):
        calls.append("detect")
        assert image is samples
        return ([(0, 0, 20, 10)], np.zeros((20, 30)), np.zeros((20, 30)))

    def words(_page, region, _horizontal, _vertical, sx, sy):
        calls.append("words")
        assert region == (0, 0, 20, 10)
        assert (sx, sy) == (1.0, 1.0)
        return {"rows": [["Item", "10"]], "source_bbox": [0, 0, 20, 10]}

    def clean(value):
        return str(value or "").strip()

    def extract(candidates):
        calls.append("native_extract")
        assert candidates[0]["rows"] == [["Item", "10"]]
        return ([{"headers": ["Description", "Amount"], "rows": candidates[0]["rows"]}], 10.0)

    result = ocr_raster_detector._extract_ocr_raster_grid_tables(
        page,
        scan_source_raster_fn=scan,
        detect_raster_grid_regions_fn=detect,
        words_in_raster_grid_cells_fn=words,
        clean_cell_fn=clean,
        extract_from_native_candidates_fn=extract,
    )

    assert calls == ["scan", "detect", "words", "native_extract"]
    assert result[0]["table_index"] == 1
    assert result[0]["detection_strategy"] == "ocr_raster_grid"
    assert result[0]["source_grid_evidence"] == "raster_lines_and_ocr_cells"


def test_extract_ocr_raster_grid_tables_returns_empty_without_ocr_words() -> None:
    page = SimpleNamespace(ocr_word_count=0)
    assert ocr_raster_detector._extract_ocr_raster_grid_tables(page) == []


def test_merge_ocr_raster_tables_replaces_only_overlapping_interpretation() -> None:
    current = [
        {"table_index": 1, "source_bbox": [0, 0, 100, 100], "rows": [["old"]]},
        {"table_index": 2, "source_bbox": [300, 0, 400, 100], "rows": [["independent"]]},
    ]
    raster = [
        {"source_bbox": [5, 5, 95, 95], "rows": [["raster"]], "detection_strategy": "ocr_raster_grid"}
    ]

    result = ocr_raster_detector._merge_ocr_raster_grid_tables(current, raster)

    assert [table["rows"] for table in result] == [[["independent"]], [["raster"]]]
    assert [table["table_index"] for table in result] == [1, 2]


def test_legacy_facade_keeps_raster_helper_names_available() -> None:
    for name in (
        "_cluster_pixel_positions",
        "_scan_source_raster",
        "_detect_raster_grid_regions",
        "_words_in_raster_grid_cells",
        "_extract_ocr_raster_grid_tables",
        "_merge_ocr_raster_grid_tables",
    ):
        assert callable(getattr(table_extractor, name))


def test_legacy_extractor_wrapper_uses_current_monkeypatched_raster_helpers(monkeypatch) -> None:
    page = SimpleNamespace(ocr_word_count=3)
    calls: list[str] = []
    monkeypatch.setattr(
        table_extractor,
        "_scan_source_raster",
        lambda _page: calls.append("patched_scan") or None,
    )

    assert table_extractor._extract_ocr_raster_grid_tables(page) == []
    assert calls == ["patched_scan"]


def test_ocr_baseline_partition_score_prefers_distinct_rows_over_a_single_wide_band():
    words = []
    for y, left_text, right_text in (
        (10, "A1", "value one"),
        (30, "A2", "value two"),
        (50, "A3", "value three"),
    ):
        words.extend([
            (5, y - 3, 18, y + 3, left_text, 0, 0, 0),
            (60, y - 3, 88, y + 3, right_text, 0, 0, 1),
        ])
    page_rect = SimpleNamespace(x0=0.0, y0=0.0)
    region = (0, 0, 100, 100)
    columns = [0.0, 50.0, 100.0]

    collapsed_score = ocr_raster_detector._score_row_partition_from_ocr_baselines(
        words, page_rect, region, columns, [0.0, 5.0, 95.0, 100.0], 1.0, 1.0,
    )
    aligned_score = ocr_raster_detector._score_row_partition_from_ocr_baselines(
        words, page_rect, region, columns, [0.0, 20.0, 40.0, 100.0], 1.0, 1.0,
    )

    assert aligned_score > collapsed_score + 0.4
    assert aligned_score == 1.0


def test_merge_ocr_raster_tables_does_not_replace_stronger_multirow_candidate():
    current_rows = [[f"r{row}-c{col}" for col in range(7)] for row in range(10)]
    current = [{
        "table_index": 1,
        "source_bbox": [0, 0, 100, 100],
        "headers": [f"H{col}" for col in range(7)],
        "header_detected": True,
        "rows": current_rows,
        "row_count": len(current_rows),
        "column_count": 7,
        "row_recovery_strategy": "ocr_repeated_identifier_lanes",
    }]
    raster = [{
        "source_bbox": [2, 2, 98, 98],
        "headers": ["A", "B", "C", "D", "E"],
        "header_detected": True,
        "rows": [["one", "two", "three", "four", "five"]],
        "row_count": 1,
        "column_count": 5,
        "detection_strategy": "ocr_raster_grid",
        "source_grid_evidence": "raster_lines_and_ocr_cells",
    }]

    result = ocr_raster_detector._merge_ocr_raster_grid_tables(current, raster)

    assert len(result) == 1
    assert result[0]["row_count"] == 10
    assert result[0]["column_count"] == 7
    assert result[0].get("detection_strategy") != "ocr_raster_grid"


def test_merge_ocr_raster_tables_replaces_weak_candidate_with_stronger_grid():
    current = [{
        "table_index": 1,
        "source_bbox": [0, 0, 100, 100],
        "headers": [],
        "rows": [["one long joined cell", "another joined cell"]],
        "row_count": 1,
        "column_count": 2,
    }]
    raster_rows = [[f"r{row}-c{col}" for col in range(6)] for row in range(8)]
    raster = [{
        "source_bbox": [2, 2, 98, 98],
        "headers": [f"H{col}" for col in range(6)],
        "header_detected": True,
        "rows": raster_rows,
        "row_count": 8,
        "column_count": 6,
        "detection_strategy": "ocr_raster_grid",
        "source_grid_evidence": "raster_lines_and_ocr_cells",
    }]

    result = ocr_raster_detector._merge_ocr_raster_grid_tables(current, raster)

    assert len(result) == 1
    assert result[0]["row_count"] == 8
    assert result[0]["column_count"] == 6
    assert result[0]["detection_strategy"] == "ocr_raster_grid"


def test_ocr_gap_column_inference_recovers_repeated_missing_lanes():
    words = []
    for row, y in enumerate((10, 30, 50)):
        for col, x in enumerate((5, 35, 65)):
            words.append((x, y - 3, x + 12, y + 3, f"r{row}c{col}", 0, row, col))
    page_rect = SimpleNamespace(x0=0.0, y0=0.0)

    inferred = ocr_raster_detector._infer_column_edges_from_ocr_gaps(
        words, page_rect, (0, 0, 100, 100), [0.0, 50.0, 99.0], 1.0, 1.0,
    )

    assert inferred is not None
    assert len(inferred) - 1 == 3
    assert 24.0 <= inferred[1] <= 28.0
    # v2.14: the printed rule at x=50 already separates the second and third
    # groups; whitespace adds the missing lane but never moves a printed rule.
    assert inferred[2] == 50.0


def test_ocr_gap_inference_never_replaces_printed_column_rules():
    # Wide whitespace after short descriptions runs across a printed rule at
    # x=60; it must not invent a lane inside the description column nor move
    # the printed rules.
    words = []
    for row, y in enumerate((10, 30, 50, 70)):
        words.append((2, y - 3, 8, y + 3, str(row + 1), 0, row, 0))
        words.append((12, y - 3, 30, y + 3, f"item{row}", 0, row, 1))
        words.append((66, y - 3, 72, y + 3, "PKT", 0, row, 2))
        words.append((82, y - 3, 90, y + 3, "1.00", 0, row, 3))
    page_rect = SimpleNamespace(x0=0.0, y0=0.0)
    printed = [0.0, 10.0, 60.0, 78.0, 99.0]

    inferred = ocr_raster_detector._infer_column_edges_from_ocr_gaps(
        words, page_rect, (0, 0, 100, 100), printed, 1.0, 1.0,
    )

    assert inferred is None or inferred == printed


def test_ocr_gap_column_inference_does_not_trust_a_single_baseline():
    words = [
        (5, 7, 17, 13, "left", 0, 0, 0),
        (35, 7, 47, 13, "middle", 0, 0, 1),
        (65, 7, 77, 13, "right", 0, 0, 2),
    ]
    page_rect = SimpleNamespace(x0=0.0, y0=0.0)

    inferred = ocr_raster_detector._infer_column_edges_from_ocr_gaps(
        words, page_rect, (0, 0, 100, 100), [0.0, 50.0, 99.0], 1.0, 1.0,
    )

    assert inferred is None
