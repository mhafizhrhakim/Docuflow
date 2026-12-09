"""Table titles read from the document: the caption or heading printed above a table.

A title is only ever text that is printed on the page. When no line qualifies,
the table has no ``table_title`` and the interface names it from its columns
instead. Nothing is inferred, translated or invented.

A line above a table is its title when all of these hold:

* it is the nearest text line above the table, close to it (the gap is at
  most a few line heights) and no other table sits in between;
* it starts at or left of the table's middle and overlaps the table's width
  (a section heading at the page margin over an indented table counts);
* it reads like a caption: one run (or two only a word-gap apart), 1-12
  words, mostly letters, starts with a capital/number, has no number except an
  enumeration ("A.", "2)", "Tabel 3"), and is not a "Label: value" or
  "Label     value" line, a "|"-joined subtitle or a sentence;
* it is not the closing line of a paragraph printed just above it (a wider,
  left-aligned line of the same size whose sentence has not ended).

The same rule runs for digital and scanned pages; only the line source differs.
"""
from __future__ import annotations

import re
from typing import Any, Callable

_LABEL_VALUE = re.compile(r":\s*\S")
_ENUMERATION = re.compile(r"\(?[A-Za-z]?\d{1,3}(?:\.\d{1,3})*[.)]?|[A-Za-z][.)]")
_NUMBERED_NOUN = re.compile(r"(?i)tabel|table|lampiran|bagian|section|part|appendix|annex|schedule")
_WORD = re.compile(r"\S+")


def _box(value: Any) -> tuple[float, float, float, float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            x0, y0, x1, y1 = (float(item) for item in value)
        except (TypeError, ValueError):
            return None
        if x1 > x0 and y1 > y0:
            return x0, y0, x1, y1
    return None


def _line_box(line: dict[str, Any]) -> tuple[float, float, float, float] | None:
    runs = [run for run in line.get("runs") or [] if isinstance(run, dict)]
    if not runs:
        return None
    try:
        return (
            min(float(run["x0"]) for run in runs),
            min(float(run["y0"]) for run in runs),
            max(float(run["x1"]) for run in runs),
            max(float(run["y1"]) for run in runs),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _line_text(line: dict[str, Any]) -> str:
    runs = [run for run in line.get("runs") or [] if isinstance(run, dict)]
    return re.sub(r"\s+", " ", " ".join(str(run.get("text") or "") for run in runs)).strip()


def caption_text(text: str) -> str | None:
    """The cleaned caption if ``text`` reads like a table title, else None."""
    value = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(":").strip()
    words = _WORD.findall(value)
    if not words or len(words) > 12 or len(value) > 90:
        return None
    visible = [char for char in value if not char.isspace()]
    letters = sum(char.isalpha() for char in visible)
    if letters < 3 or letters < len(visible) * 0.5:
        return None
    first = value[0]
    if first.isalpha() and first.islower():
        return None  # continues a sentence
    if "|" in value or _LABEL_VALUE.search(value):
        return None
    if value.endswith(".") and len(words) > 4:
        return None  # a sentence, not a caption
    # Numbers only as an enumeration ("A.", "2)", "Tabel 3"). A line carrying
    # a document number, date or amount ("Member No KC-000123", "Valid until
    # 31 Dec 2026") is a document detail printed above the table.
    for index, word in enumerate(words):
        if not any(char.isdigit() for char in word):
            continue
        if index == 0 and _ENUMERATION.fullmatch(word):
            continue
        if index == 1 and _NUMBERED_NOUN.fullmatch(words[0]) and _ENUMERATION.fullmatch(word.rstrip(":")):
            continue
        return None
    return value


def _overlap_of_smaller(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return width * height / smaller if smaller > 0 else 0.0


def assign_table_titles(
    tables: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    *,
    is_bold: Callable[[tuple[float, float, float, float]], bool | None] | None = None,
) -> None:
    """Set ``table_title`` / ``table_title_source`` / ``table_title_bbox`` in place.

    ``is_bold(box)`` tells whether the text in a line box is set in bold (None
    when unknown). Digital pages pass it; scans have no font information.
    """
    table_boxes = [(table, _box(table.get("source_bbox"))) for table in tables]
    placed = [(table, box) for table, box in table_boxes if box is not None]
    measured = []
    for line in lines or []:
        box = _line_box(line)
        if box is None:
            continue
        # Text printed inside any table is that table's content, not a title.
        if any(_overlap_of_smaller(box, other) >= 0.5 for _table, other in placed):
            continue
        measured.append((box, line))
    measured.sort(key=lambda item: (item[0][3], item[0][0]))

    for table, table_box in placed:
        table.pop("table_title", None)
        table.pop("table_title_source", None)
        table.pop("table_title_bbox", None)
        x0, top, x1, _bottom = table_box
        width = x1 - x0
        # OCR boxes are taller than the glyphs, so a caption printed tight
        # above the header can overlap the table's top edge a little (v2.24).
        above = [
            (box, line) for box, line in measured
            if (
                box[3] <= top + 1.5
                or (
                    (box[1] + box[3]) / 2.0 < top
                    and box[3] <= top + (box[3] - box[1]) * 0.35
                )
            )
            and box[0] < x1 and box[2] > x0 - 20.0
        ]
        if not above:
            continue
        box, line = max(above, key=lambda item: (item[0][3], -item[0][0]))
        height = max(1.0, box[3] - box[1])
        if top - box[3] > max(12.0, height * 2.5):
            continue
        if box[0] > x0 + width * 0.5:
            continue
        # Another table between the line and this table owns that space.
        if any(
            other is not table and other_box[1] >= box[3] - 1.0 and other_box[3] <= top + 1.0
            and other_box[0] < x1 and other_box[2] > x0
            for other, other_box in placed
        ):
            continue
        runs = sorted(
            (run for run in line.get("runs") or [] if isinstance(run, dict)),
            key=lambda run: float(run.get("x0", 0.0)),
        )
        if len(runs) > 2:
            continue
        if len(runs) == 2 and float(runs[1].get("x0", 0.0)) - float(runs[0].get("x1", 0.0)) > height * 1.2:
            continue  # "Supplier     PT Contoh Abadi": a label and its value
        title = caption_text(_line_text(line))
        if title is None:
            continue
        # The last, shorter line of a left-aligned paragraph printed in the same
        # size directly above is part of that paragraph.
        previous = [
            (other_box, other_line) for other_box, other_line in measured
            if (other_box[1] + other_box[3]) / 2.0 < box[1]  # above (boxes of tight lines overlap)
            and box[1] - other_box[3] <= height * 0.6
            and abs(other_box[0] - box[0]) <= 3.0
        ]
        if previous:
            prev_box, prev_line = max(previous, key=lambda item: item[0][3])
            prev_height = prev_box[3] - prev_box[1]
            sentence_open = not re.search(r"[.:;!?)]\s*$", _line_text(prev_line))
            # A bold line under regular text is a heading, not the last line of
            # that paragraph (v2.20: "Daftar Barang" under "INVOICE No. ...").
            weight_differs = False
            if is_bold is not None:
                line_bold, previous_bold = is_bold(box), is_bold(prev_box)
                weight_differs = line_bold is True and previous_bold is False
            if (
                sentence_open
                and not weight_differs
                and prev_height >= height * 0.9
                and (prev_box[2] - prev_box[0]) > (box[2] - box[0]) * 1.3
            ):
                continue
        table["table_title"] = title
        table["table_title_source"] = "document"
        table["table_title_bbox"] = [round(value, 2) for value in box]
