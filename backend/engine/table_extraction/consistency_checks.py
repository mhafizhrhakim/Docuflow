"""Cross-checks on finished tables (v2.27).

The dangerous reading errors are the ones that still look plausible: "19.20"
read as "19.80", or a word of the description that lands in the code column.
These checks make such cells visible instead of silent. They only mark cells
for review; they never change a value.

1. Line arithmetic. When most complete rows of a table satisfy A x B = C for
   three numeric columns (quantity x unit price = amount), a row that does not,
   and is not explained by a discount or tax value in the same row, is marked
   on those three cells. The relation is found from the table body, not from
   header names. It needs at least three supporting rows, at least three of
   every four complete rows, and at least two rows where neither factor is 1.
   The tolerance follows the printed precision: an amount printed with two
   decimals may differ by half a cent, plus the rounding of a printed price.

2. Column pattern. In a column where at least seven of every ten filled cells
   are one short token containing a digit (item codes, numbers, quantities), a
   cell holding extra words is marked: text from the neighbouring column
   usually landed there. Columns whose header names a code ("Code", "Part
   No", "SKU"), a row number ("No") or a number ("Qty", "Price", "Amount") are
   checked even when most cells went wrong: a code cell with two words, one
   long word or two codes, and a number cell with a word that is not a unit or
   currency, are marked.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from itertools import product
from typing import Any

from .column_vocabulary import _KNOWN_CODES

_NUMBER_TEXT = re.compile(r"[(\-+−]?[\d.,]*\d[\d.,]*\)?%?")
_WORD = re.compile(r"[^\W\d_]{2,}")
# Columns whose value may legitimately adjust a line total (discount, tax, fee).
_ADJUSTMENT_HEADER = re.compile(r"disc|diskon|potongan|rabat|tax|ppn|pph|vat|pajak|fee|charge|biaya|%", re.I)


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def number_readings(value: Any) -> list[Decimal]:
    """Every plausible numeric reading of a printed number.

    "1,234.50" and "1.234,50" have one reading each. "15.000" may be fifteen
    (decimal point) or fifteen thousand (Indonesian grouping), so both are
    returned and a check accepts a row when any reading fits.
    """
    text = _clean(value).replace(" ", "").replace("−", "-")
    if not text or not _NUMBER_TEXT.fullmatch(text):
        return []
    negative = text.startswith("-") or (text.startswith("(") and text.endswith(")"))
    body = text.strip("()+-%")
    if not body or not body[0].isdigit() or not body[-1].isdigit():
        return []
    readings: list[str] = []
    if "," in body and "." in body:
        if body.rfind(".") > body.rfind(","):
            readings.append(body.replace(",", ""))
        else:
            readings.append(body.replace(".", "").replace(",", "."))
    elif "," in body or "." in body:
        mark = "," if "," in body else "."
        groups = body.split(mark)
        grouped = all(len(group) == 3 for group in groups[1:]) and 1 <= len(groups[0]) <= 3
        if len(groups) == 2:
            readings.append(groups[0] + "." + groups[1])  # decimal mark
            if grouped:
                readings.append(groups[0] + groups[1])  # thousands grouping
        elif grouped:
            readings.append("".join(groups))
        else:
            return []
    else:
        readings.append(body)
    values = []
    for reading in readings:
        number = _decimal(reading)
        if number is None:
            continue
        values.append(-abs(number) if negative else number)
    return values


def _half_unit(value: Decimal) -> Decimal:
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent >= 0:
        return Decimal(0)
    return Decimal(5) * Decimal(10) ** (exponent - 1)


def _close(expected: Decimal, actual: Decimal, *factors: Decimal) -> bool:
    """True when the printed values agree within their printed precision."""
    left, right = (factors + (Decimal(0), Decimal(0)))[:2]
    tolerance = (
        max(_half_unit(actual), Decimal("0.005") if _half_unit(actual) else Decimal("0.5"))
        + abs(left) * _half_unit(right)
        + abs(right) * _half_unit(left)
        + Decimal("0.000001")
    )
    return abs(expected - actual) <= tolerance


def _product_fits(a: list[Decimal], b: list[Decimal], c: list[Decimal]) -> bool:
    return any(_close(x * y, z, x, y) for x, y, z in product(a, b, c))


def _explained_by_other_column(a: list[Decimal], b: list[Decimal], c: list[Decimal], others: list[list[Decimal]]) -> bool:
    """A discount or tax in the same row (percent or amount) explains the gap."""
    for readings in others:
        for x, y, z, v in product(a, b, c, readings):
            base = x * y
            candidates = [
                base * (Decimal(1) - v / Decimal(100)),
                base * (Decimal(1) + v / Decimal(100)),
                base - v,
                base + v,
            ]
            if Decimal(0) < v < Decimal(1):
                candidates.extend([base * (Decimal(1) - v), base * (Decimal(1) + v)])
            if any(_close(candidate, z, x, y) or abs(candidate - z) <= _half_unit(v) * abs(base) + _half_unit(z) + Decimal("0.005") for candidate in candidates):
                return True
    return False


def _format_like(value: Decimal, sample: str, reading: Decimal) -> str:
    """Write ``value`` the way ``sample`` (read as ``reading``) is printed."""
    sample = _clean(sample).strip("()+-−%")
    marks = [ch for ch in sample if ch in ",."]
    decimal_mark, group_mark, decimals = ".", "", 0
    if marks:
        last = marks[-1]
        exponent = reading.as_tuple().exponent
        if len(set(marks)) == 2:
            decimal_mark, group_mark = last, ("." if last == "," else ",")
            decimals = len(sample) - sample.rfind(last) - 1
        elif isinstance(exponent, int) and exponent < 0:
            decimal_mark, decimals = last, -exponent
        else:
            group_mark = last
    number = value.quantize(Decimal(1).scaleb(-decimals)) if decimals else value.quantize(Decimal(1))
    whole, _, fraction = f"{abs(number):f}".partition(".")
    if group_mark:
        whole = f"{int(whole):,}".replace(",", group_mark)
    text = whole + (decimal_mark + fraction if decimals else "")
    return ("-" if number < 0 else "") + text


def _mark(table: dict[str, Any], row_index: int, columns: list[int], reason: str, message: str) -> None:
    rows = table.get("rows") or []
    width = max(int(table.get("column_count") or 0), max((len(row) for row in rows if isinstance(row, list)), default=0))
    row_flags = table.setdefault("rows_need_review", [])
    row_reasons = table.setdefault("row_review_reasons", [])
    cell_flags = table.setdefault("cell_review_flags", [])
    while len(row_flags) < len(rows):
        row_flags.append(False)
    while len(row_reasons) < len(rows):
        row_reasons.append([])
    while len(cell_flags) < len(rows):
        cell_flags.append([False] * width)
    while len(cell_flags[row_index]) < width:
        cell_flags[row_index].append(False)
    for column in columns:
        cell_flags[row_index][column] = True
    row_flags[row_index] = True
    if reason not in row_reasons[row_index]:
        row_reasons[row_index].append(reason)
    table.setdefault("review_issues", []).append({
        "code": reason,
        "message": message,
        "row_index": row_index,
        "column_index": columns[0],
        "cells": [[row_index, column] for column in columns],
    })
    table["review_required"] = True
    table["validation_status"] = "needs_review"


def _header(table: dict[str, Any], column: int) -> str:
    headers = table.get("headers") or []
    label = _clean(headers[column]) if column < len(headers) else ""
    return label or f"kolom {column + 1}"


def check_line_arithmetic(table: dict[str, Any], *, scanned: bool) -> int:
    """Mark rows that break the table's own quantity x price = amount relation."""
    rows = [row if isinstance(row, list) else [] for row in (table.get("rows") or [])]
    if len(rows) < 4:
        return 0
    width = max(len(row) for row in rows)
    values = [[number_readings(row[column]) if column < len(row) else [] for column in range(width)] for row in rows]
    relations = []
    for c in range(width):
        for a in range(width):
            for b in range(a + 1, width):
                if c in (a, b):
                    continue
                complete = [r for r in range(len(rows)) if values[r][a] and values[r][b] and values[r][c]]
                if len(complete) < 4:
                    continue
                supported = [r for r in complete if _product_fits(values[r][a], values[r][b], values[r][c])]
                nontrivial = sum(
                    1 for r in supported
                    if all(v not in (Decimal(0), Decimal(1)) for v in values[r][a] + values[r][b])
                    and all(v != 0 for v in values[r][c])
                )
                if len(supported) < 3 or nontrivial < 2 or len(supported) * 4 < len(complete) * 3:
                    continue
                relations.append((a, b, c, complete, set(supported)))
    if not relations:
        return 0
    # Best supported relation first; a row is marked once even when it breaks
    # two relations (an amount and a total that equals it on tax-free rows).
    marked = 0
    seen: set[int] = set()
    for a, b, c, complete, supported in sorted(relations, key=lambda item: -len(item[4])):
        for r in complete:
            if r in supported or r in seen:
                continue
            adjustments = [
                values[r][col] for col in range(width)
                if col not in (a, b, c) and values[r][col]
                and (_ADJUSTMENT_HEADER.search(_header(table, col)) or "%" in _clean(rows[r][col]))
            ]
            if _explained_by_other_column(values[r][a], values[r][b], values[r][c], adjustments):
                continue
            x, y, z = min(
                product(values[r][a], values[r][b], values[r][c]),
                key=lambda item: abs(item[0] * item[1] - item[2]) / max(abs(item[2]), Decimal(1)),
            )
            expected = _format_like(x * y, rows[r][c], z)
            cause = (
                "Salah satu angka mungkin salah baca."
                if scanned else
                "Angka di dokumen mungkin memang tidak cocok, atau isi baris tergeser."
            )
            _mark(
                table, r, [a, b, c], "line_arithmetic_mismatch",
                f"{_header(table, a)} × {_header(table, b)} = {_clean(rows[r][a])} × {_clean(rows[r][b])} = {expected}, "
                f"tetapi {_header(table, c)} tertulis {_clean(rows[r][c])}. {cause} Cocokkan dengan PDF sumber.",
            )
            seen.add(r)
            marked += 1
    return marked


# Headers of identifier columns. "Item" alone is left out: it often heads the
# description.
_CODE_HEADER = re.compile(
    r"^(?:item\s*code|item\s*no\.?|code|kode(?:\s*barang)?|part\s*(?:no\.?|number|#)|p/n|sku|impa(?:\s*code)?|"
    r"art(?:icle|\.)?\s*no\.?|catalog(?:ue)?\s*no\.?|stock\s*no\.?|material\s*(?:no\.?|code))$",
    re.I,
)
_ROW_NUMBER_HEADER = re.compile(r"^(?:no\.?|nr\.?|#|s\.?\s*no\.?|s/n|line(?:\s*no\.?)?|item\s*#|sr\.?\s*no\.?)$", re.I)
_NUMBER_HEADER = re.compile(
    r"^(?:q'?ty\.?|qnty|quantity|kuantitas|banyak(?:nya)?|unit\s*price|price|harga(?:\s*satuan)?|rate|"
    r"amount|total|total\s*price|jumlah(?:\s*harga)?|nilai|sub\s*total|net\s*amount|line\s*total)$",
    re.I,
)
# Words a number cell may carry: units, currencies and common invoice terms.
_ALLOWED_WORDS = _KNOWN_CODES | frozenset({
    "rp", "rs", "us", "net", "nett", "free", "foc", "incl", "excl", "nil", "na", "tba", "ea",
})


def _plain_words(text: str) -> list[str]:
    return [token for token in re.split(r"[\s,:;]+", text) if _WORD.fullmatch(token.strip(".()\"'"))]


def _foreign_words(text: str) -> list[str]:
    """Letter runs that are not a unit, currency or common invoice term."""
    return [match.group(0) for match in _WORD.finditer(text) if match.group(0).casefold() not in _ALLOWED_WORDS]


def check_column_patterns(table: dict[str, Any]) -> int:
    """Mark cells with text that does not belong in a code or number column."""
    rows = [row if isinstance(row, list) else [] for row in (table.get("rows") or [])]
    if not rows:
        return 0
    width = max(len(row) for row in rows)
    headers = table.get("headers") or []
    cell_flags = table.get("cell_review_flags") or []
    marked = 0
    for column in range(width):
        cells = [(r, _clean(row[column])) for r, row in enumerate(rows) if column < len(row) and _clean(row[column])]
        if not cells:
            continue
        header = _clean(headers[column]) if column < len(headers) else ""
        code_header = bool(_CODE_HEADER.match(header))
        row_number_header = bool(_ROW_NUMBER_HEADER.match(header))
        number_header = bool(_NUMBER_HEADER.match(header))
        single = [text for _r, text in cells if " " not in text and len(text) <= 24 and any(ch.isdigit() for ch in text)]
        majority = len(cells) >= 4 and len(single) >= 4 and len(single) * 10 >= len(cells) * 7
        if not (majority or code_header or row_number_header or number_header):
            continue
        for r, text in cells:
            foreign = _foreign_words(text)
            suspicious = majority and " " in text and bool(foreign)
            if code_header:
                plain = _plain_words(text)
                long_numbers = [token for token in text.split() if len(re.findall(r"\d", token)) >= 4]
                # Two words, one long word ("SEALINE"; a short prefix such as
                # "IMPA" or "PN" is part of many codes), or two codes in one cell.
                if len(plain) >= 2 or any(len(word) >= 5 for word in plain) or len(long_numbers) >= 2:
                    suspicious = True
            if (row_number_header or number_header) and any(word in foreign for word in _plain_words(text)):
                suspicious = True
            numbers_in_cell = re.findall(r"\d+", text)
            if row_number_header and len(numbers_in_cell) >= 2 and re.fullmatch(r"[\d\s]+", text):
                # v2.28: "113 114" in one row-number cell: an item whose text
                # could not be read (a stamp over it) was merged into this row.
                _mark(
                    table, r, [column], "row_number_cell_has_two_items",
                    f"Sel nomor ini berisi lebih dari satu nomor barang ({', '.join(numbers_in_cell)}). "
                    "Kemungkinan ada baris yang tidak terbaca (mis. tertutup cap) dan tergabung ke baris ini; cocokkan dengan PDF sumber.",
                )
                marked += 1
                continue
            if not suspicious:
                continue
            already = r < len(cell_flags) and isinstance(cell_flags[r], list) and column < len(cell_flags[r]) and cell_flags[r][column]
            if already:
                continue
            _mark(
                table, r, [column], "cell_differs_from_column_pattern",
                f"Isi sel ini ('{text}') tidak sesuai pola kolom {_header(table, column)}; "
                "mungkin ada teks dari kolom sebelah. Cocokkan dengan PDF sumber.",
            )
            marked += 1
    return marked


def check_text_crossing_ruled_columns(table: dict[str, Any]) -> int:
    """v2.28: in a ruled scanned table, mark cells holding a word that runs over
    a column rule. Printed cell text stays inside its rules; a word that crosses
    one is a stamp, a hand note or a strike-through, and may have replaced or
    mixed with the cell's own text."""
    if "raster_grid" not in str(table.get("detection_strategy") or ""):
        return 0
    if not any(_clean(header) for header in (table.get("headers") or [])):
        return 0  # a boxed letterhead or address block, not an item table
    rows = table.get("rows") or []
    boxes = table.get("cell_source_bboxes") or []
    ocr = table.get("cell_ocr_data") or []
    marked = 0
    for r, row in enumerate(rows):
        if r >= len(boxes) or r >= len(ocr) or not isinstance(row, list):
            continue
        crossing_columns: set[int] = set()
        for c in range(len(row)):
            if c >= len(boxes[r]) or c >= len(ocr[r]) or not isinstance(ocr[r][c], dict):
                continue
            box = boxes[r][c]
            if not (isinstance(box, (list, tuple)) and len(box) == 4):
                continue
            value = _clean(row[c])
            for word in ocr[r][c].get("words") or []:
                wbox = word.get("source_bbox") if isinstance(word, dict) else None
                text = _clean(word.get("text") if isinstance(word, dict) else "")
                if not (isinstance(wbox, (list, tuple)) and len(wbox) == 4 and text and text in value):
                    continue
                # v2.42: a word whose middle lies above or below the cell was
                # printed in the next line; it only touches this row's box.
                middle = (float(wbox[1]) + float(wbox[3])) / 2.0
                if not float(box[1]) - 2.0 <= middle <= float(box[3]) + 2.0:
                    continue
                # Only rules between two columns count; the table's outer edge
                # is often not ruled and long text may run past it.
                over_left = float(box[0]) - float(wbox[0]) if c > 0 else 0.0
                over_right = float(wbox[2]) - float(box[2]) if c < len(row) - 1 else 0.0
                inside = min(float(wbox[2]), float(box[2])) - max(float(wbox[0]), float(box[0]))
                if inside >= 4.0 and max(over_left, over_right) >= 6.0:
                    crossing_columns.add(c)
                    crossing_columns.add(c + 1 if over_right >= over_left else c - 1)
        crossing_columns = {c for c in crossing_columns if 0 <= c < len(row)}
        if not crossing_columns:
            continue
        _mark(
            table, r, sorted(crossing_columns), "text_crosses_column_rule",
            "Ada tulisan yang melewati garis kolom di baris ini (kemungkinan cap, coretan, atau tulisan tangan); "
            "isi sel bisa tertutup atau tercampur. Cocokkan dengan PDF sumber.",
        )
        marked += 1
    return marked


def check_repeated_codes(table: dict[str, Any]) -> int:
    """v2.28: a description that repeats one code ("IMPA: 991721, IMPA no:
    991721") but shows two versions differing in one digit holds a misread
    digit. The cell is marked; which version is right is for the reader.
    v2.31: also when one version lost a digit ("999001" and "99001")."""
    rows = table.get("rows") or []
    marked = 0
    for r, row in enumerate(rows):
        if not isinstance(row, list):
            continue
        for c, value in enumerate(row):
            # Codes of five or more characters, mostly digits ("991721", and a
            # misread "99172T" or "99I721").
            numbers = [
                token for token in re.findall(r"(?<![\w.,])[0-9A-Z]{5,}(?![\w]|[.,]\d)", _clean(value))
                if sum(ch.isdigit() for ch in token) >= max(4, len(token) - 1)
            ]

            def _one_apart(a: str, b: str) -> bool:
                if abs(len(a) - len(b)) == 1 and a.isdigit() and b.isdigit():
                    # v2.31: one digit dropped on a faint scan ("999001" read
                    # as "99001" the second time).
                    longer, shorter = (a, b) if len(a) > len(b) else (b, a)
                    return any(longer[:k] + longer[k + 1:] == shorter for k in range(len(longer)))
                if len(a) != len(b) or sum(x != y for x, y in zip(a, b)) != 1:
                    return False
                if not (a.isdigit() or b.isdigit()):
                    return False  # "12345A" / "12345B": two real variant codes
                if a.isdigit() and b.isdigit() and abs(int(a) - int(b)) == 1:
                    return False  # consecutive numbers: a range, not a misread
                return True

            pair = next(
                ((a, b) for i, a in enumerate(numbers) for b in numbers[i + 1:] if _one_apart(a, b)),
                None,
            )
            if pair is None:
                continue
            _mark(
                table, r, [c], "repeated_code_differs",
                f"Kode yang sama tertulis dua kali di sel ini tetapi berbeda satu angka ({pair[0]} dan {pair[1]}). "
                "Salah satunya kemungkinan salah baca; cocokkan dengan PDF sumber.",
            )
            marked += 1
    return marked
