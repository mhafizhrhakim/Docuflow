import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const correctionLibraryUrl = new URL("../frontend/src/js/correction-library.js", import.meta.url).href;
const source = await readFile(new URL("../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const resolved = source.replaceAll('"./correction-library.js"', JSON.stringify(correctionLibraryUrl)).replaceAll('"./table-edit.js"', JSON.stringify(new URL("../frontend/src/js/table-edit.js", import.meta.url).href)).replaceAll('"./table-edit-menu.js"', JSON.stringify(new URL("../frontend/src/js/table-edit-menu.js", import.meta.url).href));
const { serializeTablesForCopy, buildExportBook } = await import(`data:text/javascript;base64,${Buffer.from(resolved).toString("base64")}`);

// Invented data: two groups of items, the second opened by a "Type:" line
// printed between two items.
const table = {
  table_role: "line_items", is_source_table: true, is_data_table: true, table_index: 1,
  headers: ["No.", "Description", "Quantity", "Unit Price", "Discount %", "Net Price", "Amount"],
  column_count: 7,
  source_bbox: [30, 366, 540, 520],
  rows: [
    ["5101", "Bearing housing, front", "2", "1200,00", "10", "1080,00", "2160,00"],
    ["5102", "Shaft seal kit", "4", "85,00", "10", "76,50", "306,00"],
    ["F1", "Freight charge", "1", "350,00", "", "350,00", "350,00"],
  ],
  row_source_bboxes: [[30, 391, 540, 398], [30, 401, 540, 408], [30, 421, 540, 428]],
  row_continuations: [[], [], []],
  context_rows: [
    { type: "section_context", text: "Type: Hydraulic Pump Model K-40", column_index: 1, source_bbox: [90, 381, 200, 388] },
    { type: "section_context", text: "Type: Freight", column_index: 1, source_bbox: [90, 411, 132, 418], section_between_items: true },
  ],
};

test("a section line printed between two items is exported between them", () => {
  const lines = serializeTablesForCopy({ tables: [table] }).split("\r\n");
  const descriptions = lines.slice(1).map((line) => line.split("\t")[1].replace(/^"|"$/g, ""));
  assert.deepEqual(descriptions, [
    "Type: Hydraulic Pump Model K-40",
    "Bearing housing, front",
    "Shaft seal kit",
    "Type: Freight",
    "Freight charge",
  ]);
});

test("the workbook keeps the same order as the screen", () => {
  const book = buildExportBook({ mode: "pages", documents: [{ name: "contoh.pdf", pages: [{ page_number: 1, tables: [table] }] }] });
  const rows = book.sheets[0].blocks[0].rows.map((row) => row[1]);
  assert.deepEqual(rows.slice(0, 5), [
    "Type: Hydraulic Pump Model K-40",
    "Bearing housing, front",
    "Shaft seal kit",
    "Type: Freight",
    "Freight charge",
  ]);
});
