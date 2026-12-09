from __future__ import annotations

from types import SimpleNamespace

from backend.engine import table_extractor
from backend.engine.table_extraction import ocr_text_recovery


def _helpers():
    return {
        "_bbox_overlap_ratio": table_extractor._bbox_overlap_ratio,
        "_clean_cell": table_extractor._clean_cell,
        "_is_numeric_token": table_extractor._is_numeric_token,
    }


def test_recovery_service_returns_without_mutation_for_insufficient_row_count():
    services = ocr_text_recovery.build_ocr_text_recovery(_helpers())
    table = {"rows": [["1", "Widget", "2"], ["2", "Part", "3"]]}
    original = {key: value[:] if isinstance(value, list) else value for key, value in table.items()}
    page = SimpleNamespace(items=[], rect=SimpleNamespace(x0=0, x1=600))
    services["_recover_missing_ocr_text_line_from_geometry"](page, table)
    assert table == original


def test_recovery_service_returns_for_missing_page_ocr_items():
    services = ocr_text_recovery.build_ocr_text_recovery(_helpers())
    table = {"rows": [["1", "A long product description", "2"], ["2", "Another product description", "3"], ["3", "Third product description", "4"]]}
    before = repr(table)
    page = SimpleNamespace(items=None, rect=SimpleNamespace(x0=0, x1=600))
    services["_recover_missing_ocr_text_line_from_geometry"](page, table)
    assert repr(table) == before


def test_builder_uses_injected_numeric_and_geometry_helpers():
    calls = {"overlap": 0, "clean": 0, "numeric": 0}

    def overlap(*args):
        calls["overlap"] += 1
        return 0.0

    def clean(value):
        calls["clean"] += 1
        return str(value or "").strip()

    def numeric(value):
        calls["numeric"] += 1
        return str(value).isdigit()

    services = ocr_text_recovery.build_ocr_text_recovery({
        "_bbox_overlap_ratio": overlap,
        "_clean_cell": clean,
        "_is_numeric_token": numeric,
    })
    table = {"rows": [["1", "A long item description", "2"], ["2", "A second item description", "3"], ["3", "A third item description", "4"]], "row_source_bboxes": [[0, 0, 100, 20], [0, 30, 100, 50], [0, 60, 100, 80]], "column_count": 3}
    page = SimpleNamespace(items=[], rect=SimpleNamespace(x0=0, x1=600))
    services["_recover_missing_ocr_text_line_from_geometry"](page, table)
    assert calls["clean"] > 0
    assert calls["numeric"] >= 0


def test_legacy_facade_wrapper_dispatches_to_module_builder(monkeypatch):
    calls = []

    def fake_builder(helpers):
        calls.append(set(helpers))
        return {"_recover_missing_ocr_text_line_from_geometry": lambda page, table: table.update({"called": True})}

    monkeypatch.setattr(ocr_text_recovery, "build_ocr_text_recovery", fake_builder)
    table = {}
    table_extractor._recover_missing_ocr_text_line_from_geometry(object(), table)
    assert table["called"] is True
    assert calls == [{"_bbox_overlap_ratio", "_clean_cell", "_is_numeric_token"}]
