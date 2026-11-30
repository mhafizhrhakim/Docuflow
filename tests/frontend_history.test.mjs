import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../frontend/src/js/history-store.js", import.meta.url), "utf8");
const history = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const {
  HISTORY_TTL_MS, createHistoryStore, createMemoryBackend, summarizeResult, historyIdFor, formatRemaining,
} = history;

const SHA = "a".repeat(64);
const result = (title = "A. Tiket") => ({
  document_sha256: SHA,
  pages: [
    { page_number: 1, source_candidate: "native_candidate", tables: [
      { table_role: "line_items", is_source_table: true, headers: ["Kategori", "Masuk"], rows: [["Akses", "42"], ["Email", "19"]], table_title: title },
    ] },
    { page_number: 2, ocr_applied: true, tables: [
      { table_role: "line_items", is_source_table: true, headers: ["No"], rows: [["1"]], cell_review_flags: [[true]], review_required: true },
      { table_role: "document_metadata", is_source_table: true, rows: [["x"]] },
    ] },
    { page_number: 3, table_extraction_status: "no_table_detected", tables: [] },
  ],
});
const file = (name = "laporan.pdf") => new Blob(["%PDF-1.7"], { type: "application/pdf" });

function namedFile(name) {
  const blob = file();
  Object.defineProperty(blob, "name", { value: name });
  return blob;
}

test("summary counts pages by type, data tables, rows and cells to check", () => {
  const summary = summarizeResult(result());
  assert.equal(summary.pages, 3);
  assert.equal(summary.tables, 2);
  assert.equal(summary.rows, 3);
  assert.equal(summary.digitalPages, 2);
  assert.equal(summary.scanPages, 1);
  assert.equal(summary.reviewCells, 1);
  assert.equal(summary.status, "review");
  assert.deepEqual(summary.pageTypes.map((entry) => entry.type), ["digital", "scan", "digital"]);
});

test("history keeps an entry for 24 hours from extraction; edits do not extend it", async () => {
  let clock = 1_000_000;
  const store = createHistoryStore({ backend: createMemoryBackend(), now: () => clock });
  const id = await store.saveExtraction({ file: namedFile("laporan.pdf"), result: result(), source: "single" });
  assert.equal(id, SHA);
  let [entry] = await store.list();
  assert.equal(entry.expiresAt - entry.extractedAt, HISTORY_TTL_MS);

  clock += 60 * 60 * 1000;
  const edited = result("Tiket per kategori");
  assert.equal(await store.updateResult(id, edited), true);
  [entry] = await store.list();
  assert.equal(entry.expiresAt, 1_000_000 + HISTORY_TTL_MS);
  const opened = await store.open(id);
  assert.equal(opened.result.pages[0].tables[0].table_title, "Tiket per kategori");
  assert.ok(opened.pdf instanceof Blob);

  clock = 1_000_000 + HISTORY_TTL_MS + 1;
  assert.deepEqual(await store.list(), []);
  assert.equal(await store.open(id), null);
});

test("extracting the same file again replaces its entry and restarts the 24 hours", async () => {
  let clock = 5_000;
  const store = createHistoryStore({ backend: createMemoryBackend(), now: () => clock });
  await store.saveExtraction({ file: namedFile("laporan.pdf"), result: result(), source: "single" });
  clock += 10_000;
  await store.saveExtraction({ file: namedFile("laporan (1).pdf"), result: result(), source: "multi" });
  const other = { ...result(), document_sha256: "b".repeat(64) };
  clock += 10_000;
  await store.saveExtraction({ file: namedFile("lain.pdf"), result: other, source: "multi" });
  const entries = await store.list();
  assert.deepEqual(entries.map((entry) => entry.name), ["lain.pdf", "laporan (1).pdf"]);
  assert.equal(entries[1].expiresAt, 15_000 + HISTORY_TTL_MS);
});

test("delete and clear remove entries; tracked results are saved after an edit flush", async () => {
  const store = createHistoryStore({ backend: createMemoryBackend() });
  const live = result();
  const id = await store.saveExtraction({ file: namedFile("a.pdf"), result: live });
  store.track(id, live);
  live.pages[0].tables[0].user_title = "Diganti";
  await store.flushEdits();
  assert.equal((await store.open(id)).result.pages[0].tables[0].user_title, "Diganti");
  await store.remove(id);
  assert.deepEqual(await store.list(), []);
  await store.saveExtraction({ file: namedFile("b.pdf"), result: result() });
  const removed = await store.clear();
  assert.equal(removed.length, 1);
  assert.deepEqual(await store.list(), []);
});

test("results without pages are not saved; ids fall back to file identity", async () => {
  const store = createHistoryStore({ backend: createMemoryBackend() });
  assert.equal(await store.saveExtraction({ file: namedFile("x.pdf"), result: { pages: [] } }), null);
  assert.match(historyIdFor({ name: "x.pdf", size: 10, lastModified: 7 }, {}), /^local:x\.pdf:10:7$/);
  assert.equal(formatRemaining(22 * 3600 * 1000 + 5 * 60 * 1000), "22 jam");
  assert.equal(formatRemaining(5 * 3600 * 1000 + 30 * 60 * 1000), "5 jam 30 menit");
  assert.equal(formatRemaining(35 * 60 * 1000), "35 menit");
  assert.equal(formatRemaining(10), "kurang dari 1 menit");
});
