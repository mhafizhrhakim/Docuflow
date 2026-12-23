/**
 * Structural table edits (v2.38): insert and delete rows and columns, header
 * rows, split / merge / shift cells, split and join rows, with undo / redo
 * and "back to the extracted result".
 *
 * Every operation works on the table object the views already hold, in
 * place, so history saving, export and Saran see the edited table. Arrays
 * that run parallel to rows or columns (source boxes, review flags, OCR
 * evidence, Paraf columns, review issues) are moved with the cells, so a
 * yellow mark or a "show in PDF" box stays on the value it belongs to.
 */

export const UNDO_LIMIT = 40;

const MATRIX_FIELDS = [
  ["cell_source_bboxes", null],
  ["cell_review_flags", false],
  ["cell_word_evidence", null],
  ["cell_confidence", null],
  ["cell_ocr_data", null],
  ["manual_cell_marks", false],
];
const ROW_FIELDS = [
  ["row_source_bboxes", null],
  ["rows_need_review", false],
  ["row_review_reasons", null],
  ["row_continuations", null],
  ["row_continuation_evidence", null],
  ["row_confidence", null],
];
const COLUMN_FIELDS = [
  ["header_review_flags", false],
  ["column_source_bounds", null],
  ["column_bounds", null],
];

const stacks = new WeakMap();

function stackOf(table) {
  let entry = stacks.get(table);
  if (!entry) {
    entry = { undo: [], redo: [] };
    stacks.set(table, entry);
  }
  return entry;
}

function clone(value) {
  if (typeof globalThis.structuredClone === "function") return globalThis.structuredClone(value);
  return JSON.parse(JSON.stringify(value));
}

/** A copy of the table without the stored original. */
export function snapshotTable(table) {
  const { manual_original: _original, ...rest } = table;
  return clone(rest);
}

/** Put a snapshot back into the same object (views keep their reference). */
export function restoreTable(table, snapshot) {
  const keep = { manual_original: table.manual_original, user_title: table.user_title };
  Object.keys(table).forEach((key) => { delete table[key]; });
  Object.assign(table, clone(snapshot));
  if (keep.manual_original !== undefined) table.manual_original = keep.manual_original;
  if (keep.user_title !== undefined) table.user_title = keep.user_title;
  else delete table.user_title;
}

/** Keep the extracted table once, before the first change of any kind. */
export function rememberOriginal(table) {
  if (!table || typeof table !== "object" || table.manual_original) return;
  table.manual_original = snapshotTable(table);
}

function beginEdit(table) {
  rememberOriginal(table);
  const entry = stackOf(table);
  entry.undo.push(snapshotTable(table));
  if (entry.undo.length > UNDO_LIMIT) entry.undo.shift();
  entry.redo.length = 0;
}

function finishEdit(table) {
  table.manual_edits = true;
  table.manual_edit_count = (Number(table.manual_edit_count) || 0) + 1;
}

/** Record a change that was already made to the table (a typed cell). */
export function recordEdit(table, snapshotBefore) {
  if (!table.manual_original) table.manual_original = snapshotBefore ? clone(snapshotBefore) : snapshotTable(table);
  const entry = stackOf(table);
  entry.undo.push(snapshotBefore ?? snapshotTable(table));
  if (entry.undo.length > UNDO_LIMIT) entry.undo.shift();
  entry.redo.length = 0;
  finishEdit(table);
}

/**
 * v2.39 "Ambil ulang tabel": the table takes the content of a table built
 * from an area, as one undoable edit. The object stays the same, so its
 * place, number and undo history are kept; "Kembalikan ke hasil asli" still
 * brings back the extracted table.
 */
export function replaceTableContent(table, content, keepKeys = ["table_index", "source_page", "page_number", "user_title", "export_source_name"]) {
  if (!table || typeof table !== "object" || !content || typeof content !== "object") return false;
  const before = snapshotTable(table);
  rememberOriginal(table);
  const kept = {};
  keepKeys.forEach((key) => { if (table[key] !== undefined) kept[key] = table[key]; });
  const original = table.manual_original;
  const count = Number(table.manual_edit_count) || 0;
  Object.keys(table).forEach((key) => { delete table[key]; });
  Object.assign(table, clone(content), kept);
  delete table.manual_cell_marks;
  delete table.manual_header_marks;
  table.manual_original = original;
  table.manual_edit_count = count;
  recordEdit(table, before);
  return true;
}

export function canUndo(table) { return Boolean(table) && stackOf(table).undo.length > 0; }
export function canRedo(table) { return Boolean(table) && stackOf(table).redo.length > 0; }
export function editCount(table) { return Number(table?.manual_edit_count) || 0; }
export function canRevert(table) { return Boolean(table?.manual_original) && editCount(table) > 0; }

export function undoTableEdit(table) {
  const entry = stackOf(table);
  const snapshot = entry.undo.pop();
  if (!snapshot) return false;
  entry.redo.push(snapshotTable(table));
  restoreTable(table, snapshot);
  return true;
}

export function redoTableEdit(table) {
  const entry = stackOf(table);
  const snapshot = entry.redo.pop();
  if (!snapshot) return false;
  entry.undo.push(snapshotTable(table));
  restoreTable(table, snapshot);
  return true;
}

/** Back to the table as extracted. Undoable, like any other edit. */
export function revertTable(table) {
  if (!table?.manual_original) return false;
  const entry = stackOf(table);
  entry.undo.push(snapshotTable(table));
  if (entry.undo.length > UNDO_LIMIT) entry.undo.shift();
  entry.redo.length = 0;
  restoreTable(table, table.manual_original);
  table.manual_edit_count = 0;
  delete table.manual_edits;
  return true;
}

function cellText(value) { return String(value ?? ""); }

function rowArray(row) {
  if (Array.isArray(row)) return row;
  if (row && typeof row === "object") return Object.values(row).map(cellText);
  return [];
}

/** Column count as the renderer sees it. */
export function columnCountOf(table) {
  const rows = Array.isArray(table?.rows) ? table.rows : [];
  return Math.max(
    1,
    Number(table?.column_count) || 0,
    Array.isArray(table?.headers) ? table.headers.length : 0,
    ...rows.map((row) => rowArray(row).length),
  );
}

function headerRowsOf(table) {
  return Array.isArray(table.header_rows) ? table.header_rows.filter(Array.isArray) : [];
}

/** Rows as arrays of equal width; header arrays padded to the same width. */
function normalize(table) {
  const width = Math.max(columnCountOf(table), ...headerRowsOf(table).map((row) => row.length));
  table.rows = (Array.isArray(table.rows) ? table.rows : []).map((row) => {
    const values = rowArray(row).map(cellText);
    while (values.length < width) values.push("");
    return values;
  });
  const headers = Array.isArray(table.headers) ? table.headers.map(cellText) : [];
  while (headers.length < width) headers.push("");
  table.headers = headers.slice(0, width);
  if (Array.isArray(table.header_rows)) {
    table.header_rows = headerRowsOf(table).map((row) => {
      const values = row.map(cellText);
      while (values.length < width) values.push("");
      return values.slice(0, width);
    });
  }
  table.column_count = width;
  return width;
}

function mapList(list, sources, fallback) {
  return sources.map((source) => (source === null || source === undefined
    ? clone(fallback)
    : list[source] === undefined ? clone(fallback) : list[source]));
}

function inverse(sources) {
  const map = new Map();
  sources.forEach((source, index) => {
    if (source !== null && source !== undefined && !map.has(source)) map.set(source, index);
  });
  return map;
}

/** Rebuild every column-parallel field from new→old column sources. */
function remapColumns(table, sources) {
  const width = normalize(table);
  const newIndex = inverse(sources);
  table.rows = table.rows.map((row) => mapList(row, sources, ""));
  MATRIX_FIELDS.forEach(([field, fallback]) => {
    if (!Array.isArray(table[field])) return;
    table[field] = table[field].map((row) => (Array.isArray(row) ? mapList(row, sources, fallback) : row));
  });
  table.headers = mapList(table.headers, sources, "");
  if (Array.isArray(table.header_rows)) table.header_rows = table.header_rows.map((row) => mapList(row, sources, ""));
  if (Array.isArray(table.manual_header_marks)) {
    table.manual_header_marks = table.manual_header_marks.map((row) => (Array.isArray(row) ? mapList(row, sources, false) : row));
  }
  COLUMN_FIELDS.forEach(([field, fallback]) => {
    if (Array.isArray(table[field]) && table[field].length >= Math.min(width, 1)) {
      table[field] = mapList(table[field], sources, fallback);
    }
  });
  if (Array.isArray(table.header_cells)) {
    table.header_cells = table.header_cells.flatMap((cell) => {
      if (!cell || typeof cell !== "object") return [];
      const start = Number(cell.column) || 0;
      const span = Math.max(1, Number(cell.colspan) || 1);
      const covered = sources
        .map((source, index) => (source !== null && source !== undefined && source >= start && source < start + span ? index : -1))
        .filter((index) => index >= 0);
      if (!covered.length) return [];
      return [{ ...cell, column: Math.min(...covered), colspan: Math.max(...covered) - Math.min(...covered) + 1 }];
    });
  }
  if (Array.isArray(table.header_ocr_diagnostics)) {
    table.header_ocr_diagnostics = table.header_ocr_diagnostics.flatMap((item) => {
      const index = newIndex.get(Number(item?.column_index));
      return index === undefined ? [] : [{ ...item, column_index: index }];
    });
  }
  if (Array.isArray(table.signature_columns)) {
    table.signature_columns = table.signature_columns
      .map((column) => newIndex.get(Number(column)))
      .filter((column) => column !== undefined);
  }
  remapCellKeys(table, (row, column) => [row, newIndex.get(column)]);
  remapIssues(table, (row) => row, (column) => newIndex.get(column));
  remapContextRows(table, (row) => row, (column) => newIndex.get(column));
  table.column_count = sources.length;
}

/** Rebuild every row-parallel field from new→old row sources. */
function remapRows(table, sources) {
  const width = normalize(table);
  const newIndex = inverse(sources);
  table.rows = sources.map((source) => (source === null || source === undefined
    ? Array(width).fill("")
    : table.rows[source].slice()));
  MATRIX_FIELDS.forEach(([field, fallback]) => {
    if (!Array.isArray(table[field])) return;
    const old = table[field];
    table[field] = sources.map((source) => (source === null || source === undefined || !Array.isArray(old[source])
      ? Array(width).fill(fallback)
      : old[source]));
  });
  ROW_FIELDS.forEach(([field, fallback]) => {
    if (Array.isArray(table[field])) table[field] = mapList(table[field], sources, fallback);
  });
  if (Array.isArray(table.row_classifications)) {
    const byRow = new Map(table.row_classifications.map((item) => [Number(item?.row_index), item]));
    table.row_classifications = sources.flatMap((source, index) => {
      const item = byRow.get(source);
      return item ? [{ ...item, row_index: index, row_number: index + 1 }] : [];
    });
  }
  if (Array.isArray(table.smart_review_report?.items)) {
    table.smart_review_report.items = table.smart_review_report.items.flatMap((item) => {
      const row = Number(item?.row_index);
      if (!Number.isInteger(row)) return [item];
      const index = newIndex.get(row);
      return index === undefined ? [] : [{ ...item, row_index: index, row_number: index + 1 }];
    });
  }
  remapCellKeys(table, (row, column) => [newIndex.get(row), column]);
  remapIssues(table, (row) => newIndex.get(row), (column) => column);
  remapContextRows(table, (row) => newIndex.get(row), (column) => column);
  table.row_count = table.rows.length;
}

/** signature_cell_text and approved OCR corrections are keyed by cell. */
function remapCellKeys(table, mapCell) {
  if (table.signature_cell_text && typeof table.signature_cell_text === "object") {
    const next = {};
    Object.entries(table.signature_cell_text).forEach(([key, value]) => {
      const [row, column] = key.split(":").map(Number);
      const [newRow, newColumn] = mapCell(row, column);
      if (newRow !== undefined && newColumn !== undefined) next[`${newRow}:${newColumn}`] = value;
    });
    table.signature_cell_text = next;
  }
  ["manual_ocr_corrections", "manual_ignored_ocr_corrections"].forEach((field) => {
    if (!Array.isArray(table[field])) return;
    table[field] = table[field].flatMap((item) => {
      if (!item || typeof item !== "object" || !("row_index" in item)) return [item];
      const [row, column] = mapCell(Number(item.row_index), Number(item.column_index));
      return row === undefined || column === undefined ? [] : [{ ...item, row_index: row, column_index: column }];
    });
  });
}

/** Continuation lines shown inside a cell follow that cell. */
function remapContextRows(table, mapRow, mapColumn) {
  if (!Array.isArray(table.context_rows)) return;
  table.context_rows = table.context_rows.flatMap((item) => {
    if (!item || typeof item !== "object") return [item];
    const next = { ...item };
    if (item.row_index !== null && item.row_index !== undefined && Number.isInteger(Number(item.row_index))) {
      const row = mapRow(Number(item.row_index));
      if (row === undefined) return [];
      next.row_index = row;
    }
    if (item.column_index !== null && item.column_index !== undefined && Number.isInteger(Number(item.column_index))) {
      const column = mapColumn(Number(item.column_index));
      if (column === undefined) delete next.column_index;
      else next.column_index = column;
    }
    return [next];
  });
}

function remapIssues(table, mapRow, mapColumn) {
  if (!Array.isArray(table.review_issues)) return;
  table.review_issues = table.review_issues.flatMap((issue) => {
    if (!issue || typeof issue !== "object") return [issue];
    const next = { ...issue };
    let pointedAtRows = false;
    let keepsRows = false;
    if (Number.isInteger(Number(issue.row_index)) && issue.row_index !== null && issue.row_index !== undefined) {
      pointedAtRows = true;
      const row = mapRow(Number(issue.row_index));
      if (row === undefined) delete next.row_index;
      else { next.row_index = row; keepsRows = true; }
    }
    if (Array.isArray(issue.row_indices)) {
      pointedAtRows = pointedAtRows || issue.row_indices.length > 0;
      next.row_indices = issue.row_indices.map((row) => mapRow(Number(row))).filter((row) => row !== undefined);
      keepsRows = keepsRows || next.row_indices.length > 0;
    }
    if (issue.column_index !== null && issue.column_index !== undefined && Number.isInteger(Number(issue.column_index))) {
      const column = mapColumn(Number(issue.column_index));
      if (column === undefined) delete next.column_index;
      else next.column_index = column;
    }
    if (Array.isArray(issue.cells)) {
      pointedAtRows = pointedAtRows || issue.cells.length > 0;
      next.cells = issue.cells.flatMap((cell) => {
        if (!Array.isArray(cell)) return [];
        const row = mapRow(Number(cell[0]));
        const column = mapColumn(Number(cell[1]));
        return row === undefined || column === undefined ? [] : [[row, column]];
      });
      keepsRows = keepsRows || next.cells.length > 0;
    }
    return pointedAtRows && !keepsRows ? [] : [next];
  });
}

function range(count) { return Array.from({ length: count }, (_, index) => index); }

function ensureMatrix(table, field, fallback) {
  const width = columnCountOf(table);
  if (!Array.isArray(table[field])) table[field] = [];
  while (table[field].length < table.rows.length) table[field].push(Array(width).fill(fallback));
  table[field] = table[field].map((row) => {
    const values = Array.isArray(row) ? row.slice() : [];
    while (values.length < width) values.push(fallback);
    return values;
  });
  return table[field];
}

export function markCellEdited(table, rowIndex, columnIndex) {
  if (!Array.isArray(table?.rows)) return;
  const marks = ensureMatrix(table, "manual_cell_marks", false);
  if (marks[rowIndex]) marks[rowIndex][columnIndex] = true;
}

export function markHeaderEdited(table, headerRow, columnIndex) {
  const width = columnCountOf(table);
  if (!Array.isArray(table.manual_header_marks)) table.manual_header_marks = [];
  while (table.manual_header_marks.length <= headerRow) table.manual_header_marks.push(Array(width).fill(false));
  const row = table.manual_header_marks[headerRow];
  while (row.length < width) row.push(false);
  row[columnIndex] = true;
}

function rebuildFlatHeaders(table) {
  const rows = headerRowsOf(table);
  if (!rows.length) return;
  const width = columnCountOf(table);
  table.headers = range(width).map((column) => rows
    .map((row) => cellText(row[column]).trim())
    .filter(Boolean)
    .join(" / "));
  table.header_detected = table.headers.some((value) => value.trim());
}

/** Flattened labels for some columns only, so other labels stay as extracted. */
function refreshFlatHeaders(table, columns) {
  const rows = headerRowsOf(table);
  if (!rows.length) return;
  columns.forEach((column) => {
    table.headers[column] = rows.map((row) => cellText(row[column]).trim()).filter(Boolean).join(" / ");
  });
  table.header_detected = table.headers.some((value) => cellText(value).trim());
}

function headerRowCountOf(table) {
  const fromCells = Array.isArray(table.header_cells) && table.header_cells.length
    ? Math.max(...table.header_cells.map((cell) => (Number(cell?.row) || 0) + Math.max(1, Number(cell?.rowspan) || 1)))
    : 0;
  return Math.max(fromCells, headerRowsOf(table).length);
}

function hasHeaderText(table) {
  return (Array.isArray(table.headers) && table.headers.some((value) => cellText(value).trim()))
    || headerRowsOf(table).some((row) => row.some((value) => cellText(value).trim()));
}

const result = (ok, message) => ({ ok, message });

export function insertRow(table, rowIndex, where = "below") {
  const count = Array.isArray(table?.rows) ? table.rows.length : 0;
  const at = Math.max(0, Math.min(count, where === "above" ? rowIndex : rowIndex + 1));
  beginEdit(table);
  remapRows(table, [...range(at), null, ...range(count - at).map((index) => index + at)]);
  finishEdit(table);
  return result(true, `Baris kosong disisipkan ${where === "above" ? "di atas" : "di bawah"} baris ${rowIndex + 1}.`);
}

export function deleteRow(table, rowIndex) {
  const count = Array.isArray(table?.rows) ? table.rows.length : 0;
  if (rowIndex < 0 || rowIndex >= count) return result(false, "Baris tidak ditemukan.");
  beginEdit(table);
  remapRows(table, range(count).filter((index) => index !== rowIndex));
  finishEdit(table);
  return result(true, `Baris ${rowIndex + 1} dihapus.`);
}

export function insertColumn(table, columnIndex, where = "right") {
  const width = columnCountOf(table);
  const at = Math.max(0, Math.min(width, where === "left" ? columnIndex : columnIndex + 1));
  beginEdit(table);
  remapColumns(table, [...range(at), null, ...range(width - at).map((index) => index + at)]);
  finishEdit(table);
  return result(true, `Kolom kosong disisipkan ${where === "left" ? "di kiri" : "di kanan"} kolom ke-${columnIndex + 1}.`);
}

export function deleteColumn(table, columnIndex) {
  const width = columnCountOf(table);
  if (width <= 1) return result(false, "Tabel harus punya minimal satu kolom.");
  if (columnIndex < 0 || columnIndex >= width) return result(false, "Kolom tidak ditemukan.");
  beginEdit(table);
  remapColumns(table, range(width).filter((index) => index !== columnIndex));
  finishEdit(table);
  return result(true, `Kolom ke-${columnIndex + 1} dihapus.`);
}

/** The row becomes the (last) header row and leaves the data rows. */
export function promoteRowToHeader(table, rowIndex) {
  const count = Array.isArray(table?.rows) ? table.rows.length : 0;
  if (rowIndex < 0 || rowIndex >= count) return result(false, "Baris tidak ditemukan.");
  beginEdit(table);
  const width = normalize(table);
  const values = table.rows[rowIndex].slice();
  const boxes = Array.isArray(table.cell_source_bboxes?.[rowIndex]) ? table.cell_source_bboxes[rowIndex] : [];
  const replaceEmpty = !hasHeaderText(table);
  const existingRows = replaceEmpty ? [] : headerRowsOf(table);
  const headerRowsBefore = replaceEmpty ? 0 : Math.max(1, headerRowCountOf(table));
  while (existingRows.length < headerRowsBefore) {
    existingRows.push(existingRows.length === 0 && Array.isArray(table.headers) ? table.headers.slice() : Array(width).fill(""));
  }
  table.header_rows = [...existingRows, values];
  if (Array.isArray(table.header_cells) && table.header_cells.length && !replaceEmpty) {
    table.header_cells = [
      ...table.header_cells,
      ...values.map((text, column) => ({
        row: headerRowsBefore, column, rowspan: 1, colspan: 1, text, source_bbox: boxes[column] ?? null,
      })),
    ];
  } else {
    table.header_cells = [];
  }
  remapRows(table, range(count).filter((index) => index !== rowIndex));
  rebuildFlatHeaders(table);
  if (Array.isArray(table.header_review_flags)) table.header_review_flags = Array(width).fill(false);
  values.forEach((_value, column) => markHeaderEdited(table, table.header_rows.length - 1, column));
  table.manual_header_edits = true;
  finishEdit(table);
  return result(true, `Baris ${rowIndex + 1} dijadikan header.`);
}

/** An empty header row under the existing ones, to type labels into. */
export function addHeaderRow(table) {
  const width = normalize(table);
  if (!hasHeaderText(table) && headerRowCountOf(table) <= 1) {
    return result(false, "Baris header kosong sudah ada. Klik dua kali sel header untuk mengisinya.");
  }
  beginEdit(table);
  const count = Math.max(1, headerRowCountOf(table));
  const rows = headerRowsOf(table);
  while (rows.length < count) rows.push(rows.length === 0 ? table.headers.slice() : Array(width).fill(""));
  rows.push(Array(width).fill(""));
  table.header_rows = rows;
  table.manual_header_edits = true;
  finishEdit(table);
  return result(true, "Baris header kosong ditambahkan.");
}

/** A header row goes back to being the first data row. */
export function demoteHeaderRow(table, headerRow = 0) {
  const width = normalize(table);
  const count = Math.max(1, headerRowCountOf(table));
  const rows = headerRowsOf(table);
  while (rows.length < count) rows.push(rows.length === 0 ? table.headers.slice() : Array(width).fill(""));
  const values = (rows[headerRow] ?? table.headers).map(cellText);
  if (!values.some((value) => value.trim())) return result(false, "Baris header ini kosong.");
  beginEdit(table);
  const cells = Array.isArray(table.header_cells) ? table.header_cells : [];
  const header_cells = cells
    .filter((cell) => (Number(cell?.row) || 0) !== headerRow)
    .map((cell) => ((Number(cell.row) || 0) > headerRow ? { ...cell, row: Number(cell.row) - 1 } : cell));
  rows.splice(headerRow, 1);
  table.header_rows = rows;
  table.header_cells = header_cells;
  if (Array.isArray(table.manual_header_marks)) table.manual_header_marks.splice(headerRow, 1);
  const total = table.rows.length;
  remapRows(table, [null, ...range(total)]);
  table.rows[0] = values;
  ensureMatrix(table, "manual_cell_marks", false)[0] = Array(width).fill(true);
  if (rows.length) rebuildFlatHeaders(table);
  else { table.headers = Array(width).fill(""); table.header_detected = false; }
  table.manual_header_edits = true;
  finishEdit(table);
  return result(true, "Header dijadikan baris data pertama.");
}

const SPLIT_PATTERNS = {
  "first-space": (text) => {
    const match = text.match(/^(\S+)\s+([\s\S]+)$/);
    return match ? [match[1], match[2].trim()] : [text, ""];
  },
  "last-space": (text) => {
    const match = text.match(/^([\s\S]+?)\s+(\S+)$/);
    return match ? [match[1].trim(), match[2]] : [text, ""];
  },
  "number-letter": (text) => {
    const numberFirst = text.match(/^\s*([+-]?\d[\d.,]*)\s*([^\d\s][\s\S]*)$/);
    if (numberFirst) return [numberFirst[1], numberFirst[2].trim()];
    const letterFirst = text.match(/^\s*([\s\S]*?[^\d\s.,])\s*([+-]?\d[\d.,]*)\s*$/);
    if (letterFirst) return [letterFirst[1].trim(), letterFirst[2]];
    return [text, ""];
  },
};

export function splitCellText(text, mode = "first-space") {
  const value = cellText(text).trim();
  if (!value) return ["", ""];
  return (SPLIT_PATTERNS[mode] ?? SPLIT_PATTERNS["first-space"])(value);
}

export function previewSplit(table, columnIndex, mode) {
  normalize(table);
  return table.rows.map((row) => [row[columnIndex] ?? "", ...splitCellText(row[columnIndex], mode)]);
}

/** One column becomes two; the header label stays left unless new names are given. */
export function splitColumn(table, columnIndex, { mode = "first-space", leftName = null, rightName = null } = {}) {
  const width = columnCountOf(table);
  if (columnIndex < 0 || columnIndex >= width) return result(false, "Kolom tidak ditemukan.");
  beginEdit(table);
  normalize(table);
  const parts = table.rows.map((row) => splitCellText(row[columnIndex], mode));
  const original = table.rows.map((row) => cellText(row[columnIndex]));
  const headerCount = Math.max(1, headerRowCountOf(table));
  const singleCellRows = new Set();
  (Array.isArray(table.header_cells) ? table.header_cells : []).forEach((cell) => {
    if ((Number(cell.column) || 0) === columnIndex && Math.max(1, Number(cell.colspan) || 1) === 1) {
      singleCellRows.add(Number(cell.row) || 0);
    }
  });
  remapColumns(table, [...range(columnIndex + 1), columnIndex, ...range(width - columnIndex - 1).map((index) => index + columnIndex + 1)]);
  const right = columnIndex + 1;
  table.rows.forEach((row, rowIndex) => {
    row[columnIndex] = parts[rowIndex][0];
    row[right] = parts[rowIndex][1];
    if (parts[rowIndex][0] !== original[rowIndex] || parts[rowIndex][1]) {
      markCellEdited(table, rowIndex, columnIndex);
      markCellEdited(table, rowIndex, right);
    }
  });
  // A header cell that covered only this column keeps its label on the left;
  // the right half gets its own (empty or named) cell. Group labels spanning
  // several columns simply span the new column too.
  if (Array.isArray(table.header_cells) && table.header_cells.length) {
    table.header_cells = table.header_cells.flatMap((cell) => {
      const row = Number(cell.row) || 0;
      if ((Number(cell.column) || 0) === columnIndex && singleCellRows.has(row)) {
        return [{ ...cell, colspan: 1 }, { row, column: right, rowspan: Number(cell.rowspan) || 1, colspan: 1, text: "", source_bbox: null }];
      }
      return [cell];
    });
  }
  const bottom = headerCount - 1;
  const headerRows = headerRowsOf(table);
  if (headerRows.length) {
    headerRows.forEach((values, row) => {
      if (singleCellRows.has(row) || !table.header_cells?.length) values[right] = "";
    });
    while (headerRows.length < headerCount) headerRows.push(Array(columnCountOf(table)).fill(""));
    table.header_rows = headerRows;
  } else {
    table.headers[right] = "";
  }
  const setLabel = (column, text) => {
    if (table.header_rows?.length) table.header_rows[bottom][column] = text;
    else table.headers[column] = text;
    const cell = (table.header_cells ?? []).find((item) => (Number(item.row) || 0) === bottom
      && (Number(item.column) || 0) === column && Math.max(1, Number(item.colspan) || 1) === 1);
    if (cell) cell.text = text;
    else if (table.header_cells?.length) {
      table.header_cells.push({ row: bottom, column, rowspan: 1, colspan: 1, text, source_bbox: null });
    }
    markHeaderEdited(table, bottom, column);
  };
  if (leftName !== null && leftName !== undefined && String(leftName).trim()) setLabel(columnIndex, String(leftName).trim());
  if (rightName !== null && rightName !== undefined && String(rightName).trim()) setLabel(right, String(rightName).trim());
  if (table.header_rows?.length) refreshFlatHeaders(table, [columnIndex, right]);
  table.manual_header_edits = true;
  finishEdit(table);
  return result(true, `Kolom ke-${columnIndex + 1} dipisahkan menjadi dua kolom.`);
}

function joinText(left, right, separator = " ") {
  const a = cellText(left).trim();
  const b = cellText(right).trim();
  return a && b ? `${a}${separator}${b}` : a || b;
}

function unionBox(left, right) {
  const a = Array.isArray(left) && left.length === 4 ? left.map(Number) : null;
  const b = Array.isArray(right) && right.length === 4 ? right.map(Number) : null;
  if (!a) return b;
  if (!b) return a;
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
}

/** Join a column with the one on its right (cells and labels joined by a space). */
export function mergeColumnRight(table, columnIndex) {
  const width = columnCountOf(table);
  if (columnIndex < 0 || columnIndex >= width - 1) return result(false, "Tidak ada kolom di sebelah kanan.");
  beginEdit(table);
  normalize(table);
  const right = columnIndex + 1;
  const merged = table.rows.map((row) => joinText(row[columnIndex], row[right]));
  const boxes = Array.isArray(table.cell_source_bboxes)
    ? table.cell_source_bboxes.map((row) => (Array.isArray(row) ? unionBox(row[columnIndex], row[right]) : null))
    : null;
  const flags = Array.isArray(table.cell_review_flags)
    ? table.cell_review_flags.map((row) => (Array.isArray(row) ? Boolean(row[columnIndex] || row[right]) : false))
    : null;
  const headerRows = headerRowsOf(table);
  const mergedHeaderRows = headerRows.map((row) => (row[columnIndex] === row[right] ? row[columnIndex] : joinText(row[columnIndex], row[right])));
  const mergedHeader = joinText(table.headers[columnIndex], table.headers[right]);
  const cells = Array.isArray(table.header_cells) ? table.header_cells : [];
  const rightOnly = cells.filter((cell) => (Number(cell.column) || 0) === right && Math.max(1, Number(cell.colspan) || 1) === 1);
  cells.forEach((cell) => {
    if ((Number(cell.column) || 0) !== columnIndex || Math.max(1, Number(cell.colspan) || 1) !== 1) return;
    const partner = rightOnly.find((other) => (Number(other.row) || 0) === (Number(cell.row) || 0));
    if (partner) {
      cell.text = joinText(cell.text, partner.text);
      cell.source_bbox = unionBox(cell.source_bbox, partner.source_bbox);
    }
  });
  remapColumns(table, range(width).filter((index) => index !== right));
  table.rows.forEach((row, rowIndex) => {
    row[columnIndex] = merged[rowIndex];
    markCellEdited(table, rowIndex, columnIndex);
  });
  if (boxes) table.cell_source_bboxes.forEach((row, rowIndex) => { if (Array.isArray(row)) row[columnIndex] = boxes[rowIndex]; });
  if (flags) table.cell_review_flags.forEach((row, rowIndex) => { if (Array.isArray(row)) row[columnIndex] = flags[rowIndex]; });
  if (table.header_rows?.length) {
    table.header_rows.forEach((row, index) => { row[columnIndex] = mergedHeaderRows[index] ?? row[columnIndex]; });
    refreshFlatHeaders(table, [columnIndex]);
  } else {
    table.headers[columnIndex] = mergedHeader;
  }
  finishEdit(table);
  return result(true, `Kolom ke-${columnIndex + 1} digabung dengan kolom di kanannya.`);
}

function moveWithinRow(table, rowIndex, order) {
  // order: new column → old column (or null) for this row only.
  const move = (values, fallback) => order.map((source) => (source === null ? clone(fallback) : values[source] ?? clone(fallback)));
  table.rows[rowIndex] = move(table.rows[rowIndex], "");
  MATRIX_FIELDS.forEach(([field, fallback]) => {
    if (Array.isArray(table[field]?.[rowIndex])) table[field][rowIndex] = move(table[field][rowIndex], fallback);
  });
  if (table.signature_cell_text && typeof table.signature_cell_text === "object") {
    const next = {};
    Object.entries(table.signature_cell_text).forEach(([key, value]) => {
      const [row, column] = key.split(":").map(Number);
      if (row !== rowIndex) { next[key] = value; return; }
      const target = order.indexOf(column);
      if (target >= 0) next[`${row}:${target}`] = value;
    });
    table.signature_cell_text = next;
  }
}

/** Move the cells of one row, from a column onward, one place right or left. */
export function shiftCells(table, rowIndex, columnIndex, direction = "right") {
  const count = Array.isArray(table?.rows) ? table.rows.length : 0;
  if (rowIndex < 0 || rowIndex >= count) return result(false, "Baris tidak ditemukan.");
  normalize(table);
  let width = columnCountOf(table);
  if (direction === "left") {
    if (columnIndex < 1) return result(false, "Sel sudah di kolom pertama.");
    if (cellText(table.rows[rowIndex][columnIndex - 1]).trim()) {
      return result(false, "Sel di sebelah kiri masih berisi. Kosongkan atau gabungkan dulu.");
    }
    beginEdit(table);
    const order = range(width).map((column) => (column < columnIndex - 1 ? column : column + 1 < width ? column + 1 : null));
    moveWithinRow(table, rowIndex, order);
    for (let column = columnIndex - 1; column < width; column += 1) markCellEdited(table, rowIndex, column);
    finishEdit(table);
    return result(true, `Isi baris ${rowIndex + 1} digeser ke kiri.`);
  }
  beginEdit(table);
  if (cellText(table.rows[rowIndex][width - 1]).trim()) {
    // The last cell is filled: add an empty column so nothing falls off.
    remapColumns(table, [...range(width), null]);
    width += 1;
  }
  const order = range(width).map((column) => (column < columnIndex ? column : column === columnIndex ? null : column - 1));
  moveWithinRow(table, rowIndex, order);
  for (let column = columnIndex; column < width; column += 1) markCellEdited(table, rowIndex, column);
  finishEdit(table);
  return result(true, `Isi baris ${rowIndex + 1} digeser ke kanan.`);
}

export function rowHasLineBreaks(table, rowIndex) {
  return rowArray(table?.rows?.[rowIndex]).some((value) => /\n/.test(cellText(value).trim()));
}

/** A row whose cells hold several text lines becomes one row per line. */
export function splitRow(table, rowIndex) {
  const count = Array.isArray(table?.rows) ? table.rows.length : 0;
  if (rowIndex < 0 || rowIndex >= count) return result(false, "Baris tidak ditemukan.");
  if (!rowHasLineBreaks(table, rowIndex)) return result(false, "Sel di baris ini tidak berisi lebih dari satu baris teks.");
  beginEdit(table);
  const width = normalize(table);
  const lines = table.rows[rowIndex].map((value) => cellText(value).trim().split(/\n+/).map((line) => line.trim()));
  const pieces = Math.max(...lines.map((parts) => parts.length));
  remapRows(table, [...range(rowIndex + 1), ...Array(pieces - 1).fill(rowIndex), ...range(count - rowIndex - 1).map((index) => index + rowIndex + 1)]);
  for (let piece = 0; piece < pieces; piece += 1) {
    const target = rowIndex + piece;
    table.rows[target] = range(width).map((column) => lines[column][piece] ?? "");
    for (let column = 0; column < width; column += 1) markCellEdited(table, target, column);
  }
  finishEdit(table);
  return result(true, `Baris ${rowIndex + 1} dipisahkan menjadi ${pieces} baris.`);
}

/** Join a row into the row above it (text joined on a new line). */
export function mergeRowUp(table, rowIndex) {
  const count = Array.isArray(table?.rows) ? table.rows.length : 0;
  if (rowIndex < 1 || rowIndex >= count) return result(false, "Tidak ada baris di atasnya.");
  beginEdit(table);
  const width = normalize(table);
  const above = rowIndex - 1;
  const merged = range(width).map((column) => joinText(table.rows[above][column], table.rows[rowIndex][column], "\n"));
  const rowBox = Array.isArray(table.row_source_bboxes)
    ? unionBox(table.row_source_bboxes[above], table.row_source_bboxes[rowIndex]) : null;
  const boxes = Array.isArray(table.cell_source_bboxes)
    ? range(width).map((column) => unionBox(table.cell_source_bboxes[above]?.[column], table.cell_source_bboxes[rowIndex]?.[column]))
    : null;
  const review = Array.isArray(table.rows_need_review)
    ? Boolean(table.rows_need_review[above] || table.rows_need_review[rowIndex]) : null;
  remapRows(table, range(count).filter((index) => index !== rowIndex));
  table.rows[above] = merged;
  if (rowBox && Array.isArray(table.row_source_bboxes)) table.row_source_bboxes[above] = rowBox;
  if (boxes && Array.isArray(table.cell_source_bboxes?.[above])) table.cell_source_bboxes[above] = boxes;
  if (review !== null) table.rows_need_review[above] = review;
  for (let column = 0; column < width; column += 1) markCellEdited(table, above, column);
  finishEdit(table);
  return result(true, `Baris ${rowIndex + 1} digabung ke baris ${rowIndex}.`);
}

/** Which menu entries make sense for the cell that was right-clicked. */
export function availableActions(table, { kind = "cell", rowIndex = 0, columnIndex = 0, headerRow = 0 } = {}) {
  const width = columnCountOf(table);
  const rows = Array.isArray(table?.rows) ? table.rows : [];
  const row = rowArray(rows[rowIndex]);
  const isCell = kind === "cell";
  const headerValues = headerRowsOf(table)[headerRow] ?? table?.headers ?? [];
  return {
    insertRowAbove: isCell,
    insertRowBelow: true,
    deleteRow: isCell,
    splitRow: isCell && rowHasLineBreaks(table, rowIndex),
    mergeRowUp: isCell && rowIndex > 0,
    insertColumnLeft: true,
    insertColumnRight: true,
    deleteColumn: width > 1,
    promoteRow: isCell,
    addHeaderRow: hasHeaderText(table) || headerRowCountOf(table) > 1,
    demoteHeader: !isCell && headerValues.some((value) => cellText(value).trim()),
    splitColumn: rows.some((values) => /\S\s+\S|\d[^\d\s.,]|[^\d\s.,]\d/.test(cellText(rowArray(values)[columnIndex]).trim())),
    mergeColumnRight: columnIndex < width - 1,
    shiftRight: isCell,
    shiftLeft: isCell && columnIndex > 0 && !cellText(row[columnIndex - 1]).trim(),
  };
}
