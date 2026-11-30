from __future__ import annotations

import scripts.run_extraction_quality_benchmark as benchmark_runner
from backend.engine import document_parser


class _BrokenImageResourcePage:
    def __init__(self):
        self.image_info_called = False

    def get_images(self, full=True):
        raise RuntimeError("synthetic resource enumeration failure")

    def get_image_info(self, xrefs=False):
        self.image_info_called = True
        raise AssertionError("pathological image-info fallback must not run")


def test_failed_image_resource_lookup_uses_bounded_uncertain_signal(monkeypatch):
    page = _BrokenImageResourcePage()
    monkeypatch.setattr(document_parser, "_page_contains_inline_image", lambda _page: False)

    image_count, image_info = document_parser._page_image_info_for_classification(page)

    # A failed XObject resource lookup cannot prove there are no raster images.
    # Keep a conservative mixed/scan signal without expanding image-info.
    assert image_count == 1
    assert image_info == []
    assert page.image_info_called is False


def test_unknown_inline_image_state_uses_bounded_unknown_signal(monkeypatch):
    page = _BrokenImageResourcePage()
    monkeypatch.setattr(document_parser, "_page_contains_inline_image", lambda _page: None)

    image_count, image_info = document_parser._page_image_info_for_classification(page)

    assert image_count == 1
    assert image_info == []
    assert page.image_info_called is False


def test_page_summary_preserves_numeric_performance_metrics_without_document_content():
    page = benchmark_runner.summarize_page({
        "page_number": 2,
        "source_candidate": "digital_candidate",
        "table_extraction_status": "table_found",
        "tables": [],
        "performance_metrics": {
            "native_table_detection_seconds": 1.23456789,
            "table_reconstruction_seconds": 2.0,
        },
    })

    assert page["performance_metrics"] == {
        "native_table_detection_seconds": 1.234568,
        "table_reconstruction_seconds": 2.0,
    }


def test_benchmark_only_filter_runs_one_named_pdf_and_keeps_output_separate(tmp_path, monkeypatch):
    input_dir = tmp_path / "pdfs"
    input_dir.mkdir()
    (input_dir / "target.pdf").write_bytes(b"target pdf")
    (input_dir / "other.pdf").write_bytes(b"other pdf")
    output = tmp_path / "target-profile.json"
    calls = []

    def fake_inspect(_pdf_bytes, *, run_ocr, progress_callback):
        calls.append(run_ocr)
        return {
            "page_count": 1,
            "pages": [{
                "page_number": 1,
                "source_candidate": "digital_candidate",
                "has_extractable_text": True,
                "table_extraction_status": "no_table_detected",
                "tables": [],
                "table_detection_methods": [],
                "table_detection_methods_failed": [],
                "performance_metrics": {"page_extraction_seconds": 0.25},
            }],
            "ocr_status": "ready_no_scan_pages",
            "table_extraction_status": "completed",
            "ocr_pages_attempted": 0,
            "ocr_pages_completed": 0,
            "scanned_pages_waiting_for_ocr": 0,
            "scanned_pages_ocr_failed": 0,
            "performance_metrics": {"pdfjs_inspection_seconds": 0.1},
        }

    monkeypatch.setattr(benchmark_runner, "inspect_pdf", fake_inspect)
    monkeypatch.setattr(benchmark_runner, "ocr_dependencies_available", lambda: True)

    report = benchmark_runner.run_benchmark(
        input_dir, output, run_ocr=False, only="target.pdf",
    )

    assert report["input_pdf_count"] == 1
    assert report["processed_pdf_count"] == 1
    assert report["documents"][0]["filename"] == "target.pdf"
    assert report["documents"][0]["performance_metrics"]["pdfjs_inspection_seconds"] == 0.1
    assert report["documents"][0]["pages"][0]["performance_metrics"]["page_extraction_seconds"] == 0.25
    assert calls == [False]
