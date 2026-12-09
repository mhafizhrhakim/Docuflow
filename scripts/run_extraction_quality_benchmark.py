"""Run a privacy-conscious, source-hash-backed DocuFlow extraction benchmark.

The report records extraction coverage and review signals, not accuracy. Accuracy
requires a separately curated ground-truth annotation for each benchmark document.
No PDF text, table cell values, or rendered page images are written to the report.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pymupdf

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.engine.document_parser import inspect_pdf
from backend.engine.ocr_adapter import ocr_dependencies_available

REPORT_SCHEMA_VERSION = 1
DEFAULT_INPUT_DIR = Path("samples/real_documents")
DEFAULT_OUTPUT = Path("benchmark-results/quality_baseline.json")


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _table_metrics(table: dict[str, Any]) -> dict[str, Any]:
    rows = table.get("rows")
    row_count = _safe_int(table.get("row_count"), len(rows) if isinstance(rows, list) else 0)
    row_review = table.get("rows_need_review")
    row_review_count = (
        sum(bool(flag) for flag in row_review)
        if isinstance(row_review, list) else 0
    )
    cell_review = table.get("cell_review_flags")
    cell_review_count = (
        sum(bool(flag) for row in cell_review if isinstance(row, list) for flag in row)
        if isinstance(cell_review, list) else 0
    )
    headers = table.get("headers")
    return {
        "table_role": str(table.get("table_role") or "unknown"),
        "column_count": _safe_int(table.get("column_count"), len(headers) if isinstance(headers, list) else 0),
        "row_count": row_count,
        "header_count": len(headers) if isinstance(headers, list) else 0,
        "review_required": bool(table.get("review_required")),
        "rows_need_review_count": row_review_count,
        "cells_need_review_count": cell_review_count,
        "review_issue_count": len(table.get("review_issues") or []) if isinstance(table.get("review_issues"), list) else 0,
        "validation_issue_count": len(table.get("validation_issues") or []) if isinstance(table.get("validation_issues"), list) else 0,
    }


def summarize_page(page: dict[str, Any]) -> dict[str, Any]:
    tables = [
        _table_metrics(table)
        for table in page.get("tables", [])
        if isinstance(table, dict)
    ]
    line_item_tables = [table for table in tables if table["table_role"] == "line_items"]
    summary_tables = [table for table in tables if table["table_role"] == "summary"]
    return {
        "page_number": _safe_int(page.get("page_number")),
        "source_candidate": str(page.get("source_candidate") or "unknown"),
        "has_extractable_text": bool(page.get("has_extractable_text")),
        "image_count": _safe_int(page.get("image_count")),
        "image_coverage": round(float(page.get("image_coverage") or 0.0), 4),
        "ocr_applied": bool(page.get("ocr_applied")),
        "ocr_word_count": _safe_int(page.get("ocr_word_count")),
        "ocr_cache_hit": bool(page.get("ocr_cache_hit")),
        "ocr_error": bool(page.get("ocr_error")),
        "table_extraction_status": str(page.get("table_extraction_status") or "unknown"),
        "table_count": len(tables),
        "line_item_table_count": len(line_item_tables),
        "summary_table_count": len(summary_tables),
        "line_item_row_count": sum(table["row_count"] for table in line_item_tables),
        "summary_row_count": sum(table["row_count"] for table in summary_tables),
        "rows_need_review_count": sum(table["rows_need_review_count"] for table in tables),
        "cells_need_review_count": sum(table["cells_need_review_count"] for table in tables),
        "review_required_table_count": sum(table["review_required"] for table in tables),
        "tables": tables,
        "methods_attempted": [str(item) for item in page.get("table_detection_methods", [])],
        "methods_failed": [str(item) for item in page.get("table_detection_methods_failed", [])],
        "performance_metrics": {
            str(key): round(float(value), 6)
            for key, value in (page.get("performance_metrics") or {}).items()
            if isinstance(value, (int, float))
        },
    }


def summarize_document(path: Path, root: Path, *, run_ocr: bool) -> dict[str, Any]:
    pdf_bytes = path.read_bytes()
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    started = time.perf_counter()
    last_progress_marker: tuple[str, int, str, str] | None = None
    progress_state = {
        "phase": "starting",
        "current_page": 0,
        "total_pages": 0,
        "last_event_at": time.monotonic(),
    }
    progress_lock = threading.Lock()
    heartbeat_stop = threading.Event()

    def report_progress(event: dict[str, Any]) -> None:
        nonlocal last_progress_marker
        phase = str(event.get("phase") or "unknown")
        current_page = _safe_int(event.get("current_page"))
        total_pages = _safe_int(event.get("total_pages"))
        page_stage = str(event.get("page_stage") or "")
        route = str(event.get("route") or "")
        status = str(event.get("status") or "processing")
        now = time.monotonic()
        with progress_lock:
            previous_event_at = progress_state["last_event_at"]
            progress_state.update({
                "phase": phase,
                "current_page": current_page,
                "total_pages": total_pages,
                "last_event_at": now,
            })
        marker = (phase, current_page, page_stage, status)
        if marker == last_progress_marker:
            return
        last_progress_marker = marker
        page_suffix = f" page {current_page}/{total_pages}" if current_page and total_pages else ""
        stage_suffix = f" [{page_stage}]" if page_stage else ""
        route_suffix = f" route={route}" if route else ""
        percent = event.get("progress_percent")
        percent_suffix = f" {percent}%" if isinstance(percent, (int, float)) else ""
        event_gap = max(0.0, now - float(previous_event_at))
        elapsed = now - started
        print(
            f"  {phase}{page_suffix}{stage_suffix}{route_suffix}{percent_suffix}"
            f" — t+{elapsed:.1f}s, event gap {event_gap:.1f}s",
            flush=True,
        )

    def report_heartbeat() -> None:
        while not heartbeat_stop.wait(20.0):
            now = time.monotonic()
            with progress_lock:
                state = dict(progress_state)
            silent_for = now - float(state["last_event_at"])
            page = int(state["current_page"] or 0)
            total = int(state["total_pages"] or 0)
            page_suffix = f", page {page}/{total}" if page and total else ""
            print(
                f"  STILL WORKING: phase={state['phase']}{page_suffix}; "
                f"no progress event for {silent_for:.0f}s (document elapsed {now - started:.0f}s)",
                flush=True,
            )

    heartbeat_thread = threading.Thread(
        target=report_heartbeat,
        name="docuflow-benchmark-heartbeat",
        daemon=True,
    )
    heartbeat_thread.start()
    try:
        result = inspect_pdf(pdf_bytes, run_ocr=run_ocr, progress_callback=report_progress)
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=1.0)
    elapsed = time.perf_counter() - started
    pages = [summarize_page(page) for page in result.get("pages", [])]
    source_counts = Counter(page["source_candidate"] for page in pages)
    return {
        "filename": path.relative_to(root).as_posix(),
        "sha256": digest,
        "size_bytes": len(pdf_bytes),
        "page_count": _safe_int(result.get("page_count"), len(pages)),
        "elapsed_seconds": round(elapsed, 3),
        "ocr_status": str(result.get("ocr_status") or "unknown"),
        "table_extraction_status": str(result.get("table_extraction_status") or "unknown"),
        "ocr_pages_attempted": _safe_int(result.get("ocr_pages_attempted")),
        "ocr_pages_completed": _safe_int(result.get("ocr_pages_completed")),
        "scanned_pages_waiting_for_ocr": _safe_int(result.get("scanned_pages_waiting_for_ocr")),
        "scanned_pages_ocr_failed": _safe_int(result.get("scanned_pages_ocr_failed")),
        "source_candidate_counts": dict(sorted(source_counts.items())),
        "pages_with_tables": sum(page["table_count"] > 0 for page in pages),
        "total_tables": sum(page["table_count"] for page in pages),
        "line_item_rows": sum(page["line_item_row_count"] for page in pages),
        "summary_rows": sum(page["summary_row_count"] for page in pages),
        "rows_need_review": sum(page["rows_need_review_count"] for page in pages),
        "cells_need_review": sum(page["cells_need_review_count"] for page in pages),
        "performance_metrics": {
            str(key): round(float(value), 6)
            for key, value in (result.get("performance_metrics") or {}).items()
            if isinstance(value, (int, float))
        },
        "pages": pages,
    }


def aggregate_report(documents: Iterable[dict[str, Any]]) -> dict[str, Any]:
    items = list(documents)
    pages = [page for document in items for page in document.get("pages", [])]
    source_counts: Counter[str] = Counter()
    for document in items:
        source_counts.update(document.get("source_candidate_counts", {}))
    return {
        "document_count": len(items),
        "page_count": len(pages),
        "source_candidate_counts": dict(sorted(source_counts.items())),
        "pages_with_tables": sum(page.get("table_count", 0) > 0 for page in pages),
        "total_tables": sum(_safe_int(page.get("table_count")) for page in pages),
        "line_item_rows": sum(_safe_int(page.get("line_item_row_count")) for page in pages),
        "summary_rows": sum(_safe_int(page.get("summary_row_count")) for page in pages),
        "rows_need_review": sum(_safe_int(page.get("rows_need_review_count")) for page in pages),
        "cells_need_review": sum(_safe_int(page.get("cells_need_review_count")) for page in pages),
        "ocr_pages_attempted": sum(_safe_int(document.get("ocr_pages_attempted")) for document in items),
        "ocr_pages_completed": sum(_safe_int(document.get("ocr_pages_completed")) for document in items),
        "scanned_pages_waiting_for_ocr": sum(_safe_int(document.get("scanned_pages_waiting_for_ocr")) for document in items),
        "scanned_pages_ocr_failed": sum(_safe_int(document.get("scanned_pages_ocr_failed")) for document in items),
        "document_errors": sum(bool(document.get("error")) for document in items),
    }


def _report_payload(
    documents: list[dict[str, Any]],
    *,
    run_ocr: bool,
    input_pdf_count: int,
    run_status: str,
) -> dict[str, Any]:
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "run_status": run_status,
        "benchmark_type": "extraction_coverage_and_review_signals",
        "accuracy_claim": False,
        "notes": [
            "This report measures extraction coverage and review signals, not precision/recall or transcription accuracy.",
            "No page text, table headers, table cell values, or raster images are stored.",
            "Compare reports only when the PDF SHA-256 values and runtime dependencies are equivalent.",
        ],
        "runtime": {
            "python": platform.python_version(),
            "pymupdf": getattr(pymupdf, "VersionBind", "unknown"),
            "ocr_requested": run_ocr,
            "ocr_dependencies_available": ocr_dependencies_available(),
            "platform": platform.platform(),
        },
        "input_pdf_count": input_pdf_count,
        "processed_pdf_count": len(documents),
        "documents": documents,
        "summary": aggregate_report(documents),
    }


def _write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary_path.replace(path)


def run_benchmark(
    input_dir: Path,
    output_path: Path,
    *,
    run_ocr: bool,
    recursive: bool = True,
    resume: bool = False,
    only: str | None = None,
) -> dict[str, Any]:
    root = input_dir.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Folder PDF tidak ditemukan: {root}")
    files = sorted(
        (root.rglob("*") if recursive else root.glob("*")),
        key=lambda item: item.as_posix().casefold(),
    )
    pdfs = [item for item in files if item.is_file() and item.suffix.casefold() == ".pdf"]
    if only:
        requested = only.replace("\\", "/").casefold().strip("/")
        pdfs = [
            item for item in pdfs
            if item.relative_to(root).as_posix().casefold() == requested
            or item.name.casefold() == requested
        ]
        if not pdfs:
            raise FileNotFoundError(f"PDF yang diminta melalui --only tidak ditemukan: {only}")
    if not pdfs:
        raise FileNotFoundError(f"Tidak ada PDF di folder: {root}")

    documents: list[dict[str, Any]] = []
    completed_keys: set[tuple[str, str]] = set()
    if resume and output_path.is_file():
        previous = _read_json(output_path)
        previous_runtime = previous.get("runtime", {})
        if bool(previous_runtime.get("ocr_requested")) != run_ocr:
            raise ValueError("Mode OCR berbeda dari checkpoint. Gunakan output baru atau samakan opsi --no-ocr.")
        current_keys = {
            (item.relative_to(root).as_posix(), hashlib.sha256(item.read_bytes()).hexdigest())
            for item in pdfs
        }
        for item in previous.get("documents", []):
            key = (str(item.get("filename") or ""), str(item.get("sha256") or ""))
            if key in current_keys and not item.get("error"):
                documents.append(item)
                completed_keys.add(key)
        print(f"Resume: mempertahankan {len(documents)} dokumen yang sudah selesai.", flush=True)

    initial_report = _report_payload(
        documents, run_ocr=run_ocr, input_pdf_count=len(pdfs), run_status="in_progress"
    )
    _write_report(output_path, initial_report)

    for index, path in enumerate(pdfs, start=1):
        relative = path.relative_to(root).as_posix()
        source_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        key = (relative, source_hash)
        if key in completed_keys:
            print(f"[{index}/{len(pdfs)}] {relative} — sudah ada di checkpoint, skip", flush=True)
            continue
        print(f"[{index}/{len(pdfs)}] {relative}", flush=True)
        try:
            document_result = summarize_document(path, root, run_ocr=run_ocr)
            documents.append(document_result)
            print(
                f"  DOCUMENT COMPLETE: {document_result.get('page_count', 0)} pages, "
                f"{document_result.get('total_tables', 0)} tables, "
                f"{document_result.get('line_item_rows', 0)} line-item rows, "
                f"{document_result.get('elapsed_seconds', 0.0):.1f}s",
                flush=True,
            )
        except Exception as exc:
            payload: dict[str, Any] = {
                "filename": relative,
                "sha256": source_hash,
                "size_bytes": path.stat().st_size,
                "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                "pages": [],
            }
            documents.append(payload)
            print(f"  ERROR: {payload['error']}", flush=True)
        checkpoint = _report_payload(
            documents, run_ocr=run_ocr, input_pdf_count=len(pdfs), run_status="in_progress"
        )
        _write_report(output_path, checkpoint)

    report = _report_payload(
        documents, run_ocr=run_ocr, input_pdf_count=len(pdfs), run_status="completed"
    )
    _write_report(output_path, report)
    return report


def compare_reports(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compare coverage metrics by identical relative path and content hash."""
    baseline_docs = {
        (item.get("filename"), item.get("sha256")): item
        for item in baseline.get("documents", [])
    }
    candidate_docs = {
        (item.get("filename"), item.get("sha256")): item
        for item in candidate.get("documents", [])
    }
    matched = sorted(set(baseline_docs) & set(candidate_docs), key=lambda key: str(key[0]))
    changes = []
    metrics = (
        "pages_with_tables", "total_tables", "line_item_rows", "summary_rows",
        "rows_need_review", "cells_need_review", "scanned_pages_ocr_failed",
    )
    for key in matched:
        before, after = baseline_docs[key], candidate_docs[key]
        deltas = {
            metric: _safe_int(after.get(metric)) - _safe_int(before.get(metric))
            for metric in metrics
            if _safe_int(after.get(metric)) != _safe_int(before.get(metric))
        }
        if deltas:
            changes.append({"filename": key[0], "sha256": key[1], "deltas": deltas})
    return {
        "matched_documents": len(matched),
        "baseline_only_documents": len(set(baseline_docs) - set(candidate_docs)),
        "candidate_only_documents": len(set(candidate_docs) - set(baseline_docs)),
        "metric_changes": changes,
        "baseline_summary": baseline.get("summary", {}),
        "candidate_summary": candidate.get("summary", {}),
        "warning": "Metric deltas are not accuracy deltas; investigate source outputs and ground truth before interpreting them.",
    }


def _read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("documents"), list):
        raise ValueError(f"Format benchmark tidak valid: {path}")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--no-ocr", action="store_true", help="Benchmark native extraction only; scanned pages remain pending.")
    parser.add_argument("--flat", action="store_true", help="Do not search subfolders recursively.")
    parser.add_argument("--compare", type=Path, help="Compare this run with an earlier benchmark JSON report.")
    parser.add_argument("--resume", action="store_true", help="Resume from completed documents in the output checkpoint.")
    parser.add_argument("--only", help="Process only one PDF by filename or relative path. Use a separate output JSON for targeted profiling.")
    args = parser.parse_args(argv)

    try:
        report = run_benchmark(
            args.input_dir, args.output, run_ocr=not args.no_ocr, recursive=not args.flat, resume=args.resume, only=args.only,
        )
        print("\nSUMMARY")
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
        print(f"\nReport saved: {args.output}")
        if args.compare:
            comparison = compare_reports(_read_json(args.compare), report)
            comparison_path = args.output.with_name(args.output.stem + ".comparison.json")
            comparison_path.write_text(
                json.dumps(comparison, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"Comparison saved: {comparison_path}")
        return 1 if report["summary"]["document_errors"] else 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
