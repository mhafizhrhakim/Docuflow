"""Items of a ruled table that prints no rule between its rows (v2.42).

Many invoices and delivery orders rule only the columns: the page has a header
box, vertical lines down to the bottom of the sheet, and the items simply
follow each other. The grid detectors see one physical row there, so every
item ended up in a single cell row ("1 2 3 4 5 6 7 8" in the No. column).

This module looks at the text inside such a tall row. An item starts on a text
line that fills several columns at once (number, code, quantity, unit, ...);
the lines below it that only fill the description belong to that item. Text
printed across the column rules (legal notes, "checked and complete"), totals
and "carried forward" notes are taken out of the last item, and lines above the
first item are kept apart because they continue the last item of the previous
page.

Only observed geometry and the kind of value in each column are used. There
are no header words, vendor names or document types in here, and a row that
does not clearly hold several items is returned unchanged.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
import math
import re
from statistics import median
from typing import Any, Iterable, Sequence

from .text_utils import _clean_cell, next_in_sequence, row_number_value

# A note that the list goes on, or that it ends here. Compared on the letters
# only, because it is often printed spaced out ("- C A R R I E D  F O R W A R D -").
_CARRY_WORDS = (
    r"(?:total|subtotal|amount|jumlah)?"
    r"(?:carr(?:ied|y)(?:forward|over)|broughtforward"
    r"|continue[ds]?(?:(?:on)?(?:the)?next(?:page|sheet)|overleaf)?|tobecontinued|contd"
    r"|bersambung(?:ke\w*)?|(?:ber|di)lanjut(?:kan)?(?:ke\w*)?)"
)
_CARRY_NOTE = re.compile(_CARRY_WORDS)
_END_NOTE = re.compile(r"(?:nothing|noitems?)follows?|endof(?:list|order|invoice|items)|(?:lastitem|akhirdaftar)")
_RULE_LIKE = re.compile(r"[\s_\-–—=~.*·|]{3,}")
_TOTAL_LABEL = re.compile(
    r"\b(?:sub\s*-?\s*total|grand\s+total|net\s+total|total|gst|vat|ppn|pph|tax|pajak|discount|diskon|"
    r"potongan|freight|ongkos\s+kirim|amount\s+due|balance\s+due|dpp|pembulatan|rounding)\b",
    re.IGNORECASE,
)


@dataclass
class _Line:
    """One printed text line inside a physical row, cut at the column rules."""

    y: float
    top: float
    bottom: float
    words: list[tuple[float, float, float, float, str]]
    cells: dict[int, str] = field(default_factory=dict)
    boxes: dict[int, list[float]] = field(default_factory=dict)
    crosses: bool = False
    rule_like: bool = False

    @property
    def text(self) -> str:
        return " ".join(word[4] for word in self.words)

    @property
    def box(self) -> list[float]:
        return [
            round(min(word[0] for word in self.words), 2), round(self.top, 2),
            round(max(word[2] for word in self.words), 2), round(self.bottom, 2),
        ]


def _latin_letters(text: Any) -> str:
    """Only a-z: dashes, dots and marks OCR reads as other scripts drop out."""
    return re.sub(r"[^a-z]+", "", str(text or "").casefold())


def is_carry_note(text: Any) -> bool:
    """"Carried forward" / "bersambung", also when the letters are spaced out."""
    return bool(_CARRY_NOTE.fullmatch(_latin_letters(text)))


def is_end_note(text: Any) -> bool:
    return bool(_END_NOTE.fullmatch(_latin_letters(text)))


def is_rule_like(text: Any) -> bool:
    """A line drawn with characters ("______", "-----", "=====") is not content."""
    value = str(text or "").strip()
    return bool(value) and bool(_RULE_LIKE.fullmatch(value))


def value_like(text: str) -> bool:
    """Short and mostly digits: a quantity, price, code, date or row number."""
    compact = re.sub(r"\s+", "", text)
    if not compact or len(compact) > 24:
        return False
    alnum = [character for character in compact if character.isalnum()]
    digits = sum(character.isdigit() for character in alnum)
    return bool(alnum) and digits >= max(1, math.ceil(len(alnum) * 0.4))


def number_like(text: str) -> bool:
    """A quantity or amount, with an optional currency mark or unit beside it."""
    compact = re.sub(r"\s+", "", text)
    if not re.search(r"\d", compact):
        return False
    return bool(re.fullmatch(r"[A-Za-z$€£¥₹.]{0,4}[(\-+−]?[\dOoSs][\dOoSs.,']*[)%\-]?[A-Za-z]{0,3}\.?", compact))


def _column_edges(cells: Sequence[Any], fallback: Sequence[Sequence[Any]]) -> list[float] | None:
    """Left edges of every column plus the right edge of the last one."""
    count = len(cells)
    if count < 3:
        return None
    lefts: list[float] = []
    rights: list[float] = []
    for column in range(count):
        box = cells[column] if column < len(cells) else None
        if not (isinstance(box, (list, tuple)) and len(box) == 4):
            others = [
                row[column] for row in fallback
                if column < len(row) and isinstance(row[column], (list, tuple)) and len(row[column]) == 4
            ]
            if not others:
                return None
            box = [
                float(median([float(other[0]) for other in others])), 0.0,
                float(median([float(other[2]) for other in others])), 0.0,
            ]
        lefts.append(float(box[0]))
        rights.append(float(box[2]))
    edges = lefts + [rights[-1]]
    if any(right - left < 2.0 for left, right in zip(edges, edges[1:])):
        return None
    return edges


def _starts_on_other_lines(
    lines: list[list[tuple[float, float, float, float, str]]], columns: list[list[int]],
) -> list[dict[int, list[float]]]:
    """For every line, where the text of each column starts on the other lines."""
    first = [
        {column: word[0] for word, column in reversed(list(zip(line, own)))} for line, own in zip(lines, columns)
    ]
    starts: dict[int, list[float]] = {}
    for line in first:
        for column, x0 in line.items():
            starts.setdefault(column, []).append(x0)
    result = []
    for line in first:
        others = {column: list(values) for column, values in starts.items()}
        for column, x0 in line.items():
            others[column].remove(x0)
        result.append(others)
    return result


def _columns_of_words(
    line: list[tuple[float, float, float, float, str]], columns: list[int], space: float,
    starts: dict[int, list[float]],
) -> list[int]:
    """Column of every word of a line, with text that runs over a rule kept together.

    ``columns`` says in which column each word starts. A long description may
    print its last word past the rule ("... ROLLER HOSE" | "(1   20"). That
    word is one space from the text before it, and the value of the next
    column stands clearly apart from it, or the line holds no values at all.
    In the last case the column must have its value on another line of the row,
    printed at another place (``starts``: left edges per column on the other
    lines). A form that prints "SALES CONTACT" up to the rule and the name
    right behind it has one text in each cell.
    """
    result = list(columns)
    near = max(space * 1.35, space + 0.6)
    position = 1
    while position < len(line):
        before, word = line[position - 1], line[position]
        if (
            columns[position] != columns[position - 1] + 1 or word[0] - before[2] > near
            or sum(character.isalpha() for character in before[4]) < 2
        ):
            position += 1
            continue
        end = position + 1
        while end < len(line) and columns[end] == columns[position] and line[end][0] - line[end - 1][2] <= near:
            end += 1
        value_follows = end < len(line) and columns[end] == columns[position]
        others = starts.get(columns[position])
        wrapped_line = (
            set(columns) == {columns[position - 1], columns[position]}
            and bool(others) and all(abs(left - word[0]) > 1.5 for left in others)
        )
        if value_follows and line[end][0] - line[end - 1][2] >= space * 2.0 or not value_follows and wrapped_line:
            result[position:end] = [result[position - 1]] * (end - position)
        position = end
    return result


def _word_space(lines: Iterable[list[tuple[float, float, float, float, str]]], height: float) -> float:
    gaps = [b[0] - a[2] for line in lines for a, b in zip(line, line[1:]) if 0.0 < b[0] - a[2] < height]
    return float(median(gaps)) if gaps else height * 0.25


def whole_words_in_row(
    texts: Sequence[Any], cells: Sequence[Any], words: Iterable[Sequence[Any]],
) -> list[Any] | None:
    """Cell texts of a ruled row when text runs over a column rule, else None.

    The grid reader cuts such text at the rule, letter by letter ("BATTE" |
    "RY 12"). A word belongs to the cell it starts in.
    """
    boxes = [(index, cell) for index, cell in enumerate(cells) if isinstance(cell, (list, tuple)) and len(cell) == 4]
    if len(boxes) < 2 or len(texts) < len(cells):
        return None
    left, right = min(cell[0] for _index, cell in boxes), max(cell[2] for _index, cell in boxes)
    top, bottom = min(cell[1] for _index, cell in boxes), max(cell[3] for _index, cell in boxes)
    picked: list[tuple[tuple[float, float, float, float, str], int]] = []
    for word in words:
        x0, y0, x1, y1 = (float(value) for value in word[:4])
        middle, anchor = (y0 + y1) / 2.0, x0 + min((x1 - x0) / 2.0, (y1 - y0) * 0.25)
        text = _clean_cell(word[4])
        if not text or not (top <= middle <= bottom and left - 1.0 <= anchor <= right):
            continue
        column = next(
            (index for index, cell in boxes if cell[0] - 0.5 <= anchor < cell[2] and cell[1] <= middle <= cell[3]), None,
        )
        if column is not None:
            picked.append(((x0, y0, x1, y1, text), column))
    if not picked:
        return None
    height = float(median([word[3] - word[1] for word, _column in picked]))
    lines: list[list[tuple[tuple[float, float, float, float, str], int]]] = []
    for word, column in sorted(picked, key=lambda item: (item[0][1] + item[0][3]) / 2.0):
        center = (word[1] + word[3]) / 2.0
        if lines and abs(center - (lines[-1][0][0][1] + lines[-1][0][0][3]) / 2.0) <= max(1.5, height * 0.4):
            lines[-1].append((word, column))
        else:
            lines.append([(word, column)])
    for line in lines:
        line.sort(key=lambda item: item[0][0])
    space = _word_space([[word for word, _column in line] for line in lines], height)
    margin = max(1.0, height * 0.12)
    ends = {index: cell[2] for index, cell in boxes}
    touched: set[int] = set()
    parts: dict[int, list[str]] = {}
    elsewhere = _starts_on_other_lines(
        [[word for word, _column in line] for line in lines], [[column for _word, column in line] for line in lines],
    )
    for line, starts in zip(lines, elsewhere):
        own = [word for word, _column in line]
        started = [column for _word, column in line]
        columns = _columns_of_words(own, started, space, starts)
        for word, before, column in zip(own, started, columns):
            if before != column:
                touched.update((before, column))
            elif word[2] > ends[column] + margin and column + 1 in ends:
                touched.update((column, column + 1))
        for column in dict.fromkeys(columns):
            parts.setdefault(column, []).append(" ".join(word[4] for word, own_column in zip(own, columns) if own_column == column))
    if not touched:
        return None
    return ["\n".join(parts.get(index, [])) if index in touched else value for index, value in enumerate(texts)]


def _text_lines(words: Iterable[Sequence[Any]], box: Sequence[float], edges: list[float]) -> list[_Line]:
    """Words of one physical row as text lines, each word in its column."""
    left, top, right, bottom = (float(value) for value in box)
    picked: list[tuple[float, float, float, float, str]] = []
    for word in words:
        if len(word) < 5:
            continue
        text = _clean_cell(word[4])
        if not text:
            continue
        x0, y0, x1, y1 = (float(value) for value in word[:4])
        if x1 <= x0 or y1 <= y0:
            continue
        # Text starts inside its own cell; a long word may run over the rule on
        # its right, so the start of the word decides, not its middle.
        anchor = x0 + min((x1 - x0) / 2.0, (y1 - y0) * 0.6)
        if left - 1.0 <= anchor <= right + 1.0 and top <= (y0 + y1) / 2.0 <= bottom:
            picked.append((x0, y0, x1, y1, text))
    if not picked:
        return []
    height = float(median([word[3] - word[1] for word in picked]))
    tolerance = max(1.5, height * 0.5)
    groups: list[list[tuple[float, float, float, float, str]]] = []
    centers: list[float] = []
    for word in sorted(picked, key=lambda item: (item[1] + item[3]) / 2.0):
        center = (word[1] + word[3]) / 2.0
        if groups and center - centers[-1] <= tolerance:
            groups[-1].append(word)
            centers[-1] = float(median([(item[1] + item[3]) / 2.0 for item in groups[-1]]))
        else:
            groups.append([word])
            centers.append(center)
    lines: list[_Line] = []
    for group in groups:
        group.sort(key=lambda item: item[0])
    space = _word_space(groups, height)
    columns = [[
        min(len(edges) - 2, max(0, bisect_right(edges, word[0] + min((word[2] - word[0]) / 2.0, (word[3] - word[1]) * 0.6)) - 1))
        for word in group
    ] for group in groups]
    for group, center, started, starts in zip(groups, centers, columns, _starts_on_other_lines(groups, columns)):
        line = _Line(
            y=center, top=min(word[1] for word in group), bottom=max(word[3] for word in group), words=group,
        )
        by_column: dict[int, list[tuple[float, float, float, float, str]]] = {}
        for word, column in zip(group, _columns_of_words(group, started, space, starts)):
            by_column.setdefault(column, []).append(word)
        for column, items in by_column.items():
            line.cells[column] = " ".join(item[4] for item in items)
            line.boxes[column] = [
                round(min(item[0] for item in items), 2), round(min(item[1] for item in items), 2),
                round(max(item[2] for item in items), 2), round(max(item[3] for item in items), 2),
            ]
        line.rule_like = is_rule_like(line.text)
        line.crosses = _runs_across_rules(group, edges, height, space)
        lines.append(line)
    return lines


def _runs_across_rules(
    words: list[tuple[float, float, float, float, str]], edges: list[float], height: float, space: float,
) -> bool:
    """One phrase printed straight through several column rules.

    Values keep inside their columns. A sentence that starts in the code
    column and runs on under quantity and price was printed over the table (a
    legal note, a receipt text). A single long description that spills over
    the next rule crosses one rule only and does not count.
    """
    inner = edges[1:-1]
    if len(words) < 3 or len(inner) < 2:
        return False
    margin = max(0.8, height * 0.10)
    # In narrow columns the whole line of an item can look like one run. Its
    # row number and values still stand apart; a number in a sentence does not.
    apart = max(space * 1.8, height * 0.4)
    runs: list[list[tuple[float, float, float, float, str]]] = [[words[0]]]
    for word in words[1:]:
        gap = word[0] - runs[-1][-1][2]
        if gap > height * 1.25 or gap > apart and (number_like(word[4]) or number_like(runs[-1][-1][4])):
            runs.append([word])
        else:
            runs[-1].append(word)
    for run in runs:
        if len(run) < 3:
            continue
        cut = {
            index for index, edge in enumerate(inner) for word in run
            if word[0] < edge - margin and word[2] > edge + margin
        }
        passed = {
            index for index, edge in enumerate(inner)
            if run[0][0] < edge - margin and run[-1][2] > edge + margin
        }
        text = "".join(word[4] for word in run)
        letters = sum(character.isalpha() for character in text)
        digits = sum(character.isdigit() for character in text)
        if len(passed) >= 2 and cut and letters >= 3 * max(1, digits):
            return True
    return False


@dataclass
class _Reading:
    """What the text lines of one physical row say about its items."""

    lines: list[_Line]
    edges: list[float]
    anchors: list[int]
    text_column: int
    value_columns: set[int]
    number_columns: set[int]
    sequence: bool
    pure: bool


def _read_items(lines: list[_Line], edges: list[float]) -> _Reading:
    usable = [line for line in lines if not line.crosses and not line.rule_like]
    presence: dict[int, int] = {}
    letters: dict[int, int] = {}
    for line in usable:
        for column, text in line.cells.items():
            presence[column] = presence.get(column, 0) + 1
            letters[column] = letters.get(column, 0) + sum(character.isalpha() for character in text)
    empty = _Reading(lines, edges, [], -1, set(), set(), False, False)
    if len(presence) < 3:
        return empty
    text_column = max(presence, key=lambda column: (letters.get(column, 0), presence[column]))
    needed = max(3, math.ceil(len(presence) * 0.5))
    anchors = [
        index for index, line in enumerate(lines)
        if not line.crosses and not line.rule_like and len(line.cells) >= needed
        and any(value_like(text) for column, text in line.cells.items() if column != text_column)
    ]
    if not anchors:
        return empty
    value_columns: set[int] = set()
    number_columns: set[int] = set()
    for column in presence:
        if column == text_column:
            continue
        values = [lines[index].cells[column] for index in anchors if column in lines[index].cells]
        if len(values) < max(1, math.ceil(len(anchors) * 0.6)):
            continue
        value_columns.add(column)
        if sum(number_like(value) for value in values) >= 0.8 * len(values):
            number_columns.add(column)
    # A real item line carries a number in one of the number columns.
    anchors = [
        index for index in anchors
        if any(number_like(lines[index].cells.get(column, "")) for column in number_columns)
    ] if number_columns else []
    if not anchors:
        return empty
    first_column = min(presence)
    numbers = [row_number_value(lines[index].cells.get(first_column, "")) for index in anchors]
    known = [(position, number) for position, number in enumerate(numbers) if number is not None]
    steps = [
        next_in_sequence(a, b) or (b - a == q - p and b > a)
        for (p, a), (q, b) in zip(known, known[1:])
    ]
    sequence = len(known) >= 2 and len(known) >= 0.6 * len(anchors) and sum(steps) >= max(1, math.ceil(len(steps) * 0.8))
    last = anchors[-1]
    with_values = [
        index for index, line in enumerate(lines[:last + 1])
        if not line.crosses and not line.rule_like and any(column in value_columns for column in line.cells)
    ]
    pure = len(anchors) >= 0.7 * max(1, len(with_values))
    return _Reading(lines, edges, anchors, text_column, value_columns, number_columns, sequence, pure)


def _holds_several_items(reading: _Reading) -> bool:
    if len(reading.anchors) < 2 or len(reading.value_columns) < 2 or not reading.number_columns:
        return False
    if reading.sequence:
        return True
    if not reading.pure:
        return False
    # Every line an anchor: one line per item, or a cell row that lists
    # several lines in each cell. Two number columns tell them apart.
    wrapped = any(
        index not in reading.anchors and not line.crosses and not line.rule_like
        for index, line in enumerate(reading.lines[reading.anchors[0]:reading.anchors[-1] + 1], start=reading.anchors[0])
    )
    return len(reading.number_columns) >= (1 if wrapped else 2)


def _line_pitch(lines: list[_Line]) -> float:
    steps = [b.y - a.y for a, b in zip(lines, lines[1:]) if b.y > a.y]
    if not steps:
        return max(1.0, lines[0].bottom - lines[0].top) if lines else 1.0
    steps.sort()
    # The tightest regular spacing is the line spacing; item gaps are wider.
    return float(median(steps[: max(1, math.ceil(len(steps) * 0.7))]))


def _item_starts(reading: _Reading) -> list[int]:
    """Index of the first line of every item.

    Normally an item starts on its own value line. On a table whose values are
    centred beside a taller description (the rules between the items faded on
    the scan) the item starts above it. Blank space decides: when the clear
    gaps between two value lines keep lying above the line before the next
    value line, and the values then sit in the middle of their items, the gaps
    are the item borders.
    """
    lines, anchors = reading.lines, reading.anchors
    pitch = _line_pitch(lines)
    borders: list[int | None] = []
    above = 0
    elsewhere = 0
    for upper, lower in zip(anchors, anchors[1:]):
        if lower - upper < 2:
            borders.append(lower)
            continue
        gaps = [(lines[index + 1].top - lines[index].bottom, index + 1) for index in range(upper, lower)]
        widest, border = max(gaps, key=lambda item: item[0])
        others = sorted(gap for gap, index in gaps if index != border)
        typical = float(median(others)) if others else 0.0
        if widest - typical < max(1.2, pitch * 0.22):
            borders.append(None)
            continue
        borders.append(border)
        if border == lower:
            above += 1
        else:
            elsewhere += 1
    centred = elsewhere >= 2 and elsewhere > above
    if centred:
        starts = [0] + [border if border is not None else lower for border, lower in zip(borders, anchors[1:])]
        balanced = on_both_sides = 0
        for position, anchor in enumerate(anchors):
            end = starts[position + 1] if position + 1 < len(starts) else None
            if end is None:
                continue
            before, after = anchor - starts[position], end - 1 - anchor
            balanced += abs(before - after) <= 1
            on_both_sides += before >= 1 and after >= 1
        # Text above the values but never below them is a heading, not the
        # upper half of a description.
        if on_both_sides and balanced >= 0.7 * max(1, len(anchors) - 1):
            return starts
    return list(anchors)


_HEADING_NUMBER = re.compile(r"\(?\d{1,3}[.)]*\s*(?=[^\W\d_])")


def _block_above(lines: list[_Line], item: int, first_allowed: int, pitch: float) -> int | None:
    """First line of a short block that stands apart right above an item.

    The block is separated from the text above it by a blank space and is not
    farther from the item below it than from that text.
    """
    for first in range(item - 1, max(first_allowed, item - 2) - 1, -1):
        if first <= 0:
            return None
        above = lines[first].y - lines[first - 1].y
        inner = [b.y - a.y for a, b in zip(lines[first:item - 1], lines[first + 1:item])]
        if any(step > pitch * 1.35 for step in inner):
            return None
        below = lines[item].y - lines[item - 1].y
        if above >= max(pitch * 1.35, pitch + 2.0) and below <= above + 0.5:
            return first
        # In a list of one-line items the usual line distance is that between
        # two items. A line clearly closer to the item below it belongs there.
        if above >= pitch + 2.0 and above >= below * 1.35:
            return first
    return None


def _reads_as_heading(lines: list[_Line], text_column: int) -> bool:
    for line in lines:
        if line.crosses or line.rule_like or set(line.cells) != {text_column}:
            return False
        text = _HEADING_NUMBER.sub("", line.text.strip(), count=1)
        if re.search(r"\d", text) or len(re.findall(r"[^\W\d_]", text)) < 3 or len(text.split()) > 6:
            return False
    return True


def _headings_between(reading: _Reading, starts: list[int]) -> dict[int, int]:
    """{position of an item: first line of the heading printed above it}.

    "DECK STORES" on its own line between two items names the items below it.
    It is recognised by the blank space above it and only as an exception: a
    list in which many items end with a detached line prints its items that way.
    """
    pitch = _line_pitch(reading.lines)
    found: dict[int, int] = {}
    detached = 0
    for position in range(1, len(starts)):
        first = _block_above(reading.lines, starts[position], reading.anchors[position - 1] + 1, pitch)
        if first is None:
            continue
        detached += 1
        if _reads_as_heading(reading.lines[first:starts[position]], reading.text_column):
            found[position] = first
    pairs = len(starts) - 1
    return found if pairs >= 2 and detached <= max(1, pairs * 0.25) else {}


def _value_line_note(reading: _Reading, row: int) -> dict[str, Any]:
    """Where the values stand on a sheet that holds a single item.

    With one item nothing on the sheet tells whether the lines above its
    values are its own (values centred beside a tall text) or the rest of the
    last description of the previous page. The document pass knows how the
    previous page prints its items.
    """
    anchor = reading.anchors[0]
    head = [line for line in reading.lines[:anchor] if not line.rule_like]
    note: dict[str, Any] = {"row": row, "values_on_first_line": anchor == 0 and len(reading.lines) > 1}
    if head and all(not line.crosses and set(line.cells) == {reading.text_column} for line in head):
        boxes = [line.boxes[reading.text_column] for line in head]
        note["above"] = {
            "text": _clean_cell(_join(head, reading.text_column, " ")),
            "column": reading.text_column,
            "lines": len(head),
            "source_bbox": [
                min(box[0] for box in boxes), min(box[1] for box in boxes),
                max(box[2] for box in boxes), max(box[3] for box in boxes),
            ],
            "rest_top": round((head[-1].bottom + reading.lines[anchor].top) / 2.0, 2),
        }
    return note


def _is_total_line(line: _Line, text_column: int | None = None) -> bool:
    """"TOTAL" with an amount in a column right of it, and no description."""
    if line.crosses or line.rule_like or text_column is not None and text_column in line.cells:
        return False
    labels = [column for column, text in line.cells.items() if _TOTAL_LABEL.search(text)]
    return bool(labels) and any(column > min(labels) and number_like(text) for column, text in line.cells.items())


def _last_item_end(reading: _Reading, start: int) -> int:
    """First line after the last item's own text (totals, notes, footer)."""
    lines = reading.lines
    anchor = reading.anchors[-1]
    pitch = _line_pitch(lines)
    for index in range(max(anchor, start) + 1, len(lines)):
        line = lines[index]
        if line.crosses or line.rule_like or is_carry_note(line.text) or is_end_note(line.text):
            return index
        own = line.cells.get(reading.text_column, "")
        if is_carry_note(own) or is_end_note(own):
            return index
        in_numbers = {column: text for column, text in line.cells.items() if column in reading.number_columns}
        # Words in a number column ("TOTAL" beside the amount) or an amount
        # beside a total label close the list; neither is a wrapped line.
        if any(re.search(r"[A-Za-zÀ-ž]{3,}", text) for text in in_numbers.values()):
            return index
        if in_numbers and _TOTAL_LABEL.search(line.text) or _is_total_line(line, reading.text_column):
            return index
        previous = lines[index - 1]
        if line.top - previous.bottom > pitch * 2.2:
            return index
    return len(lines)


def _join(lines: list[_Line], column: int, separator: str) -> str:
    return separator.join(line.cells[column] for line in lines if column in line.cells and not line.rule_like)


def split_open_rows(candidate: dict[str, Any], words: Iterable[Sequence[Any]]) -> dict[str, Any] | None:
    """Give every item of a ruled candidate its own row, or None if nothing changes.

    ``candidate`` is the raw grid of a detector (rows, cell and row boxes in
    page coordinates) and ``words`` are the page's words in the same frame.
    A grid that is left as it is but holds one item gets a ``value_line`` note.
    """
    rows = candidate.get("rows") or []
    row_boxes = candidate.get("row_bboxes") or []
    cell_boxes = candidate.get("cell_bboxes") or []
    if not rows or len(row_boxes) < len(rows) or len(cell_boxes) < len(rows):
        return None
    words = [word for word in words if len(word) >= 5]
    readings: list[_Reading | None] = []
    for index in range(len(rows)):
        box = row_boxes[index]
        edges = _column_edges(cell_boxes[index], cell_boxes) if box else None
        lines = _text_lines(words, box, edges) if edges else []
        readings.append(_read_items(lines, edges) if edges and lines else None)

    several = [index for index, reading in enumerate(readings) if reading and _holds_several_items(reading)]
    single = [index for index, reading in enumerate(readings) if reading and len(reading.anchors) == 1]
    # In a table with a rule under every item, one row with two value lines is
    # one item with two deliveries or prices. Only running row numbers prove
    # that such a row holds two items.
    if len(single) > len(several):
        several = [index for index in several if readings[index].sequence]
    trimmed = [
        index for index in single
        if index == max(range(len(rows)), key=lambda row: row) and _has_foreign_tail(readings[index])
    ] if not several else []
    if not several and not trimmed:
        if len(single) == 1:
            candidate["value_line"] = _value_line_note(readings[single[0]], single[0])
        return _only_wrapped_text(candidate, readings) or _only_totals(candidate, readings)

    new_rows: list[list[str]] = []
    new_multiline: list[list[str]] = []
    new_row_boxes: list[Any] = []
    new_cell_boxes: list[list[Any]] = []
    multiline = candidate.get("multiline_rows") or []
    positions: dict[int, int] = {}
    leading: list[dict[str, Any]] = []
    footer: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    carries_forward = False
    list_closed = False
    values_on_first_line = True
    item_rows = wrapped_items = 0
    first_open = min(several + trimmed)
    for index, row in enumerate(rows):
        positions[index] = len(new_rows)
        reading = readings[index]
        if list_closed and _is_page_footer_row(reading):
            footer.extend({"text": line.text, "source_bbox": line.box} for line in reading.lines if not line.rule_like)
            continue
        if index not in several and index not in trimmed or reading is None:
            new_rows.append(row)
            new_multiline.append(multiline[index] if index < len(multiline) else row)
            new_row_boxes.append(row_boxes[index])
            new_cell_boxes.append(cell_boxes[index])
            continue
        lines, edges = reading.lines, reading.edges
        starts = _item_starts(reading) if index in several else [reading.anchors[0]]
        values_on_first_line = values_on_first_line and starts == reading.anchors
        end = _last_item_end(reading, starts[-1])
        headings = _headings_between(reading, starts)
        head = [line for line in lines[:starts[0]] if not line.rule_like]
        if head and index == first_open:
            label_rows = _header_lines(head, reading)
            for line in label_rows:
                cells = [line.cells.get(column, "") for column in range(len(edges) - 1)]
                new_rows.append(cells)
                new_multiline.append(list(cells))
                new_row_boxes.append((edges[0], line.top, edges[-1], line.bottom))
                new_cell_boxes.append([
                    (edges[column], line.top, edges[column + 1], line.bottom) for column in range(len(edges) - 1)
                ])
            head = [line for line in head if line not in label_rows]
            leading.extend(_text_above(head, reading, starts, headings))
        elif head:
            starts[0] = 0
        borders = [float(row_boxes[index][1]) if index != first_open or not head else (head[-1].bottom + lines[starts[0]].top) / 2.0]
        for position, start in enumerate(starts[1:], start=1):
            start = headings.get(position, start)
            borders.append((lines[start - 1].bottom + lines[start].top) / 2.0)
        tail_top = lines[end].top if end < len(lines) else None
        last_bottom = lines[end - 1].bottom
        borders.append((last_bottom + tail_top) / 2.0 if tail_top is not None else min(float(row_boxes[index][3]), last_bottom + max(2.0, _line_pitch(lines) * 0.5)))
        for position, start in enumerate(starts):
            stop = headings.get(position + 1, starts[position + 1]) if position + 1 < len(starts) else end
            if position in headings:
                title = lines[headings[position]:start]
                sections.append({"text": " ".join(line.text for line in title), "source_bbox": _union(line.box for line in title)})
            own: list[_Line] = []
            for line in lines[start:stop]:
                if line.crosses:
                    sections.append({"text": line.text, "source_bbox": line.box})
                else:
                    own.append(line)
            top, bottom = borders[position], borders[position + 1]
            new_rows.append([_clean_cell(_join(own, column, " ")) for column in range(len(edges) - 1)])
            new_multiline.append([_join(own, column, "\n") for column in range(len(edges) - 1)])
            new_row_boxes.append((edges[0], top, edges[-1], bottom))
            new_cell_boxes.append([(edges[column], top, edges[column + 1], bottom) for column in range(len(edges) - 1)])
            item_rows += 1
            wrapped_items += len(own) > 1
        for line in lines[end:]:
            if line.rule_like:
                continue
            if is_carry_note(line.text) or is_carry_note(line.cells.get(reading.text_column, "")):
                carries_forward = True
            footer.append({"text": line.text, "source_bbox": line.box})
        if any(line.crosses or is_end_note(line.text) for line in lines[end:]):
            list_closed = True

    positions[len(rows)] = len(new_rows)
    result = dict(candidate)
    result.update({
        "rows": new_rows,
        "multiline_rows": new_multiline,
        "row_bboxes": new_row_boxes,
        "cell_bboxes": new_cell_boxes,
        "empty_bands": [
            {**band, "before_row": positions.get(int(band.get("before_row", 0)), int(band.get("before_row", 0)))}
            for band in candidate.get("empty_bands") or []
        ],
        "open_rows": {
            "item_rows": item_rows,
            "leading": leading,
            "footer": footer,
            "sections": sections,
            "carries_forward": carries_forward,
            "values_on_first_line": values_on_first_line,
            "wrapped_items": wrapped_items,
            "grid_bottom": round(max(float(box[3]) for box in row_boxes if box), 2),
        },
    })
    return result


def _union(boxes: Iterable[Sequence[float]]) -> list[float]:
    left, top, right, bottom = zip(*boxes)
    return [min(left), min(top), max(right), max(bottom)]


def _text_above(
    head: list[_Line], reading: _Reading, starts: list[int], headings: dict[int, int],
) -> list[dict[str, Any]]:
    """Text above the first item, with a heading kept apart from loose lines.

    The rest of a description from the previous page is followed by the first
    item at the usual distance between two items. A heading stands apart.
    """
    if not head:
        return []
    lines = reading.lines
    pitch = _line_pitch(lines)
    between_items = [
        lines[start].y - lines[start - 1].y for position, start in enumerate(starts)
        if position > 0 and start > 0 and position not in headings
    ]
    usual = float(median(between_items)) if between_items else pitch
    under_heading = [lines[starts[position]].y - lines[starts[position] - 1].y for position in headings]
    first = _block_above(lines, starts[0], 1, pitch)
    heading: list[_Line] = []
    if first is not None and _reads_as_heading(lines[first:starts[0]], reading.text_column):
        heading = [line for line in head if line in lines[first:starts[0]]]
    elif (
        len(head) <= 2 and len(between_items) >= 2 and lines[starts[0]].y - lines[starts[0] - 1].y >= usual + max(2.0, pitch * 0.25)
        and _reads_as_heading(head, reading.text_column)
    ):
        heading = list(head)
    entries = _loose_text([line for line in head if line not in heading], reading.text_column)
    distance = lines[starts[0]].y - lines[starts[0] - 1].y
    like_a_heading = bool(under_heading) and abs(distance - float(median(under_heading))) < abs(distance - usual)
    if not heading and not like_a_heading and distance <= usual + max(1.5, pitch * 0.15):
        for entry in entries:
            entry["tight"] = True
    for entry in _loose_text(heading, reading.text_column):
        entry["apart"] = True
        entries.append(entry)
    return entries


def _only_wrapped_text(
    candidate: dict[str, Any], readings: list[_Reading | None],
) -> dict[str, Any] | None:
    """An item grid that holds nothing but the end of the last description.

    When a long description runs over to a new sheet, that sheet repeats the
    ruled header and may carry only the remaining lines. They used to vanish,
    because one filled cell is not enough for an item row.
    """
    rows = candidate.get("rows") or []
    if len(rows) != 2 or any(reading and reading.anchors for reading in readings):
        return None
    labels = [str(value or "").strip() for value in rows[0]]
    if sum(bool(re.search(r"[A-Za-zÀ-ž]", label)) for label in labels) < 3 or any(re.search(r"\d", label) for label in labels):
        return None
    reading = readings[1]
    if reading is None or not reading.lines:
        return None
    pitch = _line_pitch(reading.lines)
    own: list[_Line] = []
    for line in reading.lines:
        if line.crosses or line.rule_like or is_carry_note(line.text) or is_end_note(line.text):
            break
        if own and line.top - own[-1].bottom > pitch * 2.2:
            break
        # The totals may follow the last lines on the same sheet.
        if own and _TOTAL_LABEL.search(line.text) and any(
            number_like(text) for column, text in line.cells.items() if column not in own[0].cells
        ):
            break
        own.append(line)
    columns = {column for line in own for column in line.cells}
    if not own or len(columns) != 1:
        return None
    column = next(iter(columns))
    text = _clean_cell(_join(own, column, " "))
    widths = [right - left for left, right in zip(reading.edges, reading.edges[1:])]
    if widths[column] < max(widths) * 0.6 or len(re.findall(r"[A-Za-zÀ-ž]", text)) < 4 or _TOTAL_LABEL.search(text):
        return None
    count = len(reading.edges) - 1
    values = [text if index == column else "" for index in range(count)]
    top, bottom = float(candidate["row_bboxes"][1][1]), own[-1].bottom + 2.0
    result = dict(candidate)
    result.update({
        "rows": [rows[0], values],
        "multiline_rows": [
            (candidate.get("multiline_rows") or rows)[0],
            [_join(own, column, "\n") if index == column else "" for index in range(count)],
        ],
        "row_bboxes": [candidate["row_bboxes"][0], (reading.edges[0], top, reading.edges[-1], bottom)],
        "cell_bboxes": [
            candidate["cell_bboxes"][0],
            [(reading.edges[index], top, reading.edges[index + 1], bottom) for index in range(count)],
        ],
        "open_rows": {
            "item_rows": 0,
            "wrapped_text_only": True,
            "leading": [],
            "footer": [
                {"text": line.text, "source_bbox": line.box}
                for line in reading.lines[len(own):] if not line.rule_like
            ],
            "sections": [],
            "grid_bottom": round(float(candidate["row_bboxes"][1][3]), 2),
            "carries_forward": any(is_carry_note(line.text) for line in reading.lines[len(own):]),
        },
    })
    return result


def _only_totals(candidate: dict[str, Any], readings: list[_Reading | None]) -> dict[str, Any] | None:
    """An item grid that prints the totals and the page's notes, but no item.

    The row is taken out. The totals are published as such from the text of
    the page, and a note printed across the columns is no longer cut into
    cells ("RETURNED WITH" | "IN MAY").
    """
    rows = candidate.get("rows") or []
    if len(rows) != 2 or any(reading and reading.anchors for reading in readings) or readings[1] is None:
        return None
    labels = [str(value or "").strip() for value in rows[0]]
    if sum(bool(re.search(r"[A-Za-zÀ-ž]", label)) for label in labels) < 3 or any(re.search(r"\d", label) for label in labels):
        return None
    lines = readings[1].lines
    # Whatever stands below a note printed across the columns is page text.
    note = next((index for index, line in enumerate(lines) if line.crosses), None)
    own = [line for line in lines[:note] if not (line.rule_like or is_carry_note(line.text) or is_end_note(line.text))]
    totals = [line for line in own if _is_total_line(line)]
    beside = {column for line in totals for column in line.cells}
    if note is None or not totals or not all(
        line in totals or set(line.cells) <= beside and _TOTAL_LABEL.search(line.text) for line in own
    ):
        return None
    result = dict(candidate)
    result.update({
        "rows": rows[:1],
        "multiline_rows": (candidate.get("multiline_rows") or rows)[:1],
        "row_bboxes": candidate["row_bboxes"][:1],
        "cell_bboxes": candidate["cell_bboxes"][:1],
        "open_rows": {
            "item_rows": 0, "leading": [], "sections": [], "carries_forward": False,
            "footer": [{"text": line.text, "source_bbox": line.box} for line in lines if not line.rule_like],
            "grid_bottom": round(float(candidate["row_bboxes"][1][3]), 2),
        },
    })
    return result


def _is_page_footer_row(reading: _Reading | None) -> bool:
    """A ruled band below a finished item list that holds page text only.

    Signature boxes and small print often stand in the band under the item
    grid, where the scan's outer frame closes. A band with a total keeps its
    normal reading.
    """
    if reading is None or reading.anchors or not reading.lines:
        return False
    if not any(line.crosses for line in reading.lines):
        return False
    return not any(
        _TOTAL_LABEL.search(line.text) and any(number_like(text) for text in line.cells.values())
        for line in reading.lines if not line.crosses
    )


def _has_foreign_tail(reading: _Reading | None) -> bool:
    """A single item whose cell also holds the totals or notes printed below it."""
    if reading is None or not reading.anchors or len(reading.value_columns) < 2:
        return False
    end = _last_item_end(reading, reading.anchors[0])
    return any(
        line.crosses or is_carry_note(line.text) or _is_total_line(line, reading.text_column) for line in reading.lines[end:]
    )


def _header_lines(head: list[_Line], reading: _Reading) -> list[_Line]:
    """Label lines printed above the first item inside the same physical row."""
    picked: list[_Line] = []
    needed = max(3, math.ceil((len(reading.value_columns) + 1) * 0.7))
    for line in head:
        if line.crosses or len(line.cells) < needed:
            break
        if any(re.search(r"\d", text) for text in line.cells.values()):
            break
        picked.append(line)
    return picked


def _loose_text(lines: list[_Line], text_column: int) -> list[dict[str, Any]]:
    """Text above the first item, one entry per column, top to bottom."""
    entries: list[dict[str, Any]] = []
    for line in lines:
        if line.crosses:
            entries.append({"text": line.text, "source_bbox": line.box, "column": None, "lines": 1})
            continue
        for column in sorted(line.cells):
            previous = next((
                entry for entry in entries if entry["column"] == column and entries[-1]["column"] is not None
            ), None)
            if previous is None:
                entries.append({
                    "text": line.cells[column], "source_bbox": list(line.boxes[column]), "column": column, "lines": 1,
                })
                continue
            box = line.boxes[column]
            previous["text"] = f"{previous['text']} {line.cells[column]}"
            previous["lines"] += 1
            previous["source_bbox"] = [
                min(previous["source_bbox"][0], box[0]), min(previous["source_bbox"][1], box[1]),
                max(previous["source_bbox"][2], box[2]), max(previous["source_bbox"][3], box[3]),
            ]
    return entries
