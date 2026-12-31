"""Column names of one pre-printed form, agreed between its pages (v2.47).

On a register every page is the same form. Where the print is pale some column
names cannot be read on one page while other pages show them clearly. A table
read from faint lines takes the names most of the other pages agree on; a name
nobody else confirms stays as it was read. What was changed is kept with the
table, so it can be checked against the page.
"""
from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Any


def _key(value: Any) -> str:
    return re.sub(r"[^0-9a-zà-ž]+", "", str(value or "").casefold())


def _alike(left: Any, right: Any) -> bool:
    a, b = _key(left), _key(right)
    return bool(a and b) and (a == b or SequenceMatcher(None, a, b).ratio() >= 0.6)


def _column_places(table: dict[str, Any]) -> list[float] | None:
    """Where the columns start, as shares of the table's width."""
    boxes = sorted(
        (cell.get("column", -1), cell.get("source_bbox")) for cell in table.get("header_cells") or []
        if cell.get("source_bbox") and cell.get("colspan", 1) == 1
    )
    if len(boxes) != len(table.get("headers") or []) or not boxes:
        return None
    left, right = float(boxes[0][1][0]), float(boxes[-1][1][2])
    return [(float(box[0]) - left) / max(1.0, right - left) for _column, box in boxes]


def _same_form(labels: list[str], other: list[str], places: list[float] | None, others: list[float] | None) -> str:
    """"certain" with the same names and the same columns, "likely" by the names alone, else ""."""
    both = [(a, b) for a, b in zip(labels, other) if _key(a) and _key(b)]
    if len(labels) != len(other) or len(both) < 3:
        return ""
    agree = sum(_alike(a, b) for a, b in both)
    if agree < 3:
        return ""
    if places and others and max(abs(a - b) for a, b in zip(places, others)) <= 0.02 and agree >= 0.5 * len(both):
        return "certain"
    return "likely" if agree >= 0.7 * len(both) else ""


def agree_on_form_headers(pages: list[dict[str, Any]]) -> None:
    tables = [
        (page, table) for page in pages for table in page.get("tables") or []
        if isinstance(table, dict) and table.get("table_role") == "line_items" and table.get("header_detected")
    ]
    if not any(table.get("faint_rules") for _page, table in tables):
        return
    places = [_column_places(table) for _page, table in tables]
    first = [[str(value or "").strip() for value in table.get("headers") or []] for _page, table in tables]
    read = [list(labels) for labels in first]
    # Twice: a page that was completed can help one that was read even worse.
    for _round in range(2):
        agreed = [
            _agreed_labels(index, read, places) if table.get("faint_rules") else read[index]
            for index, (_page, table) in enumerate(tables)
        ]
        read = agreed
    for index, (page, table) in enumerate(tables):
        changed = [
            {"column": column, "read_as": was, "label": now}
            for column, (was, now) in enumerate(zip(first[index], read[index])) if was != now
        ]
        if changed:
            _apply(page, table, changed)


def _agreed_labels(index: int, read: list[list[str]], places: list[list[float] | None]) -> list[str]:
    labels = list(read[index])
    if len(labels) < 4:
        return labels
    kinds = [_same_form(labels, other, places[index], places[i]) if i != index else "" for i, other in enumerate(read)]
    result = list(labels)
    for column, label in enumerate(labels):
        votes = Counter(_key(other[column]) for other, kind in zip(read, kinds) if kind and _key(other[column]))
        if not votes:
            continue
        winner, count = votes.most_common(1)[0]
        if winner == _key(label) or count < (3 if label else 2):
            continue
        if label and votes[_key(label)] * 2 > count:
            continue  # other pages read the same: a second spelling, not a slip
        # A name that looks nothing like it is only replaced on the very same form.
        if label and not _alike(label, winner) and kinds.count("certain") < 3:
            continue
        result[column] = Counter(
            other[column] for other, kind in zip(read, kinds) if kind and _key(other[column]) == winner
        ).most_common(1)[0][0]
    return result


def _apply(page: dict[str, Any], table: dict[str, Any], changed: list[dict[str, Any]]) -> None:
    headers = list(table.get("headers") or [])
    for item in changed:
        headers[item["column"]] = item["label"]
        for cell in table.get("header_cells") or []:
            if cell.get("column") == item["column"] and cell.get("colspan", 1) == 1:
                cell["text"] = item["label"]
    table["headers"] = headers
    if len(table.get("header_rows") or []) == 1:
        table["header_rows"] = [list(headers)]
    table["header_from_other_pages"] = changed
    table.setdefault("review_issues", []).append({
        "code": "header_from_same_form",
        "message": (
            "Nama kolom yang cetakannya pudar diambil dari halaman lain dengan formulir yang sama: "
            + ", ".join(f"kolom {item['column'] + 1} \"{item['label']}\"" for item in changed)
            + ". Cocokkan dengan PDF sumber."
        ),
        "page_number": page.get("page_number"),
        "source_bbox": table.get("header_source_bbox"),
    })
