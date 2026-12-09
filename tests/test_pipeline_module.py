from __future__ import annotations

import pytest

from backend.engine import table_extractor
from backend.engine.table_extraction import pipeline


def test_pipeline_dependency_registry_matches_legacy_facade_symbols():
    missing = [
        name for name in pipeline.PAGE_PIPELINE_HELPER_NAMES
        if not hasattr(table_extractor, name)
    ]
    assert missing == []
    assert len(pipeline.PAGE_PIPELINE_HELPER_NAMES) == len(
        set(pipeline.PAGE_PIPELINE_HELPER_NAMES)
    )


def test_legacy_entry_point_delegates_to_pipeline_with_same_helpers(monkeypatch):
    sentinel = {"status": "no_table_detected", "tables": []}
    captured = {}

    def fake_pipeline(page, *, timing_metrics=None, helpers):
        captured["page"] = page
        captured["timing_metrics"] = timing_metrics
        captured["helpers"] = helpers
        return sentinel

    monkeypatch.setattr(table_extractor, "run_page_extraction_pipeline", fake_pipeline)
    page = object()
    metrics = {}

    result = table_extractor.extract_tables_from_page(page, timing_metrics=metrics)

    assert result is sentinel
    assert captured["page"] is page
    assert captured["timing_metrics"] is metrics
    assert set(captured["helpers"]) == set(pipeline.PAGE_PIPELINE_HELPER_NAMES)
    assert all(
        captured["helpers"][name] is getattr(table_extractor, name)
        for name in pipeline.PAGE_PIPELINE_HELPER_NAMES
    )


def test_pipeline_rejects_incomplete_dependency_registry_before_processing():
    with pytest.raises(ValueError, match="Missing page extraction dependencies"):
        pipeline.run_page_extraction_pipeline(object(), helpers={})
