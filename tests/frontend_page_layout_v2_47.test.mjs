import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const load = async (name, replace = (text) => text) => import(`data:text/javascript;base64,${
  Buffer.from(replace(await readFile(new URL(`../frontend/src/js/${name}`, import.meta.url), "utf8"))).toString("base64")}`);
const classification = Buffer.from(await readFile(new URL("../frontend/src/js/page-classification.mjs", import.meta.url), "utf8")).toString("base64");
const { SHEET_WIDTH, chooseView, sheetWidth } = await load("page-layout.js");
const { pagesNotShown } = await load("page-filter.js",
  (text) => text.replace("./page-classification.mjs", `data:text/javascript;base64,${classification}`));

const digital = { has_extractable_text: true, source_candidate: "text_candidate" };
const scan = { source_candidate: "scan_candidate", image_count: 1 };
const waiting = { image_count: 1, table_extraction_status: "ocr_pending" };

test("the column is as wide as the sheet and only grows for a table that needs it", () => {
  assert.equal(sheetWidth({ available: 1880, columns: 6 }), SHEET_WIDTH);
  assert.equal(sheetWidth({ available: 1880, columns: 14 }), 14 * 96);
  assert.equal(sheetWidth({ available: 1880, columns: 6, overflow: 250, current: 1000 }), 1252);
  assert.equal(sheetWidth({ available: 1326, columns: 20 }), 1326, "never wider than the screen");
  assert.equal(sheetWidth({ available: 700, columns: 4 }), 700);
});

test("tabs only when the document has both kinds of pages", () => {
  assert.deepEqual(chooseView({ digital: 2, scan: 3, wanted: "scan" }), { view: "scan", tabs: true });
  assert.deepEqual(chooseView({ digital: 2, scan: 0, wanted: "scan" }), { view: "digital", tabs: false });
  assert.deepEqual(chooseView({ digital: 0, scan: 5 }), { view: "scan", tabs: false });
  assert.deepEqual(chooseView({}), { view: "digital", tabs: false });
});

test("Digital / Scan says how many pages it leaves out", () => {
  const mixed = [digital, scan, digital, waiting];
  assert.deepEqual(pagesNotShown(mixed, "digital"),
    { text: "2 halaman scan tidak ditampilkan.", button: "Tampilkan scan", kind: "scan", empty: false });
  assert.deepEqual(pagesNotShown([digital, scan, digital], "scan"),
    { text: "2 halaman digital tidak ditampilkan.", button: "Tampilkan digital", kind: "digital", empty: false });
  assert.equal(pagesNotShown([digital, digital], "digital"), null);
});

test("a document without the chosen kind says so and offers the other one", () => {
  const note = pagesNotShown([digital, digital], "scan");
  assert.equal(note.empty, true);
  assert.equal(note.text, "Dokumen ini tidak punya halaman scan; isinya 2 halaman digital.");
  assert.equal(note.button, "Tampilkan halaman digital");
});
