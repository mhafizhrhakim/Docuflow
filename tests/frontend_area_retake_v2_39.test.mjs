import assert from "node:assert/strict";
import test from "node:test";

const geometry = await import(new URL("../frontend/src/js/area-geometry.js", import.meta.url).href);
const edit = await import(new URL("../frontend/src/js/table-edit.js", import.meta.url).href);

// All values are invented; the layout follows a quotation with item numbers,
// "2 sets", and amounts printed with a separate "¥".
function detectedTable() {
  return {
    table_index: 0,
    source_page: 1,
    headers: ["", "", "", "", "", "HS code"],
    header_rows: [["", "", "", "", "", "HS code"]],
    rows: [
      ["1", "Sample Body Kit", "2 sets", "310,000", "620,000", "84819000"],
      ["2", "Example Valve Kit", "2 sets", "150,000", "300,000", "84819000"],
    ],
    row_count: 2,
    column_count: 6,
    source_bbox: [114.8, 318.6, 531.6, 369.0],
    row_source_bboxes: [[114.8, 336.6, 531.6, 352.4], [115.5, 353.5, 531.3, 369.0]],
    cell_source_bboxes: [
      [[114.8, 338.7, 125.6, 352.4], [169.2, 338.0, 276.8, 352.4], [330.4, 336.9, 357.8, 351.7], [390.5, 336.6, 422.6, 351.0], [448.1, 337.3, 482.7, 349.9], [488.1, 337.3, 531.6, 349.9]],
      [[115.5, 355.0, 125.0, 369.0], [169.0, 355.0, 276.0, 369.0], [330.4, 354.0, 357.8, 368.0], [390.5, 354.0, 422.0, 368.0], [448.0, 354.0, 482.5, 368.0], [488.0, 354.0, 531.3, 368.0]],
    ],
  };
}

const WORDS = [
  ["1", 114.8, 338.7, 125.6, 352.4],
  ["Sample", 169.2, 338.0, 205.0, 352.4], ["Body", 208.0, 338.0, 232.0, 352.4], ["Kit", 235.0, 338.0, 276.8, 352.4],
  ["2", 330.4, 336.9, 335.0, 351.7], ["sets", 342.3, 336.9, 358.9, 351.7], ["¥", 371.1, 336.9, 375.4, 351.7],
  ["310,000", 390.5, 336.6, 422.6, 351.0], ["¥", 431.2, 337.0, 435.5, 350.0],
  ["620,000", 448.1, 337.3, 482.7, 349.9], ["84819000", 488.1, 337.3, 531.6, 349.9],
];

test("the area of a table covers its data rows, not the header row", () => {
  const area = geometry.tableArea(detectedTable());
  assert.ok(area[1] > 330 && area[1] < 336.6, `top ${area[1]}`);
  assert.ok(area[3] >= 369.0, `bottom ${area[3]}`);
  assert.ok(area[0] < 114.8 && area[2] > 531.6);
});

test("column lines fall between the columns, and a lone ¥ stays with its amount", () => {
  const lines = geometry.tableColumnLines(detectedTable(), WORDS);
  assert.equal(lines.length, 5);
  // Between "2 sets" and "¥ 310,000": left of the ¥ (371.1), right of "sets" (358.9).
  assert.ok(lines[2] > 358.9 && lines[2] < 371.1, `line ${lines[2]}`);
  // Between "310,000" and "¥ 620,000": left of the second ¥ (431.2).
  assert.ok(lines[3] > 422.6 && lines[3] < 431.2, `line ${lines[3]}`);
  // Without words in a gap, the middle of the gap.
  assert.equal(lines[4], Math.round(((482.7 + 488.1) / 2) * 10) / 10);
});

test("a box that covers a detected table finds it, with its number", () => {
  const first = detectedTable();
  const second = { ...detectedTable(), source_bbox: [380, 380, 530, 420], row_source_bboxes: [[380, 380, 530, 420]], cell_source_bboxes: [] };
  const ordered = [first, second];
  assert.equal(geometry.coveredTable(ordered, [110, 334, 540, 372])?.number, 1);
  assert.equal(geometry.coveredTable(ordered, [375, 378, 535, 425])?.number, 2);
  assert.equal(geometry.coveredTable(ordered, [40, 600, 200, 700]), null);
});

test("replacing a table keeps its place and can be undone, and revert gives the extracted table", () => {
  const table = detectedTable();
  table.user_title = "Items";
  const content = {
    headers: ["", "", "", "", "", ""],
    rows: [["1", "Sample Body Kit", "2 sets", "¥ 310,000", "¥ 620,000", "84819000"]],
    row_count: 1,
    column_count: 6,
    manual_area: true,
    table_title: "Area pilihan",
    table_title_source: "area",
  };
  assert.equal(edit.replaceTableContent(table, content), true);
  assert.equal(table.rows[0][3], "¥ 310,000");
  assert.equal(table.table_index, 0);
  assert.equal(table.user_title, "Items");
  assert.equal(table.manual_area, true);
  assert.equal(edit.editCount(table), 1);
  assert.equal(edit.canUndo(table), true);

  assert.equal(edit.undoTableEdit(table), true);
  assert.equal(table.rows[0][3], "310,000");
  assert.equal(table.manual_area, undefined);
  assert.equal(edit.editCount(table), 0);

  edit.redoTableEdit(table);
  assert.equal(table.rows[0][3], "¥ 310,000");
  edit.revertTable(table);
  assert.equal(table.rows[0][3], "310,000");
  assert.equal(table.rows.length, 2);
});
