"""Profile PyMuPDF page APIs and table-finder variants without exporting PDF text.

This diagnostic is intentionally read-only. It writes timing, counts, geometry
signatures, and hashes only. It does not modify the PDF or DocuFlow's runtime
configuration. Use the same PDF and page selection when comparing runtimes.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pymupdf

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PDF = PROJECT_ROOT / "samples" / "real_documents" / "dokumen.pdf"  # pass --pdf for another file


def parse_page_selection(value: str, total_pages: int) -> list[int]:
    """Parse 1-based page numbers, ranges, and 'all' into sorted unique pages."""
    if total_pages < 1:
        raise ValueError("PDF has no pages")
    raw = (value or "all").strip().casefold()
    if raw in {"all", "*"}:
        return list(range(1, total_pages + 1))
    selected: set[int] = set()
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        if "-" in token:
            left, right = token.split("-", 1)
            start, end = int(left), int(right)
            if start > end:
                raise ValueError(f"Invalid descending page range: {token}")
            values = range(start, end + 1)
        else:
            values = (int(token),)
        for page_number in values:
            if page_number < 1 or page_number > total_pages:
                raise ValueError(
                    f"Page {page_number} is outside the document range 1-{total_pages}"
                )
            selected.add(page_number)
    if not selected:
        raise ValueError("No pages selected")
    return sorted(selected)


def _timed(call: Callable[[], Any]) -> tuple[Any, float, str | None]:
    started = time.perf_counter()
    try:
        value = call()
        return value, time.perf_counter() - started, None
    except Exception as exc:  # diagnostic records failures without stopping later probes
        return None, time.perf_counter() - started, f"{type(exc).__name__}: {exc}"


def _bbox_signature(value: Any) -> list[float] | None:
    try:
        if value is None or len(value) != 4:
            return None
        return [round(float(part), 2) for part in value]
    except (TypeError, ValueError, OverflowError):
        return None


def _table_shape(table: Any) -> dict[str, Any]:
    rows = getattr(table, "rows", None)
    row_count = len(rows) if rows is not None else int(getattr(table, "row_count", 0) or 0)
    column_count = int(getattr(table, "col_count", 0) or 0)
    return {
        "row_count": row_count,
        "column_count": column_count,
        "bbox": _bbox_signature(getattr(table, "bbox", None)),
    }


def _probe_table_finder(
    page: Any,
    *,
    label: str,
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    result: dict[str, Any] = {"label": label, "kwargs": sorted(kwargs)}
    finder, find_seconds, find_error = _timed(lambda: page.find_tables(**kwargs))
    result["find_seconds"] = round(find_seconds, 6)
    if find_error:
        result["error"] = find_error
        return result

    tables = list(getattr(finder, "tables", []) or [])
    result["table_count"] = len(tables)
    result["tables"] = [_table_shape(table) for table in tables]
    extracted: list[Any] = []
    extract_started = time.perf_counter()
    extract_errors: list[str] = []
    for table in tables:
        try:
            extracted.append(table.extract() or [])
        except Exception as exc:
            extract_errors.append(f"{type(exc).__name__}: {exc}")
            extracted.append([])
    result["extract_seconds"] = round(time.perf_counter() - extract_started, 6)
    # Hash the extracted values in-memory so two runtimes can be compared
    # without putting document text or numeric values into the diagnostic file.
    canonical = json.dumps(extracted, ensure_ascii=False, sort_keys=False, default=str)
    result["extracted_cells_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if extract_errors:
        result["extract_errors"] = extract_errors
    return result


def _profile_page(page: Any, page_number: int, *, table_probes: bool) -> dict[str, Any]:
    output: dict[str, Any] = {"page_number": page_number}

    native_text, seconds, error = _timed(lambda: page.get_text("text", sort=True))
    output["get_text_seconds"] = round(seconds, 6)
    output["native_text_char_count"] = len(native_text or "") if error is None else None
    if error:
        output["get_text_error"] = error

    resources, seconds, error = _timed(lambda: page.get_images(full=True))
    output["get_images_seconds"] = round(seconds, 6)
    output["image_resource_count"] = len(resources or []) if error is None else None
    if error:
        output["get_images_error"] = error

    blocks, seconds, error = _timed(lambda: page.get_text("blocks", sort=True))
    output["get_text_blocks_seconds"] = round(seconds, 6)
    if error is None:
        image_blocks = [block for block in (blocks or []) if len(block) > 6 and int(block[6]) == 1]
        output["text_block_count"] = sum(
            1 for block in (blocks or []) if len(block) <= 6 or int(block[6]) == 0
        )
        output["image_block_count"] = len(image_blocks)
        output["image_block_bboxes"] = [
            _bbox_signature(block[:4]) for block in image_blocks[:100]
        ]
    else:
        output["get_text_blocks_error"] = error

    bbox_log, seconds, error = _timed(lambda: page.get_bboxlog())
    output["get_bboxlog_seconds"] = round(seconds, 6)
    if error is None:
        output["bboxlog_entry_count"] = len(bbox_log or [])
        output["bboxlog_fill_image_count"] = sum(
            1 for entry in (bbox_log or [])
            if isinstance(entry, (tuple, list)) and entry
            and str(entry[0]).casefold().startswith("fill-image")
        )
    else:
        output["get_bboxlog_error"] = error

    image_info, seconds, error = _timed(lambda: page.get_image_info(xrefs=False))
    output["get_image_info_seconds"] = round(seconds, 6)
    output["image_info_entry_count"] = len(image_info or []) if error is None else None
    if error:
        output["get_image_info_error"] = error

    drawings, seconds, error = _timed(lambda: page.get_drawings())
    output["get_drawings_seconds"] = round(seconds, 6)
    output["drawing_count"] = len(drawings or []) if error is None else None
    if error:
        output["get_drawings_error"] = error

    if table_probes:
        signature = inspect.signature(page.find_tables)
        parameters = signature.parameters
        supports_layout = "use_layout" in parameters
        supports_paths = "paths" in parameters
        output["find_tables_capabilities"] = {
            "use_layout": supports_layout,
            "paths": supports_paths,
        }
        variants: list[tuple[str, dict[str, Any]]] = [
            ("lines_default", {"strategy": "lines"}),
        ]
        if supports_layout:
            variants.append(("lines_layout_false", {"strategy": "lines", "use_layout": False}))
            if supports_paths and error is None:
                variants.append((
                    "lines_layout_false_reused_paths",
                    {"strategy": "lines", "use_layout": False, "paths": drawings or []},
                ))
            variants.append(("text_layout_false", {"strategy": "text", "use_layout": False}))
        elif supports_paths and error is None:
            variants.append(("lines_reused_paths", {"strategy": "lines", "paths": drawings or []}))

        output["table_probes"] = [
            _probe_table_finder(page, label=label, kwargs=kwargs)
            for label, kwargs in variants
        ]
    return output


def _decimal_smoke_test() -> dict[str, Any]:
    """Create a synthetic ruled table and verify decimal strings survive."""
    try:
        document = pymupdf.open()
        page = document.new_page(width=595, height=842)
        x0, y0, x1, y1, xm, ym = 72, 72, 472, 152, 272, 112
        for start, end in [
            ((x0, y0), (x1, y0)), ((x0, ym), (x1, ym)), ((x0, y1), (x1, y1)),
            ((x0, y0), (x0, y1)), ((xm, y0), (xm, y1)), ((x1, y0), (x1, y1)),
        ]:
            page.draw_line(start, end)
        for text, point in [
            ("Description", (80, 100)), ("Measurement", (280, 100)),
            ("0.74", (80, 140)), ("12.5 mg", (280, 140)),
        ]:
            page.insert_text(point, text, fontsize=11)
        signature = inspect.signature(page.find_tables)
        kwargs: dict[str, Any] = {"strategy": "lines"}
        if "use_layout" in signature.parameters:
            kwargs["use_layout"] = False
        finder = page.find_tables(**kwargs)
        extracted = [table.extract() for table in (finder.tables or [])]
        document.close()
        flattened = [str(cell) for table in extracted for row in table for cell in row]
        return {
            "status": "completed",
            "table_count": len(extracted),
            "decimal_0_74_preserved": any("0.74" in value for value in flattened),
            "decimal_12_5_preserved": any("12.5" in value for value in flattened),
            "synthetic_output": flattened,
        }
    except Exception as exc:
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF, help="PDF to profile")
    parser.add_argument("--pages", default="1,2,15,16", help="1-based pages, ranges, or 'all'")
    parser.add_argument("--table-probes", action="store_true", help="Also compare find_tables modes; this can take several minutes")
    parser.add_argument("--output", type=Path, default=None, help="Output JSON path (default: benchmark-results/pymupdf_runtime_<version>.json)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    pdf_path = args.pdf.expanduser().resolve()
    if not pdf_path.is_file():
        print(f"PDF not found: {pdf_path}", file=sys.stderr)
        return 2

    pdf_bytes = pdf_path.read_bytes()
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        document_page_count = len(document)
        page_numbers = parse_page_selection(args.pages, document_page_count)
        pages: list[dict[str, Any]] = []
        started = time.perf_counter()
        for page_number in page_numbers:
            page_started = time.perf_counter()
            result = _profile_page(
                document[page_number - 1], page_number,
                table_probes=bool(args.table_probes),
            )
            result["probe_elapsed_seconds"] = round(time.perf_counter() - page_started, 6)
            pages.append(result)
            print(
                f"page {page_number}/{len(document)} complete — "
                f"{result['probe_elapsed_seconds']:.2f}s; "
                f"text={result.get('get_text_seconds', 0):.2f}s, "
                f"bboxlog={result.get('get_bboxlog_seconds', 0):.2f}s, "
                f"image_info={result.get('get_image_info_seconds', 0):.2f}s, "
                f"drawings={result.get('get_drawings_seconds', 0):.2f}s",
                flush=True,
            )
        payload = {
            "schema_version": 1,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "pdf_filename": pdf_path.name,
            "pdf_sha256": digest,
            "pdf_size_bytes": len(pdf_bytes),
            "page_count": document_page_count,
            "selected_pages": page_numbers,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "pymupdf_version": getattr(pymupdf, "VersionBind", "unknown"),
            "table_probes_enabled": bool(args.table_probes),
            "decimal_smoke_test": _decimal_smoke_test() if args.table_probes else None,
            "elapsed_seconds": round(time.perf_counter() - started, 6),
            "pages": pages,
        }
    finally:
        document.close()

    output = args.output or (
        PROJECT_ROOT / "benchmark-results" /
        f"pymupdf_runtime_{getattr(pymupdf, 'VersionBind', 'unknown')}.json"
    )
    if not output.is_absolute():
        output = PROJECT_ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRuntime: PyMuPDF {payload['pymupdf_version']} | Python {payload['python']}")
    print(f"Profiled pages: {len(page_numbers)}/{payload['page_count']} | elapsed: {payload['elapsed_seconds']:.2f}s")
    print(f"Report saved: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
