"""Run the extraction on the item audit layouts and compare with truth.json.

    python tools/item_audit/make_items.py                 # once, writes tools/item_audit/out
    python tools/item_audit/audit.py [OUT_DIR] [--root PATH] [--save FILE] [--detail NAME]

Run from the repository root. Scans go through OCR, so a full run takes
several minutes. ``--root`` measures another copy of the repository (an older
version) with the same files. Counted per layout:

    items   rows whose number, code, quantity, unit and prices are all right
    text    items whose whole description is right (scans: 93% of the letters,
            so an OCR slip does not count as a wrong row)
    rows    rows that came out, next to the number of items
    double  tables that cover an area another table on the page already covers

Text above the first item of a page is counted with the item it continues,
the way DocuFlow shows and exports it.
"""
from __future__ import annotations

import collections
import difflib
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def option(name: str) -> str | None:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv[:-1] else None


ROOT = Path(option("--root") or HERE.parents[1]).resolve()
LOOKALIKES = str.maketrans("olisbz", "011582")


def plain(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def letters(value: object) -> str:
    """Letters and digits only; what OCR confuses (O/0, l/1, S/5) counts as equal."""
    return re.sub(r"[^0-9a-z]", "", plain(value)).translate(LOOKALIKES)


def extract(path: str):
    sys.path.insert(0, str(ROOT))
    import logging
    logging.disable(logging.CRITICAL)
    from backend.engine.document_parser import inspect_pdf
    keep = ("headers", "rows", "table_role", "is_data_table", "source_bbox", "context_rows", "continues_previous_row", "rows_need_review")
    try:
        result = inspect_pdf(Path(path).read_bytes(), run_ocr=True)
    except Exception as error:  # noqa: BLE001 - one bad file must not stop the audit
        return path, repr(error)
    return path, [{"page": page["page_number"], "tables": [{key: table.get(key) for key in keep} for table in page.get("tables") or []]}
                  for page in result["pages"]]


def item_rows(pages, width):
    """Rows of the item tables over all pages, carried-over text joined."""
    rows, headers = [], []
    for page in pages:
        for table in page["tables"]:
            if table.get("is_data_table") is False or table.get("table_role") != "line_items" or not table.get("rows"):
                continue
            if max([len(table.get("headers") or [])] + [len(row) for row in table["rows"]]) < width - 1:
                continue
            headers.append([plain(header) for header in table.get("headers") or []])
            for context in table.get("context_rows") or []:
                if context.get("type") == "previous_page_continuation" and rows:
                    column = context.get("column_index") or 0
                    if column < len(rows[-1]):
                        rows[-1][column] = f"{rows[-1][column]} {context.get('text') or ''}".strip()
            new = [[str(value or "") for value in row] for row in table["rows"]]
            if table.get("continues_previous_row") and rows:
                for column, value in enumerate(new[0]):
                    if value and column < len(rows[-1]):
                        rows[-1][column] = f"{rows[-1][column]} {value}".strip()
                new = new[1:]
            rows += new
    return rows, headers


def doubles(pages) -> int:
    count = 0
    for page in pages:
        boxes = [table["source_bbox"] for table in page["tables"] if table.get("rows") and table.get("source_bbox")]
        for index, box in enumerate(boxes):
            for other in boxes[index + 1:]:
                across = min(box[2], other[2]) - max(box[0], other[0])
                down = min(box[3], other[3]) - max(box[1], other[1])
                smaller = min((b[2] - b[0]) * (b[3] - b[1]) for b in (box, other))
                count += across > 0 and down > 0 and across * down > 0.5 * smaller
    return count


def score(pages, truth, digital: bool):
    kinds = truth["kinds"]
    values = [index for index, kind in enumerate(kinds) if kind not in {"text", "number", "empty", "remark"}]
    text = kinds.index("text")
    rows, headers = item_rows(pages, len(kinds))
    cell = lambda row, column: row[column] if column < len(row) else ""  # noqa: E731
    key = lambda row: "|".join(letters(cell(row, column)) for column in values)  # noqa: E731
    match = difflib.SequenceMatcher(a=[key(row) for row in truth["rows"]], b=[key(row) for row in rows], autojunk=False)
    right = described = 0
    for tag, a0, a1, b0, b1 in match.get_opcodes():
        if tag != "equal" and not (tag == "replace" and a1 - a0 == b1 - b0):
            continue
        for want, got in zip(truth["rows"][a0:a1], rows[b0:b1]):
            right += key(want) == key(got)
            alike = difflib.SequenceMatcher(a=letters(want[text]), b=letters(cell(got, text)), autojunk=False).ratio()
            described += alike >= (0.999 if digital else 0.93)
    wanted = [plain(header) for header in truth["headers"]]
    return {"items": right, "text": described, "of": len(truth["rows"]), "rows": len(rows), "double": doubles(pages),
            "headers": sum(header == wanted for header in headers), "tables": len(headers)}


def main() -> None:
    positional = [value for index, value in enumerate(sys.argv[1:], 1) if not value.startswith("--") and not sys.argv[index - 1].startswith("--")]
    out = Path(positional[0]) if positional else HERE / "out"
    truth = json.loads((out / "truth.json").read_text(encoding="utf-8"))
    paths = [str(path) for path in sorted(out.glob("*.pdf"))]
    with ProcessPoolExecutor(max(1, min(4, (os.cpu_count() or 2)))) as pool:
        results = dict(pool.map(extract, paths))
    detail = option("--detail")
    totals: dict[tuple[str, str], collections.Counter] = collections.defaultdict(collections.Counter)
    report = {}
    for path in paths:
        stem = Path(path).stem
        name, _, variant = stem.partition("__")
        variant = variant or "digital"
        if isinstance(results[path], str):
            print(f"{stem:42} {results[path]}")
            continue
        entry = report[stem] = score(results[path], truth[name], variant == "digital")
        totals[(name[0], variant)].update(entry)
        print(f"{stem:42} items {entry['items']:3}/{entry['of']:<3} text {entry['text']:3}  rows {entry['rows']:3}  double {entry['double']}")
        if detail == stem:
            for row in item_rows(results[path], len(truth[name]["kinds"]))[0]:
                print("    ", [value[:40].replace("\n", " / ") for value in row])
    print()
    for (group, variant), total in sorted(totals.items()):
        print(f"{group} {variant:8} items {total['items']}/{total['of']}  text {total['text']}/{total['of']}  rows {total['rows']}  "
              f"headers {total['headers']}/{total['tables']}  double {total['double']}")
    if option("--save"):
        Path(option("--save")).write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
