"""Small value repairs for scanned item tables (v2.31).

Found with the OCR stress matrix (fictional documents scanned at 100-300 dpi,
rotated, blurred, noisy, JPEG-compressed, photocopied dark or faded):

* On a dark photocopy the row number and the code are read as one word
  ("1 31000000012"). The code column of that row stays empty and a crop
  re-read of the empty code cell returned a wrong code. When the number fits
  the row sequence and the rest has the shape of the codes in the next column,
  the two are put back in their own columns (and the row is marked).
* OCR reads the letter x between dimensions as the multiplication sign and
  attaches it to one number ("40× 30× 25" for "40 x 30 x 25"). On scanned
  pages the sign is written as x with the same spacing on both sides.
* The inch mark after a fraction is read as a degree sign ("1/2°" for
  1/2"). A fraction is never followed by degrees, so it is written back as
  the inch mark.
* One separator of an amount is misread ("3.290.40" for 3,290.40). Such a
  value fits no number format, so Excel keeps it as text and leaves it out
  of a sum. When every other amount in the column shows which separator is
  the decimal mark, the misread one is written back (and marked).

Nothing is guessed: a value is only moved between cells or re-spaced, never
invented, and a moved value is marked for review.
"""
from __future__ import annotations

import re
from typing import Any

from .occlusion_repair import _mark

_ROW_NUMBER = re.compile(r"\d{1,4}")
_NUMBER_AND_TOKEN = re.compile(r"(\d{1,4})\s+(\S+)")


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _shape(value: str) -> str:
    return re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", value))


def _fits_shapes(token: str, shapes: set[str]) -> bool:
    shape = _shape(token)
    if shape in shapes:
        return True
    if token.isdigit():
        lengths = [len(item) for item in shapes if set(item) == {"9"}]
        return bool(lengths) and min(lengths) - 1 <= len(token) <= max(lengths) + 1
    return False


def _sequence_bounds(values: list[str], index: int) -> tuple[int | None, int | None]:
    previous = next(
        (int(values[k]) for k in range(index - 1, -1, -1) if _ROW_NUMBER.fullmatch(values[k])), None
    )
    following = next(
        (int(values[k]) for k in range(index + 1, len(values)) if _ROW_NUMBER.fullmatch(values[k])), None
    )
    return previous, following


def split_glued_row_numbers(table: dict[str, Any]) -> int:
    """Separate a row number read together with the code beside it."""
    rows = table.get("rows") or []
    if len(rows) < 2 or max((len(row) for row in rows), default=0) < 3:
        return 0
    first = [_clean(row[0]) if row else "" for row in rows]
    second = [_clean(row[1]) if len(row) > 1 else "" for row in rows]
    present = [value for value in first if value]
    plain = [value for value in present if _ROW_NUMBER.fullmatch(value)]
    if len(plain) < 2 or len(plain) < 0.6 * len(present):
        return 0
    numbers = [int(value) for value in plain]
    if numbers != sorted(numbers) or len(set(numbers)) != len(numbers):
        return 0  # not a row-number column
    codes = [value for value in second if value and " " not in value]
    if len(codes) < 2:
        return 0
    shapes = {_shape(value) for value in codes}
    moved = 0
    for index, row in enumerate(rows):
        source = None
        if first[index] and not second[index]:
            source = 0
        elif second[index] and not first[index]:
            source = 1
        if source is None:
            continue
        match = _NUMBER_AND_TOKEN.fullmatch(first[index] if source == 0 else second[index])
        if not match:
            continue
        number, token = int(match.group(1)), match.group(2)
        previous, following = _sequence_bounds(first, index)
        if (previous is not None and number <= previous) or (following is not None and number >= following):
            continue
        if not _fits_shapes(token, shapes):
            continue
        row[0], row[1] = str(number), token
        first[index], second[index] = str(number), token
        _mark(
            table, index, [0, 1], "row_number_split_from_code",
            f"Nomor baris {number} dan kode {token} terbaca menempel jadi satu; "
            "keduanya dikembalikan ke kolomnya masing-masing. Cocokkan dengan PDF sumber.",
        )
        moved += 1
    return moved


_DIMENSION_CHAIN = re.compile(r"\d+(?:[.,]\d+)?(?:\s?[x×]\s?\d+(?:[.,]\d+)?)+")
_SEPARATOR = re.compile(r"\s?[x×]\s?")


def normalize_dimension_marks(table: dict[str, Any]) -> int:
    """Write "40× 30× 25" (OCR) as "40 x 30 x 25" on a scanned page.

    The OCR reads a spaced letter x as the sign "×" and glues it to one side,
    so a chain read with the sign, or with a space at any separator, is
    written with spaced separators. A chain printed tight ("4x16") is kept.
    """
    changed = 0

    def fix(match: re.Match[str]) -> str:
        chain = match.group(0)
        separators = _SEPARATOR.findall(chain)
        if "×" not in chain and all(separator == "x" for separator in separators):
            return chain
        if "×" not in chain and all(separator == " x " for separator in separators):
            return chain
        return _SEPARATOR.sub(" x ", chain)

    for row in table.get("rows") or []:
        for column, value in enumerate(row):
            text = str(value or "")
            if not re.search(r"\d\s?[x×]\s?\d", text):
                continue
            fixed = _DIMENSION_CHAIN.sub(fix, text)
            if fixed != text:
                row[column] = fixed
                changed += 1
    return changed


_FRACTION_DEGREE = re.compile(r"(?<![\d/])(\d{1,2}/\d{1,2})°")


def normalize_inch_marks(table: dict[str, Any]) -> int:
    """Write "1/2°" (OCR) as 1/2" on a scanned page."""
    changed = 0
    for row in table.get("rows") or []:
        for column, value in enumerate(row):
            text = str(value or "")
            if "°" not in text:
                continue
            fixed = _FRACTION_DEGREE.sub(lambda match: match.group(1) + '"', text)
            if fixed != text:
                row[column] = fixed
                changed += 1
    return changed


_EN_VALUE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,4})?|\d+\.\d{1,4}")
_ID_VALUE = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,4})?|\d+,\d{1,4}")
_ALL_DOTS = re.compile(r"(\d{1,3}(?:\.\d{3})+)\.(\d{2})")
_ALL_COMMAS = re.compile(r"(\d{1,3}(?:,\d{3})+),(\d{2})")


def normalize_number_separators(table: dict[str, Any]) -> int:
    """Write "3.290.40" back as "3,290.40" when the column shows the format."""
    rows = table.get("rows") or []
    width = max((len(row) for row in rows if isinstance(row, list)), default=0)
    fixed_cells = 0
    for column in range(width):
        values = [_clean(row[column]) if column < len(row) else "" for row in rows]
        present = [value for value in values if value]
        if len(present) < 3:
            continue
        english = sum(1 for value in present if _EN_VALUE.fullmatch(value))
        indonesian = sum(1 for value in present if _ID_VALUE.fullmatch(value))
        # Plain "12.50" fits only the English pattern; "1.250" fits both
        # readings and is not counted as evidence either way.
        ambiguous = sum(1 for value in present if re.fullmatch(r"\d{1,3}\.\d{3}", value))
        english -= sum(1 for value in present if re.fullmatch(r"\d{1,3}\.\d{3}", value) and _EN_VALUE.fullmatch(value))
        indonesian -= ambiguous
        if english >= 2 and indonesian == 0:
            style = "en"
        elif indonesian >= 2 and english == 0:
            style = "id"
        else:
            continue
        for index, value in enumerate(values):
            if not value:
                continue
            new = None
            dots, commas = _ALL_DOTS.fullmatch(value), _ALL_COMMAS.fullmatch(value)
            if dots and style == "en":
                new = dots.group(1).replace(".", ",") + "." + dots.group(2)
            elif dots and style == "id":
                new = dots.group(1) + "," + dots.group(2)
            elif commas and style == "en":
                new = commas.group(1) + "." + commas.group(2)
            elif commas and style == "id":
                new = commas.group(1).replace(",", ".") + "," + commas.group(2)
            if new is None or new == value:
                continue
            rows[index][column] = new
            _mark(
                table, index, [column], "number_separator_corrected",
                f"Pemisah angka terbaca salah ({value}); ditulis ulang menjadi {new} sesuai format "
                "angka lain di kolom ini. Cocokkan dengan PDF sumber.",
            )
            fixed_cells += 1
    return fixed_cells
