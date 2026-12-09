"""Bake OCR models into the backend image and prove they run.

Runs during ``docker build``. Two sources are supported:

1. Offline bundle: put the files from a working environment's
   ``site-packages/rapidocr/models`` folder into ``docker/models/rapidocr/``
   (and optionally ``site-packages/rapid_table/models`` into
   ``docker/models/rapid_table/``). They are copied into the image.
2. Online: when no bundle is present, RapidOCR downloads the configured
   models once, on the build machine.

The build fails if the OCR engine cannot load or cannot read a test image, so a
broken image never reaches the server.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, "/app")

BUNDLE = Path("/tmp/docuflow-models")


def copy_bundle(package: str) -> int:
    source = BUNDLE / package
    if not source.is_dir():
        return 0
    module = __import__(package)
    target = Path(module.__file__).parent / "models"
    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for item in source.iterdir():
        if item.is_file() and item.name != "README.md":
            shutil.copy2(item, target / item.name)
            copied += 1
    print(f"[prefetch] {package}: copied {copied} file(s) from offline bundle")
    return copied


def check_pdfjs_bridge() -> bool:
    """The backend image must read PDFs through the same PDF.js path as dev."""
    import pymupdf

    from backend.engine.pdfjs_native import inspect_with_pdfjs

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "No  Description  Amount")
    result = inspect_with_pdfjs(document.tobytes())
    if not result or not result[0]:
        print("[prefetch] ERROR: PDF.js bridge returned no pages (node / pdfjs-dist / @napi-rs missing?)",
              file=sys.stderr)
        return False
    print("[prefetch] PDF.js bridge ready")
    return True


def _smoke_image():
    import cv2
    import numpy as np

    image = np.full((120, 640, 3), 255, dtype=np.uint8)
    cv2.putText(image, "INVOICE 2026 TOTAL 1250", (20, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 3)
    return image


def main() -> int:
    if not check_pdfjs_bridge():
        return 1
    copy_bundle("rapidocr")
    try:
        copy_bundle("rapid_table")
    except ImportError:
        pass

    from backend.config.config import settings
    from backend.engine import ocr_adapter

    print(f"[prefetch] OCR_MODEL={settings.ocr_model} OCR_MODEL_TIER={settings.ocr_model_tier}")
    print(f"[prefetch] active OCR model: {settings.ocr_model_identity}")
    if settings.ocr_model == "ppocrv6-small" and not settings.ocr_uses_ppocrv6:
        print(f"[prefetch] ERROR: PP-OCRv6 files missing in {settings.ocr_ppocrv6_dir}", file=sys.stderr)
        return 1
    # Bake the PP-OCRv5 recognizer as well, so OCR_MODEL=ppocrv5 works offline
    # on the server without a rebuild (v2.23 fallback).
    try:
        from rapidocr import RapidOCR

        legacy = RapidOCR(params=ocr_adapter.ocr_engine_params(model="ppocrv5"))
        legacy_text = " ".join(getattr(legacy(_smoke_image()), "txts", None) or [])
        print(f"[prefetch] PP-OCRv5 fallback ready: {legacy_text!r}")
    except Exception as exc:  # the default model still decides the build
        print(f"[prefetch] WARNING: PP-OCRv5 fallback unavailable ({str(exc)[:200]})")
    status = ocr_adapter.warmup_engine()
    if status.get("state") != "ready":
        print(f"[prefetch] ERROR: OCR engine not ready: {status.get('error')}", file=sys.stderr)
        print("[prefetch] Provide docker/models/rapidocr/ or allow the build machine to reach the model host.",
              file=sys.stderr)
        return 1

    result = ocr_adapter._get_engine()(_smoke_image())
    text = " ".join(getattr(result, "txts", None) or [])
    print(f"[prefetch] smoke OCR text: {text!r}")
    if "2026" not in text.replace(" ", ""):
        print("[prefetch] ERROR: OCR smoke test did not read the test image.", file=sys.stderr)
        return 1

    try:
        from backend.engine import rapid_table_fallback

        rapid_table_fallback._get_engine()
        print("[prefetch] RapidTable fallback model ready")
    except Exception as exc:  # optional fallback; extraction works without it
        print(f"[prefetch] WARNING: RapidTable fallback unavailable ({str(exc)[:200]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
