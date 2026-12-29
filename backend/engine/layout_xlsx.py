"""Excel export that mirrors the source table layout and stays spreadsheet-friendly.

Two views are written for every inspected document:

* ``Tampilan Hal N`` – a visual replica of each page's tables. Column and row
  boundaries come from the source cell geometry (``cell_source_bboxes``,
  ``row_source_bboxes`` and ``header_cells``). Boundaries from every table on the
  page are merged into one grid, so stacked and side-by-side tables keep their
  relative position, widths and heights, and spanning header cells become merged
  cells.
* ``Data ...`` – one sheet per table with a single header row, no merged cells,
  numeric cells stored as real numbers, autofilter and frozen header. This is
  the sheet auditors sort, filter, SUM and pivot.

Nothing here depends on document type, vendor, column names or fixed
coordinates; layout comes only from the geometry the extractor already returns.
Values are never altered beyond number typing, and a value is typed as a number
only when its column uses one unambiguous separator convention.

v2.42: with 🧮 Hitung checks the workbook also gets the ``Pengecekan`` sheet,
and per-row checks get formula columns next to their table in ``Data ...``.
"""
from __future__ import annotations

import io
import math
import re
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

PT_PER_CHAR = 5.25          # Excel default font: one width unit ~ 7 px ~ 5.25 pt
GRID_TOLERANCE_PT = 2.5     # boundaries closer than this are the same grid line
MIN_COL_CHARS = 2.0
MAX_GAP_ROWS_PT = 18.0      # vertical whitespace between tables is capped
THIN = Side(style="thin", color="8C96A8")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEADER_FILL = PatternFill("solid", fgColor="E8EEF7")
HEADER_FONT = Font(bold=True)
REPLICA_FONT = Font(size=9)
REPLICA_HEADER_FONT = Font(size=9, bold=True)
INFO_FILL = PatternFill("solid", fgColor="F6F8FB")

_CURRENCY = re.compile(r"^(?:rp\.?|idr|usd|sgd|eur|us\$|s\$|\$|€)\s*", re.IGNORECASE)
_ID_THOUSANDS = re.compile(r"^-?\d{1,3}(?:\.\d{3})+(?:,\d+)?$")    # 1.250.000 / 1.250,50
_EN_THOUSANDS = re.compile(r"^-?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")    # 1,250,000 / 1,250.50
_ID_DECIMAL = re.compile(r"^-?\d+,\d+$")                            # 12,5
_EN_DECIMAL = re.compile(r"^-?\d+\.\d+$")                           # 12.5 (ambiguous if 3 digits)
_PLAIN_INT = re.compile(r"^-?[1-9]\d*$|^0$")                        # no leading zeros (IDs stay text)


# ---------------------------------------------------------------- numbers ---

_SPACE_GROUPED = re.compile(r"^-?\d{1,3}(?:[ \u00a0\u202f]\d{3})+[.,]\d{2}$")   # 11 507,00


def _strip(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    text = _CURRENCY.sub("", text).strip()
    return re.sub(r"[ \u00a0\u202f]", "", text) if _SPACE_GROUPED.match(text) else text


def _value_vote(text: str) -> str | None:
    """'id' / 'en' when a single value is unambiguous about its separators."""
    if _ID_THOUSANDS.match(text) and (text.count(".") > 1 or "," in text):
        return "id"
    if _EN_THOUSANDS.match(text) and (text.count(",") > 1 or "." in text):
        return "en"
    if _ID_DECIMAL.match(text) and len(text.split(",")[1]) != 3:
        return "id"   # 500,000 is ambiguous (en thousands), 12,5 / 0,00 are not
    if _EN_DECIMAL.match(text) and len(text.split(".")[1]) != 3:
        return "en"
    return None


def page_number_convention(tables: Iterable[dict[str, Any]]) -> str | None:
    """Separator convention of a whole page, only when every clue agrees."""
    votes = {"id": 0, "en": 0}
    for table in tables:
        for row in table.get("rows") or []:
            for value in row if isinstance(row, (list, tuple)) else []:
                vote = _value_vote(_strip(value))
                if vote:
                    votes[vote] += 1
    if votes["id"] and not votes["en"]:
        return "id"
    if votes["en"] and not votes["id"]:
        return "en"
    return None


def _column_convention(values: Iterable[Any], page_default: str | None = None) -> str | None:
    """Return 'id', 'en' or 'plain' when a column is unambiguous, else None.

    Single-group values such as ``10.000`` are ambiguous on their own (ten
    thousand in Indonesian notation, ten in English). They are typed only when
    the column or, failing that, the whole page votes for one convention.
    """
    values = list(values)
    votes = {"id": 0, "en": 0}
    numeric = 0
    nonempty = 0
    ambiguous = 0
    for raw in values:
        text = _strip(raw)
        if not text:
            continue
        nonempty += 1
        vote = _value_vote(text)
        if vote:
            votes[vote] += 1; numeric += 1
        elif _PLAIN_INT.match(text):
            numeric += 1
        elif _ID_THOUSANDS.match(text) or _EN_THOUSANDS.match(text) or _EN_DECIMAL.match(text):
            numeric += 1; ambiguous += 1
        else:
            return None   # any non-numeric value keeps the whole column as text
    if nonempty == 0 or numeric < nonempty:
        return None
    if votes["id"] and votes["en"]:
        return None
    if votes["id"]:
        return "id"
    if votes["en"]:
        return "en"
    if ambiguous:
        return page_default if page_default in {"id", "en"} else None
    return "plain"


def neutralize_formulas(workbook: Any) -> int:
    """Store every cell that looks like a formula as plain text (v2.32).

    DocuFlow writes values read from documents, never formulas. openpyxl turns
    any text starting with "=" into a live formula, so a document line such as
    =HYPERLINK("http://...") would run when the auditor opens the file.
    Such cells keep their exact text but are stored as text.
    """
    changed = 0
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
                    changed += 1
    return changed


def _to_number(raw: Any, convention: str) -> tuple[float | int, str] | None:
    text = _strip(raw)
    if not text:
        return None
    if convention == "id":
        normalized = text.replace(".", "").replace(",", ".")
    elif convention == "en":
        normalized = text.replace(",", "")
    else:
        normalized = text
    try:
        number = float(normalized)
    except ValueError:
        return None
    # v2.32: Excel keeps only 15 significant digits. A longer number (a
    # 16-digit NIK/NPWP, an account or reference number) would come out with
    # its last digits changed, so it stays text exactly as printed.
    significant = re.sub(r"\D", "", normalized).lstrip("0")
    if len(significant) > 15 or not math.isfinite(number):
        return None
    decimals = len(normalized.split(".")[1]) if "." in normalized else 0
    # v2.30: thousands separators only where the document printed them. An
    # item code such as 1441745 stays 1441745 in Excel, not "1,441,745".
    grouped = (convention == "id" and "." in text) or (convention == "en" and "," in text)
    fmt = ("#,##0" if grouped else "0") + ("." + "0" * decimals if decimals else "")
    return (int(number) if decimals == 0 else number), fmt


# --------------------------------------------------------------- geometry ---

def _box(value: Any) -> tuple[float, float, float, float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            x0, y0, x1, y1 = (float(v) for v in value)
        except (TypeError, ValueError):
            return None
        if x1 > x0 and y1 > y0:
            return x0, y0, x1, y1
    return None


def _cluster(values: list[float], tolerance: float) -> list[float]:
    lines: list[list[float]] = []
    for value in sorted(values):
        if lines and value - lines[-1][-1] <= tolerance:
            lines[-1].append(value)
        else:
            lines.append([value])
    return [sum(group) / len(group) for group in lines]


def _nearest(lines: list[float], value: float) -> int:
    return min(range(len(lines)), key=lambda index: abs(lines[index] - value))


def _derived_column_edges(table: dict[str, Any], width: int) -> tuple[list[int], list[float]] | None:
    """Column edges from per-word evidence when cell boxes are absent (OCR tables)."""
    table_box = _box(table.get("source_bbox"))
    spans: list[list[float]] = [[] for _ in range(width)]
    bounds = table.get("column_source_bounds") or table.get("column_bounds") or []
    if isinstance(bounds, list) and len(bounds) == width:
        for column, item in enumerate(bounds):
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                try:
                    left, right = float(item[0]), float(item[-1] if len(item) == 2 else item[2])
                except (TypeError, ValueError):
                    continue
                if right > left:
                    spans[column].extend((left, right))
    evidence = table.get("cell_word_evidence") or table.get("cell_ocr_data") or []
    for row in evidence if isinstance(evidence, list) else []:
        for column, cell in enumerate(row if isinstance(row, list) else []):
            if column >= width or not isinstance(cell, dict):
                continue
            for word in cell.get("words") or []:
                box = _box(word.get("source_bbox")) if isinstance(word, dict) else None
                if box:
                    spans[column].extend((box[0], box[2]))
    for column, cell in enumerate(table.get("header_cells") or []):
        box = _box(cell.get("source_bbox")) if isinstance(cell, dict) else None
        index = int(cell.get("column", column)) if isinstance(cell, dict) else column
        if box and 0 <= index < width and int(cell.get("colspan") or 1) == 1:
            spans[index].extend((box[0], box[2]))
    # A column without any word on the page was added by hand; it gets its
    # place in ``_place_typed_cells``.
    known = [column for column, span in enumerate(spans) if span]
    if not table_box or not known:
        return None
    lefts = [min(spans[column]) for column in known]
    rights = [max(spans[column]) for column in known]
    edges = [min(table_box[0], lefts[0])]
    for position in range(len(known) - 1):
        edges.append((rights[position] + lefts[position + 1]) / 2.0)
    edges.append(max(table_box[2], rights[-1]))
    if any(right <= left for left, right in zip(edges, edges[1:])):
        return None
    return known, edges


def _derived_cells(table: dict[str, Any]) -> list[dict[str, Any]]:
    """Grid cells from row bands + word-derived column edges (no cell boxes needed)."""
    rows = table.get("rows") or []
    width = max([len(table.get("headers") or [])] + [len(r) for r in rows] + [0])
    row_boxes = [_box(b) for b in table.get("row_source_bboxes") or []]
    if width < 1 or len(row_boxes) != len(rows) or not any(row_boxes):
        return []
    derived = _derived_column_edges(table, width)
    if not derived:
        return []
    known, edges = derived
    cells: list[dict[str, Any]] = []
    header_band = next((_box(b) for b in table.get("header_source_bboxes") or [] if _box(b)), None)
    headers = list(table.get("headers") or [])
    if header_band and headers:
        bottom = min(header_band[3], next(box for box in row_boxes if box)[1])
        for position, column in enumerate(known):
            cells.append({"text": headers[column] if column < len(headers) else "",
                          "bbox": (edges[position], header_band[1], edges[position + 1], max(bottom, header_band[1] + 1)),
                          "header": True, "column": column})
    previous_bottom = None
    for row_index, (row, box) in enumerate(zip(rows, row_boxes)):
        if not box:
            continue
        top = box[1] if previous_bottom is None else max(previous_bottom, box[1])
        bottom = max(box[3], top + 1)
        previous_bottom = bottom
        for position, column in enumerate(known):
            cells.append({"text": row[column] if column < len(row) else "",
                          "bbox": (edges[position], top, edges[position + 1], bottom),
                          "header": False, "row": row_index, "column": column})
    return cells


def _table_cells(table: dict[str, Any]) -> list[dict[str, Any]]:
    """Positioned cells (text, bbox, is_header) for one table, from source geometry."""
    if table.get("kind") == "ruled_info_box":
        return [
            {"text": cell.get("text", ""), "bbox": _box(cell.get("bbox")), "header": False, "info": True}
            for cell in table.get("cells") or []
            if isinstance(cell, dict) and _box(cell.get("bbox"))
        ]
    if not any(
        isinstance(row, list) and any(_box(value) for value in row)
        for row in table.get("cell_source_bboxes") or []
    ):
        derived = _derived_cells(table)
        if derived:
            return derived
    cells: list[dict[str, Any]] = []
    header_cells = [c for c in table.get("header_cells") or [] if _box(c.get("source_bbox"))]
    for cell in header_cells:
        cells.append({"text": cell.get("text", ""), "bbox": _box(cell["source_bbox"]), "header": True,
                      "column": int(cell.get("column") or 0), "colspan": int(cell.get("colspan") or 1)})
    header_rows = table.get("header_rows") or ([table.get("headers")] if table.get("headers") else [])
    header_boxes = table.get("header_source_bboxes") or []
    cell_boxes = table.get("cell_source_bboxes") or []
    if not header_cells and header_rows and cell_boxes:
        # Header geometry missing: reuse data column x-bounds and the header band y-bounds.
        first = next((row for row in cell_boxes if isinstance(row, list) and row), None)
        band = _box(header_boxes[0]) if header_boxes else None
        if first and band:
            for column, value in enumerate(header_rows[-1] or []):
                box = _box(first[column]) if column < len(first) else None
                if box:
                    cells.append({"text": value, "bbox": (box[0], band[1], box[2], band[3]), "header": True, "column": column})
    for row_index, row in enumerate(table.get("rows") or []):
        boxes = cell_boxes[row_index] if row_index < len(cell_boxes) else []
        for column, value in enumerate(row):
            box = _box(boxes[column]) if isinstance(boxes, list) and column < len(boxes) else None
            if box:
                cells.append({"text": value, "bbox": box, "header": False,
                              "row": row_index, "column": column})
    return cells


def _shift(placed: list[tuple[int, dict, list[dict[str, Any]]]], own: list[dict[str, Any]], axis: int,
           at: float, size: float, moves: Any) -> None:
    """Make room on the page: everything from ``at`` on moves by ``size``.

    ``axis`` 0 is sideways, 1 downwards. Cells of the table itself go by their
    row or column number (``moves``: True, False, or None when they have none),
    because source boxes of neighbours may overlap a little."""
    for _index, _table, cells in placed:
        for cell in cells:
            box = list(cell["bbox"])
            whole = moves(cell) if cells is own else None
            if whole or (whole is None and box[axis] >= at - GRID_TOLERANCE_PT):
                box[axis] += size
                box[axis + 2] += size
            elif whole is None and box[axis + 2] > at + GRID_TOLERANCE_PT:
                box[axis + 2] += size
            cell["bbox"] = tuple(box)


def _place_typed_cells(placed: list[tuple[int, dict, list[dict[str, Any]]]]) -> None:
    """Give rows, columns and cells without a place on the page one of their own.

    A row or column that the user added has no box in the source. It is put
    between its neighbours, and what follows on the page moves on. Until v2.41
    such rows and columns were left out of this sheet without a word."""
    for _index, table, cells in placed:
        rows = [row if isinstance(row, list) else [] for row in table.get("rows") or []]
        if table.get("kind") == "ruled_info_box" or not rows or not any("row" in cell for cell in cells):
            continue
        headers = list(table.get("headers") or [])
        width = max([len(headers)] + [len(row) for row in rows])
        filled = lambda value: bool(str(value if value is not None else "").strip())  # noqa: E731
        wanted_rows = [index for index, row in enumerate(rows) if any(filled(value) for value in row)]
        wanted_columns = [column for column in range(width)
                          if (column < len(headers) and filled(headers[column])) or any(column < len(row) and filled(row[column]) for row in rows)]

        def bands(name: str, axis: int) -> dict[int, tuple[float, float]]:
            found: dict[int, list[tuple[float, float]]] = {}
            for cell in cells:
                if "row" in cell:
                    found.setdefault(cell[name], []).append((cell["bbox"][axis], cell["bbox"][axis + 2]))
            # The smallest box of a row or column: a joined cell covers several.
            return {key: min(items, key=lambda item: item[1] - item[0]) for key, items in found.items()}

        for name, axis, wanted, size in (("row", 1, wanted_rows, 14.0), ("column", 0, wanted_columns, 60.0)):
            for index in wanted:
                known = bands(name, axis)
                if index in known:
                    continue
                before = [key for key in known if key < index]
                after = [key for key in known if key > index]
                if before:
                    at = known[max(before)][1]
                else:
                    at = known[min(after)][0]
                # A header cell over the place grows with it; header cells are
                # placed by column only.
                def moves(cell: dict[str, Any], limit: int = index, key: str = name) -> bool | None:
                    if key == "row":
                        return cell["row"] > limit if "row" in cell else (False if cell["header"] else None)
                    if int(cell.get("colspan") or 1) > 1 or "column" not in cell:
                        return None
                    return cell["column"] > limit
                _shift(placed, cells, axis, at, size, moves)
                other = bands("column" if name == "row" else "row", 1 - axis)
                for key, (low, high) in other.items():
                    row, column = (index, key) if name == "row" else (key, index)
                    box = (low, at, high, at + size) if name == "row" else (at, low, at + size, high)
                    text = rows[row][column] if column < len(rows[row]) else ""
                    cells.append({"text": text, "bbox": box, "header": False, "row": row, "column": column})
                if name == "column" and index < len(headers) and filled(headers[index]):
                    tops = [cell["bbox"] for cell in cells if cell["header"]]
                    if tops:
                        cells.append({"text": headers[index], "header": True, "column": index,
                                      "bbox": (at, min(box[1] for box in tops), at + size, max(box[3] for box in tops))})
        # A cell typed into an existing row and column.
        row_bands, column_bands = bands("row", 1), bands("column", 0)
        have = {(cell["row"], cell["column"]) for cell in cells if "row" in cell}
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                if filled(value) and (row, column) not in have and row in row_bands and column in column_bands:
                    cells.append({"text": value, "header": False, "row": row, "column": column,
                                  "bbox": (column_bands[column][0], row_bands[row][0], column_bands[column][1], row_bands[row][1])})


# ------------------------------------------------------------ replica sheet ---

def _write_replica(ws, page: dict[str, Any], conventions: dict[int, dict[int, str | None]]) -> bool:
    tables = [t for t in page.get("tables") or [] if _box(t.get("source_bbox"))]
    placed = [(index, t, _table_cells(t)) for index, t in enumerate(tables)]
    # Info boxes are part of the page layout (not data): place them too.
    for offset, box in enumerate(page.get("document_info_boxes") or []):
        if isinstance(box, dict) and _box(box.get("source_bbox")):
            placed.append((10_000 + offset, {**box, "kind": "ruled_info_box"}, _table_cells({**box, "kind": "ruled_info_box"})))
    placed = [(i, t, cells) for i, t, cells in placed if cells]
    if not placed:
        return False
    _place_typed_cells(placed)
    xs = _cluster([v for _i, _t, cells in placed for c in cells for v in (c["bbox"][0], c["bbox"][2])], GRID_TOLERANCE_PT)
    ys = _cluster([v for _i, _t, cells in placed for c in cells for v in (c["bbox"][1], c["bbox"][3])], GRID_TOLERANCE_PT)

    # Collapse large empty vertical gaps so tables keep their order and spacing
    # without dozens of blank spreadsheet rows.
    heights = [max(1.0, b - a) for a, b in zip(ys, ys[1:])]
    occupied = [False] * len(heights)
    for _i, _t, cells in placed:
        for cell in cells:
            top, bottom = _nearest(ys, cell["bbox"][1]), _nearest(ys, cell["bbox"][3])
            for k in range(top, bottom):
                occupied[k] = True
    for k, used in enumerate(occupied):
        if not used:
            heights[k] = min(heights[k], MAX_GAP_ROWS_PT)

    origin_row, origin_col = 2, 2  # leave a margin row/column like a page border
    ws.column_dimensions["A"].width = 2
    for k, (a, b) in enumerate(zip(xs, xs[1:])):
        ws.column_dimensions[get_column_letter(origin_col + k)].width = max(MIN_COL_CHARS, (b - a) / PT_PER_CHAR * 1.1)
    for k, height in enumerate(heights):
        ws.row_dimensions[origin_row + k].height = max(6.0, height * 1.25)

    # A header word must never be broken across lines by a narrow source column.
    for _i, _t, cells in placed:
        for cell in cells:
            if not cell["header"]:
                continue
            c0, c1 = _nearest(xs, cell["bbox"][0]), _nearest(xs, cell["bbox"][2])
            if c1 - c0 != 1:
                continue
            longest = max((len(word) for word in str(cell["text"] or "").split()), default=0)
            letter = get_column_letter(origin_col + c0)
            if longest and ws.column_dimensions[letter].width < longest + 1.5:
                ws.column_dimensions[letter].width = longest + 1.5

    # Where the texts start. A cell that covers several places is cut before
    # the next text, so that one is never hidden under it.
    starts = {(_nearest(ys, cell["bbox"][1]), _nearest(xs, cell["bbox"][0]))
              for _i, _t, cells in placed for cell in cells if str(cell["text"] or "").strip()}
    for table_index, table, cells in placed:
        convention = conventions.get(table_index, {})
        for cell in cells:
            x0, y0, x1, y1 = cell["bbox"]
            c0, c1 = _nearest(xs, x0), _nearest(xs, x1)
            r0, r1 = _nearest(ys, y0), _nearest(ys, y1)
            if c1 <= c0 or r1 <= r0:
                continue
            if r1 - r0 > 1:
                r1 = min([r1, *(r for r, c in starts if r0 < r < r1 and c0 <= c < c1)])
            if c1 - c0 > 1:
                c1 = min([c1, *(c for r, c in starts if r0 <= r < r1 and c0 < c < c1)])
            row, col = origin_row + r0, origin_col + c0
            target = ws.cell(row=row, column=col)
            if type(target).__name__ == "MergedCell":
                continue
            value = str(cell["text"] or "").replace("\n", " ").strip()
            number = None
            if not cell["header"]:
                rule = convention.get(cell.get("column"))
                number = _to_number(value, rule) if rule else None
            if number:
                target.value, target.number_format = number
                target.alignment = Alignment(horizontal="right", vertical="top", wrap_text=True)
            else:
                target.value = value
                target.alignment = Alignment(horizontal="center" if cell["header"] else "left",
                                             vertical="center" if cell["header"] else "top", wrap_text=True)
            target.font = REPLICA_FONT
            if cell["header"]:
                target.font, target.fill = REPLICA_HEADER_FONT, HEADER_FILL
            elif cell.get("info"):
                target.fill = INFO_FILL
            for rr in range(row, origin_row + r1):
                for cc in range(col, origin_col + c1):
                    ws.cell(row=rr, column=cc).border = BORDER
            if (r1 - r0) > 1 or (c1 - c0) > 1:
                ws.merge_cells(start_row=row, start_column=col,
                               end_row=origin_row + r1 - 1, end_column=origin_col + c1 - 1)
    ws.sheet_view.showGridLines = False
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    return True


# --------------------------------------------------------------- data sheet ---

def _flat_headers(table: dict[str, Any], width: int) -> list[str]:
    """One header row; parent labels of spanning header cells are prefixed."""
    header_cells = table.get("header_cells") or []
    levels = sorted({int(c.get("row", 0)) for c in header_cells})
    if len(levels) <= 1:
        base = list(table.get("headers") or [])
        return [str(base[i]) if i < len(base) and base[i] else f"Kolom {i + 1}" for i in range(width)]
    labels = [[] for _ in range(width)]
    for level in levels:
        for cell in header_cells:
            if int(cell.get("row", 0)) != level:
                continue
            text = str(cell.get("text") or "").strip()
            start = int(cell.get("column", 0)); span = max(1, int(cell.get("colspan") or 1))
            for column in range(start, min(width, start + span)):
                if text and text not in labels[column]:
                    labels[column].append(text)
    return [" › ".join(parts) if parts else f"Kolom {i + 1}" for i, parts in enumerate(labels)]


def _sheet_title(existing: set[str], wanted: str) -> str:
    title = re.sub(r"[\[\]:*?/\\]", " ", wanted)[:31].strip() or "Tabel"
    base, n = title, 2
    while title in existing:
        suffix = f" ({n})"; title = base[:31 - len(suffix)] + suffix; n += 1
    existing.add(title)
    return title


def _write_data(ws, table: dict[str, Any], convention: dict[int, str | None]) -> None:
    rows = [list(r) for r in table.get("rows") or []]
    width = max([len(table.get("headers") or [])] + [len(r) for r in rows] + [1])
    headers = _flat_headers(table, width)
    ws.append(headers)
    for cell in ws[1]:
        cell.font, cell.fill, cell.border = HEADER_FONT, HEADER_FILL, BORDER
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for values in rows:
        out = []
        for column in range(width):
            raw = values[column] if column < len(values) else ""
            rule = convention.get(column)
            number = _to_number(raw, rule) if rule else None
            out.append(number[0] if number else str(raw or "").strip())
        ws.append(out)
        for column in range(width):
            cell = ws.cell(row=ws.max_row, column=column + 1)
            cell.border = BORDER
            rule = convention.get(column)
            number = _to_number(values[column] if column < len(values) else "", rule) if rule else None
            if number:
                cell.number_format = number[1]
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    # Width: proportional to the source column, but never narrower than the
    # longest header word or a typical value, so nothing is cramped.
    source = _source_column_widths(table, width)
    for column in range(width):
        texts = [headers[column]] + [str(r[column]) for r in rows if column < len(r)]
        longest_word = max((len(w) for t in texts for w in t.split()), default=4)
        typical = sorted(len(t) for t in texts)[len(texts) // 2] if texts else 4
        geometric = source[column] / PT_PER_CHAR * 1.15 if source[column] else 0
        ws.column_dimensions[get_column_letter(column + 1)].width = min(60, max(6, longest_word + 2, typical + 2, geometric))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def _source_column_widths(table: dict[str, Any], width: int) -> list[float]:
    samples: list[list[float]] = [[] for _ in range(width)]
    for row in table.get("cell_source_bboxes") or []:
        for column, value in enumerate(row or []):
            box = _box(value)
            if box and column < width:
                samples[column].append(box[2] - box[0])
    return [sorted(s)[len(s) // 2] if s else 0.0 for s in samples]


# ------------------------------------------------------------------- entry ---

def build_layout_workbook(result: dict[str, Any], *, source_name: str = "dokumen", checks: list[dict[str, Any]] | None = None) -> bytes:
    """Return .xlsx bytes for an ``inspect_pdf`` result."""
    from backend.engine.hitung_xlsx import SHEET_NAME as CHECK_SHEET, add_row_formulas, write_pengecekan

    checks = [check for check in checks or [] if isinstance(check, dict)]
    spots: list[tuple[Any, dict[str, Any]]] = []
    wb = Workbook()
    wb.remove(wb.active)
    titles: set[str] = set()
    index_rows: list[tuple[str, str, str]] = []
    for page in result.get("pages") or []:
        number = page.get("page_number")
        tables = page.get("tables") or []
        conventions: dict[int, dict[int, str | None]] = {}
        page_default = page_number_convention(tables)
        for table_index, table in enumerate(tables):
            rows = table.get("rows") or []
            width = max([len(r) for r in rows] + [0])
            conventions[table_index] = {
                c: _column_convention([r[c] if c < len(r) else "" for r in rows], page_default)
                for c in range(width)
            }
        replica = wb.create_sheet(_sheet_title(titles, f"Tampilan Hal {number}"))
        if not _write_replica(replica, page, conventions):
            wb.remove(replica); titles.discard(replica.title)
        else:
            index_rows.append((replica.title, f"Halaman {number}", "Tampilan seperti dokumen: tabel data + kotak info (merge cell, lebar & tinggi asli)"))
        for table_index, table in enumerate(tables):
            role = str(table.get("table_role") or "")
            kind = {"document_info": "Info", "summary": "Ringkasan"}.get(role, "")
            title = _sheet_title(titles, f"Data H{number}-T{table_index + 1} {kind}".strip())
            data_sheet = wb.create_sheet(title)
            _write_data(data_sheet, table, conventions[table_index])
            key = str(table.get("hitung_key") or "")[:80]
            if checks and key:
                rows = table.get("rows") or []
                width = max([len(table.get("headers") or [])] + [len(r) for r in rows] + [1])
                spots.append((data_sheet, {"header_row": 1, "first_row": 2, "width": width, "refs": [[key, i] for i in range(len(rows))]}))
            label = {"document_info": "informasi dokumen", "summary": "ringkasan/total"}.get(role, "tabel data")
            index_rows.append((title, f"Halaman {number}", f"Tabel {table_index + 1} ({label}): {len(table.get('rows') or [])} baris, siap filter/SUM"))
    index = wb.create_sheet("Daftar Isi", 0)
    index.append(["Sheet", "Sumber", "Isi"])
    for cell in index[1]:
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
    for title, origin, description in index_rows:
        index.append([title, origin, description])
        link = index.cell(row=index.max_row, column=1)
        link.hyperlink = f"#'{title}'!A1"
        link.font = Font(color="1F4E99", underline="single")
    check_sheet = None
    if checks:
        check_sheet = wb.create_sheet(_sheet_title(titles, CHECK_SHEET))
        index.append([check_sheet.title, "🧮 Hitung", f"{len(checks)} cek dengan rumus Excel (Hitungan, Cek, Selisih)"])
        link = index.cell(row=index.max_row, column=1)
        link.hyperlink = f"#'{check_sheet.title}'!A1"
        link.font = Font(color="1F4E99", underline="single")
    index.column_dimensions["A"].width = 32
    index.column_dimensions["B"].width = 14
    index.column_dimensions["C"].width = 62
    index["E1"] = f"Sumber: {source_name}"
    neutralize_formulas(wb)
    if check_sheet is not None:
        write_pengecekan(check_sheet, checks, source_name=source_name)
        for data_sheet, spot in spots:
            add_row_formulas(data_sheet, spot, checks)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
