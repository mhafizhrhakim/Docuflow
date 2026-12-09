"""Compatibility tests for the extracted OCR row-reconstruction module."""
from __future__ import annotations

import inspect

from backend.engine import table_extractor
from backend.engine.table_extraction import row_reconstructor


RECONSTRUCTORS = (
    "_extract_ocr_rows_by_vertical_item_anchors",
    "_extract_ocr_rows_by_dynamic_identifier_anchors",
    "_extract_ocr_rows_by_repeated_numeric_lanes",
    "_extract_ocr_rows_by_quantity_anchors",
    "_extract_ocr_rows_by_horizontal_rules",
)


def test_ocr_row_reconstructors_are_reexported_from_legacy_module() -> None:
    """Existing pipeline imports keep resolving to the extracted functions."""
    for name in RECONSTRUCTORS:
        legacy = getattr(table_extractor, name)
        extracted = getattr(row_reconstructor, name)
        assert legacy is extracted
        assert inspect.signature(legacy) == inspect.signature(extracted)


def test_row_reconstructor_module_does_not_import_the_orchestrator() -> None:
    """The extracted module stays below the orchestrator in the dependency graph."""
    import ast
    from pathlib import Path

    source = Path(row_reconstructor.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported_modules = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported_modules.update(
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    )
    assert not any(name.endswith("table_extractor") for name in imported_modules)
