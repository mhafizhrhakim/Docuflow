"""Draft an answer key (ground truth) from the current extraction.

The draft is NOT a correct answer key: it is what the program extracts today.
Open the JSON, compare every table with the PDF and fix headers, rows and cells
by hand (or replace a cell with {"prefix": "..."} / {"any": true} when only
the start matters or the value is unreadable). Only then use it with
score_samples.py --truth.

    python tools/sample_benchmark/draft_truth.py samples/holdout --out samples/holdout/ground_truth.json

Pages without tables are written as [] so a false table there is counted.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.engine.document_parser import inspect_pdf  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf_dir")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out_path = Path(args.out)
    if out_path.exists():
        sys.exit(f"{out_path} already exists; refusing to overwrite a reviewed answer key.")
    truth: dict = {
        "_note": "DRAFT generated from the current extraction. Review every table against the PDF "
                 "before scoring. Cells may be a string, {'prefix': text} or {'any': true}.",
        "_status": "DRAFT",
    }
    for pdf in sorted(Path(args.pdf_dir).glob("*.pdf")):
        result = inspect_pdf(pdf.read_bytes(), run_ocr=True)
        pages = {}
        for page in result.get("pages", []):
            pages[str(page["page_number"])] = [
                {"headers": list(table.get("headers") or []), "rows": [list(row) for row in table.get("rows") or []]}
                for table in page.get("tables", [])
            ]
        truth[pdf.name] = pages
        print(f"{pdf.name}: {sum(len(v) for v in pages.values())} tables on {len(pages)} pages")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(truth, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Draft written to {out_path}. Review it before use.")


if __name__ == "__main__":
    main()
