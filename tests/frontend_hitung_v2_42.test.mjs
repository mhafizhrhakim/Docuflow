import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

// extraction-table.js imports siblings by relative path; load it as a data
// module with those paths made absolute (as the v2.22 tests do).
const here = (path) => new URL(`../frontend/src/js/${path}`, import.meta.url).href;
const tableSource = await readFile(new URL("../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const tableUrl = `data:text/javascript;base64,${Buffer.from(tableSource
  .replaceAll('"./correction-library.js"', JSON.stringify(here("correction-library.js")))
  .replaceAll('"./table-edit.js"', JSON.stringify(here("table-edit.js")))
  .replaceAll('"./table-edit-menu.js"', JSON.stringify(here("table-edit-menu.js")))).toString("base64")}`;
const { buildExportBook } = await import(tableUrl);
const sourcesText = await readFile(new URL("../frontend/src/js/hitung-sources.js", import.meta.url), "utf8");
const sources = await import(`data:text/javascript;base64,${Buffer.from(sourcesText
  .replaceAll('"./extraction-table.js"', JSON.stringify(tableUrl))
  .replaceAll('"./table-places.js"', JSON.stringify(here("table-places.js")))
  .replaceAll('"./table-edit.js"', JSON.stringify(here("table-edit.js")))
  .replaceAll('"./hitung-formula.js"', JSON.stringify(here("hitung-formula.js")))).toString("base64")}`);
const { createHitungPanel } = await import(here("hitung-panel.js"));
const { pageRange } = await import(here("hitung-formula.js"));

// Invented invoice continued over two pages: 3 rows, then 2 rows.
const HEADERS = ["No", "Description", "Qty", "Unit price", "Amount"];
const group = (position) => ({ id: "lanjutan-1-1", position, count: 2, pages: [1, 2], first_page: 1, total_rows: 5 });
const table = (key, position, rows, extra = {}) => ({
  hitung_key: key, table_role: "line_items", is_source_table: true, is_data_table: true, table_index: 1,
  headers: HEADERS, column_count: 5, rows, source_bbox: [40, 80, 550, 400], continuation_group: group(position), ...extra,
});
const pages = () => [
  { page_number: 1, tables: [table("t1", 0, [["1", "Sample gasket set", "4", "12,500", "50,000"], ["2", "Example seal kit", "2", "88,000", "176,000"], ["3", "Test valve spring", "3", "45,000", "135,000"]])] },
  { page_number: 2, tables: [table("t2", 1, [["4", "Example bearing", "8", "61,000", "488,000"], ["5", "Demo pressure gauge", "2", "74,500", "149,000"]])] },
];
const sourceFor = (data) => sources.tableSource({
  find: (key) => sources.findInPages(data, key),
  siblings: (key) => sources.continuedTables(data, key),
  scopes: () => [],
});
const column = (key, index) => ({ kind: "column", source: "table", table: key, column: index });

test("page ranges read naturally", () => {
  assert.equal(pageRange([2, 1, 3]), "1–3");
  assert.equal(pageRange([1, 3]), "1, 3");
  assert.equal(pageRange([4]), "4");
  assert.equal(pageRange([]), "");
});

test("a column of a continued table brings the same column of the next page", () => {
  const data = pages();
  const source = sourceFor(data);
  assert.deepEqual(sources.continuedTables(data, "t2").map((part) => part.key), ["t1", "t2"]);
  assert.deepEqual(source.linkedColumns(column("t1", 4)), [column("t1", 4), column("t2", 4)]);
  assert.equal(source.describeColumns([column("t1", 4), column("t2", 4)]), "Kolom Amount · Tabel 1 · hal. 1–2");
  assert.deepEqual(source.orderOf(column("t2", 4)), [2, 1]);
  assert.equal(source.pageOf(column("t2", 4)), 2);
  // Page 2 printed an extra first column: the header still finds Amount.
  data[1].tables[0].headers = ["Line", ...HEADERS];
  data[1].tables[0].column_count = 6;
  data[1].tables[0].rows = data[1].tables[0].rows.map((row) => ["x", ...row]);
  assert.deepEqual(source.linkedColumns(column("t1", 4)), [column("t1", 4), column("t2", 5)]);
  // A table that does not continue keeps its single column.
  const lone = [{ page_number: 1, tables: [{ ...table("t9", 0, [["1", "a", "1", "1", "1"]]), continuation_group: undefined }] }];
  assert.deepEqual(sourceFor(lone).linkedColumns(column("t9", 2)), [column("t9", 2)]);
});

test("the document export tells which table row each sheet row is", () => {
  const data = pages();
  data[0].tables[0].context_rows = [{ text: "Section B", type: "section", source_bbox: [40, 200, 300, 210], __beforeRow: 2 }];
  const book = buildExportBook({ mode: "pages", documents: [{ name: "inv.pdf", pages: data }] });
  const [block] = book.sheets[0].blocks;
  assert.equal(block.rows.length, block.row_refs.length);
  const refs = block.row_refs.filter(Boolean);
  assert.deepEqual(refs, [["t1", 0], ["t1", 1], ["t1", 2], ["t2", 0], ["t2", 1]]);
  block.row_refs.forEach((ref, index) => {
    if (ref) assert.equal(block.rows[index][0], String(ref[0] === "t1" ? ref[1] + 1 : ref[1] + 4));
  });
  // Tables Hitung never touched carry no row refs.
  const plain = pages().map((page) => ({ ...page, tables: page.tables.map(({ hitung_key: _key, ...rest }) => rest) }));
  assert.equal(buildExportBook({ mode: "pages", documents: [{ name: "inv.pdf", pages: plain }] }).sheets[0].blocks[0].row_refs, undefined);
});

test("a label over two pages numbers its rows on and exports the cells it used", () => {
  const data = pages();
  const labels = ["A", "B", "C"].map((letter, index) => ({
    letter, type: "column", refs: [column("t1", index + 2), column("t2", index + 2)], name: `Kolom ${HEADERS[index + 2]} · Tabel 1 · hal. 1–2`,
  }));
  labels.push({ letter: "D", type: "cell", refs: [{ kind: "cell", source: "table", table: "t2", row: 1, column: 4 }], name: "149,000" });
  const saved = {
    labels,
    checks: [
      { id: "c1", left: ["A", "*", "B"], right: ["C"], excluded: [] },
      { id: "c2", left: ["Σ", "(", "C", ")"], right: ["998000"], excluded: [] },
    ],
  };
  const panel = createHitungPanel({ ...sourceFor(data), scopes: () => [], load: () => saved, save: () => {} });
  const [rows, total] = panel.exportChecks();
  assert.equal(rows.mode, "rows");
  assert.match(rows.summary, /5 dari 5 cocok · halaman 1–2/);
  assert.deepEqual(rows.rows.map((row) => row.label), [
    "Baris 1 · Sample gasket set · hal. 1", "Baris 2 · Example seal kit · hal. 1", "Baris 3 · Test valve spring · hal. 1",
    "Baris 4 · Example bearing · hal. 2", "Baris 5 · Demo pressure gauge · hal. 2",
  ]);
  assert.deepEqual(rows.rows[3].cells, {
    A: { table: "t2", row: 0, column: 2 }, B: { table: "t2", row: 0, column: 3 }, C: { table: "t2", row: 0, column: 4 },
  });
  assert.equal(total.status, "ok");
  assert.equal(total.sums[0].items.length, 5);
  assert.equal(total.sums[0].items[4].label, "Baris 5 · Demo pressure gauge · hal. 2");
  assert.deepEqual(panel.rowCheckTitles(), ["A × B"]);
});

test("a label missing a page says how to add it", () => {
  const data = pages();
  const saved = {
    labels: [
      { letter: "A", type: "column", refs: [column("t1", 2), column("t2", 2)], name: "Qty" },
      { letter: "B", type: "column", refs: [column("t1", 3)], name: "Unit price" },
    ],
    checks: [{ id: "c1", left: ["A", "*", "B"], right: [], excluded: [] }],
  };
  const panel = createHitungPanel({ ...sourceFor(data), scopes: () => [], load: () => saved, save: () => {} });
  const [check] = panel.exportChecks();
  assert.equal(check.status, "error");
  assert.match(check.summary, /Label A berisi halaman 1–2, label B hanya halaman 1\. Ctrl \+ klik judul kolom B di halaman 2/);
});
