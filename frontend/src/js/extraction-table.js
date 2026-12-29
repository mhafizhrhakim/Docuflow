
/**
 * Dynamic, page-scoped extraction rendering for DocuFlow.
 * Column labels are always read from the extracted PDF data; this module never
 * creates invoice-specific headers.
 */

import {
  markCellEdited,
  markHeaderEdited,
  recordEdit,
  redoTableEdit,
  rememberOriginal,
  revertTable,
  snapshotTable,
  undoTableEdit,
} from "./table-edit.js";
import { attachTableEditing, noteEditedTable, showTableToast, tableEditChrome } from "./table-edit-menu.js";

function setText(element, value) {
  if (element) element.textContent = value ?? "";
}

function statusMessage(status) {
  switch (status) {
    case "awaiting_ocr":
      return {
        title: "OCR diperlukan",
        message: "Halaman ini memerlukan OCR sebelum tabel dapat diperiksa.",
        className: "status-pending",
      };
    case "ocr_pending":
      return {
        title: "OCR sedang berjalan",
        message: "Halaman scan sedang dibaca dengan OCR. Hasil tabel akan muncul otomatis.",
        className: "status-pending",
      };
    case "ocr_failed":
      return {
        title: "OCR gagal",
        message: "Halaman scan tidak dapat dibaca. Lihat pesan error di bawah panel scan.",
        className: "status-error",
      };
    case "blank_page":
      return {
        title: "Halaman kosong",
        message: "Halaman ini tidak berisi tulisan (misalnya sisi belakang kertas yang ikut ter-scan).",
        className: "status-neutral",
      };
    case "rotated_page":
      return {
        title: "Halaman terputar",
        message: "Halaman scan ini dalam posisi tidur (terputar 90°). Putar halamannya di PDF, simpan, lalu upload lagi.",
        className: "status-error",
      };
    case "no_table_detected":
      return {
        title: "Tidak ada tabel terdeteksi",
        message: "Tidak ada tabel terdeteksi pada halaman ini.",
        className: "status-neutral",
      };
    case "detection_error":
      return {
        title: "Ekstraksi gagal",
        message: "Tabel tidak dapat diperiksa karena proses deteksi mengalami kendala.",
        className: "status-error",
      };
    default:
      return {
        title: "Menunggu ekstraksi",
        message: "Ekstraksi belum dijalankan untuk halaman ini.",
        className: "status-pending",
      };
  }
}

function reviewReasonLabel(reason) {
  const labels = {
    row_alignment_uncertain: "Posisi teks baris menyimpang dari lane kolom yang diharapkan.",
    identifier_not_read: "Nomor item baris ini tidak terbaca OCR; isi dari PDF sumber.",
    header_not_detected: "Header tidak dikenali; periksa susunan kolom terhadap PDF sumber.",
    low_ocr_confidence: "Teks OCR pada baris ini memiliki confidence rendah.",
    ocr_text_not_assigned_to_cell: "Teks OCR ada di area sel yang hasilnya kosong.",
    ocr_numeric_confusable_normalized: "Angka dinormalisasi dari karakter OCR yang ambigu; cocokkan dengan PDF sumber.",
    empty_cell: "Ada sel kosong yang perlu dibandingkan dengan sumber PDF.",
    column_count_mismatch: "Jumlah sel baris berbeda dari jumlah kolom tabel.",
    duplicate_identifier: "Nomor item terdeteksi berulang.",
    possible_sequence_gap: "Ada kemungkinan jeda nomor item; ini bukan bukti baris sumber hilang.",
    headerless_repeated_numeric_lanes: "Header tidak dikenali; kolom disusun dari pola posisi teks.",
    visual_annotation_overlap: "Ada area berwarna (cap, logo, atau anotasi) di atas sel ini; cocokkan dengan PDF sumber.",
    line_arithmetic_mismatch: "Qty × harga tidak sama dengan jumlah di baris ini; cocokkan angkanya dengan PDF sumber.",
    cell_differs_from_column_pattern: "Isi sel berbeda pola dari kolomnya; mungkin ada teks dari kolom sebelah.",
    row_number_cell_has_two_items: "Dua nomor barang dalam satu baris; mungkin ada baris yang tidak terbaca.",
    text_crosses_column_rule: "Ada cap, coretan, atau tulisan tangan yang melewati garis kolom di baris ini.",
    repeated_code_differs: "Kode yang tertulis dua kali berbeda satu angka; salah satunya mungkin salah baca.",
    row_recovered_from_merged_number: "Baris ini sempat tergabung ke baris di atasnya (kemungkinan tertutup cap); dipisah lagi dan dibaca ulang dari gambar.",
    row_number_split_from_code: "Nomor baris dan kode terbaca menempel jadi satu; sudah dipisah ke kolomnya masing-masing.",
    number_separator_corrected: "Titik/koma pada angka ini terbaca salah dan sudah ditulis ulang sesuai format kolomnya.",
    row_fragment_merged: "Baris ini sempat terbelah (dicoret atau ada catatan tangan) dan sudah digabung kembali.",
    line_number_stray_text_removed: "Teks di luar urutan nomor (kemungkinan cap) disisihkan dari sel nomor.",
  };
  return labels[reason] ?? "Baris ini perlu dibandingkan dengan halaman sumber PDF.";
}

function createStateElement(status) {
  const state = statusMessage(status);
  const wrapper = document.createElement("div");
  wrapper.className = `extraction-empty-state ${state.className}`;
  const heading = document.createElement("strong");
  heading.textContent = state.title;
  const message = document.createElement("p");
  message.textContent = state.message;
  wrapper.append(heading, message);
  return wrapper;
}

function renderState(container, status) {
  if (!container) return;
  container.replaceChildren(createStateElement(status));
}

function renderLegacyEmptyRow(tbody, message, columnCount = 1) {
  if (!tbody) return;
  const row = document.createElement("tr");
  row.className = "empty-row";
  const cell = document.createElement("td");
  cell.colSpan = Math.max(1, Number(columnCount) || 1);
  cell.textContent = message;
  row.append(cell);
  tbody.replaceChildren(row);
}

export function showExtractionPending({
  container,
  tbody,
  subtitle,
  footer,
  pageNumber,
  sourceName,
  columnCount = 7,
  context = "halaman",
}) {
  if (container) renderState(container, "not_processed");
  renderLegacyEmptyRow(tbody, `Ekstraksi belum dijalankan untuk ${context} ${pageNumber ?? "ini"}.`, columnCount);
  setText(subtitle, pageNumber ? `Halaman ${pageNumber} · belum dianalisis` : "Belum dianalisis");
  setText(
    footer,
    sourceName
      ? `Sumber: ${sourceName} · halaman ${pageNumber ?? "-"}. Data tetap terhubung ke halaman asal.`
      : `Sumber halaman ${pageNumber ?? "-"}. Data belum tersedia karena ekstraksi belum dijalankan.`,
  );
}

export function showNoTableFound({
  container,
  tbody,
  subtitle,
  footer,
  pageNumber,
  sourceName,
  columnCount = 7,
}) {
  if (container) renderState(container, "no_table_detected");
  renderLegacyEmptyRow(tbody, "Tidak ada tabel terdeteksi pada halaman ini.", columnCount);
  setText(subtitle, pageNumber ? `Halaman ${pageNumber} · analisis selesai` : "Analisis selesai");
  setText(
    footer,
    sourceName
      ? `Sumber: ${sourceName} · halaman ${pageNumber ?? "-"}. Tidak ada tabel yang terdeteksi pada hasil analisis.`
      : `Halaman ${pageNumber ?? "-"} telah dianalisis dan tidak memiliki tabel terdeteksi.`,
  );
}

export function renderExtractionRows({ tbody, rows, columns, columnCount = 7 }) {
  if (!tbody) return;
  if (!Array.isArray(rows) || rows.length === 0) {
    renderLegacyEmptyRow(tbody, "Tidak ada baris hasil ekstraksi.", columnCount);
    return;
  }

  const fragment = document.createDocumentFragment();
  rows.forEach((item, index) => {
    const row = document.createElement("tr");
    const values = Array.isArray(item)
      ? item
      : Array.isArray(columns)
        ? columns.map((column) => item?.[column] ?? "")
        : Object.values(item ?? {});
    values.forEach((value) => {
      const cell = document.createElement("td");
      cell.textContent = String(value ?? "");
      if (isNumericValue(cell.textContent)) cell.classList.add("is-numeric");
      row.append(cell);
    });
    fragment.append(row);
  });
  tbody.replaceChildren(fragment);
}

function isNumericValue(value) {
  const text = String(value ?? "").trim();
  if (!text) return false;
  return /^(?:[-–—]|\(?-?[$€£₹]?\s*\d[\d,.]*(?:\s*%)?\)?)$/.test(text);
}

// Times ("18:59", "19.28") and dates ("15/12/2026") line up like numbers.
const TIME_OR_DATE = /^(?:\d{1,2}[:.]\d{2}(?:[:.]\d{2})?|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})$/;

function isNumberLike(value) {
  const text = String(value ?? "").trim();
  return isNumericValue(text) || TIME_OR_DATE.test(text);
}

/**
 * v2.35: alignment is decided per column, not per cell, so a column reads as
 * one straight edge. A column is right-aligned when most of its filled cells
 * are numbers, times or dates; everything else is left-aligned.
 */
export function numericColumnIndexes(rows, columnCount) {
  const numeric = new Set();
  for (let column = 0; column < columnCount; column += 1) {
    const values = (Array.isArray(rows) ? rows : [])
      .map((row) => String((Array.isArray(row) ? row[column] : "") ?? "").trim())
      .filter((value) => value && value !== "-" && value !== "–" && value !== "—");
    if (!values.length) continue;
    const share = values.filter(isNumberLike).length / values.length;
    if (share >= 0.6) numeric.add(column);
  }
  return numeric;
}

function makeCell(value, tagName = "td") {
  const cell = document.createElement(tagName);
  const text = String(value ?? "");
  cell.textContent = text;
  if (isNumericValue(text) || (tagName === "th" && /\b(?:qty|quantity|rate|price|amount|amt|total|number|s\.?no|line no)\b/i.test(text))) {
    cell.classList.add("is-numeric");
  }
  if (text.length >= 28 && /\s/.test(text)) cell.classList.add("cell-long-text");
  return cell;
}

/**
 * v2.36: underline the words a suggestion would replace. `text` is the cell as
 * displayed; a suggestion's position counts from the start of the source cell,
 * which the displayed text always begins with.
 */
function markSuggestions(cell, text, marks) {
  if (!Array.isArray(marks) || !marks.length) return;
  const parts = [];
  let cursor = 0;
  marks.forEach((mark) => {
    if (mark.start < cursor || text.slice(mark.start, mark.end) !== mark.original) return;
    if (mark.start > cursor) parts.push(textSpan(text.slice(cursor, mark.start)));
    const span = document.createElement("span");
    // A lone "." is too small to see underlined; it gets a tint as well.
    span.className = /^[\p{L}\p{M}]+$/u.test(mark.original) ? "suggestion-mark" : "suggestion-mark is-punctuation";
    span.textContent = mark.original;
    span.tabIndex = 0;
    span.setAttribute("role", "button");
    span.setAttribute("aria-label", `Saran: ganti ${mark.original} dengan ${mark.suggestion}`);
    span.title = `Saran: ${mark.original} → ${mark.suggestion}. Klik untuk memilih.`;
    span.__suggestion = mark;
    parts.push(span);
    cursor = mark.end;
  });
  if (!parts.length) return;
  if (cursor < text.length) parts.push(textSpan(text.slice(cursor)));
  cell.replaceChildren(...parts);
}

function textSpan(text) {
  const span = document.createElement("span");
  span.textContent = text;
  return span;
}

function attachSuggestionMarks(tbody, suggestions) {
  if (typeof tbody.addEventListener !== "function") return;
  const markOf = (event) => (typeof event.target?.closest === "function" ? event.target.closest(".suggestion-mark") : null);
  tbody.addEventListener("click", (event) => {
    const mark = markOf(event);
    if (mark && !mark.closest("[contenteditable='true']")) suggestions.open(mark);
  });
  tbody.addEventListener("keydown", (event) => {
    const mark = markOf(event);
    if (!mark || (event.key !== "Enter" && event.key !== " ")) return;
    event.preventDefault();
    suggestions.open(mark);
  });
  // Double-click edits the cell; the suggestion box gets out of the way.
  tbody.addEventListener("dblclick", () => suggestions.close?.());
}

/** Update a normal extracted table cell in the data model used by copy/export. */
export function updateExtractedTableCell(tableData, rowIndex, columnIndex, value) {
  if (!tableData || !Array.isArray(tableData.rows)) return false;
  if (!Number.isInteger(rowIndex) || rowIndex < 0 || rowIndex >= tableData.rows.length) return false;
  if (!Number.isInteger(columnIndex) || columnIndex < 0) return false;

  const row = tableData.rows[rowIndex];
  const text = String(value ?? "");
  if (Array.isArray(row)) {
    while (row.length <= columnIndex) row.push("");
    row[columnIndex] = text;
    return true;
  }
  if (row && typeof row === "object") {
    const key = Object.keys(row)[columnIndex];
    if (key === undefined) return false;
    row[key] = text;
    return true;
  }
  return false;
}

/**
 * Apply one explicitly approved OCR token suggestion to the canonical table.
 * The original raw_text is never overwritten. A stale or manually edited cell
 * is rejected rather than risking an offset-based change to the wrong text.
 */
export function applyOcrCorrectionSuggestion(tableData, cellResult, suggestion) {
  const rowIndex = Number(cellResult?.row_index);
  const columnIndex = Number(cellResult?.column_index);
  if (!Number.isInteger(rowIndex) || !Number.isInteger(columnIndex)) {
    return { applied: false, reason: "invalid_cell" };
  }
  const rows = tableData?.rows;
  if (!Array.isArray(rows) || rowIndex < 0 || rowIndex >= rows.length) {
    return { applied: false, reason: "missing_row" };
  }
  const row = rows[rowIndex];
  const currentValue = Array.isArray(row)
    ? row[columnIndex]
    : row && typeof row === "object" ? Object.values(row)[columnIndex] : undefined;
  const rawValue = String(cellResult?.raw_value ?? "");
  if (typeof currentValue !== "string" || currentValue !== rawValue) {
    return { applied: false, reason: "cell_changed_since_ocr" };
  }
  const start = Number(suggestion?.start);
  const end = Number(suggestion?.end);
  const original = String(suggestion?.original ?? "");
  const proposed = String(suggestion?.suggestion ?? "");
  if (
    !Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start
    || end > rawValue.length || rawValue.slice(start, end) !== original
    || !proposed || proposed === original
  ) {
    return { applied: false, reason: "invalid_suggestion" };
  }

  const correctedValue = `${rawValue.slice(0, start)}${proposed}${rawValue.slice(end)}`;
  rememberOriginal(tableData);
  if (!updateExtractedTableCell(tableData, rowIndex, columnIndex, correctedValue)) {
    return { applied: false, reason: "cell_update_failed" };
  }

  // Keep source evidence immutable. The approved lexical change is an overlay
  // with enough provenance to audit or re-render the effective table value.
  tableData.manual_edits = true;
  tableData.manual_ocr_corrections = [
    ...(Array.isArray(tableData.manual_ocr_corrections) ? tableData.manual_ocr_corrections : []),
    {
      row_index: rowIndex,
      column_index: columnIndex,
      original,
      suggestion: proposed,
      start,
      end,
      source_value: rawValue,
      effective_value: correctedValue,
      approved: true,
      ...(suggestion?.basis ? { basis: String(suggestion.basis) } : {}),
    },
  ];
  return { applied: true, value: correctedValue };
}

/**
 * Update a source-derived header cell in the canonical data used by rendering
 * and export. For grouped headers, the edited label is propagated across the
 * cell's source colspan and the flattened compatibility headers are rebuilt
 * from header_rows.
 */
export function updateExtractedTableHeaderCell(
  tableData,
  { rowIndex = 0, columnIndex, colspan = 1, headerCell = null } = {},
  value,
) {
  if (!tableData || typeof tableData !== "object") return false;
  const row = Number(headerCell?.row ?? rowIndex ?? 0);
  const column = Number(headerCell?.column ?? columnIndex);
  const span = Math.max(1, Number(headerCell?.colspan ?? colspan) || 1);
  if (!Number.isInteger(row) || row < 0 || !Number.isInteger(column) || column < 0) return false;

  const text = String(value ?? "");
  const width = Math.max(
    1,
    Number(tableData.column_count) || 0,
    Array.isArray(tableData.headers) ? tableData.headers.length : 0,
    Array.isArray(tableData.rows) ? Math.max(0, ...tableData.rows.map((item) => (
      Array.isArray(item) ? item.length : Object.keys(item ?? {}).length
    ))) : 0,
    column + span,
  );
  const headers = Array.isArray(tableData.headers) ? tableData.headers : (tableData.headers = []);
  const headerRows = Array.isArray(tableData.header_rows)
    ? tableData.header_rows
    : (tableData.header_rows = []);
  const canonicalWidth = Math.max(width, ...headerRows.map((values) => (
    Array.isArray(values) ? values.length : 0
  )));

  // Keep an editable representation even when OCR did not detect any header.
  if (headerRows.length === 0) headerRows.push(headers.slice());
  while (headerRows.length <= row) headerRows.push([]);
  for (const values of headerRows) {
    if (!Array.isArray(values)) continue;
    while (values.length < canonicalWidth) values.push("");
  }
  if (!Array.isArray(headerRows[row])) headerRows[row] = Array(canonicalWidth).fill("");

  for (let targetColumn = column; targetColumn < column + span; targetColumn += 1) {
    headerRows[row][targetColumn] = text;
  }

  if (headerCell && typeof headerCell === "object") {
    headerCell.text = text;
  }

  // Rebuild the flattened labels from the canonical header rows. This keeps
  // Copy/CSV/XLSX consistent for multi-level parent/child headers.
  for (let targetColumn = 0; targetColumn < canonicalWidth; targetColumn += 1) {
    const parts = headerRows
      .map((values) => String(Array.isArray(values) ? values[targetColumn] ?? "" : "").trim())
      .filter(Boolean);
    headers[targetColumn] = parts.join(" / ");
  }
  headers.length = canonicalWidth;

  if (Array.isArray(tableData.header_cells) && headerCell) {
    const matching = tableData.header_cells.find((item) => item === headerCell);
    if (matching) matching.text = text;
  }
  const flags = tableData.header_review_flags;
  if (Array.isArray(flags)) {
    while (flags.length < canonicalWidth) flags.push(false);
    for (let targetColumn = column; targetColumn < column + span; targetColumn += 1) {
      flags[targetColumn] = false;
    }
  }
  tableData.header_detected = headers.some((item) => String(item ?? "").trim());
  tableData.manual_header_edits = true;
  tableData.manual_edits = true;
  return true;
}

/** Update a document-form cell while retaining its source column placement. */
export function updateExtractedFormCell(tableData, rowIndex, columnIndex, value) {
  if (!tableData || !Array.isArray(tableData.form_rows)) return false;
  if (!Number.isInteger(rowIndex) || rowIndex < 0 || rowIndex >= tableData.form_rows.length) return false;
  if (!Number.isInteger(columnIndex) || columnIndex < 0) return false;

  let formRow = tableData.form_rows[rowIndex];
  if (!Array.isArray(formRow)) {
    formRow = [];
    tableData.form_rows[rowIndex] = formRow;
  }
  const text = String(value ?? "");
  const existing = formRow.find((item) => Number(item?.column) === columnIndex);
  if (existing) {
    existing.text = text;
  } else {
    formRow.push({ column: columnIndex, text, rowspan: 1, colspan: 1 });
  }
  return true;
}

/**
 * Tell listeners (the browser history store) that a table held in memory was
 * edited: a cell, a header, an accepted OCR suggestion or a table name.
 */
export function notifyTableEdited() {
  const target = globalThis.document;
  if (typeof target?.dispatchEvent !== "function" || typeof globalThis.CustomEvent !== "function") return;
  target.dispatchEvent(new CustomEvent("docuflow:table-edited"));
}

function readEditableCellText(cell) {
  if (typeof cell.innerText === "string") return cell.innerText.replace(/\r\n?/g, "\n");
  return String(cell.textContent ?? "");
}

function registerEditableCell(cell, updateValue, hooks = {}) {
  let editing = false;
  let originalValue = String(cell.textContent ?? "");

  const setEditing = (enabled) => {
    editing = enabled;
    cell.setAttribute("contenteditable", enabled ? "true" : "false");
    cell.setAttribute("aria-readonly", enabled ? "false" : "true");
    cell.classList.toggle("cell-editing", enabled);
    cell.title = enabled
      ? "Edit sel ini. Tekan Enter untuk selesai atau Escape untuk membatalkan."
      : "Double-click untuk mengedit sel ini.";
  };

  const commit = () => {
    if (!editing) return;
    const value = readEditableCellText(cell);
    setEditing(false);
    cell.textContent = value;
    updateValue(value);
    if (value !== originalValue) hooks.onCommit?.(cell);
    notifyTableEdited();
  };

  const cancel = () => {
    if (!editing) return;
    setEditing(false);
    cell.textContent = originalValue;
    updateValue(originalValue);
  };

  cell.setAttribute("contenteditable", "false");
  cell.setAttribute("spellcheck", "false");
  cell.setAttribute("aria-readonly", "true");
  cell.classList.add("table-cell-editable");
  cell.title = "Double-click untuk mengedit sel ini.";

  cell.addEventListener("dblclick", (event) => {
    event?.preventDefault?.();
    if (editing) return;
    originalValue = readEditableCellText(cell);
    hooks.onBegin?.();
    setEditing(true);
    cell.focus?.();
    const selection = globalThis.getSelection?.();
    const range = globalThis.document?.createRange?.();
    if (selection && range) {
      range.selectNodeContents(cell);
      selection.removeAllRanges();
      selection.addRange(range);
    }
  });
  cell.addEventListener("input", () => {
    if (editing) updateValue(readEditableCellText(cell));
  });
  cell.addEventListener("keydown", (event) => {
    if (!editing) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault?.();
      commit();
      cell.blur?.();
    } else if (event.key === "Escape") {
      event.preventDefault?.();
      cancel();
      cell.blur?.();
    }
  });
  cell.addEventListener("blur", commit);
}

export function filterTableRows(rows, query = "") {
  const sourceRows = Array.isArray(rows) ? rows : [];
  const normalizedQuery = String(query ?? "").trim().toLocaleLowerCase();
  if (!normalizedQuery) return sourceRows.map((row, index) => ({ row, index }));
  return sourceRows
    .map((row, index) => ({ row, index }))
    .filter(({ row }) => (Array.isArray(row) ? row : Object.values(row ?? {}))
      .some((value) => String(value ?? "").toLocaleLowerCase().includes(normalizedQuery)));
}

/** [x0, y0, x1, y1] (PDF points, top-left origin) or null. */
function sourceBoxArray(value) {
  let parts = null;
  if (Array.isArray(value) && value.length >= 4) parts = value.slice(0, 4).map(Number);
  else if (typeof value === "string") {
    const matches = value.match(/-?\d+(?:\.\d+)?/g) || [];
    if (matches.length >= 4) parts = matches.slice(0, 4).map(Number);
  }
  if (!parts || !parts.every(Number.isFinite) || parts[2] <= parts[0] || parts[3] <= parts[1]) return null;
  return parts;
}

/** Whether a table has any row or cell with a place on the page. */
export function hasPlace(tableData) {
  const boxes = [tableData?.row_source_bboxes, ...(Array.isArray(tableData?.cell_source_bboxes) ? tableData.cell_source_bboxes : [])];
  return boxes.some((list) => Array.isArray(list) && list.some((box) => sourceBoxArray(box)));
}

/** Where a table cell came from: the cell's own box, else its row's box. */
export function sourceBoxForCell(tableData, rowIndex, columnIndex) {
  const cellRows = Array.isArray(tableData?.cell_source_bboxes) ? tableData.cell_source_bboxes : [];
  const cellBox = Number.isInteger(columnIndex) && Array.isArray(cellRows[rowIndex])
    ? sourceBoxArray(cellRows[rowIndex][columnIndex])
    : null;
  if (cellBox) return cellBox;
  const rowBoxes = Array.isArray(tableData?.row_source_bboxes) ? tableData.row_source_bboxes : [];
  return sourceBoxArray(rowBoxes[rowIndex]);
}

/**
 * v2.34: a single click on a data row shows where it came from in the PDF
 * preview (the zoom stays as it is). Double-click still edits the cell.
 * Saran → Lihat asks the same through a docuflow:locate event (v2.36).
 */
function attachSourceLocator(tbody, tableData, pageNumber, onLocateSource) {
  if (typeof onLocateSource !== "function" || typeof tbody.addEventListener !== "function") return;
  const locate = (event) => {
    const target = event.target;
    if (!target || typeof target.closest !== "function") return;
    if (event.type === "click" && target.closest("input, button, a, [contenteditable='true']")) return;
    const row = target.closest("tr[data-row-index]");
    if (!row) return;
    const rowIndex = Number(row.dataset.rowIndex);
    const cell = target.closest("td[data-column-index]");
    const columnIndex = cell ? Number(cell.dataset.columnIndex) : null;
    const bbox = sourceBoxForCell(tableData, rowIndex, columnIndex);
    if (!bbox) return;
    tbody.querySelectorAll?.(".is-source-row").forEach((item) => item.classList.remove("is-source-row"));
    row.classList.add("is-source-row");
    void onLocateSource({ pageNumber: Number(pageNumber) || Number(tableData.source_page), bbox });
  };
  tbody.addEventListener("click", locate);
  tbody.addEventListener("docuflow:locate", locate);
}

function notifySelectionChange(element) {
  if (typeof element?.dispatchEvent !== "function" || typeof CustomEvent !== "function") return;
  element.dispatchEvent(new CustomEvent("docuflow:selection", { bubbles: true }));
}

function tableColumnCount(tableData) {
  const headers = Array.isArray(tableData?.headers) ? tableData.headers : [];
  const sourceRows = Array.isArray(tableData?.rows) ? tableData.rows : [];
  return Math.max(
    Number(tableData?.column_count) || 0,
    headers.length,
    ...sourceRows.map((row) => (Array.isArray(row) ? row.length : 0)),
    1,
  );
}

/**
 * The rows ticked on one page, table by table, in the order the panel shows
 * them (v2.34 "Salin > Baris terpilih" and "Ekspor > Excel baris terpilih").
 */
export function collectSelectedTables({ tables = [], pageNumber, selectionState }) {
  if (!(selectionState instanceof Map)) return [];
  const sourceTables = (Array.isArray(tables) ? tables : []).filter(isSourceDataTable).sort(compareSourcePosition);
  const picked = [];
  sourceTables.forEach((table, index) => {
    const selected = selectionState.get(`${Number(pageNumber) || 0}:${table.table_index ?? index + 1}`);
    if (!(selected instanceof Set) || selected.size === 0) return;
    const rows = selectedTableRows(getTableDisplayRows(table, tableColumnCount(table)), selected);
    if (rows.length) picked.push({ ...table, rows, row_count: rows.length });
  });
  return picked;
}

export function countSelectedRows(args) {
  return collectSelectedTables(args).reduce((sum, table) => sum + table.rows.length, 0);
}

export function selectedTableRows(rows, selectedIndices) {
  const sourceRows = Array.isArray(rows) ? rows : [];
  const selected = selectedIndices instanceof Set ? selectedIndices : new Set();
  return sourceRows.filter((_row, index) => selected.has(index));
}

function medianNumber(values) {
  const clean = values.map(Number).filter(Number.isFinite).sort((a, b) => a - b);
  if (!clean.length) return null;
  const middle = Math.floor(clean.length / 2);
  return clean.length % 2 ? clean[middle] : (clean[middle - 1] + clean[middle]) / 2;
}

/** A heading printed from the table's left edge reads across the table. */
export function startsInFirstColumn(tableData, sourceBbox) {
  const box = parseSourceBox(sourceBbox);
  const table = parseSourceBox(tableData?.source_bbox);
  if (!box || !table || table.width <= 0) return false;
  const firstColumnRight = (() => {
    const rows = Array.isArray(tableData?.cell_source_bboxes) ? tableData.cell_source_bboxes : [];
    const edges = rows.map((row) => (Array.isArray(row) ? parseSourceBox(row[0]) : null)).filter(Boolean).map((cell) => cell.x1);
    return edges.length ? medianNumber(edges) : table.x0 + table.width * 0.08;
  })();
  return box.x0 < firstColumnRight && box.x1 > firstColumnRight;
}

export function spansMostOfTable(tableData, sourceBbox) {
  const box = parseSourceBox(sourceBbox);
  const table = parseSourceBox(tableData?.source_bbox);
  if (!box || !table || table.width <= 0) return false;
  return box.width / table.width >= 0.6;
}

function inferContextColumnIndex(tableData, context, columnCount) {
  const explicit = Number(context?.column_index);
  if (Number.isInteger(explicit) && explicit >= 0 && explicit < columnCount) return explicit;

  const contextBox = parseSourceBox(context?.source_bbox);
  const cellRows = Array.isArray(tableData?.cell_source_bboxes) ? tableData.cell_source_bboxes : [];
  if (contextBox && cellRows.length) {
    let best = null;
    for (let column = 0; column < columnCount; column += 1) {
      const boxes = cellRows
        .map((row) => Array.isArray(row) ? parseSourceBox(row[column]) : null)
        .filter(Boolean);
      if (!boxes.length) continue;
      const x0 = medianNumber(boxes.map((box) => box.x0));
      const x1 = medianNumber(boxes.map((box) => box.x1));
      if (!Number.isFinite(x0) || !Number.isFinite(x1) || x1 <= x0) continue;
      const overlap = Math.max(0, Math.min(contextBox.x1, x1) - Math.max(contextBox.x0, x0));
      const overlapRatio = overlap / Math.max(1, Math.min(contextBox.width, x1 - x0));
      const tolerance = Math.max(7, Math.min(contextBox.width, x1 - x0) * 0.30);
      const startAlignment = Math.max(0, 1 - Math.abs(contextBox.x0 - x0) / tolerance);
      const score = startAlignment * 0.70 + overlapRatio * 0.30;
      if (!best || score > best.score) best = { score, column };
    }
    if (best && best.score >= 0.20) return best.column;
  }

  const headers = Array.isArray(tableData?.headers) ? tableData.headers : [];
  const semanticColumn = headers.findIndex((header) =>
    /description|desc\.?|name of part|item description|particulars|details/i.test(String(header ?? ""))
  );
  if (semanticColumn >= 0 && semanticColumn < columnCount) return semanticColumn;

  // Headerless OCR tables still have useful content and geometry. Choose the
  // most text-rich observed column instead of defaulting to column zero.
  const rows = Array.isArray(tableData?.rows) ? tableData.rows : [];
  let best = null;
  for (let column = 0; column < columnCount; column += 1) {
    const values = rows.map((row) => String(Array.isArray(row) ? row[column] ?? "" : "").trim()).filter(Boolean);
    const textual = values.filter((value) => /[A-Za-zÀ-ž]/.test(value));
    if (!textual.length) continue;
    const alphaLength = textual.reduce((sum, value) => sum + (value.match(/[A-Za-zÀ-ž]/g) ?? []).length, 0);
    const totalLength = textual.reduce((sum, value) => sum + value.length, 0);
    const multiword = textual.filter((value) => value.split(/\s+/).length >= 2).length / textual.length;
    const numericOnly = values.filter((value) => /^[-+]?[$€£₹]?\s*\d[\d,./%()\s-]*$/.test(value)).length / values.length;
    const compactIdentifierOnly = values.filter((value) =>
      /^[\p{L}\d][\p{L}\d._/#-]{0,24}$/u.test(value.replace(/\s+/g, ""))
    ).length / values.length;
    const score = (alphaLength / textual.length) * 0.55
      + (alphaLength / Math.max(1, totalLength)) * 8
      + multiword * 8
      - numericOnly * 15
      - compactIdentifierOnly * 5;
    if (!best || score > best.score) best = { score, column };
  }
  return best && best.score >= 8 ? best.column : null;
}

export function getTableContextRows(tableData, columnCount) {
  const count = Math.max(1, Number(columnCount) || 1);
  const sourceRows = Array.isArray(tableData?.context_rows) ? tableData.context_rows : [];
  // Row-linked item attributes are merged into their parent data cell by
  // getTableDisplayRows. Post-table and unclassified page text is deliberately
  // not rendered as a table row.
  const allowedContextTypes = new Set([
    "section_context", "possible_section_heading", "parent_item_heading", "previous_page_continuation",
  ]);
  const items = sourceRows.map((item) => ({
    text: String(item?.text ?? "").trim(),
    source_bbox: item?.source_bbox,
    column_index: item?.column_index,
    type: String(item?.type ?? ""),
    row_index: item?.row_index,
    review_required: item?.review_required === true,
    continues: item?.type === "previous_page_continuation" ? { page: Number(item?.continues?.page_number) || null } : null,
  })).filter((item) => item.text
    && allowedContextTypes.has(item.type)
    && (item.row_index === undefined || item.row_index === null || !Number.isInteger(Number(item.row_index))));
  const parent = tableData?.parent_item_context;
  if (
    parent
    && (parent.identifier || parent.description || parent.detail_lines?.length)
    && !parentDuplicatesARow(tableData, parent)
  ) {
    const descriptionLines = String(parent.description ?? "")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    const seenDescriptionLines = new Set(descriptionLines.map((line) => line.toLocaleLowerCase()));
    const detailLines = (Array.isArray(parent.detail_lines) ? parent.detail_lines : [])
      .map((line) => String(line ?? "").trim())
      .filter((line) => {
        if (!line) return false;
        const key = line.toLocaleLowerCase();
        if (seenDescriptionLines.has(key)) return false;
        seenDescriptionLines.add(key);
        return true;
      });
    const parentHeading = [parent.identifier ? `${parent.identifier})` : "", descriptionLines[0] ?? ""]
      .filter(Boolean).join(" ").trim();
    items.push({
      text: [parentHeading, ...descriptionLines.slice(1), ...detailLines]
        .filter(Boolean).join("\n").trim(),
      source_bbox: parent.source_bbox,
      column_index: parent.column_index,
    });
  }

  const seen = new Set();
  return items.filter((item) => {
    if (!item.text || seen.has(item.text)) return false;
    seen.add(item.text);
    return true;
  }).map((item) => {
    const row = Array(count).fill("");
    Object.defineProperty(row, "__beforeRow", { value: contextRowPosition(tableData, item.source_bbox), enumerable: false });
    // A banner printed across the table ("Equipment Section ...") is shown
    // across the table too, never squeezed into the first narrow column.
    const known = item.continues && Number.isInteger(item.column_index) && item.column_index >= 0 && item.column_index < count;
    const column = known ? item.column_index
      : spansMostOfTable(tableData, item.source_bbox) || startsInFirstColumn(tableData, item.source_bbox)
        ? null : inferContextColumnIndex(tableData, item, count);
    if (item.review_required) Object.defineProperty(row, "__review", { value: true, enumerable: false });
    if (item.continues) Object.defineProperty(row, "__continues", { value: item.continues, enumerable: false });
    if (column === null) {
      // If geometry and content cannot identify a safe column, display the
      // context as a full-width row instead of overflowing a narrow first cell.
      row[0] = item.text;
      row.__fullWidth = true;
    } else {
      row[column] = item.text;
    }
    return row;
  });
}

// v2.31.2: a "parent" heading that is really one of the table's own items
// (same identifier in the identifier column, or its label starts a row's own
// text) would show that item twice. Saved results from older versions are
// covered too.
function parentDuplicatesARow(tableData, parent) {
  const norm = (value) => String(value ?? "").replace(/\s+/g, " ").trim().toLocaleLowerCase();
  const rows = (Array.isArray(tableData?.rows) ? tableData.rows : [])
    .map((row) => (Array.isArray(row) ? row : Object.values(row ?? {})));
  const identifier = norm(parent.identifier);
  const column = Number.isInteger(parent.identifier_column_index) && parent.identifier_column_index >= 0
    ? [parent.identifier_column_index] : [0, 1];
  if (identifier && rows.some((row) => column.some((index) => norm(row[index]) === identifier))) return true;
  const label = norm(String(parent.description ?? "").split(/\r?\n/)[0]);
  return label.length >= 8 && rows.some((row) => row.some((cell) => norm(cell).startsWith(label)));
}

/**
 * Return render/export rows with source-positioned item attributes placed back
 * into their parent row/cell. The canonical extraction rows remain untouched;
 * only the presentation copy is composed here.
 */
export function getTableDisplayRows(tableData, columnCount) {
  const count = Math.max(1, Number(columnCount) || 1);
  const sourceRows = Array.isArray(tableData?.rows) ? tableData.rows : [];
  const rows = sourceRows.map((raw) => {
    const values = Array.isArray(raw) ? raw.slice() : Object.values(raw ?? {});
    while (values.length < count) values.push("");
    return values.map((value) => String(value ?? ""));
  });
  const contexts = Array.isArray(tableData?.context_rows) ? tableData.context_rows : [];
  for (const item of contexts) {
    if (!item || item.type !== "item_attribute_continuation") continue;
    const rowIndex = Number(item.row_index);
    if (!Number.isInteger(rowIndex) || rowIndex < 0 || rowIndex >= rows.length) continue;
    let columnIndex = Number(item.column_index);
    if (!Number.isInteger(columnIndex) || columnIndex < 0 || columnIndex >= count) {
      columnIndex = inferContextColumnIndex(tableData, item, count);
    }
    if (!Number.isInteger(columnIndex) || columnIndex < 0 || columnIndex >= count) continue;
    const text = String(item.text ?? "").trim();
    if (!text) continue;
    const current = String(rows[rowIndex][columnIndex] ?? "").trim();
    const lines = current.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    if (lines.some((line) => line.toLocaleLowerCase() === text.toLocaleLowerCase())) continue;
    rows[rowIndex][columnIndex] = [...(current ? [current] : []), text].join("\n");
  }
  return rows;
}

// Index of the data row a context row (e.g. a section heading or a struck-out
// line between items) sits above in the source. 0 = above the first data row,
// which keeps the previous behaviour for headings and rows without geometry.
export function contextRowPosition(tableData, sourceBbox) {
  const box = Array.isArray(sourceBbox) && sourceBbox.length >= 4 ? sourceBbox.map(Number) : null;
  const rowBoxes = Array.isArray(tableData?.row_source_bboxes) ? tableData.row_source_bboxes : [];
  if (!box || !box.every(Number.isFinite) || !rowBoxes.length) return 0;
  const contextMiddle = (box[1] + box[3]) / 2;
  let position = 0;
  rowBoxes.forEach((rowBox, rowIndex) => {
    const top = Array.isArray(rowBox) ? Number(rowBox[1]) : NaN;
    if (Number.isFinite(top) && top < contextMiddle) position = rowIndex + 1;
  });
  return position;
}

// Columns of short identifiers (part numbers, IMPA codes) stay on one line.
export function detectCodeColumns(rows, columnCount) {
  const codeColumns = new Set();
  for (let column = 0; column < columnCount; column += 1) {
    const values = rows.map((row) => String(Array.isArray(row) ? row[column] ?? "" : "").trim()).filter(Boolean);
    // A code is one token (at most two parts, e.g. "ISSA 7500999") and short.
    // Multi-word descriptions that merely contain a number are not codes and
    // must keep wrapping inside their column.
    const compactCodes = values.filter((value) => {
      const parts = value.split(/\s+/).filter(Boolean);
      const compact = parts.join("");
      return parts.length <= 2 && compact.length >= 7 && compact.length <= 24
        && /\d/.test(compact) && /^[\p{L}\d._/#-]+$/u.test(compact);
    });
    if (compactCodes.length >= 2 && compactCodes.length / values.length >= 0.6) codeColumns.add(column);
  }
  return codeColumns;
}

function parseSourceBox(value) {
  let parts = null;
  if (Array.isArray(value) && value.length >= 4) {
    parts = value.slice(0, 4).map(Number);
  } else if (typeof value === "string") {
    const matches = value.match(/-?\d+(?:\.\d+)?/g) || [];
    if (matches.length >= 4) parts = matches.slice(0, 4).map(Number);
  }
  if (!parts || parts.length !== 4 || !parts.every(Number.isFinite)) return null;
  const width = parts[2] - parts[0];
  return width > 0 ? { x0: parts[0], x1: parts[2], width } : null;
}

/**
 * Derive per-column proportions from source cell geometry where available.
 * When a PDF has no usable cell geometry, estimate widths from the actual
 * header/body text with bounded proportions. No column names or document types
 * are used to decide a width.
 */
export function getAdaptiveColumnWidths(tableData, columnCount) {
  const count = Math.max(1, Number(columnCount) || 1);
  const geometrySamples = Array.from({ length: count }, () => []);
  const headerCells = Array.isArray(tableData?.header_cells) ? tableData.header_cells : [];
  const explicitBounds = Array.isArray(tableData?.column_source_bounds)
    ? tableData.column_source_bounds
    : Array.isArray(tableData?.column_bounds) ? tableData.column_bounds : [];
  explicitBounds.slice(0, count).forEach((item, index) => {
    if (!Array.isArray(item) || item.length < 2) return;
    const left = Number(item[0]);
    const right = Number(item[1]);
    if (Number.isFinite(left) && Number.isFinite(right) && right > left) {
      geometrySamples[index].push(right - left);
    }
  });
  const cellGeometryRows = Array.isArray(tableData?.cell_source_bboxes) ? tableData.cell_source_bboxes : [];
  for (const row of cellGeometryRows) {
    if (!Array.isArray(row)) continue;
    row.slice(0, count).forEach((value, index) => {
      const box = parseSourceBox(value);
      if (box) geometrySamples[index].push(box.width);
    });
  }

  for (const cell of headerCells) {
    const box = parseSourceBox(cell?.source_bbox);
    if (!box) continue;
    const start = Math.max(0, Math.min(count - 1, Number(cell?.column) || 0));
    const span = Math.max(1, Math.min(count - start, Number(cell?.colspan) || 1));
    const perColumnWidth = box.width / span;
    for (let offset = 0; offset < span; offset += 1) {
      geometrySamples[start + offset].push(perColumnWidth);
    }
  }

  const rows = Array.isArray(tableData?.rows) ? tableData.rows : [];
  const headers = Array.isArray(tableData?.headers) ? tableData.headers : [];
  const headerRows = Array.isArray(tableData?.header_rows) ? tableData.header_rows : [];
  const textWeights = Array.from({ length: count }, (_value, column) => {
    const samples = [headers[column], ...headerRows.map((row) => row?.[column]),
      ...rows.map((row) => Array.isArray(row) ? row[column] : Object.values(row ?? {})[column])]
      .map((value) => String(value ?? "").trim())
      .filter(Boolean);
    if (!samples.length) return 5;
    const lengths = samples.map((value) => Math.max(...value.split(/\r?\n/).map((line) => line.trim().length), 1));
    const maximum = Math.min(42, Math.max(...lengths));
    const average = Math.min(28, lengths.reduce((sum, value) => sum + value, 0) / lengths.length);
    return 3 + maximum * 0.62 + average * 0.28;
  });

  const geometryCoverage = geometrySamples.filter((samples) => samples.length > 0).length / count;
  const rawWeights = geometryCoverage >= 0.55
    ? geometrySamples.map((samples, index) => samples.length
      ? samples.sort((a, b) => a - b)[Math.floor(samples.length / 2)]
      : textWeights[index])
    : textWeights;

  const minimum = Math.min(0.045, 0.72 / count);
  const maximum = count >= 3 ? 0.48 : 0.78;
  const total = rawWeights.reduce((sum, value) => sum + Math.max(0.1, value), 0);
  let shares = rawWeights.map((value) => Math.max(0.1, value) / total);
  // Bounded redistribution prevents a very long description or a tiny header
  // cell from swallowing the whole table or collapsing another column.
  for (let pass = 0; pass < count * 2; pass += 1) {
    let changed = false;
    let fixedTotal = 0;
    const free = [];
    for (let index = 0; index < count; index += 1) {
      if (shares[index] < minimum) {
        shares[index] = minimum;
        fixedTotal += minimum;
        changed = true;
      } else if (shares[index] > maximum) {
        shares[index] = maximum;
        fixedTotal += maximum;
        changed = true;
      } else {
        free.push(index);
      }
    }
    if (!changed || !free.length) break;
    const freeTotal = free.reduce((sum, index) => sum + Math.max(0.1, rawWeights[index]), 0);
    const remaining = Math.max(0, 1 - fixedTotal);
    free.forEach((index) => {
      shares[index] = remaining * Math.max(0.1, rawWeights[index]) / freeTotal;
    });
  }
  const normalizedTotal = shares.reduce((sum, value) => sum + value, 0) || 1;
  return shares.map((value) => value / normalizedTotal * 100);
}

// Smallest practical width (px) per column: the longest single word must fit
// on one line so short labels such as "Unit" or "PCK" are never split letter by
// letter. Over-long tokens (codes, URLs) are capped and may still wrap.
export function getMinimumColumnPixels(tableData, columnCount) {
  const count = Math.max(1, Number(columnCount) || 1);
  const headers = Array.isArray(tableData?.headers) ? tableData.headers : [];
  const headerRows = Array.isArray(tableData?.header_rows) ? tableData.header_rows : [];
  const rows = Array.isArray(tableData?.rows) ? tableData.rows : [];
  const longestToken = (value) => String(value ?? "")
    .split(/\s+/)
    .reduce((longest, token) => Math.max(longest, token.length), 0);
  return Array.from({ length: count }, (_value, column) => {
    const headerChars = Math.max(longestToken(headers[column]), ...headerRows.map((row) => longestToken(row?.[column])), 0);
    const dataChars = Math.max(0, ...rows.map((row) => longestToken(Array.isArray(row) ? row[column] : Object.values(row ?? {})[column])));
    const pixels = Math.max(Math.min(16, headerChars) * 7.2, Math.min(16, dataChars) * 7.6) + 24;
    return Math.round(Math.max(48, pixels));
  });
}

/**
 * Name of a table, never invented: the user's rename, else the caption printed
 * above it in the document (or the previous page's caption for a continued
 * table), else its column names. Returns { text, source, page? }.
 */
export function getTableTitle(table) {
  const clean = (value) => String(value ?? "").replace(/\s+/g, " ").trim();
  const user = clean(table?.user_title);
  if (user) return { text: user, source: "user" };
  const printed = clean(table?.table_title);
  if (printed && table?.table_title_source === "area") return { text: printed, source: "area" };
  if (printed) {
    return table?.table_title_source === "continued"
      ? { text: printed, source: "continued", page: Number(table?.table_title_page) || null }
      : { text: printed, source: "document" };
  }
  const headers = (Array.isArray(table?.headers) ? table.headers : [])
    .map(clean)
    .filter((value) => value && !/^kolom \d+$/i.test(value));
  if (headers.length) {
    return { text: `Kolom: ${headers.slice(0, 4).join(", ")}${headers.length > 4 ? ", …" : ""}`, source: "columns" };
  }
  return { text: "", source: "none" };
}

const TABLE_TITLE_SOURCE_LABELS = {
  document: ["dari dokumen", "Judul dibaca dari teks yang tercetak tepat di atas tabel."],
  continued: ["lanjutan", "Tabel lanjutan; judul dari tabel yang sama di halaman sebelumnya."],
  columns: ["dari nama kolom", "Tidak ada judul tercetak di atas tabel; nama dibentuk dari kolomnya."],
  user: ["diubah manual", "Nama diubah manual. Kosongkan untuk kembali ke nama otomatis."],
  area: ["dibuat manual", "Tabel ini dibuat dari kotak yang ditarik di pratinjau PDF (Pilih area tabel)."],
};

/** Short badge text and tooltip for a title source. */
export function describeTableTitleSource(title) {
  const [label, hint] = TABLE_TITLE_SOURCE_LABELS[title?.source] ?? ["", ""];
  if (title?.source === "continued" && title.page) return [`lanjutan hal. ${title.page}`, hint];
  return [label, hint];
}

/** One-line label used in the interface and in exports: "Tabel 1 · <name>". */
export function formatTableLabel(table, index) {
  const title = getTableTitle(table);
  return `Tabel ${index + 1}${title.text ? ` · ${title.text}` : ""}`;
}

/** " · bagian 2 dari 5 tabel bersambung hal. 8–12 (230 baris)" for a continued table, else "". */
export function continuationText(table) {
  const group = table?.continuation_group;
  const count = Number(group?.count);
  const pages = Array.isArray(group?.pages) ? group.pages : [];
  if (!group?.id || !(count >= 2) || pages.length < 2) return "";
  return ` · bagian ${Number(group.position) + 1} dari ${count}, tabel bersambung hal. ${pages[0]}–${pages[pages.length - 1]} (${Number(group.total_rows) || 0} baris)`;
}

function renderDetectedTable(tableData, index, options = {}) {
  if (tableData?.layout_type === "document_form" && Array.isArray(tableData.form_rows)) {
    return renderDocumentFormTable(tableData, index, options);
  }

  const wrapper = document.createElement("section");
  wrapper.className = "extracted-table-block";
  // v2.38: the right-click menu finds the table object through its block.
  wrapper.__docuflowTable = tableData;
  const rerender = typeof options.rerender === "function" ? options.rerender : () => {};

  const title = document.createElement("div");
  title.className = "extracted-table-title";
  const effectiveSourcePage = Number(options.pageNumber) > 0 ? Number(options.pageNumber) : Number(tableData.source_page);
  const sourcePageText = effectiveSourcePage > 0 ? ` · halaman ${effectiveSourcePage}` : "";
  const roleLabel = { document_info: " · informasi dokumen", summary: " · ringkasan" }[String(tableData.table_role ?? "")] ?? "";
  const titleText = document.createElement("span");
  titleText.className = "extracted-table-title-text";
  const titleSource = document.createElement("span");
  titleSource.className = "extracted-table-title-source";
  const renameButton = document.createElement("button");
  renameButton.type = "button";
  renameButton.className = "extracted-table-title-edit";
  renameButton.textContent = "✎";
  renameButton.title = "Ubah nama tabel";
  renameButton.setAttribute("aria-label", `Ubah nama tabel ${index + 1}`);
  // v2.43: only where the view can show lines, and the table has a place there.
  const arrangeButton = document.createElement("button");
  arrangeButton.type = "button";
  arrangeButton.className = "table-edit-button table-lines-button";
  arrangeButton.textContent = "▦ Atur garis";
  arrangeButton.title = "Geser, tambah, atau hapus garis kolom dan baris langsung di PDF";
  arrangeButton.hidden = typeof options.onArrangeTable !== "function" || !hasPlace(tableData);
  const paintTitle = () => {
    const current = getTableTitle(tableData);
    const [sourceLabel, sourceHint] = describeTableTitleSource(current);
    titleText.textContent = `${formatTableLabel(tableData, index)}${roleLabel} · ${tableData.row_count ?? tableData.rows?.length ?? 0} baris${sourcePageText}${continuationText(tableData)}`;
    titleText.title = titleText.textContent;
    titleSource.textContent = sourceLabel;
    titleSource.title = sourceHint;
    titleSource.hidden = !sourceLabel;
    const chrome = tableEditChrome(tableData, {
      onUndo: () => { if (undoTableEdit(tableData)) { notifyTableEdited(); rerender(); } },
      onRedo: () => { if (redoTableEdit(tableData)) { notifyTableEdited(); rerender(); } },
      onRevert: () => {
        if (!revertTable(tableData)) return;
        notifyTableEdited();
        rerender();
        showTableToast(options.container, "Tabel dikembalikan ke hasil ekstraksi semula.", () => {
          if (undoTableEdit(tableData)) { notifyTableEdited(); rerender(); }
        });
      },
    });
    title.replaceChildren(titleText, titleSource, ...chrome, ...(arrangeButton.hidden ? [] : [arrangeButton]), renameButton);
  };
  // A typed cell is recorded like a structural edit: undoable, marked with a
  // corner triangle and counted in the title.
  const editHooks = (mark) => {
    let before = null;
    return {
      onBegin: () => { before = snapshotTable(tableData); },
      onCommit: (cell) => {
        recordEdit(tableData, before);
        before = null;
        mark();
        cell.classList.add("cell-manual-edit");
        noteEditedTable(options.container, tableData);
        paintTitle();
      },
    };
  };
  const headerMarks = Array.isArray(tableData.manual_header_marks) ? tableData.manual_header_marks : [];
  const markHeaderCell = (cell, row, column) => {
    if (headerMarks[row]?.[column]) cell.classList.add("cell-manual-edit");
  };
  arrangeButton.addEventListener("click", () => { void options.onArrangeTable(tableData); });
  renameButton.addEventListener("click", () => {
    const current = getTableTitle(tableData);
    const input = document.createElement("input");
    input.type = "text";
    input.className = "extracted-table-title-input";
    input.value = current.source === "columns" || current.source === "none" ? "" : current.text;
    input.placeholder = "Nama tabel (kosongkan untuk nama otomatis)";
    input.maxLength = 120;
    input.setAttribute("aria-label", `Nama tabel ${index + 1}`);
    let settled = false;
    const finish = (save) => {
      if (settled) return;
      settled = true;
      if (save) {
        const value = String(input.value ?? "").replace(/\s+/g, " ").trim();
        const automatic = getTableTitle({ ...tableData, user_title: "" }).text;
        if (value && value !== automatic) tableData.user_title = value;
        else delete tableData.user_title;
        notifyTableEdited();
      }
      paintTitle();
    };
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault?.(); finish(true); }
      else if (event.key === "Escape") { event.preventDefault?.(); finish(false); }
    });
    input.addEventListener("blur", () => finish(true));
    const label = document.createElement("span");
    label.className = "extracted-table-title-text";
    label.textContent = `Tabel ${index + 1} ·`;
    title.replaceChildren(label, input);
    input.focus?.();
    input.select?.();
  });
  paintTitle();
  wrapper.append(title);

  const table = document.createElement("table");
  table.className = "data-table extracted-data-table";
  const headers = Array.isArray(tableData.headers) ? tableData.headers : [];
  const headerRows = Array.isArray(tableData.header_rows) ? tableData.header_rows : [];
  const structuredHeaderCells = Array.isArray(tableData.header_cells) ? tableData.header_cells : [];
  const sourceRows = Array.isArray(tableData.rows) ? tableData.rows : [];
  const columnCount = Math.max(
    Number(tableData.column_count) || 0,
    headers.length,
    ...sourceRows.map((row) => Array.isArray(row) ? row.length : 0),
    1,
  );
  const rows = getTableDisplayRows(tableData, columnCount);
  const numericColumns = numericColumnIndexes(rows, columnCount);
  const signatureColumns = new Set((Array.isArray(tableData.signature_columns) ? tableData.signature_columns : []).map(Number));
  const alignColumn = (cell, columnIndex, colspan = 1) => {
    if (colspan > 1) return;
    cell.classList.toggle("is-numeric", numericColumns.has(columnIndex) && !signatureColumns.has(columnIndex));
    if (signatureColumns.has(columnIndex)) cell.classList.add("cell-signature");
  };
  const adaptiveWidths = getAdaptiveColumnWidths(tableData, columnCount);
  const minimumPixels = getMinimumColumnPixels(tableData, columnCount);
  // Source proportions on a 760px reference width, never below the column's
  // word minimum. The table still stretches to its container; when the sum is
  // wider than the card, the existing wrapper scrolls horizontally.
  const columnPixels = adaptiveWidths.map((share, column) => Math.max(minimumPixels[column], Math.round(share / 100 * 760)));
  const colgroup = document.createElement("colgroup");
  const selectionColumn = document.createElement("col");
  selectionColumn.style.width = "34px";
  colgroup.append(selectionColumn);
  columnPixels.forEach((width) => {
    const column = document.createElement("col");
    column.style.width = `${width}px`;
    colgroup.append(column);
  });
  table.append(colgroup);
  table.style.minWidth = `max(100%, ${columnPixels.reduce((sum, width) => sum + width, 34)}px)`;
  const contextRows = getTableContextRows(tableData, columnCount);
  const isCompactIdentifierHeader = (value) =>
    /^[#№]$/.test(String(value ?? "").trim())
    || /^(?:no\.?|l\.?\s*no\.?|item\s*(?:no\.?|number))$/i.test(String(value ?? "").trim());
  const codeColumns = detectCodeColumns(rows, columnCount);
  const {
    sourceName = "",
    pageNumber = tableData.source_page,
    searchText = "",
    selectionState = new Map(),
    suggestions = null,
    onLocateSource = null,
  } = options;
  const matches = filterTableRows(rows, searchText);
  const tableKey = `${Number(pageNumber) || 0}:${tableData.table_index ?? index + 1}`;
  let selected = selectionState.get(tableKey);
  if (!(selected instanceof Set)) {
    selected = new Set();
    selectionState.set(tableKey, selected);
  }
  [...selected].forEach((rowIndex) => {
    if (!Number.isInteger(rowIndex) || rowIndex < 0 || rowIndex >= rows.length) selected.delete(rowIndex);
  });

  // v2.34: copying and exporting selected rows lives in the card's "Salin" and
  // "Ekspor" menus; the table only reports that its selection changed.
  const updateSelectionControls = () => notifySelectionChange(wrapper);

  const hasReadableHeader = structuredHeaderCells.length > 0
    || headerRows.some((row) => Array.isArray(row) && row.some((value) => String(value ?? "").trim()))
    || headers.some((value) => String(value ?? "").trim());
  const selectAllCheckbox = document.createElement("input");
  selectAllCheckbox.type = "checkbox";
  selectAllCheckbox.className = "table-select-all";
  selectAllCheckbox.setAttribute("aria-label", "Pilih seluruh baris hasil pencarian");
  selectAllCheckbox.title = "Pilih seluruh baris yang sedang cocok dengan pencarian";
  selectAllCheckbox.disabled = matches.length === 0;
  const selectionHeader = document.createElement("th");
  selectionHeader.className = "table-selection-column";
  selectionHeader.append(selectAllCheckbox);
  const syncSelectAll = () => {
    const matchedIndices = matches.map((item) => item.index);
    const selectedMatched = matchedIndices.filter((rowIndex) => selected.has(rowIndex)).length;
    selectAllCheckbox.checked = matchedIndices.length > 0 && selectedMatched === matchedIndices.length;
    selectAllCheckbox.indeterminate = selectedMatched > 0 && selectedMatched < matchedIndices.length;
    selectAllCheckbox.disabled = matchedIndices.length === 0;
  };
  selectAllCheckbox.addEventListener("change", () => {
    const matchedIndices = matches.map((item) => item.index);
    if (selectAllCheckbox.checked) matchedIndices.forEach((rowIndex) => selected.add(rowIndex));
    else matchedIndices.forEach((rowIndex) => selected.delete(rowIndex));
    tbody.querySelectorAll("input[data-row-index]").forEach((checkbox) => {
      checkbox.checked = selected.has(Number(checkbox.dataset.rowIndex));
    });
    syncSelectAll();
    updateSelectionControls();
  });
  if (hasReadableHeader) {
    const thead = document.createElement("thead");
    if (structuredHeaderCells.length > 0) {
      // Backend-provided coordinates describe grouped parent headers and merged
      // cells. They are source-derived; the renderer does not infer any labels.
      const headerRowCount = Math.max(
        1,
        headerRows.length,
        ...structuredHeaderCells.map((cell) => Number(cell.row || 0) + Math.max(1, Number(cell.rowspan) || 1)),
      );
      const renderedRows = Array.from({ length: headerRowCount }, () => document.createElement("tr"));
      const orderedCells = [...structuredHeaderCells].sort(
        (left, right) => Number(left.row || 0) - Number(right.row || 0) || Number(left.column || 0) - Number(right.column || 0),
      );
      // v2.38: header cells may cover only some columns (for example a lone
      // "HS code" above the last column). Empty cells fill the gaps so every
      // label stays above its own column instead of sliding to the left.
      const occupied = Array.from({ length: headerRowCount }, () => new Array(columnCount).fill(false));
      orderedCells.forEach((item) => {
        const top = Math.max(0, Math.min(headerRowCount - 1, Number(item.row) || 0));
        const start = Math.max(0, Number(item.column) || 0);
        const rowspan = Math.max(1, Number(item.rowspan) || 1);
        const colspan = Math.max(1, Number(item.colspan) || 1);
        for (let row = top; row < Math.min(headerRowCount, top + rowspan); row += 1) {
          for (let column = start; column < Math.min(columnCount, start + colspan); column += 1) occupied[row][column] = true;
        }
      });
      const gapCells = [];
      occupied.forEach((columns, rowIndex) => {
        columns.forEach((taken, column) => {
          if (!taken) gapCells.push({ row: rowIndex, column, text: "", rowspan: 1, colspan: 1, gap: true });
        });
      });
      const hasGaps = gapCells.length > 0 && gapCells.length < headerRowCount * columnCount;
      const placedCells = hasGaps
        ? [...orderedCells, ...gapCells].sort(
          (left, right) => Number(left.row || 0) - Number(right.row || 0) || Number(left.column || 0) - Number(right.column || 0),
        )
        : orderedCells;
      placedCells.forEach((item) => {
        const rowIndex = Math.max(0, Math.min(headerRowCount - 1, Number(item.row) || 0));
        if (item.gap) {
          const filler = makeCell("", "th");
          filler.dataset.sourceColumn = String(item.column);
          filler.dataset.headerRow = String(rowIndex);
          alignColumn(filler, item.column);
          // A label typed into an empty slot becomes a real header cell, so it
          // is still in place when the table is drawn again (Riwayat).
          let created = null;
          markHeaderCell(filler, rowIndex, item.column);
          registerEditableCell(filler, (value) => {
            if (!created) {
              created = { row: rowIndex, column: item.column, text: "", rowspan: 1, colspan: 1, source_bbox: null };
              tableData.header_cells.push(created);
            }
            updateExtractedTableHeaderCell(tableData, { rowIndex, columnIndex: item.column, headerCell: created }, value);
          }, editHooks(() => markHeaderEdited(tableData, rowIndex, item.column)));
          renderedRows[rowIndex].append(filler);
          return;
        }
        const cell = makeCell(item.text ?? "", "th");
        cell.rowSpan = Math.max(1, Number(item.rowspan) || 1);
        cell.colSpan = Math.max(1, Number(item.colspan) || 1);
        cell.dataset.sourceColumn = String(Number(item.column) || 0);
        cell.dataset.headerRow = String(rowIndex);
        alignColumn(cell, Number(item.column) || 0, cell.colSpan);
        markHeaderCell(cell, rowIndex, Number(item.column) || 0);
        registerEditableCell(cell, (value) => {
          if (updateExtractedTableHeaderCell(tableData, {
            rowIndex,
            columnIndex: Number(item.column) || 0,
            colspan: cell.colSpan,
            headerCell: item,
          }, value)) {
            tableData.manual_header_edits = true;
          }
        }, editHooks(() => markHeaderEdited(tableData, rowIndex, Number(item.column) || 0)));
        renderedRows[rowIndex].append(cell);
      });
      renderedRows[0].prepend(selectionHeader);
      selectionHeader.rowSpan = headerRowCount;
      renderedRows.forEach((row) => thead.append(row));
    } else if (headerRows.length > 1) {
      headerRows.forEach((values, headerIndex) => {
        const row = document.createElement("tr");
        if (headerIndex === 0) {
          selectionHeader.rowSpan = headerRows.length;
          row.append(selectionHeader);
        }
        for (let columnIndex = 0; columnIndex < columnCount; columnIndex += 1) {
          const cell = makeCell(values?.[columnIndex] ?? "", "th");
          cell.dataset.sourceColumn = String(columnIndex);
          cell.dataset.headerRow = String(headerIndex);
          alignColumn(cell, columnIndex);
          markHeaderCell(cell, headerIndex, columnIndex);
          registerEditableCell(cell, (value) => {
            updateExtractedTableHeaderCell(tableData, { rowIndex: headerIndex, columnIndex }, value);
          }, editHooks(() => markHeaderEdited(tableData, headerIndex, columnIndex)));
          row.append(cell);
        }
        thead.append(row);
      });
    } else {
      const headerRow = document.createElement("tr");
      headerRow.append(selectionHeader);
      const flatHeaders = headerRows[0] ?? headers;
      for (let columnIndex = 0; columnIndex < columnCount; columnIndex += 1) {
        const header = flatHeaders[columnIndex] ?? "";
        const cell = makeCell(header, "th");
        cell.dataset.sourceColumn = String(columnIndex);
        cell.dataset.headerRow = "0";
        alignColumn(cell, columnIndex);
        if (isCompactIdentifierHeader(header)) cell.classList.add("table-identifier-column");
        markHeaderCell(cell, 0, columnIndex);
        registerEditableCell(cell, (value) => {
          updateExtractedTableHeaderCell(tableData, { rowIndex: 0, columnIndex }, value);
        }, editHooks(() => markHeaderEdited(tableData, 0, columnIndex)));
        headerRow.append(cell);
      }
      thead.append(headerRow);
    }
    table.append(thead);
  } else if (rows.length > 0) {
    const thead = document.createElement("thead");
    const headerRow = document.createElement("tr");
    headerRow.append(selectionHeader);
    for (let columnIndex = 0; columnIndex < columnCount; columnIndex += 1) {
      const cell = makeCell("", "th");
      cell.dataset.sourceColumn = String(columnIndex);
      cell.dataset.headerRow = "0";
      alignColumn(cell, columnIndex);
      markHeaderCell(cell, 0, columnIndex);
      registerEditableCell(cell, (value) => {
        updateExtractedTableHeaderCell(tableData, { rowIndex: 0, columnIndex }, value);
      }, editHooks(() => markHeaderEdited(tableData, 0, columnIndex)));
      headerRow.append(cell);
    }
    thead.append(headerRow);
    table.append(thead);
  }

  const tbody = document.createElement("tbody");
  const renderedDataCells = new Map();
  const rowsNeedReview = Array.isArray(tableData.rows_need_review) ? tableData.rows_need_review.slice() : [];
  const cellReviewFlags = Array.isArray(tableData.cell_review_flags)
    ? tableData.cell_review_flags.map((row) => (Array.isArray(row) ? row.slice() : []))
    : [];
  // Every review item that names a row or a cell is also marked yellow there,
  // so the panel and the table always point at the same places.
  (Array.isArray(tableData.review_issues) ? tableData.review_issues : []).forEach((issue) => {
    if (!issue || typeof issue !== "object") return;
    const rowIndexes = [issue.row_index, ...(Array.isArray(issue.row_indices) ? issue.row_indices : [])]
      .map(Number).filter((value) => Number.isInteger(value) && value >= 0);
    rowIndexes.forEach((value) => { rowsNeedReview[value] = true; });
    const column = Number(issue.column_index);
    if (Number.isInteger(column) && column >= 0) {
      rowIndexes.forEach((value) => {
        cellReviewFlags[value] = cellReviewFlags[value] ?? [];
        cellReviewFlags[value][column] = true;
      });
    }
    (Array.isArray(issue.cells) ? issue.cells : []).forEach((cell) => {
      const [row, col] = Array.isArray(cell) ? cell.map(Number) : [NaN, NaN];
      if (Number.isInteger(row) && Number.isInteger(col) && row >= 0 && col >= 0) {
        cellReviewFlags[row] = cellReviewFlags[row] ?? [];
        cellReviewFlags[row][col] = true;
        rowsNeedReview[row] = true;
      }
    });
  });
  const cellReviewReasons = reviewReasonsByCell(tableData);
  const signatureText = tableData.signature_cell_text && typeof tableData.signature_cell_text === "object"
    ? tableData.signature_cell_text
    : {};
  const rowSourceBboxes = Array.isArray(tableData.row_source_bboxes) ? tableData.row_source_bboxes : [];
  const appendContextRow = (values) => {
    const row = document.createElement("tr");
    row.className = "table-context-row";
    if (values.__review) {
      row.classList.add("row-needs-review");
      row.title = "Baris konteks ini perlu dicocokkan dengan PDF sumber.";
    }
    const selectionCell = document.createElement("td");
    selectionCell.className = "table-selection-column";
    row.append(selectionCell);
    if (values.__fullWidth) {
      const cell = makeCell(values[0] ?? "");
      cell.colSpan = columnCount;
      cell.classList.add("table-context-full-width");
      row.append(cell);
    } else {
      values.forEach((value) => {
        const cell = makeCell(value);
        if (value && values.__continues) {
          // v2.42: the end of the last item of the previous page.
          const page = values.__continues.page;
          row.classList.add("table-continues-row");
          row.title = `Baris ini lanjutan dari barang terakhir${page ? ` di halaman ${page}` : " di halaman sebelumnya"}. Di Ekspor dokumen teksnya disambung ke barang itu.`;
          const note = document.createElement("span");
          note.className = "table-continues-note";
          note.textContent = `↑ lanjutan barang terakhir${page ? ` hal. ${page}` : ""}`;
          cell.prepend?.(note);
        }
        row.append(cell);
      });
    }
    tbody.append(row);
  };
  const searching = Boolean(searchText.trim());
  const contextBefore = new Map();
  contextRows.forEach((values) => {
    const position = searching ? 0 : Math.min(Number(values.__beforeRow) || 0, rows.length);
    if (position === 0) appendContextRow(values);
    else contextBefore.set(position, [...(contextBefore.get(position) ?? []), values]);
  });
  if (rows.length > 0 && matches.length > 0) {
    matches.forEach(({ row: rowValues, index: rowIndex }) => {
      (contextBefore.get(rowIndex) ?? []).forEach(appendContextRow);
      const row = document.createElement("tr");
      const values = Array.isArray(rowValues) ? rowValues : Object.values(rowValues ?? {});
      if (rowsNeedReview[rowIndex]) {
        row.classList.add("row-needs-review");
        row.title = (tableData.row_review_reasons?.[rowIndex] ?? ["Perlu diperiksa"])
          .map(reviewReasonLabel)
          .join(" ");
      }
      if (Array.isArray(rowSourceBboxes[rowIndex])) row.dataset.sourceBbox = rowSourceBboxes[rowIndex].join(",");
      row.dataset.rowIndex = String(rowIndex);
      if (rowIndex === 0 && tableData.continues_previous_row) {
        const page = Number(tableData.continues_previous_row?.page_number) || null;
        row.classList.add("table-continues-row");
        row.title = `Halaman ini hanya berisi lanjutan barang terakhir${page ? ` di halaman ${page}` : ""}. Di Ekspor dokumen teksnya disambung ke barang itu.`;
      }
      const selectCell = document.createElement("td");
      selectCell.className = "table-selection-column";
      const rowCheckbox = document.createElement("input");
      rowCheckbox.type = "checkbox";
      rowCheckbox.className = "table-row-checkbox";
      rowCheckbox.dataset.rowIndex = String(rowIndex);
      rowCheckbox.setAttribute("aria-label", `Pilih baris ${rowIndex + 1}`);
      rowCheckbox.checked = selected.has(rowIndex);
      rowCheckbox.addEventListener("change", () => {
        if (rowCheckbox.checked) selected.add(rowIndex);
        else selected.delete(rowIndex);
        syncSelectAll();
        updateSelectionControls();
      });
      selectCell.append(rowCheckbox);
      row.append(selectCell);
      for (let columnIndex = 0; columnIndex < columnCount; columnIndex += 1) {
        const cell = makeCell(values[columnIndex] ?? "");
        registerEditableCell(cell, (value) => {
          if (updateExtractedTableCell(tableData, rowIndex, columnIndex, value)) {
            tableData.manual_edits = true;
          }
        }, editHooks(() => markCellEdited(tableData, rowIndex, columnIndex)));
        if (tableData.manual_cell_marks?.[rowIndex]?.[columnIndex]) cell.classList.add("cell-manual-edit");
        renderedDataCells.set(`${rowIndex}:${columnIndex}`, cell);
        cell.dataset.columnIndex = String(columnIndex);
        if (suggestions && !signatureColumns.has(columnIndex)) {
          markSuggestions(cell, String(values[columnIndex] ?? ""), suggestions.marksFor(tableData, rowIndex, columnIndex));
        }
        alignColumn(cell, columnIndex);
        if (signatureColumns.has(columnIndex)) {
          // v2.34: ✓ = ink found in a Paraf / TTD / Signature cell.
          const ocrText = signatureText[`${rowIndex}:${columnIndex}`];
          cell.title = String(values[columnIndex] ?? "") === "✓"
            ? `Ada paraf / tanda tangan di sel ini.${ocrText ? ` Bacaan OCR asli: "${ocrText}".` : ""}`
            : "Tidak ada paraf / tanda tangan di sel ini.";
        }
        if (codeColumns.has(columnIndex)) cell.classList.add("table-code-column");
        if (isCompactIdentifierHeader(headers[columnIndex] ?? headerRows[0]?.[columnIndex])) {
          cell.classList.add("table-identifier-column");
        }
        if (cellReviewFlags[rowIndex]?.[columnIndex]) {
          cell.classList.add("cell-needs-review");
          cell.title = cellReviewReasons.get(`${rowIndex}:${columnIndex}`)?.join(" · ")
            || "Perlu diperiksa terhadap sumber PDF";
        }
        row.append(cell);
      }
      tbody.append(row);
    });
    (contextBefore.get(rows.length) ?? []).forEach(appendContextRow);
  } else if (rows.length > 0 && searchText.trim()) {
    renderLegacyEmptyRow(tbody, "Tidak ada baris yang cocok dengan pencarian.", columnCount + 1);
  } else {
    renderLegacyEmptyRow(tbody, "Tidak ada baris hasil ekstraksi.", columnCount);
  }
  table.append(tbody);
  attachSourceLocator(tbody, tableData, pageNumber, onLocateSource);
  if (suggestions) attachSuggestionMarks(tbody, suggestions);
  const financialSummaries = Array.isArray(tableData.financial_summary_items)
    ? tableData.financial_summary_items : [];
  if (financialSummaries.length) {
    const tfoot = document.createElement("tfoot");
    const detectedTotalColumn = headers.findIndex((header) => /^(?:amount|total|line total|grand total|balance|jumlah)$/i.test(String(header ?? "").trim()));
    const totalColumn = columnCount <= 1
      ? 0
      : detectedTotalColumn > 0 ? detectedTotalColumn : columnCount - 1;
    financialSummaries.forEach((summary, summaryIndex) => {
      const summaryRow = document.createElement("tr");
      summaryRow.className = "table-financial-summary-row";
      const selector = document.createElement("td");
      selector.className = "table-selection-column";
      summaryRow.append(selector);
      const labelCell = document.createElement("td");
      labelCell.className = "table-financial-summary-label";
      labelCell.colSpan = Math.max(1, totalColumn);
      labelCell.textContent = columnCount <= 1
        ? `${String(summary.label ?? "")} ${String(summary.value ?? "")}`.trim()
        : String(summary.label ?? "");
      summaryRow.append(labelCell);
      if (columnCount > 1) {
        const valueCell = document.createElement("td");
        valueCell.className = "table-financial-summary-value is-numeric";
        // v2.42: Hitung can match a sum with this printed total.
        valueCell.dataset.summaryIndex = String(summaryIndex);
        valueCell.textContent = String(summary.value ?? "");
        summaryRow.append(valueCell);
      }
      // If the value column is not the final column, pad the intervening cells.
      for (let column = totalColumn + 1; column < columnCount; column += 1) {
        summaryRow.append(document.createElement("td"));
      }
      tfoot.append(summaryRow);
    });
    table.append(tfoot);
  }
  syncSelectAll();
  const reviewNote = tableReviewNote(tableData);
  if (reviewNote) wrapper.append(reviewNote);
  wrapper.append(table);

  const headerlessByDesign = ["document_info", "summary"].includes(String(tableData.table_role ?? ""));
  if (headerlessByDesign) table.classList.add("table-headerless");
  if (!hasReadableHeader && rows.length > 0 && !headerlessByDesign) {
    const note = document.createElement("p");
    note.className = "table-note";
    note.textContent = tableData.manual_area
      ? "Tabel ini belum punya header. Klik kanan baris yang berisi judul kolom lalu pilih Jadikan baris ini header, atau klik dua kali sel header yang kosong untuk mengisinya."
      : "Header tidak ditemukan pada halaman ini. Kolom ditampilkan sesuai urutan data yang terdeteksi.";
    wrapper.append(note);
  }

  return wrapper;
}

/**
 * v2.23: one small note above the table instead of a long list under it. The
 * reason for each mark is on the marked cell itself (hover/long-press); the
 * full list stays available, folded, for whoever wants it.
 */
function tableReviewNote(tableData) {
  const reviewIssues = Array.isArray(tableData.review_issues) ? tableData.review_issues : [];
  const smartReviewItems = Array.isArray(tableData.smart_review_report?.items)
    ? tableData.smart_review_report.items
    : [];
  const smartReviewFindings = smartReviewItems.flatMap((reviewItem) =>
    (Array.isArray(reviewItem?.findings) ? reviewItem.findings : []).map((finding) => ({
      ...finding,
      review_row_number: reviewItem.row_number,
      review_item_identifier: reviewItem.item_identifier,
    })),
  );
  const visibleReviewIssues = [...(smartReviewFindings.length > 0 ? smartReviewFindings : reviewIssues)];
  const hasMarkedCells = (Array.isArray(tableData.rows_need_review) && tableData.rows_need_review.some(Boolean))
    || (Array.isArray(tableData.cell_review_flags)
      && tableData.cell_review_flags.some((row) => Array.isArray(row) && row.some(Boolean)));
  if (!visibleReviewIssues.length && hasMarkedCells) {
    visibleReviewIssues.push({ message: "Baris atau sel yang ditandai kuning perlu dicocokkan dengan PDF sumber." });
  }
  if (!visibleReviewIssues.length) return null;
  const markedCount = countMarkedCells(tableData);
  return compactReviewNote(
    markedCount
      ? `${markedCount} sel perlu dicek`
      : "Hasil tabel ini perlu dicocokkan dengan PDF sumber.",
    visibleReviewIssues.map((issue) => {
      const rowLabel = issue.review_row_number
        ? `Baris ${issue.review_row_number}${issue.review_item_identifier ? ` (${issue.review_item_identifier})` : ""} · `
        : "";
      return `${rowLabel}${issue.message ?? "Struktur atau nilai perlu dibandingkan dengan sumber."}`;
    }),
    { hint: markedCount > 0 },
  );
}

function countMarkedCells(tableData) {
  const marked = new Set();
  (Array.isArray(tableData.cell_review_flags) ? tableData.cell_review_flags : []).forEach((row, rowIndex) => {
    (Array.isArray(row) ? row : []).forEach((flag, column) => { if (flag) marked.add(`${rowIndex}:${column}`); });
  });
  reviewReasonsByCell(tableData).forEach((_messages, key) => marked.add(key));
  const rowsWithCells = new Set([...marked].map((key) => key.split(":")[0]));
  const flaggedRows = new Set((Array.isArray(tableData.rows_need_review) ? tableData.rows_need_review : [])
    .map((flag, rowIndex) => (flag ? String(rowIndex) : null)).filter(Boolean));
  (Array.isArray(tableData.review_issues) ? tableData.review_issues : []).forEach((issue) => {
    const row = Number(issue?.row_index);
    if (Number.isInteger(row) && row >= 0) flaggedRows.add(String(row));
  });
  flaggedRows.forEach((row) => { if (!rowsWithCells.has(row)) marked.add(`${row}:row`); });
  return marked.size;
}

/** Messages per "row:column" from the table's review issues, for cell tooltips. */
function reviewReasonsByCell(tableData) {
  const reasons = new Map();
  (Array.isArray(tableData.review_issues) ? tableData.review_issues : []).forEach((issue) => {
    if (!issue || typeof issue !== "object" || !issue.message) return;
    const rowIndexes = [issue.row_index, ...(Array.isArray(issue.row_indices) ? issue.row_indices : [])]
      .map(Number).filter((value) => Number.isInteger(value) && value >= 0);
    const column = Number(issue.column_index);
    const cells = Array.isArray(issue.cells) ? issue.cells : [];
    const keys = [
      ...(Number.isInteger(column) && column >= 0 ? rowIndexes.map((row) => `${row}:${column}`) : []),
      ...cells.filter(Array.isArray).map(([row, col]) => `${Number(row)}:${Number(col)}`),
    ];
    keys.forEach((key) => {
      if (!reasons.has(key)) reasons.set(key, []);
      if (!reasons.get(key).includes(issue.message)) reasons.get(key).push(issue.message);
    });
  });
  return reasons;
}

/** A one-line note with the details folded away. */
export function compactReviewNote(text, details = [], { hint = false } = {}) {
  const note = document.createElement("div");
  note.className = "table-review-note";
  note.setAttribute("role", "note");
  const line = document.createElement("span");
  line.className = "table-review-note-text";
  line.textContent = text;
  note.append(line);
  if (hint) note.title = "Cocokkan sel bertanda kuning dengan PDF. Arahkan kursor ke sel untuk melihat alasannya.";
  const items = [...new Set(details.filter(Boolean))];
  if (items.length) {
    const more = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = `Rincian (${items.length})`;
    const list = document.createElement("ul");
    items.forEach((value) => {
      const item = document.createElement("li");
      item.textContent = value;
      list.append(item);
    });
    more.append(summary, list);
    note.append(more);
  }
  return note;
}

function renderDocumentFormTable(tableData, index, options = {}) {
  const wrapper = document.createElement("section");
  wrapper.className = "extracted-table-block extracted-document-form-block";

  const formRows = Array.isArray(tableData.form_rows) ? tableData.form_rows : [];
  const columnCount = Math.max(1, Number(tableData.column_count) || 1);
  const flatRows = formRows.map((formRow) => {
    const values = Array.from({ length: columnCount }, () => "");
    for (const item of Array.isArray(formRow) ? formRow : []) {
      const column = Math.max(0, Math.min(columnCount - 1, Number(item.column) || 0));
      values[column] = String(item.text ?? "");
    }
    return values;
  });
  const { sourceName = "", pageNumber = tableData.source_page, searchText = "", selectionState = new Map() } = options;
  const matches = filterTableRows(flatRows, searchText);
  const tableKey = `${Number(pageNumber) || 0}:${tableData.table_index ?? index + 1}`;
  let selected = selectionState.get(tableKey);
  if (!(selected instanceof Set)) {
    selected = new Set();
    selectionState.set(tableKey, selected);
  }
  [...selected].forEach((rowIndex) => {
    if (!Number.isInteger(rowIndex) || rowIndex < 0 || rowIndex >= formRows.length) selected.delete(rowIndex);
  });
  const title = document.createElement("div");
  title.className = "extracted-table-title";
  title.textContent = `Tabel ${index + 1} · ${tableData.row_count ?? formRows.length} baris`;
  wrapper.append(title);

  const updateSelectionControls = () => notifySelectionChange(wrapper);

  const table = document.createElement("table");
  table.className = "data-table extracted-data-table extracted-document-form-table";
  const thead = document.createElement("thead");
  const headerRow = document.createElement("tr");
  const selectAllHeader = document.createElement("th");
  selectAllHeader.className = "table-selection-column";
  const selectAllCheckbox = document.createElement("input");
  selectAllCheckbox.type = "checkbox";
  selectAllCheckbox.className = "table-select-all";
  selectAllCheckbox.setAttribute("aria-label", "Pilih seluruh baris hasil pencarian");
  selectAllHeader.append(selectAllCheckbox);
  headerRow.append(selectAllHeader);
  for (let column = 0; column < columnCount; column += 1) headerRow.append(makeCell("", "th"));
  thead.append(headerRow);
  table.append(thead);
  const tbody = document.createElement("tbody");
  const syncSelectAll = () => {
    const visibleIndices = matches.map((item) => item.index);
    const selectedVisible = visibleIndices.filter((rowIndex) => selected.has(rowIndex)).length;
    selectAllCheckbox.checked = visibleIndices.length > 0 && selectedVisible === visibleIndices.length;
    selectAllCheckbox.indeterminate = selectedVisible > 0 && selectedVisible < visibleIndices.length;
    selectAllCheckbox.disabled = visibleIndices.length === 0;
  };
  selectAllCheckbox.title = "Pilih seluruh baris yang sedang cocok dengan pencarian";
  selectAllCheckbox.addEventListener("change", () => {
    const visibleIndices = matches.map((item) => item.index);
    if (selectAllCheckbox.checked) visibleIndices.forEach((rowIndex) => selected.add(rowIndex));
    else visibleIndices.forEach((rowIndex) => selected.delete(rowIndex));
    tbody.querySelectorAll("input[data-row-index]").forEach((checkbox) => {
      checkbox.checked = selected.has(Number(checkbox.dataset.rowIndex));
    });
    syncSelectAll();
    updateSelectionControls();
  });

  matches.forEach(({ index: rowIndex }) => {
    const formRow = formRows[rowIndex];
    const row = document.createElement("tr");
    const selectionCell = document.createElement("td");
    selectionCell.className = "table-selection-column";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "table-row-checkbox";
    checkbox.dataset.rowIndex = String(rowIndex);
    checkbox.setAttribute("aria-label", `Pilih baris ${rowIndex + 1}`);
    checkbox.checked = selected.has(rowIndex);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) selected.add(rowIndex);
      else selected.delete(rowIndex);
      syncSelectAll();
      updateSelectionControls();
    });
    selectionCell.append(checkbox);
    row.append(selectionCell);
    const cells = [...(Array.isArray(formRow) ? formRow : [])]
      .sort((left, right) => Number(left.column || 0) - Number(right.column || 0));
    let cursor = 0;
    for (const item of cells) {
      const start = Math.max(0, Math.min(columnCount - 1, Number(item.column) || 0));
      if (start > cursor) {
        const blank = document.createElement("td");
        blank.colSpan = start - cursor;
        blank.className = "document-form-empty-cell";
        row.append(blank);
        cursor = start;
      }
      // Ignore an overlapping cell instead of rendering duplicate source text.
      if (start < cursor) continue;
      const cell = makeCell(item.text ?? "");
      cell.colSpan = Math.max(1, Math.min(columnCount - start, Number(item.colspan) || 1));
      cell.classList.add("document-form-cell");
      registerEditableCell(cell, (value) => {
        flatRows[rowIndex][start] = value;
        if (updateExtractedFormCell(tableData, rowIndex, start, value)) {
          tableData.manual_edits = true;
        }
      });
      row.append(cell);
      cursor = start + cell.colSpan;
    }
    if (cursor < columnCount) {
      const blank = document.createElement("td");
      blank.colSpan = columnCount - cursor;
      blank.className = "document-form-empty-cell";
      row.append(blank);
    }
    tbody.append(row);
  });

  if (formRows.length > 0 && matches.length === 0) {
    renderLegacyEmptyRow(tbody, "Tidak ada baris yang cocok dengan pencarian.", columnCount + 1);
  } else if (formRows.length === 0) {
    renderLegacyEmptyRow(tbody, "Tidak ada baris hasil ekstraksi.", columnCount + 1);
  }

  table.append(tbody);
  syncSelectAll();
  wrapper.append(table);
  return wrapper;
}

/**
 * Canonical frontend guard for physical/source-backed tables. Backend output
 * is authoritative, but this also prevents legacy cached/API pseudo-tables
 * (notably key_value_group Field|Value panels) from rendering or exporting.
 */
export function isSourceDataTable(table) {
  if (!table || typeof table !== "object" || table.is_source_table === false) return false;
  const excludedLayouts = new Set(["key_value_group", "document_metadata", "document_form"]);
  const excludedRoles = new Set(["key_value_group", "document_metadata", "document_header", "document_form"]);
  return !excludedLayouts.has(String(table.layout_type ?? "").toLowerCase())
    && !excludedRoles.has(String(table.table_role ?? "").toLowerCase())
    && table.is_summary !== true;
}

/** True when a page contains any table-level or page-level review evidence. */
export function pageHasReviewWarnings(page) {
  if (!page || typeof page !== "object") return false;
  if (Array.isArray(page.page_review_issues) && page.page_review_issues.length > 0) return true;
  if (Number(page.smart_review_summary?.pending_count) > 0) return true;
  return Array.isArray(page.tables) && page.tables.some((table) =>
    isSourceDataTable(table) && (table.review_required === true
      || (Array.isArray(table.review_issues) && table.review_issues.length > 0)),
  );
}

/** Render only detected source data tables on the active PDF page. */
function renderPageReviewIssues(issues, pageNumber) {
  const safeIssues = Array.isArray(issues) ? issues.filter((issue) => issue && typeof issue === "object") : [];
  if (!safeIssues.length) return null;
  const note = compactReviewNote(
    `Halaman ${pageNumber ?? "-"}: ${safeIssues.length} area (cap, coretan, atau teks di luar tabel) perlu dilihat langsung di PDF.`,
    safeIssues.map((issue) => {
      const matchedText = issue.matched_text ? ` Teks terkait: ${issue.matched_text}.` : "";
      return `${issue.message ?? "Area visual perlu diperiksa terhadap halaman sumber."}${matchedText}`;
    }),
  );
  note.classList.add("table-page-review-note");
  return note;
}

/**
 * Physically ruled info boxes (invoice number/date grids, addressee boxes).
 * Shown separately from data tables: users read them, but they are not line
 * items and are never mixed into table counts, copy or data exports.
 */
export function renderDocumentInfoBoxes(infoBoxes, pageNumber) {
  const boxes = (Array.isArray(infoBoxes) ? infoBoxes : [])
    .filter((box) => box && Array.isArray(box.rows) && box.rows.some((row) => Array.isArray(row) && row.some((value) => String(value ?? "").trim())));
  if (!boxes.length) return null;
  const panel = document.createElement("details");
  panel.className = "document-info-boxes";
  const summary = document.createElement("summary");
  summary.textContent = `Informasi dokumen · ${boxes.length} kotak info (bukan tabel data)`;
  panel.append(summary);
  boxes.forEach((box, index) => {
    const block = document.createElement("section");
    block.className = "document-info-box";
    const tools = document.createElement("div");
    tools.className = "document-info-box-tools";
    const label = document.createElement("span");
    label.textContent = `Kotak info ${index + 1}${Number(pageNumber) > 0 ? ` · halaman ${pageNumber}` : ""}`;
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "button button-small";
    copy.textContent = "Salin";
    copy.addEventListener("click", async () => {
      const text = box.rows.map((row) => row.map((value) => String(value ?? "").replace(/[\t\r\n]+/g, " ")).join("\t")).join("\r\n");
      try { await navigator.clipboard.writeText(text); copy.textContent = "Tersalin"; }
      catch { copy.textContent = "Gagal menyalin"; }
      setTimeout(() => { copy.textContent = "Salin"; }, 1500);
    });
    tools.append(label, copy);
    const table = document.createElement("table");
    table.className = "document-info-table";
    const body = document.createElement("tbody");
    box.rows.forEach((row) => {
      const tr = document.createElement("tr");
      (Array.isArray(row) ? row : []).forEach((value) => {
        const td = document.createElement("td");
        td.textContent = String(value ?? "");
        tr.append(td);
      });
      body.append(tr);
    });
    table.append(body);
    block.append(tools, table);
    panel.append(block);
  });
  return panel;
}

export function renderDetectedTables({
  container,
  tables = [],
  status = "not_processed",
  pageNumber,
  sourceName,
  subtitle,
  footer,
  searchText = "",
  selectionState = new Map(),
  suggestions = null,
  onLocateSource = null,
  pageReviewIssues = [],
  infoBoxes = [],
  onTablesChanged = null,
  emptyAction = null,
  onRetakeTable = null,
  onArrangeTable = null,
} = {}) {
  if (!container) return;
  const safeTables = Array.isArray(tables) ? tables : [];
  const renderArguments = arguments[0];
  // v2.38: after a structural edit the view redraws the panel (its own
  // callback refreshes the subtitle and Saran too); without one, only the
  // tables are drawn again.
  const rerender = typeof onTablesChanged === "function"
    ? () => onTablesChanged()
    : () => renderDetectedTables(renderArguments);
  attachTableEditing(container, {
    rerender,
    notify: notifyTableEdited,
    getTables: () => safeTables,
    retake: typeof onRetakeTable === "function" ? onRetakeTable : null,
    arrange: typeof onArrangeTable === "function" ? onArrangeTable : null,
  });

  // Do not turn free-form metadata, document summaries, or form-like document
  // headers into pseudo tables. Keep real source data-table regions only.
  const sourceTables = safeTables
    .filter(isSourceDataTable)
    .sort(compareSourcePosition);

  // Canonicalize source identity at the document-card boundary. Table-level
  // source_page may be stale after a candidate merge; the enclosing page is
  // authoritative and is local to the current PDF/document card.
  sourceTables.forEach((table) => {
    if (Number(pageNumber) > 0) table.source_page = Number(pageNumber);
    if (sourceName) table.export_source_name = sourceName;
  });

  container.replaceChildren();
  const infoPanel = renderDocumentInfoBoxes(infoBoxes, pageNumber);
  if (infoPanel) container.append(infoPanel);
  sourceTables.forEach((table, index) => {
    container.append(renderDetectedTable(table, index, {
      sourceName,
      pageNumber,
      searchText,
      selectionState,
      suggestions,
      onLocateSource,
      onArrangeTable,
      rerender,
      container,
    }));
  });
  const effectiveStatus = sourceTables.length === 0 && status === "table_found"
    ? "no_table_detected"
    : status;
  if (sourceTables.length === 0) {
    renderState(container, effectiveStatus);
    // v2.38: a page where no table was found offers "Pilih area tabel".
    if (emptyAction && typeof emptyAction.onClick === "function"
      && ["no_table_detected", "table_found", "no_tables"].includes(String(effectiveStatus))) {
      const state = container.querySelector(".extraction-empty-state");
      const box = document.createElement("div");
      box.className = "extraction-empty-action";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button button-small button-primary";
      button.textContent = "⬚ Pilih area tabel di PDF";
      button.addEventListener("click", () => emptyAction.onClick());
      const hint = document.createElement("p");
      hint.textContent = "Kalau di halaman ini sebenarnya ada tabel, tarik kotak di sekelilingnya pada pratinjau. Tabel dibuat dari teks di dalam kotak itu.";
      box.append(button, hint);
      state?.append(box);
    }
  }
  const pageReviewPanel = renderPageReviewIssues(pageReviewIssues, pageNumber);
  if (pageReviewPanel) container.append(pageReviewPanel);
  const rowCount = sourceTables.reduce(
    (sum, table) => sum + (Number(table?.row_count) || table?.rows?.length || 0),
    0,
  );
  const reviewIssueCount = sourceTables.reduce(
    (sum, table) => sum + (Array.isArray(table?.review_issues) ? table.review_issues.length : 0),
    0,
  ) + (Array.isArray(pageReviewIssues) ? pageReviewIssues.length : 0);

  if (subtitle) {
    if (sourceTables.length > 0) {
      subtitle.textContent = `Halaman PDF ${pageNumber ?? "-"} · ${sourceTables.length} tabel terdeteksi · ${rowCount} baris`;
    } else if (effectiveStatus === "awaiting_ocr" || effectiveStatus === "ocr_pending") {
      subtitle.textContent = `Halaman PDF ${pageNumber ?? "-"} · OCR sedang berjalan`;
    } else if (effectiveStatus === "ocr_failed") {
      subtitle.textContent = `Halaman PDF ${pageNumber ?? "-"} · OCR gagal`;
    } else if (effectiveStatus === "rotated_page") {
      subtitle.textContent = `Halaman PDF ${pageNumber ?? "-"} · halaman terputar`;
    } else if (effectiveStatus === "blank_page") {
      subtitle.textContent = `Halaman PDF ${pageNumber ?? "-"} · halaman kosong`;
    } else if (effectiveStatus === "detection_error" || effectiveStatus === "extraction_error") {
      subtitle.textContent = `Halaman PDF ${pageNumber ?? "-"} · ekstraksi gagal`;
    } else {
      subtitle.textContent = `Halaman PDF ${pageNumber ?? "-"} · tidak ada tabel terdeteksi`;
    }
  }

  if (footer) {
    const sourceText = sourceName
      ? `Sumber: ${sourceName} · halaman ${pageNumber ?? "-"}.`
      : `Halaman ${pageNumber ?? "-"}.`;
    const tableText = sourceTables.length > 0
      ? `${sourceTables.length} tabel terdeteksi.${reviewIssueCount ? ` ${reviewIssueCount} indikator perlu diperiksa.` : ""}`
      : `${statusMessage(effectiveStatus).message}${reviewIssueCount ? ` ${reviewIssueCount} indikator halaman perlu diperiksa.` : ""}`;
    footer.textContent = `${sourceText} ${tableText}`;
  }
}

function compareSourcePosition(left, right) {
  const leftBox = Array.isArray(left?.source_bbox) && left.source_bbox.length === 4 ? left.source_bbox.map(Number) : null;
  const rightBox = Array.isArray(right?.source_bbox) && right.source_bbox.length === 4 ? right.source_bbox.map(Number) : null;
  const leftY = leftBox && leftBox.every(Number.isFinite) ? leftBox[1] : Number.POSITIVE_INFINITY;
  const rightY = rightBox && rightBox.every(Number.isFinite) ? rightBox[1] : Number.POSITIVE_INFINITY;
  if (leftY !== rightY) return leftY - rightY;
  const leftX = leftBox && leftBox.every(Number.isFinite) ? leftBox[0] : Number.POSITIVE_INFINITY;
  const rightX = rightBox && rightBox.every(Number.isFinite) ? rightBox[0] : Number.POSITIVE_INFINITY;
  return leftX - rightX;
}

function tableExportBlocks(
  tables, sourceName, pageNumber, extraColumns = [], extraValues = () => [], includeSourceColumns = true,
  { joinPrevious = false } = {},
) {
  return (Array.isArray(tables) ? tables : [])
    .filter((table) => isSourceDataTable(table) && Array.isArray(table?.rows))
    .map((sourceTable, index) => {
      const sourceFormRows = Array.isArray(sourceTable?.form_rows) ? sourceTable.form_rows : [];
      const isDocumentForm = sourceTable?.layout_type === "document_form" && Array.isArray(sourceTable.form_rows);
      const formWidth = Math.max(
        1,
        Number(sourceTable.column_count) || 0,
        ...sourceFormRows.map((row) => (Array.isArray(row) ? row : [])
          .reduce((max, cell) => Math.max(max, (Number(cell?.column) || 0) + 1), 0)),
      );
      const table = isDocumentForm
        ? {
          ...sourceTable,
          headers: Array(formWidth).fill(""),
          rows: sourceFormRows.map((formRow) => {
            const values = Array(formWidth).fill("");
            for (const cell of Array.isArray(formRow) ? formRow : []) {
              const column = Math.max(0, Math.min(formWidth - 1, Number(cell?.column) || 0));
              values[column] = String(cell?.text ?? "");
            }
            return values;
          }),
          column_count: formWidth,
          context_rows: [],
        }
        : sourceTable;
      const sourceRows = table.rows.map((row) => Array.isArray(row) ? row : Object.values(row ?? {}));
      const width = Math.max(
        Number(table.column_count) || 0,
        table.headers?.length || 0,
        ...sourceRows.map((row) => row.length),
      );
      const rows = getTableDisplayRows(table, width);
      const allContextRows = getTableContextRows(table, width);
      // Lines that finish the last item of the previous page (v2.42): joined
      // to that item when the whole continued table is written as one.
      const continuation = joinPrevious ? allContextRows.filter((row) => row.__continues) : [];
      const contextRows = joinPrevious ? allContextRows.filter((row) => !row.__continues) : allContextRows;
      const headers = Array.from({ length: width }, (_, column) => {
        if (isDocumentForm) return "";
        const flat = String(table.headers?.[column] ?? "").trim();
        if (flat) return flat;
        const hierarchy = (table.header_rows ?? [])
          .map((row) => String(row?.[column] ?? "").trim())
          .filter(Boolean);
        if (hierarchy.length) return hierarchy.join(" / ");
        const structured = (table.header_cells ?? [])
          .filter((cell) => {
            const start = Number(cell.column) || 0;
            const span = Math.max(1, Number(cell.colspan) || 1);
            return column >= start && column < start + span && String(cell.text ?? "").trim();
          })
          .sort((left, right) => Number(left.row || 0) - Number(right.row || 0))
          .map((cell) => String(cell.text).trim());
        return structured.length ? [...new Set(structured)].join(" / ") : `Kolom ${column + 1}`;
      });
      const page = Number(table.source_page) || Number(pageNumber) || "";
      const tableIndex = Number(table.table_index) || index + 1;
      const source = table.export_source_name || sourceName || "";
      const extra = extraValues(table);
      const sourceContext = includeSourceColumns ? [source, page, tableIndex, ...extra] : extra;
      // v2.24: section rows go where they are printed (between items), as
      // on screen; a row without a position stays at the top.
      const orderedRows = [];
      const dataRowPosition = [];
      const placedContext = contextRows
        .map((row, order) => ({ row, order, at: Math.min(Math.max(0, Number(row.__beforeRow) || 0), rows.length) }))
        .sort((left, right) => left.at - right.at || left.order - right.order);
      let nextContext = 0;
      for (let rowIndex = 0; rowIndex <= rows.length; rowIndex += 1) {
        while (nextContext < placedContext.length && placedContext[nextContext].at === rowIndex) {
          orderedRows.push(placedContext[nextContext].row);
          nextContext += 1;
        }
        if (rowIndex < rows.length) {
          dataRowPosition[rowIndex] = orderedRows.length;
          orderedRows.push(rows[rowIndex]);
        }
      }
      const continuationCells = (Array.isArray(table.row_continuations) ? table.row_continuations : [])
        .map((entries, rowIndex) => ({
          rowIndex: dataRowPosition[rowIndex] ?? contextRows.length + rowIndex,
          columns: [...new Set((Array.isArray(entries) ? entries : [])
            .map((entry) => Number(entry?.column_index))
            .filter((column) => Number.isInteger(column) && column >= 0 && column < width))],
        }))
        .filter((entry) => entry.columns.length > 0);
      return {
        header: [
          ...headers,
          ...(includeSourceColumns ? ["Sumber file", "Halaman", "Tabel"] : []),
          ...extraColumns,
        ],
        rows: [...orderedRows,
          ...(Array.isArray(table.financial_summary_items) ? table.financial_summary_items.map((summary) => {
            const values = Array(width).fill("");
            const descriptionColumn = Math.max(0, headers.findIndex((header) => /description|particular|detail|keterangan/i.test(String(header ?? ""))));
            const amountColumnFound = headers.findIndex((header) => /^(?:amount|total|line total|grand total|balance|jumlah)$/i.test(String(header ?? "").trim()));
            const amountColumn = amountColumnFound >= 0 ? amountColumnFound : width - 1;
            values[descriptionColumn] = String(summary.label ?? "");
            values[amountColumn] = String(summary.value ?? "");
            return values;
          }) : []),
        ].map((row) => [
          ...Array.from({ length: width }, (_, column) => row[column] ?? ""),
          ...sourceContext,
        ]),
        continuationCells,
        multilineCells: table.multiline_cells === true,
        // v2.42: block row of each table row (for the Hitung formula columns).
        dataRows: dataRowPosition,
        continuation,
      };
    });
}

/** [table key, table row] for each block row that is a table row (v2.42, 🧮 Hitung). */
function hitungRowRefs(table, block) {
  const key = table?.hitung_key;
  if (!key || !block) return null;
  const refs = Array(block.rows.length).fill(null);
  (block.dataRows ?? []).forEach((position, row) => {
    if (Number.isInteger(position) && position < refs.length) refs[position] = [key, row];
  });
  return refs.some(Boolean) ? refs : null;
}

// v2.32: a value read from a document that starts like a spreadsheet formula
// (=HYPERLINK(...), +62 812..., @SUM, -Diskon) would run as a formula when the
// CSV or a pasted copy is opened in Excel. Such cells get a leading apostrophe,
// which Excel reads as "this is text". Plain numbers (-5.00, +12,5) are kept.
export function neutralizeSpreadsheetFormula(value) {
  const text = String(value ?? "");
  if (!/^[=+\-@\t\r]/.test(text)) return text;
  if (text === "-" || text === "+") return text;
  if (/^[+-]\s*[\d.,]+%?$/.test(text)) return text;
  return `'${text}`;
}

function encodeDelimitedRows(rows, delimiter) {
  return rows.map((row) => row.map((value) => {
    const text = neutralizeSpreadsheetFormula(value);
    return /["\r\n\t,;]/.test(text)
      ? `"${text.replaceAll('"', '""')}"`
      : text;
  }).join(delimiter)).join("\r\n");
}

export function serializeTablesForCopy({ tables, sourceName, pageNumber, extraColumns, extraValues } = {}) {
  return tableExportBlocks(tables, sourceName, pageNumber, extraColumns, extraValues, false)
    .map((block) => encodeDelimitedRows([block.header, ...block.rows], "\t"))
    .join("\r\n\r\n");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

// v2.32: values Excel would silently change when pasted: codes with leading
// zeros (0520700 -> 520700), numbers longer than 15 digits (a 16-digit NPWP
// loses its last digit), fractions/dates (1/2 -> 2-Jan), formula look-alikes.
export function keepAsTextInExcel(value) {
  const text = String(value ?? "").trim();
  if (!text) return false;
  if (/^0\d+$/.test(text)) return true;
  if (/^\d+$/.test(text) && text.replace(/^0+/, "").length > 15) return true;
  if (/^\d{1,4}\s*[/-]\s*\d{1,4}([/-]\d{1,4})?$/.test(text)) return true;
  return neutralizeSpreadsheetFormula(text) !== text;
}

export function serializeTablesForHtml(options = {}) {
  const { tables, sourceName, pageNumber, extraColumns, extraValues } = options;
  const blocks = tableExportBlocks(tables, sourceName, pageNumber, extraColumns, extraValues, false);
  if (blocks.length === 0) return "";
  const columnCount = Math.max(...blocks.map((block) => block.header.length));
  const normalizeCell = (value) => String(value ?? "").replace(/[\r\n\t]+/g, " ").replace(/\s{2,}/g, " ").trim();
  const columnWeights = Array.from({ length: columnCount }, (_, column) => {
    const lengths = blocks.flatMap((block) => [block.header, ...block.rows]
      .map((row) => normalizeCell(row[column]).length));
    return Math.max(10, Math.min(96, Math.max(0, ...lengths)));
  });
  // Excel may ignore <colgroup> sizing when rich HTML is pasted from a browser.
  // Repeat the requested width on each cell and avoid fixed table layout so the
  // pasted columns follow their contents instead of collapsing to narrow widths.
  const columnWidths = columnWeights.map((weight) => Math.max(80, Math.min(864, Math.round(weight * 9))));
  const totalTableWidth = columnWidths.reduce((sum, width) => sum + width, 0);
  const cellStyle = "border:1px solid #b8cbe5;padding:5px 8px;vertical-align:top;";
  const columns = columnWidths.map((width) => {
    // Excel's HTML clipboard importer understands mso-width-alt (1/256 of a
    // character unit) more consistently than CSS pixel widths alone.
    const excelWidth = Math.round(width / 7 * 256);
    return `<col width="${width}" style="width:${width}px;mso-width-source:userset;mso-width-alt:${excelWidth};">`;
  }).join("");
  const paddedCells = (row, tag, style, continuationColumns = new Set(), multilineSource = false) => Array.from({ length: columnCount }, (_, column) => {
    const rawValue = String(row[column] ?? "").replace(/\r\n?/g, "\n").replace(/\t/g, " ");
    const continuation = continuationColumns.has(column);
    // Tables flagged multiline_cells by the backend print several lines in one
    // source cell (address / detail boxes): keep them in ONE Excel cell.
    const sourceLines = multilineSource && rawValue.includes("\n");
    const preserveLineBreaks = continuation || sourceLines;
    const lineBreak = sourceLines && !continuation ? '<br style="mso-data-placement:same-cell">' : "<br>";
    const value = preserveLineBreaks ? rawValue.trim() : normalizeCell(rawValue);
    const width = columnWidths[column];
    const htmlValue = escapeHtml(value).replace(preserveLineBreaks ? /\n/g : /$^/g, lineBreak);
    const textFormat = keepAsTextInExcel(value) ? "mso-number-format:'\\@';" : "";
    return `<${tag} width="${width}" style="${style}${textFormat}${preserveLineBreaks ? "white-space:pre-line;" : ""}width:${width}px;min-width:${width}px;mso-width-source:userset;mso-width-alt:${Math.round(width / 7 * 256)};">${htmlValue}</${tag}>`;
  }).join("");
  const body = blocks.map(({ header, rows, continuationCells = [], multilineCells = false }, index) => {
    const spacer = index > 0
      ? `<tr><td colspan="${columnCount}" style="${cellStyle}height:8px;border:0;">&nbsp;</td></tr>`
      : "";
    const headerRow = `<tr>${paddedCells(header, "th", `${cellStyle}background-color:#edf3fb;font-weight:bold;`)}</tr>`;
    const continuationByRow = new Map(continuationCells.map((entry) => [
      Number(entry.rowIndex), new Set(entry.columns),
    ]));
    const dataRows = rows.map((row, rowIndex) => `<tr>${paddedCells(
      row,
      "td",
      `${cellStyle}white-space:normal;word-break:normal;overflow-wrap:normal;`,
      continuationByRow.get(rowIndex) ?? new Set(),
      multilineCells,
    )}</tr>`).join("");
    return `${spacer}${headerRow}${dataRows}`;
  }).join("");
  return `<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:x="urn:schemas-microsoft-com:office:excel"><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"><meta name="ProgId" content="Excel.Sheet"><style>table{width:${totalTableWidth}px;table-layout:auto;border-collapse:collapse;}td,th{mso-wrap-style: no-wrap;}</style></head><body><table border="1" cellspacing="0" cellpadding="4" style="width:${totalTableWidth}px;table-layout:auto;border-collapse:collapse;border:1px solid #b8cbe5;"><colgroup>${columns}</colgroup><tbody>${body}</tbody></table></body></html>`;
}

export function serializeTablesForCsv({
  tables, sourceName, pageNumber, extraColumns, extraValues, includeSourceColumns = true,
} = {}) {
  const content = tableExportBlocks(
    tables, sourceName, pageNumber, extraColumns, extraValues, includeSourceColumns,
  )
    .map((block) => encodeDelimitedRows([block.header, ...block.rows], ","))
    .join("\r\n\r\n");
  return content ? `\uFEFF${content}` : "";
}

export function addExcelCsvSeparatorDirective(csv, enabled = true) {
  if (!enabled || !csv) return csv;
  return csv.replace(/^\uFEFF/, "\uFEFFsep=,\r\n");
}

function copyRichHtmlWithSelection(html) {
  if (!html || !globalThis.document?.body || typeof document.execCommand !== "function") return false;
  const container = document.createElement("div");
  container.contentEditable = "true";
  container.setAttribute("aria-hidden", "true");
  container.style.position = "fixed";
  container.style.left = "-10000px";
  container.style.top = "0";
  container.style.width = "max-content";
  container.innerHTML = html;
  document.body.append(container);
  const selection = globalThis.getSelection?.();
  const range = document.createRange?.();
  if (!selection || !range) {
    container.remove();
    return false;
  }
  try {
    range.selectNodeContents(container);
    selection.removeAllRanges();
    selection.addRange(range);
    return Boolean(document.execCommand("copy"));
  } catch {
    return false;
  } finally {
    selection.removeAllRanges();
    container.remove();
  }
}

export async function copyTablesToClipboard(options = {}) {
  const text = serializeTablesForCopy(options);
  if (!text) throw new Error("Tidak ada tabel untuk disalin.");
  const html = serializeTablesForHtml(options);
  if (navigator.clipboard?.write && typeof ClipboardItem === "function") {
    try {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([html], { type: "text/html" }),
        "text/plain": new Blob([text], { type: "text/plain" }),
      })]);
      return;
    } catch {
      // Some browsers expose rich clipboard APIs but block HTML clipboard writes.
      // Try the browser's native rich-copy path before falling back to plain TSV.
    }
  }
  if (copyRichHtmlWithSelection(html)) return;
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const temporary = document.createElement("textarea");
  temporary.value = text;
  temporary.style.position = "fixed";
  temporary.style.opacity = "0";
  document.body.append(temporary);
  temporary.select();
  const copied = document.execCommand("copy");
  temporary.remove();
  if (!copied) throw new Error("Browser tidak mengizinkan penyalinan tabel.");
}

export function downloadTablesAsCsv({
  tables, sourceName, pageNumber, filename, extraColumns, extraValues,
  includeSourceColumns = true, excelSeparatorDirective = true,
} = {}) {
  const csv = serializeTablesForCsv({
    tables, sourceName, pageNumber, extraColumns, extraValues, includeSourceColumns,
  });
  if (!csv) throw new Error("Tidak ada tabel untuk diunduh.");
  // Excel on Windows commonly follows the system list separator instead of
  // recognizing comma-delimited UTF-8 CSV. This directive tells Excel to split
  // the file into columns while keeping the CSV payload itself RFC-style.
  const downloadContent = addExcelCsvSeparatorDirective(csv, excelSeparatorDirective);
  const blob = new Blob([downloadContent], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename || `${(sourceName || "docuflow").replace(/\.(pdf|docx|png|jpe?g)$/i, "")}.csv`;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function xmlEscape(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&apos;");
}

function excelColumnName(index) {
  let value = index + 1;
  let name = "";
  while (value > 0) {
    const remainder = (value - 1) % 26;
    name = String.fromCharCode(65 + remainder) + name;
    value = Math.floor((value - 1) / 26);
  }
  return name;
}

function crc32(bytes) {
  let crc = 0xffffffff;
  for (const byte of bytes) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit += 1) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function concatBytes(chunks) {
  const size = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const output = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    output.set(chunk, offset);
    offset += chunk.length;
  }
  return output;
}

function littleEndianRecord(byteLength, fields) {
  const bytes = new Uint8Array(byteLength);
  const view = new DataView(bytes.buffer);
  for (const [offset, type, value] of fields) view[type](offset, value, true);
  return bytes;
}

function createStoredZip(files) {
  const encoder = new TextEncoder();
  const localChunks = [];
  const centralChunks = [];
  let localOffset = 0;

  for (const [path, content] of files) {
    const name = encoder.encode(path);
    const data = encoder.encode(content);
    const checksum = crc32(data);
    const localHeader = littleEndianRecord(30, [
      [0, "setUint32", 0x04034b50], [4, "setUint16", 20], [6, "setUint16", 0x0800],
      [8, "setUint16", 0], [10, "setUint16", 0], [12, "setUint16", 0],
      [14, "setUint32", checksum], [18, "setUint32", data.length], [22, "setUint32", data.length],
      [26, "setUint16", name.length], [28, "setUint16", 0],
    ]);
    localChunks.push(localHeader, name, data);

    const centralHeader = littleEndianRecord(46, [
      [0, "setUint32", 0x02014b50], [4, "setUint16", 20], [6, "setUint16", 20],
      [8, "setUint16", 0x0800], [10, "setUint16", 0], [12, "setUint16", 0],
      [14, "setUint16", 0], [16, "setUint32", checksum], [20, "setUint32", data.length],
      [24, "setUint32", data.length], [28, "setUint16", name.length], [30, "setUint16", 0],
      [32, "setUint16", 0], [34, "setUint16", 0], [36, "setUint32", 0],
      [38, "setUint32", 0], [42, "setUint32", localOffset],
    ]);
    centralChunks.push(centralHeader, name);
    localOffset += localHeader.length + name.length + data.length;
  }

  const centralDirectory = concatBytes(centralChunks);
  const endRecord = littleEndianRecord(22, [
    [0, "setUint32", 0x06054b50], [4, "setUint16", 0], [6, "setUint16", 0],
    [8, "setUint16", files.length], [10, "setUint16", files.length],
    [12, "setUint32", centralDirectory.length], [16, "setUint32", localOffset], [20, "setUint16", 0],
  ]);
  return concatBytes([...localChunks, centralDirectory, endRecord]);
}

function buildWorkbookXml() {
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
    `<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="DocuFlow" sheetId="1" r:id="rId1"/></sheets></workbook>`;
}

const xlsxStylesXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
  `<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">` +
  `<numFmts count="5"><numFmt numFmtId="164" formatCode="#,##0"/><numFmt numFmtId="165" formatCode="#,##0.0"/>` +
  `<numFmt numFmtId="166" formatCode="#,##0.00"/><numFmt numFmtId="167" formatCode="#,##0.000"/><numFmt numFmtId="168" formatCode="#,##0.0000"/></numFmts>` +
  `<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FF17365D"/><sz val="11"/><name val="Calibri"/></font></fonts>` +
  `<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFEAF2FC"/><bgColor indexed="64"/></patternFill></fill></fills>` +
  `<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border>` +
  `<left style="thin"><color rgb="FFB8CBE5"/></left><right style="thin"><color rgb="FFB8CBE5"/></right>` +
  `<top style="thin"><color rgb="FFB8CBE5"/></top><bottom style="thin"><color rgb="FFB8CBE5"/></bottom><diagonal/>` +
  `</border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>` +
  `<cellXfs count="8"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>` +
  `<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>` +
  `<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>` +
  [164, 165, 166, 167, 168].map((format) =>
    `<xf numFmtId="${format}" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="top"/></xf>`).join("") +
  `</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`;

const CURRENCY_PREFIX = /^(?:rp\.?|idr|usd|sgd|eur|us\$|s\$|\$|€)\s*/i;
const ID_THOUSANDS = /^-?\d{1,3}(?:\.\d{3})+(?:,\d+)?$/;
const EN_THOUSANDS = /^-?\d{1,3}(?:,\d{3})+(?:\.\d+)?$/;
const ID_DECIMAL = /^-?\d+,\d+$/;
const EN_DECIMAL = /^-?\d+\.\d+$/;
const PLAIN_INT = /^-?[1-9]\d*$|^0$/;

const SPACE_GROUPED = /^-?\d{1,3}(?:[ \u00a0\u202f]\d{3})+[.,]\d{2}$/;

function numericText(value) {
  const text = String(value ?? "").replace(/\s+/g, " ").trim().replace(CURRENCY_PREFIX, "").trim();
  // "11 507,00": space-grouped thousands always carry decimals in our detector.
  return SPACE_GROUPED.test(text) ? text.replace(/[ \u00a0\u202f]/g, "") : text;
}

/**
 * Decide per column whether values can be typed as numbers without guessing.
 * Mirrors backend/engine/layout_xlsx.py: one separator convention per column,
 * any text value keeps the column as text, leading-zero codes stay text, and
 * single-group values such as "1.250" stay text unless the column votes.
 */
function numericValueVote(text) {
  if (ID_THOUSANDS.test(text) && ((text.match(/\./g) || []).length > 1 || text.includes(","))) return "id";
  if (EN_THOUSANDS.test(text) && ((text.match(/,/g) || []).length > 1 || text.includes("."))) return "en";
  if (ID_DECIMAL.test(text) && text.split(",")[1].length !== 3) return "id";
  if (EN_DECIMAL.test(text) && text.split(".")[1].length !== 3) return "en";
  return null;
}

/** Separator convention of a whole export, only when every unambiguous clue agrees. */
export function numericDocumentConvention(rows) {
  let id = 0;
  let en = 0;
  for (const row of rows) {
    for (const value of Array.isArray(row) ? row : []) {
      const vote = numericValueVote(numericText(value));
      if (vote === "id") id += 1;
      if (vote === "en") en += 1;
    }
  }
  if (id && !en) return "id";
  if (en && !id) return "en";
  return null;
}

export function numericColumnConvention(values, documentDefault = null) {
  let idVotes = 0;
  let enVotes = 0;
  let numeric = 0;
  let nonempty = 0;
  let ambiguous = 0;
  for (const raw of values) {
    const text = numericText(raw);
    if (!text) continue;
    nonempty += 1;
    const vote = numericValueVote(text);
    if (vote === "id") { idVotes += 1; numeric += 1; }
    else if (vote === "en") { enVotes += 1; numeric += 1; }
    else if (PLAIN_INT.test(text)) { numeric += 1; }
    else if (ID_THOUSANDS.test(text) || EN_THOUSANDS.test(text) || EN_DECIMAL.test(text)) { numeric += 1; ambiguous += 1; }
    else return null;
  }
  if (!nonempty || numeric < nonempty || (idVotes && enVotes)) return null;
  if (idVotes) return "id";
  if (enVotes) return "en";
  if (ambiguous) return documentDefault === "id" || documentDefault === "en" ? documentDefault : null;
  return "plain";
}

export function parseNumericCell(value, convention) {
  const text = numericText(value);
  if (!text || !convention) return null;
  const normalized = convention === "id" ? text.replaceAll(".", "").replace(",", ".")
    : convention === "en" ? text.replaceAll(",", "") : text;
  const number = Number(normalized);
  if (!Number.isFinite(number)) return null;
  const decimals = normalized.includes(".") ? normalized.split(".")[1].length : 0;
  return { number, decimals: Math.min(4, decimals) };
}

export function buildXlsxWorkbook({
  tables, sourceName, pageNumber, extraColumns, extraValues, includeSourceColumns = true,
} = {}) {
  const blocks = tableExportBlocks(tables, sourceName, pageNumber, extraColumns, extraValues, includeSourceColumns);
  if (blocks.length === 0) return null;
  const columnCount = Math.max(1, ...blocks.map((block) => Math.max(block.header.length, ...block.rows.map((row) => row.length))));
  const allRows = [];
  const documentConvention = numericDocumentConvention(blocks.flatMap((block) => block.rows));
  blocks.forEach((block, blockIndex) => {
    if (blockIndex > 0) allRows.push(null);
    allRows.push({ values: block.header, style: 1 });
    const conventions = Array.from({ length: block.header.length }, (_, column) =>
      numericColumnConvention(block.rows.map((row) => row[column]), documentConvention));
    block.rows.forEach((values) => allRows.push({ values, style: 2, conventions }));
  });
  const widths = Array.from({ length: columnCount }, (_, column) => {
    const longest = allRows.reduce((max, row) => {
      if (!row) return max;
      const text = String(row.values[column] ?? "");
      return Math.max(max, ...text.split(/\r?\n/).map((line) => line.length));
    }, 0);
    return Math.max(10, Math.min(60, longest + 2));
  });
  const columnsXml = widths.map((width, index) =>
    `<col min="${index + 1}" max="${index + 1}" width="${width}" customWidth="1"/>`
  ).join("");
  let excelRow = 0;
  const rowsXml = allRows.map((row) => {
    excelRow += 1;
    if (!row) return `<row r="${excelRow}"/>`;
    const cells = Array.from({ length: columnCount }, (_, column) => {
      const address = `${excelColumnName(column)}${excelRow}`;
      const parsed = row.conventions ? parseNumericCell(row.values[column], row.conventions[column]) : null;
      if (parsed) return `<c r="${address}" s="${3 + parsed.decimals}"><v>${parsed.number}</v></c>`;
      const value = xmlEscape(row.values[column] ?? "");
      return `<c r="${address}" s="${row.style}" t="inlineStr"><is><t xml:space="preserve">${value}</t></is></c>`;
    }).join("");
    return `<row r="${excelRow}">${cells}</row>`;
  }).join("");
  const finalRef = `${excelColumnName(columnCount - 1)}${Math.max(1, excelRow)}`;
  const worksheetXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
    `<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><dimension ref="A1:${finalRef}"/>` +
    `<sheetViews><sheetView showGridLines="0" workbookViewId="0"/></sheetViews><sheetFormatPr defaultRowHeight="18"/>` +
    `<cols>${columnsXml}</cols><sheetData>${rowsXml}</sheetData><pageMargins left="0.25" right="0.25" top="0.5" bottom="0.5" header="0.2" footer="0.2"/>` +
    `</worksheet>`;
  const contentTypesXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
    `<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">` +
    `<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>` +
    `<Default Extension="xml" ContentType="application/xml"/>` +
    `<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>` +
    `<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>` +
    `<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>` +
    `</Types>`;
  const packageRelsXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
    `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`;
  const workbookRelsXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>` +
    `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">` +
    `<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>` +
    `<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>` +
    `</Relationships>`;
  const files = [
    ["[Content_Types].xml", contentTypesXml],
    ["_rels/.rels", packageRelsXml],
    ["xl/workbook.xml", buildWorkbookXml()],
    ["xl/_rels/workbook.xml.rels", workbookRelsXml],
    ["xl/styles.xml", xlsxStylesXml],
    ["xl/worksheets/sheet1.xml", worksheetXml],
  ];
  return createStoredZip(files);
}

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

/**
 * Download an Excel workbook that mirrors the PDF layout (merged headers,
 * source column widths, tables in their page positions) plus one clean,
 * filterable data sheet per table with real numbers. Falls back to the
 * in-browser workbook if the server export is unavailable.
 * Resolves to "layout" or "fallback".
 */
export async function downloadLayoutXlsx({ tables, sourceName, pageNumber, filename, infoBoxes = [], checks = [] } = {}) {
  const sourceTables = (Array.isArray(tables) ? tables : []).filter((table) => isSourceDataTable(table));
  if (sourceTables.length === 0) throw new Error("Tidak ada tabel untuk diunduh.");
  const name = filename || `${(sourceName || "docuflow").replace(/\.(pdf|docx|png|jpe?g)$/i, "")}.xlsx`;
  try {
    const { exportLayoutWorkbook } = await import("./api.js");
    const blob = await exportLayoutWorkbook({
      sourceName,
      filename: name,
      pages: [{ page_number: Number(pageNumber) || 1, tables: sourceTables, document_info_boxes: infoBoxes }],
      checks,
    });
    triggerBlobDownload(blob, name);
    return "layout";
  } catch (error) {
    console.warn("Ekspor Excel tata letak gagal, memakai ekspor lokal:", error);
    downloadTablesAsXlsx({ tables: sourceTables, sourceName, pageNumber, filename: name, includeSourceColumns: false });
    return "fallback";
  }
}

export function downloadTablesAsXlsx({
  tables, sourceName, pageNumber, filename, extraColumns, extraValues,
  includeSourceColumns = true,
} = {}) {
  const xlsx = buildXlsxWorkbook({ tables, sourceName, pageNumber, extraColumns, extraValues, includeSourceColumns });
  if (!xlsx) throw new Error("Tidak ada tabel untuk diunduh.");
  const blob = new Blob([xlsx], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename || `${(sourceName || "docuflow").replace(/\.(pdf|docx|png|jpe?g)$/i, "")}.xlsx`;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

// ------------------------------------------------------------- export all ---

const SHEET_NAME_RESERVED = new Set(["daftar isi", "history"]);

/** Excel-safe, unique sheet names (31 chars, no []:*?/\ , never "Daftar Isi"). */
export function assignSheetNames(wanted) {
  const used = new Set([...SHEET_NAME_RESERVED]);
  return wanted.map((value, index) => {
    let base = String(value ?? "").replace(/[\[\]:*?/\\]/g, " ").replace(/\s+/g, " ").trim()
      .replace(/^'+|'+$/g, "").trim();
    if (!base) base = `Sheet ${index + 1}`;
    base = base.slice(0, 31).trim();
    let name = base;
    let counter = 2;
    while (used.has(name.toLocaleLowerCase())) {
      const suffix = ` (${counter})`;
      name = `${base.slice(0, 31 - suffix.length).trim()}${suffix}`;
      counter += 1;
    }
    used.add(name.toLocaleLowerCase());
    return name;
  });
}

export function orderedSourceTables(tables) {
  return (Array.isArray(tables) ? tables : [])
    .filter((table) => isSourceDataTable(table) && Array.isArray(table?.rows))
    .sort(compareSourcePosition);
}

function pageExportNote(page) {
  const status = String(page?.table_extraction_status ?? "");
  if (status === "ocr_failed") return "OCR gagal";
  if (status === "rotated_page") return "halaman terputar, putar lalu upload ulang";
  if (status === "blank_page") return "halaman kosong";
  if (status === "detection_error" || status === "extraction_error") return "ekstraksi gagal";
  return "tidak ada tabel terdeteksi";
}

function exportBlock(table, index, pageNumber, sourceName, { withPage = false } = {}) {
  const [block] = tableExportBlocks([table], sourceName, pageNumber, [], () => [], false);
  if (!block) return null;
  const title = getTableTitle(table);
  const label = formatTableLabel(table, index);
  const sourceNote = {
    document: "judul tercetak di dokumen",
    continued: `tabel lanjutan; judul dari halaman ${title.page ?? "sebelumnya"}`,
    columns: "tanpa judul tercetak; nama dari kolom",
    user: "nama diubah manual",
  }[title.source] ?? "";
  return {
    title: withPage ? `Hal. ${pageNumber} · ${label}` : label,
    subtitle: [
      withPage ? "" : `Halaman ${pageNumber}`,
      `${block.rows.length} baris`,
      sourceNote,
    ].filter(Boolean).join(" · "),
    page_number: Number(pageNumber) || null,
    table_number: index + 1,
    header: block.header.map((value) => String(value ?? "")),
    rows: block.rows.map((row) => (Array.isArray(row) ? row : []).map((value) => String(value ?? ""))),
    ...(hitungRowRefs(table, block) ? { row_refs: hitungRowRefs(table, block) } : {}),
  };
}

/**
 * Tables that continue over several pages (backend ``continuation_group``),
 * keyed by group id, members in page order. Only complete chains count: a
 * group whose members are missing (for example a partial page selection) is
 * exported page by page as before.
 */
function continuationGroups(pages) {
  const groups = new Map();
  for (const page of pages) {
    for (const table of orderedSourceTables(page?.tables)) {
      const group = table?.continuation_group;
      if (!group?.id) continue;
      if (!groups.has(group.id)) groups.set(group.id, []);
      groups.get(group.id).push({ table, pageNumber: Number(page?.page_number) || 0 });
    }
  }
  for (const [id, members] of [...groups]) {
    members.sort((a, b) => Number(a.table.continuation_group.position) - Number(b.table.continuation_group.position));
    const complete = members.length >= 2
      && members.length === Number(members[0].table.continuation_group.count)
      && members.every((member, position) => Number(member.table.continuation_group.position) === position);
    if (!complete) groups.delete(id);
  }
  return groups;
}

/** One export block for a table continued over several pages: header once, rows in page order. */
function continuedExportBlock(members, index, sourceName, { withPage = false } = {}) {
  const first = exportBlock(members[0].table, index, members[0].pageNumber, sourceName);
  if (!first) return null;
  const width = first.header.length;
  const rows = [...first.rows];
  const refs = [...(first.row_refs ?? Array(first.rows.length).fill(null))];
  const [firstBlock] = tableExportBlocks([members[0].table], sourceName, members[0].pageNumber, [], () => [], false);
  let lastItem = Math.max(-1, ...(firstBlock?.dataRows ?? []).filter(Number.isInteger));
  // The end of a description printed on the next page goes to its own item.
  const finishLastItem = (values) => {
    if (lastItem < 0) return false;
    rows[lastItem] = rows[lastItem].slice();
    values.forEach((value, column) => {
      const text = String(value ?? "").trim();
      if (text && column < width) rows[lastItem][column] = [rows[lastItem][column], text].filter(Boolean).join(" ");
    });
    return true;
  };
  for (const member of members.slice(1)) {
    const [block] = tableExportBlocks([member.table], sourceName, member.pageNumber, [], () => [], false, { joinPrevious: true });
    if (!block) continue;
    let memberRows = block.rows.map((row) => (Array.isArray(row) ? row : []).map((value) => String(value ?? "")));
    let memberRefs = hitungRowRefs(member.table, block) ?? Array(memberRows.length).fill(null);
    let dataRows = (block.dataRows ?? []).filter(Number.isInteger);
    if (block.continuation.length && !block.continuation.map(finishLastItem).every(Boolean)) {
      memberRows = [...block.continuation.map((row) => row.map((value) => String(value ?? ""))), ...memberRows];
      memberRefs = [...block.continuation.map(() => null), ...memberRefs];
      dataRows = dataRows.map((row) => row + block.continuation.length);
    }
    if (member.table.continues_previous_row && dataRows.length && finishLastItem(memberRows[dataRows[0]])) {
      // This page holds nothing but the end of that item.
      const [only] = dataRows;
      memberRows = memberRows.filter((_row, position) => position !== only);
      memberRefs = memberRefs.filter((_ref, position) => position !== only);
      dataRows = dataRows.slice(1).map((row) => row - 1);
    }
    const offset = rows.length;
    memberRows.forEach((values) => {
      while (values.length < width) values.push("");
      rows.push(values);
    });
    refs.push(...memberRefs);
    if (dataRows.length) lastItem = offset + Math.max(...dataRows);
  }
  const firstPage = members[0].pageNumber;
  const lastPage = members[members.length - 1].pageNumber;
  const label = formatTableLabel(members[0].table, index);
  return {
    ...first,
    title: withPage ? `Hal. ${firstPage}–${lastPage} · ${label}` : label,
    subtitle: [
      withPage ? "" : `Halaman ${firstPage}–${lastPage}`,
      `${rows.length} baris`,
      `satu tabel bersambung di ${members.length} halaman`,
    ].filter(Boolean).join(" · "),
    rows,
    page_numbers: members.map((member) => member.pageNumber),
    ...(refs.some(Boolean) ? { row_refs: refs } : { row_refs: undefined }),
  };
}

/** Blocks of one page: a continued table appears once, on its first page. */
function pageExportBlocks(page, groups, sourceName, options = {}) {
  const pageNumber = Number(page?.page_number) || 0;
  const blocks = [];
  const continuedFrom = [];
  orderedSourceTables(page?.tables).forEach((table, index) => {
    const group = table?.continuation_group;
    const members = group?.id ? groups.get(group.id) : null;
    if (members && Number(group.position) > 0) {
      continuedFrom.push(members[0].pageNumber);
      return;
    }
    const block = members
      ? continuedExportBlock(members, index, sourceName, options)
      : exportBlock(table, index, pageNumber, sourceName, options);
    if (block) blocks.push(block);
  });
  return { blocks, continuedFrom };
}

/**
 * Everything extracted, organised for one workbook.
 * mode "pages": one sheet per page that has tables (Single PDF).
 * mode "documents": one sheet per document, all its pages' tables (Multi-document).
 * documents: [{ name, status?, pages: [{ page_number, tables, table_extraction_status }] }]
 */
export function buildExportBook({ mode = "pages", documents = [] } = {}) {
  const sheets = [];
  const contents = [];
  const docs = (Array.isArray(documents) ? documents : []).filter(Boolean);
  if (mode === "pages") {
    const doc = docs[0] ?? { name: "dokumen", pages: [] };
    const pages = [...(doc.pages ?? [])].sort((a, b) => Number(a?.page_number) - Number(b?.page_number));
    const groups = continuationGroups(pages);
    for (const page of pages) {
      const pageNumber = Number(page?.page_number) || 0;
      const { blocks, continuedFrom } = pageExportBlocks(page, groups, doc.name);
      const rowCount = blocks.reduce((sum, block) => sum + block.rows.length, 0);
      const continuedNote = continuedFrom.length ? `lanjutan tabel dari Halaman ${continuedFrom[0]}` : "";
      if (!blocks.length) {
        contents.push({
          sheet: null, label: `Halaman ${pageNumber}`, tables: 0, rows: 0,
          note: continuedNote || pageExportNote(page),
        });
        continue;
      }
      const lastPage = Math.max(pageNumber, ...blocks.flatMap((block) => block.page_numbers ?? []));
      const span = lastPage > pageNumber ? `${pageNumber}-${lastPage}` : `${pageNumber}`;
      sheets.push({
        wanted: `Halaman ${span}`,
        heading: `Halaman ${span} — ${doc.name}`,
        info: `${blocks.length} tabel · ${rowCount} baris`,
        blocks,
      });
      contents.push({ sheet: sheets.length - 1, label: `Halaman ${span}`, tables: blocks.length, rows: rowCount, note: continuedNote });
    }
  } else {
    for (const doc of docs) {
      const pages = [...(doc.pages ?? [])].sort((a, b) => Number(a?.page_number) - Number(b?.page_number));
      const groups = continuationGroups(pages);
      const blocks = pages.flatMap((page) => pageExportBlocks(page, groups, doc.name, { withPage: true }).blocks);
      const rowCount = blocks.reduce((sum, block) => sum + block.rows.length, 0);
      const note = blocks.length ? "" : (doc.status === "failed" ? "ekstraksi gagal" : "tidak ada tabel terdeteksi");
      sheets.push({
        wanted: String(doc.name ?? "").replace(/\.(pdf|docx|png|jpe?g)$/i, ""),
        heading: String(doc.name ?? "dokumen"),
        info: `${pages.length} halaman · ${blocks.length} tabel · ${rowCount} baris${note ? ` · ${note}` : ""}`,
        blocks,
      });
      contents.push({ sheet: sheets.length - 1, label: String(doc.name ?? "dokumen"), pages: pages.length, tables: blocks.length, rows: rowCount, note });
    }
  }
  const names = assignSheetNames(sheets.map((sheet) => sheet.wanted));
  const namedSheets = sheets.map(({ wanted: _wanted, ...sheet }, index) => ({ name: names[index], ...sheet }));
  return {
    mode,
    sheets: namedSheets,
    contents: contents.map((entry) => ({ ...entry, sheet: entry.sheet === null ? null : names[entry.sheet] })),
  };
}

/** CSV text of one sheet of the book: the same blocks, one after another. */
export function serializeBookSheetCsv(sheet) {
  const lines = [[sheet?.heading ?? ""], [sheet?.info ?? ""], []];
  for (const block of sheet?.blocks ?? []) {
    lines.push([block.title], [block.subtitle], block.header, ...block.rows, [], []);
  }
  return `﻿sep=,\r\n${encodeDelimitedRows(lines, ",")}`;
}

function bookContentsCsv(book) {
  const documentsMode = book?.mode === "documents";
  const header = documentsMode
    ? ["Dokumen", "File CSV", "Halaman", "Tabel", "Baris", "Catatan"]
    : ["Halaman", "File CSV", "Tabel", "Baris", "Catatan"];
  const rows = (book?.contents ?? []).map((entry) => (documentsMode
    ? [entry.label, entry.sheet ? `${entry.sheet}.csv` : "", entry.pages ?? "", entry.tables, entry.rows, entry.note]
    : [entry.label, entry.sheet ? `${entry.sheet}.csv` : "", entry.tables, entry.rows, entry.note]));
  return `﻿sep=,\r\n${encodeDelimitedRows([header, ...rows], ",")}`;
}

/**
 * Download the whole book. "xlsx": one workbook from the server (contents
 * sheet + one sheet per page/document). "csv": one CSV per sheet; a single
 * sheet downloads as a .csv, several as a .zip with a contents CSV.
 * Resolves to a short description of what was downloaded.
 */
export async function downloadExportBook({ book, format = "xlsx", baseName = "docuflow", sourceName } = {}) {
  const sheets = book?.sheets ?? [];
  if (!sheets.some((sheet) => (sheet.blocks ?? []).length)) throw new Error("Tidak ada tabel untuk diekspor.");
  if (format === "csv") {
    if (sheets.length === 1) {
      const blob = new Blob([serializeBookSheetCsv(sheets[0])], { type: "text/csv;charset=utf-8" });
      triggerBlobDownload(blob, `${baseName}.csv`);
      return "1 file CSV";
    }
    const files = [["Daftar Isi.csv", bookContentsCsv(book)], ...sheets.map((sheet) => [`${sheet.name}.csv`, serializeBookSheetCsv(sheet)])];
    triggerBlobDownload(new Blob([createStoredZip(files)], { type: "application/zip" }), `${baseName}.zip`);
    return `ZIP berisi ${sheets.length} file CSV`;
  }
  const { exportBookWorkbook } = await import("./api.js");
  const blob = await exportBookWorkbook({ book, filename: `${baseName}.xlsx`, sourceName });
  triggerBlobDownload(blob, `${baseName}.xlsx`);
  const checks = Array.isArray(book?.checks) ? book.checks.length : 0;
  return `Excel dengan ${sheets.length} sheet${checks ? ` + Pengecekan (${checks} cek)` : ""}`;
}
