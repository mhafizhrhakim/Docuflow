"""v2.20: Word (.docx) and images (PNG/JPG) become PDF before extraction.

All documents are fictional. Word tests need LibreOffice and are skipped
without it (the Docker build runs docker/smoke_convert.py instead).
"""
from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw

from backend.engine import document_conversion as conversion
from backend.engine.document_conversion import (
    ConversionError,
    convert_to_pdf,
    docx_conversion_available,
    image_page_dpi,
)
from backend.engine.table_extraction.ocr_raster_detector import (
    _cluster_pixel_positions,
    _drop_stacked_glyph_columns,
    _region_grid_edges,
)

needs_soffice = pytest.mark.skipif(not docx_conversion_available(), reason="LibreOffice not installed")


# --------------------------------------------------------------------------- fixtures

def _png_bytes(size=(800, 400), mode="RGB", dpi=None, transparent=False) -> bytes:
    image = Image.new("RGBA" if transparent else mode, size, (255, 255, 255, 0) if transparent else "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, size[0] - 20, size[1] - 20), outline="black", width=3)
    draw.text((40, 40), "Contoh 123", fill="black")
    buffer = io.BytesIO()
    kwargs = {"dpi": dpi} if dpi else {}
    image.save(buffer, format="PNG", **kwargs)
    return buffer.getvalue()


def _jpeg_bytes(size=(3000, 4000), orientation=None, dpi=(72, 72)) -> bytes:
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).rectangle((100, 100, size[0] // 2, 300), fill="black")
    buffer = io.BytesIO()
    kwargs = {"quality": 85, "dpi": dpi}
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        kwargs["exif"] = exif
    image.save(buffer, format="JPEG", **kwargs)
    return buffer.getvalue()


def _docx_bytes(rows: list[list[str]]) -> bytes:
    namespace = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    widths = [9000 // len(rows[0])] * len(rows[0])
    borders = "".join(
        f'<w:{side} w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    table = [f'<w:tbl><w:tblPr><w:tblBorders>{borders}</w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>']
    table += [f'<w:gridCol w:w="{w}"/>' for w in widths] + ["</w:tblGrid>"]
    for row in rows:
        cells = "".join(
            f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/></w:tcPr><w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p></w:tc>'
            for text, w in zip(row, widths)
        )
        table.append(f"<w:tr>{cells}</w:tr>")
    table.append("</w:tbl>")
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {namespace}><w:body>'
        f'<w:p><w:r><w:t>PT CONTOH ABADI · Daftar Barang</w:t></w:r></w:p>{"".join(table)}'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


ROWS = [["No", "Deskripsi", "Qty", "Jumlah"]] + [[str(i), f"Barang contoh {i}", str(i * 2), f"{i * 15000:,}".replace(",", ".")] for i in range(1, 6)]


# --------------------------------------------------------------------------- images

def test_image_page_dpi_trusts_scanner_metadata_and_sizes_the_rest():
    assert image_page_dpi(2480, 3508, 300.0) == 300.0          # scanner A4 at 300 DPI
    assert image_page_dpi(800, 450, None) == 96.0              # screenshot: enlarged before OCR
    assert image_page_dpi(3000, 4000, None) == pytest.approx(3000 / 8.27)  # photo of a sheet ≈ A4 wide
    assert image_page_dpi(4000, 3000, None) == pytest.approx(3000 / 8.27)  # landscape: short side


def test_png_becomes_one_page_pdf_and_output_is_deterministic():
    source = _png_bytes()
    first = convert_to_pdf(source, "tabel.png")
    second = convert_to_pdf(source, "tabel.png")
    assert first.page_count == 1 and first.source_kind == "png"
    assert first.pdf_bytes == second.pdf_bytes  # same file -> same SHA-256 -> cache and Riwayat match
    with pymupdf.open(stream=first.pdf_bytes, filetype="pdf") as document:
        page = document[0]
        assert page.rect.width == pytest.approx(800 * 72 / 96, abs=0.5)
        assert not page.get_text().strip()  # no text layer: the scan/OCR path reads it
        assert len(page.get_images()) == 1


def test_scanner_dpi_metadata_sets_the_paper_size():
    converted = convert_to_pdf(_png_bytes(size=(2480, 3508), dpi=(300, 300)), "scan.png")
    with pymupdf.open(stream=converted.pdf_bytes, filetype="pdf") as document:
        width, height = document[0].rect.width, document[0].rect.height
    assert width == pytest.approx(595.2, abs=1) and height == pytest.approx(841.9, abs=1)  # A4


def test_jpeg_is_embedded_without_reencoding():
    source = _jpeg_bytes()
    converted = convert_to_pdf(source, "foto.JPG")
    with pymupdf.open(stream=converted.pdf_bytes, filetype="pdf") as document:
        xref = document[0].get_images()[0][0]
        embedded = document.extract_image(xref)["image"]
    assert embedded == source


def test_phone_photo_exif_rotation_is_applied():
    # Stored landscape with "rotate 90° to view": the PDF page must be portrait.
    converted = convert_to_pdf(_jpeg_bytes(size=(4000, 3000), orientation=6), "foto_hp.jpeg")
    with pymupdf.open(stream=converted.pdf_bytes, filetype="pdf") as document:
        rect = document[0].rect
    assert rect.height > rect.width


def test_transparent_png_is_flattened_on_white():
    converted = convert_to_pdf(_png_bytes(transparent=True), "screenshot.png")
    with pymupdf.open(stream=converted.pdf_bytes, filetype="pdf") as document:
        pixmap = document[0].get_pixmap(dpi=72, alpha=False)
    corner = pixmap.pixel(2, 2)
    assert corner == (255, 255, 255)


def test_file_whose_content_does_not_match_its_extension_is_refused():
    with pytest.raises(ConversionError):
        convert_to_pdf(b"bukan gambar sama sekali", "tabel.png")
    with pytest.raises(ConversionError):
        convert_to_pdf(_png_bytes(), "tabel.jpg")  # PNG named .jpg
    with pytest.raises(ConversionError):
        convert_to_pdf(_png_bytes(), "catatan.txt")


# --------------------------------------------------------------------------- Word

def test_encrypted_or_legacy_word_file_gets_a_clear_message():
    with pytest.raises(ConversionError, match="kata sandi|.doc"):
        conversion._validate_docx(b"\xd0\xcf\x11\xe0" + b"\0" * 100)
    with pytest.raises(ConversionError):
        conversion._validate_docx(b"PK\x03\x04 rusak")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("xl/workbook.xml", "<x/>")
    with pytest.raises(ConversionError, match="bukan dokumen Word"):
        conversion._validate_docx(archive.getvalue())


@needs_soffice
def test_docx_becomes_a_digital_pdf_with_the_table_text_and_is_deterministic():
    source = _docx_bytes(ROWS)
    first = convert_to_pdf(source, "invoice.docx")
    second = convert_to_pdf(source, "invoice.docx")
    assert first.source_kind == "docx" and first.page_count == 1
    assert first.pdf_bytes == second.pdf_bytes
    with pymupdf.open(stream=first.pdf_bytes, filetype="pdf") as document:
        text = document[0].get_text()
        assert "Barang contoh 5" in text and "75.000" in text
        assert document.metadata.get("producer") == "DocuFlow"
        assert not document.metadata.get("creationDate")


@needs_soffice
def test_docx_table_is_extracted_like_a_digital_pdf():
    from backend.engine.document_parser import inspect_pdf

    converted = convert_to_pdf(_docx_bytes(ROWS), "invoice.docx")
    result = inspect_pdf(converted.pdf_bytes, run_ocr=False)
    page = result["pages"][0]
    assert not page.get("ocr_applied")
    tables = page["tables"]
    assert len(tables) == 1
    assert tables[0]["headers"] == ROWS[0]
    assert tables[0]["rows"] == ROWS[1:]


def test_docx_without_libreoffice_reports_how_to_continue(monkeypatch):
    monkeypatch.setattr(conversion, "find_soffice", lambda: None)
    with pytest.raises(conversion.ConverterUnavailable, match="LibreOffice"):
        convert_to_pdf(_docx_bytes(ROWS), "invoice.docx")


# --------------------------------------------------------------------------- API

def test_convert_endpoint_returns_pdf_for_images(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/convert",
        files={"file": ("tabel.png", _png_bytes(), "image/png")},
        headers=csrf,
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.headers["x-docuflow-source-kind"] == "png"
    assert response.headers["x-docuflow-page-count"] == "1"
    assert response.content.startswith(b"%PDF")


def test_convert_endpoint_refuses_unsupported_and_broken_files(browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    unsupported = client.post(
        "/api/documents/convert", files={"file": ("data.xlsx", b"PK\x03\x04", "application/octet-stream")}, headers=csrf,
    )
    assert unsupported.status_code == 400
    assert "PDF, Word (.docx), PNG, atau JPG" in unsupported.json()["detail"]
    broken = client.post(
        "/api/documents/convert", files={"file": ("rusak.jpg", b"\xff\xd8\xff rusak", "image/jpeg")}, headers=csrf,
    )
    assert broken.status_code == 422
    no_csrf = client.post("/api/documents/convert", files={"file": ("tabel.png", _png_bytes(), "image/png")})
    assert no_csrf.status_code in {401, 403}


def test_health_and_formats_report_word_support(browser_session_client_factory):
    client, _csrf = browser_session_client_factory()
    health = client.get("/api/health").json()
    assert health["version"] == "2.37.1"
    assert health["formats"]["pdf"] is True and health["formats"]["png"] is True
    assert health["formats"]["docx"] is docx_conversion_available()
    assert client.get("/api/documents/formats").json()["docx"] is docx_conversion_available()


# --------------------------------------------------------------------------- raster grid

def _grid_masks(stacked_glyph_x: int | None):
    """A 4-column ruled table, 6 rows of 40 px, optionally with a glyph stack."""
    height, width = 241, 400
    horizontal = np.zeros((height, width), dtype=np.uint8)
    vertical = np.zeros((height, width), dtype=np.uint8)
    for y in range(0, height, 40):
        horizontal[y, :] = 255
    for x in (0, 100, 200, 300, 399):
        vertical[:, x] = 255
    if stacked_glyph_x is not None:
        # The "1" of "Item 1", "Item 2", ... : a 22 px stroke inside every row.
        for top in range(0, height - 1, 40):
            vertical[top + 9:top + 31, stacked_glyph_x] = 255
    return horizontal, vertical


def test_glyphs_stacked_at_one_x_are_not_a_column_rule():
    horizontal, vertical = _grid_masks(stacked_glyph_x=160)
    _rows, columns = _region_grid_edges(horizontal, vertical, (0, 0, 400, 241), _cluster_pixel_positions)
    assert [round(value) for value in columns] == [0, 100, 200, 300, 399]


def test_real_and_broken_column_rules_are_kept():
    horizontal, vertical = _grid_masks(stacked_glyph_x=None)
    vertical[100:112, 200] = 0  # a rule fading out over part of one row
    _rows, columns = _region_grid_edges(horizontal, vertical, (0, 0, 400, 241), _cluster_pixel_positions)
    assert [round(value) for value in columns] == [0, 100, 200, 300, 399]


def test_tables_without_horizontal_rules_are_left_alone():
    vertical = np.zeros((200, 300), dtype=np.uint8)
    vertical[:, 150] = 255
    assert _drop_stacked_glyph_columns(vertical, (0, 0, 300, 200), [150.0], [], 2) == [150.0]
