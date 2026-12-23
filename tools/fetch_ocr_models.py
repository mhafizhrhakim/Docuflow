"""Install the PP-OCRv6 small text recognizer used by DocuFlow (v2.22).

The model files come from the ``onnxocr`` wheel on PyPI (Apache-2.0, models
by the PaddleOCR team), so they arrive through the same package index as the
other dependencies. Each file is checked against a pinned SHA-256 before it is
installed; a mismatch stops the install.

    python tools/fetch_ocr_models.py                 # into ./models/ppocrv6
    python tools/fetch_ocr_models.py --target DIR    # e.g. inside the image
    python tools/fetch_ocr_models.py --wheel FILE    # offline, from a downloaded wheel
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

WHEEL = "onnxocr==4.0.0"
WHEEL_SHA256 = "71c570a347ec688cd47dbc400c77e9abcbd3f48e497519234e0f5ce575c5845b"
FILES = {
    # name in the wheel -> (installed name, sha256)
    "onnxocr/models/ppocrv6/small/rec/rec.onnx": (
        "rec.onnx", "5435fd747c9e0efe15a96d0b378d5bd157e9492ed8fd80edf08f30d02fa24634"),
    "onnxocr/models/ppocrv6/ppocrv6_dict.txt": (
        "dict.txt", "769e7fa79bb297b5f18d8dbd149e364a45bc61f2b3f574e5ea836f0b261c23a6"),
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def install(wheel: Path, target: Path) -> None:
    if sha256(wheel.read_bytes()) != WHEEL_SHA256:
        raise SystemExit(f"[models] {wheel.name}: SHA-256 tidak cocok; berhenti.")
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(wheel) as archive:
        for member, (name, expected) in FILES.items():
            data = archive.read(member)
            if sha256(data) != expected:
                raise SystemExit(f"[models] {member}: SHA-256 tidak cocok; berhenti.")
            (target / name).write_bytes(data)
            print(f"[models] {target / name} ({len(data) // 1024} KB)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", type=Path, default=Path(__file__).resolve().parents[1] / "models" / "ppocrv6")
    parser.add_argument("--wheel", type=Path, default=None)
    args = parser.parse_args()
    if all((args.target / name).is_file() and sha256((args.target / name).read_bytes()) == expected
           for name, expected in FILES.values()):
        print(f"[models] PP-OCRv6 small sudah terpasang di {args.target}")
        return 0
    if args.wheel:
        install(args.wheel, args.target)
        return 0
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(
            [sys.executable, "-m", "pip", "download", "--no-deps", "--disable-pip-version-check",
             "-q", WHEEL, "-d", folder],
            check=True,
        )
        wheel = next(Path(folder).glob("onnxocr-*.whl"))
        install(wheel, args.target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
