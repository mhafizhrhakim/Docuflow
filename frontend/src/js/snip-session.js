/**
 * v2.40 Snip: the state of one snip session, without any DOM.
 *
 * Text snip is a grid: one row per document, one column per field the user
 * names ("Nomor dokumen", "Tanggal", "Total"). Every filled cell keeps where
 * its value came from (page and box), so it can be shown again on the PDF.
 * Table snip is a list of tables taken from boxes on the documents.
 */

import { guessKind } from "./snip-values.js";

export const DEFAULT_FIELDS = [
  { name: "Nomor dokumen", kind: "text" },
  { name: "Tanggal", kind: "date" },
  { name: "Total", kind: "number" },
];

export const FIELD_KINDS = ["text", "date", "number"];
const UNDO_LIMIT = 60;

function clone(value) {
  return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
}

function newId(prefix) {
  return `${prefix}${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
}

export function createSnipSession(saved = null) {
  let state = {
    fields: DEFAULT_FIELDS.map((field) => ({ id: newId("f"), name: field.name, kind: field.kind, kindSet: true })),
    docs: [],
    cells: {},
    active: null,
    tableSnips: [],
    mode: "text",
    hitung: null,
  };
  if (saved && typeof saved === "object") {
    state = {
      fields: Array.isArray(saved.fields) && saved.fields.length ? clone(saved.fields) : state.fields,
      docs: Array.isArray(saved.docs) ? clone(saved.docs) : [],
      cells: saved.cells && typeof saved.cells === "object" ? clone(saved.cells) : {},
      active: saved.active ? clone(saved.active) : null,
      tableSnips: Array.isArray(saved.tableSnips) ? clone(saved.tableSnips) : [],
      mode: saved.mode === "table" ? "table" : "text",
      hitung: saved.hitung && typeof saved.hitung === "object" ? clone(saved.hitung) : null,
    };
  }
  const undoStack = [];
  const redoStack = [];
  const listeners = new Set();

  const emit = (reason) => listeners.forEach((listener) => {
    try { listener(reason); } catch (error) { console.error(error); }
  });

  function gridSnapshot() {
    return clone({ fields: state.fields, cells: state.cells, active: state.active });
  }

  /** Run a change to the grid as one undoable step. */
  function change(mutate, reason = "grid") {
    const before = gridSnapshot();
    const result = mutate();
    if (result === false) return false;
    undoStack.push(before);
    if (undoStack.length > UNDO_LIMIT) undoStack.shift();
    redoStack.length = 0;
    emit(reason);
    return result ?? true;
  }

  function restoreGrid(snapshot) {
    state.fields = snapshot.fields;
    state.cells = snapshot.cells;
    state.active = snapshot.active;
  }

  const field = (id) => state.fields.find((entry) => entry.id === id) ?? null;
  const doc = (key) => state.docs.find((entry) => entry.key === key) ?? null;
  const cell = (docKey, fieldId) => state.cells?.[docKey]?.[fieldId] ?? null;

  function putCell(docKey, fieldId, value) {
    state.cells[docKey] ??= {};
    if (value === null) delete state.cells[docKey][fieldId];
    else state.cells[docKey][fieldId] = value;
  }

  return {
    get state() { return state; },
    field,
    doc,
    cell,
    subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); },

    // ---- fields ----------------------------------------------------------
    addField(name = "") {
      return change(() => {
        const used = new Set(state.fields.map((entry) => entry.name));
        let label = String(name || "").trim();
        if (!label) {
          let number = state.fields.length + 1;
          while (used.has(`Kolom ${number}`)) number += 1;
          label = `Kolom ${number}`;
        }
        const entry = { id: newId("f"), name: label, kind: "text", kindSet: false };
        state.fields.push(entry);
        return entry.id;
      });
    },
    renameField(id, name) {
      const entry = field(id);
      const label = String(name ?? "").trim();
      if (!entry || !label || label === entry.name) return false;
      return change(() => { entry.name = label.slice(0, 80); });
    },
    setFieldKind(id, kind) {
      const entry = field(id);
      if (!entry || !FIELD_KINDS.includes(kind) || (entry.kind === kind && entry.kindSet)) return false;
      return change(() => { entry.kind = kind; entry.kindSet = true; });
    },
    removeField(id) {
      if (!field(id) || state.fields.length <= 1) return false;
      return change(() => {
        state.fields = state.fields.filter((entry) => entry.id !== id);
        Object.values(state.cells).forEach((row) => { delete row[id]; });
        if (state.active?.fieldId === id) state.active = { ...state.active, fieldId: state.fields[0].id };
      });
    },
    fieldHasValues(id) {
      return Object.values(state.cells).some((row) => row?.[id] && (row[id].text || row[id].skipped));
    },

    // ---- documents ---------------------------------------------------------
    addDoc(entry) {
      const key = entry.key ?? newId("d");
      if (doc(key)) return key;
      state.docs.push({ key, name: String(entry.name ?? "dokumen"), status: entry.status ?? "queued", historyId: entry.historyId ?? null, error: "" });
      if (!state.active) state.active = { docKey: key, fieldId: state.fields[0]?.id ?? null };
      emit("docs");
      return key;
    },
    updateDoc(key, patch) {
      const entry = doc(key);
      if (!entry) return;
      Object.assign(entry, patch);
      emit("docs");
    },
    removeDoc(key) {
      if (!doc(key)) return;
      state.docs = state.docs.filter((entry) => entry.key !== key);
      delete state.cells[key];
      state.tableSnips = state.tableSnips.filter((snip) => snip.docKey !== key);
      if (state.active?.docKey === key) {
        state.active = state.docs.length ? { docKey: state.docs[0].key, fieldId: state.fields[0].id } : null;
      }
      undoStack.length = 0;
      redoStack.length = 0;
      emit("docs");
    },

    // ---- cells -----------------------------------------------------------
    setActive(docKey, fieldId) {
      if (!doc(docKey) || !field(fieldId)) return;
      state.active = { docKey, fieldId };
      emit("active");
    },
    /** Put a snipped value in a cell. A column whose type was never chosen takes it from the first value. */
    snipCell(docKey, fieldId, value) {
      if (!doc(docKey) || !field(fieldId)) return false;
      return change(() => {
        const entry = field(fieldId);
        if (!entry.kindSet && !Object.values(state.cells).some((row) => row?.[fieldId]?.text)) {
          entry.kind = guessKind(value.text);
        }
        putCell(docKey, fieldId, {
          text: String(value.text ?? ""),
          page: Number(value.page) || null,
          bbox: Array.isArray(value.bbox) ? value.bbox.map(Number) : null,
          confidence: Number.isFinite(Number(value.confidence)) && value.confidence !== null ? Number(value.confidence) : null,
          edited: false,
          skipped: false,
        });
      });
    },
    editCell(docKey, fieldId, text) {
      const current = cell(docKey, fieldId);
      const next = String(text ?? "").trim();
      if (current?.text === next && !current?.skipped) return false;
      return change(() => {
        if (!next) {
          putCell(docKey, fieldId, null);
          return;
        }
        putCell(docKey, fieldId, { ...(current ?? { page: null, bbox: null, confidence: null }), text: next, edited: true, skipped: false });
      });
    },
    skipCell(docKey, fieldId) {
      if (!doc(docKey) || !field(fieldId)) return false;
      return change(() => putCell(docKey, fieldId, { text: "", page: null, bbox: null, confidence: null, edited: false, skipped: true }));
    },
    clearCell(docKey, fieldId) {
      if (!cell(docKey, fieldId)) return false;
      return change(() => putCell(docKey, fieldId, null));
    },

    /**
     * The cell after this one: to the right in the same row; after the last
     * column, the first column of the next document that is ready.
     */
    nextCell(from = state.active, isReady = () => true) {
      if (!from) return null;
      const column = state.fields.findIndex((entry) => entry.id === from.fieldId);
      if (column >= 0 && column < state.fields.length - 1) {
        return { docKey: from.docKey, fieldId: state.fields[column + 1].id };
      }
      const row = state.docs.findIndex((entry) => entry.key === from.docKey);
      for (let index = row + 1; index < state.docs.length; index += 1) {
        if (isReady(state.docs[index])) return { docKey: state.docs[index].key, fieldId: state.fields[0].id };
      }
      return null;
    },

    canUndo: () => undoStack.length > 0,
    canRedo: () => redoStack.length > 0,
    undo() {
      const snapshot = undoStack.pop();
      if (!snapshot) return false;
      redoStack.push(gridSnapshot());
      restoreGrid(snapshot);
      emit("undo");
      return true;
    },
    redo() {
      const snapshot = redoStack.pop();
      if (!snapshot) return false;
      undoStack.push(gridSnapshot());
      restoreGrid(snapshot);
      emit("redo");
      return true;
    },

    stats() {
      let filled = 0;
      let skipped = 0;
      state.docs.forEach((entry) => {
        state.fields.forEach((column) => {
          const value = cell(entry.key, column.id);
          if (value?.skipped) skipped += 1;
          else if (value?.text) filled += 1;
        });
      });
      return { documents: state.docs.length, fields: state.fields.length, filled, skipped, total: state.docs.length * state.fields.length };
    },

    // ---- table snips -------------------------------------------------------
    addTableSnip({ docKey, pageNumber, table }) {
      const entry = doc(docKey);
      if (!entry || !table) return null;
      const id = newId("t");
      const number = state.tableSnips.reduce((max, snip) => Math.max(max, Number(snip.number) || 0), 0) + 1;
      state.tableSnips.unshift({ id, number, docKey, docName: entry.name, pageNumber: Number(pageNumber) || 1, table, createdAt: Date.now() });
      emit("tables");
      return id;
    },
    removeTableSnip(id) {
      const before = state.tableSnips.length;
      state.tableSnips = state.tableSnips.filter((snip) => snip.id !== id);
      if (state.tableSnips.length !== before) emit("tables");
    },
    restoreTableSnip(snip, position = 0) {
      if (!snip || state.tableSnips.some((entry) => entry.id === snip.id)) return;
      state.tableSnips.splice(Math.max(0, Math.min(position, state.tableSnips.length)), 0, snip);
      emit("tables");
    },
    touchTables() { emit("tables"); },

    setMode(mode) {
      const next = mode === "table" ? "table" : "text";
      if (state.mode === next) return;
      state.mode = next;
      emit("mode");
    },

    toJSON() {
      return clone({
        fields: state.fields,
        docs: state.docs.filter((entry) => entry.historyId).map(({ key, name, historyId }) => ({ key, name, historyId, status: "ready" })),
        cells: state.cells,
        active: state.active,
        tableSnips: state.tableSnips,
        mode: state.mode,
        hitung: state.hitung ?? null,
      });
    },
  };
}
