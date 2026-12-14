import test from "node:test";
import assert from "node:assert/strict";

import {
  describePdfOpenError,
  ACCEPT_ATTRIBUTE,
  ensurePdfFile,
  formatBadge,
  isSupportedDocument,
  needsConversion,
  pdfUploadName,
  sourceKind,
  stripDocumentExtension,
} from "../frontend/src/js/document-input.js";

const file = (name, type = "") => new File([new Uint8Array([1, 2, 3])], name, { type, lastModified: 1700000000000 });

test("supported formats are PDF, DOCX, PNG and JPG, by extension or MIME type", () => {
  assert.equal(sourceKind(file("a.pdf")), "pdf");
  assert.equal(sourceKind(file("a.DOCX")), "docx");
  assert.equal(sourceKind(file("a.png")), "png");
  assert.equal(sourceKind(file("a.JPG")), "jpeg");
  assert.equal(sourceKind(file("a.jpeg")), "jpeg");
  assert.equal(sourceKind(file("tanpa-ekstensi", "image/png")), "png");
  assert.equal(isSupportedDocument(file("a.doc")), false);
  assert.equal(isSupportedDocument(file("a.xlsx")), false);
  assert.equal(isSupportedDocument(file("a.heic", "image/heic")), false);
  for (const token of [".pdf", ".docx", ".png", ".jpg", ".jpeg", "image/jpeg"]) {
    assert.ok(ACCEPT_ATTRIBUTE.split(",").includes(token), token);
  }
});

test("only Word files and images that are not PDF yet need conversion", () => {
  assert.equal(needsConversion(file("a.pdf", "application/pdf")), false);
  assert.equal(needsConversion(file("a.docx")), true);
  assert.equal(needsConversion(file("a.png", "image/png")), true);
  // A converted file keeps its name but is a PDF.
  assert.equal(needsConversion(file("a.docx", "application/pdf")), false);
});

test("badges, export names and the upload name follow the chosen file", () => {
  assert.equal(formatBadge(file("a.docx")), "DOCX");
  assert.equal(formatBadge(file("a.jpeg")), "JPG");
  assert.equal(stripDocumentExtension("Invoice Mei.docx"), "Invoice Mei");
  assert.equal(stripDocumentExtension("foto.JPG"), "foto");
  assert.equal(stripDocumentExtension("laporan.v2.pdf"), "laporan.v2");
  assert.equal(pdfUploadName("Invoice Mei.docx"), "Invoice Mei.pdf");
  assert.equal(pdfUploadName("scan.pdf"), "scan.pdf");
});

test("ensurePdfFile converts once and keeps the original name", async () => {
  let calls = 0;
  const convert = async () => { calls += 1; return new Blob(["%PDF-1.7"], { type: "application/pdf" }); };
  const source = file("Invoice Mei.docx");
  const converted = await ensurePdfFile(source, { convert });
  assert.equal(calls, 1);
  assert.equal(converted.name, "Invoice Mei.docx");
  assert.equal(converted.type, "application/pdf");
  assert.equal(converted.lastModified, source.lastModified);
  const again = await ensurePdfFile(converted, { convert });
  assert.equal(again, converted);
  assert.equal(calls, 1);
  const pdf = file("a.pdf", "application/pdf");
  assert.equal(await ensurePdfFile(pdf, { convert }), pdf);
});

test("describePdfOpenError gives a plain reason for damaged and locked PDFs", () => {
  const damaged = describePdfOpenError({ name: "InvalidPDFException", message: "Invalid PDF structure." });
  assert.equal(damaged.title, "File PDF rusak atau terpotong");
  assert.match(damaged.hint, /Unduh ulang/);
  const locked = describePdfOpenError({ name: "PasswordException", message: "No password given" });
  assert.equal(locked.title, "PDF dilindungi kata sandi");
  const other = describePdfOpenError(new Error("boom"));
  assert.equal(other.title, "PDF tidak dapat dibuka");
  assert.match(other.hint, /boom/);
  assert.equal(describePdfOpenError(undefined).title, "PDF tidak dapat dibuka");
});
