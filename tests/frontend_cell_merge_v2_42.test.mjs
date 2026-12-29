import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const here = (path) => new URL(`../frontend/src/js/${path}`, import.meta.url).href;
const edit = await import(here("table-edit.js"));
const merge = await import(here("cell-merge.js"));
const { blockForClipboard } = await import(here("cell-select.js"));
// extraction-table.js is loaded as a data module, like in the older tests.
const tableText = await readFile(new URL("../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const { buildExportBook } = await import(`data:text/javascript;base64,${Buffer.from(tableText
  .replaceAll('"./correction-library.js"', JSON.stringify(here("correction-library.js")))
  .replaceAll('"./table-edit.js"', JSON.stringify(here("table-edit.js")))
  .replaceAll('"./table-edit-menu.js"', JSON.stringify(here("table-edit-menu.js")))).toString("base64")}`);

// All values are invented.
const sample = (extra = {}) => ({
  table_role: "line_items", is_source_table: true, is_data_table: true, table_index: 1,
  headers: ["No", "Item", "Unit", "Price", "Amount"],
  header_rows: [["No", "Item", "Unit", "Price", "Amount"]],
  column_count: 5,
  rows: [
    ["1", "Seal kit", "SET", "10.00", "20.00"],
    ["", "for pump 2", "", "", ""],
    ["2", "Bearing", "PCS", "5.00", "15.00"],
    ["3", "Gasket", "PCS", "Included", ""],
  ],
  source_bbox: [40, 100, 400, 160],
  cell_source_bboxes: [0, 1, 2, 3].map((row) => [40, 60, 200, 240, 300].map((x, column) => [x, 100 + row * 15, [60, 200, 240, 300, 400][column], 115 + row * 15])),
  cell_review_flags: [0, 1, 2, 3].map((row) => [0, 1, 2, 3, 4].map((column) => row === 1 && column === 1)),
  ...extra,
});
const at = (row, column) => ({ row, column });
const column = (table, index) => table.rows.map((row) => row[index]);

test("cells below each other become one cell and the empty row goes away", () => {
  const table = sample();
  const outcome = edit.joinCells(table, at(1, 1), at(0, 1));
  assert.equal(outcome.ok, true);
  assert.equal(outcome.message, "2 sel digabungkan jadi satu.");
  assert.deepEqual(table.rows, [
    ["1", "Seal kit\nfor pump 2", "SET", "10.00", "20.00"],
    ["2", "Bearing", "PCS", "5.00", "15.00"],
    ["3", "Gasket", "PCS", "Included", ""],
  ]);
  // The box in the PDF covers both cells, and a mark for review stays.
  assert.deepEqual(table.cell_source_bboxes[0][1], [60, 100, 200, 130]);
  assert.equal(table.cell_review_flags[0][1], true);
  assert.equal(table.cell_source_bboxes.length, 3);
  assert.equal(table.row_count, 3);
});

test("three cells down, side by side and a block", () => {
  const down = sample({ rows: [["1", "Hose"], ["", "10 meter"], ["", "red"], ["2", "Clamp"]].map((row) => [...row, "", "", ""]) });
  edit.joinCells(down, at(0, 1), at(2, 1));
  assert.deepEqual(column(down, 1), ["Hose\n10 meter\nred", "Clamp"]);
  assert.deepEqual(column(down, 0), ["1", "2"]);

  const across = sample();
  edit.joinCells(across, at(2, 1), at(2, 2));
  assert.deepEqual(across.rows[2], ["2", "Bearing PCS", "", "5.00", "15.00"]);
  assert.equal(across.rows.length, 4);
  assert.deepEqual(across.cell_source_bboxes[2][1], [60, 130, 240, 145]);

  const block = sample();
  edit.joinCells(block, at(0, 1), at(1, 2));
  assert.equal(block.rows[0][1], "Seal kit SET\nfor pump 2");
  assert.equal(block.rows.length, 3);
});

test("a text that occurs twice is kept twice", () => {
  const table = sample();
  edit.joinCells(table, at(2, 2), at(3, 2));
  assert.equal(table.rows[2][2], "PCS\nPCS");
});

test("a row that still has something in another column stays, and nothing is lost", () => {
  const table = sample();
  table.rows[1][2] = "7";
  const words = (rows) => rows.flat().join(" ").split(/\s+/).filter(Boolean).sort();
  const before = words(table.rows);
  const outcome = edit.joinCells(table, at(0, 1), at(2, 1));
  assert.deepEqual(table.rows.slice(0, 3), [
    ["1", "Seal kit\nfor pump 2\nBearing", "SET", "10.00", "20.00"],
    ["", "", "7", "", ""],
    ["2", "", "PCS", "5.00", "15.00"],
  ]);
  assert.match(outcome.message, /Baris 2, 3 tetap ada karena kolom lain masih berisi/);
  assert.deepEqual(words(table.rows), before);
});

test("random blocks never lose or repeat a word", () => {
  let seed = 7;
  const random = (limit) => { seed = (seed * 16807) % 2147483647; return seed % limit; };
  const words = (rows) => rows.flat().join(" ").split(/\s+/).filter(Boolean).sort();
  for (let round = 0; round < 400; round += 1) {
    const height = 1 + random(6);
    const rows = Array.from({ length: height }, (_, r) => Array.from({ length: 5 }, (_, c) => (random(3) ? `w${r}${c} x${random(4)}` : "")));
    const table = sample({ rows: structuredClone(rows), cell_source_bboxes: undefined, cell_review_flags: undefined });
    const from = at(random(height), random(5));
    const outcome = edit.joinCells(table, from, at(random(height), random(5)));
    assert.deepEqual(words(table.rows), words(rows));
    if (outcome.ok) {
      edit.undoTableEdit(table);
      assert.deepEqual(table.rows, rows);
    }
  }
});

test("joining is one step to undo, and the lines can be split again", () => {
  const table = sample();
  const before = structuredClone(table.rows);
  edit.joinCells(table, at(0, 1), at(1, 1));
  assert.equal(edit.undoTableEdit(table), true);
  assert.deepEqual(table.rows, before);
  assert.equal(table.cell_review_flags[1][1], true);
  assert.equal(edit.redoTableEdit(table), true);
  assert.equal(table.rows.length, 3);
  edit.splitRow(table, 0);
  assert.deepEqual(table.rows, before);
});

test("nothing happens where there is nothing to join", () => {
  const table = sample();
  assert.equal(edit.joinCells(table, at(0, 1), at(0, 1)).ok, false);
  assert.match(edit.joinCells(table, at(1, 2), at(1, 4)).message, /kosong semua/);
  assert.match(edit.joinCells(table, at(3, 3), at(3, 4)).message, /tidak ada yang digabungkan/);
  assert.equal(edit.joinCells(table, at(0, 1), at(9, 1)).ok, false);
  assert.equal(edit.canUndo(table), false);
});

test("two or more numbers are reported, so the user is asked first", () => {
  const numbers = (from, to) => merge.planJoin(sample().rows, merge.rangeBetween(from, to)).numbers;
  assert.deepEqual(numbers(at(0, 3), at(2, 3)), ["10.00", "5.00"]);
  assert.deepEqual(numbers(at(0, 1), at(1, 1)), []);
  assert.deepEqual(numbers(at(2, 2), at(2, 3)), ["5.00"]);
  assert.deepEqual(numbers(at(2, 3), at(3, 4)), ["5.00", "15.00"]);
});

test("header cells are merged and split with their texts", () => {
  const table = sample();
  assert.equal(edit.mergeHeaderCells(table, at(0, 3), at(0, 4)).ok, true);
  assert.deepEqual(table.headers.slice(3), ["Price Amount", "Price Amount"]);
  const wide = table.header_cells.find((cell) => cell.column === 3);
  assert.equal(wide.colspan, 2);
  assert.equal(edit.splitHeaderCell(table, 0, 4).ok, true);
  assert.deepEqual(table.headers, ["No", "Item", "Unit", "Price", "Amount"]);
  assert.equal(table.manual_header_marks.flat().some(Boolean), false);

  // The same with header cells from the source, where one place is empty.
  const drawn = sample({
    headers: ["No", "Item", "", "Price", "Amount"],
    header_rows: [["No", "Item", "", "Price", "Amount"]],
    header_cells: ["No", "Item", "", "Price", "Amount"].flatMap((text, column) => (text ? [{ row: 0, column, rowspan: 1, colspan: 1, text, source_bbox: [column * 60, 80, column * 60 + 60, 100] }] : [])),
  });
  edit.mergeHeaderCells(drawn, at(0, 1), at(0, 2));
  assert.deepEqual(drawn.header_cells.find((cell) => cell.column === 1).source_bbox, [60, 80, 120, 100]);
  assert.deepEqual(drawn.headers.slice(1, 3), ["Item", "Item"]);
  edit.splitHeaderCell(drawn, 0, 1);
  assert.deepEqual(drawn.headers, ["No", "Item", "", "Price", "Amount"]);
});

test("the menu has one way to join cells, and splits header labels only", () => {
  const table = sample();
  const cell = edit.availableActions(table, { rowIndex: 1, columnIndex: 1 });
  assert.equal("mergeRight" in cell || "mergeDown" in cell || "splitMerged" in cell, false);
  assert.equal(cell.splitHeader, false);
  assert.equal(cell.mergeRowUp, true);
  edit.mergeHeaderCells(table, at(0, 3), at(0, 4));
  assert.equal(edit.availableActions(table, { kind: "header", headerRow: 0, columnIndex: 4 }).splitHeader, true);
  assert.equal(edit.availableActions(table, { kind: "header", headerRow: 0, columnIndex: 1 }).splitHeader, false);
});

test("a copied block keeps its lines and cannot start a formula", () => {
  const table = sample();
  table.rows[2][1] = "=HYPERLINK(1)";
  edit.joinCells(table, at(0, 1), at(1, 1));
  const { plain, html } = blockForClipboard({ table, kind: "cell", range: { row0: 0, row1: 1, column0: 0, column1: 1 } });
  assert.equal(plain, "1\t\"Seal kit\nfor pump 2\"\r\n2\t'=HYPERLINK(1)");
  assert.match(html, /<td>Seal kit<br[^>]*>for pump 2<\/td>/);
  assert.equal(html.match(/<tr>/g).length, 2);
});

test("the document export has the joined table, without covered cells", () => {
  const table = sample();
  edit.joinCells(table, at(0, 1), at(1, 1));
  const [block] = buildExportBook({ mode: "pages", documents: [{ name: "inv.pdf", pages: [{ page_number: 1, tables: [table] }] }] }).sheets[0].blocks;
  assert.equal(block.merges, undefined);
  assert.equal(block.rows.length, 3);
  assert.equal(block.rows[0][1].replace(/\s+/g, " "), "Seal kit for pump 2");
  assert.deepEqual(block.rows.map((row) => row[4]), ["20.00", "15.00", ""]);
});

test("text carried over from the previous page joins the last item in the document export", () => {
  const group = (position) => ({ id: "lanjutan-1-1", position, count: 2, pages: [1, 2], first_page: 1, total_rows: 6 });
  const first = sample({ continuation_group: group(0) });
  const second = sample({
    continuation_group: group(1),
    rows: [["4", "Hose", "ROL", "7.00", "7.00"], ["5", "Clamp", "PCS", "1.00", "2.00"]],
    context_rows: [{
      type: "previous_page_continuation", column_index: 1, text: "FOR COOLING WATER", before_row: 0,
      source_bbox: [60, 92, 200, 99], continues: { page_number: 1, table_index: 0, row_index: 3 },
    }],
  });
  const book = buildExportBook({ mode: "pages", documents: [{ name: "inv.pdf", pages: [{ page_number: 1, tables: [first] }, { page_number: 2, tables: [second] }] }] });
  const rows = book.sheets.flatMap((sheet) => sheet.blocks.flatMap((block) => block.rows));
  const items = rows.filter((row) => /^\d+$/.test(row[0]));
  assert.deepEqual(items.map((row) => row[0]), ["1", "2", "3", "4", "5"]);
  assert.equal(items[2][1].replace(/\s+/g, " "), "Gasket FOR COOLING WATER");
  assert.equal(items[3][1], "Hose");
  assert.equal(rows.some((row) => row.join("").trim() === "FOR COOLING WATER"), false);
});
