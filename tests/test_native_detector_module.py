from __future__ import annotations

from types import SimpleNamespace

from backend.engine.table_extraction.native_detector import build_native_detector


def test_native_candidate_detector_preserves_rows_and_cell_geometry() -> None:
    class FakeFoundTable:
        bbox = (10.0, 20.0, 210.0, 100.0)
        col_count = 2
        rows = [
            SimpleNamespace(bbox=(10.0, 20.0, 210.0, 50.0), cells=[(10, 20, 80, 50), (80, 20, 210, 50)]),
            SimpleNamespace(bbox=(10.0, 50.0, 210.0, 100.0), cells=[(10, 50, 80, 100), (80, 50, 210, 100)]),
        ]

        def extract(self):
            return [["No", "Description"], ["1", "Valve"]]

    class FakePage:
        rect = SimpleNamespace(width=300.0, height=400.0)

        def find_tables(self, *, strategy):
            return SimpleNamespace(tables=[FakeFoundTable()])

    helpers = {
        "_bbox_overlap_ratio": lambda left, right: 0.0,
        "_clean_rows": lambda rows: [[str(cell).strip() for cell in row] for row in rows],
        "logger": SimpleNamespace(exception=lambda *args, **kwargs: None, debug=lambda *args, **kwargs: None),
        "_candidate_header_records": lambda *args, **kwargs: [],
        "_is_probable_column_header_line": lambda *args, **kwargs: False,
        "_normalize_header_label": lambda value: str(value or "").strip(),
        "_is_numeric_token": lambda value: str(value).isdigit(),
        "_effective_candidate_column_count": lambda *args, **kwargs: 2,
        "_find_header_index": lambda rows: 0,
        "_is_alternating_label_value_grid_candidate": lambda *args, **kwargs: False,
        "_looks_like_label_value_region": lambda *args, **kwargs: False,
        "_looks_like_sparse_form_band": lambda *args, **kwargs: False,
        "_row_population_threshold": lambda count: 2,
        "page_height_from_bbox": lambda bbox: float(bbox[3] - bbox[1]),
        "_clean_cell": lambda value: str(value or "").strip(),
        "_cell_area": lambda bbox: max(0, bbox[2] - bbox[0]) * max(0, bbox[3] - bbox[1]),
        "_cluster_boundaries": lambda values: sorted(set(values)),
    }

    detector = build_native_detector(helpers)
    attempted: list[str] = []
    failed: list[str] = []
    candidates = detector["_native_table_candidates"](
        FakePage(), attempted, failed, strategies=("lines",),
    )

    assert attempted == ["lines"]
    assert failed == []
    assert len(candidates) == 1
    assert candidates[0]["rows"] == [["No", "Description"], ["1", "Valve"]]
    assert candidates[0]["row_bboxes"][0] == (10.0, 20.0, 210.0, 50.0)
    assert candidates[0]["cell_bboxes"][1][1] == (80.0, 50.0, 210.0, 100.0)


def test_native_detector_requires_explicit_dependencies() -> None:
    try:
        build_native_detector({})
    except ValueError as exc:
        assert "Missing native detector dependencies" in str(exc)
    else:
        raise AssertionError("Expected missing dependency validation")
