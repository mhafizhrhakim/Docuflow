import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const here = (path) => new URL(`../frontend/src/js/${path}`, import.meta.url).href;
// hitung-sources.js needs two small functions of extraction-table.js; that
// file is loaded as a data module, like in the older tests.
const tableText = await readFile(new URL("../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const tableUrl = `data:text/javascript;base64,${Buffer.from(tableText
  .replaceAll('"./correction-library.js"', JSON.stringify(here("correction-library.js")))
  .replaceAll('"./table-edit.js"', JSON.stringify(here("table-edit.js")))
  .replaceAll('"./table-edit-menu.js"', JSON.stringify(here("table-edit-menu.js")))).toString("base64")}`;
const sourcesText = await readFile(new URL("../frontend/src/js/hitung-sources.js", import.meta.url), "utf8");
const sources = await import(`data:text/javascript;base64,${Buffer.from(sourcesText
  .replaceAll('"./extraction-table.js"', JSON.stringify(tableUrl))
  .replaceAll('"./hitung-formula.js"', JSON.stringify(here("hitung-formula.js")))).toString("base64")}`);
const { createHitungPanel } = await import(here("hitung-panel.js"));

// Invented invoice continued over two pages: 3 rows, then 2 rows, then totals.
const HEADERS = ["No", "Description", "Qty", "Unit price", "Amount"];
const group = (position) => ({ id: "lanjutan-1-1", position, count: 2, pages: [1, 2], first_page: 1, total_rows: 5 });
const table = (key, position, rows, extra = {}) => ({
  hitung_key: key, table_role: "line_items", is_source_table: true, is_data_table: true, table_index: 1,
  headers: HEADERS, column_count: 5, rows, source_bbox: [40, 80, 550, 400],
  row_source_bboxes: rows.map((_, index) => [40, 100 + index * 20, 550, 120 + index * 20]),
  continuation_group: position === null ? undefined : group(position), ...extra,
});
const pages = () => [
  { page_number: 1, tables: [table("t1", 0, [["1", "Sample gasket set", "4", "12.50", "50.00"], ["2", "Example seal kit", "2", "88.00", "176.00"], ["3", "Test valve spring", "3", "45.00", "135.00"]])] },
  { page_number: 2, tables: [
    table("t2", 1, [["4", "Example bearing", "8", "61.00", "488.00"], ["5", "Demo pressure gauge", "2", "74.50", "149.00"]]),
    table("t3", null, [["1", "Something else", "1", "1.00", "1.00"]], {
      table_index: 2, source_bbox: [40, 500, 550, 560],
      financial_summary_items: [{ label: "TOTAL", value: "998.00", source_bbox: [440, 600, 550, 612] }],
    }),
  ] },
];
const sourceFor = (data) => sources.tableSource({
  find: (key) => sources.findInPages(data, key), siblings: (key) => sources.continuedTables(data, key), scopes: () => [],
});
const cell = (key, row, column) => ({ kind: "cell", source: "table", table: key, row, column });
const block = (key, row, rowEnd, column, columnEnd = column) => ({ kind: "range", source: "table", table: key, row, rowEnd, column, columnEnd });
const total = { kind: "cell", source: "table", table: "t3", summary: 0 };

test("two cells make a block, in any direction", () => {
  const source = sourceFor(pages());
  assert.deepEqual(source.rangeBetween(cell("t1", 2, 4), cell("t1", 0, 4)), [block("t1", 0, 2, 4)]);
  assert.deepEqual(source.rangeBetween(cell("t1", 0, 4), cell("t1", 1, 3)), [block("t1", 0, 1, 3, 4)]);
  assert.deepEqual(source.readRange(block("t1", 0, 1, 4)).items.map((item) => [item.text, item.rowLabel, item.page]), [
    ["50.00", "Baris 1 · Sample gasket set", 1], ["176.00", "Baris 2 · Example seal kit", 1],
  ]);
  // Several columns: the column says which number it is.
  assert.deepEqual(source.readRange(block("t1", 0, 0, 3, 4)).items.map((item) => item.rowLabel), ["Baris 1 · Unit price", "Baris 1 · Amount"]);
  assert.equal(source.describeRange([block("t1", 0, 1, 4)]), "Kolom Amount baris 1–2 · Tabel 1 · hal. 1");
  assert.equal(source.describeRange([block("t1", 1, 1, 2, 4)]), "Kolom Qty–Amount baris 2 · Tabel 1 · hal. 1");
});

test("a block runs on over the pages of a continued table, and nowhere else", () => {
  const source = sourceFor(pages());
  const refs = [block("t1", 1, 2, 4), block("t2", 0, 0, 4)];
  assert.deepEqual(source.rangeBetween(cell("t1", 1, 4), cell("t2", 0, 4)), refs);
  assert.deepEqual(source.rangeBetween(cell("t2", 0, 4), cell("t1", 1, 4)), refs);
  assert.equal(source.describeRange(refs), "Kolom Amount baris 2 (hal. 1) sampai baris 1 (hal. 2)");
  assert.equal(source.rangeBetween(cell("t1", 1, 4), cell("t3", 0, 4)), null);
  // The part on page 2 has another column in front: its header finds it.
  const moved = pages();
  Object.assign(moved[1].tables[0], { headers: ["Line", ...HEADERS], column_count: 6, rows: moved[1].tables[0].rows.map((row) => ["x", ...row]) });
  assert.deepEqual(sourceFor(moved).rangeBetween(cell("t1", 1, 4), cell("t2", 0, 5)), [block("t1", 1, 2, 4), block("t2", 0, 0, 5)]);
});

test("overlapping blocks become one, other places stay apart", () => {
  const source = sourceFor(pages());
  assert.deepEqual(source.tidyRanges([block("t2", 0, 0, 4), block("t1", 0, 0, 4), block("t1", 1, 2, 4)]), [block("t1", 0, 2, 4), block("t2", 0, 0, 4)]);
  assert.deepEqual(source.tidyRanges([block("t1", 0, 1, 4), block("t1", 0, 1, 3)]).length, 2);
});

test("the total printed under a table can be used like a cell", () => {
  const source = sourceFor(pages());
  const item = source.readCell(total);
  assert.deepEqual([item.text, item.rowLabel, item.page, item.location.bbox], ["998.00", "TOTAL", 2, [440, 600, 550, 612]]);
  assert.equal(source.describe(total), "TOTAL: 998.00 · Tabel 2 · hal. 2");
});

test("a saved range is added up, once per cell, and goes to Excel as a Σ list", () => {
  const saved = {
    labels: [
      { letter: "A", type: "range", refs: [block("t1", 0, 2, 4), block("t2", 0, 1, 4), block("t1", 1, 1, 4)], name: "Kolom Amount" },
      { letter: "B", type: "cell", refs: [total], name: "TOTAL" },
    ],
    checks: [{ id: "c1", left: ["Σ", "(", "A", ")"], right: ["B"], excluded: [] }],
  };
  const panel = createHitungPanel({ ...sourceFor(pages()), load: () => saved, save: () => {} });
  const [check] = panel.exportChecks();
  assert.equal(check.status, "ok");
  assert.equal(check.title, "Σ(A) = B");
  assert.deepEqual(check.sums[0].items.map((item) => item.values.A.n), [50, 176, 135, 488, 149]);
  assert.equal(check.sums[0].items[3].label, "Baris 1 · Example bearing · hal. 2");
  assert.equal(check.scalars.B.n, 998);
});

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

function openPanel() {
  const page = new Node();
  const under = { target: null };
  globalThis.document = Object.assign(page, {
    createElement: (tag) => new Node(tag), body: new Node(), activeElement: null, scrollingElement: null,
    elementFromPoint: () => under.target, elementsFromPoint: () => [under.target],
  });
  globalThis.window = { innerHeight: 800, innerWidth: 1200 };
  const data = pages();
  let saved = null;
  const scope = new Node();
  const panel = createHitungPanel({
    ...sourceFor(data), scopes: () => [scope], refAt: (target) => target?.ref ?? null, cellsFor: () => [], headerFor: () => null,
    load: () => null, save: (state) => { saved = state; }, setMarks: () => {}, locate: () => {},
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
  };
}

test("dragging over cells puts their sum in the formula and waits for what it should match", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const panel = openPanel();
  panel.drag(cell("t1", 0, 4), cell("t1", 2, 4));
  assert.match(panel.text(), /= ?361/);
  panel.click(cell("t2", 1, 4));
  const check = panel.save();
  assert.deepEqual([check.left, check.right], [["Σ", "(", "A", ")"], ["B"]]);
  assert.deepEqual(panel.labels(), [["A", "range", "Kolom Amount baris 1–3 · Tabel 1 · hal. 1"], ["B", "cell", "Demo pressure gauge: 149.00 · Tabel 1 · hal. 2"]]);
});

test("click, then Shift + click makes the same range; again moves its end, also to the next page", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const panel = openPanel();
  panel.click(cell("t1", 0, 4));
  panel.click(cell("t1", 1, 4), { shiftKey: true });
  assert.match(panel.text(), /= ?226/);
  panel.click(cell("t2", 1, 4), { shiftKey: true });
  assert.match(panel.text(), /= ?998/);
  panel.click(total);
  const check = panel.save();
  assert.deepEqual([check.left, check.right], [["Σ", "(", "A", ")"], ["B"]]);
  // The first click and the shorter range left no labels behind.
  assert.deepEqual(panel.labels().map(([letter, type]) => [letter, type]), [["A", "range"], ["B", "cell"]]);
});

test("a column to match a total with is added up too", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const panel = openPanel();
  panel.drag(cell("t1", 0, 4), cell("t1", 1, 4));
  panel.click({ kind: "column", source: "table", table: "t1", column: 4 });
  const check = panel.save();
  assert.deepEqual(check.right, ["Σ", "(", "B", ")"]);
});

test("an operator after a range goes on with the formula; Ctrl + drag adds to the range", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const panel = openPanel();
  panel.drag(cell("t1", 0, 4), cell("t1", 1, 4));
  panel.drag(cell("t2", 0, 4), cell("t2", 1, 4), { ctrlKey: true });
  assert.match(panel.text(), /Sekarang A berisi 4 angka, jumlah 863/);
  panel.press("−");
  panel.click(cell("t1", 0, 4));
  const check = panel.save();
  assert.deepEqual([check.left, check.right], [["Σ", "(", "A", ")", "-", "B"], []]);
});

test("a drag that ends where it began is a click", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const panel = openPanel();
  panel.drag(cell("t1", 0, 4), cell("t1", 0, 4));
  panel.click(cell("t1", 0, 4));
  assert.deepEqual(panel.save().left, ["A"]);
  assert.equal(panel.labels()[0][1], "cell");
});
