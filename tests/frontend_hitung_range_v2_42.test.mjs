import assert from "node:assert/strict";
import test from "node:test";
import { block, cell, createHitungPanel, HEADERS, openPanel, pages, sourceFor, total } from "./helpers/hitung-page.mjs";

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

// ---- the panel itself ----------------------------------------------------------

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
