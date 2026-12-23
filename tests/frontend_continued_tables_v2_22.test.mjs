import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const correctionLibraryUrl = new URL("../frontend/src/js/correction-library.js", import.meta.url).href;
const source = await readFile(new URL("../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const resolved = source.replaceAll('"./correction-library.js"', JSON.stringify(correctionLibraryUrl)).replaceAll('"./table-edit.js"', JSON.stringify(new URL("../frontend/src/js/table-edit.js", import.meta.url).href)).replaceAll('"./table-edit-menu.js"', JSON.stringify(new URL("../frontend/src/js/table-edit-menu.js", import.meta.url).href));
const { buildExportBook, continuationText } = await import(`data:text/javascript;base64,${Buffer.from(resolved).toString("base64")}`);

const headers = ["Line No.", "Item", "Qty"];
const part = (pageNumber, position, rows, extra = {}) => ({
  page_number: pageNumber,
  tables: [{
    table_role: "line_items", is_source_table: true, is_data_table: true, table_index: 1,
    headers, column_count: 3, rows, source_bbox: [40, 80, 550, 700],
    continuation_group: { id: "lanjutan-1-1", position, count: 3, pages: [1, 2, 3], first_page: 1, total_rows: 5 },
    ...extra,
  }],
});
const pages = [
  part(1, 0, [["1", "Rice", "2"], ["2", "Salt", "1"]]),
  part(2, 1, [["3", "Sugar", "4"], ["4", "Tea", "5"]]),
  part(3, 2, [["5", "Milk", "6"]]),
];

test("a table continued over pages is exported once, header once, rows in order", () => {
  const book = buildExportBook({ mode: "pages", documents: [{ name: "dn.pdf", pages }] });
  assert.equal(book.sheets.length, 1);
  assert.equal(book.sheets[0].name, "Halaman 1-3");
  const [block] = book.sheets[0].blocks;
  assert.deepEqual(block.header, headers);
  assert.deepEqual(block.rows.map((row) => row[0]), ["1", "2", "3", "4", "5"]);
  assert.match(block.subtitle, /Halaman 1–3 · 5 baris · satu tabel bersambung di 3 halaman/);
  assert.deepEqual(book.contents.map((entry) => entry.note), ["", "lanjutan tabel dari Halaman 1", "lanjutan tabel dari Halaman 1"]);
});

test("documents mode also merges the continued table into one block", () => {
  const book = buildExportBook({ mode: "documents", documents: [{ name: "dn.pdf", pages }] });
  assert.equal(book.sheets[0].blocks.length, 1);
  assert.equal(book.sheets[0].blocks[0].rows.length, 5);
  assert.match(book.sheets[0].blocks[0].title, /^Hal\. 1–3 · Tabel 1/);
});

test("an incomplete chain falls back to page-by-page export", () => {
  const book = buildExportBook({ mode: "pages", documents: [{ name: "dn.pdf", pages: pages.slice(0, 2) }] });
  assert.equal(book.sheets.length, 2);
  assert.equal(book.sheets[0].blocks[0].rows.length, 2);
  assert.equal(book.sheets[1].blocks[0].rows.length, 2);
});

test("other tables on a continuation page stay on that page", () => {
  const withSummary = pages.map((page) => ({ ...page, tables: [...page.tables] }));
  withSummary[2].tables.push({
    table_role: "line_items", is_source_table: true, is_data_table: true, table_index: 2,
    headers: ["Total", "USD"], column_count: 2, rows: [["Total", "99"]], source_bbox: [40, 720, 550, 760],
  });
  const book = buildExportBook({ mode: "pages", documents: [{ name: "dn.pdf", pages: withSummary }] });
  assert.deepEqual(book.sheets.map((sheet) => sheet.name), ["Halaman 1-3", "Halaman 3"]);
  assert.deepEqual(book.sheets[1].blocks[0].rows, [["Total", "99"]]);
});

test("the view names the part of a continued table", () => {
  assert.equal(continuationText(pages[1].tables[0]), " · bagian 2 dari 3, tabel bersambung hal. 1–3 (5 baris)");
  assert.equal(continuationText({ rows: [] }), "");
});
