"""Record what the real OCR saw on a page, so a developer can replay it.

The OCR model on each machine can read the same scan slightly differently,
and those small differences can change how a table is detected. This tool runs
the normal extraction on a PDF and saves:

  * the raw OCR output per scan page (words, boxes, confidence, the
    straightening matrix),
  * the tables that came out,
  * library versions and OCR settings of this machine.

Somebody else can then run ``ocr_replay.py`` on that zip and get exactly the
same extraction without having the same OCR model.

    python tools/diagnostics/ocr_dump.py FILE.pdf
    python tools/diagnostics/ocr_dump.py FILE.pdf --pages 3,4 --out diag_vendor.zip
    python tools/diagnostics/ocr_dump.py FILE.pdf --pages 3,4 --variants

``--variants`` records the same pages several times with different OCR model
settings (recognition language, orientation classifier, render DPI) into one
zip, so the settings can be compared on this machine's real models. The first
run of a new model downloads it (internet needed once).

PRIVACY: the zip holds the text of the document. Only share it for dummy or
sample documents that may leave this machine.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
_WORK = Path(tempfile.mkdtemp(prefix="docuflow-diag-"))
os.environ["DOCUFLOW_DATA_DIR"] = str(_WORK / "data")
os.environ["DOCUFLOW_OCR_CACHE_DIR"] = str(_WORK / "ocr-cache")

import pymupdf  # noqa: E402

import backend.engine.ocr_adapter as ocr_adapter  # noqa: E402
from backend.cache import document_result_cache  # noqa: E402
from backend.config.config import settings  # noqa: E402
from backend.engine.document_parser import inspect_pdf  # noqa: E402


def _version(module_name: str, distribution: str | None = None) -> str:
    try:
        from importlib.metadata import version
        return version(distribution or module_name)
    except Exception:
        pass
    try:
        module = __import__(module_name)
        return str(getattr(module, "__version__", "?"))
    except Exception as exc:  # pragma: no cover - diagnostic only
        return f"missing ({exc.__class__.__name__})"


def environment() -> dict:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "pymupdf": pymupdf.VersionBind,
        "opencv": _version("cv2", "opencv-python-headless"),
        "numpy": _version("numpy"),
        "rapidocr": _version("rapidocr"),
        "onnxruntime": _version("onnxruntime"),
        "ocr_model_tier": settings.ocr_model_tier,
        "ocr_rec_lang": settings.ocr_effective_rec_lang,
        "ocr_use_cls": settings.ocr_use_cls,
        "ocr_dpi_default": settings.ocr_dpi_default,
        "ocr_dpi_max": settings.ocr_dpi_max,
        "ocr_cache_version": ocr_adapter._OCR_CACHE_VERSION,
        "result_cache_version": document_result_cache._CACHE_VERSION,
        "has_perspective_rectification": hasattr(ocr_adapter, "_rectified_virtual_page"),
    }


def table_summary(table: dict) -> dict:
    return {
        "table_index": table.get("table_index"),
        "role": table.get("table_role"),
        "headers": table.get("headers"),
        "rows": table.get("rows"),
    }


VARIANTS = {
    "default": {},
    "rec-latin": {"OCR_REC_LANG": "latin"},
    "rec-multi": {"OCR_REC_LANG": "multi"},
    "nocls": {"OCR_USE_CLS": "0"},
    "dpi240": {"OCR_DPI_DEFAULT": "240", "OCR_DPI_MAX": "240"},
}


def run_variants(args: argparse.Namespace) -> None:
    source = Path(args.pdf)
    bundle = Path(args.out or f"diag_variants_{source.stem[:32]}.zip")
    parts: list[Path] = []
    for name, overrides in VARIANTS.items():
        part = _WORK / f"{name}.zip"
        command = [sys.executable, str(Path(__file__).resolve()), str(source), "--out", str(part)]
        if args.pages:
            command += ["--pages", args.pages]
        env = {key: value for key, value in os.environ.items() if not key.startswith("DOCUFLOW_")}
        env.update(overrides)
        print(f"\n===== Varian {name} {overrides or ''}", flush=True)
        completed = subprocess.run(command, env=env)
        if completed.returncode == 0 and part.is_file():
            parts.append(part)
        else:
            print(f"Varian {name} gagal (kode {completed.returncode}); lanjut ke varian berikutnya.")
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
        for part in parts:
            archive.write(part, part.name)
    print(f"\nSelesai: {bundle.resolve()}  ({len(parts)}/{len(VARIANTS)} varian)")
    print("Kirim file zip ini (hanya untuk dokumen dummy/sampel yang boleh dibagikan).")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdf")
    parser.add_argument("--pages", help="only these pages, e.g. 3,4 (default: all)")
    parser.add_argument("--out", help="output zip (default: diag_<file>.zip)")
    parser.add_argument("--variants", action="store_true", help="record with several OCR settings")
    args = parser.parse_args()
    if args.variants:
        run_variants(args)
        return

    source = Path(args.pdf)
    document = pymupdf.open(source)
    if args.pages:
        wanted = [int(part) for part in args.pages.split(",") if part.strip()]
        subset = pymupdf.open()
        for number in wanted:
            subset.insert_pdf(document, from_page=number - 1, to_page=number - 1)
        pdf_bytes = subset.tobytes()
    else:
        wanted = list(range(1, document.page_count + 1))
        pdf_bytes = source.read_bytes()

    recorded: dict[str, dict] = {}
    original_path = ocr_adapter._ocr_cache_path

    def recording_path(document_key: str, page_number: int, dpi: int) -> Path:
        path = original_path(document_key, page_number, dpi)
        recorded[path.name] = {"page_index": int(page_number), "dpi": int(dpi), "_path": str(path)}
        return path

    ocr_adapter._ocr_cache_path = recording_path

    env = environment()
    print("Lingkungan:")
    for key, value in env.items():
        print(f"  {key}: {value}")
    print("Menjalankan ekstraksi (bisa 1-2 menit)...")
    result = inspect_pdf(pdf_bytes, run_ocr=True)

    pages = []
    for position, page in enumerate(result.get("pages") or []):
        original_number = wanted[position] if position < len(wanted) else position + 1
        tables = [table_summary(t) for t in page.get("tables") or []]
        pages.append({
            "page": original_number,
            "perspective_corrected": page.get("perspective_corrected"),
            "ocr_dpi": page.get("ocr_dpi"),
            "tables": tables,
        })
        print(f"\nHalaman {original_number}: lurus-perspektif={page.get('perspective_corrected')} tabel={len(tables)}")
        for table in tables:
            print(f"  tabel {table['table_index']} ({table['role']}): {len(table['headers'] or [])} kolom x {len(table['rows'] or [])} baris")
            print(f"    header: {table['headers']}")

    out = Path(args.out or f"diag_{source.stem[:40]}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps({
            "source_name": source.name,
            "pages_requested": wanted,
            "environment": env,
            "ocr_pages": {
                name: {"page_index": info["page_index"], "dpi": info["dpi"]}
                for name, info in recorded.items() if Path(info["_path"]).is_file()
            },
            "result": pages,
        }, ensure_ascii=False, indent=1))
        for name, info in recorded.items():
            if Path(info["_path"]).is_file():
                archive.write(info["_path"], f"ocr/{name}")
    print(f"\nSelesai: {out.resolve()}")
    print("Kirim file zip ini (hanya untuk dokumen dummy/sampel yang boleh dibagikan).")


if __name__ == "__main__":
    main()
