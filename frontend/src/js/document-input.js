/**
 * Source formats DocuFlow opens (v2.20): PDF, Word (.docx) and images (PNG/JPG).
 *
 * Everything after the file picker works on PDF. A Word file or an image is
 * sent to the server once, comes back as PDF, and from then on is previewed,
 * extracted, kept in Riwayat and exported exactly like an uploaded PDF. The
 * converted File keeps the original name ("invoice.docx") so the user sees
 * what they chose; its type is application/pdf, which marks it as converted.
 */

const FORMATS = [
  { extension: ".pdf", kind: "pdf", badge: "PDF", mime: ["application/pdf"] },
  {
    extension: ".docx",
    kind: "docx",
    badge: "DOCX",
    mime: ["application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
  },
  { extension: ".png", kind: "png", badge: "PNG", mime: ["image/png"] },
  { extension: ".jpg", kind: "jpeg", badge: "JPG", mime: ["image/jpeg"] },
  { extension: ".jpeg", kind: "jpeg", badge: "JPG", mime: ["image/jpeg"] },
];

export const ACCEPT_ATTRIBUTE = [
  ...new Set(FORMATS.flatMap((format) => [format.extension, ...format.mime])),
].join(",");

export const SUPPORTED_FORMATS_TEXT = "PDF, Word (.docx), PNG, atau JPG";

function formatFor(file) {
  const name = String(file?.name ?? "").toLowerCase();
  const byExtension = FORMATS.find((format) => name.endsWith(format.extension));
  if (byExtension) return byExtension;
  const type = String(file?.type ?? "").toLowerCase();
  return FORMATS.find((format) => format.mime.includes(type)) ?? null;
}

/** "pdf" | "docx" | "png" | "jpeg" | null */
export function sourceKind(file) {
  return formatFor(file)?.kind ?? null;
}

export function isSupportedDocument(file) {
  return sourceKind(file) !== null;
}

/** True for a Word file or image that has not been turned into PDF yet. */
export function needsConversion(file) {
  const kind = sourceKind(file);
  return Boolean(kind && kind !== "pdf" && file?.type !== "application/pdf");
}

/** Short label for the file badge: PDF, DOCX, PNG, JPG. */
export function formatBadge(file) {
  return formatFor(file)?.badge ?? "PDF";
}

export function describeSourceKind(file) {
  const kind = sourceKind(file);
  if (kind === "docx") return "Word";
  if (kind === "png" || kind === "jpeg") return "gambar";
  return "PDF";
}

/**
 * Plain-language reason why the browser could not open a PDF (PDF.js error).
 * Returns { title, hint } for the empty preview state and the card status.
 */
export function describePdfOpenError(error) {
  const name = String(error?.name ?? "");
  const message = String(error?.message ?? "");
  if (name === "PasswordException" || /password/i.test(message)) {
    return {
      title: "PDF dilindungi kata sandi",
      hint: "Buka kunci PDF ini dulu (simpan ulang tanpa kata sandi), lalu unggah lagi.",
    };
  }
  if (name === "InvalidPDFException" || /invalid pdf|pdf structure|unexpected end|bad xref|xref/i.test(message)) {
    return {
      title: "File PDF rusak atau terpotong",
      hint: "File kemungkinan belum terunduh lengkap. Unduh ulang file aslinya dari email/sumbernya, lalu unggah lagi.",
    };
  }
  return {
    title: "PDF tidak dapat dibuka",
    hint: message
      ? `Pastikan file valid dan tidak dilindungi kata sandi. Detail: ${message}`
      : "Pastikan file valid dan tidak dilindungi kata sandi.",
  };
}

/** "invoice.docx" -> "invoice"; used for export and download file names. */
export function stripDocumentExtension(name) {
  return String(name ?? "").replace(/\.(pdf|docx|png|jpe?g)$/i, "");
}

/** Name the PDF upload carries; the server only accepts *.pdf for extraction. */
export function pdfUploadName(name) {
  const text = String(name ?? "dokumen");
  return /\.pdf$/i.test(text) ? text : `${stripDocumentExtension(text) || "dokumen"}.pdf`;
}

/**
 * Return a PDF File for any supported input. `convert(file, { signal })` must
 * resolve to the PDF Blob (the server conversion); a PDF is returned as is.
 */
export async function ensurePdfFile(file, { convert, signal } = {}) {
  if (!needsConversion(file)) return file;
  if (typeof convert !== "function") throw new Error("Konversi dokumen tidak tersedia.");
  const pdf = await convert(file, { signal });
  return new File([pdf], file.name, {
    type: "application/pdf",
    lastModified: file.lastModified ?? Date.now(),
  });
}
