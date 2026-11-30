const WORD_PATTERN = /[\p{L}]{4,64}/gu;
const MAX_TERMS = 2000;

/**
 * Build a bounded, request-scoped frequency map from table word evidence.
 * Only normalized tokens and counts leave the browser; no page text, file name,
 * coordinates, or complete cell value is included.
 */
export function buildDocumentWordFrequency(pages) {
  const counts = new Map();
  if (!Array.isArray(pages)) return {};

  for (const page of pages) {
    const tables = Array.isArray(page?.tables) ? page.tables : [];
    for (const table of tables) {
      const rows = Array.isArray(table?.cell_word_evidence)
        ? table.cell_word_evidence
        : Array.isArray(table?.cell_ocr_data) ? table.cell_ocr_data : [];
      for (const row of rows) {
        if (!Array.isArray(row)) continue;
        for (const cell of row) {
          if (!cell || typeof cell !== "object") continue;
          const words = Array.isArray(cell.words) ? cell.words : [];
          const sourceTexts = words.length
            ? words.map((word) => String(word?.text ?? ""))
            : [String(cell.raw_text ?? "")];
          for (const sourceText of sourceTexts) {
            const matches = sourceText.normalize("NFKC").toLocaleLowerCase().match(WORD_PATTERN) ?? [];
            for (const token of matches) counts.set(token, (counts.get(token) ?? 0) + 1);
          }
        }
      }
    }
  }

  return Object.fromEntries(
    [...counts.entries()]
      .sort(([leftWord, leftCount], [rightWord, rightCount]) =>
        rightCount - leftCount || leftWord.localeCompare(rightWord))
      .slice(0, MAX_TERMS),
  );
}
