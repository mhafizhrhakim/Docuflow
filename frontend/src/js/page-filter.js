import { isScanPage, pageHasNativeText } from "./page-classification.mjs";

/**
 * v2.47 "Digital / Scan" shows one kind of page. This says what it leaves out.
 *
 * @param {object[]} pages all pages of the document
 * @param {"digital"|"scan"} filter the kind on screen
 * @returns {{ text: string, button: string|null, kind: string, empty: boolean }|null}
 *   null when nothing is left out
 */
export function pagesNotShown(pages, filter) {
  const kind = filter === "scan" ? "digital" : "scan";
  const scan = pages.filter((page) => isScanPage(page) || page.table_extraction_status === "ocr_pending").length;
  const digital = pages.filter((page) => !isScanPage(page) && page.table_extraction_status !== "ocr_pending" && pageHasNativeText(page)).length;
  const shown = filter === "scan" ? scan : digital;
  const left = filter === "scan" ? digital : scan;
  if (!left) return null;
  if (!shown) {
    return {
      text: `Dokumen ini tidak punya halaman ${filter}; isinya ${left} halaman ${kind}.`,
      button: `Tampilkan halaman ${kind}`, kind, empty: true,
    };
  }
  return { text: `${left} halaman ${kind} tidak ditampilkan.`, button: `Tampilkan ${kind}`, kind, empty: false };
}
