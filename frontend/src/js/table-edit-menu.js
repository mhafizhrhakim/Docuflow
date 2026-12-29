/**
 * Right-click menu, "⋯" button, split dialog and undo toast for structural
 * table edits (v2.38). The data operations live in table-edit.js; this file
 * only turns a click into one of them and redraws the panel.
 *
 * v2.42: "Gabungkan" for a block of cells picked with the mouse (see
 * cell-select.js).
 */
import { tableArea } from "./area-geometry.js";
import { askChoice } from "./ask-dialog.js";
import { attachCellSelection, clearCellSelection, pressOverCell, refreshCellSelection, selectedBlock } from "./cell-select.js";
import { planJoin } from "./cell-merge.js";
import * as edit from "./table-edit.js";

const registry = new WeakMap();
let openMenu = null;
let activeContainer = null;
let moreButton = null;
let moreTarget = null;
let toastTimer = null;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

let menuTargetCell = null;

function closeMenu() {
  menuTargetCell?.classList.remove("is-edit-target");
  menuTargetCell = null;
  if (!openMenu) return;
  openMenu.remove();
  openMenu = null;
}

function hideMore() {
  if (moreButton) moreButton.hidden = true;
  moreTarget = null;
}

/** The table cell (data or header) an event points at, with its position. */
function cellContext(target) {
  const cell = target?.closest?.("td, th");
  if (!cell || cell.classList.contains("table-selection-column")) return null;
  const block = cell.closest(".extracted-table-block");
  const table = block?.__docuflowTable;
  if (!table) return null;
  const row = cell.closest("tr");
  if (cell.tagName === "TH") {
    const columnIndex = Number(cell.dataset.sourceColumn);
    if (!Number.isInteger(columnIndex)) return null;
    return { cell, block, table, kind: "header", columnIndex, headerRow: Number(cell.dataset.headerRow) || 0, rowIndex: 0 };
  }
  if (!row || row.classList.contains("table-context-row") || row.classList.contains("table-financial-summary-row")) return null;
  const rowIndex = Number(row.dataset.rowIndex);
  const columnIndex = Number(cell.dataset.columnIndex);
  if (!Number.isInteger(rowIndex) || !Number.isInteger(columnIndex)) return null;
  return { cell, block, table, kind: "cell", rowIndex, columnIndex, headerRow: 0 };
}

/** Remove the toast of an earlier edit (it would cover what comes next). */
export function dismissTableToast() {
  if (typeof document === "undefined") return;
  document.querySelectorAll(".table-edit-toast").forEach((node) => node.remove());
  clearTimeout(toastTimer);
}

export function showTableToast(container, message, undo = null) {
  dismissTableToast();
  const toast = element("div", "table-edit-toast");
  toast.setAttribute("role", "status");
  toast.append(element("span", null, message));
  if (undo) {
    const button = element("button", "table-edit-toast-undo", "Urungkan");
    button.type = "button";
    button.addEventListener("click", () => { toast.remove(); undo(); });
    toast.append(button);
  }
  const panel = container?.closest?.("article") ?? container;
  const rect = panel?.getBoundingClientRect?.();
  document.body.append(toast);
  if (rect && rect.width > 0) {
    const bottom = Math.min(window.innerHeight - 16, rect.bottom - 16);
    toast.style.left = `${Math.max(12, rect.left + 16)}px`;
    toast.style.top = `${Math.max(12, bottom - toast.offsetHeight)}px`;
    toast.style.bottom = "auto";
    toast.style.transform = "none";
  }
  toastTimer = setTimeout(() => toast.remove(), 7000);
}

function afterChange(container, table, outcome) {
  const entry = registry.get(container);
  if (!entry) return;
  entry.lastTable = table;
  entry.notify();
  entry.rerender();
  if (outcome?.message) {
    showTableToast(container, outcome.message, () => {
      if (edit.undoTableEdit(table)) {
        entry.notify();
        entry.rerender();
      }
    });
  }
}

const corner = (row, column) => ({ row, column });

/**
 * Join a picked block. Two or more numbers in one cell become a text that no
 * sum counts, so that is asked first.
 */
async function mergeBlock(container, block) {
  const { table, kind, range } = block;
  const corners = [corner(range.row0, range.column0), corner(range.row1, range.column1)];
  if (kind === "header") {
    finishAction(container, table, edit.mergeHeaderCells(table, ...corners));
    return;
  }
  const { numbers } = planJoin(edit.shownRows(table), range);
  if (numbers.length > 1) {
    const shown = numbers.length > 4 ? `${numbers.slice(0, 3).join(", ")}, dan ${numbers.length - 3} lainnya`
      : `${numbers.slice(0, -1).join(", ")} dan ${numbers.at(-1)}`;
    const answer = await askChoice({
      title: `Gabungkan ${numbers.length} angka jadi satu sel?`,
      text: `Sel yang dipilih berisi ${numbers.length} angka (${shown}). Kalau digabungkan, angkanya jadi teks dan tidak ikut dijumlah di Hitung maupun Excel.`,
      choices: [{ id: "join", label: "Tetap gabungkan" }],
    });
    if (answer !== "join") return;
  }
  finishAction(container, table, edit.joinCells(table, ...corners));
}

/** Split every header label in a picked block that covers several cells. */
function splitBlock(container, block, spans) {
  let outcome = null;
  spans.forEach((span) => {
    const done = edit.splitHeaderCell(block.table, span.row, span.column);
    if (done.ok) outcome = done;
  });
  if (outcome && spans.length > 1) outcome.message = `${spans.length} sel header dipisahkan.`;
  finishAction(container, block.table, outcome ?? { ok: false, message: "Tidak ada judul gabungan di pilihan ini." });
}

function finishAction(container, table, outcome) {
  clearCellSelection();
  if (outcome.ok) afterChange(container, table, outcome);
  else showTableToast(container, outcome.message);
}

function runAction(container, context, action) {
  const { table, rowIndex, columnIndex, headerRow } = context;
  const block = selectedBlock(container, table);
  if (action === "mergeSelection") {
    if (block) void mergeBlock(container, block);
    return;
  }
  clearCellSelection();
  const actions = {
    splitHeader: () => edit.splitHeaderCell(table, headerRow, columnIndex),
    insertRowAbove: () => edit.insertRow(table, rowIndex, "above"),
    insertRowBelow: () => (context.kind === "header" ? edit.insertRow(table, 0, "above") : edit.insertRow(table, rowIndex, "below")),
    deleteRow: () => edit.deleteRow(table, rowIndex),
    splitRow: () => edit.splitRow(table, rowIndex),
    mergeRowUp: () => edit.mergeRowUp(table, rowIndex),
    insertColumnLeft: () => edit.insertColumn(table, columnIndex, "left"),
    insertColumnRight: () => edit.insertColumn(table, columnIndex, "right"),
    deleteColumn: () => edit.deleteColumn(table, columnIndex),
    promoteRow: () => edit.promoteRowToHeader(table, rowIndex),
    addHeaderRow: () => edit.addHeaderRow(table),
    demoteHeader: () => edit.demoteHeaderRow(table, headerRow),
    mergeColumnRight: () => edit.mergeColumnRight(table, columnIndex),
    shiftRight: () => edit.shiftCells(table, rowIndex, columnIndex, "right"),
    shiftLeft: () => edit.shiftCells(table, rowIndex, columnIndex, "left"),
  };
  if (action === "splitColumn") {
    openSplitDialog(container, context);
    return;
  }
  if (action === "deleteTable") {
    removeTable(container, table);
    return;
  }
  if (action === "retakeTable") {
    registry.get(container)?.retake?.(table);
    return;
  }
  if (action === "arrangeLines") {
    void registry.get(container)?.arrange?.(table);
    return;
  }
  const outcome = actions[action]?.();
  if (!outcome) return;
  if (!outcome.ok) {
    showTableToast(container, outcome.message);
    return;
  }
  afterChange(container, table, outcome);
}

function removeTable(container, table) {
  const entry = registry.get(container);
  const tables = entry?.getTables?.();
  if (!Array.isArray(tables)) return;
  const index = tables.indexOf(table);
  if (index < 0) return;
  tables.splice(index, 1);
  entry.notify();
  entry.rerender();
  showTableToast(container, "Tabel dihapus dari hasil.", () => {
    tables.splice(Math.min(index, tables.length), 0, table);
    entry.notify();
    entry.rerender();
  });
}

const MENU = [
  ["Sel", [
    ["mergeSelection", "▣", "Gabungkan sel yang dipilih"],
    ["splitHeader", "⊞", "Pisahkan sel header"],
  ]],
  ["Baris", [
    ["insertRowAbove", "↑", "Sisipkan baris di atas"],
    ["insertRowBelow", "↓", "Sisipkan baris di bawah"],
    ["mergeRowUp", "⤒", "Gabung dengan baris di atas"],
    ["splitRow", "⤓", "Pisahkan baris"],
    ["deleteRow", "✕", "Hapus baris ini", "danger"],
  ]],
  ["Kolom", [
    ["insertColumnLeft", "←", "Sisipkan kolom di kiri"],
    ["insertColumnRight", "→", "Sisipkan kolom di kanan"],
    ["deleteColumn", "✕", "Hapus kolom ini", "danger"],
  ]],
  ["Header", [
    ["promoteRow", "▤", "Jadikan baris ini header"],
    ["demoteHeader", "▥", "Jadikan header baris data"],
    ["addHeaderRow", "＋", "Tambah baris header kosong"],
  ]],
  ["Rapikan isi", [
    ["splitColumn", "⇹", "Pisahkan isi kolom…"],
    ["mergeColumnRight", "⇥", "Gabung dengan kolom kanan"],
    ["shiftRight", "»", "Geser sel ke kanan"],
    ["shiftLeft", "«", "Geser sel ke kiri"],
  ]],
  ["Tabel", [
    ["arrangeLines", "▦", "Atur garis tabel di PDF"],
    ["retakeTable", "↻", "Ambil ulang tabel ini dari PDF"],
    ["deleteTable", "✕", "Hapus tabel ini", "danger"],
  ]],
];

function openTableMenu(container, context, x, y) {
  closeMenu();
  hideMore();
  const { retake, arrange } = registry.get(container) ?? {};
  const block = selectedBlock(container, context.table);
  const enabled = {
    ...edit.availableActions(context.table, context),
    mergeSelection: Boolean(block) && block.kind === context.kind && context.cell.classList.contains("is-cell-selected"),
    deleteTable: true,
    // v2.39: only where the view offers "Pilih area tabel" and the table's place on the page is known.
    retakeTable: typeof retake === "function" && Boolean(tableArea(context.table)),
    // v2.43: the same, with the lines of the table itself.
    arrangeLines: typeof arrange === "function" && Boolean(tableArea(context.table)),
  };
  const menu = element("div", "table-edit-menu");
  menu.setAttribute("role", "menu");
  const label = context.kind === "header"
    ? `Header kolom ke-${context.columnIndex + 1}`
    : `Baris ${context.rowIndex + 1}, kolom ke-${context.columnIndex + 1}`;
  menu.setAttribute("aria-label", label);
  const items = [];
  MENU.forEach(([group, entries], groupIndex) => {
    const visible = entries.filter(([action]) => enabled[action]);
    if (!visible.length) return;
    if (groupIndex && items.length) menu.append(element("div", "table-edit-menu-separator"));
    menu.append(element("div", "table-edit-menu-group", group));
    visible.forEach(([action, icon, text, tone]) => {
      const item = element("button", `table-edit-menu-item${tone ? ` is-${tone}` : ""}`);
      item.type = "button";
      item.setAttribute("role", "menuitem");
      item.append(element("span", "table-edit-menu-icon", icon), element("span", null, text));
      item.addEventListener("click", () => {
        closeMenu();
        runAction(container, context, action);
      });
      menu.append(item);
      items.push(item);
    });
  });
  menu.append(element("div", "table-edit-menu-foot", "Salah pilih? Ctrl+Z untuk mengurungkan."));
  menu.addEventListener("keydown", (event) => {
    const index = items.indexOf(document.activeElement);
    if (event.key === "ArrowDown") { event.preventDefault(); items[(index + 1) % items.length]?.focus(); }
    else if (event.key === "ArrowUp") { event.preventDefault(); items[(index - 1 + items.length) % items.length]?.focus(); }
    else if (event.key === "Escape") { event.preventDefault(); closeMenu(); context.cell.focus?.(); }
  });
  document.body.append(menu);
  const width = menu.offsetWidth;
  const height = menu.offsetHeight;
  menu.style.left = `${Math.max(8, Math.min(x, window.innerWidth - width - 8))}px`;
  menu.style.top = `${Math.max(8, Math.min(y, window.innerHeight - height - 8))}px`;
  context.cell.classList.add("is-edit-target");
  menuTargetCell = context.cell;
  openMenu = menu;
  items[0]?.focus({ preventScroll: true });
}

function openSplitDialog(container, context) {
  const { table, columnIndex } = context;
  const dialog = element("dialog", "split-dialog");
  const form = element("form", "split-dialog-form");
  form.method = "dialog";
  const title = element("h3", null, "Pisahkan isi kolom");
  const intro = element("p", "split-dialog-intro", `Kolom ke-${columnIndex + 1} dipecah menjadi dua kolom, untuk semua baris di tabel ini.`);
  const options = element("fieldset", "split-dialog-options");
  options.append(element("legend", null, "Pisahkan di"));
  const modes = [["first-space", "Spasi pertama"], ["last-space", "Spasi terakhir"], ["number-letter", "Antara angka dan huruf"]];
  modes.forEach(([value, text], index) => {
    const label = element("label", "split-dialog-option");
    const input = element("input");
    input.type = "radio";
    input.name = "split-mode";
    input.value = value;
    input.checked = index === 0;
    label.append(input, element("span", null, text));
    options.append(label);
  });
  const preview = element("table", "split-dialog-preview");
  const names = element("div", "split-dialog-names");
  const leftInput = element("input");
  const rightInput = element("input");
  const currentHeader = String(table.headers?.[columnIndex] ?? "").trim();
  leftInput.value = currentHeader;
  leftInput.maxLength = 80;
  rightInput.maxLength = 80;
  const leftLabel = element("label", null, "Nama kolom kiri");
  const rightLabel = element("label", null, "Nama kolom kanan");
  leftLabel.append(leftInput);
  rightLabel.append(rightInput);
  names.append(leftLabel, rightLabel);
  const note = element("p", "split-dialog-note", "Nama kolom boleh dikosongkan. Teks hasil OCR tidak diubah, hanya dipindah ke kolom baru.");
  const actions = element("div", "split-dialog-actions");
  const cancel = element("button", "button button-small", "Batal");
  cancel.type = "button";
  const apply = element("button", "button button-small button-primary", "Pisahkan kolom");
  apply.type = "submit";
  actions.append(cancel, apply);
  form.append(title, intro, options, preview, names, note, actions);
  dialog.append(form);

  const mode = () => form.querySelector("input[name=split-mode]:checked")?.value ?? "first-space";
  const paint = () => {
    const rows = edit.previewSplit(table, columnIndex, mode()).filter((row) => String(row[0]).trim()).slice(0, 6);
    const head = element("thead");
    const headRow = element("tr");
    ["Isi sekarang", "", "Kolom kiri", "Kolom kanan"].forEach((text) => headRow.append(element("th", null, text)));
    head.append(headRow);
    const body = element("tbody");
    rows.forEach(([before, left, right]) => {
      const row = element("tr");
      row.append(element("td", null, before), element("td", "split-dialog-arrow", "→"), element("td", "is-new", left), element("td", "is-new", right));
      body.append(row);
    });
    if (!rows.length) {
      const row = element("tr");
      const cell = element("td", null, "Kolom ini kosong.");
      cell.colSpan = 4;
      row.append(cell);
      body.append(row);
    }
    preview.replaceChildren(head, body);
    apply.disabled = !rows.some(([, , right]) => String(right).trim());
  };
  options.addEventListener("change", paint);
  cancel.addEventListener("click", () => dialog.close());
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const outcome = edit.splitColumn(table, columnIndex, {
      mode: mode(),
      leftName: leftInput.value.trim() !== currentHeader ? leftInput.value : null,
      rightName: rightInput.value,
    });
    dialog.close();
    if (outcome.ok) afterChange(container, table, { message: `Kolom ke-${columnIndex + 1} dipisahkan menjadi dua kolom.` });
    else showTableToast(container, outcome.message);
  });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  paint();
  dialog.showModal();
  form.querySelector("input[name=split-mode]")?.focus();
}

function ensureMoreButton() {
  if (moreButton) return moreButton;
  moreButton = element("button", "table-cell-more", "⋯");
  moreButton.type = "button";
  moreButton.title = "Ubah struktur tabel (atau klik kanan di sel)";
  moreButton.setAttribute("aria-label", "Menu ubah struktur tabel");
  moreButton.hidden = true;
  moreButton.addEventListener("mousedown", (event) => event.preventDefault());
  moreButton.addEventListener("pointerdown", (event) => { if (moreTarget) pressOverCell(event, moreTarget); });
  moreButton.addEventListener("click", (event) => {
    if (!moreTarget || event.shiftKey) return;
    const { container, context } = moreTarget;
    const rect = moreButton.getBoundingClientRect();
    openTableMenu(container, context, rect.left, rect.bottom + 4);
  });
  document.body.append(moreButton);
  return moreButton;
}

function placeMore(container, context) {
  const button = ensureMoreButton();
  if (context.cell.getAttribute("contenteditable") === "true") { hideMore(); return; }
  // v2.41: while Hitung is on, a click on a cell gives it a label.
  if (container?.closest?.(".is-hitung-on")) { hideMore(); return; }
  const rect = context.cell.getBoundingClientRect();
  if (rect.width < 44 || rect.height < 16) { hideMore(); return; }
  button.hidden = false;
  button.style.left = `${Math.round(rect.right - 26)}px`;
  button.style.top = `${Math.round(rect.top + rect.height / 2 - 10)}px`;
  moreTarget = { container, context };
}

function globalKeys(event) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
  const key = String(event.key || "").toLowerCase();
  const redo = key === "y" || (key === "z" && event.shiftKey);
  const undo = key === "z" && !event.shiftKey;
  if (!undo && !redo) return;
  const target = event.target;
  if (target?.closest?.("input, textarea, select, [contenteditable=true], dialog")) return;
  const container = activeContainer;
  const entry = container && registry.get(container);
  const table = entry?.lastTable;
  // A table in a tab that is not shown is left alone (v2.40).
  if (!table || !container.isConnected || container.closest("[hidden]")) return;
  const done = undo ? edit.undoTableEdit(table) : edit.redoTableEdit(table);
  if (!done) return;
  event.preventDefault();
  entry.notify();
  entry.rerender();
  showTableToast(container, undo ? "Perubahan diurungkan." : "Perubahan diulangi.");
}

let globalsReady = false;
function setUpGlobals() {
  if (globalsReady) return;
  globalsReady = true;
  document.addEventListener("keydown", globalKeys);
  document.addEventListener("pointerdown", (event) => {
    if (openMenu && !openMenu.contains(event.target)) closeMenu();
  }, true);
  window.addEventListener("resize", () => { closeMenu(); hideMore(); });
  document.addEventListener("scroll", () => { closeMenu(); hideMore(); }, true);
}

/**
 * Turn on structural editing for a table container. Safe to call after every
 * render: listeners are attached once and the callbacks are refreshed.
 */
export function attachTableEditing(container, { rerender, notify, getTables, retake = null, arrange = null }) {
  if (!container || typeof document === "undefined" || typeof document.addEventListener !== "function"
    || typeof container.addEventListener !== "function") return;
  setUpGlobals();
  const existing = registry.get(container);
  if (existing) {
    Object.assign(existing, { rerender, notify, getTables, retake, arrange });
    // This runs before the tables are drawn again; mark the block afterwards.
    globalThis.requestAnimationFrame?.(() => refreshCellSelection(container));
    return;
  }
  registry.set(container, { rerender, notify, getTables, retake, arrange, lastTable: null });
  attachCellSelection(container, {
    cellContext,
    actions: {
      merge: (block) => mergeBlock(block.container, block),
      split: (block, spans) => splitBlock(block.container, block, spans),
      say: (text) => showTableToast(selectionHost(), text),
    },
  });
  container.addEventListener("contextmenu", (event) => {
    const context = cellContext(event.target);
    if (!context || context.cell.getAttribute("contenteditable") === "true") return;
    event.preventDefault();
    activeContainer = container;
    openTableMenu(container, context, event.clientX, event.clientY);
  });
  container.addEventListener("pointerdown", () => { activeContainer = container; });
  container.addEventListener("mouseover", (event) => {
    const context = cellContext(event.target);
    if (context) placeMore(container, context);
  });
  container.addEventListener("mouseleave", (event) => {
    if (event.relatedTarget !== moreButton) hideMore();
  });
}

function selectionHost() {
  return activeContainer;
}

/** Remember the table a typed edit went into, for Ctrl+Z. */
export function noteEditedTable(container, table) {
  const entry = container && registry.get(container);
  if (entry) entry.lastTable = table;
  activeContainer = container ?? activeContainer;
}

/** Chip and buttons shown in a table's title once it was edited. */
export function tableEditChrome(table, { onUndo, onRedo, onRevert }) {
  const count = edit.editCount(table);
  if (!count && !edit.canUndo(table) && !edit.canRedo(table)) return [];
  const nodes = [];
  if (count) {
    const chip = element("span", "table-edit-chip", `Diubah manual · ${count} perubahan`);
    chip.title = "Sel bersegitiga biru di pojok diubah manual. Hasil edit ikut ke ekspor dan Riwayat.";
    nodes.push(chip);
  }
  const undo = element("button", "table-edit-button", "↶ Urungkan");
  undo.type = "button";
  undo.disabled = !edit.canUndo(table);
  undo.title = "Urungkan perubahan terakhir di tabel ini (Ctrl+Z)";
  undo.addEventListener("click", onUndo);
  const redo = element("button", "table-edit-button", "↷ Ulangi");
  redo.type = "button";
  redo.disabled = !edit.canRedo(table);
  redo.title = "Ulangi perubahan yang diurungkan (Ctrl+Y)";
  redo.addEventListener("click", onRedo);
  nodes.push(undo, redo);
  if (edit.canRevert(table)) {
    const revert = element("button", "table-edit-revert", "Kembalikan ke hasil asli");
    revert.type = "button";
    revert.title = "Buang semua perubahan di tabel ini dan tampilkan hasil ekstraksi semula";
    revert.addEventListener("click", onRevert);
    nodes.push(revert);
  }
  return nodes;
}
