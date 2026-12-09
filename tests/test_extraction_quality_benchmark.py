from __future__ import annotations

import scripts.run_extraction_quality_benchmark as benchmark_runner

from scripts.run_extraction_quality_benchmark import (
    aggregate_report,
    compare_reports,
    summarize_page,
)


def test_page_summary_counts_tables_and_review_flags_without_exporting_content():
    page = summarize_page({
        "page_number": 3,
        "source_candidate": "mixed_candidate",
        "has_extractable_text": True,
        "native_text": "CONFIDENTIAL DOCUMENT TEXT MUST NOT LEAK",
        "image_count": 2,
        "image_coverage": 0.25,
        "ocr_applied": False,
        "ocr_word_count": 0,
        "table_extraction_status": "table_found",
        "tables": [{
            "table_role": "line_items",
            "headers": ["No", "Description", "Qty"],
            "rows": [["1", "sensitive cell value", "4"], ["2", "another value", "8"]],
            "row_count": 2,
            "column_count": 3,
            "rows_need_review": [False, True],
            "cell_review_flags": [[False, False, False], [False, True, False]],
            "review_required": True,
            "review_issues": [{"code": "low_confidence"}],
            "validation_issues": [],
        }],
        "table_detection_methods": ["native"],
        "table_detection_methods_failed": [],
    })

    assert page["page_number"] == 3
    assert page["table_count"] == 1
    assert page["line_item_row_count"] == 2
    assert page["rows_need_review_count"] == 1
    assert page["cells_need_review_count"] == 1
    assert page["review_required_table_count"] == 1
    rendered = repr(page)
    assert "CONFIDENTIAL DOCUMENT TEXT" not in rendered
    assert "sensitive cell value" not in rendered
    assert "Description" not in rendered


def test_aggregate_report_counts_document_pages_and_ocr_statuses():
    summary = aggregate_report([
        {
            "pages": [
                {"table_count": 1, "line_item_row_count": 3, "summary_row_count": 1,
                 "rows_need_review_count": 2, "cells_need_review_count": 1},
                {"table_count": 0, "line_item_row_count": 0, "summary_row_count": 0,
                 "rows_need_review_count": 0, "cells_need_review_count": 0},
            ],
            "source_candidate_counts": {"digital_candidate": 1, "scan_candidate": 1},
            "ocr_pages_attempted": 1,
            "ocr_pages_completed": 1,
            "scanned_pages_waiting_for_ocr": 0,
            "scanned_pages_ocr_failed": 0,
        },
        {
            "pages": [{"table_count": 1, "line_item_row_count": 2, "summary_row_count": 0,
                       "rows_need_review_count": 1, "cells_need_review_count": 0}],
            "source_candidate_counts": {"mixed_candidate": 1},
            "ocr_pages_attempted": 1,
            "ocr_pages_completed": 0,
            "scanned_pages_waiting_for_ocr": 0,
            "scanned_pages_ocr_failed": 1,
            "error": "simulated source error",
        },
    ])

    assert summary["document_count"] == 2
    assert summary["page_count"] == 3
    assert summary["pages_with_tables"] == 2
    assert summary["total_tables"] == 2
    assert summary["line_item_rows"] == 5
    assert summary["rows_need_review"] == 3
    assert summary["ocr_pages_attempted"] == 2
    assert summary["ocr_pages_completed"] == 1
    assert summary["scanned_pages_ocr_failed"] == 1
    assert summary["document_errors"] == 1


def test_compare_reports_only_matches_identical_hashes_and_warns_against_accuracy_claims():
    before = {
        "documents": [{"filename": "invoice.pdf", "sha256": "abc", "total_tables": 1,
                       "line_item_rows": 5, "pages_with_tables": 1}],
        "summary": {"total_tables": 1},
    }
    after = {
        "documents": [
            {"filename": "invoice.pdf", "sha256": "abc", "total_tables": 2,
             "line_item_rows": 6, "pages_with_tables": 1},
            {"filename": "other.pdf", "sha256": "different", "total_tables": 1},
        ],
        "summary": {"total_tables": 3},
    }

    result = compare_reports(before, after)
    assert result["matched_documents"] == 1
    assert result["candidate_only_documents"] == 1
    assert result["baseline_only_documents"] == 0
    assert result["metric_changes"] == [{
        "filename": "invoice.pdf",
        "sha256": "abc",
        "deltas": {"total_tables": 1, "line_item_rows": 1},
    }]
    assert "not accuracy deltas" in result["warning"]


def test_benchmark_checkpoint_can_resume_completed_hash_matched_documents(tmp_path, monkeypatch):
    input_dir = tmp_path / "pdfs"
    input_dir.mkdir()
    source = input_dir / "sample.pdf"
    source.write_bytes(b"deterministic test PDF bytes")
    output = tmp_path / "baseline.json"
    calls = []

    def fake_inspect(_pdf_bytes, *, run_ocr, progress_callback):
        calls.append(run_ocr)
        return {
            "page_count": 1, "pages": [{
                "page_number": 1, "source_candidate": "digital_candidate",
                "has_extractable_text": True, "table_extraction_status": "no_table_detected",
                "tables": [], "table_detection_methods": [],
                "table_detection_methods_failed": [],
            }],
            "ocr_status": "ready_no_scan_pages",
            "table_extraction_status": "completed",
            "ocr_pages_attempted": 0, "ocr_pages_completed": 0,
            "scanned_pages_waiting_for_ocr": 0, "scanned_pages_ocr_failed": 0,
        }

    monkeypatch.setattr(benchmark_runner, "inspect_pdf", fake_inspect)
    monkeypatch.setattr(benchmark_runner, "ocr_dependencies_available", lambda: True)
    first = benchmark_runner.run_benchmark(input_dir, output, run_ocr=False)
    second = benchmark_runner.run_benchmark(input_dir, output, run_ocr=False, resume=True)

    assert first["run_status"] == "completed"
    assert second["run_status"] == "completed"
    assert second["processed_pdf_count"] == 1
    assert calls == [False]


def test_resume_rejects_a_different_ocr_mode(tmp_path, monkeypatch):
    input_dir = tmp_path / "pdfs"
    input_dir.mkdir()
    (input_dir / "sample.pdf").write_bytes(b"test")
    output = tmp_path / "baseline.json"
    monkeypatch.setattr(benchmark_runner, "ocr_dependencies_available", lambda: False)
    output.write_text(
        '{"documents": [], "runtime": {"ocr_requested": true}}', encoding="utf-8"
    )

    try:
        benchmark_runner.run_benchmark(input_dir, output, run_ocr=False, resume=True)
    except ValueError as exc:
        assert "Mode OCR berbeda" in str(exc)
    else:
        raise AssertionError("Resume must not mix OCR and native-only benchmark runs")
