"""Build-time check that Word and image conversion work inside the image (v2.20).

Run during `docker compose build`; a non-zero exit fails the build, so a
missing LibreOffice or font never reaches the server.
"""

import io
import sys
import zipfile

import pymupdf
from PIL import Image, ImageDraw

from backend.engine.document_conversion import convert_to_pdf, docx_conversion_available

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)
_DOCUMENT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
    '<w:p><w:r><w:t>DocuFlow smoke test</w:t></w:r></w:p>'
    "</w:body></w:document>"
)


def _docx() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr("word/document.xml", _DOCUMENT)
    return buffer.getvalue()


def _png() -> bytes:
    image = Image.new("RGB", (400, 120), "white")
    ImageDraw.Draw(image).rectangle((10, 10, 390, 110), outline="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def main() -> int:
    if not docx_conversion_available():
        print("smoke_convert: LibreOffice (soffice) not found", file=sys.stderr)
        return 1
    word = convert_to_pdf(_docx(), "smoke.docx")
    with pymupdf.open(stream=word.pdf_bytes, filetype="pdf") as document:
        text = document[0].get_text()
    if "DocuFlow smoke test" not in text:
        print(f"smoke_convert: Word text missing from PDF: {text!r}", file=sys.stderr)
        return 1
    image = convert_to_pdf(_png(), "smoke.png")
    if image.page_count != 1:
        print("smoke_convert: image did not become one PDF page", file=sys.stderr)
        return 1
    print("smoke_convert: Word and image conversion OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
