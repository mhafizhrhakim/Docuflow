import assert from "node:assert/strict";
import test from "node:test";
import { openPanel } from "./helpers/hitung-page.mjs";

const { guessNumber, readItem } = await import(new URL("../frontend/src/js/hitung-formula.js", import.meta.url).href);
const column = (index) => ({ kind: "column", source: "table", table: "t1", column: index });
const SUM = "Σ Jumlahkan";
const SKIP = "Jangan dihitung";
const timers = (t) => t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
const qty = (...values) => (data) => values.forEach((value, row) => { data[0].tables[0].rows[row][2] = value; });
/** The Qty column, added up: 8 and 2 on the second page. */
const opened = (options) => { const panel = openPanel(options); panel.click(column(2)); panel.press(SUM); return panel; };

test("a stray mark around a number is left out; anything that could change the value is not", () => {
  const read = (text) => { const item = readItem({ text }); return [item.number, item.tidied]; };
  assert.deepEqual(read("5."), [5, true]);
  assert.deepEqual(read("1,250.50 ."), [1250.5, true]);
  assert.deepEqual(read("| 25"), [25, true]);
  assert.deepEqual(read("5"), [5, false]);
  assert.deepEqual(read("1.250"), [1250, false]);
  for (const text of [",5", ".5", "5.O", "25 KGS", "N/A", "5'", "3..5", "5 6", "12.11.2026."]) assert.equal(read(text)[1], false, text);
  assert.equal(readItem({ text: "N/A" }).number, null);
});

test("the correction field proposes what was probably printed", () => {
  assert.deepEqual(["5.O", "l5", "2S", "25 KGS", "25KGS", "N/A", "Included", "5 6 PCS 7"].map(guessNumber), ["5.0", "15", "25", "25", "25", "", "", ""]);
});

test("5. is counted as 5, and says so", (t) => {
  timers(t);
  const panel = opened({ change: qty("4", "5.", "3") });
  assert.match(panel.text(), /22/);
  assert.match(panel.text(), /Dirapikan otomatis: Baris 2 · Example seal kit "5\." dibaca 5\. Cocokkan dengan PDF/);
  panel.save();
  assert.match(panel.text(), /= 22 · .*1 angka dirapikan/);
});

test("what is no number is listed at once, and can be corrected in the table", (t) => {
  timers(t);
  const panel = opened({ change: qty("4", "2.O", "3") });
  assert.match(panel.text(), /1 isi bukan angka/);
  assert.deepEqual(panel.inputs(), ["2.0"]);
  panel.type(0, "dua");
  panel.press("Betulkan");
  assert.equal(panel.data[0].tables[0].rows[1][2], "2.O");
  panel.type(0, "2");
  panel.press("Betulkan");
  assert.equal(panel.data[0].tables[0].rows[1][2], "2");
  assert.equal(panel.data[0].tables[0].manual_edit_count, 1);
  assert.doesNotMatch(panel.text(), /bukan angka/);
  panel.key("z");
  assert.equal(panel.data[0].tables[0].rows[1][2], "2.O");
  assert.match(panel.text(), /1 isi bukan angka/);
  panel.key("y");
  assert.equal(panel.data[0].tables[0].rows[1][2], "2");
  assert.equal(panel.save().left.join(""), "Σ(A)");
});

test("leaving a value out before saving stays with the saved check, and Ctrl+Z brings it back", (t) => {
  timers(t);
  const panel = opened({ change: qty("4", "N/A", "3") });
  panel.press(SKIP);
  assert.match(panel.text(), /Tidak dihitung \(1\): Baris 2 · Example seal kit "N\/A"/);
  panel.key("z");
  assert.match(panel.text(), /1 isi bukan angka/);
  panel.key("y");
  const check = panel.save();
  assert.equal(check.excluded.length, 1);
  assert.match(panel.text(), /= 17 · .*1 tidak dihitung/);
  // The next formula starts without it.
  panel.click(column(2));
  panel.press(SUM);
  assert.match(panel.text(), /1 isi bukan angka/);
});

test("Hitung lagi takes a value in again, and a good number can be left out as well", (t) => {
  timers(t);
  const panel = opened();
  panel.press("Pilih yang dihitung");
  panel.tick(1);
  assert.match(panel.text(), /Tidak dihitung \(1\): Baris 2 · Example seal kit "2"/);
  panel.press("Hitung lagi");
  assert.doesNotMatch(panel.text(), /Tidak dihitung/);
  panel.tick(1);
  assert.match((panel.save(), panel.text()), /= 17/);
});

test("all at once only after the list was confirmed", async (t) => {
  timers(t);
  let answer = null;
  const asked = [];
  const panel = opened({ change: qty("4", "N/A", "Included"), ask: async (question) => { asked.push(question); return answer; } });
  const all = "Jangan hitung semua yang bukan angka (2)";
  panel.press(all);
  await Promise.resolve(); await Promise.resolve();
  assert.deepEqual(asked[0].items, ['Baris 2 · Example seal kit: "N/A"', 'Baris 3 · Test valve spring: "Included"']);
  assert.match(panel.text(), /2 isi bukan angka/);
  answer = "yes";
  panel.press(all);
  await Promise.resolve(); await Promise.resolve();
  assert.match(panel.text(), /Tidak dihitung \(2\)/);
  assert.equal(panel.data[0].tables[0].rows[1][2], "N/A");
  panel.key("z");
  assert.match(panel.text(), /2 isi bukan angka/);
});

test("per row, only the row itself is left out", (t) => {
  timers(t);
  const panel = openPanel({ change: qty("4", "N/A", "3") });
  panel.click(column(2)); panel.press("×"); panel.click(column(3)); panel.keyOn("left", "Tab"); panel.click(column(4));
  assert.match(panel.text(), /1 isi bukan angka/);
  panel.press(SKIP);
  assert.deepEqual(panel.save().excluded.map((key) => key.split("@")[0]), ["row"]);
  assert.match(panel.text(), /4 dari 4 cocok · 1 dilewati/);
});

test("a column of words suggests another column instead of leaving everything out", (t) => {
  timers(t);
  const panel = openPanel();
  panel.click(column(1)); panel.press(SUM);
  assert.match(panel.text(), /5 isi bukan angka\. Sepertinya kolom ini memang bukan kolom angka/);
  assert.equal(panel.has("Tampilkan 2 lagi"), true);
});

test("a check that was saved with a problem can be repaired in the list", (t) => {
  timers(t);
  const panel = opened({ change: qty("4", "N/A", "3") });
  panel.save();
  assert.match(panel.text(), /Σ belum bisa dihitung/);
  panel.press(SKIP);
  assert.equal(panel.current().checks[0].excluded.length, 1);
  assert.match(panel.text(), /= 17/);
});
