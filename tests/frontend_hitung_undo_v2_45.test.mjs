import assert from "node:assert/strict";
import test from "node:test";
import { cell, createHitungPanel, openPanel, pages, sourceFor, total } from "./helpers/hitung-page.mjs";

const { sumUp } = await import(new URL("../frontend/src/js/hitung-panel.js", import.meta.url).href);
const { tokenize, displayTokens } = await import(new URL("../frontend/src/js/hitung-formula.js", import.meta.url).href);

const column = (index, table = "t1") => ({ kind: "column", source: "table", table, column: index });
const SUM = "Σ Jumlahkan";
const timers = (t) => t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });

test("Σ after a column adds it up, and never counts a single value once per row", () => {
  // A, B and C are columns, D is one cell.
  const sum = (text) => {
    const tokens = sumUp(tokenize(text), (letter) => letter !== "D");
    return tokens && displayTokens(tokens).replaceAll(" ", "");
  };
  assert.equal(sum("A"), "Σ(A)");
  assert.equal(sum("A*B"), "Σ(A×B)");
  assert.equal(sum("A*11%"), "Σ(A×11%)");
  assert.equal(sum("A*-B"), "Σ(A×−B)");
  assert.equal(sum("(A+B)*C"), "Σ((A+B)×C)");
  assert.equal(sum("A+B"), "Σ(A)+Σ(B)");
  assert.equal(sum("D+A"), "D+Σ(A)");
  assert.equal(sum("D-A+B"), "D−Σ(A)+Σ(B)");
  assert.equal(sum("Σ(A)-B"), "Σ(A)−Σ(B)");
  assert.equal(sum("Σ(A)*B"), "Σ(A)×Σ(B)");
  // Σ was pressed first, the old way: the second press closes it.
  assert.equal(sum("Σ(A"), "Σ(A)");
  assert.equal(sum("Σ((A+B)*C"), "Σ((A+B)×C)");
  assert.equal(sum("D*(A"), "D×(Σ(A)");
  // Nothing (left) to add up.
  assert.equal(sum("D"), null);
  assert.equal(sum("5"), null);
  assert.equal(sum("Σ(A)"), null);
  assert.equal(sum("Σ(A)+D"), null);
});

test("click the header, then Σ: the total of every page, ready to match", (t) => {
  timers(t);
  const panel = openPanel();
  panel.click(column(4));
  panel.press(SUM);
  assert.match(panel.text(), /= ?998/);
  panel.click(total);
  const check = panel.save();
  assert.deepEqual([check.left, check.right], [["Σ", "(", "A", ")"], ["B"]]);
  assert.equal(panel.labels()[0][2], "Kolom Amount · Tabel 1 · hal. 1–2");
});

test("Σ first and then the column still works, and per-row checks stay per row", (t) => {
  timers(t);
  const panel = openPanel();
  panel.press(SUM);
  panel.click(column(2));
  panel.press("×");
  panel.click(column(3));
  panel.press(SUM);
  assert.match(panel.text(), /= ?998/);
  assert.deepEqual(panel.save().left, ["Σ", "(", "A", "*", "B", ")"]);
  panel.click(column(2));
  panel.press("×");
  panel.click(column(3));
  assert.deepEqual(panel.save().left, ["A", "*", "B"]);
});

test("Σ on a single cell says what to click, and changes nothing", (t) => {
  timers(t);
  const panel = openPanel();
  panel.click(cell("t1", 0, 4));
  panel.press(SUM);
  assert.match(panel.text(), /Klik judul kolomnya dulu/);
  assert.deepEqual(panel.save().left, ["A"]);
});

test("Ctrl+Z takes back a label that was picked by mistake, Ctrl+Y brings it again", (t) => {
  timers(t);
  const panel = openPanel();
  assert.equal(panel.disabled("↶"), true);
  panel.click(column(1));
  assert.deepEqual(panel.labels().map(([letter]) => letter), ["A"]);
  assert.equal(panel.disabled("↶"), false);
  panel.key("z");
  assert.deepEqual(panel.labels(), []);
  assert.equal(panel.disabled("↶"), true);
  assert.equal(panel.disabled("↷"), false);
  panel.key("y");
  assert.equal(panel.labels()[0][2], "Kolom Description · Tabel 1 · hal. 1–2");
  panel.key("z");
  // The next pick is A again, and there is nothing left to redo.
  panel.click(column(2));
  assert.equal(panel.labels()[0][0], "A");
  assert.equal(panel.labels()[0][2], "Kolom Qty · Tabel 1 · hal. 1–2");
  panel.key("Z", { ctrlKey: true, shiftKey: true });
  assert.match(panel.text(), /Tidak ada lagi yang bisa diulangi/);
  assert.equal(panel.labels().length, 1);
});

test("every kind of change is one step, all the way back and forward", (t) => {
  timers(t);
  globalThis.confirm = () => true;
  t.after(() => { delete globalThis.confirm; });
  const panel = openPanel();
  const seen = [];
  const note = () => seen.push(JSON.stringify(panel.current()));
  const steps = [
    () => panel.click(column(4)),
    () => panel.press(SUM),
    () => panel.click(total),
    () => panel.save(),
    () => panel.drag(cell("t1", 0, 4), cell("t1", 2, 4)),
    () => panel.press("−"),
    () => panel.click(cell("t1", 0, 2)),
    () => panel.click(cell("t1", 1, 2), { ctrlKey: true }),
    () => panel.press("⌫"),
    () => panel.save(),
    () => panel.pressTitled("Hapus label D"),
    () => panel.pressTitled("Hapus cek ini"),
  ];
  note();
  steps.forEach((step) => { step(); note(); });
  const last = panel.text();
  for (let index = steps.length - 1; index >= 0; index -= 1) {
    panel.key("z");
    if (index > 0) assert.equal(JSON.stringify(panel.current()), seen[index], `after undoing step ${index + 1}`);
  }
  assert.deepEqual([panel.current().labels, panel.current().checks], [[], []]);
  panel.key("z");
  assert.match(panel.text(), /Tidak ada lagi yang bisa diurungkan/);
  steps.forEach((_, index) => {
    panel.key(index % 2 ? "y" : "Z", index % 2 ? { ctrlKey: true } : { ctrlKey: true, shiftKey: true });
    assert.equal(JSON.stringify(panel.current()), seen[index + 1], `after redoing step ${index + 1}`);
  });
  const plain = (text) => text.replace(/Diulangi\.|Cek disimpan\.|Cek dihapus\. Urungkan|Tidak ada lagi[^.]*\.|Label [A-Z] dibuat\.[^.]*\./g, "");
  assert.equal(plain(panel.text()), plain(last));
});

test("deleting a check can be undone from the message and with Ctrl+Z", (t) => {
  timers(t);
  const panel = openPanel();
  panel.click(column(4));
  panel.press(SUM);
  const { id } = panel.save();
  panel.pressTitled("Hapus cek ini");
  assert.match(panel.text(), /Cek dihapus\. Urungkan/);
  panel.press("Urungkan");
  assert.deepEqual(panel.current().checks.map((check) => check.id), [id]);
  assert.doesNotMatch(panel.text(), /Cek dihapus/);
  panel.pressTitled("Hapus cek ini");
  panel.key("z");
  assert.deepEqual(panel.current().checks.map((check) => check.id), [id]);
  // Another step after deleting: the message would undo that one, so it goes.
  panel.pressTitled("Hapus cek ini");
  panel.click(total);
  assert.doesNotMatch(panel.text(), /Cek dihapus/);
});

test("a typed number is one step, whatever its length", (t) => {
  timers(t);
  const panel = openPanel();
  const field = () => panel.host.find((node) => node.dataset.side === "left");
  const type = (keys) => [...keys].forEach((key) => field().emit("keydown", { key }));
  panel.click(total);
  type("*11%");
  assert.match(panel.text(), /= ?109,78|= ?109\.78/);
  // %, 11 and × one by one.
  panel.key("z");
  panel.key("z");
  assert.match(panel.text(), /Rumus belum selesai/);
  panel.key("z");
  assert.deepEqual(panel.save().left, ["A"]);
});

test("a new document starts without old steps, and a closed panel leaves Ctrl+Z alone", (t) => {
  timers(t);
  const panel = openPanel();
  panel.click(column(4));
  panel.panel.reset({ labels: [{ letter: "A", type: "cell", refs: [total], name: "TOTAL" }], checks: [] });
  panel.key("z");
  assert.match(panel.text(), /TOTAL/);
  assert.match(panel.text(), /Tidak ada lagi yang bisa diurungkan/);
  panel.click(column(4));
  panel.panel.close();
  let stopped = false;
  panel.key("z", { ctrlKey: true, preventDefault() { stopped = true; } });
  assert.equal(stopped, false);
  assert.equal(panel.labels().length, 2);
});

test("two columns without a sign between them say what is missing", (t) => {
  timers(t);
  const panel = openPanel();
  panel.click(column(2));
  assert.match(panel.text(), /A: 5 angka, jumlah 19\. Klik Σ Jumlahkan/);
  panel.click(column(4));
  assert.match(panel.text(), /Belum ada tanda sebelum "B"/);
  panel.key("z");
  assert.match(panel.text(), /A: 5 angka, jumlah 19/);
});

test("a panel that is only read, for the export of Riwayat, needs no page", () => {
  const saved = { labels: [{ letter: "A", type: "cell", refs: [total], name: "TOTAL" }], checks: [{ id: "c", left: ["A"], right: ["998"], excluded: [] }] };
  delete globalThis.document;
  const panel = createHitungPanel({ ...sourceFor(pages()), load: () => saved, save: () => {} });
  assert.equal(panel.exportChecks()[0].status, "ok");
});
