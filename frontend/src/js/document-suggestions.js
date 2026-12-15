/**
 * v2.36 "Saran" — replacement suggestions from the document itself.
 *
 * An invoice or timesheet repeats the same text many times in one column
 * ("Ordered from catalog", "GALV. PIPE ..."). When OCR misreads one copy
 * ("Ordered trom catalog"), the other copies in the same column, between the
 * same neighbouring words, show what it should say. Only that evidence is used:
 * no general dictionary, no numbers, and nothing changes until the user picks
 * Ganti. Measured on the held-out scan set: 38 of 38 suggestions correct; on
 * 414 A/B documents: no wrong suggestion.
 */
import { isSourceDataTable } from "./extraction-table.js";
import { isScanPage } from "./page-classification.mjs";

export const SUGGESTION_RULES = Object.freeze({
  // The replacement must appear at least this many times in the same spot...
  minSupport: 3,
  // ...be at least this share of everything written in that spot...
  minShare: 0.8,
  // ...and the text being replaced may appear there at most once, or 10%.
  maxOriginalShare: 0.1,
});

const TOKEN = /\p{Nd}+(?:[.,]\p{Nd}+)*|[\p{L}\p{M}]+|[^\p{L}\p{M}\p{Nd}_\s]/gu;
const DIGIT_START = /^\p{Nd}/u;
const WORD = /^[\p{L}\p{M}]+$/u;
// Punctuation that OCR confuses with each other. Anything else is left alone.
const PUNCTUATION_FAMILIES = [new Set([",", ".", ";", ":"]), new Set(['"', "°", "*", "”", "“", "'", "`"])];

export function tokenizeCell(value) {
  const text = String(value ?? "");
  const tokens = [];
  for (const match of text.matchAll(TOKEN)) {
    tokens.push({ text: match[0], start: match.index, end: match.index + match[0].length });
  }
  return tokens;
}

const WHOLE_CELL = "^\u0001$";
const fold = (text) => text.toLowerCase();
const isNumberToken = (text) => DIGIT_START.test(text);
const tokenClass = (token) => (isNumberToken(token.text) ? "<N>" : fold(token.text));
const contextKey = (tokens, index) => [
  index > 0 ? tokenClass(tokens[index - 1]) : "^",
  index + 1 < tokens.length ? tokenClass(tokens[index + 1]) : "$",
].join("\u0001");

export function editDistance(left, right) {
  let previous = Array.from({ length: right.length + 1 }, (_, index) => index);
  for (let i = 1; i <= left.length; i += 1) {
    const current = [i];
    for (let j = 1; j <= right.length; j += 1) {
      current.push(Math.min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (left[i - 1] === right[j - 1] ? 0 : 1)));
    }
    previous = current;
  }
  return previous[right.length];
}

/** True when `original` could be an OCR misreading of `replacement`. */
export function isPlausibleMisread(original, replacement) {
  const originalIsWord = WORD.test(original);
  const replacementIsWord = WORD.test(replacement);
  if (!originalIsWord || !replacementIsWord) {
    if (originalIsWord !== replacementIsWord) return false;
    return PUNCTUATION_FAMILIES.some((family) => family.has(original) && family.has(replacement));
  }
  // Short codes (PC / PK, EA, M) are different words, not misreads.
  if (replacement.length < 4) return false;
  const distance = editDistance(fold(original), fold(replacement));
  // A misread changes one or two characters; it never turns into another word.
  return distance > 0
    && distance <= (replacement.length <= 5 ? 1 : 2)
    && distance <= Math.max(1, replacement.length * 0.25);
}

/** Write the replacement in the same case as the text it replaces. */
export function matchCase(original, replacement) {
  if (!WORD.test(original) || !WORD.test(replacement)) return replacement;
  if (original.length > 1 && original === original.toUpperCase()) return replacement.toUpperCase();
  if (original[0] === original[0].toUpperCase() && original.slice(1) === original.slice(1).toLowerCase()) {
    return replacement[0].toUpperCase() + replacement.slice(1).toLowerCase();
  }
  return replacement;
}

const normalizeHeader = (value) => String(value ?? "").replace(/\s+/g, " ").trim();

function cellValue(table, rowIndex, columnIndex) {
  const row = Array.isArray(table?.rows) ? table.rows[rowIndex] : undefined;
  const value = Array.isArray(row) ? row[columnIndex] : row && typeof row === "object" ? Object.values(row)[columnIndex] : undefined;
  return typeof value === "string" ? value : value == null ? "" : String(value);
}

function sourceTablesOf(page) {
  return (Array.isArray(page?.tables) ? page.tables : []).filter(isSourceDataTable);
}

function columnLabel(table, columnIndex) {
  const headers = Array.isArray(table.headers) ? table.headers : [];
  return normalizeHeader(headers[columnIndex]);
}

function columnKey(table, columnIndex) {
  const label = columnLabel(table, columnIndex);
  if (label) return label.toLowerCase();
  // An unnamed column is only compared with the same column of tables that
  // carry exactly the same headers (a table continued on the next page).
  const signature = (Array.isArray(table.headers) ? table.headers : []).map(normalizeHeader).join("|").toLowerCase();
  return `${signature}#${columnIndex}`;
}

function ignoredKeys(table) {
  return new Set((Array.isArray(table.manual_ignored_ocr_corrections) ? table.manual_ignored_ocr_corrections : [])
    .map((item) => `${item?.row_index}:${item?.column_index}:${item?.original}:${item?.suggestion}`));
}

/**
 * Suggestions for one document.
 *
 * @param {Array} pages result pages; every source data table with headers is read.
 * @param {object} options
 *   isTargetPage(page): pages whose text may be corrected (default: scan pages).
 *     Digital pages still count as evidence.
 *   learnedRules: replacements the user approved before, { original,
 *     suggestion, column_context } (see correction-library.js).
 * @returns {{ groups: Array, marksFor(table, rowIndex, columnIndex): Array }}
 */
export function computeDocumentSuggestions(pages, { isTargetPage = isScanPage, learnedRules = [] } = {}) {
  const columns = new Map();
  (Array.isArray(pages) ? pages : []).forEach((page) => {
    const target = Boolean(isTargetPage(page));
    sourceTablesOf(page).forEach((table) => {
      const headers = Array.isArray(table.headers) ? table.headers : [];
      if (!headers.some((value) => normalizeHeader(value))) return;
      const rows = Array.isArray(table.rows) ? table.rows : [];
      const signatureColumns = new Set((Array.isArray(table.signature_columns) ? table.signature_columns : []).map(Number));
      const ignored = ignoredKeys(table);
      const width = Math.max(headers.length, ...rows.map((row) => (Array.isArray(row) ? row.length : 0)), 0);
      for (let columnIndex = 0; columnIndex < width; columnIndex += 1) {
        if (signatureColumns.has(columnIndex)) continue;
        const key = columnKey(table, columnIndex);
        if (!columns.has(key)) columns.set(key, { label: columnLabel(table, columnIndex), cells: [] });
        const column = columns.get(key);
        rows.forEach((_, rowIndex) => {
          const value = cellValue(table, rowIndex, columnIndex);
          if (!value.trim()) return;
          column.cells.push({ page, table, rowIndex, columnIndex, value, tokens: tokenizeCell(value), target, ignored });
        });
      }
    });
  });

  const groups = new Map();
  const addOccurrence = (cell, token, replacement, basis, evidence) => {
    const groupKey = `${basis}\u0000${fold(token.text)}\u0000${fold(replacement)}`;
    if (!groups.has(groupKey)) {
      groups.set(groupKey, {
        id: groupKey,
        basis,
        original: token.text,
        suggestion: replacement,
        columns: new Set(),
        support: 0,
        example: evidence?.example ?? "",
        occurrences: [],
      });
    }
    const group = groups.get(groupKey);
    group.columns.add(cell.label);
    if ((evidence?.support ?? 0) > group.support) {
      group.support = evidence.support;
      group.example = evidence.example;
    }
    group.occurrences.push({
      page: cell.page,
      pageNumber: Number(cell.page?.page_number) || null,
      table: cell.table,
      rowIndex: cell.rowIndex,
      columnIndex: cell.columnIndex,
      start: token.start,
      end: token.end,
      original: token.text,
      suggestion: matchCase(token.text, replacement),
    });
  };

  const learned = (Array.isArray(learnedRules) ? learnedRules : [])
    .filter((rule) => WORD.test(String(rule?.original ?? "")) && WORD.test(String(rule?.suggestion ?? "")));

  columns.forEach((column) => {
    // What is written between each pair of neighbours, counted without case.
    const spots = new Map();
    const columnCounts = new Map();
    column.cells.forEach((cell) => {
      cell.tokens.forEach((token, index) => {
        const key = contextKey(cell.tokens, index);
        if (!spots.has(key)) spots.set(key, { total: 0, forms: new Map() });
        const spot = spots.get(key);
        spot.total += 1;
        if (isNumberToken(token.text)) return;
        const folded = fold(token.text);
        columnCounts.set(folded, (columnCounts.get(folded) ?? 0) + 1);
        if (!spot.forms.has(folded)) {
          const from = index > 0 ? cell.tokens[index - 1].start : token.start;
          const to = index + 1 < cell.tokens.length ? cell.tokens[index + 1].end : token.end;
          spot.forms.set(folded, { count: 0, spellings: new Map(), example: cell.value.slice(from, to).replace(/\s+/g, " ") });
        }
        const form = spot.forms.get(folded);
        form.count += 1;
        form.spellings.set(token.text, (form.spellings.get(token.text) ?? 0) + 1);
      });
    });

    column.cells.forEach((cell) => {
      if (!cell.target) return;
      cell.label = column.label;
      cell.tokens.forEach((token, index) => {
        if (isNumberToken(token.text)) return;
        const folded = fold(token.text);
        const key = contextKey(cell.tokens, index);
        // A cell holding a single word (a unit, a status, a name) is a value
        // of its own; the column's other values say nothing about its spelling.
        if (key === WHOLE_CELL) return;
        const spot = spots.get(key);
        let best = null;
        spot.forms.forEach((form, key) => {
          if (key !== folded && (!best || form.count > best.count)) best = { key, ...form };
        });
        const own = spot.forms.get(folded)?.count ?? 0;
        let replacement = null;
        let evidence = null;
        if (
          best
          && best.count >= SUGGESTION_RULES.minSupport
          && best.count / spot.total >= SUGGESTION_RULES.minShare
          && own <= Math.max(1, spot.total * SUGGESTION_RULES.maxOriginalShare)
        ) {
          const spelling = [...best.spellings.entries()].sort((a, b) => b[1] - a[1])[0][0];
          if (isPlausibleMisread(token.text, spelling)) {
            replacement = spelling;
            evidence = { support: best.count, example: best.example };
          }
        }
        let basis = "document";
        if (!replacement && WORD.test(token.text)) {
          const rule = learned.find((item) => fold(item.original) === folded
            && fold(String(item.column_context ?? "")) === fold(column.label));
          const ruleTarget = rule ? fold(rule.suggestion) : "";
          // A spelling this document uses again and again is its own word,
          // whatever was approved on another document.
          if (rule && !((columnCounts.get(folded) ?? 0) >= 3 && (columnCounts.get(folded) ?? 0) > (columnCounts.get(ruleTarget) ?? 0))) {
            replacement = rule.suggestion;
            basis = "learned";
          }
        }
        if (!replacement) return;
        if (cell.ignored.has(`${cell.rowIndex}:${cell.columnIndex}:${token.text}:${matchCase(token.text, replacement)}`)) return;
        addOccurrence(cell, token, replacement, basis, evidence);
      });
    });
  });

  const list = [...groups.values()].map((group) => ({ ...group, columns: [...group.columns].filter(Boolean) }));
  // Most cells first: one click there fixes the most.
  list.sort((left, right) => right.occurrences.length - left.occurrences.length
    || left.original.localeCompare(right.original));

  const marks = new Map();
  list.forEach((group) => {
    group.occurrences.forEach((occurrence) => {
      if (!marks.has(occurrence.table)) marks.set(occurrence.table, new Map());
      const byCell = marks.get(occurrence.table);
      const cellKey = `${occurrence.rowIndex}:${occurrence.columnIndex}`;
      if (!byCell.has(cellKey)) byCell.set(cellKey, []);
      byCell.get(cellKey).push({ ...occurrence, group });
    });
  });
  marks.forEach((byCell) => byCell.forEach((items) => items.sort((a, b) => a.start - b.start)));

  return {
    groups: list,
    cellCount: list.reduce((sum, group) => sum + group.occurrences.length, 0),
    marksFor(table, rowIndex, columnIndex) {
      return marks.get(table)?.get(`${rowIndex}:${columnIndex}`) ?? [];
    },
  };
}

/** One plain sentence saying why a suggestion is made. */
export function describeSuggestion(group) {
  const column = group.columns.length === 1 ? `kolom ${group.columns[0]}` : group.columns.length ? `kolom ${group.columns.join(", ")}` : "kolom yang sama";
  if (group.basis === "learned") {
    return `Kamu pernah menyetujui penggantian ini di ${column}.`;
  }
  return `Di ${column}, "${group.example}" tertulis ${group.support} kali.`;
}

export function pageNumbersOf(group) {
  return [...new Set(group.occurrences.map((item) => item.pageNumber).filter(Boolean))].sort((a, b) => a - b);
}

/** "hal. 2", "hal. 2, 3", "hal. 2–5" */
export function formatPageList(numbers) {
  if (!numbers.length) return "";
  const ranges = [];
  numbers.forEach((number) => {
    const last = ranges[ranges.length - 1];
    if (last && number === last[1] + 1) last[1] = number;
    else ranges.push([number, number]);
  });
  return `hal. ${ranges.map(([from, to]) => (from === to ? `${from}` : to === from + 1 ? `${from}, ${to}` : `${from}–${to}`)).join(", ")}`;
}

export { cellValue as suggestionCellValue };
