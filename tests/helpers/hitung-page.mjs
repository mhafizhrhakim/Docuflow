/** An invented two-page invoice and just enough of a page to click and drag in Hitung. */
import { readFile } from "node:fs/promises";

const here = (path) => new URL(`../../frontend/src/js/${path}`, import.meta.url).href;
// hitung-sources.js needs two small functions of extraction-table.js; that
// file is loaded as a data module, like in the older tests.
const tableText = await readFile(new URL("../../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const tableUrl = `data:text/javascript;base64,${Buffer.from(tableText
  .replaceAll('"./correction-library.js"', JSON.stringify(here("correction-library.js")))
  .replaceAll('"./table-edit.js"', JSON.stringify(here("table-edit.js")))
  .replaceAll('"./table-edit-menu.js"', JSON.stringify(here("table-edit-menu.js")))).toString("base64")}`;
const sourcesText = await readFile(new URL("../../frontend/src/js/hitung-sources.js", import.meta.url), "utf8");
export const sources = await import(`data:text/javascript;base64,${Buffer.from(sourcesText
  .replaceAll('"./extraction-table.js"', JSON.stringify(tableUrl))
  .replaceAll('"./table-places.js"', JSON.stringify(here("table-places.js")))
  .replaceAll('"./table-edit.js"', JSON.stringify(here("table-edit.js")))
  .replaceAll('"./hitung-formula.js"', JSON.stringify(here("hitung-formula.js")))).toString("base64")}`);
export const { createHitungPanel } = await import(here("hitung-panel.js"));

// Invented invoice continued over two pages: 3 rows, then 2 rows, then totals.
export const HEADERS = ["No", "Description", "Qty", "Unit price", "Amount"];
const group = (position) => ({ id: "lanjutan-1-1", position, count: 2, pages: [1, 2], first_page: 1, total_rows: 5 });
const table = (key, position, rows, extra = {}) => ({
  hitung_key: key, table_role: "line_items", is_source_table: true, is_data_table: true, table_index: 1,
  headers: HEADERS, column_count: 5, rows, source_bbox: [40, 80, 550, 400],
  row_source_bboxes: rows.map((_, index) => [40, 100 + index * 20, 550, 120 + index * 20]),
  continuation_group: position === null ? undefined : group(position), ...extra,
});
export const pages = () => [
  { page_number: 1, tables: [table("t1", 0, [["1", "Sample gasket set", "4", "12.50", "50.00"], ["2", "Example seal kit", "2", "88.00", "176.00"], ["3", "Test valve spring", "3", "45.00", "135.00"]])] },
  { page_number: 2, tables: [
    table("t2", 1, [["4", "Example bearing", "8", "61.00", "488.00"], ["5", "Demo pressure gauge", "2", "74.50", "149.00"]]),
    table("t3", null, [["1", "Something else", "1", "1.00", "1.00"]], {
      table_index: 2, source_bbox: [40, 500, 550, 560],
      financial_summary_items: [{ label: "TOTAL", value: "998.00", source_bbox: [440, 600, 550, 612] }],
    }),
  ] },
];
export const sourceFor = (data) => sources.tableSource({
  find: (key) => sources.findInPages(data, key), siblings: (key) => sources.continuedTables(data, key), scopes: () => [],
});
export const cell = (key, row, column) => ({ kind: "cell", source: "table", table: key, row, column });
export const block = (key, row, rowEnd, column, columnEnd = column) => ({ kind: "range", source: "table", table: key, row, rowEnd, column, columnEnd });
export const total = { kind: "cell", source: "table", table: "t3", summary: 0 };

// ---- the panel itself, with just enough of a page to click and drag in ---------

class Node {
  constructor(tag = "div") {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.listeners = {};
    this.dataset = {};
    this.style = { setProperty() {}, removeProperty() {} };
    this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false };
    this.text = "";
  }
  set textContent(value) { this.text = String(value); this.children = []; }
  get textContent() { return this.text + this.children.map((child) => (typeof child === "string" ? child : child.textContent)).join(""); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.text = ""; this.children = nodes; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  removeEventListener(type, listener) { this.listeners[type] = (this.listeners[type] ?? []).filter((item) => item !== listener); }
  emit(type, event = {}) {
    (this.listeners[type] ?? []).slice().forEach((listener) => listener({ type, button: 0, buttons: 1, pointerId: 1, pointerType: "mouse", clientX: 0, clientY: 0, preventDefault() {}, stopPropagation() {}, ...event }));
  }
  find(match) {
    for (const child of this.children) {
      if (typeof child === "string") continue;
      if (match(child)) return child;
      const found = child.find(match);
      if (found) return found;
    }
    return null;
  }
  getBoundingClientRect() { return { top: 0, left: 0, right: 100, bottom: 20, width: 100, height: 20 }; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  closest() { return null; }
  contains() { return false; }
  setAttribute() {}
  focus() {}
  remove() {}
}

export function openPanel({ change = () => {}, ...options } = {}) {
  const page = new Node();
  const under = { target: null };
  globalThis.document = Object.assign(page, {
    createElement: (tag) => new Node(tag), body: new Node(), activeElement: null, scrollingElement: null,
    elementFromPoint: () => under.target, elementsFromPoint: () => [under.target],
  });
  globalThis.window = { innerHeight: 800, innerWidth: 1200 };
  const data = pages();
  change(data);
  let saved = null;
  const located = [];
  const scope = new Node();
  const panel = createHitungPanel({
    ...sourceFor(data), scopes: () => [scope], refAt: (target) => target?.ref ?? null, cellsFor: () => [], headerFor: () => null,
    load: () => null, save: (state) => { saved = state; }, setMarks: () => {}, locate: (location) => located.push(location), ...options,
  });
  const host = new Node();
  panel.open(host);
  const spot = (ref) => Object.assign(new Node("td"), { ref });
  return {
    click: (ref, keys = {}) => scope.emit("click", { target: spot(ref), ...keys }),
    drag(from, to, keys = {}) {
      scope.emit("pointerdown", { target: spot(from), ...keys });
      under.target = spot(to);
      page.emit("pointermove", { clientX: 5, clientY: 5 });
      page.emit("pointerup", {});
    },
    press: (text) => host.find((node) => node.tagName === "BUTTON" && node.textContent === text).emit("click"),
    save() {
      host.find((node) => node.tagName === "BUTTON" && node.textContent === "Simpan cek").emit("click");
      return saved.checks[saved.checks.length - 1];
    },
    labels: () => saved.labels.map((label) => [label.letter, label.type, label.name]),
    text: () => host.textContent,
    key: (key, keys = { ctrlKey: true }) => page.emit("keydown", { key, target: new Node(), stopImmediatePropagation() {}, ...keys }),
    disabled: (text) => Boolean(host.find((node) => node.tagName === "BUTTON" && node.textContent === text).disabled),
    pressTitled: (title) => host.find((node) => node.tagName === "BUTTON" && node.title === title).emit("click"),
    current: () => saved,
    has: (text) => Boolean(host.find((node) => node.tagName === "BUTTON" && node.textContent === text)),
    keyOn: (side, key) => host.find((node) => node.dataset.side === side).emit("keydown", { key }),
    tick(index) {
      const ticks = [];
      host.find((node) => { if (node.type === "checkbox") ticks.push(node); return false; });
      ticks[index].emit("change");
    },
    lookAt(index) {
      const heads = [];
      host.find((node) => { if (node.title?.startsWith("Klik untuk melihat")) heads.push(node); return false; });
      heads[index].emit("click", { target: heads[index] });
    },
    type(index, value) {
      const inputs = [];
      host.find((node) => { if (node.className === "hitung-fix-input") inputs.push(node); return false; });
      inputs[index].value = value;
      inputs[index].emit("input");
    },
    inputs: () => { const out = []; host.find((node) => { if (node.className === "hitung-fix-input") out.push(node.value); return false; }); return out; },
    located,
    data,
    panel,
    host,
  };
}
