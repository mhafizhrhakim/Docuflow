import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const here = (path) => new URL(`../frontend/src/js/${path}`, import.meta.url).href;
const lines = await import(here("table-lines.js"));
const edit = await import(here("table-edit.js"));
const { createLineReader } = await import(here("printed-lines.js"));
const tableText = await readFile(new URL("../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const { buildExportBook } = await import(`data:text/javascript;base64,${Buffer.from(tableText
  .replaceAll('"./correction-library.js"', JSON.stringify(here("correction-library.js")))
  .replaceAll('"./table-edit.js"', JSON.stringify(here("table-edit.js")))
  .replaceAll('"./table-edit-menu.js"', JSON.stringify(here("table-edit-menu.js")))).toString("base64")}`);

// An invented invoice: a header, three items, and a total below the table.
const X = [40, 70, 200, 240, 300, 370];
const ROWS = [["1", "Seal kit for pump", "2", "10.00", "20.00"], ["2", "Bearing", "3", "5.00", "15.00"], ["3", "Gasket", "1", "7.50", "7.50"]];
const HEAD = ["No", "Item", "Qty", "Price", "Amount"];
const spread = (text, x, y) => {
  let at = x + 4;
  return text.split(" ").map((word) => { const box = [word, at, y + 3, at + word.length * 5, y + 11]; at += word.length * 5 + 3; return box; });
};
const page = ({ rows = ROWS, head = HEAD, top = 100, extra = [] } = {}) => [
  ...head.flatMap((text, column) => (text ? spread(text, X[column], top) : [])),
  ...rows.flatMap((row, r) => row.flatMap((text, column) => (text ? spread(text, X[column], top + 15 * (r + 1)) : []))),
  ...extra,
];
const cell = (row, column, top = 100) => [X[column], top + 15 * row, X[column + 1], top + 15 * (row + 1)];
const invoice = (extra = {}) => ({
  table_role: "line_items", is_source_table: true, is_data_table: true, table_index: 1,
  headers: [...HEAD], header_rows: [[...HEAD]], header_detected: true, column_count: 5, row_count: 3,
  header_cells: HEAD.map((text, column) => ({ row: 0, column, rowspan: 1, colspan: 1, text, source_bbox: cell(0, column) })),
  rows: structuredClone(ROWS),
  cell_source_bboxes: ROWS.map((_row, r) => HEAD.map((_text, column) => cell(r + 1, column))),
  row_source_bboxes: ROWS.map((_row, r) => [X[0], 115 + 15 * r, X[5], 130 + 15 * r]),
  cell_review_flags: ROWS.map(() => HEAD.map(() => false)),
  source_bbox: [X[0], 100, X[5], 160],
  ...extra,
});
const open = (table = invoice(), words = page()) => ({ table, ...lines.readLines(table, words) });
const texts = (plan) => plan.rows.map((row) => row.map((item) => item.text));
const header = (plan) => plan.header.map((item) => [item.row, item.column, item.rowspan, item.colspan, item.text]);
const words = (values) => values.flat(3).join(" ").split(/\s+/).filter(Boolean).sort();

test("the lines of a table give the table back as it is", () => {
  const { source, state } = open();
  assert.deepEqual(state.xs.map((line) => line.at), [70, 200, 240, 300]);
  assert.deepEqual(state.ys.map((line) => line.at), [115, 130, 145]);
  assert.equal(state.limit, state.ys[0].id);
  const plan = lines.arrange(source, state);
  assert.equal(plan.changed, false);
  assert.deepEqual(texts(plan), ROWS);
  assert.deepEqual(plan.rowSources, [0, 1, 2]);
  assert.deepEqual(plan.left, []);
});

test("without cell boxes the cells and labels are found by their words", () => {
  const table = invoice({ cell_source_bboxes: undefined, header_cells: [] });
  const { source, state } = open(table);
  assert.equal(state.xs.length, 4);
  assert.equal(source.headerCount, 1);
  assert.equal(lines.arrange(source, state).changed, false);
  // Nothing at all to go by: there is nothing to show.
  assert.equal(lines.readLines({ headers: ["A"], rows: [["1"]] }, []), null);
});

test("moving a column line moves the words it passes, and nothing else", () => {
  const { source, state } = open();
  const plan = lines.arrange(source, lines.moveLine(state, state.xs[1].id, 140));
  // "pump" stands at 133–153: more than half of it is past the line now.
  assert.deepEqual(plan.rows[0].map((item) => item.text), ["1", "Seal kit for", "pump 2", "10.00", "20.00"]);
  assert.deepEqual(plan.rows[1].map((item) => item.text), ROWS[1]);
  assert.deepEqual(plan.rows.flat().filter((item) => item.changed).length, 2);
  // A line stops at its neighbour.
  assert.ok(lines.moveLine(state, state.xs[1].id, 9999).xs[1].at < 240);
});

test("a new line splits, a removed line joins", () => {
  const { source, state } = open();
  const split = lines.addLine(state, "column", 95);
  const plan = lines.arrange(source, split.state);
  assert.deepEqual(plan.rows[0].map((item) => item.text), ["1", "Seal", "kit for pump", "2", "10.00", "20.00"]);
  assert.deepEqual(plan.columnSources, [0, 1, 1, 2, 3, 4]);
  assert.deepEqual(plan.rows[1].map((item) => item.text), ["2", "Bearing", "", "3", "5.00", "15.00"]);

  const joined = lines.arrange(source, lines.removeLine(state, state.ys[1].id));
  assert.deepEqual(joined.rows[0].map((item) => item.text), ["1\n2", "Seal kit for pump\nBearing", "2\n3", "10.00\n5.00", "20.00\n15.00"]);
  // Two numbers in a cell are not summed any more: the preview says so.
  assert.deepEqual(joined.numbers.map((item) => item.column), [0, 2, 3, 4]);
  // The line under the header can be moved, not removed.
  assert.equal(lines.removeLine(state, state.limit), state);
  assert.equal(lines.addLine(state, "column", 70.5), null);
});

test("what was typed or corrected by hand goes along", () => {
  const table = invoice();
  table.rows[0][1] = "Seal set for pump";
  table.rows[1][1] = "Bearing (new)";
  edit.markCellEdited(table, 1, 1);
  table.rows[2][3] = "8.25";
  edit.insertRow(table, 1, "below");
  table.rows[2] = ["2a", "Typed", "", "", ""];
  edit.insertColumn(table, 4, "right");
  table.headers[5] = "Note";
  table.rows[0][5] = "ok";
  const { source, state } = open(table);
  assert.equal(lines.arrange(source, state).changed, false);
  const plan = lines.arrange(source, lines.addLine(state, "column", 95).state);
  // "set" was typed over "kit", so it stands where that word is.
  assert.deepEqual(texts(plan), [
    ["1", "Seal", "set for pump", "2", "10.00", "20.00", "ok"],
    ["2", "Bearing (new)", "", "3", "5.00", "15.00", ""],
    ["2a", "Typed", "", "", "", "", ""],
    ["3", "Gasket", "", "1", "8.25", "7.50", ""],
  ]);
});

test("a row that was missed gets a place by adding a line", () => {
  const all = [ROWS[0], ["9", "Missed item", "4", "1.00", "4.00"], ROWS[2]];
  const table = invoice({ rows: [ROWS[0], ROWS[2]], row_count: 2 });
  [table.cell_source_bboxes, table.row_source_bboxes, table.cell_review_flags].forEach((list) => list.splice(1, 1));
  const { source, state } = open(table, page({ rows: all }));
  assert.equal(lines.arrange(source, state).changed, false);
  // The line between the two rows stands in the free space above the missed row.
  const at = state.ys[1].at;
  const added = lines.addLine(state, "row", at < 131 ? 146 : 129);
  assert.deepEqual(texts(lines.arrange(source, added.state)), all);
});

test("a larger area takes in what stands next to the table", () => {
  const total = [...spread("TOTAL", X[3], 162), ...spread("42.50", X[4], 162)];
  const table = invoice({ financial_summary_items: [{ label: "TOTAL", value: "42.50", source_bbox: [300, 164, 370, 175] }] });
  const { source, state } = open(table, page({ extra: total }));
  const larger = lines.resizeBox(source, state, [40, 100, 370, 178]);
  const plan = lines.arrange(source, larger);
  assert.deepEqual(texts(plan).at(-1), ["", "", "", "TOTAL", "42.50"]);
  assert.deepEqual(plan.used, [{ kind: "summary", index: 0 }]);
  edit.applyArrangement(table, plan);
  assert.deepEqual(table.financial_summary_items, []);
  // A smaller one says what is left out instead of dropping it in silence.
  const smaller = lines.arrange(source, lines.resizeBox(source, state, [40, 100, 370, 146]));
  assert.deepEqual(smaller.left, ["3", "Gasket", "1", "7.50", "7.50"]);
});

test("a header row above the table becomes the header when it is taken in", () => {
  const table = invoice({ headers: [], header_rows: [], header_cells: [], header_detected: false });
  const { source, state } = open(table);
  assert.equal(state.limit, null);
  assert.equal(source.proposed, false);
  const larger = lines.resizeBox(source, state, [40, 99, 370, 160]);
  const plan = lines.arrange(source, larger);
  assert.deepEqual(plan.header.map((item) => item.text), HEAD);
  assert.deepEqual(texts(plan), ROWS);
});

test("the top row is proposed as header when the table has none", () => {
  const rows = [["Kode", "Nama", "Unit", "Harga", "Jumlah"], ...ROWS.slice(0, 2)];
  const base = { headers: [], header_rows: [], header_cells: [], rows, header_detected: false };
  const wordsOf = page({ head: [], rows });
  const { source, state } = open(invoice(base), wordsOf);
  assert.equal(source.proposed, true);
  assert.deepEqual(lines.arrange(source, state).header.map((item) => item.text), rows[0]);
  // Not for a block of labels and values, and not when the row holds figures.
  assert.equal(open(invoice({ ...base, table_role: "document_info" }), wordsOf).source.proposed, false);
  assert.equal(open(invoice({ ...base, rows: ROWS }), page({ head: [] })).source.proposed, false);
});

// "Price" stands above "Unit" and "Total"; the detected header is one row, and
// the second one became the first data row.
const twoLevels = () => {
  const lower = ["No", "Item", "Qty", "Unit", "Total"];
  const table = invoice({
    headers: ["", "", "", "Price", ""], header_rows: [["", "", "", "Price", ""]],
    header_cells: HEAD.map((_text, column) => ({ row: 0, column, rowspan: 1, colspan: 1, text: column === 3 ? "Price" : "", source_bbox: cell(0, column) })),
    rows: [lower, ...ROWS.slice(0, 2)],
  });
  // "Price" is centred over the two columns, 300 lies on the line between them.
  return { table, words: [["Price", 292, 103, 318, 111], ...page({ head: [], rows: [lower, ...ROWS.slice(0, 2)] })] };
};

test("the line under the header is dragged down for a second header row", () => {
  const { table, words: pageWords } = twoLevels();
  const { source, state } = open(table, pageWords);
  const lower = lines.moveLimit(source, state, 130.8);
  const plan = lines.arrange(source, lower);
  assert.equal(lower.ys.length, state.ys.length);
  assert.equal(plan.headerRows, 2);
  assert.deepEqual(header(plan).filter((item) => item[4]), [
    [0, 0, 2, 1, "No"], [0, 1, 2, 1, "Item"], [0, 2, 2, 1, "Qty"], [0, 3, 1, 2, "Price"], [1, 3, 1, 1, "Unit"], [1, 4, 1, 1, "Total"],
  ]);
  assert.deepEqual(texts(plan), ROWS.slice(0, 2));
  // And back up again: the table is as it was. At the top edge there is no header.
  const back = lines.arrange(source, lines.moveLimit(source, lower, 115));
  assert.equal(back.changed, false);
  const none = lines.arrange(source, lines.moveLimit(source, state, 90));
  assert.equal(none.headerRows, 0);
  assert.equal(none.rows.length, 4);
});

test("a segment in the header is switched off and on", () => {
  const { source, state } = open();
  const segment = () => lines.arrange(source, state).segments.find((item) => item.kind === "v" && item.at === 300);
  const off = lines.toggleSegment(state, segment());
  const plan = lines.arrange(source, off);
  assert.deepEqual(header(plan).at(-1), [0, 3, 1, 2, "Price Amount"]);
  assert.deepEqual(texts(plan), ROWS);
  const again = plan.segments.find((item) => item.kind === "v" && item.at === 300);
  assert.equal(again.off, true);
  assert.equal(lines.arrange(source, lines.toggleSegment(off, again)).changed, false);
});

test("printed lines decide where a label ends", () => {
  const { table, words: pageWords } = twoLevels();
  // Written at the left of its two columns, so its place says nothing.
  pageWords[0] = ["Price", 244, 103, 270, 111];
  const { source, state } = open(table, pageWords);
  const lower = lines.moveLimit(source, state, 130.8);
  assert.equal(header(lines.arrange(source, lower)).some((item) => item[3] === 2), false);
  source.printed = (kind, at, from) => (kind === "v" ? !(Math.abs(at - 300) < 3 && from < 114) : from >= 239);
  assert.deepEqual(header(lines.arrange(source, lower)).find((item) => item[4] === "Price"), [0, 3, 1, 2, "Price"]);
});

test("one word read for two columns is not written twice in the upper row", () => {
  const head = ["No", "Item", "Qty", "Price Unit", "Price Total"];
  const table = invoice({ headers: head, header_rows: [head], header_cells: head.map((text, column) => ({ row: 0, column, rowspan: 1, colspan: 1, text, source_bbox: null })) });
  const pageWords = [
    ["Price", 287, 92, 313, 100], ...["No", "Item", "Qty", "Unit", "Total"].flatMap((text, column) => spread(text, X[column], 101)), ...page({ head: [] }),
  ];
  const { source, state } = open(table, pageWords);
  assert.equal(lines.arrange(source, state).changed, false);
  const plan = lines.arrange(source, lines.addLine(state, "row", 101.5).state);
  assert.deepEqual(header(plan).filter((item) => item[1] >= 3), [[0, 3, 1, 2, "Price"], [1, 3, 1, 1, "Unit"], [1, 4, 1, 1, "Total"]]);
});

test("a label of two words that was read for both columns is one label again", () => {
  // Each cell finds one of the two words, and the other one next door.
  const head = ["No", "Item", "Qty", "Price (Rp) Unit", "Price (Rp) Total"];
  const lower = ["No", "Item", "Qty", "Unit", "Total"].map((text, column) => spread(text, X[column], 101)[0]);
  const table = invoice({ headers: head, header_rows: [head], header_cells: head.map((text, column) => ({
    row: 0, column, rowspan: 1, colspan: 1, text, source_bbox: [lower[column][1], 101, lower[column][3], 113],
  })) });
  const { source, state } = open(table, [["Price", 268, 92, 293, 100], ["(Rp)", 312, 92, 332, 100], ...lower, ...page({ head: [] })]);
  assert.ok(state.box[1] <= 92, "the outline holds the upper line as well");
  assert.equal(lines.arrange(source, state).changed, false);
  const plan = lines.arrange(source, lines.addLine(state, "row", 101.5).state);
  assert.deepEqual(header(plan).filter((item) => item[1] >= 3), [[0, 3, 1, 2, "Price (Rp)"], [1, 3, 1, 1, "Unit"], [1, 4, 1, 1, "Total"]]);
});

test("saving is one step to undo and reaches the exports", () => {
  const { table, words: pageWords } = twoLevels();
  const { source, state } = open(table, pageWords);
  const before = structuredClone({ rows: table.rows, headers: table.headers, cells: table.header_cells });
  edit.applyArrangement(table, lines.arrange(source, lines.moveLimit(source, state, 130.8)));
  assert.deepEqual(table.headers, ["No", "Item", "Qty", "Price / Unit", "Price / Total"]);
  assert.equal(table.row_count, 2);
  assert.equal(edit.editCount(table), 1);
  assert.deepEqual(table.row_source_bboxes[0], [40, 130, 370, 145]);
  assert.equal(table.cell_review_flags.length, 2);
  const [block] = buildExportBook({ mode: "pages", documents: [{ name: "inv.pdf", pages: [{ page_number: 1, tables: [table] }] }] }).sheets[0].blocks;
  assert.deepEqual(block.header, ["No", "Item", "Qty", "Price / Unit", "Price / Total"]);
  assert.deepEqual(block.rows, ROWS.slice(0, 2));
  // The same lines again start from what was saved.
  const next = open(table, pageWords);
  assert.equal(lines.arrange(next.source, next.state).changed, false);
  edit.undoTableEdit(table);
  assert.deepEqual({ rows: table.rows, headers: table.headers, cells: table.header_cells }, before);
});

test("marks for review follow their texts", () => {
  const table = invoice();
  table.cell_review_flags[0][2] = true;
  table.rows_need_review = [true, false, false];
  const { source, state } = open(table);
  edit.applyArrangement(table, lines.arrange(source, lines.removeLine(state, state.xs[2].id)));
  assert.equal(table.rows[0][2], "2 10.00");
  assert.equal(table.cell_review_flags[0][2], true);
  assert.equal(table.cell_review_flags[1][2], false);
  assert.equal(table.manual_cell_marks[0][2], true);
  assert.equal(table.manual_cell_marks[0][1], false);
});

test("a new line lands beside a word, and where it separates something", () => {
  const { source, state } = open();
  // 95 is in the middle of "kit" (97–112 → its left side is nearer).
  const at = lines.clearPlace(source, state, "column", 98);
  assert.ok(at < 97 && at > 92);
  // Just under the text of the first row there is nothing left to separate.
  const row = lines.clearPlace(source, state, "row", 128.5);
  assert.equal(row > 115 && row < 130, true);
});

test("no word is lost or doubled, whatever is done with the lines", () => {
  let seed = 5;
  const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const pick = (list) => list[Math.floor(random() * list.length)];
  for (let round = 0; round < 300; round += 1) {
    const { table, words: pageWords } = random() < 0.5 ? twoLevels() : { table: invoice(), words: page() };
    if (random() < 0.4) { edit.insertRow(table, 1, "above"); table.rows[1][2] = "typed"; }
    if (random() < 0.4) { edit.insertColumn(table, 2, "left"); table.rows[0][2] = "extra"; table.headers[2] = "Label"; }
    const { source, state: first } = open(table, pageWords);
    let state = first;
    for (let step = 0; step < 4; step += 1) {
      const line = pick([...state.xs, ...state.ys]);
      const kind = pick(["move", "add", "remove", "limit", "toggle"]);
      if (kind === "move" && line.id !== state.limit) state = lines.moveLine(state, line.id, line.at + (random() - 0.5) * 50);
      if (kind === "add") state = lines.addLine(state, random() < 0.5 ? "column" : "row", random() < 0.5 ? 45 + random() * 320 : 102 + random() * 55)?.state ?? state;
      if (kind === "remove") state = lines.removeLine(state, line.id);
      if (kind === "limit") state = lines.moveLimit(source, state, 95 + random() * 60);
      if (kind === "toggle") { const segments = lines.arrange(source, state).segments; if (segments.length) state = lines.toggleSegment(state, pick(segments)); }
    }
    const plan = lines.arrange(source, state);
    assert.deepEqual(
      words([texts(plan), plan.header.map((item) => item.text)]),
      words([table.rows, source.labels.map((item) => item.text)]),
    );
    const before = structuredClone(table.rows);
    edit.applyArrangement(table, plan);
    assert.deepEqual(table.rows, texts(plan));
    assert.ok(table.header_rows.every((row) => row.length === table.column_count));
    edit.undoTableEdit(table);
    assert.deepEqual(table.rows, before);
  }
});

test("a line shown inside a cell stays when its row is joined or cut", () => {
  const attached = () => invoice({ context_rows: [{ type: "item_attribute_continuation", row_index: 1, column_index: 1, text: "Type: steel", source_bbox: [74, 139, 130, 144] }] });
  const joined = attached();
  edit.mergeRowUp(joined, 1);
  assert.equal(joined.rows[0][1], "Seal kit for pump\nBearing\nType: steel");
  assert.deepEqual(joined.context_rows, []);
  const table = attached();
  const { source, state } = open(table);
  assert.equal(source.rows[1][1], "Bearing\nType: steel");
  edit.applyArrangement(table, lines.arrange(source, lines.removeLine(state, state.ys[1].id)));
  assert.equal(table.rows[0][1], "Seal kit for pump\nBearing\nType: steel");
});

test("printed lines are read from the picture of a page", () => {
  const width = 200;
  const height = 100;
  const light = new Uint8Array(width * height).fill(250);
  const paint = (x0, y0, x1, y1, value) => { for (let y = y0; y < y1; y += 1) for (let x = x0; x < x1; x += 1) light[y * width + x] = value; };
  paint(60, 10, 61, 90, 40);
  paint(0, 50, 100, 51, 40);
  // A dark header with a white line in it, and the edge of that header.
  paint(120, 0, 200, 40, 60);
  paint(160, 0, 162, 40, 255);
  const printed = createLineReader({ width, height, light, scale: 1 });
  assert.equal(printed("v", 58, 12, 48), true);
  assert.equal(printed("v", 80, 12, 48), false);
  assert.equal(printed("h", 52, 2, 58), true);
  assert.equal(printed("h", 52, 110, 180), false);
  assert.equal(printed("v", 160, 2, 38), true);
  assert.equal(printed("h", 40, 130, 155), false);
  // Next to a word the search stops: a letter's stroke is no line.
  assert.equal(printed("v", 58, 12, 48, { low: 50, high: 59 }), false);
});
