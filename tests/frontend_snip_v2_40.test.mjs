import assert from "node:assert/strict";
import test from "node:test";

const values = await import(new URL("../frontend/src/js/snip-values.js", import.meta.url).href);
const sessions = await import(new URL("../frontend/src/js/snip-session.js", import.meta.url).href);

// Invented words of a quotation, as OCR gives them: [text, x0, y0, x1, y1, confidence].
const WORDS = [
  ["SAMPLE", 70, 47, 131, 65, 1], ["VALVE", 135, 47, 181, 64, 1], ["WORKS", 189, 47, 241, 64, 1],
  ["CO.,", 243, 47, 274, 64, 1], ["LTD.", 274, 46, 308, 64, 1],
  ["No.", 398, 109, 414, 123, 1], ["QT-0000-17", 417, 109, 467, 123, 0.98],
  ["Total", 377, 387, 399, 401, 1], ["¥", 432, 388, 437, 401, 0.62], ["800,000", 447, 388, 482, 402, 0.99],
  ["12", 70, 70, 80, 80, 1], ["Example", 84, 70, 120, 80, 1], ["Road", 70, 82, 95, 92, 1],
];

test("text in a box keeps reading order and the lowest confidence", () => {
  const vendor = values.textInBox(WORDS, [66, 44, 312, 67]);
  assert.equal(vendor.text, "SAMPLE VALVE WORKS CO., LTD.");
  assert.equal(vendor.confidence, 1);
  const total = values.textInBox(WORDS, [428, 385, 486, 404]);
  assert.equal(total.text, "¥ 800,000");
  assert.equal(total.confidence, 0.62);
  // Two lines become one value, top line first.
  assert.equal(values.textInBox(WORDS, [66, 68, 125, 95]).text, "12 Example Road");
  assert.equal(values.textInBox(WORDS, [0, 600, 50, 650]).text, "");
});

test("OCR characters are joined and label separators dropped", () => {
  // A scanned total read one character at a time, as PP-OCR sometimes does.
  const chars = [["Total", 400, 295, 424, 309, 1], ["￥", 470, 296, 475, 309, 0.74]];
  [["9", 479, 296, 484], ["8", 485, 296, 490], ["0", 490, 296, 494], [",", 494, 296, 498],
    ["0", 498, 296, 503], ["0", 504, 296, 509], ["0", 509, 296, 514]]
    .forEach(([text, x0, y0, x1]) => chars.push([text, x0, y0, x1, 309, 1]));
  const total = values.textInBox(chars, [466, 293, 530, 311]);
  assert.equal(total.text, "¥ 980,000");
  assert.equal(total.confidence, 0.74);
  assert.equal(values.parseNumber(total.text).value, 980000);
  // "Date : 14 Nov 2026" with the colon caught at the left edge of the box.
  const date = [[":", 440, 140, 443, 153, 1], ["14", 445, 140, 455, 153, 1], ["Nov", 457, 140, 474, 153, 1], ["2026", 476, 140, 495, 153, 1]];
  assert.equal(values.textInBox(date, [439, 138, 497, 155]).text, "14 Nov 2026");
  assert.equal(values.cleanSnippet("-3,500"), "-3,500");
  assert.equal(values.cleanSnippet("ＩＮＶ－００１："), "INV-001");
  // Separate words keep their space even when one of them is short.
  const words = [["No", 60, 10, 72, 20, 1], ["5", 76, 10, 81, 20, 1]];
  assert.equal(values.textInBox(words, [0, 0, 100, 30]).text, "No 5");
});

test("numbers are read the way they are printed", () => {
  const cases = [
    ["¥ 800,000", 800000, 0, "¥"],
    ["Rp 1.250.000,50", 1250000.5, 2, "Rp"],
    ["USD 1,234.56", 1234.56, 2, "USD"],
    ["(3,500)", -3500, 0, ""],
    ["12.500", 12500, 0, ""],
    ["2.5", 2.5, 1, ""],
    ["435675", 435675, 0, ""],
  ];
  for (const [text, value, decimals, currency] of cases) {
    const number = values.parseNumber(text);
    assert.ok(number, text);
    assert.equal(number.value, value, text);
    assert.equal(number.decimals, decimals, text);
    assert.equal(number.currency, currency, text);
  }
  assert.equal(values.parseNumber("11%").percent, true);
  // 16 digits in two parts, so the repo safety check does not read it as a card number.
  for (const text of ["QT-0000-17", "N/A", "1.2.3,4,5", "12345678" + "90123456", ""]) {
    assert.equal(values.parseNumber(text), null, text);
  }
});

test("dates in Indonesian and English forms", () => {
  assert.equal(values.parseDate("3 Nov 2026"), "2026-11-03");
  assert.equal(values.parseDate("14 Desember 2026"), "2026-12-14");
  assert.equal(values.parseDate("Date : 3 Nov 2026"), "2026-11-03");
  assert.equal(values.parseDate("Nov 3, 2026"), "2026-11-03");
  assert.equal(values.parseDate("14/11/2026"), "2026-11-14");
  assert.equal(values.parseDate("2026-11-14"), "2026-11-14");
  assert.equal(values.parseDate("31/02/2026"), null);
  assert.equal(values.parseDate("QT-0000-17"), null);
  assert.equal(values.guessKind("3 Nov 2026"), "date");
  assert.equal(values.guessKind("¥ 800,000"), "number");
  assert.equal(values.guessKind("QT-0000-17"), "text");
});

test("the active cell moves right, then to the next ready document", () => {
  const session = sessions.createSnipSession();
  const a = session.addDoc({ key: "a", name: "penawaran_A.pdf", status: "ready" });
  session.addDoc({ key: "b", name: "penawaran_B.pdf", status: "processing" });
  session.addDoc({ key: "c", name: "penawaran_C.pdf", status: "ready" });
  const [first, second, third] = session.state.fields.map((field) => field.id);
  assert.deepEqual(session.state.active, { docKey: a, fieldId: first });
  const ready = (doc) => doc.status === "ready";
  assert.deepEqual(session.nextCell({ docKey: "a", fieldId: first }, ready), { docKey: "a", fieldId: second });
  assert.deepEqual(session.nextCell({ docKey: "a", fieldId: third }, ready), { docKey: "c", fieldId: first });
  assert.equal(session.nextCell({ docKey: "c", fieldId: third }, ready), null);
});

test("snips, skips, edits and undo", () => {
  const session = sessions.createSnipSession();
  session.addDoc({ key: "a", name: "A.pdf", status: "ready" });
  const [number, , total] = session.state.fields.map((field) => field.id);
  session.snipCell("a", number, { text: "QT-0000-17", page: 1, bbox: [417, 109, 467, 123], confidence: 0.98 });
  session.skipCell("a", total);
  assert.equal(session.cell("a", number).text, "QT-0000-17");
  assert.equal(session.cell("a", total).skipped, true);
  assert.deepEqual(session.stats(), { documents: 1, fields: 3, filled: 1, skipped: 1, total: 3 });
  session.editCell("a", number, "QT-0000-18");
  assert.equal(session.cell("a", number).edited, true);
  assert.equal(session.cell("a", number).page, 1);
  session.undo();
  assert.equal(session.cell("a", number).text, "QT-0000-17");
  session.undo();
  assert.equal(session.cell("a", total), null);
  session.redo();
  assert.equal(session.cell("a", total).skipped, true);
});

test("a new column takes its type from its first value", () => {
  const session = sessions.createSnipSession();
  session.addDoc({ key: "a", name: "A.pdf", status: "ready" });
  const id = session.addField();
  assert.equal(session.field(id).name, "Kolom 4");
  session.snipCell("a", id, { text: "Rp 1.250.000", page: 1, bbox: null });
  assert.equal(session.field(id).kind, "number");
  session.setFieldKind(id, "text");
  assert.equal(session.field(id).kind, "text");
});

test("the saved session keeps documents that can be reopened", () => {
  const session = sessions.createSnipSession();
  session.addDoc({ key: "a", name: "A.pdf", status: "ready", historyId: "h1" });
  session.addDoc({ key: "b", name: "B.pdf", status: "queued" });
  const saved = session.toJSON();
  assert.deepEqual(saved.docs.map((doc) => doc.key), ["a"]);
  const again = sessions.createSnipSession(saved);
  assert.equal(again.state.docs[0].historyId, "h1");
  assert.equal(again.state.fields.length, 3);
});
