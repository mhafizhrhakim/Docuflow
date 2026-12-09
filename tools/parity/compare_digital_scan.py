"""Compare extraction of a digital page with its scanned twin (same content).

Many documents exist both as a digital PDF and as a scan. Their extraction
should agree: same tables, same shape, same headers, same cells (up to OCR
typos). This tool reports where they differ.

    python tools/parity/compare_digital_scan.py FILE.pdf --pairs 1:3,2:4
    python tools/parity/compare_digital_scan.py DIGITAL.pdf --scan SCAN.pdf --pairs 1:1
    python tools/parity/compare_digital_scan.py FILE.pdf --auto     # pair pages by text

Exit code 0 always; read the numbers. "cells exact" ignores whitespace;
"tolerant" accepts OCR typos (similarity >= 90%).
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DOCUFLOW_DATA_DIR", tempfile.mkdtemp())

import pymupdf  # noqa: E402
from rapidfuzz import fuzz  # noqa: E402

from backend.engine.document_parser import inspect_pdf  # noqa: E402


def norm(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).casefold()


def extract_page(doc: pymupdf.Document, number: int) -> dict:
    single = pymupdf.open()
    single.insert_pdf(doc, from_page=number - 1, to_page=number - 1)
    return inspect_pdf(single.tobytes(), run_ocr=True)["pages"][0]


def grid(table: dict) -> list[list[str]]:
    headers = [str(h) for h in table.get("headers") or []]
    return ([headers] if any(h.strip() for h in headers) else []) + [[str(c) for c in row] for row in table.get("rows") or []]


def compare_tables(a: dict, b: dict) -> dict:
    ga, gb = grid(a), grid(b)
    total = exact = tolerant = 0
    for r, row in enumerate(ga):
        other = gb[r] if r < len(gb) else []
        for c, value in enumerate(row):
            total += 1
            o = other[c] if c < len(other) else ""
            e = norm(value) == norm(o)
            exact += e
            tolerant += e or fuzz.ratio(norm(value), norm(o)) >= 90
    return {
        "shape": (len(a.get("headers") or []), len(a.get("rows") or []), len(b.get("headers") or []), len(b.get("rows") or [])),
        "headers_equal": [norm(h) for h in a.get("headers") or []] == [norm(h) for h in b.get("headers") or []],
        "cells": total, "exact": exact, "tolerant": tolerant,
    }


def page_text(page: pymupdf.Page) -> str:
    return norm(page.get_text())


def auto_pairs(doc: pymupdf.Document) -> list[tuple[int, int]]:
    digital = [i + 1 for i, p in enumerate(doc) if len(p.get_text().strip()) > 50]
    scans = [i + 1 for i, p in enumerate(doc) if len(p.get_text().strip()) <= 50]
    if not digital or not scans:
        return []
    texts = {}
    for number in scans:
        page = extract_page(doc, number)
        texts[number] = norm(" ".join(" ".join(" ".join(map(str, row)) for row in t.get("rows") or []) for t in page.get("tables") or []))
    pairs = []
    for number in digital:
        reference = page_text(doc[number - 1])
        best = max(scans, key=lambda s: fuzz.partial_ratio(texts[s][:2000], reference[:4000]))
        pairs.append((number, best))
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    parser.add_argument("--scan", help="scan PDF when it is a separate file")
    parser.add_argument("--pairs", help="digital:scan page pairs, e.g. 1:3,2:4")
    parser.add_argument("--auto", action="store_true", help="pair digital and scan pages of one file by text")
    args = parser.parse_args()
    digital_doc = pymupdf.open(args.pdf)
    scan_doc = pymupdf.open(args.scan) if args.scan else digital_doc
    if args.pairs:
        pairs = [tuple(int(x) for x in item.split(":")) for item in args.pairs.split(",")]
    elif args.auto:
        pairs = auto_pairs(digital_doc)
    else:
        sys.exit("give --pairs or --auto")
    grand = [0, 0, 0]
    for digital_number, scan_number in pairs:
        d = extract_page(digital_doc, digital_number)
        s = extract_page(scan_doc, scan_number)
        dt, st = d.get("tables") or [], s.get("tables") or []
        print(f"== digital p{digital_number}  vs  scan p{scan_number}: tables {len(dt)} vs {len(st)}"
              f"{'' if len(dt) == len(st) else '   <-- DIFFERENT TABLE COUNT'}")
        used: set[int] = set()
        for index, table in enumerate(dt):
            candidates = [(j, compare_tables(table, other)) for j, other in enumerate(st) if j not in used]
            if not candidates:
                print(f"  T{index + 1} {table.get('table_role')}: MISSING in scan")
                continue
            j, result = max(candidates, key=lambda item: item[1]["tolerant"] / max(1, item[1]["cells"]))
            used.add(j)
            h, r, h2, r2 = result["shape"]
            flag = "" if (h, r) == (h2, r2) and result["headers_equal"] else "   <-- shape/header differs"
            print(f"  T{index + 1} {table.get('table_role'):13s} shape {h}x{r} vs {h2}x{r2}  headers {'same' if result['headers_equal'] else 'DIFFER'}"
                  f"  cells exact {result['exact']}/{result['cells']}  tolerant {result['tolerant']}/{result['cells']}{flag}")
            grand[0] += result["cells"]
            grand[1] += result["exact"]
            grand[2] += result["tolerant"]
        for j, other in enumerate(st):
            if j not in used:
                print(f"  extra scan table {other.get('table_role')} {len(other.get('rows') or [])} rows   <-- not in digital")
    if grand[0]:
        print(f"TOTAL cells exact {grand[1]}/{grand[0]} ({100 * grand[1] / grand[0]:.1f}%)  "
              f"tolerant {grand[2]}/{grand[0]} ({100 * grand[2] / grand[0]:.1f}%)")


if __name__ == "__main__":
    main()
