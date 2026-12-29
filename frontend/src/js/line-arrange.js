/**
 * v2.43 "Atur garis": the lines of a table are shown on the PDF preview and can
 * be moved, added and removed there. The table panel shows the table that the
 * lines give, live; "Selesai" takes it over as one change that can be undone.
 *
 * What a line does to the table is decided in table-lines.js. This file draws
 * the lines, turns the mouse and the keys into changes of them, and shows the
 * preview. Nothing is read again by OCR and nothing is sent to the server.
 */

import { askChoice } from "./ask-dialog.js";
import { notifyTableEdited, orderedSourceTables } from "./extraction-table.js";
import { applyArrangement, undoTableEdit } from "./table-edit.js";
import { dismissTableToast, noteEditedTable, showTableToast } from "./table-edit-menu.js";
import {
  addLine, arrange, clearPlace, kindOfLine, moveLimit, moveLine, readLines, removeLine, resizeBox, toggleSegment, wordsOfTable,
} from "./table-lines.js";

const CLICK_PX = 3;
const HANDLES = ["n", "e", "s", "w"];

function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function button(text, title, onClick, className = "") {
  const node = element("button", `button button-small${className ? ` ${className}` : ""}`, text);
  node.type = "button";
  node.title = title;
  node.addEventListener("click", onClick);
  return node;
}

/**
 * @param {object} options
 * @param {object} options.viewer          pdf-viewer instance of this panel
 * @param {HTMLElement} options.toolbar    the viewer toolbar; the mode bar goes under it
 * @param {HTMLElement} options.tableContainer  where the table panel draws its tables
 * @param {Function} options.getContext    () => ({ page, pageNumber }) | null
 * @param {Function} options.onExit        redraws the table panel after the mode ends
 * @param {Function} options.onToggle      called when the mode starts or ends
 */
export function createLineArranger({ viewer, toolbar, tableContainer, getContext, onExit, onToggle = null }) {
  let active = null;
  let frame = 0;

  // ---- the bar under the toolbar ----------------------------------------------

  const bar = element("div", "area-mode-bar line-mode-bar");
  bar.hidden = true;
  bar.setAttribute("role", "region");
  bar.setAttribute("aria-label", "Atur garis tabel");
  const text = element("p", "area-mode-text");
  const legend = element("p", "area-mode-text line-mode-legend");
  legend.append(element("span", "line-mode-swatch"), "Di atas garis kuning = header. Klik satu ruas garis di header untuk menyatukan atau memisah judul.");
  const info = element("div", "area-mode-info");
  info.append(text, legend);
  const addColumn = button("＋ Garis kolom", "Lalu klik di tabel pada PDF, di tempat kolomnya mau dipisah", () => startPlacing("column"));
  const addRow = button("＋ Garis baris", "Lalu klik di tabel pada PDF, di tempat barisnya mau dipisah", () => startPlacing("row"));
  const removeButton = button("Hapus garis", "Pilih garisnya dulu. Bisa juga dengan tombol Delete.", () => removeSelected());
  const undoButton = button("↶", "Urungkan langkah terakhir (Ctrl+Z)", () => stepBack());
  undoButton.setAttribute("aria-label", "Urungkan langkah terakhir");
  const redoButton = button("↷", "Ulangi langkah yang diurungkan (Ctrl+Y)", () => stepForward());
  redoButton.setAttribute("aria-label", "Ulangi langkah yang diurungkan");
  const cancelButton = button("Batal", "Tutup tanpa mengubah tabel", () => cancel());
  const doneButton = button("Selesai", "Simpan susunan ini ke tabel. Masih bisa diurungkan.", () => commit(), "button-primary");
  const tools = element("div", "line-mode-tools");
  tools.append(addColumn, addRow, removeButton, undoButton, redoButton);
  const actions = element("div", "area-mode-actions");
  actions.append(tools, cancelButton, doneButton);
  bar.append(info, actions);
  toolbar?.after(bar);

  function paintBar() {
    if (!active) return;
    const lead = element("strong", "", `Atur garis Tabel ${active.number}.`);
    const placing = { column: " Klik di tabel, di tempat garis kolom baru. Esc untuk batal.", row: " Klik di tabel, di tempat garis baris baru. Esc untuk batal." };
    text.replaceChildren(lead, placing[active.placing] ?? " Geser garis di PDF, tabelnya langsung ikut berubah.");
    addColumn.classList.toggle("is-active", active.placing === "column");
    addRow.classList.toggle("is-active", active.placing === "row");
    addColumn.setAttribute("aria-pressed", String(active.placing === "column"));
    addRow.setAttribute("aria-pressed", String(active.placing === "row"));
    removeButton.disabled = !active.selected || active.selected === active.state.limit;
    undoButton.disabled = !active.history.length;
    redoButton.disabled = !active.undone.length;
  }

  // ---- drawing the lines --------------------------------------------------------

  const percent = (value) => `${value * 100}%`;

  function place(node, x0, y0, x1, y1) {
    const [fa, fb] = active.layer.toFraction(x0, y0);
    const [fc, fd] = active.layer.toFraction(x1, y1);
    Object.assign(node.style, {
      left: percent(Math.min(fa, fc)), top: percent(Math.min(fb, fd)), width: percent(Math.abs(fc - fa)), height: percent(Math.abs(fd - fb)),
    });
    return node;
  }

  function part(className, data) {
    const node = element("div", className);
    Object.entries(data).forEach(([key, value]) => { node.dataset[key] = String(value); });
    return node;
  }

  function draw() {
    if (!active?.layer) return;
    const { state, plan, layer } = active;
    const [x0, y0, x1, y1] = state.box;
    const { xs, ys, headerCount } = plan.lines;
    const nodes = [];
    const area = place(part("line-box", { part: "box" }), x0, y0, x1, y1);
    HANDLES.forEach((side) => {
      const handle = part(`line-box-edge is-${side}`, { part: "edge", side });
      handle.title = "Tarik untuk melebarkan atau mengecilkan tabel";
      area.append(handle);
    });
    nodes.push(area);
    const limit = ys.find((line) => line.id === state.limit) ?? null;
    const top = limit ? limit.at : y0;
    if (limit) nodes.push(place(element("div", "line-header-tint"), x0, y0, x1, limit.at));
    const chosen = (id) => (id === active.selected ? " is-selected" : "");
    ys.slice(headerCount).forEach((line) => {
      const node = place(part(`line-rule is-row${chosen(line.id)}`, { part: "line", line: line.id }), x0, line.at, x1, line.at);
      node.title = "Geser untuk mengatur batas baris. Klik lalu Delete untuk menghapus.";
      nodes.push(node);
    });
    xs.forEach((line) => {
      const node = place(part(`line-rule is-column${chosen(line.id)}`, { part: "line", line: line.id }), line.at, top, line.at, y1);
      node.title = "Geser untuk mengatur batas kolom. Klik lalu Delete untuk menghapus.";
      nodes.push(node);
    });
    // In the header every piece between two lines is on or off by itself.
    plan.segments.forEach((segment, index) => {
      const column = segment.kind === "v";
      const node = column
        ? place(part("", { part: "segment", segment: index, line: segment.line }), segment.at, segment.from, segment.at, segment.to)
        : place(part("", { part: "segment", segment: index, line: segment.line }), segment.from, segment.at, segment.to, segment.at);
      node.className = `line-rule is-segment ${column ? "is-column" : "is-row"}${segment.off ? " is-off" : ""}${chosen(segment.line)}`;
      node.title = segment.off ? "Klik untuk memisah judul di sini" : "Klik untuk menyatukan judul di kedua sisinya. Geser untuk memindah garisnya.";
      nodes.push(node);
    });
    const limitNode = place(part("line-limit", { part: "limit" }), x0, top, x1, top);
    limitNode.title = "Batas header. Tarik ke bawah kalau header-nya lebih dari satu baris, atau ke tepi atas kalau tabelnya tanpa header.";
    const tag = part("line-limit-tag", { part: "limit" });
    tag.textContent = limit ? "Batas header" : "Tanpa header";
    // Beside the table where there is room for it; without room only a grip,
    // because the words would cover a cell.
    const [pageWidth] = layer.pageSize();
    const room = 62 * layer.pointsPerPixel();
    const side = pageWidth - x1 > room ? "is-right" : x0 > room ? "is-left" : "is-grip";
    tag.classList.add(side);
    if (side === "is-grip") tag.textContent = "↕";
    limitNode.append(tag);
    nodes.push(limitNode);
    const selected = active.selected && active.selected !== state.limit ? [...xs, ...ys].find((line) => line.id === active.selected) : null;
    if (selected && !active.drag) {
      const column = xs.includes(selected);
      const remove = part("line-remove", { part: "remove" });
      remove.textContent = "✕";
      remove.title = "Hapus garis ini";
      // Beside the line, at the side of the page that has room for it.
      const side = 24 * layer.pointsPerPixel();
      const right = !column && x0 < side && layer.pageSize()[0] - x1 >= side;
      const x = column ? selected.at : right ? x1 : x0;
      place(remove, x, column ? y0 : selected.at, x, column ? y0 : selected.at);
      remove.classList.add(column ? "is-column" : right ? "is-row-right" : x0 < side ? "is-row-inside" : "is-row");
      nodes.push(remove);
    }
    if (active.placing && active.ghost !== null) {
      const column = active.placing === "column";
      nodes.push(place(element("div", `line-ghost ${column ? "is-column" : "is-row"}`),
        column ? active.ghost : x0, column ? y0 : active.ghost, column ? active.ghost : x1, column ? y1 : active.ghost));
    }
    layer.element.classList.toggle("is-placing", Boolean(active.placing));
    layer.element.replaceChildren(...nodes);
  }

  /** Lines, table and bar after a change; at most once per frame while dragging. */
  function refresh({ now = true } = {}) {
    if (!active) return;
    if (!now) {
      if (!frame) frame = requestAnimationFrame(() => { frame = 0; refresh(); });
      return;
    }
    cancelAnimationFrame(frame);
    frame = 0;
    active.plan = arrange(active.source, active.state);
    draw();
    paint();
    paintBar();
  }

  function change(next, before = active.state) {
    if (!active || next === before) { refresh(); return; }
    active.history.push(before);
    if (active.history.length > 60) active.history.shift();
    active.undone.length = 0;
    active.state = next;
    if (active.selected && !kindOfLine(next, active.selected)) active.selected = null;
    refresh();
  }

  /** Take the lines of one step from one list and keep the present ones in the other. */
  function travel(from, to) {
    const target = active.drag ? null : from.pop();
    if (!target) return;
    to.push(active.state);
    active.state = target;
    active.placing = null;
    if (active.selected && !kindOfLine(target, active.selected)) active.selected = null;
    refresh();
  }

  const stepBack = () => { if (active && !active.pending) travel(active.history, active.undone); };
  const stepForward = () => { if (active && !active.pending) travel(active.undone, active.history); };

  function removeSelected() {
    if (!active?.selected) return;
    const id = active.selected;
    active.selected = null;
    change(removeLine(active.state, id));
  }

  function startPlacing(kind) {
    if (!active) return;
    active.placing = active.placing === kind ? null : kind;
    active.ghost = null;
    active.selected = null;
    draw();
    paintBar();
  }

  function addAt(kind, at) {
    const reach = Math.min(7, 9 * active.layer.pointsPerPixel());
    const added = addLine(active.state, kind, clearPlace(active.source, active.state, kind, at, reach)) ?? addLine(active.state, kind, at);
    active.placing = null;
    active.ghost = null;
    if (!added) { refresh(); return; }
    active.selected = added.id;
    change(added.state);
  }

  // ---- mouse ---------------------------------------------------------------------

  function onPointerDown(event) {
    if (!active || event.button > 0) return;
    event.preventDefault();
    event.stopPropagation();
    const [x, y] = active.layer.toPage(event);
    if (active.placing) {
      const [x0, y0, x1, y1] = active.state.box;
      if (x > x0 && x < x1 && y > y0 && y < y1) addAt(active.placing, active.placing === "column" ? x : y);
      return;
    }
    const data = event.target?.dataset ?? {};
    if (data.part === "remove") { removeSelected(); return; }
    if (!["line", "segment", "limit", "edge"].includes(data.part)) {
      if (active.selected) { active.selected = null; draw(); paintBar(); }
      return;
    }
    active.drag = {
      id: event.pointerId, part: data.part, line: data.line ?? null, side: data.side ?? null,
      segment: data.segment === undefined ? null : active.plan.segments[Number(data.segment)],
      start: [x, y], client: [event.clientX, event.clientY], from: active.state, moved: false,
      // Held where it was taken, so the line does not jump to the pointer.
      offset: 0,
    };
    const line = [...active.state.xs, ...active.state.ys].find((item) => item.id === (data.part === "limit" ? active.state.limit : data.line));
    if (line) active.drag.offset = line.at - (kindOfLine(active.state, line.id) === "column" ? x : y);
    active.layer.element.setPointerCapture?.(event.pointerId);
  }

  function onPointerMove(event) {
    if (!active) return;
    const [x, y] = active.layer.toPage(event);
    if (active.placing) {
      const [x0, y0, x1, y1] = active.state.box;
      const inside = x > x0 && x < x1 && y > y0 && y < y1;
      const reach = Math.min(7, 9 * active.layer.pointsPerPixel());
      active.ghost = inside ? clearPlace(active.source, active.state, active.placing, active.placing === "column" ? x : y, reach) : null;
      draw();
      return;
    }
    const { drag } = active;
    if (!drag || event.pointerId !== drag.id) return;
    event.preventDefault();
    if (!drag.moved && Math.hypot(event.clientX - drag.client[0], event.clientY - drag.client[1]) < CLICK_PX) return;
    drag.moved = true;
    if (drag.part === "limit") active.state = moveLimit(active.source, drag.from, y + drag.offset);
    else if (drag.part === "edge") {
      const box = [...drag.from.box];
      const [width, height] = active.layer.pageSize();
      const index = { w: 0, n: 1, e: 2, s: 3 }[drag.side];
      const value = drag.from.box[index] + (index % 2 ? y - drag.start[1] : x - drag.start[0]);
      const size = index % 2 ? height : width;
      box[index] = Math.min(size, Math.max(0, index < 2 ? Math.min(value, box[index + 2] - 12) : Math.max(value, box[index - 2] + 12)));
      active.state = resizeBox(active.source, drag.from, box);
    } else {
      active.selected = drag.line;
      active.state = moveLine(drag.from, drag.line, (kindOfLine(drag.from, drag.line) === "column" ? x : y) + drag.offset);
    }
    refresh({ now: false });
  }

  function onPointerUp(event) {
    const drag = active?.drag;
    if (!drag || event.pointerId !== drag.id) return;
    active.drag = null;
    if (drag.moved) {
      const next = active.state;
      active.state = drag.from;
      change(next, drag.from);
      return;
    }
    // A click in the header also picks the line, so it can be removed as a whole.
    active.selected = drag.part === "limit" || drag.part === "edge" ? null : drag.line;
    if (drag.part === "segment" && drag.segment) { change(toggleSegment(active.state, drag.segment)); return; }
    draw();
    paintBar();
  }

  function onDoubleClick(event) {
    if (!active || active.placing || !["box"].includes(event.target?.dataset?.part)) return;
    event.preventDefault();
    addAt("column", active.layer.toPage(event)[0]);
  }

  function onKey(event) {
    if (!active || document.querySelector("dialog[open]")) return;
    if (event.target?.closest?.("input, textarea, select, [contenteditable=true]")) return;
    const key = String(event.key || "");
    const stop = () => { event.preventDefault(); event.stopImmediatePropagation(); };
    if (key === "Escape") {
      stop();
      if (active.placing) startPlacing(active.placing);
      else if (active.selected) { active.selected = null; draw(); paintBar(); }
      else void cancel();
    } else if ((key === "Delete" || key === "Backspace") && active.selected) {
      stop();
      removeSelected();
    } else if ((event.ctrlKey || event.metaKey) && !event.altKey && ["z", "y"].includes(key.toLowerCase())) {
      stop();
      if (key.toLowerCase() === "z" && !event.shiftKey) stepBack();
      else stepForward();
    } else if (active.selected && ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(key)) {
      // Half a point per key press, for lines that sit close together.
      const kind = kindOfLine(active.state, active.selected);
      const step = { ArrowLeft: ["column", -0.5], ArrowRight: ["column", 0.5], ArrowUp: ["row", -0.5], ArrowDown: ["row", 0.5] }[key];
      if (step[0] !== kind) return;
      stop();
      const line = [...active.state.xs, ...active.state.ys].find((item) => item.id === active.selected);
      change(moveLine(active.state, active.selected, line.at + step[1]));
    }
  }

  // ---- the table that the lines give --------------------------------------------------

  function note(className, ...content) {
    const node = element("div", className);
    node.append(...content);
    return node;
  }

  function previewTable(plan) {
    const node = element("table", "data-table extracted-data-table area-preview-table line-preview-table");
    const width = plan.columnSources.length;
    // Room for the longest word of every column; what is left is divided as on
    // the page, so it is easy to see which column is which.
    const colgroup = document.createElement("colgroup");
    const longest = (text) => Math.max(0, ...String(text).split(/\s+/).map((word) => word.length));
    const needs = plan.columnSources.map((_source, c) => 24 + 7.8 * Math.min(22, Math.max(
      2, ...plan.rows.map((row) => longest(row[c].text)), ...plan.header.filter((cell) => cell.column === c && cell.colspan === 1).map((cell) => longest(cell.text)),
    )));
    const sizes = plan.columnBounds.map((bound) => (bound ? bound[1] - bound[0] : 60));
    const need = needs.reduce((sum, value) => sum + value, 0);
    const all = sizes.reduce((sum, value) => sum + value, 0);
    const spare = Math.max(0, (tableContainer.clientWidth || 600) - need - 2);
    needs.forEach((value, c) => {
      const column = document.createElement("col");
      column.style.width = `${Math.round(value + (spare * sizes[c]) / all)}px`;
      colgroup.append(column);
    });
    node.style.minWidth = `${Math.round(need)}px`;
    node.append(colgroup);
    if (plan.headerRows) {
      const thead = document.createElement("thead");
      for (let r = 0; r < plan.headerRows; r += 1) {
        const row = document.createElement("tr");
        plan.header.filter((cell) => cell.row === r).forEach((cell) => {
          const th = element("th", "", cell.text);
          th.colSpan = cell.colspan;
          th.rowSpan = cell.rowspan;
          row.append(th);
        });
        thead.append(row);
      }
      node.append(thead);
    }
    const tbody = document.createElement("tbody");
    plan.rows.forEach((values) => {
      const row = document.createElement("tr");
      for (let c = 0; c < width; c += 1) {
        const cell = values[c];
        const td = element("td", "", cell.text);
        if (/^[-–(]?\s*[$€£¥₹]?\s*\d[\d.,]*\)?%?$/.test(cell.text.trim())) td.classList.add("is-numeric");
        if (cell.changed) td.classList.add("is-line-changed");
        row.append(td);
      }
      tbody.append(row);
    });
    node.append(tbody);
    return node;
  }

  /** Draw the table as it would be into the table panel. */
  function paint() {
    if (!active?.plan || !tableContainer) return;
    const { plan } = active;
    const wrap = element("div", "area-preview");
    const title = element("div", "extracted-table-title");
    title.append(element("span", "extracted-table-title-text",
      `Tabel ${active.number} · ${plan.columnSources.length} kolom · ${plan.rows.length} baris · halaman ${active.pageNumber}`));
    wrap.append(title, note("area-preview-note", "Pratinjau, belum disimpan. Sel yang isinya berubah diberi warna biru. Klik ",
      element("strong", "", "Selesai"), " untuk menyimpannya ke tabel."));
    if (active.source.proposed && plan.lines.headerCount === 1 && !active.history.length) {
      wrap.append(note("area-preview-note", "Tabel ini belum punya header, jadi baris paling atas diusulkan jadi header. Kalau bukan header, tarik garis kuning ke tepi atas."));
    }
    if (plan.left.length) {
      const shown = plan.left.slice(0, 3).map((value) => `“${value.length > 40 ? `${value.slice(0, 40)}…` : value}”`).join(", ");
      wrap.append(note("area-preview-flag", element("strong", "", "Di luar kotak, jadi tidak ikut: "),
        `${shown}${plan.left.length > 3 ? `, dan ${plan.left.length - 3} isi lain` : ""}.`));
    }
    if (plan.used.some((item) => item.kind === "summary")) {
      wrap.append(note("area-preview-flag", element("strong", "", "Baris total ikut masuk ke tabel."),
        " Kalau kolomnya nanti dijumlah, totalnya ikut terhitung."));
    }
    if (plan.numbers.length) {
      const places = plan.numbers.slice(0, 3).map(({ row, column }) => `baris ${row + 1} kolom ke-${column + 1}`).join(", ");
      wrap.append(note("area-preview-flag", element("strong", "", `${plan.numbers.length} sel berisi lebih dari satu angka`),
        `, jadi tidak ikut dijumlah: ${places}${plan.numbers.length > 3 ? ", …" : ""}.`));
    }
    wrap.append(previewTable(plan));
    const { scrollLeft, scrollTop } = tableContainer;
    tableContainer.replaceChildren(wrap);
    tableContainer.scrollLeft = scrollLeft;
    tableContainer.scrollTop = scrollTop;
  }

  // ---- start and end ---------------------------------------------------------------------

  async function pageWords(context) {
    if (Array.isArray(context.page?.ocr_words) && context.page.ocr_words.length) return context.page.ocr_words;
    return context.page?.ocr_applied ? [] : viewer.getPageTextWords(context.pageNumber);
  }

  async function start(table) {
    const context = getContext?.();
    if (active || !context?.page || !viewer.isReady()) return false;
    const number = orderedSourceTables(context.page.tables).indexOf(table) + 1;
    if (!number) return false;
    const session = { pending: true, pageNumber: Number(context.pageNumber) };
    active = session;
    let read = null;
    try {
      const words = await pageWords(context);
      read = readLines(table, words.length ? words : wordsOfTable(table));
    } catch {
      read = null;
    }
    if (active !== session) return false;
    if (!read || Number(viewer.getCurrentPage()) !== session.pageNumber) {
      active = null;
      if (!read) showTableToast(tableContainer, "Garis tabel ini tidak bisa ditampilkan, karena letaknya di PDF tidak diketahui.");
      return false;
    }
    dismissTableToast();
    Object.assign(session, {
      pending: false, table, number, source: read.source, state: read.state, first: read.state, plan: null,
      history: [], undone: [], selected: null, placing: null, ghost: null, drag: null,
    });
    session.layer = viewer.openOverlay("line-layer", draw);
    const layer = session.layer.element;
    layer.addEventListener("pointerdown", onPointerDown);
    layer.addEventListener("pointermove", onPointerMove);
    layer.addEventListener("pointerup", onPointerUp);
    layer.addEventListener("pointercancel", onPointerUp);
    layer.addEventListener("dblclick", onDoubleClick);
    bar.hidden = false;
    onToggle?.();
    refresh();
    session.layer.reveal(session.state.box);
    // Started from the table below the preview: bring the preview back.
    const { top } = bar.getBoundingClientRect();
    if (top < 60 || top > window.innerHeight * 0.55) bar.scrollIntoView({ block: "start" });
    // Which header lines are printed is only needed once the header changes.
    viewer.readPrintedLines(session.pageNumber).then((printed) => {
      if (active !== session || !printed) return;
      session.source.printed = printed;
      if (!session.drag) refresh();
    }).catch(() => {});
    return true;
  }

  function finish() {
    cancelAnimationFrame(frame);
    frame = 0;
    active?.layer?.close();
    active = null;
    bar.hidden = true;
    onToggle?.();
  }

  /** Close without saving; asks first when lines were changed by hand. */
  async function cancel({ ask = true } = {}) {
    if (!active) return;
    if (ask && !active.pending && active.history.length && active.plan.changed) {
      const session = active;
      const answer = await askChoice({
        title: "Buang perubahan garis?",
        text: `Garis Tabel ${session.number} sudah diubah tapi belum disimpan.`,
        choices: [{ id: "save", label: "Simpan" }, { id: "drop", label: "Buang" }],
      });
      if (active !== session || !answer) return;
      if (answer === "save") { commit(); return; }
    }
    finish();
    onExit?.();
  }

  function commit() {
    if (!active || active.pending) return;
    if (active.drag) { active.state = active.drag.from; active.drag = null; }
    const { table, number, source, state } = active;
    const plan = arrange(source, state);
    finish();
    if (!plan.changed) {
      onExit?.();
      return;
    }
    applyArrangement(table, plan);
    noteEditedTable(tableContainer, table);
    notifyTableEdited();
    onExit?.();
    showTableToast(tableContainer, `Susunan Tabel ${number} disimpan.`, () => {
      undoTableEdit(table);
      notifyTableEdited();
      onExit?.();
    });
  }

  document.addEventListener("keydown", onKey, true);

  return {
    start,
    cancel,
    commit,
    paint,
    isActive: () => Boolean(active) && !active.pending,
    /** Another page ends the mode; what was changed is kept, it can be undone. */
    syncPage(pageNumber) {
      if (!active || Number(pageNumber) === active.pageNumber) return;
      if (!active.pending && active.history.length) commit();
      else void cancel({ ask: false });
    },
  };
}
