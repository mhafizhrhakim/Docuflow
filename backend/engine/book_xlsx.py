"""Workbook for "export everything": a contents sheet, then one sheet per page
(Single PDF) or per document (Multi-document).

The browser sends the tables as it currently holds them (manual renames and
approved corrections included), already grouped into sheets and blocks:

    {"mode": "pages" | "documents",
     "sheets": [{"name", "heading", "info",
                 "blocks": [{"title", "subtitle", "header": [...], "rows": [[...]]}]}],
     "contents": [{"sheet", "label", "pages"?, "tables", "rows", "note"}]}

Each block is written as: title, subtitle, a bordered header row and the data
rows, with two empty rows before the next table. Values are written as they
are; a column becomes real numbers only under the same unambiguous separator
rule as the layout export (``layout_xlsx``).
"""
from __future__ import annotations

import io
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from backend.engine.hitung_xlsx import SHEET_NAME as CHECK_SHEET, add_row_formulas, write_pengecekan
from backend.engine.layout_xlsx import (
    neutralize_formulas,
    BORDER,
    HEADER_FILL,
    HEADER_FONT,
    _column_convention,
    _to_number,
    page_number_convention,
)

TITLE_FONT = Font(bold=True, size=11, color="17365D")
TITLE_FILL = PatternFill("solid", fgColor="EAF2FC")
SUBTITLE_FONT = Font(italic=True, size=9, color="6B7A94")
HEADING_FONT = Font(bold=True, size=13, color="17365D")
INFO_FONT = Font(size=9, color="6B7A94")
LINK_FONT = Font(color="1F4E99", underline="single")
CONTENTS_NAME = "Daftar Isi"
_RESERVED = {CONTENTS_NAME.casefold(), "history"}


def safe_sheet_names(wanted: list[str]) -> list[str]:
    """Excel-safe, unique names; the browser already did this, it is re-checked."""
    used = set(_RESERVED)
    names: list[str] = []
    for index, value in enumerate(wanted):
        base = re.sub(r"[\[\]:*?/\\]", " ", str(value or ""))
        base = re.sub(r"\s+", " ", base).strip().strip("'").strip() or f"Sheet {index + 1}"
        base = base[:31].strip()
        name, counter = base, 2
        while name.casefold() in used:
            suffix = f" ({counter})"
            name = base[: 31 - len(suffix)].strip() + suffix
            counter += 1
        used.add(name.casefold())
        names.append(name)
    return names


def _text(value: Any) -> str:
    return str(value if value is not None else "").replace("\r", "").strip()


def _write_sheet(
    ws, sheet: dict[str, Any], spots: list[dict[str, Any]] | None = None,
) -> list[tuple[str, int, int]]:
    """Write one sheet; return (block title, first row, data rows) for the contents.

    ``spots`` collects where each block with ``row_refs`` went, for the 🧮
    Hitung formula columns (v2.42)."""
    blocks = [block for block in sheet.get("blocks") or [] if isinstance(block, dict)]
    ws["A1"] = _text(sheet.get("heading")) or ws.title
    ws["A1"].font = HEADING_FONT
    ws["A2"] = _text(sheet.get("info"))
    ws["A2"].font = INFO_FONT
    if not blocks:
        ws["A4"] = "Tidak ada tabel terdeteksi."
        ws["A4"].font = INFO_FONT
        ws.column_dimensions["A"].width = 40
        return []

    page_default = page_number_convention({"rows": block.get("rows") or []} for block in blocks)
    widths: dict[int, float] = {}
    placed: list[tuple[str, int, int]] = []
    row = 4
    max_width = 1
    for block in blocks:
        header = [_text(value) for value in block.get("header") or []]
        rows = [[_text(value) for value in values] for values in block.get("rows") or [] if isinstance(values, list)]
        width = max([len(header)] + [len(values) for values in rows] + [1])
        max_width = max(max_width, width)
        title = _text(block.get("title"))
        placed.append((title, row, len(rows)))

        # Not merged: a long title on a narrow table runs on into the empty
        # cells to its right instead of being cut at the table edge.
        ws.cell(row=row, column=1, value=title).font = TITLE_FONT
        for column in range(1, width + 1):
            ws.cell(row=row, column=column).fill = TITLE_FILL
        ws.cell(row=row, column=1).alignment = Alignment(vertical="center", wrap_text=False)
        row += 1
        subtitle = _text(block.get("subtitle"))
        if subtitle:
            ws.cell(row=row, column=1, value=subtitle).font = SUBTITLE_FONT
            row += 1

        for column in range(width):
            cell = ws.cell(row=row, column=column + 1, value=header[column] if column < len(header) else "")
            cell.font, cell.fill, cell.border = HEADER_FONT, HEADER_FILL, BORDER
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        if spots is not None and block.get("row_refs"):
            spots.append({"header_row": row, "first_row": row + 1, "width": width, "refs": block["row_refs"]})
        row += 1

        conventions = {
            column: _column_convention([values[column] if column < len(values) else "" for values in rows], page_default)
            for column in range(width)
        }
        for values in rows:
            for column in range(width):
                raw = values[column] if column < len(values) else ""
                rule = conventions.get(column)
                number = _to_number(raw, rule) if rule else None
                cell = ws.cell(row=row, column=column + 1, value=number[0] if number else raw)
                cell.border = BORDER
                if number:
                    cell.number_format = number[1]
                    cell.alignment = Alignment(horizontal="right", vertical="top", wrap_text=True)
                else:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
            row += 1
        row += 2

        for column in range(width):
            texts = ([header[column]] if column < len(header) else []) + [
                values[column] for values in rows if column < len(values)
            ]
            texts = [text for text in texts if text]
            longest_word = max((len(word) for text in texts for word in text.split()), default=4)
            typical = sorted(len(text) for text in texts)[len(texts) // 2] if texts else 4
            widths[column] = max(widths.get(column, 0.0), float(min(60, max(8, longest_word + 2, typical + 2))))

    for column, value in widths.items():
        ws.column_dimensions[get_column_letter(column + 1)].width = value
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape" if max_width > 6 else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    return placed


def build_book_workbook(book: dict[str, Any], *, source_name: str = "dokumen") -> bytes:
    sheets = [sheet for sheet in book.get("sheets") or [] if isinstance(sheet, dict)]
    documents_mode = book.get("mode") == "documents"
    names = safe_sheet_names([str(sheet.get("name") or "") for sheet in sheets])
    renamed = {str(sheet.get("name") or ""): name for sheet, name in zip(sheets, names)}

    wb = Workbook()
    contents = wb.active
    contents.title = CONTENTS_NAME
    placements: list[tuple[str, list[tuple[str, int, int]]]] = []
    spots: list[tuple[Any, list[dict[str, Any]]]] = []
    for sheet, name in zip(sheets, names):
        ws = wb.create_sheet(name)
        sheet_spots: list[dict[str, Any]] = []
        placements.append((name, _write_sheet(ws, sheet, sheet_spots)))
        spots.append((ws, sheet_spots))
    # v2.41: the Hitung checks, with real formulas (written after the
    # formula neutralizer has run over the document values).
    checks = [check for check in book.get("checks") or [] if isinstance(check, dict)]
    check_sheet = None
    if checks:
        check_name = safe_sheet_names([*names, CHECK_SHEET])[-1]
        check_sheet = wb.create_sheet(check_name)

    contents["A1"] = "Hasil ekstraksi DocuFlow"
    contents["A1"].font = HEADING_FONT
    contents["A2"] = f"Sumber: {source_name}"
    contents["A2"].font = INFO_FONT
    contents["A3"] = (
        "Satu sheet per dokumen; semua tabel dari semua halaman dokumen itu."
        if documents_mode else
        "Satu sheet per halaman yang memiliki tabel."
    )
    contents["A3"].font = INFO_FONT
    header = (["Dokumen", "Sheet", "Halaman", "Tabel", "Baris", "Catatan"] if documents_mode
              else ["Halaman", "Sheet", "Tabel", "Baris", "Catatan"])
    row = 5
    for column, label in enumerate(header, start=1):
        cell = contents.cell(row=row, column=column, value=label)
        cell.font, cell.fill, cell.border = HEADER_FONT, HEADER_FILL, BORDER
    for entry in book.get("contents") or []:
        if not isinstance(entry, dict):
            continue
        row += 1
        sheet_name = renamed.get(str(entry.get("sheet") or ""), "") if entry.get("sheet") else ""
        values = ([entry.get("label"), sheet_name, entry.get("pages"), entry.get("tables"), entry.get("rows"), entry.get("note")]
                  if documents_mode else
                  [entry.get("label"), sheet_name, entry.get("tables"), entry.get("rows"), entry.get("note")])
        for column, value in enumerate(values, start=1):
            cell = contents.cell(row=row, column=column, value=value if value not in (None, "") else None)
            cell.border = BORDER
        if sheet_name:
            link = contents.cell(row=row, column=2)
            link.hyperlink = f"#'{sheet_name}'!A1"
            link.font = LINK_FONT

    if check_sheet is not None:
        row += 2
        link = contents.cell(row=row, column=1, value=f"{check_sheet.title}: {len(checks)} cek dari 🧮 Hitung")
        link.hyperlink = f"#'{check_sheet.title}'!A1"
        link.font = LINK_FONT

    if any(blocks for _name, blocks in placements):
        row += 3
        contents.cell(row=row, column=1, value="Daftar tabel").font = TITLE_FONT
        row += 1
        for column, label in enumerate(["Sheet", "Tabel", "Baris"], start=1):
            cell = contents.cell(row=row, column=column, value=label)
            cell.font, cell.fill, cell.border = HEADER_FONT, HEADER_FILL, BORDER
        for name, blocks in placements:
            for title, first_row, row_count in blocks:
                row += 1
                contents.cell(row=row, column=1, value=name).border = BORDER
                link = contents.cell(row=row, column=2, value=title)
                link.hyperlink = f"#'{name}'!A{first_row}"
                link.font = LINK_FONT
                link.border = BORDER
                contents.cell(row=row, column=3, value=row_count).border = BORDER
    for column, width in zip("ABCDEF", (34, 60, 10, 8, 8, 26) if documents_mode else (16, 60, 8, 8, 26, 8)):
        contents.column_dimensions[column].width = width
    contents.sheet_view.showGridLines = False
    contents.page_setup.orientation = "landscape"
    contents.page_setup.fitToWidth = 1
    contents.page_setup.fitToHeight = 0
    contents.sheet_properties.pageSetUpPr.fitToPage = True

    neutralize_formulas(wb)
    if check_sheet is not None:
        write_pengecekan(check_sheet, checks, source_name=source_name)
        # v2.42: per-row checks also as formula columns next to their table.
        for ws, sheet_spots in spots:
            for spot in sheet_spots:
                add_row_formulas(ws, spot, checks)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
