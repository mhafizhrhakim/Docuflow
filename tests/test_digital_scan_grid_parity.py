"""Regression tests for identical ruled-grid layouts in digital and scanned PDFs."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import pymupdf

from backend.engine.document_parser import _merge_pdfjs_grid_candidate
from backend.engine.ocr_adapter import ocr_dependencies_available, run_ocr_for_page
from backend.engine.table_extractor import extract_tables_from_page


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sample_project_schedule_expense_digital_vs_scan_4pages.pdf"


class _PairedScanOCRProxy:
    """Use matching digital text boxes against the corresponding scanned raster.

    This deterministic proxy tests the raster-cell geometry independently from
    OCR recognition quality. The optional RapidOCR integration test below then
    checks the actual model output on the same source pages.
    """

    def __init__(self, scan_page: pymupdf.Page, digital_page: pymupdf.Page) -> None:
        self._page = scan_page
        self.rect = scan_page.rect
        self.number = scan_page.number
        self._dpi = 150
        self.words = digital_page.get_text("words", sort=True)
        self.ocr_word_count = len(self.words)
        self.items = [
            {
                "text": str(word[4]),
                "x0": float(word[0]), "y0": float(word[1]),
                "x1": float(word[2]), "y1": float(word[3]),
                "confidence": 0.99,
            }
            for word in self.words if len(word) >= 5 and str(word[4]).strip()
        ]

    def get_text(self, option: str = "text", *args, **kwargs):
        if option == "words":
            return self.words
        if option == "text":
            return "\n".join(str(word[4]) for word in self.words)
        return self._page.get_text(option, *args, **kwargs)

    def find_tables(self, *args, **kwargs):
        return SimpleNamespace(tables=[])

    def get_stamp_regions(self):
        return []

    def __getattr__(self, name: str):
        return getattr(self._page, name)


def _data_tables(result: dict) -> list[dict]:
    """Tables other than ruled document-information grids.

    Ruled key/value grids (e.g. KODE PROYEK | VERSI) are published as their
    own "document_info" tables; every page of this fixture has exactly one.
    """
    info = [t for t in result.get("tables", []) if t.get("table_role") == "document_info"]
    assert len(info) == 1, [t.get("rows") for t in info]
    return [t for t in result.get("tables", []) if t.get("table_role") != "document_info"]


def _table_shapes(result: dict) -> list[tuple[int, int, int]]:
    return [
        (
            int(table.get("column_count") or 0),
            int(table.get("row_count") or 0),
            len(table.get("rows") or []),
        )
        for table in _data_tables(result)
    ]


@pytest.mark.skipif(not FIXTURE.is_file(), reason="synthetic digital/scan parity fixture is not included")
def test_digital_pages_preserve_each_physical_grid_without_splitting_forms() -> None:
    document = pymupdf.open(FIXTURE)
    try:
        plan = extract_tables_from_page(document[0])
        cost = extract_tables_from_page(document[1])
    finally:
        document.close()

    assert len(_data_tables(plan)) == 2
    assert _table_shapes(plan) == [(8, 7, 7), (3, 4, 4)]
    assert plan["metadata_groups"] == []
    assert plan["metadata_items"] == []
    assert _data_tables(plan)[0]["headers"] == [
        "ID", "Aktivitas", "PIC", "Mulai", "Selesai", "Durasi", "Dependensi", "Output"
    ]
    assert _data_tables(plan)[0]["rows"][0][0] == "A01"
    assert _data_tables(plan)[0]["rows"][-1][0] == "A07"

    assert len(_data_tables(cost)) == 3
    assert _table_shapes(cost) == [(6, 6, 6), (2, 4, 4), (3, 2, 2)]
    assert cost["metadata_groups"] == []
    assert cost["metadata_items"] == []
    assert _data_tables(cost)[1]["headers"] == ["Indikator", "Nilai"]
    assert _data_tables(cost)[2]["headers"] == ["Disusun oleh", "Diperiksa oleh", "Disetujui oleh"]


@pytest.mark.skipif(not FIXTURE.is_file(), reason="synthetic digital/scan parity fixture is not included")
def test_scan_raster_regions_reconstruct_same_grid_shapes_as_digital_pages() -> None:
    document = pymupdf.open(FIXTURE)
    try:
        digital_plan = extract_tables_from_page(document[0])
        digital_cost = extract_tables_from_page(document[1])
        scan_plan = _PairedScanOCRProxy(document[2], document[0])
        scan_cost = _PairedScanOCRProxy(document[3], document[1])
        plan_result = extract_tables_from_page(scan_plan)
        cost_result = extract_tables_from_page(scan_cost)
    finally:
        document.close()

    assert len(_data_tables(plan_result)) == 2
    assert _table_shapes(plan_result) == [(8, 7, 7), (3, 4, 4)]
    assert plan_result["metadata_groups"] == []
    assert plan_result["metadata_items"] == []
    assert _data_tables(plan_result)[0]["rows"][0][0] == "A01"
    assert _data_tables(plan_result)[0]["rows"][-1][0] == "A07"
    # With the same independently sourced word boxes, raster-cell mapping must
    # preserve every cell and row exactly as the digital source model does.
    assert [table["rows"] for table in _data_tables(plan_result)] == [
        table["rows"] for table in _data_tables(digital_plan)
    ]

    assert len(_data_tables(cost_result)) == 3
    assert _table_shapes(cost_result) == [(6, 6, 6), (2, 4, 4), (3, 2, 2)]
    assert cost_result["metadata_groups"] == []
    assert cost_result["metadata_items"] == []
    assert _data_tables(cost_result)[0]["rows"][0][0] == "C-01"
    assert _data_tables(cost_result)[0]["rows"][-1][0] == "C-06"
    assert [table["rows"] for table in _data_tables(cost_result)] == [
        table["rows"] for table in _data_tables(digital_cost)
    ]


def test_pdfjs_partial_header_does_not_replace_complete_source_grid() -> None:
    native_form = {
        "table_role": "source_grid",
        "layout_type": "source_grid",
        "is_source_table": True,
        "source_bbox": [52.0, 107.0, 543.0, 161.0],
        "column_count": 4,
        "row_count": 3,
        "headers": [],
        "header_detected": False,
        "rows": [
            ["KODE PROYEK", "ADS-INV-26-017", "VERSI", "02.1"],
            ["MANAJER PROYEK", "Rizky Mahendra", "TANGGAL", "11 November 2026"],
            ["PERIODE", "16 Nov - 18 Des 2026", "STATUS", "Untuk Persetujuan"],
        ],
    }
    partial_pdfjs = {
        "is_source_table": True,
        "source_bbox": [52.0, 107.0, 543.0, 125.0],
        "column_count": 3,
        "row_count": 0,
        "headers": ["KODE PROYEK", "ADS-INV-26-017", "VERSI"],
        "header_detected": True,
        "rows": [],
    }
    result = _merge_pdfjs_grid_candidate(
        {
            "tables": [native_form],
            "source_table_count": 1,
            "methods_attempted": [],
            "region_classification": {
                "candidate_count": 2,
                "physical_table_count": 1,
                "document_form_region_count": 1,
                "non_table_region_count": 0,
                "review_candidate_count": 0,
            },
            "region_document_forms": [{
                "candidate_index": 0,
                "classification": "document_form",
                "reason_codes": ["explicit_document_form_or_metadata_role"],
                "source_bbox": [20, 20, 80, 50],
                "evidence": {},
            }],
        },
        partial_pdfjs,
        1,
    )
    assert result["source_table_count"] == 1
    assert result["tables"][0]["layout_type"] == "source_grid"
    assert result["tables"][0]["row_count"] == 3
    assert len(result["tables"][0]["rows"]) == 3
    assert result["region_classification"]["document_form_region_count"] == 1
    assert len(result["region_document_forms"]) == 1


@pytest.mark.skipif(not FIXTURE.is_file(), reason="synthetic digital/scan parity fixture is not included")
@pytest.mark.skipif(not ocr_dependencies_available(), reason="RapidOCR + ONNX Runtime are not installed")
def test_real_rapidocr_scan_pages_match_expected_physical_grid_counts() -> None:
    document = pymupdf.open(FIXTURE)
    try:
        plan_proxy = run_ocr_for_page(document[2], dpi=150)
        cost_proxy = run_ocr_for_page(document[3], dpi=150)
        plan = extract_tables_from_page(plan_proxy)
        cost = extract_tables_from_page(cost_proxy)
    finally:
        document.close()

    assert len(_data_tables(plan)) == 2
    assert [int(table.get("column_count") or 0) for table in _data_tables(plan)] == [8, 3]
    assert plan["metadata_groups"] == []
    assert len(_data_tables(cost)) == 3
    assert [int(table.get("column_count") or 0) for table in _data_tables(cost)] == [6, 2, 3]
    assert cost["metadata_groups"] == []


def test_pdfjs_complete_grid_replaces_equal_shape_native_grid_with_header_echoes():
    headers = ["#", "Part Type", "Part Number", "Supplier Part No.", "Description", "UoM", "Qty", "Unit Cost", "Disc %", "Total Cost"]
    clean_rows = [
        ["173", "", "900620", "", "SENTER KEPALA LED CONTOH", "SET", "6", "11.50", "0.0", "69.00"],
        ["174", "", "900906", "", "BOR LISTRIK CONTOH", "PCE", "1", "25.00", "0.0", "25.00"],
        ["175", "", "900907", "", "FILTER ELEMENT", "PCS", "2", "8.10", "0.0", "16.20"],
    ]
    noisy_rows = [list(row) for row in clean_rows]
    noisy_rows[0][0] = "173\n#"
    noisy_rows[0][5] = "SET\nUoM Qty"
    native = {
        "table_role": "source_grid",
        "layout_type": "source_grid",
        "is_source_table": True,
        "source_bbox": [15.0, 20.0, 580.0, 150.0],
        "column_count": 10,
        "row_count": 3,
        "headers": headers,
        "header_detected": True,
        "detection_strategy": "lines",
        "rows": noisy_rows,
        "row_source_bboxes": [[15.0, 50.0, 580.0, 65.0], [15.0, 80.0, 580.0, 95.0], [15.0, 110.0, 580.0, 125.0]],
    }
    fast = {
        "table_role": "line_items",
        "layout_type": "item_table",
        "is_source_table": True,
        "source_bbox": [15.0, 20.0, 580.0, 150.0],
        "column_count": 10,
        "row_count": 3,
        "headers": headers,
        "header_detected": True,
        "detection_strategy": "pdfjs_source_grid",
        "rows": clean_rows,
        "row_source_bboxes": [[15.0, 50.0, 580.0, 65.0], [15.0, 80.0, 580.0, 95.0], [15.0, 110.0, 580.0, 125.0]],
    }
    result = _merge_pdfjs_grid_candidate(
        {"tables": [native], "source_table_count": 1, "methods_attempted": []},
        fast,
        15,
    )

    assert result["source_table_count"] == 1
    table = result["tables"][0]
    assert table["rows"][0][0] == "173"
    assert table["rows"][0][5] == "SET"
    assert table["rows"][0][6] == "6"


def test_pdfjs_clean_equal_shape_grid_replaces_native_item_table_with_header_echoes():
    headers = ["#", "Part Type", "Part Number", "Supplier Part No.", "Description", "UoM", "Qty", "Unit Cost", "Disc %", "Total Cost"]
    clean_rows = [
        ["173", "", "900620", "", "SENTER KEPALA LED CONTOH", "SET", "6", "11.50", "0.0", "69.00"],
        ["174", "", "900906", "", "BOR LISTRIK CONTOH", "PCE", "1", "25.00", "0.0", "25.00"],
        ["175", "", "900907", "", "FILTER ELEMENT", "PCS", "2", "8.10", "0.0", "16.20"],
    ]
    noisy_rows = [list(row) for row in clean_rows]
    noisy_rows[0][5] = "SET\nUoM Qty"
    native_item_table = {
        "table_role": "line_items",
        "layout_type": "item_table",
        "is_source_table": True,
        "source_bbox": [15.0, 20.0, 580.0, 150.0],
        "column_count": 10,
        "row_count": 3,
        "headers": headers,
        "header_detected": True,
        "detection_strategy": "lines",
        "rows": noisy_rows,
        "row_source_bboxes": [[15.0, 50.0, 580.0, 65.0], [15.0, 80.0, 580.0, 95.0], [15.0, 110.0, 580.0, 125.0]],
    }
    fast = {
        "table_role": "line_items",
        "layout_type": "item_table",
        "is_source_table": True,
        "source_bbox": [15.0, 20.0, 580.0, 150.0],
        "column_count": 10,
        "row_count": 3,
        "headers": headers,
        "header_detected": True,
        "detection_strategy": "pdfjs_source_grid",
        "rows": clean_rows,
        "row_source_bboxes": [[15.0, 50.0, 580.0, 65.0], [15.0, 80.0, 580.0, 95.0], [15.0, 110.0, 580.0, 125.0]],
    }

    result = _merge_pdfjs_grid_candidate(
        {"tables": [native_item_table], "source_table_count": 1, "methods_attempted": []},
        fast,
        15,
    )

    assert result["source_table_count"] == 1
    table = result["tables"][0]
    assert table["detection_strategy"] == "pdfjs_source_grid"
    assert table["rows"][0][0] == "173"
    assert table["rows"][0][5] == "SET"


def test_pdfjs_equal_shape_grid_does_not_replace_native_rows_with_different_identifiers():
    headers = ["#", "Description", "Qty", "Amount"]
    native_rows = [["101", "Valve", "2", "10.00"], ["102", "Filter", "1", "5.00"], ["103", "Seal", "3", "9.00"]]
    fast_rows = [["201", "Valve", "2", "10.00"], ["202", "Filter", "1", "5.00"], ["203", "Seal", "3", "9.00"]]
    native = {
        "table_role": "line_items", "layout_type": "item_table",
        "is_source_table": True, "source_bbox": [10.0, 10.0, 400.0, 140.0],
        "column_count": 4, "row_count": 3, "headers": headers,
        "header_detected": True, "detection_strategy": "lines", "rows": native_rows,
    }
    fast = {
        "table_role": "line_items", "layout_type": "item_table",
        "is_source_table": True, "source_bbox": [10.0, 10.0, 400.0, 140.0],
        "column_count": 4, "row_count": 3, "headers": headers,
        "header_detected": True, "detection_strategy": "pdfjs_source_grid", "rows": fast_rows,
    }

    result = _merge_pdfjs_grid_candidate(
        {"tables": [native], "source_table_count": 1, "methods_attempted": []},
        fast,
        1,
    )

    assert result["source_table_count"] == 1
    assert result["tables"][0]["detection_strategy"] == "lines"
    assert result["tables"][0]["rows"][0][0] == "101"
