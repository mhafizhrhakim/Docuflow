"""Inspect PDF pages, extracting native text/tables and OCR for scan pages."""
from __future__ import annotations

import gc
import logging
import hashlib
import math
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import pymupdf

from backend.config.config import settings
from backend.engine.ocr_adapter import (
    OCRNoTextError,
    build_ocr_page_proxy,
    page_image_is_blank,
    page_text_is_turned,
    map_rectified_geometry,
    get_page_stamp_regions,
    discard_prepared_ocr,
    infer_prepared_ocr,
    ocr_dependencies_available,
    prepare_ocr_page,
    reset_ocr_crop_diagnostics,
    resolve_ocr_dpi,
    run_ocr_for_page,  # compatibility for existing test and integration hooks
    take_ocr_crop_diagnostics,
)

OCR_NO_TEXT_MESSAGE = (
    "Tidak ada teks yang terbaca di halaman scan ini, padahal halamannya tidak kosong. "
    "Biasanya cetakannya terlalu pudar atau terlalu gelap. Scan ulang halaman ini "
    "(berwarna, 200-300 DPI), lalu upload lagi."
)
OCR_TURNED_PAGE_MESSAGE = (
    "Halaman scan ini terbaca dalam posisi tidur (terputar 90 derajat), jadi tabelnya "
    "tidak bisa disusun. Putar halaman ini di PDF (misalnya Rotate di Adobe Reader atau "
    "Microsoft Edge), simpan, lalu upload lagi."
)


DAMAGED_PAGE_MESSAGE = (
    "Halaman scan ini tidak terbaca karena file PDF-nya rusak atau terpotong (gambar "
    "halamannya tidak utuh). Minta atau unduh ulang file aslinya, lalu upload lagi."
)

DAMAGED_PDF_MESSAGE = (
    "File PDF ini rusak atau terpotong dan diperbaiki otomatis. Isi yang tampil hanya bagian "
    "yang masih bisa dibaca; sebagian halaman atau baris bisa hilang. Minta atau unduh ulang "
    "file aslinya sebelum dipakai untuk audit."
)


class _TurnedPageError(RuntimeError):
    """The scanned page lies on its side (v2.32)."""


def _document_step(name: str, step: Any, *args: Any) -> Any:
    try:
        return step(*args)
    except Exception:
        logger.exception("Langkah dokumen %s gagal; langkah ini dilewati.", name)
        return None


OCR_NOT_INSTALLED_MESSAGE = (
    "Paket OCR (rapidocr, onnxruntime) belum terpasang di environment backend yang sedang berjalan. "
    "Jalankan: python -m pip install -r backend\\requirements.txt di virtual environment yang dipakai backend."
)
from backend.engine.table_extraction.form_headers import agree_on_form_headers
from backend.engine.table_extraction.smart_review import (
    aggregate_smart_review_summaries,
    build_smart_review_summary,
)
from backend.engine.table_extraction.pipeline import (
    _build_page_visual_review_issues,
    _build_region_review_issues,
)
from backend.engine.page_classifier import classify_page_source
from backend.engine.pdfjs_native import (
    extract_grid_table,
    inspect_with_pdfjs,
    page_native_text,
)
from backend.engine.table_extractor import extract_tables_from_page, classify_table_regions
from backend.runtime.resource_scheduler import scheduler

logger = logging.getLogger(__name__)


def get_parser_status() -> dict[str, str | bool]:
    ready = ocr_dependencies_available()
    return {
        "ready": True,
        "engine": "PyMuPDF + RapidOCR (ONNX Runtime)",
        "ocr_ready": ready,
        "message": (
            "Native PDF extraction and scan-page OCR are available."
            if ready else
            "Native PDF extraction is available, but OCR dependencies are not installed in this environment."
        ),
    }


def _header_echo_contamination_score(table: dict[str, Any]) -> int:
    """Count body-cell lines that look like leaked source header labels.

    This is intentionally a quality signal, not a content filter. A PDF.js
    candidate may replace an equally complete native source-grid candidate
    only when its row/column coverage is no worse and it has fewer header
    echoes in the body cells.
    """
    headers = [str(value or "").strip() for value in (table.get("headers") or [])]
    if not headers:
        return 0

    normalized_headers = [re.sub(r"[^a-z0-9]+", "", value.casefold()) for value in headers]
    header_words = {
        word
        for value in headers
        for word in re.findall(r"[a-z0-9]+", value.casefold())
        if len(word) >= 2
    }
    punctuation_headers = {value.casefold() for value in headers if value and not re.search(r"[a-z0-9]", value, re.I)}
    score = 0
    for row in (table.get("rows") or []):
        if not isinstance(row, (list, tuple)):
            continue
        for cell in row:
            text = str(cell or "").strip()
            if not text:
                continue
            for line in text.splitlines():
                candidate = line.strip()
                if not candidate:
                    continue
                key = re.sub(r"[^a-z0-9]+", "", candidate.casefold())
                if key and key in {value for value in normalized_headers if value}:
                    score += 2
                    continue
                if not key and candidate.casefold() in punctuation_headers:
                    score += 2
                    continue
                words = set(re.findall(r"[a-z0-9]+", candidate.casefold()))
                # A short line containing multiple independent header labels
                # is a strong sign that two stacked/adjacent headers leaked
                # into one body cell (e.g. "UoM Qty"). A single common word
                # in a natural description is not enough to penalize it.
                if len(candidate) <= 32 and len(words & header_words) >= 2:
                    score += 1
    return score


def _merge_pdfjs_grid_candidate(
    table_result: dict[str, Any],
    fast_table: dict[str, Any],
    page_number: int,
) -> dict[str, Any]:
    """Keep the PDF.js grid result without discarding other tables on the page.

    The native extractor remains authoritative for page-level table discovery.
    The PDF.js candidate may replace only a geometrically overlapping source
    table; otherwise it is retained as an additional data-table candidate.
    Non-source and structurally non-tabular regions are never published.
    """
    tables = list(table_result.get("tables") or [])
    fast_bbox = fast_table.get("source_bbox")

    def valid_bbox(value: Any) -> tuple[float, float, float, float] | None:
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            return None
        try:
            box = tuple(float(part) for part in value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not all(math.isfinite(part) for part in box):
            return None
        if box[2] <= box[0] or box[3] <= box[1]:
            return None
        return box  # type: ignore[return-value]

    fast_box = valid_bbox(fast_bbox)
    overlaps: list[tuple[float, int]] = []
    if fast_box is not None:
        fx0, fy0, fx1, fy1 = fast_box
        fast_area = (fx1 - fx0) * (fy1 - fy0)
        for index, candidate in enumerate(tables):
            if candidate.get("is_source_table") is False:
                continue
            candidate_box = valid_bbox(candidate.get("source_bbox"))
            if candidate_box is None:
                continue
            cx0, cy0, cx1, cy1 = candidate_box
            intersection_width = max(0.0, min(fx1, cx1) - max(fx0, cx0))
            intersection_height = max(0.0, min(fy1, cy1) - max(fy0, cy0))
            intersection = intersection_width * intersection_height
            candidate_area = (cx1 - cx0) * (cy1 - cy0)
            smaller_area = min(fast_area, candidate_area)
            overlap_ratio = intersection / smaller_area if smaller_area > 0 else 0.0
            if overlap_ratio >= 0.50:
                overlaps.append((overlap_ratio, index))

    fast_table = dict(fast_table)
    fast_table["source_page"] = page_number
    if overlaps:
        _overlap, target_index = max(overlaps, key=lambda item: item[0])
        existing = tables[target_index]
        fast_rows = int(fast_table.get("row_count") or 0)
        existing_rows = int(existing.get("row_count") or 0)
        fast_columns = int(fast_table.get("column_count") or 0)
        existing_columns = int(existing.get("column_count") or 0)
        # The native source-grid route remains authoritative when PDF.js has
        # fewer rows/columns (notably alternating label/value document forms).
        # When both candidates describe the same complete grid, however, a
        # PDF.js candidate may be preferred if its body contains fewer leaked
        # header labels. This addresses mixed native discovery where a header
        # echo can be attached to the first item cell despite a clean fast-grid
        # reconstruction of the same physical table.
        same_complete_shape = (
            fast_rows == existing_rows
            and fast_columns == existing_columns
            and fast_rows > 0
        )

        def row_identity_sequence(table: dict[str, Any]) -> list[str]:
            identities: list[str] = []
            for row in (table.get("rows") or []):
                if not isinstance(row, (list, tuple)) or not row:
                    return []
                first_cell = str(row[0] or "").strip()
                # A native line-item candidate can have a header echo joined
                # to the identifier (for example, "173\n#"). Compare the
                # leading source token only; do not normalize arbitrary text
                # elsewhere in the row.
                leading_line = next(
                    (part.strip() for part in first_cell.splitlines() if part.strip()),
                    "",
                )
                if not leading_line:
                    return []
                identities.append(re.sub(r"\s+", " ", leading_line).casefold())
            return identities

        same_row_identity = (
            same_complete_shape
            and row_identity_sequence(fast_table)
            and row_identity_sequence(fast_table) == row_identity_sequence(existing)
        )
        # Both native page discovery and PDF.js may classify an item table as
        # `item_table` / `line_items`. Do not restrict the equal-shape quality
        # comparison to `source_grid`: that silently keeps header echoes when
        # the native candidate already has the item-table role. Physical bbox
        # overlap, equal row/column shape, and identical row identifiers prove
        # that the candidates describe the same source rows. In that case the
        # cleaner cell-geometry candidate may be preferred.
        cleaner_same_shape = (
            same_row_identity
            and _header_echo_contamination_score(fast_table)
            < _header_echo_contamination_score(existing)
        )
        fast_is_better = (
            bool(fast_table.get("header_detected"))
            and fast_rows >= existing_rows
            and fast_columns >= max(1, existing_columns)
            and (
                not bool(existing.get("header_detected"))
                or fast_rows > existing_rows
                or fast_columns > existing_columns
                or cleaner_same_shape
            )
        )
        if fast_is_better:
            tables[target_index] = fast_table
    else:
        tables.append(fast_table)

    previous_region_summary = dict(table_result.get("region_classification") or {})
    previous_review_candidates = list(table_result.get("region_review_candidates") or [])
    previous_document_forms = list(table_result.get("region_document_forms") or [])
    previous_non_table_candidates = list(table_result.get("region_non_table_candidates") or [])

    source_tables = [table for table in tables if table.get("is_source_table") is not False]
    region_classification = classify_table_regions(source_tables)
    source_tables = region_classification["physical_tables"]
    for index, table in enumerate(source_tables, start=1):
        table["table_index"] = index
        table["source_page"] = page_number

    # Public output is strictly source data tables. Never fall back to
    # presentation/metadata tables when filtering leaves no valid data table.
    table_result["tables"] = source_tables
    table_result["source_table_count"] = len(source_tables)
    table_result["region_classification"] = {
        "candidate_count": max(
            int(previous_region_summary.get("candidate_count") or 0),
            int(region_classification["summary"]["candidate_count"]),
        ),
        "physical_table_count": len(source_tables),
        "document_form_region_count": max(
            int(previous_region_summary.get("document_form_region_count") or 0),
            len(previous_document_forms) + len(region_classification["document_form_regions"]),
        ),
        "non_table_region_count": len(previous_non_table_candidates) + len(region_classification["non_table_regions"]),
        "review_candidate_count": len(previous_review_candidates) + len(region_classification["review_candidates"]),
    }
    table_result["region_review_candidates"] = previous_review_candidates + region_classification["review_candidates"]
    table_result["region_document_forms"] = previous_document_forms + region_classification["document_form_regions"]
    table_result["region_non_table_candidates"] = previous_non_table_candidates + region_classification["non_table_regions"]
    if source_tables:
        table_result["status"] = "table_found"
    elif table_result.get("status") not in {"ocr_pending", "ocr_failed", "detection_error", "blank_page", "rotated_page"}:
        table_result["status"] = "no_table_detected"
    if "pdfjs_source_grid" not in table_result.setdefault("methods_attempted", []):
        table_result["methods_attempted"].append("pdfjs_source_grid")
    return table_result


def _page_image_coverage(
    page: Any,
    image_count: int,
    image_info: list[dict[str, Any]] | None = None,
) -> float:
    """Calculate the union coverage of embedded image rectangles on a page."""
    page_rect = page.rect
    page_area = max(1.0, float(page_rect.width) * float(page_rect.height))
    if image_info is None:
        try:
            image_info = page.get_image_info(xrefs=True)
        except Exception:
            return 0.0

    # get_image_info can report the same pattern/shading bbox hundreds of
    # thousands of times. Exact duplicate rectangles do not change a union's
    # area, so keep one copy before the sweep. Do not round coordinates here:
    # near-equal placements may represent distinct geometry.
    rectangles: set[tuple[float, float, float, float]] = set()
    for item in image_info:
        bbox = item.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        try:
            rect = pymupdf.Rect(bbox)
            rotation_matrix = getattr(page, "rotation_matrix", None)
            if rotation_matrix is not None and int(getattr(page, "rotation", 0) or 0) % 360:
                rect = rect * rotation_matrix
            rect &= page_rect
        except Exception:
            continue
        if rect.is_empty or rect.is_infinite or rect.width <= 0 or rect.height <= 0:
            continue
        rectangles.add((float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)))

    if not rectangles:
        return 0.0

    # Sweep vertical slabs and union their y-intervals, avoiding double-counting
    # overlapping image layers (e.g. MRC scan PDFs).
    x_edges = sorted({edge for rect in rectangles for edge in (rect[0], rect[2])})
    union_area = 0.0
    for x0, x1 in zip(x_edges, x_edges[1:]):
        if x1 <= x0:
            continue
        midpoint = (x0 + x1) / 2.0
        intervals = sorted(
            (rect[1], rect[3]) for rect in rectangles
            if rect[0] < midpoint < rect[2]
        )
        if not intervals:
            continue
        covered_y = 0.0
        current_start, current_end = intervals[0]
        for y0, y1 in intervals[1:]:
            if y0 <= current_end:
                current_end = max(current_end, y1)
            else:
                covered_y += current_end - current_start
                current_start, current_end = y0, y1
        covered_y += current_end - current_start
        union_area += (x1 - x0) * covered_y

    return max(0.0, min(1.0, union_area / page_area))


def _page_text_image_overlap(
    page: Any,
    image_info: list[dict[str, Any]],
) -> float | None:
    """Measure how much native text is positioned over embedded image areas."""
    # Avoid adding another linear pass over pathological pages whose content
    # streams expand to hundreds of thousands of repeated image placements.
    if not image_info or len(image_info) > 2_000:
        return None
    page_rect = page.rect
    rotation_matrix = getattr(page, "rotation_matrix", None)
    rotated = rotation_matrix is not None and bool(int(getattr(page, "rotation", 0) or 0) % 360)
    image_rectangles: set[tuple[float, float, float, float]] = set()
    for item in image_info:
        bbox = item.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        try:
            rect = pymupdf.Rect(bbox)
            if rotated:
                rect = rect * rotation_matrix
            rect &= page_rect
        except Exception:
            continue
        if rect.is_empty or rect.is_infinite or rect.width <= 0 or rect.height <= 0:
            continue
        image_rectangles.add((float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)))
    if not image_rectangles:
        return None

    try:
        words = page.get_text("words", sort=True)
    except Exception:
        return None
    text_centers: list[tuple[float, float]] = []
    for word in words:
        if len(word) < 5 or not str(word[4]).strip():
            continue
        try:
            x0, y0, x1, y1 = (float(value) for value in word[:4])
        except (TypeError, ValueError, OverflowError):
            continue
        if x1 > x0 and y1 > y0:
            word_rect = pymupdf.Rect(x0, y0, x1, y1)
            if rotated:
                word_rect = word_rect * rotation_matrix
            text_centers.append((
                (float(word_rect.x0) + float(word_rect.x1)) / 2.0,
                (float(word_rect.y0) + float(word_rect.y1)) / 2.0,
            ))
    if not text_centers:
        return None

    overlapping = sum(
        any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in image_rectangles)
        for x, y in text_centers
    )
    return overlapping / len(text_centers)


def _page_image_info_for_classification(page: Any) -> tuple[int, list[dict[str, Any]]]:
    """Avoid expanding vector patterns/shadings as hundreds of thousands of images.

    ``get_image_info`` can report painted pattern/shading instances as image-info
    entries even when the page has no embedded raster image. Resource inspection
    is authoritative when it succeeds. When it fails, retain an uncertain image
    signal without materializing an unbounded image-info fallback. Pages with
    confirmed image resources or inline images retain the bbox-based path.
    """
    try:
        image_resources = page.get_images(full=True)
    except Exception:
        image_resources = None

    # A failed resource lookup is not evidence that hundreds of thousands of
    # painted image-info entries are real raster images. PyMuPDF can expand
    # vector patterns/shadings into enormous image-info lists on some PDFs.
    # When resource enumeration itself fails, retain an "image may exist"
    # signal but do not materialize the unbounded fallback list. This avoids
    # falsely classifying a hidden-text scan as purely digital while keeping
    # the failure path bounded.
    if image_resources is None:
        return 1, []

    if not image_resources:
        inline_images = _page_contains_inline_image(page)
        if inline_images is False:
            return 0, []
        if inline_images is None:
            return 1, []
        # Inline images are not XObject resources, so preserve their source
        # rectangles for hidden-text-layer scan classification.
        try:
            image_info = page.get_image_info(xrefs=False)
        except Exception:
            return 1, []
        return max(1, len(image_info)), image_info

    try:
        image_info = page.get_image_info(xrefs=False)
    except Exception:
        return len(image_resources), []

    return len(image_resources), image_info


def _page_contains_inline_image(page: Any) -> bool | None:
    """Detect painted image operations without scanning PDF text bytes for ``BI``.

    A raw-byte regex is not a valid PDF operator parser: the token ``BI`` can
    appear inside literal text strings (for example, a catalog description),
    causing vector-only pages to be misclassified as inline-image pages. The
    MuPDF bbox log reports actual paint operations and distinguishes
    ``fill-image`` from text, paths, and shadings.

    ``None`` means the bbox log could not be inspected; callers retain a
    conservative uncertain-image signal without expanding an unbounded
    get_image_info() list.
    """
    try:
        for entry in page.get_bboxlog():
            if not isinstance(entry, (list, tuple)) or not entry:
                continue
            operation = str(entry[0]).casefold()
            if operation.startswith("fill-image"):
                return True
        return False
    except Exception:
        return None


def _has_usable_table_headers(table: dict[str, Any]) -> bool:
    """Whether a table has enough plausible source-derived column labels."""
    headers = table.get("headers")
    if not isinstance(headers, list):
        return False
    cleaned = [str(value).strip() for value in headers]
    column_count = int(table.get("column_count") or len(cleaned) or 0)
    if column_count < 2 or len(cleaned) != column_count:
        return False
    nonempty = [value for value in cleaned if value]
    if len(nonempty) < 2:
        return False
    combined = " ".join(nonempty).casefold()
    if any(marker in combined for marker in ("@", "email", "e-mail", "phone", "telephone", "fax", "http://", "https://")):
        return False
    if len(combined) > 150:
        return False
    return True


def _header_cell_key(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).casefold()


def _header_reads_like_data_row(table: dict[str, Any], previous: dict[str, Any]) -> bool:
    """Whether a continuation table's header cells are really a data row.

    The previous page's table has the same number of columns and a usable
    header. No current "header" cell shares a word with the previous label of
    its column, and at
    least two of its cells (half of the filled ones) look like the data in
    their own column: a number in a numeric column, or a value that occurs in
    that column's rows more than once (units, packaging and the like).
    """
    headers = [str(value or "").strip() for value in table.get("headers") or []]
    previous_headers = [str(value or "").strip() for value in previous.get("headers") or []]
    if len(headers) != len(previous_headers):
        return False
    if [_header_cell_key(h) for h in headers] == [_header_cell_key(h) for h in previous_headers]:
        return False
    rows = [row for row in table.get("rows") or [] if isinstance(row, (list, tuple))]
    if len(rows) < 3:
        return False
    numeric = re.compile(r"[-+(]?\d[\d.,/ ]*\)?")
    filled = data_like = 0
    for column, value in enumerate(headers):
        if not value:
            continue
        filled += 1
        # A word shared with the previous page's label of the same column is
        # header evidence (for example "Qty" under "Qty.").
        if set(re.findall(r"[a-z]{2,}", previous_headers[column].casefold())) & set(re.findall(r"[a-z]{2,}", value.casefold())):
            return False
        column_values = [
            str(row[column] or "").strip() for row in rows
            if column < len(row) and str(row[column] or "").strip()
        ]
        if not column_values:
            continue
        numeric_share = sum(bool(numeric.fullmatch(item)) for item in column_values) / len(column_values)
        key = _header_cell_key(value)
        repeats = sum(_header_cell_key(item) == key for item in column_values)
        if (numeric.fullmatch(value) and numeric_share >= 0.6) or repeats >= 2:
            data_like += 1
    return data_like >= 2 and data_like * 2 >= filled


def _keep_demoted_header_as_context(table: dict[str, Any]) -> None:
    """Keep the text of a header that was really a data row, flagged for review.

    The row is shown above the table as a reviewable line instead of being
    re-inserted, so every row-indexed structure (evidence, review items) stays
    aligned with the rows the page extraction produced.
    """
    text = " | ".join(str(value).strip() for value in table.get("headers") or [] if str(value or "").strip())
    if not text:
        return
    table.setdefault("context_rows", []).insert(0, {
        "type": "possible_section_heading",
        "cells": [str(value or "") for value in table.get("headers") or []],
        "text": text,
        "source_bbox": table.get("header_source_bbox"),
        "review_required": True,
        "reason": "header_read_from_data_row",
    })
    table["review_required"] = True
    table.setdefault("review_issues", []).append({
        "code": "header_read_from_data_row",
        "message": (
            "Baris pertama halaman ini sempat terbaca sebagai judul kolom. Judul kolom "
            "diambil dari halaman sebelumnya; periksa baris yang ditandai di atas tabel."
        ),
    })
    for key in ("header_ocr_data", "header_ocr_diagnostics", "header_review_flags", "header_source_bbox", "header_source_bboxes"):
        table.pop(key, None)


def _inherit_continuation_table_headers(pages: list[dict[str, Any]]) -> None:
    """Reuse prior source headers on a headerless continuation table page.

    Native and OCR-derived continuation tables with the same number of columns
    are considered. Header labels are copied from the immediately preceding page;
    their bounding boxes are not copied because the header is not physically
    present on the continuation page.
    """
    for index in range(1, len(pages)):
        current_page = pages[index]
        previous_page = pages[index - 1]
        page_height = float(current_page.get("_page_height") or 0.0)
        if not page_height:
            continue

        for table in current_page.get("tables", []):
            if table.get("table_role") != "line_items":
                continue
            columns = int(table.get("column_count") or 0)
            if columns < 2:
                continue
            suspect_header = False
            if _has_usable_table_headers(table):
                # v2.22: a "header" read from the first data row of a
                # headerless continuation page is not a header. It is checked
                # against the previous page's header below.
                prior_headers = [
                    prior for prior in previous_page.get("tables", [])
                    if prior.get("table_role") in {"line_items", "repeated_header_evidence"}
                    and int(prior.get("column_count") or 0) == columns
                    and _has_usable_table_headers(prior)
                ]
                if not prior_headers or not _header_reads_like_data_row(table, prior_headers[-1]):
                    continue
                suspect_header = True

            source_bbox = table.get("source_bbox")
            if isinstance(source_bbox, (list, tuple)) and len(source_bbox) == 4:
                # A continuation table should begin in the upper portion of the
                # next page, not in a footer or a separate later table region.
                if float(source_bbox[1]) > page_height * 0.40:
                    continue

            previous_candidates = [
                prior for prior in previous_page.get("tables", [])
                if prior.get("table_role") in {"line_items", "repeated_header_evidence"}
                and int(prior.get("column_count") or 0) == columns
                and _has_usable_table_headers(prior)
            ]
            if not previous_candidates:
                continue

            source = previous_candidates[-1]
            headers = [str(value).strip() for value in source.get("headers", [])]
            if suspect_header:
                _keep_demoted_header_as_context(table)
            table["headers"] = headers
            table["header_rows"] = [headers]
            table["header_cells"] = [
                {
                    "row": 0,
                    "column": column,
                    "text": label,
                    "rowspan": 1,
                    "colspan": 1,
                    "source_bbox": None,
                }
                for column, label in enumerate(headers)
            ]
            table["header_source"] = "inherited_from_previous_page"
            table["header_source_page"] = previous_page.get("page_number")
            table["header_detected"] = False
            table["header_inherited"] = True


def _inherit_continuation_table_titles(pages: list[dict[str, Any]]) -> None:
    """A table continued from the previous page keeps that table's printed title.

    Only when the continuation has no title of its own, starts in the upper
    part of its page, has the same number of columns as the last table of the
    previous page, and either inherited that table's header or prints the same
    header. The title text is the previous page's printed caption; it is marked
    ``continued`` so the interface can say so.
    """
    def header_key(table: dict[str, Any]) -> tuple[str, ...]:
        return tuple(re.sub(r"\s+", " ", str(value or "")).strip().casefold() for value in table.get("headers") or [])

    for index in range(1, len(pages)):
        tables = [t for t in pages[index].get("tables", []) if isinstance(t, dict)]
        previous = [t for t in pages[index - 1].get("tables", []) if isinstance(t, dict)]
        if not tables or not previous:
            continue
        first, last = tables[0], previous[-1]
        if first.get("table_title") or not last.get("table_title"):
            continue
        page_height = float(pages[index].get("_page_height") or 0.0)
        box = first.get("source_bbox")
        if page_height and isinstance(box, (list, tuple)) and len(box) == 4 and float(box[1]) > page_height * 0.40:
            continue
        if int(first.get("column_count") or 0) != int(last.get("column_count") or 0):
            continue
        same_header = any(header_key(first)) and header_key(first) == header_key(last)
        if not (first.get("header_inherited") or same_header):
            continue
        first["table_title"] = last["table_title"]
        first["table_title_source"] = "continued"
        first["table_title_page"] = pages[index - 1].get("page_number")


def _link_continued_tables(pages: list[dict[str, Any]]) -> None:
    """Mark tables that continue across pages as one logical table (v2.22).

    The last data table of a page and the first data table of the next page
    form one table when they have the same number of columns, the later one
    begins in the upper part of its page, and it either inherited the earlier
    table's header or printed the same header again. Chains may run over many
    pages. Every member gets ``continuation_group`` so views and exports can
    show the whole table once, with its header once, while each page keeps its
    own part for side-by-side checking against the source page.
    """
    def data_tables(page: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            table for table in page.get("tables", [])
            if isinstance(table, dict)
            and table.get("table_role") == "line_items"
            and table.get("is_data_table", True) is not False
            and isinstance(table.get("rows"), list) and table.get("rows")
        ]

    def header_key(table: dict[str, Any]) -> tuple[str, ...]:
        return tuple(_header_cell_key(value) for value in table.get("headers") or [])

    def continues(previous_index: int, previous: dict[str, Any], index: int, first: dict[str, Any]) -> bool:
        if previous_index != index - 1:
            return False
        page_height = float(pages[index].get("_page_height") or 0.0)
        box = first.get("source_bbox")
        if page_height and isinstance(box, (list, tuple)) and len(box) == 4 and float(box[1]) > page_height * 0.40:
            return False
        columns = int(first.get("column_count") or 0)
        if columns < 2 or columns != int(previous.get("column_count") or 0):
            return False
        previous_page_number = int(pages[previous_index].get("page_number") or previous_index + 1)
        inherited = bool(first.get("header_inherited")) and int(first.get("header_source_page") or 0) == previous_page_number
        same_header = any(header_key(first)) and header_key(first) == header_key(previous)
        return inherited or same_header

    chains: list[list[tuple[int, dict[str, Any]]]] = []
    current: list[tuple[int, dict[str, Any]]] = []
    for index, page in enumerate(pages):
        tables = data_tables(page)
        if tables and current and current[-1][0] == index - 1:
            _take_columns_of(current[-1][1], tables[0])
        if not tables:
            if len(current) > 1:
                chains.append(current)
            current = []
            continue
        first = tables[0]
        if current and continues(current[-1][0], current[-1][1], index, first):
            current.append((index, first))
            if len(tables) == 1:
                continue
            chains.append(current)
        elif len(current) > 1:
            chains.append(current)
        current = [(index, tables[-1])]
    if len(current) > 1:
        chains.append(current)

    for chain in chains:
        first_page = int(pages[chain[0][0]].get("page_number") or chain[0][0] + 1)
        group_pages = [int(pages[index].get("page_number") or index + 1) for index, _table in chain]
        # A sheet with only the end of a description adds no item (v2.42).
        total_rows = sum(
            len(table.get("rows") or []) - (1 if table.get("continues_previous_row") else 0) for _index, table in chain
        )
        group_id = f"lanjutan-{first_page}-{int(chain[0][1].get('table_index') or 1)}"
        for position, (_index, table) in enumerate(chain):
            table["continuation_group"] = {
                "id": group_id,
                "position": position,
                "count": len(chain),
                "pages": group_pages,
                "first_page": first_page,
                "total_rows": total_rows,
            }
    _link_text_continued_from_previous_page(pages, chains)


def _link_text_continued_from_previous_page(
    pages: list[dict[str, Any]], chains: list[list[tuple[int, dict[str, Any]]]],
) -> None:
    """Tie the text above the first item of a page to the item it finishes (v2.42).

    A long description breaks at the page edge and goes on under the header of
    the next page, before the first item there. Each page keeps what is
    printed on it, so it can still be compared side by side; the text only
    gets a pointer to the last row of the previous page. Views show it as such
    and the export of the whole document joins it to that item.

    One loose line can also be a heading ("SPARE PARTS"). It is joined only
    when something says the item goes on: a "carried forward" note, a second
    line, a last line that is visibly unfinished, or a line at the usual line
    distance in a list whose items take several lines and that shows no
    headings of its own anywhere. A line set in bold is always a heading.
    """
    from backend.engine.table_extraction.open_rows import is_carry_note

    def goes_on(previous: dict[str, Any], context: dict[str, Any], lines: int, headed: bool, wraps: bool) -> bool:
        if context.get("stands_apart"):
            return False
        if previous.get("carries_forward") or any(
            isinstance(item, dict) and item.get("type") in {"post_table_context", "table_footer_text"}
            and is_carry_note(item.get("text"))
            for item in previous.get("context_rows") or []
        ):
            return True
        text = str(context.get("text") or "").strip()
        column = context.get("column_index")
        rows = previous.get("rows") or []
        cell = str(rows[-1][column] if rows and isinstance(column, int) and 0 <= column < len(rows[-1]) else "").strip()
        if not text or not re.search(r"[A-Za-zÀ-ž]", cell):
            return False
        unfinished = cell.endswith(("-", ",", "/", "&", "+", ":", "(")) or cell.count("(") > cell.count(")")
        if lines >= 2 or unfinished or text[:1].islower():
            return True
        if context.get("keeps_item_spacing") and (headed or wraps):
            # The headings of this list, if there are any, stand apart from
            # the items. This line does not.
            return True
        # "OFFER: ..." is one line, but other items carry the same label
        # inside their text, so it belongs to an item here as well.
        label = re.match(r"[^\W\d_][\w /.&-]{1,24}?\s*:", text)
        if label is None:
            return False
        wanted = re.sub(r"\s+", " ", label.group(0)).casefold()
        carrying = sum(
            wanted in re.sub(r"\s+", " ", str(row[column] if column < len(row) else "")).casefold()
            for row in rows
        )
        return carrying >= 2

    previous_of: dict[int, tuple[int, dict[str, Any], bool, bool, set[str]]] = {}
    for chain in chains:
        contexts = [
            context for _index, table in chain for context in table.get("context_rows") or [] if isinstance(context, dict)
        ]
        headed = any(context.get("section_between_items") or context.get("stands_apart") for context in contexts)
        items = sum(int(table.get("item_count") or 0) for _index, table in chain)
        long_items = sum(int(table.get("items_on_several_lines") or 0) for _index, table in chain)
        wraps = items >= 4 and long_items >= items * 0.4
        # A line printed above the first item of several pages is a banner.
        seen: dict[str, int] = {}
        for context in contexts:
            if context.get("type") == "text_above_first_item" or context.get("above_first_item"):
                key = re.sub(r"\s+", " ", str(context.get("text") or "")).strip().casefold()
                seen[key] = seen.get(key, 0) + 1
        repeated = {key for key, count in seen.items() if count > 1}
        for (index, previous), (_next_index, current) in zip(chain, chain[1:]):
            previous_of[id(current)] = (int(pages[index].get("page_number") or index + 1), previous, headed, wraps, repeated)
    for page in pages:
        unproven: list[dict[str, Any]] = []
        for table in page.get("tables") or []:
            if not isinstance(table, dict):
                continue
            page_number, previous, headed, wraps, repeated = previous_of.get(id(table), (None, None, False, False, set()))
            pointer = None
            if previous is not None and previous.get("rows"):
                pointer = {
                    "page_number": page_number,
                    "table_index": previous.get("table_index"),
                    "row_index": len(previous["rows"]) - 1,
                }
            if table.get("needs_previous_page") and not (pointer and _finishes_description_of(previous, table)):
                unproven.append(table)
                continue
            if table.get("continues_previous_row"):
                table["continues_previous_row"] = pointer or True
            above = table.pop("text_above_values", None)
            if pointer and above and previous.get("values_on_first_line"):
                _split_text_above_values(table, above)
            leading = [
                context for context in table.get("context_rows") or []
                if isinstance(context, dict)
                and (context.get("type") == "text_above_first_item" or context.get("above_first_item"))
            ]
            for context in leading:
                lines = [line for line in str(context.get("text") or "").splitlines() if line.strip()]
                count = max(int(context.get("line_count") or 0), len(lines))
                banner = re.sub(r"\s+", " ", str(context.get("text") or "")).strip().casefold() in repeated
                if (
                    pointer and not banner and context.get("column_index") is not None
                    and goes_on(previous, context, count, headed, wraps)
                ):
                    context["type"] = "previous_page_continuation"
                    context["text"] = " ".join(line.strip() for line in lines)
                    context["cells"] = [context["text"]]
                    context["continues"] = pointer
                    context.pop("review_required", None)
                elif context.get("type") == "text_above_first_item":
                    context["type"] = "section_context"
        if unproven:
            _drop_tables(page, unproven)


def _take_columns_of(previous: dict[str, Any], table: dict[str, Any]) -> None:
    """Use the previous page's columns on a sheet that has no item of its own (v2.42).

    Two labels printed close together are read as one ("CTN NO PART NUMBER"),
    and only items show that they are two columns. The words of the header are
    the same, so the header is the same.
    """
    headers = [str(value or "") for value in previous.get("headers") or []]
    own = [str(value or "") for value in table.get("headers") or []]
    if (
        not table.get("needs_previous_page") or len(own) == len(headers) or not any(headers)
        or "".join(map(_header_cell_key, own)) != "".join(map(_header_cell_key, headers))
    ):
        return
    text = next((value for value in table["rows"][0] if value), "")
    box = next((cell for cell in (table.get("cell_source_bboxes") or [[]])[0] if cell), None)
    count = len(headers)
    table.update({
        "headers": headers,
        "header_rows": [list(headers)],
        "header_cells": [
            {"row": 0, "column": index, "text": label, "rowspan": 1, "colspan": 1, "source_bbox": None}
            for index, label in enumerate(headers)
        ],
        "column_count": count,
        "rows": [[text, *[""] * (count - 1)]],
        "cell_source_bboxes": [[box, *[None] * (count - 1)]],
    })
    for key in ("cell_confidence", "cell_word_evidence", "cell_ocr_data", "cell_review_flags"):
        table.pop(key, None)


def _finishes_description_of(previous: dict[str, Any], table: dict[str, Any]) -> bool:
    """The loose lines start exactly under a description of the page before.

    The header labels alone do not tell the column: a centred label stands far
    from the text below it. The descriptions of the previous page do.
    """
    box = (table.get("row_source_bboxes") or [None])[0]
    if not box:
        return False
    starts: dict[int, list[float]] = {}
    for evidence in previous.get("row_continuation_evidence") or []:
        for entry in evidence or []:
            if isinstance(entry, dict) and entry.get("source_bbox") and entry.get("column_index") is not None:
                starts.setdefault(int(entry["column_index"]), []).append(float(entry["source_bbox"][0]))
    for row, cells in zip(previous.get("rows") or [], previous.get("cell_source_bboxes") or []):
        for column, cell in enumerate(cells or []):
            if cell and re.search(r"[A-Za-zÀ-ž]{3,}", str(row[column] if column < len(row) else "")):
                starts.setdefault(column, []).append(float(cell[0]))
    for column, lane in enumerate(previous.get("observed_data_lanes") or []):
        starts.setdefault(column, []).append(float(lane))
    distances = {column: abs(statistics.median(lefts) - float(box[0])) for column, lefts in starts.items()}
    values = table["rows"][0]
    column = min(distances, key=distances.get, default=None)
    if column is None or distances[column] > 6.0 or column >= len(values):
        return False
    filled = next((index for index, value in enumerate(values) if value), column)
    if filled != column:
        values[filled], values[column] = values[column], values[filled]
        for key in ("cell_source_bboxes", "cell_confidence", "cell_word_evidence", "cell_ocr_data"):
            record = (table.get(key) or [None])[0]
            if isinstance(record, list) and max(filled, column) < len(record):
                record[filled], record[column] = record[column], record[filled]
    return True


def _drop_tables(page: dict[str, Any], unwanted: list[dict[str, Any]]) -> None:
    """Remove tables from a finished page and keep its counts right."""
    gone = {id(table) for table in unwanted}
    page["tables"] = [table for table in page.get("tables") or [] if id(table) not in gone]
    for index, table in enumerate(page["tables"], start=1):
        table["table_index"] = index
    page["source_table_count"] = max(0, int(page.get("source_table_count") or 0) - len(gone))
    page["data_table_count"] = max(0, int(page.get("data_table_count") or 0) - len(gone))
    if not page["tables"] and page.get("table_extraction_status") == "table_found":
        page["table_extraction_status"] = "no_table_detected"


def _split_text_above_values(table: dict[str, Any], above: dict[str, Any]) -> None:
    """Take the lines above a page's only item out of its description.

    They were left in place because one item does not show where its text
    starts. The previous page of the same table prints the values of every
    item beside its first line, so these lines finish the item before it.
    """
    row_index, column = above["row_index"], above["column_index"]
    rows = table.get("rows") or []
    if row_index >= len(rows) or column >= len(rows[row_index]):
        return
    cell = str(rows[row_index][column] or "")
    wanted = re.sub(r"\s+", "", above["text"]).casefold()
    position = matched = 0
    while position < len(cell) and matched < len(wanted):
        if not cell[position].isspace():
            if cell[position].casefold() != wanted[matched]:
                return
            matched += 1
        position += 1
    rest = cell[position:].strip()
    if matched < len(wanted) or not rest:
        return
    rows[row_index][column] = rest
    for key in ("row_source_bboxes", "cell_source_bboxes"):
        boxes = table.get(key) or []
        if row_index >= len(boxes) or not boxes[row_index]:
            continue
        for box in [boxes[row_index]] if key == "row_source_bboxes" else boxes[row_index]:
            if isinstance(box, list) and len(box) == 4 and box[1] < above["rest_top"] < box[3]:
                box[1] = above["rest_top"]
    table.setdefault("context_rows", []).append({
        "type": "text_above_first_item",
        "cells": [above["text"]],
        "text": above["text"],
        "column_index": column,
        "line_count": above["line_count"],
        "source_bbox": above["source_bbox"],
    })


def _normalized_financial_value(value: Any) -> str:
    """Normalize common thousands/decimal separators without equating 1,0 to 10."""
    text = re.sub(r"[^0-9,.-]", "", str(value or "")).strip()
    if not text or not re.search(r"\d", text):
        return ""
    negative = text.startswith("-") or (str(value or "").strip().startswith("(") and str(value or "").strip().endswith(")"))
    text = text.lstrip("+-")
    separators = [index for index, char in enumerate(text) if char in ",."]
    if not separators:
        digits = "".join(char for char in text if char.isdigit())
        return ("-" if negative else "") + digits
    if len(set(text[index] for index in separators)) > 1:
        last_separator = max(separators)
        fraction = re.sub(r"\D", "", text[last_separator + 1:])
        integer = re.sub(r"\D", "", text[:last_separator])
        if 1 <= len(fraction) <= 2:
            normalized = integer + "." + fraction
        else:
            normalized = re.sub(r"\D", "", text)
    elif len(separators) > 1:
        groups = re.split(r"[,.]", text)
        if groups and all(group.isdigit() for group in groups) and all(len(group) == 3 for group in groups[1:]):
            normalized = "".join(groups)
        else:
            last_separator = max(separators)
            integer = re.sub(r"\D", "", text[:last_separator])
            fraction = re.sub(r"\D", "", text[last_separator + 1:])
            normalized = integer + ("." + fraction if fraction else "")
    else:
        separator = separators[0]
        integer = re.sub(r"\D", "", text[:separator])
        fraction = re.sub(r"\D", "", text[separator + 1:])
        if len(fraction) == 3 and 1 <= len(integer) <= 3:
            normalized = integer + fraction
        else:
            normalized = integer + ("." + fraction if fraction else "")
    return ("-" if negative else "") + normalized


def _carry_forward_role(label: Any) -> str | None:
    text = re.sub(r"[^a-z0-9/]+", " ", str(label or "").casefold())
    text = re.sub(r"\s+", " ", text).strip()
    if re.search(r"\b(?:c\s*/\s*f|c\s*/\s*fwd|carry(?:ing)? forward|carried forward)\b", text):
        return "carry_forward"
    if re.search(r"\b(?:b\s*/\s*f|b\s*/\s*fwd|brought forward)\b", text):
        return "brought_forward"
    return None


def _link_cross_page_value_evidence(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Link adjacent-page carry/brought-forward candidates only on exact value match."""
    links: list[dict[str, Any]] = []
    for page_index in range(1, len(pages)):
        previous = pages[page_index - 1]
        current = pages[page_index]
        previous_items = previous.get("document_value_evidence") or []
        current_items = current.get("document_value_evidence") or []
        carries = [
            item for item in previous_items
            if isinstance(item, dict)
            and item.get("eligible_for_financial_summary", True) is not False
            and _carry_forward_role(item.get("label")) == "carry_forward"
        ]
        brought = [
            item for item in current_items
            if isinstance(item, dict)
            and item.get("eligible_for_financial_summary", True) is not False
            and _carry_forward_role(item.get("label")) == "brought_forward"
        ]
        for source in carries:
            source_value = _normalized_financial_value(source.get("value"))
            if not source_value:
                continue
            matches = [
                item for item in brought
                if _normalized_financial_value(item.get("value")) == source_value
            ]
            if len(matches) != 1:
                continue
            target = matches[0]
            link = {
                "link_id": f"carry-{source.get('evidence_id')}-{target.get('evidence_id')}",
                "relation": "same_value_carried_to_next_page",
                "from_page": source.get("source_page"),
                "to_page": target.get("source_page"),
                "from_evidence_id": source.get("evidence_id"),
                "to_evidence_id": target.get("evidence_id"),
                "source_value": source.get("value"),
                "target_value": target.get("value"),
                "value_match": True,
            }
            source["carry_forward_role"] = "carry_forward"
            target["carry_forward_role"] = "brought_forward"
            source["linked_evidence_id"] = target.get("evidence_id")
            target["linked_evidence_id"] = source.get("evidence_id")
            links.append(link)
    return links


def _repair_scanned_rows(pages: list[dict[str, Any]]) -> None:
    """v2.23 row repairs on scanned pages (see table_extraction/row_repair.py)."""
    from backend.engine.table_extraction.row_repair import (
        drop_context_inside_other_tables,
        merge_split_row_fragments,
        repair_numbered_cells,
    )

    for page in pages:
        tables = [table for table in page.get("tables") or [] if isinstance(table, dict)]
        if not page.get("ocr_applied") or not tables:
            continue
        drop_context_inside_other_tables(tables)
        for table in tables:
            if table.get("table_role") != "line_items":
                continue
            repair_numbered_cells(table)
            merge_split_row_fragments(table)


def _partial_result(
    pages: list[dict[str, Any]],
    page_contexts: list[dict[str, Any]],
    total_pages: int,
) -> dict[str, Any]:
    """The digital pages finished so far, plus placeholders for scan pages
    still in OCR (v2.23). Document-level passes run on a copy, so the final
    result is unaffected."""
    import copy

    finished = copy.deepcopy(pages)
    done = {int(page.get("page_number") or 0) for page in finished}
    for index, context in enumerate(page_contexts):
        number = index + 1
        if number in done:
            continue
        finished.append({
            "page_number": number,
            "source_candidate": context.get("source_candidate"),
            "image_count": int(context.get("image_count") or 0),
            "native_text_char_count": len(context.get("native_text") or ""),
            "has_extractable_text": False,
            "ocr_applied": False,
            "table_extraction_status": "ocr_processing",
            "tables": [],
            "source_table_count": 0,
            "data_table_count": 0,
            "page_review_issues": [],
            "smart_review_summary": {},
        })
    finished.sort(key=lambda page: int(page.get("page_number") or 0))
    _inherit_continuation_table_headers(finished)
    _inherit_continuation_table_titles(finished)
    _link_continued_tables(finished)
    for page in finished:
        page.pop("_page_height", None)
    return {
        "partial": True,
        "page_count": total_pages,
        "pages": finished,
        "pending_scan_pages": [page["page_number"] for page in finished if page.get("table_extraction_status") == "ocr_processing"],
    }


def _empty_table_result(status: str, error: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": status,
        "tables": [],
        "source_table_count": 0,
        "metadata_items": [],
        "metadata_groups": [],
        "key_value_group_count": 0,
        "document_metadata_table": None,
        "summary_items": [],
        "document_value_evidence": [],
        "repeated_header_evidence": [],
        "document_info_boxes": [],
        "methods_attempted": [],
        "methods_failed": [],
    }
    if error:
        result["error"] = error
    return result



def _area_selection_words(ocr_page: Any) -> list[list[Any]]:
    """OCR words as [text, x0, y0, x1, y1, confidence] on the page as the preview shows it.

    Word boxes are kept in a levelled frame for extraction; the shear is
    undone here, and a perspective-corrected page is mapped back, so a box
    drawn on the preview selects the words that are visibly inside it.
    """
    shear = float(getattr(ocr_page, "_shear_k", 0.0) or 0.0)
    texts: list[str] = []
    boxes: list[list[float]] = []
    scores: list[float | None] = []
    for item in getattr(ocr_page, "items", None) or []:
        try:
            text = str(item.get("text") or "").strip()
            x0, y0, x1, y1 = (float(item[key]) for key in ("x0", "y0", "x1", "y1"))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if not text:
            continue
        try:
            score = round(float(item.get("confidence")), 3)
        except (TypeError, ValueError):
            score = None
        # OCR returns text segments ("2 sets ¥"); split them into words with
        # positions in proportion to their characters, so column lines can
        # fall between words of one segment.
        width = max(0.0, x1 - x0)
        unit = width / max(1, len(text))
        offset = 0
        for part in text.split(" "):
            if part:
                left = x0 + offset * unit
                right = x0 + (offset + len(part)) * unit
                shift = shear * (left + right) / 2.0
                texts.append(part)
                boxes.append([left, y0 + shift, right, y1 + shift])
                scores.append(score)
            offset += len(part) + 1
    matrix = getattr(ocr_page, "perspective_matrix", None)
    if matrix and boxes:
        try:
            boxes = map_rectified_geometry({"bboxes": boxes}, matrix, int(getattr(ocr_page, "_dpi", 150)))["bboxes"]
        except Exception:
            return []
    return [
        [text, round(box[0], 1), round(box[1], 1), round(box[2], 1), round(box[3], 1), score]
        for text, box, score in zip(texts, boxes, scores)
    ]

def inspect_pdf(
    pdf_bytes: bytes,
    *,
    run_ocr: bool = True,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    cache_namespace: str | None = None,
    partial_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Inspect PDF pages; use native extraction for digital pages and OCR for scans.

    With run_ocr=False the digital pages are extracted immediately and scan pages
    are returned as ``ocr_pending`` without running OCR, so the UI can show the
    digital result first and request OCR separately.
    """
    if not pdf_bytes:
        raise ValueError("File PDF kosong.")

    def report_progress(
        phase: str,
        *,
        completed_pages: int = 0,
        total_pages: int | None = None,
        current_page: int | None = None,
        status: str = "processing",
        failed_pages: int = 0,
        progress_percent: int | None = None,
        page_stage: str | None = None,
        route: str | None = None,
        work_units_completed: int | None = None,
        work_units_total: int | None = None,
        ocr_pages_processed: int | None = None,
        ocr_pages_total: int | None = None,
    ) -> None:
        if progress_callback is None:
            return
        try:
            payload = {
                "phase": phase,
                "status": status,
                "completed_pages": completed_pages,
                "total_pages": total_pages,
                "current_page": current_page,
                "failed_pages": failed_pages,
            }
            if progress_percent is not None:
                payload["progress_percent"] = max(0, min(100, int(progress_percent)))
            if page_stage is not None:
                payload["page_stage"] = str(page_stage)
            if route is not None:
                payload["route"] = str(route)
            if work_units_completed is not None:
                payload["work_units_completed"] = max(0, int(work_units_completed))
            if work_units_total is not None:
                payload["work_units_total"] = max(0, int(work_units_total))
            if ocr_pages_processed is not None:
                payload["ocr_pages_processed"] = max(0, int(ocr_pages_processed))
            if ocr_pages_total is not None:
                payload["ocr_pages_total"] = max(0, int(ocr_pages_total))
            progress_callback(payload)
        except Exception:
            # Progress reporting is observational; its failures must not alter
            # PDF extraction or the returned table data.
            return

    report_progress("reading_pdf", progress_percent=1)
    document_digest = hashlib.sha256(pdf_bytes).hexdigest()
    document_cache_key: str | None = (
        hashlib.sha256(f"{cache_namespace}|{document_digest}".encode("utf-8")).hexdigest()
        if cache_namespace else document_digest
    )
    pdfjs_pages: list[dict[str, Any]] | None = None

    ocr_executor: ThreadPoolExecutor | None = None
    page_contexts: list[dict[str, Any]] = []
    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("File tidak dapat dibaca sebagai PDF yang valid.") from exc

    try:
        if document.needs_pass:
            raise ValueError("PDF dilindungi kata sandi dan belum dapat dibaca.")
        if len(document) == 0:
            raise ValueError("PDF tidak memiliki halaman.")

        total_pages = len(document)
        if settings.max_pdf_pages and total_pages > settings.max_pdf_pages:
            raise ValueError(
                f"PDF memiliki {total_pages} halaman, melebihi batas {settings.max_pdf_pages} "
                "halaman per dokumen. Pisahkan PDF atau naikkan MAX_PDF_PAGES di server."
            )
        report_progress("classifying_page", total_pages=total_pages, progress_percent=2)

        pages: list[dict[str, Any]] = []
        ocr_pages_attempted = 0
        ocr_pages_completed = 0
        ocr_pages_failed = 0
        ocr_pages_pending = 0
        total_native_tables = 0

        ocr_ready = run_ocr and ocr_dependencies_available()
        pending_ocr: list[int] = []
        ocr_inference_finished = 0
        ocr_inference_failed = 0
        # A resource-admission timeout is document-wide: do not make every
        # remaining scan page wait through the same timeout serially.
        ocr_admission_blocked_error: str | None = None
        completed_work_units = 0
        total_work_units = 0

        # Classify on this thread because PyMuPDF page objects are not sent to
        # workers. OCR render/preparation follows after page routing is known.
        for page_index, page in enumerate(document):
            page_started = time.perf_counter()
            report_progress(
                "classifying_page",
                completed_pages=page_index + 1,
                total_pages=total_pages,
                current_page=page_index + 1,
                progress_percent=2 + round((page_index + 1) * 8 / max(1, total_pages)),
            )
            stage_started = time.perf_counter()
            # Classify with PyMuPDF first. PDF.js source geometry is collected
            # only after scan/native routing is known, so scan pages do not pay
            # the cost of constructing a full PDF.js operator list.
            native_text = page.get_text("text", sort=True).strip()
            native_text_seconds = time.perf_counter() - stage_started
            has_text = bool(native_text)
            stage_started = time.perf_counter()
            # Use resource enumeration first: it avoids expanding PDF vector
            # patterns/shadings into massive repeated image-info entry lists.
            # Actual raster pages still use the unchanged bbox coverage logic.
            image_count, image_info = _page_image_info_for_classification(page)
            image_coverage = _page_image_coverage(page, image_count, image_info)
            text_image_overlap = (
                _page_text_image_overlap(page, image_info)
                if has_text and image_count > 0
                else None
            )
            image_info_coverage_seconds = time.perf_counter() - stage_started
            stage_started = time.perf_counter()
            source_candidate = classify_page_source(
                has_extractable_text=has_text,
                image_count=image_count,
                image_coverage=image_coverage,
                text_image_overlap=text_image_overlap,
            )
            classification_seconds = time.perf_counter() - stage_started

            use_ocr = (
                not has_text
                or source_candidate in {"scan_candidate", "scan_with_text_layer"}
            )

            context: dict[str, Any] = {
                "page": page, "page_started": page_started,
                "native_text": native_text,
                "native_text_seconds": native_text_seconds,
                "image_count": image_count,
                "image_info": image_info,
                "image_coverage": image_coverage,
                "image_info_coverage_seconds": image_info_coverage_seconds,
                "classification_seconds": classification_seconds,
                "source_candidate": source_candidate, "use_ocr": use_ocr,
                "pdfjs_page": None,
                "ocr_prepared": None, "ocr_future": None,
                "ocr_result": None, "ocr_prepare_error": None,
                "ocr_prepare_seconds": 0.0,
            }
            page_contexts.append(context)

        initially_ocr_pages = (
            sum(1 for context in page_contexts if context["use_ocr"])
            if run_ocr else 0
        )
        operator_page_numbers = [
            index + 1 for index, context in enumerate(page_contexts)
            if not context["use_ocr"]
        ]
        # PDF.js text content is read for every page, but operator lists are
        # expanded only for the pages that PyMuPDF initially routed as native.
        # The text-only fallback may still recover a digital text layer that
        # PyMuPDF did not expose, without paying the vector-operator cost.
        pdfjs_estimated_total = total_pages * 3 + initially_ocr_pages * 2 + 1
        completed_work_units = total_pages  # page classification is complete

        report_progress(
            "native_analysis",
            total_pages=total_pages,
            current_page=1,
            progress_percent=min(99, round(completed_work_units * 100 / max(1, pdfjs_estimated_total))),
            work_units_completed=completed_work_units,
            work_units_total=pdfjs_estimated_total,
        )

        def report_pdfjs_page(completed: int, _selected_total: int, page_number: int) -> None:
            nonlocal completed_work_units
            completed_work_units = total_pages + completed
            report_progress(
                "native_analysis",
                total_pages=total_pages,
                current_page=page_number,
                progress_percent=min(99, round(completed_work_units * 100 / max(1, pdfjs_estimated_total))),
                work_units_completed=completed_work_units,
                work_units_total=pdfjs_estimated_total,
            )

        pdfjs_started = time.perf_counter()
        pdfjs_result = inspect_with_pdfjs(
            pdf_bytes,
            page_numbers=operator_page_numbers,
            progress_callback=report_pdfjs_page,
        )
        pdfjs_inspection_seconds = time.perf_counter() - pdfjs_started
        if pdfjs_result is not None:
            pdfjs_pages = pdfjs_result[0]
            for page_index, context in enumerate(page_contexts):
                if page_index >= len(pdfjs_pages):
                    continue
                page_pdfjs = pdfjs_pages[page_index]
                if not page_pdfjs:
                    continue
                context["pdfjs_page"] = page_pdfjs
                pdfjs_text = page_native_text(page_pdfjs)
                native_text = pdfjs_text or context["native_text"]
                if native_text:
                    context["native_text"] = native_text
                    page = context["page"]
                    image_count = context["image_count"]
                    image_info = context.get("image_info") or []
                    text_image_overlap = (
                        _page_text_image_overlap(page, image_info)
                        if image_count > 0 else None
                    )
                    source_candidate = classify_page_source(
                        has_extractable_text=True,
                        image_count=image_count,
                        image_coverage=context["image_coverage"],
                        text_image_overlap=text_image_overlap,
                    )
                    context["source_candidate"] = source_candidate
                    context["use_ocr"] = source_candidate in {
                        "scan_candidate", "scan_with_text_layer",
                    }
        else:
            # PyMuPDF remains the fallback when Node/PDF.js is not installed,
            # times out, or cannot parse this PDF.
            completed_work_units = total_pages * 2

        ocr_contexts = [
            (index, context) for index, context in enumerate(page_contexts)
            if context["use_ocr"]
        ]
        counted_ocr_pages = len(ocr_contexts) if run_ocr else 0
        native_contexts = [
            (index, context) for index, context in enumerate(page_contexts)
            if not context["use_ocr"]
        ]
        native_page_numbers = [index + 1 for index, _context in native_contexts]
        total_work_units = total_pages * 3 + counted_ocr_pages * 2 + 1
        # PDF.js text inspection is now complete for every page. The work
        # total is recalculated using the final routing after its text fallback.
        completed_work_units = total_pages * 2

        def current_progress_percent() -> int:
            if total_work_units <= 0:
                return 0
            return min(99, round(completed_work_units * 100 / total_work_units))

        report_progress(
            "preparing_ocr" if ocr_contexts and run_ocr else "reconstructing_tables",
            total_pages=total_pages,
            progress_percent=current_progress_percent(),
            work_units_completed=completed_work_units,
            work_units_total=total_work_units,
            ocr_pages_processed=ocr_inference_finished,
            ocr_pages_total=counted_ocr_pages,
        )

        def collect_ocr_result(page_index: int) -> None:
            nonlocal ocr_inference_finished, ocr_inference_failed
            nonlocal ocr_admission_blocked_error, completed_work_units
            context = page_contexts[page_index]
            report_progress(
                "ocr_inference",
                total_pages=total_pages,
                current_page=page_index + 1,
                progress_percent=current_progress_percent(),
                work_units_completed=completed_work_units,
                work_units_total=total_work_units,
                ocr_pages_processed=ocr_inference_finished,
                ocr_pages_total=counted_ocr_pages,
                failed_pages=ocr_inference_failed,
            )
            try:
                try:
                    context["ocr_result"] = context["ocr_future"].result()
                except (TimeoutError, OCRNoTextError):
                    raise
                except Exception as first_exc:
                    # v2.32: one more try for a passing fault (memory spike,
                    # the engine still loading); a real fault fails again.
                    logger.warning(
                        "OCR halaman %d gagal (%s); dicoba sekali lagi.",
                        page_index + 1, first_exc,
                    )
                    gc.collect()
                    time.sleep(0.5)
                    context["ocr_result"] = infer_prepared_ocr(context["ocr_prepared"])
            except OCRNoTextError as exc:
                # v2.32: no text at all. A blank page (the back of a sheet in
                # a duplex scan) is not a failure; a page with print OCR
                # cannot read is reported as such, with what to do.
                context["ocr_no_text"] = True
                context["ocr_blank_page"] = page_image_is_blank(
                    (context.get("ocr_prepared") or {}).get("table_image_bytes")
                )
                context["ocr_prepare_error"] = str(exc)[:500]
                if not context["ocr_blank_page"]:
                    ocr_inference_failed += 1
            except Exception as exc:
                context["ocr_prepare_error"] = str(exc)[:500]
                ocr_inference_failed += 1
                if isinstance(exc, TimeoutError):
                    ocr_admission_blocked_error = context["ocr_prepare_error"]
                    logger.error(
                        "OCR admission blocked for this document after page %d: %s",
                        page_index + 1, ocr_admission_blocked_error,
                    )
            finally:
                discard_prepared_ocr(context.get("ocr_prepared"))
                context["ocr_future"] = None
            ocr_inference_finished += 1
            completed_work_units += 1
            report_progress(
                "ocr_inference",
                total_pages=total_pages,
                current_page=page_index + 1,
                progress_percent=current_progress_percent(),
                work_units_completed=completed_work_units,
                work_units_total=total_work_units,
                ocr_pages_processed=ocr_inference_finished,
                ocr_pages_total=counted_ocr_pages,
                failed_pages=ocr_inference_failed,
            )

        def extract_page(page_index: int, context: dict[str, Any]) -> None:
            nonlocal ocr_pages_failed, ocr_pages_attempted, ocr_pages_pending
            nonlocal ocr_pages_completed, total_native_tables, completed_work_units
            report_progress(
                "extracting_page",
                completed_pages=len(pages),
                total_pages=total_pages,
                current_page=page_index + 1,
                progress_percent=current_progress_percent(),
                page_stage="starting",
                route="scan" if context["use_ocr"] else "native",
                work_units_completed=completed_work_units,
                work_units_total=total_work_units,
                ocr_pages_processed=ocr_inference_finished,
                ocr_pages_total=counted_ocr_pages,
            )
            page = context["page"]
            page_started = context["page_started"]
            native_text = context["native_text"]
            native_text_seconds = context["native_text_seconds"]
            image_count = context["image_count"]
            image_coverage = context["image_coverage"]
            image_info_coverage_seconds = context["image_info_coverage_seconds"]
            classification_seconds = context["classification_seconds"]
            source_candidate = context["source_candidate"]
            use_ocr = context["use_ocr"]
            ocr_applied = False
            ocr_word_count = 0
            ocr_words: list[list[Any]] = []
            ocr_elapsed_seconds: float | None = None
            ocr_inference_timing: float | None = None
            render_elapsed_seconds: float | None = None
            ocr_prepare_seconds = float(context.get("ocr_prepare_seconds", 0.0))
            ocr_dpi = int(context.get("ocr_dpi", 0) or 0)
            ocr_image_width = int(
                (context.get("ocr_prepared") or {}).get("image_width", 0) or 0
            )
            ocr_image_height = int(
                (context.get("ocr_prepared") or {}).get("image_height", 0) or 0
            )
            ocr_queue_wait_seconds = 0.0
            deskew_elapsed_seconds = 0.0
            stamp_detection_elapsed_seconds = 0.0
            ocr_cache_hit = False
            deskew_angle_degrees = 0.0
            perspective_corrected = False
            table_timings: dict[str, float] = {}
            ocr_error: str | None = None
            page_extraction_started = time.perf_counter()
            reset_ocr_crop_diagnostics()

            if use_ocr and not run_ocr:
                ocr_pages_pending += 1
                table_result = _empty_table_result("ocr_pending")
            elif use_ocr and not ocr_dependencies_available():
                ocr_pages_attempted += 1
                ocr_pages_failed += 1
                ocr_error = OCR_NOT_INSTALLED_MESSAGE
                table_result = _empty_table_result("ocr_failed", ocr_error)
            elif use_ocr and context.get("ocr_no_text"):
                ocr_pages_attempted += 1
                if context.get("ocr_blank_page") and getattr(document, "is_repaired", False):
                    # A "blank" page in a damaged file is an image that could
                    # not be decoded, not an empty sheet.
                    ocr_pages_failed += 1
                    ocr_error = DAMAGED_PAGE_MESSAGE
                    table_result = _empty_table_result("ocr_failed", ocr_error)
                elif context.get("ocr_blank_page"):
                    ocr_pages_completed += 1
                    ocr_applied = True
                    table_result = _empty_table_result("blank_page")
                else:
                    ocr_pages_failed += 1
                    ocr_error = OCR_NO_TEXT_MESSAGE
                    table_result = _empty_table_result("ocr_failed", ocr_error)
                discard_prepared_ocr(context.get("ocr_prepared"))
            elif use_ocr:
                ocr_pages_attempted += 1
                try:
                    if context["ocr_prepare_error"]:
                        raise RuntimeError(context["ocr_prepare_error"])
                    prepared = context["ocr_prepared"]
                    ocr_result = context["ocr_result"]
                    if prepared is None or ocr_result is None:
                        raise RuntimeError("OCR halaman tidak menghasilkan hasil inferensi.")
                    ocr_page = build_ocr_page_proxy(page, prepared, ocr_result)
                    render_elapsed_seconds = getattr(ocr_page, "render_elapsed_seconds", 0.0)
                    ocr_queue_wait_seconds = float(
                        ocr_result.get("queue_wait_seconds", 0.0) or 0.0
                    )
                    deskew_elapsed_seconds = float(
                        prepared.get("deskew_elapsed", 0.0) or 0.0
                    )
                    stamp_detection_elapsed_seconds = float(
                        prepared.get("stamp_detection_elapsed", 0.0) or 0.0
                    )
                    ocr_cache_hit = bool(getattr(ocr_page, "ocr_cache_hit", False))
                    deskew_angle_degrees = float(getattr(ocr_page, "deskew_angle_degrees", 0.0))
                    table_result = extract_tables_from_page(ocr_page, timing_metrics=table_timings)
                    if not table_result.get("tables") and page_text_is_turned(ocr_result.get("entries")):
                        # v2.32: the page lies on its side (a landscape sheet
                        # scanned upright). Say so instead of "no table".
                        raise _TurnedPageError(OCR_TURNED_PAGE_MESSAGE)
                    if getattr(ocr_page, "perspective_matrix", None):
                        # Extraction ran on the straightened paper; report every
                        # source box on the original page for highlights.
                        table_result = map_rectified_geometry(
                            table_result, ocr_page.perspective_matrix, int(getattr(ocr_page, "_dpi", 150))
                        )
                        perspective_corrected = True
                    ocr_applied = True
                    ocr_pages_completed += 1
                    ocr_word_count = ocr_page.ocr_word_count
                    ocr_words = _area_selection_words(ocr_page)
                    ocr_elapsed_seconds = ocr_page.ocr_elapsed_seconds
                    ocr_inference_timing = getattr(
                        ocr_page, "ocr_inference_elapsed_seconds", ocr_elapsed_seconds
                    )
                except _TurnedPageError as exc:
                    ocr_pages_failed += 1
                    ocr_error = str(exc)
                    table_result = _empty_table_result("rotated_page", ocr_error)
                except Exception as exc:
                    # v2.31.1: keep the traceback in the server log
                    # (docker compose logs backend) so the cause can be found.
                    logger.exception("OCR halaman %s gagal", page_index + 1)
                    ocr_pages_failed += 1
                    ocr_error = f"{type(exc).__name__}: {exc}"[:500]
                    table_result = _empty_table_result("ocr_failed", ocr_error)
                finally:
                    discard_prepared_ocr(context.get("ocr_prepared"))
            else:
                fast_table = (
                    extract_grid_table(context["pdfjs_page"])
                    if context.get("pdfjs_page") is not None else None
                )
                # Always run the page-level native extractor so it can discover
                # every distinct physical table. PDF.js is retained as a
                # high-confidence candidate, not as a one-table early return
                # that hides other tables on the same page.
                try:
                    table_result = extract_tables_from_page(page, timing_metrics=table_timings)
                    if fast_table is not None:
                        table_result = _merge_pdfjs_grid_candidate(
                            table_result, fast_table, page_index + 1
                        )
                except Exception as exc:
                    # v2.32: a digital page that cannot be analysed fails on
                    # its own; the other pages of the document still arrive.
                    logger.exception("Ekstraksi halaman %s gagal", page_index + 1)
                    table_result = _empty_table_result(
                        "detection_error", f"{type(exc).__name__}: {exc}"[:500]
                    )
                total_native_tables += int(
                    table_result.get("source_table_count", len(table_result.get("tables", [])))
                )

            # OCR-pending and OCR-failed pages still receive a visual warning
            # inspection. In those states no OCR-backed text association exists,
            # so detected colored regions are surfaced as candidates, not facts.
            if "page_review_issues" not in table_result:
                try:
                    visual_regions = get_page_stamp_regions(page)
                    page_review_issues = _build_page_visual_review_issues(
                        page,
                        visual_regions,
                        list(table_result.get("tables") or []),
                        include_unmatched=table_result.get("status") in {"ocr_pending", "ocr_failed"},
                    )
                    page_review_issues.extend(_build_region_review_issues(
                        page, list(table_result.get("region_review_candidates") or []),
                    ))
                except Exception:
                    # v2.32: stamp marking is a side channel; the tables stay.
                    logger.exception("Penandaan cap/area berwarna halaman %s gagal", page_index + 1)
                    visual_regions, page_review_issues = [], []
                table_result["page_visual_regions"] = visual_regions
                table_result["page_review_issues"] = page_review_issues
                table_result["smart_review_summary"] = build_smart_review_summary(
                    list(table_result.get("tables") or []),
                    page_review_issues=page_review_issues,
                )

            route = "scan" if use_ocr else "native"
            page_extraction_seconds = time.perf_counter() - page_extraction_started
            crop_ocr_diagnostics = take_ocr_crop_diagnostics()
            page_performance_metrics = {
                "native_text_seconds": round(float(native_text_seconds), 6),
                "image_info_coverage_seconds": round(float(image_info_coverage_seconds), 6),
                "classification_seconds": round(float(classification_seconds), 6),
                "native_table_detection_seconds": round(float(table_timings.get("native_table_detection_seconds", 0.0)), 6),
                "table_reconstruction_seconds": round(float(table_timings.get("table_reconstruction_seconds", 0.0)), 6),
                "validation_seconds": round(float(table_timings.get("validation_seconds", 0.0)), 6),
                "page_extraction_seconds": round(float(page_extraction_seconds), 6),
                "ocr_prepare_seconds": round(ocr_prepare_seconds, 6),
                "ocr_dpi": ocr_dpi,
                "ocr_image_width": ocr_image_width,
                "ocr_image_height": ocr_image_height,
                "ocr_render_seconds": round(float(render_elapsed_seconds or 0.0), 6),
                "ocr_inference_seconds": round(float(ocr_inference_timing or 0.0), 6),
                "ocr_queue_wait_seconds": round(ocr_queue_wait_seconds, 6),
                "ocr_deskew_seconds": round(deskew_elapsed_seconds, 6),
                "ocr_stamp_detection_seconds": round(stamp_detection_elapsed_seconds, 6),
            }
            page_performance_metrics.update({
                str(key): round(float(value), 6)
                for key, value in crop_ocr_diagnostics.items()
                if isinstance(value, (int, float))
            })
            # Include optional sub-stage timings emitted by the table pipeline
            # without changing the stable legacy metrics above.
            page_performance_metrics.update({
                str(key): round(float(value), 6)
                for key, value in table_timings.items()
                if isinstance(value, (int, float))
                and key not in page_performance_metrics
            })
            logger.info(
                "PDF page timing page=%d route=%s classification=%.6f native_text=%.6f "
                "image_info_coverage=%.6f native_table_detection=%.6f "
                "ocr_prepare=%.6f render=%.6f ocr_queue_wait=%.6f "
                "ocr_inference=%.6f deskew=%.6f stamp_detection=%.6f "
                "table_reconstruction=%.6f validation=%.6f "
                "crop_calls=%d crop_seconds=%.6f crop_inference_calls=%d "
                "crop_inference_seconds=%.6f ocr_dpi=%d raster=%dx%d "
                "header_calls=%d header_seconds=%.6f "
                "text_line_calls=%d text_line_seconds=%.6f "
                "stamp_crop_calls=%d stamp_crop_seconds=%.6f total=%.6f",
                page_index + 1, route, classification_seconds, native_text_seconds,
                image_info_coverage_seconds,
                table_timings.get("native_table_detection_seconds", 0.0),
                ocr_prepare_seconds, render_elapsed_seconds or 0.0,
                ocr_queue_wait_seconds, ocr_inference_timing or 0.0,
                deskew_elapsed_seconds, stamp_detection_elapsed_seconds,
                table_timings.get("table_reconstruction_seconds", 0.0),
                table_timings.get("validation_seconds", 0.0),
                int(sum(
                    float(value) for key, value in crop_ocr_diagnostics.items()
                    if key.endswith("_calls") and not key.endswith("_inference_calls")
                )),
                float(sum(
                    float(value) for key, value in crop_ocr_diagnostics.items()
                    if key.endswith("_seconds") and not key.endswith("_inference_seconds")
                )),
                int(sum(
                    float(value) for key, value in crop_ocr_diagnostics.items()
                    if key.endswith("_inference_calls")
                )),
                float(sum(
                    float(value) for key, value in crop_ocr_diagnostics.items()
                    if key.endswith("_inference_seconds")
                )),
                ocr_dpi, ocr_image_width, ocr_image_height,
                int(crop_ocr_diagnostics.get("header_calls", 0)),
                float(crop_ocr_diagnostics.get("header_seconds", 0.0)),
                int(crop_ocr_diagnostics.get("text_line_calls", 0)),
                float(crop_ocr_diagnostics.get("text_line_seconds", 0.0)),
                int(crop_ocr_diagnostics.get("stamp_numeric_calls", 0)),
                float(crop_ocr_diagnostics.get("stamp_numeric_seconds", 0.0)),
                time.perf_counter() - page_started,
            )

            pages.append({
                "page_number": page_index + 1,
                "_page_height": float(page.rect.height),
                "source_candidate": source_candidate,
                "image_coverage": round(image_coverage, 4),
                # ``has_text`` is assigned while classifying all pages above;
                # by this result-building loop it contains the last page's
                # value. Derive the flag from this page's own native text so
                # mixed/native pages are not misreported as scans.
                "has_extractable_text": bool(native_text),
                "native_text": native_text,
                "native_text_trusted": not use_ocr,
                "native_text_char_count": len(native_text),
                "image_count": image_count,
                "ocr_applied": ocr_applied,
                "ocr_word_count": ocr_word_count,
                # v2.38: the page's OCR words in page points, for "Pilih area
                # tabel" (the browser builds a table from the words in a box).
                "ocr_words": ocr_words,
                "ocr_elapsed_seconds": ocr_elapsed_seconds,
                "ocr_cache_hit": ocr_cache_hit,
                "deskew_angle_degrees": deskew_angle_degrees,
                "perspective_corrected": perspective_corrected,
                "ocr_error": ocr_error,
                "table_extraction_status": table_result.get("status", "detection_error"),
                "tables": table_result.get("tables", []),
                "page_visual_regions": table_result.get("page_visual_regions", []),
                "page_review_issues": table_result.get("page_review_issues", []),
                "smart_review_summary": table_result.get("smart_review_summary", {}),
                "source_table_count": int(table_result.get("source_table_count", len(table_result.get("tables", [])))),
                "data_table_count": int(table_result.get("data_table_count", sum(
                    1 for item in (table_result.get("tables") or [])
                    if item.get("is_data_table") is not False and int(item.get("row_count") or 0) > 0
                ))),
                "region_classification": table_result.get("region_classification", {}),
                "region_review_candidates": table_result.get("region_review_candidates", []),
                "region_document_forms": table_result.get("region_document_forms", []),
                "document_info_boxes": table_result.get("document_info_boxes", []),
                "region_non_table_candidates": table_result.get("region_non_table_candidates", []),
                # Legacy metadata/summary collections remain empty for API
                # compatibility. Positioned document-level value evidence is
                # exposed separately and never promoted to a line-item table.
                "metadata_items": [],
                "metadata_groups": [],
                "key_value_group_count": 0,
                "document_metadata_table": None,
                "summary_items": [],
                "document_value_evidence": table_result.get("document_value_evidence", []),
                "document_metric_evidence": table_result.get("document_metric_evidence", []),
                "repeated_header_evidence": table_result.get("repeated_header_evidence", []),
                "table_detection_methods": table_result.get("methods_attempted", []),
                "table_detection_methods_failed": table_result.get("methods_failed", []),
                "performance_metrics": page_performance_metrics,
            })

            completed_work_units += 1
            report_progress(
                "extracting_page",
                completed_pages=len(pages),
                total_pages=total_pages,
                current_page=page_index + 1,
                failed_pages=sum(
                    page_result.get("table_extraction_status") in {
                        "ocr_failed", "detection_error", "extraction_error", "rotated_page",
                    }
                    for page_result in pages
                ),
                progress_percent=current_progress_percent(),
                page_stage="completed",
                route="scan" if use_ocr else "native",
                work_units_completed=completed_work_units,
                work_units_total=total_work_units,
                ocr_pages_processed=ocr_inference_finished,
                ocr_pages_total=counted_ocr_pages,
            )


        extracted_pages: set[int] = set()

        def extract_pages(indices: list[int]) -> None:
            for page_index in indices:
                if page_index in extracted_pages:
                    continue
                extracted_pages.add(page_index)
                extract_page(page_index, page_contexts[page_index])

        native_indices = [index for index, _context in native_contexts]
        native_published = False

        def publish_native_pages() -> None:
            """v2.23: extract digital pages while OCR is still running and hand
            them to the caller at once, so they can be shown before the scan
            pages are done. Runs once, on the main thread."""
            nonlocal native_published
            if native_published:
                return
            native_published = True
            extract_pages(native_indices)
            if partial_callback is None or not native_indices:
                return
            try:
                partial_callback(_partial_result(pages, page_contexts, total_pages))
            except Exception:  # noqa: BLE001 - a preview must never break extraction
                logger.exception("Partial result for digital pages could not be published")

        if ocr_contexts and run_ocr and not ocr_ready:
            # Count each page's failed OCR attempt as completed work. The page
            # result below carries the explicit OCR-unavailable error state.
            ocr_inference_finished = counted_ocr_pages
            # Count both the preparation and inference units as completed when
            # OCR cannot run in this environment.
            completed_work_units += counted_ocr_pages * 2
            report_progress(
                "ocr_inference",
                total_pages=total_pages,
                progress_percent=current_progress_percent(),
                work_units_completed=completed_work_units,
                work_units_total=total_work_units,
                ocr_pages_processed=ocr_inference_finished,
                ocr_pages_total=counted_ocr_pages,
                failed_pages=counted_ocr_pages,
            )
        elif ocr_contexts and ocr_ready:
            # The pool is sized to the full hardware ceiling, not to this
            # document's share at start: when other documents finish, this one
            # grows back to the whole machine. Threads are created lazily. The
            # shared adaptive limiter remains the global admission gate, and the
            # pending window below follows the live per-document budget so
            # pages are not rasterized ahead while memory is tight.
            active_documents = max(1, scheduler.active_document_count())
            page_worker_budget = scheduler.page_worker_budget()
            ocr_capacity_ceiling = scheduler.ocr_capacity_ceiling()
            ocr_worker_count = max(1, int(ocr_capacity_ceiling))

            def current_pending_ocr_limit() -> int:
                live_budget = max(0, scheduler.page_worker_budget())
                return max(1, min(ocr_worker_count + 1, live_budget + 1))

            resource_snapshot = scheduler.snapshot()
            logger.info(
                "OCR scheduling scanned_pages=%d worker_pool=%d target_capacity=%d "
                "capacity_ceiling=%d intra_op_threads=%d active_documents=%d "
                "cpu_utilization=%s memory_available_mb=%s memory_total_mb=%s "
                "memory_per_inference_mb=%d slot_wait_timeout_seconds=%d",
                len(ocr_contexts), ocr_worker_count, page_worker_budget,
                ocr_capacity_ceiling, settings.ocr_intra_op_threads,
                active_documents,
                (
                    f"{resource_snapshot.cpu_percent:.1f}"
                    if resource_snapshot.cpu_percent is not None else "unknown"
                ),
                resource_snapshot.memory_available_mb,
                resource_snapshot.memory_total_mb,
                settings.ocr_memory_per_inference_mb,
                settings.ocr_slot_wait_timeout_seconds,
            )
            ocr_executor = ThreadPoolExecutor(
                max_workers=ocr_worker_count,
                thread_name_prefix="docuflow-page-ocr",
            )

            def collect_next_ocr_result() -> None:
                if not pending_ocr:
                    return
                # Prefer a finished page to avoid head-of-line blocking while
                # retaining a bounded preparation window and page-order output.
                completed_index = next(
                    (
                        index for index in pending_ocr
                        if page_contexts[index]["ocr_future"].done()
                    ),
                    pending_ocr[0],
                )
                pending_ocr.remove(completed_index)
                collect_ocr_result(completed_index)

            try:
                for page_index, context in ocr_contexts:
                    if ocr_admission_blocked_error is not None:
                        context["ocr_prepare_error"] = ocr_admission_blocked_error
                        ocr_inference_failed += 1
                        ocr_inference_finished += 1
                        completed_work_units += 2
                        report_progress(
                            "ocr_inference",
                            total_pages=total_pages,
                            current_page=page_index + 1,
                            progress_percent=current_progress_percent(),
                            work_units_completed=completed_work_units,
                            work_units_total=total_work_units,
                            ocr_pages_processed=ocr_inference_finished,
                            ocr_pages_total=counted_ocr_pages,
                            failed_pages=ocr_inference_failed,
                        )
                        continue
                    try:
                        prepare_started = time.perf_counter()
                        try:
                            ocr_dpi = resolve_ocr_dpi(
                                context["page"],
                                default_dpi=settings.ocr_dpi_default,
                                max_dpi=max(settings.ocr_dpi_default, settings.ocr_dpi_max),
                            )
                            try:
                                prepared = prepare_ocr_page(
                                    context["page"], dpi=ocr_dpi,
                                    cache_key=document_cache_key,
                                    page_number=page_index + 1,
                                )
                            except Exception as first_exc:
                                # v2.32: one more try for a passing fault.
                                logger.warning(
                                    "Persiapan OCR halaman %d gagal (%s); dicoba sekali lagi.",
                                    page_index + 1, first_exc,
                                )
                                gc.collect()
                                time.sleep(0.5)
                                prepared = prepare_ocr_page(
                                    context["page"], dpi=ocr_dpi,
                                    cache_key=document_cache_key,
                                    page_number=page_index + 1,
                                )
                        finally:
                            context["ocr_prepare_seconds"] = (
                                time.perf_counter() - prepare_started
                            )
                        context["ocr_prepared"] = prepared
                        context["ocr_dpi"] = int(prepared.get("dpi", ocr_dpi))
                        context["ocr_future"] = ocr_executor.submit(
                            infer_prepared_ocr, prepared
                        )
                        pending_ocr.append(page_index)
                        completed_work_units += 1  # page render/preparation completed
                        report_progress(
                            "preparing_ocr",
                            total_pages=total_pages,
                            current_page=page_index + 1,
                            progress_percent=current_progress_percent(),
                            work_units_completed=completed_work_units,
                            work_units_total=total_work_units,
                            ocr_pages_processed=ocr_inference_finished,
                            ocr_pages_total=counted_ocr_pages,
                            failed_pages=ocr_inference_failed,
                        )
                        if len(pending_ocr) >= current_pending_ocr_limit():
                            # The OCR workers are busy: extract the digital
                            # pages now instead of after every scan is read.
                            publish_native_pages()
                            collect_next_ocr_result()
                    except Exception as exc:
                        context["ocr_prepare_error"] = str(exc)[:500]
                        ocr_inference_failed += 1
                        # Preparation failed, so both its preparation and
                        # inference work units are terminal for this page.
                        completed_work_units += 2
                        ocr_inference_finished += 1
                        report_progress(
                            "ocr_inference",
                            total_pages=total_pages,
                            current_page=page_index + 1,
                            progress_percent=current_progress_percent(),
                            work_units_completed=completed_work_units,
                            work_units_total=total_work_units,
                            ocr_pages_processed=ocr_inference_finished,
                            ocr_pages_total=counted_ocr_pages,
                            failed_pages=ocr_inference_failed,
                        )
                publish_native_pages()
                while pending_ocr:
                    collect_next_ocr_result()
            finally:
                ocr_executor.shutdown(wait=True)
                ocr_executor = None

        report_progress(
            "reconstructing_tables",
            total_pages=total_pages,
            progress_percent=current_progress_percent(),
            work_units_completed=completed_work_units,
            work_units_total=total_work_units,
            ocr_pages_processed=ocr_inference_finished,
            ocr_pages_total=counted_ocr_pages,
        )

        extract_pages(list(range(len(page_contexts))))
        pages.sort(key=lambda page_result: int(page_result.get("page_number") or 0))
        _document_step("repair_scanned_rows", _repair_scanned_rows, pages)

        report_progress(
            "validating_tables",
            completed_pages=len(pages),
            total_pages=total_pages,
            failed_pages=sum(
                page_result.get("table_extraction_status") in {
                    "ocr_failed", "detection_error", "extraction_error", "rotated_page",
                }
                for page_result in pages
            ),
            progress_percent=current_progress_percent(),
            work_units_completed=completed_work_units,
            work_units_total=total_work_units,
            ocr_pages_processed=ocr_inference_finished,
            ocr_pages_total=counted_ocr_pages,
        )
        # v2.32: links between pages refine finished pages; a fault in one
        # of them is logged and skipped instead of failing the document.
        _document_step("inherit_continuation_table_headers", _inherit_continuation_table_headers, pages)
        _document_step("agree_on_form_headers", agree_on_form_headers, pages)
        _document_step("inherit_continuation_table_titles", _inherit_continuation_table_titles, pages)
        _document_step("link_continued_tables", _link_continued_tables, pages)
        carry_forward_links = _document_step(
            "link_cross_page_value_evidence", _link_cross_page_value_evidence, pages,
        ) or []
        for page in pages:
            page.pop("_page_height", None)

        total_tables = sum(int(page.get("source_table_count", len(page["tables"]))) for page in pages)
        total_data_tables = sum(int(page.get("data_table_count", 0)) for page in pages)
        total_document_value_evidence = sum(len(page.get("document_value_evidence") or []) for page in pages)
        total_document_metric_evidence = sum(len(page.get("document_metric_evidence") or []) for page in pages)
        total_summary_items = sum(len(page["summary_items"]) for page in pages)
        ocr_status = (
            "partial_failure" if ocr_pages_failed else
            "pending" if ocr_pages_pending else
            "completed" if ocr_pages_completed else
            "ready_no_scan_pages"
        )
        overall_status = (
            "partial_failure" if ocr_pages_failed else
            "ocr_pending" if ocr_pages_pending else
            "completed"
        )

        result = {
            "page_count": len(document),
            "pages": pages,
            "smart_review_summary": aggregate_smart_review_summaries(pages),
            "review_required": any(
                int((page.get("smart_review_summary") or {}).get("pending_count") or 0) > 0
                for page in pages
            ),
            "performance_metrics": {
                "native_text_seconds": round(sum(
                    float(context.get("native_text_seconds", 0.0))
                    for context in page_contexts
                ), 6),
                "image_info_coverage_seconds": round(sum(
                    float(context.get("image_info_coverage_seconds", 0.0))
                    for context in page_contexts
                ), 6),
                "classification_seconds": round(sum(
                    float(context.get("native_text_seconds", 0.0))
                    + float(context.get("image_info_coverage_seconds", 0.0))
                    + float(context.get("classification_seconds", 0.0))
                    for context in page_contexts
                ), 6),
                "pdfjs_inspection_seconds": round(float(pdfjs_inspection_seconds), 6),
                "page_extraction_seconds": round(sum(
                    float(page.get("performance_metrics", {}).get("page_extraction_seconds", 0.0))
                    for page in pages
                ), 6),
                "slowest_page_seconds": round(max((
                    float(page.get("performance_metrics", {}).get("page_extraction_seconds", 0.0))
                    for page in pages
                ), default=0.0), 6),
                "slowest_page_number": max(
                    pages,
                    key=lambda page: float(page.get("performance_metrics", {}).get("page_extraction_seconds", 0.0)),
                    default={},
                ).get("page_number"),
                "ocr_prepare_seconds": round(sum(
                    float(context.get("ocr_prepare_seconds", 0.0))
                    for context in page_contexts
                ), 6),
                "ocr_inference_seconds": round(sum(
                    float(page.get("performance_metrics", {}).get("ocr_inference_seconds", 0.0))
                    for page in pages
                ), 6),
                "ocr_queue_wait_seconds": round(sum(
                    float(page.get("performance_metrics", {}).get("ocr_queue_wait_seconds", 0.0))
                    for page in pages
                ), 6),
                "ocr_crop_recovery_seconds": round(sum(
                    float(page.get("performance_metrics", {}).get("text_line_seconds", 0.0))
                    + float(page.get("performance_metrics", {}).get("header_seconds", 0.0))
                    + float(page.get("performance_metrics", {}).get("stamp_numeric_seconds", 0.0))
                    for page in pages
                ), 6),
                "ocr_crop_inference_calls": int(sum(
                    int(page.get("performance_metrics", {}).get("text_line_inference_calls", 0))
                    + int(page.get("performance_metrics", {}).get("header_inference_calls", 0))
                    + int(page.get("performance_metrics", {}).get("stamp_numeric_inference_calls", 0))
                    for page in pages
                )),
            },
            # Preserve the old field for existing frontend callers; add an
            # accurately named total that includes OCR-derived source tables.
            "total_native_tables_detected": total_native_tables,
            "total_tables_detected": total_tables,
            "total_data_tables_detected": total_data_tables,
            "total_summary_items_detected": total_summary_items,
            "total_document_value_evidence": total_document_value_evidence,
            "total_document_metric_evidence": total_document_metric_evidence,
            "carry_forward_links": carry_forward_links,
            "scanned_pages_waiting_for_ocr": ocr_pages_pending,
            "scanned_pages_ocr_failed": ocr_pages_failed,
            "ocr_pages_attempted": ocr_pages_attempted,
            "ocr_pages_completed": ocr_pages_completed,
            "ocr_status": ocr_status,
            "table_extraction_status": overall_status,
            # v2.32: MuPDF had to rebuild a damaged or cut-off file. What it
            # could read is shown, but part of the document may be missing.
            "document_repaired": bool(getattr(document, "is_repaired", False)),
        }
        if result["document_repaired"]:
            result["document_warnings"] = [DAMAGED_PDF_MESSAGE]
        page_failures = sum(
            page.get("table_extraction_status") in {
                "ocr_failed", "detection_error", "extraction_error", "rotated_page",
            }
            for page in pages
        )
        report_progress(
            "completed" if page_failures == 0 else "failed",
            status="completed" if page_failures == 0 else "partial_failure",
            completed_pages=len(pages),
            total_pages=len(pages),
            failed_pages=page_failures,
            progress_percent=100,
            work_units_completed=total_work_units,
            work_units_total=total_work_units,
            ocr_pages_processed=ocr_inference_finished,
            ocr_pages_total=counted_ocr_pages,
        )
        return result
    finally:
        if ocr_executor is not None:
            ocr_executor.shutdown(wait=True, cancel_futures=True)
        for context in page_contexts:
            prepared = context.get("ocr_prepared")
            if prepared is not None:
                discard_prepared_ocr(prepared)
        document.close()
