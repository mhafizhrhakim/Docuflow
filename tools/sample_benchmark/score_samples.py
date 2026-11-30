"""Score DocuFlow against ground truth for real/sample documents.

Usage (from the project root, venv active):
    python tools/sample_benchmark/score_samples.py samples/real_documents
    python tools/sample_benchmark/score_samples.py samples/real_documents --no-ocr-cache

The PDFs are looked up by the file names in ground_truth.json inside the given
folder (samples/real_documents is git-ignored, so confidential PDFs never enter
the repository). Each page lists its expected DATA tables; info boxes, address
blocks and totals are deliberately not data tables, so a page with [] must
produce no table.

Reported per page: expected/found/false tables, header match, row-count match,
exact cell accuracy (whitespace/case-insensitive) and OCR-tolerant accuracy
(similarity >= 90). Run it before and after every change to the extraction
engine; a change that lowers the totals must not be merged.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))


def norm(value) -> str:
    return re.sub(r"\s+", "", str(value or "")).casefold()


def cell_match(expected, actual) -> tuple[bool, bool]:
    """Return (exact, tolerant) for one expected cell."""
    from rapidfuzz import fuzz

    if isinstance(expected, dict):
        if expected.get("any"):
            return True, True
        prefix = expected.get("prefix", "")
        ok = norm(actual).startswith(norm(prefix))
        tolerant = ok or fuzz.ratio(norm(actual)[: len(norm(prefix))], norm(prefix)) >= 90
        return ok, tolerant
    exact = norm(expected) == norm(actual)
    return exact, exact or fuzz.ratio(norm(expected), norm(actual)) >= 90


def table_score(expected: dict, actual: dict) -> dict:
    exp_grid = [expected["headers"]] + expected["rows"]
    act_grid = [actual.get("headers") or []] + (actual.get("rows") or [])
    total = exact = tolerant = linebreaks = 0
    for row_index, exp_row in enumerate(exp_grid):
        act_row = act_grid[row_index] if row_index < len(act_grid) else []
        for column, exp_cell in enumerate(exp_row):
            total += 1
            actual_cell = act_row[column] if column < len(act_row) else ""
            e, t = cell_match(exp_cell, actual_cell)
            exact += e
            tolerant += t
            # Text comparison ignores whitespace; line structure is checked
            # separately so a cell split over lines where the answer key has
            # one line (or the reverse) is still reported.
            if isinstance(exp_cell, str) and ("\n" in exp_cell) != ("\n" in str(actual_cell or "")):
                linebreaks += 1
    return {
        "header_ok": [norm(h) for h in expected["headers"]] == [norm(h) for h in actual.get("headers") or []],
        "shape": f"{len(actual.get('headers') or [])}x{len(actual.get('rows') or [])}"
                 f" (expected {len(expected['headers'])}x{len(expected['rows'])})",
        "rows_ok": len(expected["rows"]) == len(actual.get("rows") or []),
        "cells": total, "exact": exact, "tolerant": tolerant, "linebreak_mismatch": linebreaks,
    }


def best_pairing(expected_tables: list[dict], actual_tables: list[dict]) -> list[tuple[int, int, dict]]:
    pairs = []
    used: set[int] = set()
    for e_index, expected in enumerate(expected_tables):
        best = None
        for a_index, actual in enumerate(actual_tables):
            if a_index in used:
                continue
            score = table_score(expected, actual)
            key = (score["tolerant"], score["exact"])
            if best is None or key > best[0]:
                best = (key, a_index, score)
        if best and best[0][0] > 0:
            used.add(best[1])
            pairs.append((e_index, best[1], best[2]))
    return pairs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf_dir")
    parser.add_argument("--truth", default=str(HERE / "ground_truth.json"))
    parser.add_argument("--no-ocr-cache", action="store_true", help="measure real OCR speed")
    parser.add_argument("--json", help="write the full report to this file")
    args = parser.parse_args()

    os.environ.setdefault("DOCUFLOW_DATA_DIR", tempfile.mkdtemp(prefix="docuflow-bench-"))
    if args.no_ocr_cache:
        os.environ["DOCUFLOW_OCR_CACHE_DIR"] = tempfile.mkdtemp(prefix="docuflow-bench-ocr-")
    from backend.engine.document_parser import inspect_pdf

    truth = json.loads(Path(args.truth).read_text(encoding="utf-8"))
    totals = {"expected_tables": 0, "found_tables": 0, "false_tables": 0, "header_ok": 0,
              "rows_ok": 0, "cells": 0, "exact": 0, "tolerant": 0, "seconds": 0.0}
    report = {}
    if truth.get("_status") == "DRAFT":
        print("WARNING: this answer key is still a DRAFT (unreviewed program output); "
              "scores against it only show change, not correctness.")
    for filename, pages in truth.items():
        if filename.startswith("_"):
            continue
        path = Path(args.pdf_dir) / filename
        if not path.is_file():
            # Uploads/downloads often turn spaces into underscores; match loosely.
            loose = lambda name: re.sub(r"[\s_]+", " ", name).strip().lower()
            path = next((candidate for candidate in Path(args.pdf_dir).glob("*.pdf")
                         if loose(candidate.name) == loose(filename)), path)
        if not path.is_file():
            print(f"SKIP  {filename} (not found in {args.pdf_dir})")
            continue
        started = time.perf_counter()
        result = inspect_pdf(path.read_bytes(), run_ocr=True)
        elapsed = time.perf_counter() - started
        totals["seconds"] += elapsed
        print(f"== {filename}  ({elapsed:.1f}s)")
        report[filename] = {}
        for page in result.get("pages") or []:
            key = str(page.get("page_number"))
            if key not in pages:
                continue
            expected_tables = pages[key]
            actual_tables = [t for t in page.get("tables") or [] if t.get("is_data_table", True)]
            pairs = best_pairing(expected_tables, actual_tables)
            false_tables = len(actual_tables) - len(pairs)
            totals["expected_tables"] += len(expected_tables)
            totals["found_tables"] += len(pairs)
            totals["false_tables"] += false_tables
            line = (f"   p{key} [{page.get('source_candidate')}] tables {len(pairs)}/{len(expected_tables)}"
                    f" false={false_tables}")
            details = []
            for e_index, a_index, score in pairs:
                totals["header_ok"] += score["header_ok"]
                totals["rows_ok"] += score["rows_ok"]
                for k in ("cells", "exact", "tolerant", "linebreak_mismatch"):
                    totals[k] = totals.get(k, 0) + score[k]
                details.append(score)
                line += (f" | T{e_index + 1}: header={'ok' if score['header_ok'] else 'WRONG'}"
                         f" shape={score['shape']} exact={score['exact']}/{score['cells']}"
                         f" ocr-tolerant={score['tolerant']}/{score['cells']}")
            print(line)
            report[filename][key] = {"pairs": details, "false_tables": false_tables}
    print("\nTOTAL")
    print(f"  tables found        {totals['found_tables']}/{totals['expected_tables']}")
    print(f"  false tables        {totals['false_tables']}")
    print(f"  line-break mismatch {totals.get('linebreak_mismatch', 0)}  (cells split/joined differently from the answer key)")
    print(f"  headers correct     {totals['header_ok']}/{totals['found_tables']}")
    print(f"  row counts correct  {totals['rows_ok']}/{totals['found_tables']}")
    if totals["cells"]:
        print(f"  cells exact         {totals['exact']}/{totals['cells']} ({100 * totals['exact'] / totals['cells']:.1f}%)")
        print(f"  cells OCR-tolerant  {totals['tolerant']}/{totals['cells']} ({100 * totals['tolerant'] / totals['cells']:.1f}%)")
    print(f"  time                {totals['seconds']:.1f}s")
    if args.json:
        Path(args.json).write_text(json.dumps({"totals": totals, "report": report}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
