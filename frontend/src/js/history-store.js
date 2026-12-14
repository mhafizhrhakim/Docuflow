/**
 * Extraction history kept in this browser only (IndexedDB), for 24 hours.
 *
 * Each entry holds the PDF itself (for the preview), the extraction result
 * and every edit made to it (cell corrections, accepted OCR suggestions,
 * renamed tables). Nothing here is sent to the server; the server keeps no
 * PDFs, and its own caches also expire within 24 hours.
 *
 * The 24 hours run from the extraction, not from the last time the entry was
 * opened, so it is always clear when a document disappears. Extracting the
 * same file again replaces its entry and starts a new 24 hours.
 */

export const HISTORY_TTL_MS = 24 * 60 * 60 * 1000;
const DB_NAME = "docuflow-history";
const DB_VERSION = 1;
const META = "meta";
const PAYLOAD = "payload";
const EDIT_SAVE_DELAY_MS = 700;

function isScanPage(page) {
  return Boolean(page?.ocr_applied) || ["scan_candidate", "scan_with_text_layer"].includes(page?.source_candidate);
}

function isDataTable(table) {
  if (!table || typeof table !== "object" || table.is_source_table === false || table.is_summary === true) return false;
  const excluded = new Set(["key_value_group", "document_metadata", "document_header", "document_form"]);
  return !excluded.has(String(table.layout_type ?? "").toLowerCase())
    && !excluded.has(String(table.table_role ?? "").toLowerCase());
}

/** Small, list-friendly summary of an extraction result. */
export function summarizeResult(result) {
  const pages = Array.isArray(result?.pages) ? result.pages : [];
  const failedStatuses = new Set(["ocr_failed", "detection_error", "extraction_error", "rotated_page", "ocr_pending", "awaiting_ocr"]);
  let tables = 0;
  let rows = 0;
  let reviewCells = 0;
  let reviewPages = 0;
  const pageTypes = [];
  for (const page of pages) {
    const pageTables = (Array.isArray(page?.tables) ? page.tables : []).filter(isDataTable);
    tables += pageTables.length;
    rows += pageTables.reduce((sum, table) => sum + (Array.isArray(table.rows) ? table.rows.length : 0), 0);
    const flagged = pageTables.reduce((sum, table) => sum + (Array.isArray(table.cell_review_flags)
      ? table.cell_review_flags.flat().filter(Boolean).length : 0), 0);
    const pageIssues = Array.isArray(page?.page_review_issues) ? page.page_review_issues.length : 0;
    reviewCells += flagged;
    if (flagged || pageIssues || pageTables.some((table) => table.review_required)) reviewPages += 1;
    pageTypes.push({ page: Number(page?.page_number) || pageTypes.length + 1, type: isScanPage(page) ? "scan" : "digital" });
  }
  const failedPages = pages.filter((page) => failedStatuses.has(page?.table_extraction_status)).length;
  return {
    pages: pages.length,
    tables,
    rows,
    digitalPages: pageTypes.filter((entry) => entry.type === "digital").length,
    scanPages: pageTypes.filter((entry) => entry.type === "scan").length,
    pageTypes,
    reviewCells,
    reviewPages,
    failedPages,
    status: failedPages ? "partial" : reviewPages ? "review" : "ok",
  };
}

/** Stable id: the server's SHA-256 of the PDF when known, else name/size/date. */
export function historyIdFor(file, result) {
  const digest = String(result?.document_sha256 ?? "");
  if (/^[0-9a-f]{64}$/.test(digest)) return digest;
  return `local:${file?.name ?? "dokumen"}:${file?.size ?? 0}:${file?.lastModified ?? 0}`;
}

function plain(value) {
  return JSON.parse(JSON.stringify(value ?? null));
}

function request(idbRequest) {
  return new Promise((resolve, reject) => {
    idbRequest.onsuccess = () => resolve(idbRequest.result);
    idbRequest.onerror = () => reject(idbRequest.error);
  });
}

/** IndexedDB backend: two stores so the list never loads PDFs or results. */
export function createIndexedDbBackend(factory = globalThis.indexedDB) {
  let opening = null;
  const open = () => {
    if (!factory) return Promise.reject(new Error("Browser ini tidak mendukung penyimpanan riwayat."));
    opening ??= new Promise((resolve, reject) => {
      const openRequest = factory.open(DB_NAME, DB_VERSION);
      openRequest.onupgradeneeded = () => {
        const db = openRequest.result;
        if (!db.objectStoreNames.contains(META)) db.createObjectStore(META, { keyPath: "id" });
        if (!db.objectStoreNames.contains(PAYLOAD)) db.createObjectStore(PAYLOAD, { keyPath: "id" });
      };
      openRequest.onsuccess = () => resolve(openRequest.result);
      openRequest.onerror = () => { opening = null; reject(openRequest.error); };
    });
    return opening;
  };
  const run = async (stores, mode, work) => {
    const db = await open();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction(stores, mode);
      let value;
      Promise.resolve(work(transaction)).then((result) => { value = result; }, reject);
      transaction.oncomplete = () => resolve(value);
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error ?? new Error("Penyimpanan riwayat dibatalkan browser."));
    });
  };
  return {
    listMeta: () => run([META], "readonly", (tx) => request(tx.objectStore(META).getAll())),
    getMeta: (id) => run([META], "readonly", (tx) => request(tx.objectStore(META).get(id))),
    getPayload: (id) => run([PAYLOAD], "readonly", (tx) => request(tx.objectStore(PAYLOAD).get(id))),
    put: (meta, payload) => run([META, PAYLOAD], "readwrite", (tx) => {
      tx.objectStore(META).put(meta);
      if (payload) tx.objectStore(PAYLOAD).put(payload);
    }),
    remove: (id) => run([META, PAYLOAD], "readwrite", (tx) => {
      tx.objectStore(META).delete(id);
      tx.objectStore(PAYLOAD).delete(id);
    }),
  };
}

/** In-memory backend with the same contract (tests, or browsers without IndexedDB). */
export function createMemoryBackend() {
  const meta = new Map();
  const payload = new Map();
  return {
    listMeta: async () => [...meta.values()].map(plain),
    getMeta: async (id) => (meta.has(id) ? plain(meta.get(id)) : undefined),
    getPayload: async (id) => payload.get(id),
    put: async (metaValue, payloadValue) => {
      meta.set(metaValue.id, plain(metaValue));
      if (payloadValue) payload.set(payloadValue.id, payloadValue);
    },
    remove: async (id) => { meta.delete(id); payload.delete(id); },
  };
}

export function createHistoryStore({ backend = createIndexedDbBackend(), now = () => Date.now() } = {}) {
  const listeners = new Set();
  const tracked = new Map();
  let saveTimer = null;

  const emit = () => listeners.forEach((listener) => {
    try { listener(); } catch { /* a listener must not break the store */ }
  });

  async function purgeExpired() {
    const all = await backend.listMeta();
    const expired = all.filter((item) => Number(item.expiresAt) <= now());
    for (const item of expired) await backend.remove(item.id);
    if (expired.length) emit();
    return all.filter((item) => Number(item.expiresAt) > now());
  }

  async function list() {
    const live = await purgeExpired();
    return live.sort((a, b) => Number(b.extractedAt) - Number(a.extractedAt));
  }

  async function saveExtraction({ file, result, source = "single" }) {
    if (!file || !Array.isArray(result?.pages) || !result.pages.length) return null;
    const id = historyIdFor(file, result);
    const extractedAt = now();
    const meta = {
      id,
      name: String(file.name ?? "dokumen.pdf"),
      size: Number(file.size) || 0,
      source,
      extractedAt,
      expiresAt: extractedAt + HISTORY_TTL_MS,
      documentSha256: /^[0-9a-f]{64}$/.test(String(result.document_sha256 ?? "")) ? result.document_sha256 : null,
      summary: summarizeResult(result),
    };
    const pdf = file instanceof Blob ? file : null;
    await backend.put(meta, { id, pdf, result: plain(result) });
    emit();
    return id;
  }

  async function open(id) {
    const meta = await backend.getMeta(id);
    if (!meta) return null;
    if (Number(meta.expiresAt) <= now()) {
      await backend.remove(id);
      emit();
      return null;
    }
    const payload = await backend.getPayload(id);
    return payload ? { meta, pdf: payload.pdf, result: payload.result } : null;
  }

  async function updateResult(id, result) {
    const meta = await backend.getMeta(id);
    if (!meta || Number(meta.expiresAt) <= now()) return false;
    const payload = await backend.getPayload(id);
    // The 24 hours are not extended by edits.
    await backend.put({ ...meta, summary: summarizeResult(result), editedAt: now() },
      { id, pdf: payload?.pdf ?? null, result: plain(result) });
    emit();
    return true;
  }

  async function remove(id) {
    await backend.remove(id);
    tracked.delete(id);
    emit();
  }

  async function clear() {
    const all = await backend.listMeta();
    for (const item of all) await backend.remove(item.id);
    tracked.clear();
    emit();
    return all;
  }

  /** Persist edits made to this in-memory result into its history entry. */
  function track(id, result) {
    if (id && result) tracked.set(id, result);
  }

  function untrack(id) {
    tracked.delete(id);
  }

  async function flushEdits() {
    clearTimeout(saveTimer);
    saveTimer = null;
    for (const [id, result] of [...tracked]) {
      try { await updateResult(id, result); } catch { /* best effort */ }
    }
  }

  function scheduleEditSave() {
    if (!tracked.size) return;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => { void flushEdits(); }, EDIT_SAVE_DELAY_MS);
  }

  globalThis.document?.addEventListener?.("docuflow:table-edited", scheduleEditSave);
  globalThis.addEventListener?.("pagehide", () => { void flushEdits(); });

  return {
    list,
    purgeExpired,
    saveExtraction,
    open,
    updateResult,
    remove,
    clear,
    track,
    untrack,
    flushEdits,
    onChange: (listener) => { listeners.add(listener); return () => listeners.delete(listener); },
  };
}

let sharedStore = null;

/** One store per page, shared by the Single, Multi and Riwayat views. */
export function getHistoryStore() {
  sharedStore ??= createHistoryStore({
    backend: globalThis.indexedDB ? createIndexedDbBackend() : createMemoryBackend(),
  });
  return sharedStore;
}

/** "22 jam", "35 menit", "kurang dari 1 menit". */
export function formatRemaining(ms) {
  const minutes = Math.floor(Math.max(0, ms) / 60000);
  if (minutes >= 60) return `${Math.floor(minutes / 60)} jam${minutes % 60 && minutes < 600 ? ` ${minutes % 60} menit` : ""}`;
  if (minutes >= 1) return `${minutes} menit`;
  return "kurang dari 1 menit";
}
