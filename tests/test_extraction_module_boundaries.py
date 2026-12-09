"""Architecture and compatibility guardrails for the modular extractor."""
from __future__ import annotations

import ast
from pathlib import Path

from backend.engine import table_extractor
from backend.engine.table_extraction.native_detector import NATIVE_DETECTOR_HELPER_NAMES


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "backend" / "engine" / "table_extraction"
PACKAGE_PREFIX = "backend.engine.table_extraction"


def _module_dependency_graph() -> dict[str, set[str]]:
    module_paths = {
        path.stem: path
        for path in PACKAGE_DIR.glob("*.py")
        if path.name != "__init__.py"
    }
    graph = {name: set() for name in module_paths}

    for module_name, path in module_paths.items():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or node.level < 1:
                continue

            if node.module:
                target = node.module.split(".", 1)[0]
                if target in module_paths:
                    graph[module_name].add(target)
            else:
                for alias in node.names:
                    if alias.name in module_paths:
                        graph[module_name].add(alias.name)

    return graph


def test_extraction_module_dependency_graph_is_acyclic():
    graph = _module_dependency_graph()
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(module_name: str) -> None:
        assert module_name not in visiting, (
            "Circular dependency detected in table_extraction: "
            f"{module_name} -> {sorted(visiting)}"
        )
        if module_name in visited:
            return
        visiting.add(module_name)
        for dependency in graph[module_name]:
            visit(dependency)
        visiting.remove(module_name)
        visited.add(module_name)

    for module_name in graph:
        visit(module_name)


def test_extraction_modules_do_not_import_the_legacy_facade():
    for path in PACKAGE_DIR.glob("*.py"):
        if path.name == "__init__.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported = [alias.name for alias in node.names]
                assert not any(name.endswith("table_extractor") for name in imported), path.name
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                imports_facade = module.endswith("table_extractor") or (
                    node.level >= 2 and any(alias.name == "table_extractor" for alias in node.names)
                )
                assert not imports_facade, path.name


def test_native_detector_compatibility_dependencies_remain_available():
    missing = [
        name for name in NATIVE_DETECTOR_HELPER_NAMES
        if not hasattr(table_extractor, name)
    ]
    assert missing == []
    assert callable(table_extractor._native_table_candidates)


def test_legacy_merged_identifier_description_normalization_is_preserved():
    table = {
        "headers": ["No. Description", "Qty"],
        "header_rows": [["No. Description", "Qty"]],
        "rows": [["1) Safety valve", "2"], ["2) Gasket", "4"]],
        "header_cells": [],
        "header_detected": False,
    }

    changed = table_extractor._split_merged_identifier_description_table(table)

    assert changed is True
    assert table["headers"] == ["No.", "Description", "Qty"]
    assert table["rows"] == [["1", "Safety valve", "2"], ["2", "Gasket", "4"]]
    assert table["column_count"] == 3
    assert table["row_count"] == 2
    assert table["header_detected"] is True
    assert table["row_normalization"] == "split_identifier_from_merged_description"


def test_legacy_merged_identifier_description_normalization_requires_source_header_evidence():
    table = {
        "headers": ["Description", "Qty"],
        "header_rows": [["Description", "Qty"]],
        "rows": [["1) Safety valve", "2"], ["2) Gasket", "4"]],
    }
    original_headers = list(table["headers"])
    original_rows = [list(row) for row in table["rows"]]

    changed = table_extractor._split_merged_identifier_description_table(table)

    assert changed is False
    assert table["headers"] == original_headers
    assert table["rows"] == original_rows


def test_pale_yellow_manual_review_presentation_contract_is_preserved():
    stylesheet = (ROOT / "frontend" / "src" / "css" / "styles.css").read_text(encoding="utf-8")
    renderer = (ROOT / "frontend" / "src" / "js" / "extraction-table.js").read_text(encoding="utf-8")

    assert ".data-table-wrap tbody tr.row-needs-review td" in stylesheet
    assert "#fff8df" in stylesheet
    assert ".data-table-wrap td.cell-needs-review" in stylesheet
    assert 'row.classList.add("row-needs-review")' in renderer
    assert 'cell.classList.add("cell-needs-review")' in renderer
    # v2.23: one compact note above the table replaces the long list below it.
    assert 'note.className = "table-review-note"' in renderer
