import assert from "node:assert/strict";
import test from "node:test";

const edit = await import(new URL("../frontend/src/js/table-edit.js", import.meta.url).href);

// All values are invented.
function sampleTable() {
  return {
    headers: ["", "", "", "", "", "HS code"],
    header_rows: [["", "", "", "", "", "HS code"]],
    header_cells: [{ row: 0, column: 5, rowspan: 1, colspan: 1, text: "HS code", source_bbox: [489, 320, 525, 331] }],
    rows: [
      ["1", "Main Body Spare Kit", "2 sets", "310,000", "620,000", "99001100"],
      ["2", "Pilot Valve Spare Kit", "2 sets", "150,000", "300,000", "99001100"],
    ],
    row_source_bboxes: [[110, 340, 530, 352], [110, 357, 530, 369]],
    cell_source_bboxes: [
      [[118, 340, 123, 351], [168, 340, 260, 351], [330, 340, 360, 351], [385, 340, 424, 351], [445, 340, 482, 351], [489, 340, 531, 351]],
      [[118, 357, 123, 368], [168, 357, 262, 368], [330, 357, 360, 368], [385, 357, 424, 368], [445, 357, 482, 368], [489, 357, 531, 368]],
    ],
    cell_review_flags: [[false, false, false, true, false, false], [false, false, false, false, false, false]],
    rows_need_review: [true, false],
    review_issues: [
      { code: "x", message: "Cek harga", row_index: 0, column_index: 3 },
      { code: "y", message: "Cek baris dua", row_index: 1 },
    ],
    column_count: 6,
    row_count: 2,
  };
}

test("inserting a row keeps boxes and yellow marks on their values; undo and redo work", () => {
  const table = sampleTable();
  edit.insertRow(table, 0, "above");
  assert.deepEqual(table.rows[0], ["", "", "", "", "", ""]);
  assert.equal(table.rows[1][1], "Main Body Spare Kit");
  assert.deepEqual(table.row_source_bboxes[1], [110, 340, 530, 352]);
  assert.equal(table.cell_review_flags[1][3], true);
  assert.equal(table.rows_need_review[1], true);
  assert.equal(table.review_issues[0].row_index, 1);
  assert.equal(table.row_count, 3);
  assert.equal(edit.editCount(table), 1);

  assert.equal(edit.undoTableEdit(table), true);
  assert.equal(table.rows.length, 2);
  assert.equal(table.rows[0][1], "Main Body Spare Kit");
  assert.equal(edit.redoTableEdit(table), true);
  assert.equal(table.rows.length, 3);
});

test("deleting a row drops review items that only pointed at it", () => {
  const table = sampleTable();
  edit.deleteRow(table, 1);
  assert.equal(table.rows.length, 1);
  assert.deepEqual(table.review_issues.map((issue) => issue.code), ["x"]);
});

test("inserting and deleting columns moves header cells, Paraf columns and issues", () => {
  const table = { ...sampleTable(), signature_columns: [4], signature_cell_text: { "0:4": "WM" } };
  edit.insertColumn(table, 0, "left");
  assert.equal(table.column_count, 7);
  assert.equal(table.header_cells[0].column, 6);
  assert.deepEqual(table.signature_columns, [5]);
  assert.deepEqual(Object.keys(table.signature_cell_text), ["0:5"]);
  assert.equal(table.review_issues[0].column_index, 4);
  edit.deleteColumn(table, 5);
  assert.deepEqual(table.signature_columns, []);
  assert.equal(table.header_cells[0].column, 5);
  assert.equal(table.rows[0][5], "99001100");
});

test("splitting '2 sets' gives two columns with the new names and keeps HS code over its column", () => {
  const table = sampleTable();
  const preview = edit.previewSplit(table, 2, "first-space");
  assert.deepEqual(preview[0], ["2 sets", "2", "sets"]);
  edit.splitColumn(table, 2, { mode: "first-space", leftName: "Qty", rightName: "Satuan" });
  assert.deepEqual(table.rows[0], ["1", "Main Body Spare Kit", "2", "sets", "310,000", "620,000", "99001100"]);
  assert.equal(table.headers[2], "Qty");
  assert.equal(table.headers[3], "Satuan");
  assert.equal(table.headers[6], "HS code");
  const hs = table.header_cells.find((cell) => cell.text === "HS code");
  assert.equal(hs.column, 6);
  assert.deepEqual(table.cell_source_bboxes[0][3], [330, 340, 360, 351]);
  assert.equal(table.manual_cell_marks[0][2], true);
  assert.equal(table.manual_header_marks[0][3], true);
});

test("split modes: last space and number / letter boundary", () => {
  assert.deepEqual(edit.splitCellText("Tali tambang 12mm", "last-space"), ["Tali tambang", "12mm"]);
  assert.deepEqual(edit.splitCellText("10Rol", "number-letter"), ["10", "Rol"]);
  assert.deepEqual(edit.splitCellText("PCS 25", "number-letter"), ["PCS", "25"]);
  assert.deepEqual(edit.splitCellText("tanpa", "first-space"), ["tanpa", ""]);
});

test("merging a column with its right neighbour joins cells and labels", () => {
  const table = {
    headers: ["Item", "Tax", "%", "Net"],
    header_rows: [["Item", "Tax", "%", "Net"]],
    header_cells: [
      { row: 0, column: 0, rowspan: 1, colspan: 1, text: "Item" },
      { row: 0, column: 1, rowspan: 1, colspan: 1, text: "Tax" },
      { row: 0, column: 2, rowspan: 1, colspan: 1, text: "%" },
      { row: 0, column: 3, rowspan: 1, colspan: 1, text: "Net" },
    ],
    rows: [["Seal", "", "11", "100"]],
    cell_source_bboxes: [[[1, 1, 2, 2], null, [5, 1, 6, 2], [7, 1, 8, 2]]],
  };
  edit.mergeColumnRight(table, 1);
  assert.deepEqual(table.headers, ["Item", "Tax %", "Net"]);
  assert.deepEqual(table.rows[0], ["Seal", "11", "100"]);
  assert.deepEqual(table.header_cells.map((cell) => [cell.column, cell.text]), [[0, "Item"], [1, "Tax %"], [2, "Net"]]);
  assert.deepEqual(table.cell_source_bboxes[0][1], [5, 1, 6, 2]);
});

test("shifting cells right and left fixes a row that slid one column", () => {
  const table = { headers: ["No", "Barang", "Qty", "Harga"], rows: [["1", "", "Kabel", "5"], ["2", "Lampu", "3", ""]] };
  assert.equal(edit.availableActions(table, { rowIndex: 0, columnIndex: 2 }).shiftLeft, true);
  edit.shiftCells(table, 0, 2, "left");
  assert.deepEqual(table.rows[0], ["1", "Kabel", "5", ""]);
  edit.shiftCells(table, 1, 1, "right");
  assert.deepEqual(table.rows[1], ["2", "", "Lampu", "3"]);
  // Last cell filled: a column is added so nothing is lost.
  edit.shiftCells(table, 1, 1, "right");
  assert.equal(table.column_count, 5);
  assert.deepEqual(table.rows[1], ["2", "", "", "Lampu", "3"]);
  assert.equal(edit.shiftCells(table, 1, 3, "left").ok, true);
  assert.equal(edit.shiftCells(table, 0, 1, "left").ok, false);
});

test("a row can become the header, and a header can go back to data", () => {
  const table = { headers: ["", "", ""], header_rows: [["", "", ""]], header_cells: [], rows: [["No", "Barang", "Qty"], ["1", "Lampu", "3"]] };
  edit.promoteRowToHeader(table, 0);
  assert.deepEqual(table.headers, ["No", "Barang", "Qty"]);
  assert.deepEqual(table.rows, [["1", "Lampu", "3"]]);
  edit.demoteHeaderRow(table, 0);
  assert.deepEqual(table.rows[0], ["No", "Barang", "Qty"]);
  assert.deepEqual(table.headers, ["", "", ""]);
});

test("promoting with an existing header adds a second header row", () => {
  const table = sampleTable();
  edit.promoteRowToHeader(table, 0);
  assert.equal(table.header_rows.length, 2);
  assert.equal(table.headers[5], "HS code / 99001100");
  assert.equal(table.header_cells.filter((cell) => cell.row === 1).length, 6);
});

test("adding a header row is refused while the only header row is still empty", () => {
  const table = { headers: ["", ""], rows: [["a", "b"]] };
  assert.equal(edit.addHeaderRow(table).ok, false);
  const named = { headers: ["Qty", "Unit"], header_rows: [["Qty", "Unit"]], rows: [["1", "pcs"]] };
  assert.equal(edit.addHeaderRow(named).ok, true);
  assert.equal(named.header_rows.length, 2);
});

test("splitting a two-line row and joining rows back", () => {
  const table = { headers: ["No", "Barang"], rows: [["1\n2", "Lampu\nKabel"], ["3", "Saklar"]], row_source_bboxes: [[0, 0, 10, 20], [0, 21, 10, 30]] };
  assert.equal(edit.availableActions(table, { rowIndex: 0 }).splitRow, true);
  edit.splitRow(table, 0);
  assert.deepEqual(table.rows, [["1", "Lampu"], ["2", "Kabel"], ["3", "Saklar"]]);
  edit.mergeRowUp(table, 1);
  assert.deepEqual(table.rows, [["1\n2", "Lampu\nKabel"], ["3", "Saklar"]]);
});

test("back to the extracted result restores everything and can itself be undone", () => {
  const table = sampleTable();
  edit.deleteColumn(table, 0);
  edit.insertRow(table, 0, "below");
  assert.equal(edit.canRevert(table), true);
  edit.revertTable(table);
  assert.deepEqual(table.rows, sampleTable().rows);
  assert.equal(edit.editCount(table), 0);
  assert.ok(table.manual_original);
  assert.equal("manual_original" in table.manual_original, false);
  edit.undoTableEdit(table);
  assert.equal(table.rows.length, 3);
});
