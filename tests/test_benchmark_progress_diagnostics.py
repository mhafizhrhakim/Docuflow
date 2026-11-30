from __future__ import annotations

import pymupdf

import scripts.run_extraction_quality_benchmark as benchmark_runner
from backend.engine import document_parser


def _one_page_digital_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 100), "Benchmark progress diagnostic page")
    payload = document.tobytes()
    document.close()
    return payload


def test_document_parser_emits_page_start_and_completion_with_route(monkeypatch):
    monkeypatch.setattr(document_parser, "inspect_with_pdfjs", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        document_parser,
        "extract_tables_from_page",
        lambda _page, timing_metrics=None: {
            "status": "no_tables",
            "tables": [],
            "source_table_count": 0,
            "metadata_items": [],
            "document_metadata_table": None,
            "summary_items": [],
            "methods_attempted": [],
            "methods_failed": [],
        },
    )
    progress = []

    document_parser.inspect_pdf(
        _one_page_digital_pdf(),
        run_ocr=False,
        progress_callback=progress.append,
    )

    extraction_events = [
        event for event in progress if event.get("phase") == "extracting_page"
    ]
    assert [event.get("page_stage") for event in extraction_events] == [
        "starting", "completed",
    ]
    assert all(event.get("route") == "native" for event in extraction_events)
    assert [event.get("current_page") for event in extraction_events] == [1, 1]


def test_benchmark_logs_all_progress_phases_and_page_stage(
    tmp_path, monkeypatch, capsys,
):
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"synthetic benchmark source")

    def fake_inspect(_pdf_bytes, *, run_ocr, progress_callback):
        progress_callback({
            "phase": "native_analysis", "current_page": 1,
            "total_pages": 1, "progress_percent": 30,
        })
        progress_callback({
            "phase": "reconstructing_tables", "total_pages": 1,
            "progress_percent": 65,
        })
        progress_callback({
            "phase": "extracting_page", "current_page": 1,
            "total_pages": 1, "page_stage": "starting", "route": "native",
        })
        progress_callback({
            "phase": "extracting_page", "current_page": 1,
            "total_pages": 1, "page_stage": "completed", "route": "native",
        })
        progress_callback({
            "phase": "validating_tables", "total_pages": 1,
            "progress_percent": 98,
        })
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
            }],
            "ocr_status": "ready_no_scan_pages",
            "table_extraction_status": "completed",
            "ocr_pages_attempted": 0,
            "ocr_pages_completed": 0,
            "scanned_pages_waiting_for_ocr": 0,
            "scanned_pages_ocr_failed": 0,
        }

    monkeypatch.setattr(benchmark_runner, "inspect_pdf", fake_inspect)
    monkeypatch.setattr(benchmark_runner, "ocr_dependencies_available", lambda: True)
    benchmark_runner.summarize_document(pdf_path, tmp_path, run_ocr=False)
    output = capsys.readouterr().out

    assert "native_analysis page 1/1" in output
    assert "reconstructing_tables" in output
    assert "extracting_page page 1/1 [starting] route=native" in output
    assert "extracting_page page 1/1 [completed] route=native" in output
    assert "validating_tables" in output
