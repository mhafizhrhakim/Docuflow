from __future__ import annotations

from types import SimpleNamespace

from backend.engine import table_extractor
from backend.engine.table_extraction import page_analysis


class FakePage:
    def __init__(self, words, *, width=600.0, height=800.0, ocr_word_count=0):
        self._words = words
        self.rect = SimpleNamespace(width=width, height=height)
        self.ocr_word_count = ocr_word_count

    def get_text(self, kind, sort=False):
        assert kind == "words"
        assert sort is True
        return list(self._words)


def test_visual_baselines_groups_words_and_splits_large_horizontal_gaps():
    page = FakePage([
        (20, 100, 45, 110, "Item"),
        (50, 100, 65, 110, "No"),
        (220, 100, 240, 110, "Amount"),
        (20, 130, 40, 140, "Bolt"),
    ])
    result = page_analysis.word_runs_on_visual_baselines(
        page, is_item_identifier_fn=lambda value: False,
        is_numeric_token_fn=lambda value: False, logger=table_extractor.logger,
    )
    assert len(result) == 2
    assert [run["text"] for run in result[0]["runs"]] == ["Item No", "Amount"]
    assert result[1]["runs"][0]["text"] == "Bolt"


def test_ocr_identifier_on_nearby_baseline_moves_to_spread_data_row():
    page = FakePage([
        (30, 100, 38, 110, "12"),
        (130, 94, 190, 104, "Valve"),
        (340, 94, 355, 104, "2"),
        (470, 94, 490, 104, "25.00"),
    ], width=600, ocr_word_count=4)
    result = page_analysis.word_runs_on_visual_baselines(
        page, is_item_identifier_fn=lambda value: value.isdigit(),
        is_numeric_token_fn=lambda value: value.replace(".", "", 1).isdigit(),
        logger=table_extractor.logger,
    )
    assert len(result) == 1
    assert "12" in result[0]["runs"][0]["text"]


def test_ocr_identifier_and_description_are_split_into_independent_runs():
    page = FakePage([
        (30, 100, 42, 110, "12"),
        (46, 100, 140, 110, "Valve Assembly"),
    ], width=600, ocr_word_count=2)
    result = page_analysis.word_runs_on_visual_baselines(
        page, is_item_identifier_fn=lambda value: value.isdigit(),
        is_numeric_token_fn=lambda value: value.isdigit(), logger=table_extractor.logger,
    )
    assert len(result) == 1
    assert [run["text"] for run in result[0]["runs"]] == ["12", "Valve Assembly"]


def test_footer_filter_removes_only_browser_about_blank_footer():
    lines = [
        {"y": 100, "runs": [{"text": "Description"}]},
        {"y": 700, "runs": [{"text": "about:blank"}]},
        {"y": 710, "runs": [{"text": "Page 2 of 3"}]},
    ]
    result = page_analysis.without_browser_print_footer_lines(
        lines, 800, clean_cell_fn=lambda value: str(value or "").strip(),
    )
    assert result == [lines[0], lines[2]]


def test_legacy_facade_wrappers_keep_existing_helper_overrides(monkeypatch):
    calls = []
    monkeypatch.setattr(
        page_analysis, "word_runs_on_visual_baselines",
        lambda page, **kwargs: calls.append((page, kwargs)) or [{"runs": []}],
    )
    marker = object()
    assert table_extractor._word_runs_on_visual_baselines(marker) == [{"runs": []}]
    assert calls and calls[0][0] is marker


def test_legacy_footer_filter_wrapper_remains_available():
    lines = [{"y": 700, "runs": [{"text": "about:blank"}]}]
    assert table_extractor._without_browser_print_footer_lines(lines, 800) == []
