"""Re-run extraction using OCR output recorded by ``ocr_dump.py`` on another machine.

    python tools/diagnostics/ocr_replay.py diag_FILE.zip FILE.pdf

The scan pages are not OCR-ed again: their recorded words are fed to the
current extraction code. That reproduces the other machine's result exactly,
so a fix can be checked against it. Crop re-reads of single empty cells still
use the local OCR model (they only fill flagged cells).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("diag_zip")
    parser.add_argument("pdf")
    parser.add_argument("--json", help="write the replayed tables to this file")
    args = parser.parse_args()

    work = Path(tempfile.mkdtemp(prefix="docuflow-replay-"))
    with zipfile.ZipFile(args.diag_zip) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        archive.extractall(work)
    env = manifest["environment"]
    # Use the recording machine's OCR settings so page renders match its words.
    os.environ["DOCUFLOW_DATA_DIR"] = str(work / "data")
    os.environ["DOCUFLOW_OCR_CACHE_DIR"] = str(work / "ocr-cache")
    os.environ["OCR_MODEL_TIER"] = str(env["ocr_model_tier"])
    os.environ["OCR_DPI_DEFAULT"] = str(env["ocr_dpi_default"])
    os.environ["OCR_DPI_MAX"] = str(env["ocr_dpi_max"])
    if env.get("ocr_rec_lang"):
        os.environ["OCR_REC_LANG"] = str(env["ocr_rec_lang"])
    if env.get("ocr_use_cls") is False:
        os.environ["OCR_USE_CLS"] = "0"

    import pymupdf

    import backend.engine.ocr_adapter as ocr_adapter
    from backend.engine.document_parser import inspect_pdf

    # Replay exactly what was recorded, including a recorded straightening.
    ocr_adapter._REVALIDATE_CACHED_PERSPECTIVE = False

    by_page = {int(info["page_index"]): work / "ocr" / name for name, info in manifest["ocr_pages"].items()}
    replayed: set[int] = set()
    original_path = ocr_adapter._ocr_cache_path

    def replay_path(document_key: str, page_number: int, dpi: int) -> Path:
        recorded = by_page.get(int(page_number))
        if recorded is None:
            return original_path(document_key, page_number, dpi)
        # A cache write would overwrite the recording; give writes a scratch copy.
        scratch = work / "ocr-cache" / f"replay-{page_number}.json"
        scratch.parent.mkdir(parents=True, exist_ok=True)
        if not scratch.exists():
            shutil.copyfile(recorded, scratch)
        replayed.add(int(page_number))
        return scratch

    ocr_adapter._ocr_cache_path = replay_path

    source = pymupdf.open(args.pdf)
    wanted = manifest["pages_requested"]
    if wanted != list(range(1, source.page_count + 1)):
        subset = pymupdf.open()
        for number in wanted:
            subset.insert_pdf(source, from_page=number - 1, to_page=number - 1)
        pdf_bytes = subset.tobytes()
    else:
        pdf_bytes = Path(args.pdf).read_bytes()

    print("Rekaman dari:", env.get("platform"), "| rapidocr", env.get("rapidocr"), "| tier", env.get("ocr_model_tier"))
    result = inspect_pdf(pdf_bytes, run_ocr=True)
    output = []
    for position, page in enumerate(result.get("pages") or []):
        number = wanted[position]
        print(f"\nHalaman {number}: lurus-perspektif={page.get('perspective_corrected')}")
        tables = []
        for table in page.get("tables") or []:
            tables.append({"role": table.get("table_role"), "headers": table.get("headers"), "rows": table.get("rows"), "header_cells": table.get("header_cells"), "header_rows": table.get("header_rows")})
            print(f"  tabel {table.get('table_index')} ({table.get('table_role')}): "
                  f"{len(table.get('headers') or [])} kolom x {len(table.get('rows') or [])} baris")
            print(f"    header: {table.get('headers')}")
            for row in (table.get("rows") or [])[:3]:
                print(f"    {row}")
        output.append({"page": number, "tables": tables})
    print(f"\nHalaman diputar ulang dari rekaman: {sorted(replayed)}")
    if args.json:
        Path(args.json).write_text(json.dumps(output, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
