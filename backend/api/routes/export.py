"""Excel export that mirrors the source table layout (see engine/layout_xlsx.py)."""
from __future__ import annotations

import json
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from backend.engine.book_xlsx import build_book_workbook
from backend.engine.hitung_xlsx import clean_checks
from backend.engine.layout_xlsx import build_layout_workbook
from backend.engine.snip_xlsx import build_snip_workbook
from backend.sessions.dependencies import require_browser_session_write
from backend.sessions.store import BrowserSession

router = APIRouter(tags=["export"])

_MAX_BODY_BYTES = 32 * 1024 * 1024
_MAX_PAGES = 1000
_MAX_TABLES = 2000
_MAX_CELLS = 500_000
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _safe_filename(value: Any, fallback: str = "docuflow.xlsx") -> str:
    name = re.sub(r"[^A-Za-z0-9 ._()\-]+", "_", str(value or "")).strip(" ._") or fallback
    if not name.lower().endswith(".xlsx"):
        name += ".xlsx"
    return name[:150]


def _validate(payload: Any) -> tuple[str, list[dict[str, Any]], str]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Format permintaan ekspor tidak valid.")
    pages = payload.get("pages")
    if not isinstance(pages, list) or not pages or len(pages) > _MAX_PAGES:
        raise HTTPException(status_code=400, detail="Tidak ada halaman/tabel untuk diekspor.")
    table_count = 0
    cell_count = 0
    clean_pages: list[dict[str, Any]] = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("tables", []), list):
            raise HTTPException(status_code=400, detail="Data halaman ekspor tidak valid.")
        tables = [table for table in page.get("tables", []) if isinstance(table, dict)]
        table_count += len(tables)
        for table in tables:
            rows = table.get("rows")
            if not isinstance(rows, list):
                raise HTTPException(status_code=400, detail="Baris tabel ekspor tidak valid.")
            table["rows"] = [
                list(row.values()) if isinstance(row, dict) else list(row) if isinstance(row, (list, tuple)) else []
                for row in rows
            ]
            cell_count += sum(len(row) for row in table["rows"])
        try:
            page_number = int(page.get("page_number") or 0) or len(clean_pages) + 1
        except (TypeError, ValueError):
            page_number = len(clean_pages) + 1
        info_boxes = [box for box in page.get("document_info_boxes") or [] if isinstance(box, dict)][:50]
        clean_pages.append({"page_number": page_number, "tables": tables, "document_info_boxes": info_boxes})
    if table_count == 0:
        raise HTTPException(status_code=400, detail="Tidak ada tabel untuk diekspor.")
    if table_count > _MAX_TABLES or cell_count > _MAX_CELLS:
        raise HTTPException(status_code=413, detail="Tabel terlalu besar untuk diekspor sekaligus.")
    source = str(payload.get("source_name") or "dokumen")[:200]
    return source, clean_pages, _safe_filename(payload.get("filename"), f"{source.rsplit('.', 1)[0]}.xlsx")


@router.post("/documents/export/xlsx")
async def export_layout_xlsx(
    request: Request,
    _session: BrowserSession = Depends(require_browser_session_write),
) -> Response:
    """Build the workbook from tables the browser already holds (including approved corrections)."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > _MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Data ekspor terlalu besar.")
    body = await request.body()
    if len(body) > _MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Data ekspor terlalu besar.")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Data ekspor bukan JSON yang valid.") from exc
    source, pages, filename = _validate(payload)
    content = build_layout_workbook({"pages": pages}, source_name=source, checks=clean_checks(payload.get("checks")))
    return Response(
        content=content,
        media_type=_XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


_MAX_SHEETS = 1000
_MAX_BLOCKS = 5000


def _row_refs(value: Any, length: int) -> list[list[Any] | None]:
    """v2.42: the (table key, table row) of each block row, for the Hitung formula columns."""
    if not isinstance(value, list):
        return []
    refs: list[list[Any] | None] = []
    for item in value[:length]:
        if (isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[0], str)
                and isinstance(item[1], int) and not isinstance(item[1], bool) and 0 <= item[1] < 1_000_000):
            refs.append([item[0][:80], item[1]])
        else:
            refs.append(None)
    return refs if any(refs) else []


def _validate_book(payload: Any) -> tuple[str, dict[str, Any], str]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Format permintaan ekspor tidak valid.")
    sheets = payload.get("sheets")
    if not isinstance(sheets, list) or not sheets or len(sheets) > _MAX_SHEETS:
        raise HTTPException(status_code=400, detail="Tidak ada sheet untuk diekspor.")
    block_count = 0
    cell_count = 0
    clean_sheets: list[dict[str, Any]] = []
    for sheet in sheets:
        if not isinstance(sheet, dict) or not isinstance(sheet.get("blocks", []), list):
            raise HTTPException(status_code=400, detail="Data sheet ekspor tidak valid.")
        blocks = []
        for block in sheet.get("blocks", []):
            if not isinstance(block, dict) or not isinstance(block.get("rows"), list):
                raise HTTPException(status_code=400, detail="Data tabel ekspor tidak valid.")
            header = block.get("header") if isinstance(block.get("header"), list) else []
            rows = [list(row) if isinstance(row, (list, tuple)) else [] for row in block["rows"]]
            cell_count += len(header) + sum(len(row) for row in rows)
            blocks.append({
                "title": str(block.get("title") or "")[:300],
                "subtitle": str(block.get("subtitle") or "")[:300],
                "header": header,
                "rows": rows,
                "row_refs": _row_refs(block.get("row_refs"), len(rows)),
            })
        block_count += len(blocks)
        clean_sheets.append({
            "name": str(sheet.get("name") or "")[:200],
            "heading": str(sheet.get("heading") or "")[:300],
            "info": str(sheet.get("info") or "")[:300],
            "blocks": blocks,
        })
    if block_count == 0:
        raise HTTPException(status_code=400, detail="Tidak ada tabel untuk diekspor.")
    if block_count > _MAX_BLOCKS or cell_count > _MAX_CELLS:
        raise HTTPException(
            status_code=413,
            detail="Hasil terlalu besar untuk satu file Excel. Ekspor per halaman atau gunakan CSV.",
        )
    contents = [entry for entry in payload.get("contents") or [] if isinstance(entry, dict)][: _MAX_SHEETS * 2]
    mode = "documents" if payload.get("mode") == "documents" else "pages"
    source = str(payload.get("source_name") or "dokumen")[:200]
    book = {"mode": mode, "sheets": clean_sheets, "contents": contents, "checks": clean_checks(payload.get("checks"))}
    return source, book, _safe_filename(payload.get("filename"), "docuflow-hasil.xlsx")


@router.post("/documents/export/workbook")
async def export_book_workbook(
    request: Request,
    _session: BrowserSession = Depends(require_browser_session_write),
) -> Response:
    """All pages (one sheet each) or all documents (one sheet each) in one workbook."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > _MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Data ekspor terlalu besar.")
    body = await request.body()
    if len(body) > _MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Data ekspor terlalu besar.")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Data ekspor bukan JSON yang valid.") from exc
    source, book, filename = _validate_book(payload)
    content = build_book_workbook(book, source_name=source)
    return Response(
        content=content,
        media_type=_XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


_MAX_SNIP_FIELDS = 100
_MAX_SNIP_DOCUMENTS = 2000
_MAX_SNIP_TABLES = 500


def _validate_snip(payload: Any) -> tuple[dict[str, Any], str]:
    """v2.40: the Snip session as the browser holds it."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Format permintaan ekspor tidak valid.")
    fields = payload.get("fields")
    documents = payload.get("documents")
    tables = payload.get("tables") or []
    if not isinstance(fields, list) or not isinstance(documents, list) or not isinstance(tables, list):
        raise HTTPException(status_code=400, detail="Data Snip tidak valid.")
    if not documents and not tables and not payload.get("checks"):
        raise HTTPException(status_code=400, detail="Belum ada dokumen atau table snip untuk diekspor.")
    if len(fields) > _MAX_SNIP_FIELDS or len(documents) > _MAX_SNIP_DOCUMENTS or len(tables) > _MAX_SNIP_TABLES:
        raise HTTPException(status_code=413, detail="Sesi Snip terlalu besar untuk satu file Excel.")
    clean_fields = [
        {"name": str(field.get("name") or "")[:200], "kind": str(field.get("kind") or "text")}
        for field in fields if isinstance(field, dict)
    ]
    cell_count = 0
    clean_documents = []
    for document in documents:
        if not isinstance(document, dict):
            raise HTTPException(status_code=400, detail="Data dokumen Snip tidak valid.")
        cells = document.get("cells") if isinstance(document.get("cells"), list) else []
        cells = [cell if isinstance(cell, dict) else None for cell in cells[: len(clean_fields)]]
        cell_count += len(cells)
        clean_documents.append({"name": str(document.get("name") or "")[:300], "cells": cells})
    clean_tables = []
    for table in tables:
        if not isinstance(table, dict) or not isinstance(table.get("rows"), list):
            raise HTTPException(status_code=400, detail="Data table snip tidak valid.")
        rows = [list(row) if isinstance(row, (list, tuple)) else [] for row in table["rows"]]
        headers = table.get("headers") if isinstance(table.get("headers"), list) else []
        cell_count += len(headers) + sum(len(row) for row in rows)
        clean_tables.append({
            "title": str(table.get("title") or "")[:100],
            "source": str(table.get("source") or "")[:300],
            "page": table.get("page") if isinstance(table.get("page"), int) else None,
            "headers": headers,
            "rows": rows,
        })
    if cell_count > _MAX_CELLS:
        raise HTTPException(status_code=413, detail="Sesi Snip terlalu besar untuk satu file Excel.")
    snip = {"fields": clean_fields, "documents": clean_documents, "tables": clean_tables, "checks": clean_checks(payload.get("checks"))}
    return snip, _safe_filename(payload.get("filename"), "snip.xlsx")


@router.post("/snips/export/xlsx")
async def export_snip_workbook(
    request: Request,
    _session: BrowserSession = Depends(require_browser_session_write),
) -> Response:
    """v2.40 Snip: a "Text snip" sheet (one row per document) and one sheet per Table snip."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > _MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Data ekspor terlalu besar.")
    body = await request.body()
    if len(body) > _MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Data ekspor terlalu besar.")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Data ekspor bukan JSON yang valid.") from exc
    snip, filename = _validate_snip(payload)
    content = build_snip_workbook(snip)
    return Response(
        content=content,
        media_type=_XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
