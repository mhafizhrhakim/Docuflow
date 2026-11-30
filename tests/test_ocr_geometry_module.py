from __future__ import annotations

from backend.engine import table_extractor
from backend.engine.table_extraction.ocr_geometry import build_ocr_geometry


def _helpers(**overrides):
    base = {
        "_MONEY_TOKEN_RE": __import__("re").compile(r"\$\s?\d+(?:\.\d+)?"),
        "_clean_cell": lambda value: str(value or "").strip(),
        "_is_header_like_run": lambda _run, ocr_page=False: False,
        "_is_item_identifier": lambda value: str(value).strip().rstrip(".)").isdigit(),
        "_is_numeric_token": lambda value: str(value).strip().replace(".", "", 1).isdigit(),
    }
    base.update(overrides)
    return base


def test_ocr_geometry_builder_exposes_complete_helper_registry():
    services = build_ocr_geometry(_helpers())
    assert set(services) == set(table_extractor._OCR_GEOMETRY_HELPER_NAMES)
    assert all(callable(value) for value in services.values())


def test_assign_run_to_column_uses_nearest_observed_start():
    services = build_ocr_geometry(_helpers())
    assert services["_assign_run_to_column"](
        {"x0": 78.0}, [50.0, 100.0, 180.0]
    ) == 1


def test_repeated_identifier_detection_uses_injected_text_classifiers():
    services = build_ocr_geometry(_helpers(
        _is_item_identifier=lambda value: str(value) in {"row-a", "row-b"}
    ))
    lines = [
        {"y": 100.0, "runs": [
            {"x0": 50.0, "text": "row-a"},
            {"x0": 120.0, "text": "Part"},
            {"x0": 400.0, "text": "10"},
        ]},
        {"y": 120.0, "runs": [
            {"x0": 50.0, "text": "row-b"},
            {"x0": 120.0, "text": "Part"},
            {"x0": 400.0, "text": "12"},
        ]},
    ]
    assert services["_is_repeated_identifier_data_line"](lines[0], lines, 595.0)


def test_facade_helper_wrapper_preserves_legacy_behavior():
    run = {"x0": 70.0}
    assert table_extractor._assign_run_to_column(run, [50.0, 100.0]) == 0


def test_geometry_service_keeps_facade_patch_points(monkeypatch):
    monkeypatch.setattr(table_extractor, "_estimate_ocr_column_x_slope", lambda *_args: 0.25)
    monkeypatch.setattr(table_extractor, "_shift_line_x", lambda line, shift: {**line, "shift": shift})
    helpers = table_extractor._geometry_extraction_helpers()
    assert helpers["_estimate_ocr_column_x_slope"] is table_extractor._estimate_ocr_column_x_slope
    assert helpers["_shift_line_x"] is table_extractor._shift_line_x
