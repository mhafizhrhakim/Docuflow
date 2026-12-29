/**
 * v2.42 Selecting a block of table cells with the mouse: drag from cell to
 * cell, or click one and Shift + click another. The block is marked and a
 * small bar next to it offers "Gabungkan" and "Salin". In the header the block
 * becomes one label over several columns, and "Pisahkan" undoes that.
 *
 * Dragging inside one cell still selects its text, a click still shows the
 * cell in the PDF, and a double click still edits it.
 */

import { followCellDrag, scrollParent } from "./cell-drag.js";
import { expandRange, rangeBetween, rangeSize } from "./cell-merge.js";
import { formatNumber, readItem } from "./hitung-formula.js";

// ---- the selected block of cells --------------------------------------------

/** { container, table, kind, anchor, focus, range } of the block shown now. */
let current = null;
/** The last cell clicked, where a Shift + click starts from. */
let lastClick = null;
let bar = null;
let swallowClick = false;
let handlers = null;
/** container -> how the table editor reads a cell of it. */
const attached = new WeakMap();

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const positionOf = (context) => (context.kind === "header"
  ? { row: context.headerRow, column: context.columnIndex }
  : { row: context.rowIndex, column: context.columnIndex });

function headerSpans(table) {
  return (Array.isArray(table?.header_cells) ? table.header_cells : []).map((cell) => ({
    row: Number(cell?.row) || 0,
    column: Number(cell?.column) || 0,
    rowspan: Math.max(1, Number(cell?.rowspan) || 1),
    colspan: Math.max(1, Number(cell?.colspan) || 1),
  }));
}

const spansOf = (table, kind) => (kind === "header" ? headerSpans(table) : []);

/** The elements of a block that are on screen. */
function cellsIn({ container, table, kind, range }) {
  const blocks = [...container.querySelectorAll(".extracted-table-block")].filter((block) => block.__docuflowTable === table);
  const selector = kind === "header" ? "thead th[data-source-column]" : "tbody tr[data-row-index] > td[data-column-index]";
  return blocks.flatMap((block) => [...block.querySelectorAll(selector)]).filter((cell) => {
    const row = Number(kind === "header" ? cell.dataset.headerRow : cell.parentElement.dataset.rowIndex);
    const column = Number(kind === "header" ? cell.dataset.sourceColumn : cell.dataset.columnIndex);
    return row <= range.row1 && row + cell.rowSpan - 1 >= range.row0
      && column <= range.column1 && column + cell.colSpan - 1 >= range.column0;
  });
}

function clearHighlight() {
  document.querySelectorAll(".is-cell-selected").forEach((cell) => {
    cell.classList.remove("is-cell-selected", "is-edge-top", "is-edge-bottom", "is-edge-left", "is-edge-right");
  });
}

function highlight() {
  clearHighlight();
  if (!current) return [];
  const { range, kind } = current;
  const cells = cellsIn(current);
  cells.forEach((cell) => {
    const row = Number(kind === "header" ? cell.dataset.headerRow : cell.parentElement.dataset.rowIndex);
    const column = Number(kind === "header" ? cell.dataset.sourceColumn : cell.dataset.columnIndex);
    cell.classList.add("is-cell-selected");
    cell.classList.toggle("is-edge-top", row <= range.row0);
    cell.classList.toggle("is-edge-bottom", row + cell.rowSpan - 1 >= range.row1);
    cell.classList.toggle("is-edge-left", column <= range.column0);
    cell.classList.toggle("is-edge-right", column + cell.colSpan - 1 >= range.column1);
  });
  return cells;
}

export function clearCellSelection() {
  current = null;
  clearHighlight();
  bar?.remove();
  bar = null;
}

/** The block selected in this table, or null. */
export function selectedBlock(container, table) {
  return current && current.container === container && current.table === table ? current : null;
}

const textAt = (table, row, column) => String(table?.rows?.[row]?.[column] ?? "").trim();

function blockTexts({ table, kind, range }) {
  const rows = [];
  for (let row = range.row0; row <= range.row1; row += 1) {
    const line = [];
    for (let column = range.column0; column <= range.column1; column += 1) {
      line.push(kind === "header" ? String(table.header_rows?.[row]?.[column] ?? table.headers?.[column] ?? "").trim() : textAt(table, row, column));
    }
    rows.push(line);
  }
  return rows;
}

function totalText(texts) {
  const numbers = texts.flat().map((text) => readItem({ text })).filter((item) => item.number !== null);
  if (numbers.length < 2) return "";
  const total = Math.round(numbers.reduce((sum, item) => sum + item.number, 0) * 1e9) / 1e9;
  const decimals = Math.max(...numbers.map((item) => item.decimals));
  return `Jumlah ${formatNumber(total, decimals)} (${numbers.length} angka)`;
}

function placeBar(cells) {
  if (!bar || !cells.length) return;
  const boxes = cells.map((cell) => cell.getBoundingClientRect());
  const frame = scrollParent(cells[0])?.getBoundingClientRect?.();
  const top = Math.min(...boxes.map((box) => box.top));
  const bottom = Math.max(...boxes.map((box) => box.bottom));
  const left = Math.min(...boxes.map((box) => box.left));
  const lowest = Math.min(window.innerHeight, frame ? frame.bottom : window.innerHeight);
  const highest = Math.max(0, frame ? frame.top : 0);
  const height = bar.offsetHeight;
  let y = bottom + 6;
  if (y + height > lowest) y = top - height - 6;
  if (y < highest) y = Math.max(highest + 6, lowest - height - 10);
  bar.style.top = `${Math.round(Math.max(8, Math.min(y, window.innerHeight - height - 8)))}px`;
  bar.style.left = `${Math.round(Math.max(8, Math.min(left, window.innerWidth - bar.offsetWidth - 8)))}px`;
}

function showBar(cells) {
  bar?.remove();
  bar = null;
  if (!current || !cells.length) return;
  const { range, kind, table } = current;
  const rows = range.row1 - range.row0 + 1;
  const columns = range.column1 - range.column0 + 1;
  const spans = spansOf(table, kind).filter((span) => span.rowspan * span.colspan > 1
    && span.row >= range.row0 && span.row <= range.row1 && span.column >= range.column0 && span.column <= range.column1);
  bar = element("div", "cell-select-bar");
  bar.setAttribute("role", "toolbar");
  bar.setAttribute("aria-label", "Sel terpilih");
  const info = element("span", "cell-select-info", `${rows} baris × ${columns} kolom`);
  const total = kind === "cell" ? totalText(blockTexts(current)) : "";
  if (total) info.append(element("strong", null, total));
  const button = (text, className, title, action) => {
    const node = element("button", className, text);
    node.type = "button";
    node.title = title;
    node.addEventListener("mousedown", (event) => event.preventDefault());
    node.addEventListener("click", action);
    return node;
  };
  bar.append(info);
  const whole = spans.length === 1 && spans[0].rowspan === rows && spans[0].colspan === columns;
  if (!whole) {
    bar.append(kind === "header"
      ? button("Gabung header", "cell-select-merge", "Jadikan satu judul di atas beberapa kolom atau baris. Bisa diurungkan atau dipisahkan lagi.",
        () => handlers.merge(current))
      : button(`Gabungkan ${rows * columns} sel`, "cell-select-merge", "Satukan isi semua sel ini. Baris yang jadi kosong ikut hilang; bisa diurungkan dengan Ctrl+Z.",
        () => handlers.merge(current)));
  }
  if (spans.length) {
    bar.append(button("Pisahkan", "cell-select-action", "Pisahkan judul gabungan di pilihan ini",
      () => handlers.split(current, spans)));
  }
  bar.append(
    button("Salin", "cell-select-action", "Salin sel terpilih (Ctrl+C)", () => { void copyBlock(); }),
    button("✕", "cell-select-close", "Batal pilih (Esc)", clearCellSelection),
  );
  document.body.append(bar);
  placeBar(cells);
}

function paint({ withBar = true } = {}) {
  const cells = highlight();
  if (withBar) showBar(cells);
  else { bar?.remove(); bar = null; }
}

function select(container, context, anchor, { withBar = true } = {}) {
  const range = expandRange(rangeBetween(anchor, positionOf(context)), spansOf(context.table, context.kind));
  current = { container, table: context.table, kind: context.kind, anchor, focus: positionOf(context), range };
  globalThis.getSelection?.()?.removeAllRanges();
  paint({ withBar });
}

// ---- copy ----------------------------------------------------------------------

const escapeHtml = (value) => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

/** Text and HTML of the block, as Excel and Word take them. */
export function blockForClipboard(block) {
  const texts = blockTexts(block);
  // A value read from a document must not start a formula where it is pasted.
  const safe = (value) => (/^[=+\-@]/.test(value) && !/^[+-]\s*[\d.,]+%?$/.test(value) && !/^[+-]$/.test(value) ? `'${value}` : value);
  const plain = texts.map((row) => row.map((value) => {
    const text = safe(value);
    return /["\n\t]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  }).join("\t")).join("\r\n");
  const covered = new Set();
  const spans = new Map();
  spansOf(block.table, block.kind).forEach((span) => {
    spans.set(`${span.row}:${span.column}`, span);
    for (let r = 0; r < span.rowspan; r += 1) for (let c = 0; c < span.colspan; c += 1) if (r || c) covered.add(`${span.row + r}:${span.column + c}`);
  });
  const html = `<table>${texts.map((row, r) => `<tr>${row.map((value, c) => {
    const key = `${block.range.row0 + r}:${block.range.column0 + c}`;
    if (covered.has(key)) return "";
    const span = spans.get(key);
    const size = span ? `${span.rowspan > 1 ? ` rowspan="${span.rowspan}"` : ""}${span.colspan > 1 ? ` colspan="${span.colspan}"` : ""}` : "";
    const asText = /^0\d+$/.test(value) || safe(value) !== value ? " style=\"mso-number-format:'\\@'\"" : "";
    return `<td${size}${asText}>${escapeHtml(value).replaceAll("\n", '<br style="mso-data-placement:same-cell">')}</td>`;
  }).join("")}</tr>`).join("")}</table>`;
  return { plain, html };
}

async function copyBlock() {
  if (!current) return;
  const { plain, html } = blockForClipboard(current);
  const count = rangeSize(current.range);
  try {
    if (navigator.clipboard?.write && typeof ClipboardItem === "function") {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([html], { type: "text/html" }),
        "text/plain": new Blob([plain], { type: "text/plain" }),
      })]);
    } else await navigator.clipboard.writeText(plain);
    handlers.say(`${count} sel disalin.`);
  } catch {
    handlers.say("Browser tidak mengizinkan penyalinan. Tekan Ctrl+C selagi selnya terpilih.");
  }
}

function onCopy(event) {
  if (!current || !current.container.isConnected) return;
  if (event.target?.closest?.("input, textarea, [contenteditable=true]")) return;
  if (String(globalThis.getSelection?.() ?? "")) return;
  const { plain, html } = blockForClipboard(current);
  event.clipboardData?.setData("text/plain", plain);
  event.clipboardData?.setData("text/html", html);
  event.preventDefault();
}

// ---- listeners -------------------------------------------------------------------

let globalsReady = false;
function setUpGlobals() {
  if (globalsReady) return;
  globalsReady = true;
  document.addEventListener("copy", onCopy);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && current && !document.querySelector("dialog[open], .table-edit-menu")) {
      event.stopPropagation();
      clearCellSelection();
    }
  }, true);
  document.addEventListener("pointerdown", (event) => {
    if (!current || bar?.contains(event.target) || event.target?.closest?.(".table-edit-menu")) return;
    // A press in a table is handled there (it may be a Shift + click).
    if (current.container.contains(event.target) && event.target.closest?.("td, th")) return;
    clearCellSelection();
  }, true);
  const follow = () => { if (current && bar) placeBar(cellsIn(current)); };
  document.addEventListener("scroll", follow, true);
  window.addEventListener("resize", follow);
}

/** After a redraw: the block stays marked while its table is still shown. */
export function refreshCellSelection(container) {
  if (!current || current.container !== container) return;
  const cells = cellsIn(current);
  if (!cells.length || container.closest(".is-hitung-on")) clearCellSelection();
  else paint({ withBar: Boolean(bar) });
}

/** While cells are being selected nothing floats over them (styles.css). */
function selecting(container, on) {
  container.classList.toggle("is-selecting-cells", on);
  document.body.classList.toggle("has-cell-drag", on);
}

function press(container, event, context) {
  const cellContext = attached.get(container);
  if (event.shiftKey && lastClick?.table === context.table && lastClick.kind === context.kind) {
    event.preventDefault();
    swallowClick = true;
    select(container, context, lastClick.position);
    return;
  }
  clearCellSelection();
  lastClick = { table: context.table, kind: context.kind, position: positionOf(context) };
  const anchor = lastClick.position;
  followCellDrag(event, {
    from: context.cell,
    cellAt: (target) => {
      const next = cellContext(target);
      return next && next.table === context.table && next.kind === context.kind ? next : null;
    },
    same: (a, b) => a.rowIndex === b.rowIndex && a.columnIndex === b.columnIndex && a.headerRow === b.headerRow,
    onMove: (cell) => {
      selecting(container, true);
      select(container, cell, anchor, { withBar: false });
    },
    onEnd: (_cell, moved) => {
      selecting(container, false);
      if (!moved || !current) return;
      swallowClick = true;
      if (rangeSize(current.range) < 2) { clearCellSelection(); return; }
      paint();
    },
    onCancel: () => {
      selecting(container, false);
      clearCellSelection();
    },
  });
}

/**
 * A press on the "⋯" button that floats over a cell. In a narrow column it
 * covers half of the cell, so a drag or a Shift + click may start there as
 * well; a plain click stays a click on the button.
 */
export function pressOverCell(event, { container, context }) {
  if (event.button !== 0 || event.pointerType === "touch" || !attached.has(container)) return;
  press(container, event, context);
}

/**
 * Block selection in a table container. ``cellContext(target)`` is the table
 * editor's own reading of a cell; ``actions`` = { merge(block), split(block,
 * spans), say(text) }. Listeners are attached once per container.
 */
export function attachCellSelection(container, { cellContext, actions }) {
  handlers = actions;
  if (attached.has(container)) return;
  attached.set(container, cellContext);
  setUpGlobals();
  container.addEventListener("pointerdown", (event) => {
    swallowClick = false;
    if (event.button !== 0 || event.pointerType === "touch") return;
    if (event.target?.closest?.("input, button, a, select, summary, [contenteditable=true]")) return;
    const context = cellContext(event.target);
    if (!context) { clearCellSelection(); return; }
    press(container, event, context);
  });
  // The click that ends a drag or a Shift + click is not "show in the PDF".
  container.addEventListener("click", (event) => {
    if (!swallowClick) return;
    swallowClick = false;
    event.preventDefault();
    event.stopPropagation();
  }, true);
}
