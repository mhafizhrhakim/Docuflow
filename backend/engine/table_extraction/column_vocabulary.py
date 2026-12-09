"""Column-vocabulary correction for short OCR values (v2.22).

Short label columns (units, packaging, currencies, status codes) repeat a few
values many times. When OCR misreads one letter of such a value ("PAOK" for
"PACK", "Ke" for "KG", "do2" for "doz") the misreading is rare while the true
value is common in the same column. A rare value is replaced only when:

* the column is a short-label column: at least eight filled cells, few
  distinct values, every value a single short token;
* the rare value occurs at most twice, and exactly one value of the same
  length in that column differs from it by one substituted character and
  occurs at least five times and five times as often;
* the rare value is not a number (numbers legitimately differ by one digit).

Values that differ by an added or dropped letter ("GM"/"GMS", "NO"/"NOS")
are never merged: those are usually different, real units. Every change is
kept in a source-linked review issue with the original text.

v2.26: a rare value that is itself a standard unit or currency code is kept as
read. Short codes are often one letter apart ("PR" pair / "PC" piece, "PK" /
"PC", "IDR" / "INR"), so one such value among many of the other is a real
different unit, not a misreading. OCR misreadings ("QM", "LTA", "PIEGE") are
not codes and are still corrected.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

_TOKEN = re.compile(r"[^\s]{1,10}")
_NUMBER = re.compile(r"[-+(]?\d[\d.,/]*\)?")

# Units of measure and currencies printed on invoices, delivery notes and
# packing lists (English and Indonesian abbreviations, ISO 4217 currencies).
# Compared case-insensitively. Only used to keep a value as read; never to
# change one.
_KNOWN_CODES = frozenset(code.casefold() for code in """
    PC PCS PCE EA EACH PIECE PIECES PR PRS PAIR PAIRS SET SETS ST BOX BOXES BX
    CTN CTNS CARTON CS CASE CASES PK PKS PKT PKTS PACK PACKS PAC BAG BAGS BTL
    BTLS BOTTLE CAN CANS TIN TINS DRM DRUM DRUMS ROLL ROLLS ROL RL MTR MTRS M CM
    MM KM KG KGS G GR GRM GM GMS MG LTR LTRS LT L ML CL DZ DOZ DOZEN UNIT UNITS
    LOT LS HR HRS DAY DAYS MT TON TONS SHT SHEET REAM PAD TUBE JAR BDL BUNDLE
    COIL FT IN YD SQM M2 M3 CBM GAL QT OZ LB LBS NO NOS NR PAIL TRAY KIT KITS
    PALLET PLT CRATE SACHET STRIP VIAL JOB TRIP MONTH WEEK PAX
    BH BUAH LBR LEMBAR BTG BATANG KLG KALENG DUS PAK IKAT RIM LSN LUSIN KTK
    KOTAK BKS BUNGKUS SAK GLN GALON TBG TABUNG PSG PASANG STEL BOTOL KRG KARUNG
    USD SGD IDR EUR GBP JPY CNY RMB AUD NZD CAD CHF HKD MYR THB PHP INR KRW VND
    NOK SEK DKK AED SAR QAR KWD BHD OMR ZAR BRL MXN TWD PKR BDT LKR MMK BND TRY
""".split())


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _one_substitution(left: str, right: str) -> bool:
    if len(left) != len(right) or left == right:
        return False
    return sum(a != b for a, b in zip(left.casefold(), right.casefold())) == 1


def _label_columns(rows: list[list[Any]], column_count: int) -> dict[int, Counter]:
    columns: dict[int, Counter] = {}
    for column in range(column_count):
        values = [_clean(row[column]) for row in rows if column < len(row) and _clean(row[column])]
        if len(values) < 8:
            continue
        if not all(_TOKEN.fullmatch(value) for value in values):
            continue
        counts = Counter(values)
        if len(counts) > max(3, len(values) * 0.3):
            continue
        if sum(bool(_NUMBER.fullmatch(value)) for value in values) > len(values) * 0.5:
            continue
        columns[column] = counts
    return columns


def correct_ocr_column_vocabulary(table: dict[str, Any]) -> int:
    """Replace one-letter OCR misreadings in short label columns; returns the count."""
    rows = table.get("rows")
    if not isinstance(rows, list) or len(rows) < 8:
        return 0
    column_count = max(
        int(table.get("column_count") or 0),
        max((len(row) for row in rows if isinstance(row, list)), default=0),
    )
    columns = _label_columns([row for row in rows if isinstance(row, list)], column_count)
    changes: list[dict[str, Any]] = []
    for column, counts in columns.items():
        replacements: dict[str, str] = {}
        for value, count in counts.items():
            if count > 2 or _NUMBER.fullmatch(value):
                continue
            stripped = value.rstrip(".,:;")
            if stripped != value and counts.get(stripped, 0) >= 5 and counts[stripped] >= 5 * count:
                replacements[value] = stripped
                continue
            if value.casefold() in _KNOWN_CODES:
                continue  # a real, different unit or currency: kept as read
            candidates = [
                other for other, other_count in counts.items()
                if other_count >= 5 and other_count >= 5 * count and _one_substitution(value, other)
            ]
            if len(candidates) == 1:
                replacements[value] = candidates[0]
        if not replacements:
            continue
        cell_boxes = table.get("cell_source_bboxes") or []
        for row_index, row in enumerate(rows):
            if not isinstance(row, list) or column >= len(row):
                continue
            original = _clean(row[column])
            corrected = replacements.get(original)
            if corrected is None:
                continue
            row[column] = corrected
            bbox = (
                cell_boxes[row_index][column]
                if row_index < len(cell_boxes) and isinstance(cell_boxes[row_index], (list, tuple))
                and column < len(cell_boxes[row_index]) else None
            )
            changes.append({
                "code": "ocr_column_vocabulary_normalized",
                "message": (
                    f"Nilai OCR '{original}' dibaca sebagai '{corrected}' karena '{corrected}' "
                    f"muncul {counts[corrected]} kali di kolom yang sama; cocokkan dengan PDF sumber."
                ),
                "raw_text": original,
                "normalized_text": corrected,
                "row_index": row_index,
                "column_index": column,
                "source_bbox": [round(float(v), 2) for v in bbox] if isinstance(bbox, (list, tuple)) and len(bbox) == 4 else None,
            })
    if not changes:
        return 0
    row_flags = table.setdefault("rows_need_review", [False] * len(rows))
    row_reasons = table.setdefault("row_review_reasons", [[] for _ in rows])
    cell_flags = table.setdefault("cell_review_flags", [[False] * column_count for _ in rows])
    while len(row_flags) < len(rows):
        row_flags.append(False)
    while len(row_reasons) < len(rows):
        row_reasons.append([])
    while len(cell_flags) < len(rows):
        cell_flags.append([False] * column_count)
    for item in changes:
        row_index, column = item["row_index"], item["column_index"]
        while len(cell_flags[row_index]) < column_count:
            cell_flags[row_index].append(False)
        cell_flags[row_index][column] = True
        row_flags[row_index] = True
        if "ocr_column_vocabulary_normalized" not in row_reasons[row_index]:
            row_reasons[row_index].append("ocr_column_vocabulary_normalized")
    table.setdefault("review_issues", []).extend(changes)
    table["review_required"] = True
    table["validation_status"] = "needs_review"
    return len(changes)
