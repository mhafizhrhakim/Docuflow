import assert from "node:assert/strict";
import test from "node:test";

const h = await import(new URL("../frontend/src/js/hitung-formula.js", import.meta.url).href);

// Invented invoice: row 3 is wrong on purpose (3 × 45,000 printed as 145,000).
const column = (texts, names = []) => ({
  kind: "vector",
  items: texts.map((text, index) => ({ key: String(index), text, rowLabel: `Baris ${index + 1}${names[index] ? ` · ${names[index]}` : ""}` })),
});
const cell = (text, rowLabel = "") => ({ kind: "scalar", item: { key: "c", text, rowLabel } });
const NAMES = ["Sample gasket set", "Example seal kit", "Test valve spring", "Demo hose clamp"];
const ENV = {
  A: column(["4", "2", "3", "10"], NAMES),
  B: column(["12,500", "88,000", "45,000", "2,150"], NAMES),
  C: column(["50,000", "176,000", "145,000", "21,500"], NAMES),
  D: cell("392,500", "Subtotal"),
  E: cell("43,175", "PPN 11%"),
  F: cell("435,675", "Total"),
};
const resolve = (letter) => ENV[letter] ?? null;
const run = (left, right = "", excluded = [], env = resolve, kinds = {}) =>
  h.runCheck({ left: h.tokenize(left), right: h.tokenize(right), excluded }, env, { kinds });

test("formulas parse with the usual order and any length", () => {
  assert.deepEqual(h.tokenize("Σ(A × B) + D × 11%"), ["Σ", "(", "A", "*", "B", ")", "+", "D", "*", "11", "%"]);
  assert.deepEqual(h.tokenize("sum(c) ÷ 1,5"), ["Σ", "(", "C", ")", "/", "1.5"]);
  assert.equal(h.displayTokens(h.tokenize("Σ(A*B)+D*11%")), "Σ(A × B) + D × 11%");
  const tree = h.parse(h.tokenize("A + B * C"));
  assert.equal(tree.op, "+");
  assert.equal(tree.right.op, "*");
  assert.deepEqual(h.labelsIn(h.parse(h.tokenize("(A + B) - C / D"))), ["A", "B", "C", "D"]);
  assert.throws(() => h.parse(h.tokenize("A +")), /belum selesai/);
  assert.throws(() => h.parse(h.tokenize("(A + B")), /Kurung/);
  assert.throws(() => h.parse(h.tokenize("Σ C")), /kurung buka/);
});

test("column next to column is checked row by row", () => {
  const result = run("A × B", "C");
  assert.equal(result.mode, "rows");
  assert.equal(result.status, "bad");
  assert.deepEqual(result.rows.map((row) => row.status), ["ok", "ok", "bad", "ok"]);
  assert.equal(result.rows[2].left, 135000);
  assert.equal(result.rows[2].diff, 10000);
  assert.match(h.describeResult(result), /3 dari 4 cocok/);
  assert.match(h.describeResult(result), /baris 3 selisih 10,000/);
  // Leaving the wrong row out (unticked) makes the rest pass.
  assert.equal(run("A × B", "C", ["row#2"]).status, "ok");
});

test("totals, percentages and more than two values", () => {
  assert.equal(run("Σ(C)", "D").status, "ok");
  assert.equal(run("D × 11%", "E").status, "ok");
  assert.equal(run("D + E", "F").status, "ok");
  assert.equal(run("Σ(C) + E", "F").status, "ok");
  assert.equal(run("Σ(A × B)", "D").rows[0].diff, 10000);
  // A single value is used for every row.
  assert.equal(run("A × 0", "A × 0").mode, "rows");
  // Two sides can both be formulas.
  assert.equal(run("D + E - F", "0").status, "ok");
  // Unticking one value of a Σ.
  const noted = run("Σ(C)", "D", ["Σ0#3"]);
  assert.equal(noted.rows[0].left, 371000);
  assert.equal(noted.notes[0].used[3].excluded, true);
});

test("rounding: one unit of the last printed digit", () => {
  const env = { ...ENV, G: cell("43,175.11"), H: cell("100.00"), K: cell("99.99") };
  const r = (letter) => env[letter] ?? null;
  // 392,500 × 11% = 43,175 against a printed 43,175 (no decimals): ok.
  assert.equal(run("D × 11%", "E", [], r).status, "ok");
  // Against 43,175.11 printed with two decimals the 0.11 is a real difference.
  assert.equal(run("D × 11%", "G", [], r).status, "bad");
  assert.equal(run("K + 0.01", "H", [], r).status, "ok");
  assert.equal(run("K", "H", [], r).status, "ok");
  assert.equal(run("K", "100.03", [], r).status, "bad");
  assert.equal(run("Σ(C)", "392,501").status, "ok");
  assert.equal(run("Σ(C)", "392,502").status, "bad");
});

test("non-numbers, empty cells, division by zero and row counts", () => {
  const env = { ...ENV, G: column(["50,000", "N/A", "", "21,500"]), H: column(["1", "2", "3"]), Z: cell("0") };
  const r = (letter) => env[letter] ?? null;
  const sum = run("Σ(G)", "D", [], r);
  assert.equal(sum.status, "error");
  assert.match(h.describeResult(sum), /"N\/A" bukan angka/);
  // Unticking the "N/A" lets the sum through (the empty cell is skipped, never 0 by accident).
  assert.equal(run("Σ(G)", "71,500", ["Σ0#1"], r).status, "ok");
  const rows = run("G × 1", "C", [], r);
  assert.deepEqual(rows.rows.map((row) => row.status), ["ok", "error", "skip", "ok"]);
  assert.equal(run("D ÷ Z", "F", [], r).status, "error");
  assert.match(run("A × H", "C", [], r).error, /Jumlah baris berbeda \(4 dan 3\)/);
  assert.match(run("Q", "A", [], r).error, /Label Q/);
});

test("matching text and dates", () => {
  const env = {
    P: column(["PO-0001", "PT. Contoh Jaya", "PO-0003", "14 Nov 2026"]),
    Q: column(["PO-0001", "PT CONTOH JAYA", "PO-0008", "14/11/2026"]),
    R: cell("INV-0000-52"), S: cell("INV-0000-25"),
  };
  const r = (letter) => env[letter] ?? null;
  const result = run("P", "Q", [], r);
  assert.deepEqual(result.rows.map((row) => row.status), ["ok", "similar", "bad", "ok"]);
  assert.equal(result.rows[3].kind, "date");
  assert.equal(result.status, "bad");
  assert.match(h.describeResult(result), /1 mirip/);
  const diff = run("R", "S", [], r);
  assert.equal(diff.status, "bad");
  assert.deepEqual(diff.rows[0].difference.left, { before: "INV-0000-", diff: "52", after: "" });
  // A Text snip column declared as Teks is compared as text, even when it looks like a number.
  const ids = { X: column(["00123"]), Y: column(["123"]) };
  const ri = (letter) => ids[letter] ?? null;
  assert.equal(run("X", "Y", [], ri).status, "ok");
  assert.equal(run("X", "Y", [], ri, { X: "text", Y: "text" }).status, "bad");
  assert.equal(h.compareText("PT. Contoh  Jaya", "pt contoh jaya"), "similar");
});

test("typed constants keep their printed decimals", () => {
  assert.equal(h.normalizeNumber("1.685.675,50"), "1685675.50");
  assert.equal(h.normalizeNumber("11"), "11");
  const env = { T: column(["435,675", "1.250.000,50"]) };
  const r = (letter) => env[letter] ?? null;
  assert.equal(run("Σ(T)", "1685675.50", [], r).status, "ok");
  assert.equal(run("Σ(T)", "1685675.40", [], r).status, "bad");
});
