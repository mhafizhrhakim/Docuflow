import assert from "node:assert/strict";
import test from "node:test";
import { block, cell, HEADERS, openPanel, pages, sourceFor, total } from "./helpers/hitung-page.mjs";

const edit = await import(new URL("../frontend/src/js/table-edit.js", import.meta.url).href);
const places = await import(new URL("../frontend/src/js/table-places.js", import.meta.url).href);
const lines = await import(new URL("../frontend/src/js/table-lines.js", import.meta.url).href);

const column = (index, table = "t1") => ({ kind: "column", source: "table", table, column: index });
const texts = (value) => value?.items.map((item) => item.text) ?? null;
const timers = (t) => t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
const setUp = () => { const data = pages(); return { data, table: data[0].tables[0], source: sourceFor(data) }; };

test("an untouched table stores nothing; ids are the numbers", () => {
  const { table } = setUp();
  assert.equal(places.idAt(table, "columns", 4), 4);
  assert.equal(places.placeOf(table, "rows", 2), 2);
  assert.equal(places.placeOf(table, "rows", 3), -1);
  assert.equal("hitung_places" in table, false);
});

test("a label stays on its column when columns come and go in front of it", () => {
  const { table, source } = setUp();
  const amount = column(4);
  const before = texts(source.readColumn(amount));
  edit.insertColumn(table, 1, "right");
  edit.insertColumn(table, 0, "left");
  assert.deepEqual(texts(source.readColumn(amount)), before);
  assert.equal(source.describe(amount), "Kolom Amount · Tabel 1 · hal. 1");
  // Where it is on screen and in the export is its present position.
  assert.equal(source.readColumn(amount).items[0].cellRef.column, 6);
  edit.deleteColumn(table, 0);
  edit.deleteColumn(table, 1);
  assert.deepEqual(texts(source.readColumn(amount)), before);
  while (edit.undoTableEdit(table)) assert.deepEqual(texts(source.readColumn(amount)), before);
  while (edit.redoTableEdit(table)) assert.deepEqual(texts(source.readColumn(amount)), before);
  edit.revertTable(table);
  assert.deepEqual(texts(source.readColumn(amount)), before);
});

test("a deleted column is reported, never replaced by its neighbour", () => {
  const { table, source } = setUp();
  edit.deleteColumn(table, 3);
  assert.equal(source.isGone(column(3)), true);
  assert.equal(source.readColumn(column(3)), null);
  assert.deepEqual(texts(source.readColumn(column(4))), ["50.00", "176.00", "135.00"]);
  edit.undoTableEdit(table);
  assert.equal(source.isGone(column(3)), false);
});

test("a label given to a new column is gone when that column is", () => {
  const { table, source } = setUp();
  edit.insertColumn(table, 4, "right");
  const added = column(places.idAt(table, "columns", 5));
  assert.equal(source.isGone(added), false);
  edit.undoTableEdit(table);
  assert.equal(source.isGone(added), true);
  // A second new column at the same place is not mistaken for the first.
  edit.insertColumn(table, 4, "right");
  assert.equal(source.isGone(added), true);
});

test("the table keeps its name for Hitung when an older state comes back", () => {
  const { table } = setUp();
  delete table.hitung_key;
  edit.insertRow(table, 0);
  table.hitung_key = "later";
  edit.undoTableEdit(table);
  assert.equal(table.hitung_key, "later");
  edit.redoTableEdit(table);
  edit.revertTable(table);
  assert.equal(table.hitung_key, "later");
});

test("ranges take in rows added between their ends, and follow joined and cut rows", () => {
  const { table, source } = setUp();
  const range = block("t1", 0, 2, 4);
  edit.insertRow(table, 0, "below");
  table.rows[1][4] = "10.00";
  assert.deepEqual(texts(source.readRange(range)), ["50.00", "10.00", "176.00", "135.00"]);
  assert.equal(source.describeRange([range]), "Kolom Amount baris 1–4 · Tabel 1 · hal. 1");
  // The last row goes into the one above: the range ends there now.
  table.rows[2][4] = "";
  edit.mergeRowUp(table, 3);
  assert.deepEqual(texts(source.readRange(range)), ["50.00", "10.00", "135.00"]);
  assert.equal(source.readCell(cell("t1", 2, 4)).text, "135.00");
  // The last row is cut in two: both pieces belong to the range.
  table.rows[2] = ["2\n3", "Example\nseal", "2\n3", "", "35.00\n100.00"];
  edit.splitRow(table, 2);
  assert.deepEqual(texts(source.readRange(range)), ["50.00", "10.00", "35.00", "100.00"]);
  edit.deleteRow(table, 0);
  assert.equal(source.isGone(range), true);
  assert.equal(source.readRange(range), null);
});

test("Atur garis and the header row move labels along as well", () => {
  const { table, source } = setUp();
  table.cell_source_bboxes = table.rows.map((row, r) => row.map((_, c) => [40 + c * 100, 100 + r * 20, 140 + c * 100, 120 + r * 20]));
  const amount = column(4);
  const third = cell("t1", 2, 4);
  edit.demoteHeaderRow(table, 0);
  assert.equal(source.readCell(third).text, "135.00");
  edit.promoteRowToHeader(table, 0);
  assert.deepEqual(texts(source.readColumn(amount)), ["50.00", "176.00", "135.00"]);
  // A line through "Description" makes two columns of it; one less between the rows joins two items.
  const { source: read, state } = lines.readLines(table, []);
  const { state: cut } = lines.addLine(state, "column", 180);
  edit.applyArrangement(table, lines.arrange(read, lines.removeLine(cut, cut.ys.at(-1).id)));
  assert.equal(table.column_count, 6);
  assert.equal(table.rows.length, 2);
  assert.deepEqual(texts(source.readColumn(amount)), ["50.00", "176.00\n135.00"]);
  assert.equal(source.readCell(third).text, "176.00\n135.00");
  edit.undoTableEdit(table);
  assert.equal(source.readCell(third).text, "135.00");
});

test("after Ambil ulang tabel a label finds its column by the header, or says it is gone", () => {
  const { table, source } = setUp();
  const content = {
    headers: ["No", "Description", "Qty", "Unit", "Unit price", "Amount"], column_count: 6,
    rows: [["1", "Sample gasket set", "4", "", "12.50", "50.00"], ["2", "Example seal kit", "2", "", "88.00", "176.00"], ["3", "Test valve spring", "3", "", "45.00", "135.00"], ["4", "New", "1", "PC", "1.00", "1.00"]],
  };
  const amount = column(4);
  edit.replaceTableContent(table, content);
  assert.equal(table.hitung_key, "t1");
  assert.deepEqual(texts(source.readColumn(amount)), ["50.00", "176.00", "135.00", "1.00"]);
  assert.equal(source.readCell(cell("t1", 1, 4)).text, "176.00");
  edit.undoTableEdit(table);
  assert.deepEqual(texts(source.readColumn(amount)), ["50.00", "176.00", "135.00"]);
  edit.replaceTableContent(table, { ...content, headers: ["a", "b", "c", "d", "e", "f"] });
  assert.equal(source.isGone(amount), true);
});

test("a printed total that is taken into the table does not hand its label to the next one", () => {
  const { data, source } = setUp();
  const table = data[1].tables[1];
  table.cell_source_bboxes = [[[40, 500, 140, 520], [140, 500, 240, 520], [240, 500, 340, 520], [340, 500, 440, 520], [440, 500, 550, 520]]];
  table.financial_summary_items = [{ label: "SUBTOTAL", value: "900.00" }, { label: "TAX", value: "98.00" }, { label: "TOTAL", value: "998.00" }];
  const tax = { ...total, summary: 1 };
  const grand = { ...total, summary: 2 };
  const { source: read, state } = lines.readLines(table, []);
  edit.applyArrangement(table, { ...lines.arrange(read, state), used: [{ kind: "summary", index: 1 }] });
  assert.equal(source.readCell(grand).text, "998.00");
  assert.equal(source.isGone(tax), true);
});

test("whatever is edited: a label shows its own values or says they are gone", () => {
  let seed = 20261229;
  const random = (n) => { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor((seed / 2147483648) * n); };
  let gone = 0;
  let steps = 0;
  for (let round = 0; round < 400; round += 1) {
    const { table, source } = setUp();
    const width = 4 + random(3);
    const height = 4 + random(4);
    // Every value says where it was: "r2c3".
    Object.assign(table, {
      headers: Array.from({ length: width }, (_, c) => `h${c}`), column_count: width,
      rows: Array.from({ length: height }, (_, r) => Array.from({ length: width }, (_v, c) => `r${r}c${c}`)),
      row_source_bboxes: undefined, continuation_group: undefined,
    });
    const col = random(width);
    const [r0, r1] = [random(height), random(height)].sort((a, b) => a - b);
    const one = cell("t1", r0, col);
    const range = block("t1", r0, r1, col);
    for (let step = 0; step < 10; step += 1) {
      const [rows, columns] = [table.rows.length, edit.columnCountOf(table)];
      [
        () => edit.insertRow(table, random(rows), random(2) ? "above" : "below"),
        () => edit.insertColumn(table, random(columns), random(2) ? "left" : "right"),
        () => edit.deleteRow(table, random(rows)),
        () => edit.deleteColumn(table, random(columns)),
        () => edit.mergeRowUp(table, random(rows)),
        () => edit.splitRow(table, random(rows)),
        () => edit.promoteRowToHeader(table, random(rows)),
        () => edit.mergeColumnRight(table, random(columns)),
        () => edit.undoTableEdit(table),
        () => edit.undoTableEdit(table),
        () => edit.redoTableEdit(table),
        () => random(6) || edit.revertTable(table),
      ][random(12)]();
      steps += 1;
      const value = source.readCell(one);
      // Alone in its cell means nothing moved it: the label must show exactly that.
      if (table.rows.flat().includes(`r${r0}c${col}`)) assert.equal(value?.text, `r${r0}c${col}`);
      else assert.ok(!value || !/^r\d+c\d+$/.test(value.text), `${value?.text} instead of r${r0}c${col}`);
      if (!value) gone += 1;
      if (source.isGone(column(col))) {
        // Only when none of its values has a column of its own any more.
        assert.equal(source.readColumn(column(col)), null);
      } else {
        const header = table.headers[source.readColumn(column(col)).items[0]?.cellRef.column] ?? "";
        const shown = texts(source.readColumn(column(col))).join(" ");
        // A column that was not joined with another one holds nothing but its own values.
        if (header === `h${col}` && !/\s/.test(shown.replaceAll(new RegExp(`r\\d+c${col}`, "g"), "").trim())) {
          assert.doesNotMatch(shown, new RegExp(`r\\d+c(?!${col}\\b)\\d`));
        }
      }
      // A value that still stands alone in its cell is found by the range.
      if (!source.isGone(range)) {
        const read = texts(source.readRange(range));
        table.rows.forEach((row) => row.forEach((text) => {
          const found = /^r(\d+)c(\d+)$/.exec(text);
          if (found && Number(found[2]) === col && Number(found[1]) >= r0 && Number(found[1]) <= r1) assert.ok(read.includes(text), `${text} misses in ${read}`);
        }));
      }
    }
  }
  assert.ok(steps === 4000 && gone > 100);
});

// ---- in the panel ----------------------------------------------------------------

const wide = (panel) => { panel.click(column(2)); panel.press("×"); panel.click(column(3)); panel.keyOn("left", "Tab"); panel.click(column(4)); return panel.save(); };

test("a check stays right when the table is edited after it was saved", (t) => {
  timers(t);
  const panel = openPanel();
  wide(panel);
  assert.match(panel.text(), /5 dari 5 cocok/);
  edit.insertColumn(panel.data[0].tables[0], 2, "left");
  edit.insertRow(panel.data[1].tables[0], 0, "above");
  panel.panel.refresh();
  assert.match(panel.text(), /5 dari 5 cocok · 1 dilewati/);
  const [check] = panel.panel.exportChecks();
  assert.deepEqual(check.rows[0].cells.C, { table: "t1", row: 0, column: 5 });
});

test("a value without its tick stays the same value when rows are added", (t) => {
  timers(t);
  const panel = openPanel();
  panel.click(column(4));
  panel.press("Σ Jumlahkan");
  panel.save();
  panel.press("Rincian");
  panel.tick(1);
  assert.match(panel.text(), /= 822/);
  edit.insertRow(panel.data[0].tables[0], 0, "above");
  panel.panel.refresh();
  assert.match(panel.text(), /= 822/);
  panel.tick(2);
  assert.match(panel.text(), /= 998/);
  // As saved before v2.45.1: by number.
  panel.current().checks[0].excluded = ["Σ0#0"];
  panel.panel.reset({ labels: panel.current().labels, checks: [{ ...panel.current().checks[0], excluded: ["Σ0#1"] }] });
  assert.match(panel.text(), /= 948/);
});

test("a check that lost its labels says so, and Pilih ulang brings it back", (t) => {
  timers(t);
  globalThis.confirm = () => true;
  t.after(() => { delete globalThis.confirm; });
  const panel = openPanel();
  wide(panel);
  panel.pressTitled("Hapus label B");
  panel.pressTitled("Hapus label C");
  assert.match(panel.text(), /Label B \(Kolom Unit price · Tabel 1 · hal\. 1–2\) dan C \(Kolom Amount · Tabel 1 · hal\. 1–2\) sudah dihapus\. Klik Pilih ulang, atau hapus cek ini/);
  assert.equal(panel.has("Rincian"), false);
  panel.press("Pilih ulang");
  assert.match(panel.text(), /untuk label B \(tadinya Kolom Unit price · Tabel 1 · hal\. 1–2\)/);
  panel.click(column(3));
  assert.match(panel.text(), /untuk label C/);
  panel.click(column(4));
  assert.match(panel.text(), /5 dari 5 cocok/);
  assert.deepEqual(panel.labels().map(([letter]) => letter), ["A", "B", "C"]);
  // The formula field was left alone.
  assert.match(panel.text(), /klik kolom atau sel/);
  panel.key("z");
  assert.match(panel.text(), /Label C \(Kolom Amount/);
});

test("Pilih ulang after the column itself was deleted, and Esc stops it", (t) => {
  timers(t);
  const panel = openPanel();
  wide(panel);
  edit.deleteColumn(panel.data[0].tables[0], 3);
  panel.panel.refresh();
  assert.match(panel.text(), /Isi label B \(Kolom Unit price · Tabel 1 · hal\. 1–2\) sudah tidak ada di tabel/);
  assert.match(panel.text(), /\(sudah tidak ada\)/);
  panel.press("Pilih ulang");
  panel.keyOn("left", "Escape");
  assert.equal(panel.panel.isActive(), true);
  assert.doesNotMatch(panel.text(), /untuk label B/);
  edit.undoTableEdit(panel.data[0].tables[0]);
  panel.panel.refresh();
  assert.match(panel.text(), /5 dari 5 cocok/);
});

test("looking at a saved check does not throw away a formula that is half finished", (t) => {
  timers(t);
  const panel = openPanel();
  wide(panel);
  panel.click(column(4));
  panel.lookAt(0);
  assert.equal(panel.located.length, 1);
  assert.deepEqual(panel.save().left, ["C"]);
});

assert.equal(HEADERS.length, 5);
