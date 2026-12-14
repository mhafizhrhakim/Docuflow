"""Turn Word (.docx) files and images (PNG/JPEG) into PDF before extraction (v2.20).

Everything after this step (preview, OCR, table detection, history, export) only
knows PDF. Converting at the door keeps that pipeline untouched:

* an image becomes a one-page PDF whose page size makes the image's pixels land
  at a realistic scan resolution, so the existing scan path (orientation,
  deskew, OCR, raster grid) treats it exactly like a scanned page;
* a .docx is printed to PDF by LibreOffice (headless, own throwaway profile,
  time limit) and then follows the digital path: real text, real ruling lines,
  no OCR. Pictures pasted into the document stay pictures on the page.

The output is deterministic for the same input bytes (fixed metadata and
trailer ID), so the same source file always yields the same PDF SHA-256. Result
cache hits and "same file replaces its Riwayat entry" therefore keep working.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps

_logger = logging.getLogger(__name__)

SOURCE_EXTENSIONS: dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
}

_KIND_LABELS = {"pdf": "PDF", "docx": "Word", "png": "Gambar PNG", "jpeg": "Gambar JPG"}

# A4 width in inches. Images without a trustworthy DPI are laid on a page this wide
# when they are page-sized (photos of a sheet, scans saved without metadata).
_A4_WIDTH_INCHES = 8.27
# Screenshots and other screen-sized images are treated as 96 DPI, so the scan path
# (which renders at >=150 DPI) enlarges their small screen text before OCR.
_SCREEN_DPI = 96.0
_SCREEN_MAX_WIDTH_PX = 1600
# Scanner resolutions are written into the file; phone cameras and screenshots
# usually say 72 or 96, which describes nothing about the paper.
_TRUSTED_DPI_RANGE = (100.0, 1200.0)

_SOFFICE_TIMEOUT_SECONDS = max(15, int(os.getenv("DOCUFLOW_DOCX_TIMEOUT_SECONDS", "180")))


class ConversionError(ValueError):
    """The file cannot be turned into a PDF; the message is shown to the user."""


class ConverterUnavailable(RuntimeError):
    """This server has no converter for the file type (LibreOffice missing)."""


@dataclass(frozen=True)
class ConvertedDocument:
    pdf_bytes: bytes
    source_kind: str
    page_count: int


def source_kind_for(filename: str) -> str | None:
    return SOURCE_EXTENSIONS.get(Path(filename or "").suffix.lower())


def kind_label(kind: str) -> str:
    return _KIND_LABELS.get(kind, kind)


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------

def _trusted_dpi(image: Image.Image) -> float | None:
    raw = image.info.get("dpi")
    try:
        values = [float(value) for value in raw][:2] if raw else []
    except (TypeError, ValueError):
        values = []
    if not values:
        return None
    dpi = min(values)
    low, high = _TRUSTED_DPI_RANGE
    return dpi if low <= dpi <= high else None


def image_page_dpi(width_px: int, height_px: int, metadata_dpi: float | None) -> float:
    """Resolution the image is assumed to have when placed on a PDF page."""
    if metadata_dpi:
        return float(metadata_dpi)
    if width_px <= _SCREEN_MAX_WIDTH_PX and height_px <= _SCREEN_MAX_WIDTH_PX * 2:
        return _SCREEN_DPI
    # Page-sized: assume the image spans an A4 width (portrait) or height (landscape).
    short_side = min(width_px, height_px)
    return max(_SCREEN_DPI, short_side / _A4_WIDTH_INCHES)


def _image_payload(source: bytes, kind: str) -> tuple[bytes, int, int, float | None]:
    """Return (bytes to embed, width, height, trusted dpi), upright and opaque."""
    try:
        with Image.open(io.BytesIO(source)) as probe:
            probe.verify()
        image = Image.open(io.BytesIO(source))
        image.load()
    except Image.DecompressionBombError as exc:
        # v2.32: Pillow refuses images above ~179 megapixels (e.g. a 200 MP phone
        # photo). Say so plainly instead of calling the file broken.
        raise ConversionError(
            "Gambar terlalu besar untuk diproses (di atas ±180 megapiksel). "
            "Foto ulang dengan resolusi kamera biasa atau kecilkan gambarnya, lalu unggah lagi."
        ) from exc
    except Exception as exc:  # Pillow raises many types for broken files
        raise ConversionError("Gambar tidak dapat dibaca. Pastikan file PNG/JPG tidak rusak.") from exc

    expected = {"png": "PNG", "jpeg": "JPEG"}[kind]
    if image.format != expected:
        raise ConversionError(
            f"Isi file bukan {kind_label(kind)} walaupun namanya begitu. Simpan ulang sebagai PNG atau JPG."
        )
    if getattr(image, "n_frames", 1) > 1:
        image.seek(0)

    dpi = _trusted_dpi(image)
    orientation = 1
    try:
        orientation = int(image.getexif().get(0x0112, 1) or 1)
    except Exception:
        orientation = 1

    if kind == "jpeg" and orientation == 1 and image.mode in {"L", "RGB", "CMYK"}:
        # Embed the original JPEG stream: no re-encoding, no quality loss.
        return source, image.width, image.height, dpi

    upright = ImageOps.exif_transpose(image) if orientation != 1 else image
    if upright.mode in {"RGBA", "LA", "PA"} or (upright.mode == "P" and "transparency" in upright.info):
        rgba = upright.convert("RGBA")
        flattened = Image.new("RGB", rgba.size, (255, 255, 255))
        flattened.paste(rgba, mask=rgba.getchannel("A"))
        upright = flattened
    elif upright.mode not in {"L", "RGB"}:
        upright = upright.convert("RGB")

    buffer = io.BytesIO()
    if kind == "jpeg":
        upright.save(buffer, format="JPEG", quality=95, subsampling=0, optimize=True)
    else:
        upright.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue(), upright.width, upright.height, dpi


def image_to_pdf(source: bytes, kind: str) -> bytes:
    payload, width, height, dpi = _image_payload(source, kind)
    page_dpi = image_page_dpi(width, height, dpi)
    page_width = width * 72.0 / page_dpi
    page_height = height * 72.0 / page_dpi
    document = pymupdf.open()
    try:
        page = document.new_page(width=page_width, height=page_height)
        page.insert_image(page.rect, stream=payload, keep_proportion=False)
        return _deterministic_pdf_bytes(document, source)
    finally:
        document.close()


# ---------------------------------------------------------------------------
# Word (.docx) via LibreOffice
# ---------------------------------------------------------------------------

def _soffice_candidates() -> list[str]:
    configured = os.getenv("DOCUFLOW_SOFFICE_PATH", "").strip()
    candidates = [configured] if configured else []
    for name in ("soffice", "soffice.exe", "libreoffice"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    if sys.platform.startswith("win"):
        for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                     r"C:\Program Files", r"C:\Program Files (x86)"):
            if root:
                candidates.append(str(Path(root) / "LibreOffice" / "program" / "soffice.exe"))
    elif sys.platform == "darwin":
        candidates.append("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return candidates


@lru_cache(maxsize=1)
def find_soffice() -> str | None:
    for candidate in _soffice_candidates():
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def docx_conversion_available() -> bool:
    return find_soffice() is not None


def _cpu_count() -> int:
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


# LibreOffice needs ~150-300 MB per running conversion; scale with the machine.
_SOFFICE_SLOTS = threading.BoundedSemaphore(max(1, min(4, _cpu_count() // 4)))


def _validate_docx(source: bytes) -> None:
    if source[:4] == b"\xd0\xcf\x11\xe0":
        raise ConversionError(
            "File Word ini dilindungi kata sandi atau masih format .doc lama. "
            "Buka di Word, hapus kata sandinya, lalu simpan sebagai .docx."
        )
    try:
        with zipfile.ZipFile(io.BytesIO(source)) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile as exc:
        raise ConversionError("File .docx rusak atau bukan dokumen Word.") from exc
    if "word/document.xml" not in names:
        raise ConversionError("File .docx ini bukan dokumen Word (isi word/document.xml tidak ada).")


def docx_to_pdf(source: bytes) -> bytes:
    _validate_docx(source)
    soffice = find_soffice()
    if soffice is None:
        raise ConverterUnavailable(
            "Konversi Word belum tersedia di server ini karena LibreOffice belum terpasang. "
            "Simpan dokumen sebagai PDF dari Word, lalu unggah PDF-nya."
        )
    with _SOFFICE_SLOTS, tempfile.TemporaryDirectory(prefix="docuflow-docx-") as workdir:
        work = Path(workdir)
        source_path = work / "dokumen.docx"
        source_path.write_bytes(source)
        profile = (work / "profile").resolve().as_uri()
        command = [
            soffice,
            f"-env:UserInstallation={profile}",
            "--headless", "--invisible", "--nologo", "--nodefault", "--norestore",
            "--nolockcheck", "--nofirststartwizard",
            "--convert-to", "pdf:writer_pdf_Export",
            "--outdir", str(work),
            str(source_path),
        ]
        env = dict(os.environ)
        env["HOME"] = str(work)  # LibreOffice writes caches under HOME
        try:
            completed = subprocess.run(
                command, cwd=work, env=env, capture_output=True,
                timeout=_SOFFICE_TIMEOUT_SECONDS, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConversionError(
                f"Konversi Word melebihi {_SOFFICE_TIMEOUT_SECONDS} detik. "
                "Simpan dokumen sebagai PDF dari Word, lalu unggah PDF-nya."
            ) from exc
        output = work / "dokumen.pdf"
        if completed.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
            _logger.warning(
                "LibreOffice conversion failed (code %s): %s",
                completed.returncode, (completed.stderr or b"")[-500:].decode("utf-8", "replace"),
            )
            raise ConversionError("File Word gagal diubah ke PDF. Coba simpan ulang di Word sebagai .docx.")
        document = pymupdf.open(stream=output.read_bytes(), filetype="pdf")
        try:
            if document.page_count == 0:
                raise ConversionError("File Word tidak berisi halaman.")
            return _deterministic_pdf_bytes(document, source)
        finally:
            document.close()


# ---------------------------------------------------------------------------

def _deterministic_pdf_bytes(document: "pymupdf.Document", source: bytes) -> bytes:
    """Strip dates/producer and pin the trailer ID to the source's hash."""
    document.set_metadata({
        "producer": "DocuFlow",
        "creator": "DocuFlow",
        "title": "",
        "author": "",
        "subject": "",
        "keywords": "",
        "creationDate": "",
        "modDate": "",
    })
    try:
        document.del_xml_metadata()
    except Exception:
        pass
    data = document.tobytes(garbage=3, deflate=True, no_new_id=True)
    # The trailer /ID of LibreOffice output is random; replace it with one derived
    # from the source so identical uploads give identical PDFs.
    stable = pymupdf.open(stream=data, filetype="pdf")
    try:
        identifier = hashlib.sha256(source).hexdigest()[:32].upper()
        trailer_id = f"[<{identifier}><{identifier}>]"
        stable.xref_set_key(-1, "ID", trailer_id)
        return stable.tobytes(garbage=0, deflate=True, no_new_id=True)
    finally:
        stable.close()


def convert_to_pdf(source: bytes, filename: str) -> ConvertedDocument:
    kind = source_kind_for(filename)
    if kind is None or kind == "pdf":
        raise ConversionError("Format file belum didukung. Gunakan PDF, Word (.docx), PNG, atau JPG.")
    if not source:
        raise ConversionError("File kosong.")
    pdf_bytes = docx_to_pdf(source) if kind == "docx" else image_to_pdf(source, kind)
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        page_count = document.page_count
    return ConvertedDocument(pdf_bytes=pdf_bytes, source_kind=kind, page_count=page_count)
