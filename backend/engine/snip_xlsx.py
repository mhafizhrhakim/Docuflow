"""Excel workbook for the Snip tab (v2.40).

Sheet "Text snip": one row per document, one column per field the user named.
Each value carries a cell comment saying where it came from ("Sumber: file,
halaman N"), so an auditor can trace it back without DocuFlow open.

* Angka columns are written as real numbers (currency and percent kept in the
  number format), so they can be summed in Excel straight away.
* Tanggal columns are written as Excel dates.
* Teks columns stay text; a value that looks like a formula stays text too.

Then one sheet per Table snip, in the same layout as the other exports.

The browser already read the numbers and dates (it shows the same reading in
its tooltips); they are checked again here before being written.
"""
from __future__ import annotations

import io
import math
import re
from datetime import date
from typing import Any

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, PatternFill
from openpyxl.utils import get_column_letter

from backend.engine.book_xlsx import HEADING_FONT, INFO_FONT, _write_sheet, safe_sheet_names
from backend.engine.hitung_xlsx import SHEET_NAME as CHECK_SHEET, write_pengecekan
from backend.engine.layout_xlsx import BORDER, HEADER_FILL, HEADER_FONT, neutralize_formulas

TEXT_SHEET = "Text snip"
LOW_FILL = PatternFill("solid", fgColor="FFF3C4")
SKIPPED_FILL = PatternFill("solid", fgColor="F4F6FA")
COMMENT_AUTHOR = "DocuFlow"
FIELD_KINDS = {"text", "date", "number"}
_CURRENCY = re.compile(r"^[A-Za-z$€£¥]{1,4}$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _text(value: Any, limit: int = 2000) -> str:
    return str(value if value is not None else "").replace("\r", "").strip()[:limit]


def _number(cell: dict[str, Any]) -> tuple[float | int, str] | None:
    """The number the browser read, re-checked, with its Excel format."""
    reading = cell.get("number")
    if not isinstance(reading, dict):
        return None
    value = reading.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    try:
        decimals = max(0, min(10, int(reading.get("decimals") or 0)))
    except (TypeError, ValueError):
        decimals = 0
    digits = f"{abs(value):.{decimals}f}".replace(".", "").lstrip("0")
    if len(digits) > 15:
        return None
    fraction = "." + "0" * decimals if decimals else ""
    if reading.get("percent"):
        return value / 100, f"0{fraction}%"
    currency = _text(reading.get("currency"), 8)
    body = f"#,##0{fraction}"
    if currency and _CURRENCY.match(currency):
        quoted = '"' + currency + ' "'
        body = f"{quoted}{body};-{quoted}{body}"
    return (int(value) if decimals == 0 and float(value).is_integer() else value), body


def _date(cell: dict[str, Any]) -> date | None:
    match = _ISO_DATE.match(_text(cell.get("date"), 10))
    if not match:
        return None
    try:
        return date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


def _source_note(document: str, cell: dict[str, Any]) -> str:
    page = cell.get("page")
    try:
        page = int(page) if page is not None else None
    except (TypeError, ValueError):
        page = None
    where = f"Sumber: {document}, halaman {page}" if page else f"Sumber: {document}"
    lines = [where]
    if cell.get("edited"):
        lines.append("Dikoreksi manual di DocuFlow")
    else:
        lines.append("Diambil dengan Text snip")
    if cell.get("low") and not cell.get("edited"):
        lines.append("OCR kurang yakin: cocokkan dengan PDF")
    return "\n".join(lines)


def _comment(text: str) -> Comment:
    comment = Comment(text, COMMENT_AUTHOR)
    comment.width = 260
    comment.height = 70
    return comment


def _write_text_sheet(ws, fields: list[dict[str, Any]], documents: list[dict[str, Any]]) -> None:
    ws["A1"] = "Text snip"
    ws["A1"].font = HEADING_FONT
    ws["A2"] = (
        f"{len(documents)} dokumen · {len(fields)} kolom. Arahkan kursor ke sel untuk melihat asal nilainya."
    )
    ws["A2"].font = INFO_FONT
    header_row = 4
    header = ["Dokumen"] + [_text(field.get("name"), 200) or f"Kolom {index + 1}" for index, field in enumerate(fields)]
    for column, label in enumerate(header, start=1):
        cell = ws.cell(row=header_row, column=column, value=label)
        cell.font, cell.fill, cell.border = HEADER_FONT, HEADER_FILL, BORDER
        cell.alignment = Alignment(wrap_text=True, vertical="center")

    widths = [max(12, min(48, len(label) + 4)) for label in header]
    row = header_row
    for document in documents:
        row += 1
        name = _text(document.get("name"), 300) or "dokumen"
        first = ws.cell(row=row, column=1, value=name)
        first.border = BORDER
        first.alignment = Alignment(vertical="top", wrap_text=True)
        widths[0] = max(widths[0], min(48, len(name) + 2))
        cells = document.get("cells") if isinstance(document.get("cells"), list) else []
        for index, field in enumerate(fields):
            column = index + 2
            value = cells[index] if index < len(cells) and isinstance(cells[index], dict) else None
            target = ws.cell(row=row, column=column)
            target.border = BORDER
            target.alignment = Alignment(vertical="top", wrap_text=True)
            if value is None:
                continue
            if value.get("skipped"):
                target.fill = SKIPPED_FILL
                target.comment = _comment(f"Dilewati di Text snip: isian ini tidak ada di {name}.")
                continue
            text = _text(value.get("text"))
            if not text:
                continue
            kind = field.get("kind")
            written: Any = text
            if kind == "number":
                number = _number(value)
                if number:
                    written = number[0]
                    target.number_format = number[1]
                    target.alignment = Alignment(horizontal="right", vertical="top")
            elif kind == "date":
                parsed = _date(value)
                if parsed:
                    written = parsed
                    target.number_format = "d mmm yyyy"
            target.value = written
            if isinstance(written, str):
                # A value read from a document is never a formula.
                target.data_type = "s"
            if value.get("low") and not value.get("edited"):
                target.fill = LOW_FILL
            target.comment = _comment(_source_note(name, value))
            widths[column - 1] = max(widths[column - 1], min(48, len(text) + 3))

    for column, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(column)].width = width
    ws.freeze_panes = ws.cell(row=header_row + 1, column=2)
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape" if len(header) > 5 else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def build_snip_workbook(snip: dict[str, Any]) -> bytes:
    """``snip`` = {fields: [{name, kind}], documents: [{name, cells: [...]}], tables: [...]}."""
    fields = [field for field in snip.get("fields") or [] if isinstance(field, dict)]
    documents = [document for document in snip.get("documents") or [] if isinstance(document, dict)]
    tables = [table for table in snip.get("tables") or [] if isinstance(table, dict)]
    for field in fields:
        if field.get("kind") not in FIELD_KINDS:
            field["kind"] = "text"

    checks = [check for check in snip.get("checks") or [] if isinstance(check, dict)]
    wanted = ([TEXT_SHEET] if documents else []) + [_text(table.get("title"), 100) or "Table snip" for table in tables]
    names = safe_sheet_names(wanted + ([CHECK_SHEET] if checks else []))
    check_name = names.pop() if checks else None
    wb = Workbook()
    first = wb.active
    sheets_made = 0
    if documents:
        first.title = names[0]
        _write_text_sheet(first, fields, documents)
        sheets_made += 1
    table_names = names[1:] if documents else names
    for table, name in zip(tables, table_names):
        ws = first if sheets_made == 0 else wb.create_sheet(name)
        if sheets_made == 0:
            ws.title = name
        sheets_made += 1
        source = _text(table.get("source"), 300)
        page = table.get("page")
        where = f"{source}, halaman {page}" if source and page else source
        _write_sheet(ws, {
            "heading": name,
            "info": f"Sumber: {where} · diambil dengan Table snip" if where else "Diambil dengan Table snip",
            "blocks": [{
                "title": name,
                "subtitle": where,
                "header": [_text(value, 500) for value in table.get("headers") or []],
                "rows": [[_text(value) for value in row] for row in table.get("rows") or [] if isinstance(row, list)],
            }],
        })
    neutralize_formulas(wb)
    if check_name:
        # v2.41: Hitung checks with real formulas, after the neutralizer.
        target = first if sheets_made == 0 else wb.create_sheet(check_name)
        target.title = check_name
        write_pengecekan(target, checks, source_name="Snip")
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
