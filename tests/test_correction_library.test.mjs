import test from "node:test";
import assert from "node:assert/strict";
import {
  createCorrectionLibrary,
  CORRECTION_LIBRARY_MAX_ENTRIES,
  CORRECTION_LIBRARY_VERSION,
} from "../frontend/src/js/correction-library.js";

function createMemoryAdapter(initial = []) {
  const records = new Map(initial.map((record) => [record.id, structuredClone(record)]));
  return {
    records,
    async put(record) { records.set(record.id, structuredClone(record)); },
    async getAll() { return [...records.values()].map((record) => structuredClone(record)); },
  };
}

function makeHistory(initial = []) {
  const adapter = createMemoryAdapter(initial);
  let tick = 0;
  const history = createCorrectionLibrary({
    adapter,
    now: () => new Date(Date.UTC(2026, 10, 20, 0, 0, tick++)),
  });
  return { history, adapter };
}

const accepted = {
  original: "INVOlCE",
  suggestion: "INVOICE",
  decision: "accepted",
  column_context: "DESCRIPTION",
  language: "en",
  domains: ["invoice", "procurement"],
};

test("records only approved token pairs and never stores source document evidence", async () => {
  const { history, adapter } = makeHistory();
  const record = await history.recordApprovedCorrection({ ...accepted, raw_text: "private cell text", filename: "private.pdf", source_bbox: [1, 2, 3, 4] });
  assert.equal(record.original, "INVOlCE");
  assert.equal(record.suggestion, "INVOICE");
  assert.equal(record.decision, "accepted");
  assert.equal("raw_text" in record, false);
  assert.equal("filename" in record, false);
  assert.equal("source_bbox" in record, false);
  assert.equal(adapter.records.size, 1);
});

test("rejects multiword, numeric, invalid, ignored, and no-op decisions", async () => {
  const { history, adapter } = makeHistory();
  await assert.rejects(history.recordApprovedCorrection({ ...accepted, original: "INVOICE NUMBER" }), /tidak valid/);
  await assert.rejects(history.recordApprovedCorrection({ ...accepted, original: "2O" }), /tidak valid/);
  await assert.rejects(history.recordApprovedCorrection({ ...accepted, suggestion: "INVOlCE" }), /tidak valid/);
  await assert.rejects(history.recordApprovedCorrection({ ...accepted, decision: "ignored" }), /tidak valid/);
  assert.equal(adapter.records.size, 0);
});

test("only accepted records become reusable rules and duplicate rules are collapsed", async () => {
  const { history, adapter } = makeHistory();
  await history.recordApprovedCorrection(accepted);
  await history.recordApprovedCorrection({ ...accepted, created_at: "2026-11-21T00:00:00.000Z" });
  await adapter.put({ id: "legacy-ignored", ...accepted, decision: "ignored" });
  const rules = await history.getAcceptedRules();
  assert.equal(rules.length, 1);
  assert.deepEqual(rules[0], {
    original: "INVOlCE",
    suggestion: "INVOICE",
    column_context: "DESCRIPTION",
    language: "en",
    domains: ["invoice", "procurement"],
  });
});

test("keeps the existing IndexedDB schema and exposes no user-managed Library controls", async () => {
  const { history } = makeHistory();
  assert.equal(CORRECTION_LIBRARY_VERSION, 1);
  assert.equal(CORRECTION_LIBRARY_MAX_ENTRIES, 5000);
  assert.equal(typeof history.recordApprovedCorrection, "function");
  assert.equal(typeof history.getAcceptedRules, "function");
  for (const removedAction of ["listDecisions", "removeDecision", "clear", "exportJson", "importJson"]) {
    assert.equal(removedAction in history, false);
  }
});

test("normalizes harmless punctuation in column context without retaining unsafe text", async () => {
  const { history } = makeHistory();
  const record = await history.recordApprovedCorrection({
    ...accepted,
    column_context: "Unit Price (USD):\nAmount",
  });
  assert.equal(record.column_context, "Unit Price USD Amount");
});
