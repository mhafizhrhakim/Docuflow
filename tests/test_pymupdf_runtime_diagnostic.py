from __future__ import annotations

import pytest

from scripts.diagnose_pymupdf_runtime import parse_page_selection


def test_parse_page_selection_all() -> None:
    assert parse_page_selection("all", 4) == [1, 2, 3, 4]


def test_parse_page_selection_ranges_and_duplicates() -> None:
    assert parse_page_selection("1,3-4,3", 5) == [1, 3, 4]


def test_parse_page_selection_rejects_out_of_range() -> None:
    with pytest.raises(ValueError, match="outside the document range"):
        parse_page_selection("1,6", 5)


def test_parse_page_selection_rejects_descending_range() -> None:
    with pytest.raises(ValueError, match="descending"):
        parse_page_selection("4-2", 5)
