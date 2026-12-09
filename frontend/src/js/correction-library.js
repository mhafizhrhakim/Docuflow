/**
 * Browser-local, internal history of user-approved OCR token corrections.
 *
 * The IndexedDB name, object store, key path, and schema version are retained so
 * existing records remain intact. The module intentionally exposes no history
 * browsing, deletion, clearing, import, or export operations. Only accepted
 * token pairs are returned to the correction engine; ignored decisions remain
 * inert legacy data and are not reused.
 */

export const CORRECTION_LIBRARY_SCHEMA = "docuflow-correction-library";
export const CORRECTION_LIBRARY_VERSION = 1;
export const CORRECTION_LIBRARY_MAX_ENTRIES = 5000;
const STORE_NAME = "decisions";
const DB_NAME = "docuflow-correction-library";
const TOKEN_PATTERN = /^\p{L}{2,64}$/u;
const CONTEXT_PATTERN = /^[\p{L}\p{N}\s'"#&./_-]{0,80}$/u;
const ALLOWED_LANGUAGES = new Set(["auto", "id", "en"]);
const ALLOWED_DOMAINS = new Set(["invoice", "procurement", "shipping"]);

function createId() {
  try {
    if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  } catch { /* Use a local opaque fallback in older browser contexts. */ }
  return `correction-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 14)}`;
}

function sanitizeApprovedCorrection(input, { now = () => new Date() } = {}) {
  if (!input || typeof input !== "object") return null;
  const original = String(input.original ?? "").trim();
  const suggestion = String(input.suggestion ?? "").trim();
  const decision = String(input.decision ?? "accepted").trim().toLowerCase();
  const columnContext = String(input.column_context ?? "")
    .replace(/[^\p{L}\p{N}\s'"#&./_-]/gu, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 80);
  const language = String(input.language ?? "auto").trim().toLowerCase();
  const domains = Array.isArray(input.domains)
    ? [...new Set(input.domains.map((value) => String(value).trim().toLowerCase()).filter((value) => ALLOWED_DOMAINS.has(value)))].slice(0, 3)
    : [];

  if (!TOKEN_PATTERN.test(original) || !TOKEN_PATTERN.test(suggestion)) return null;
  if (original.toLocaleLowerCase() === suggestion.toLocaleLowerCase()) return null;
  if (decision !== "accepted" || !ALLOWED_LANGUAGES.has(language)) return null;
  if (!CONTEXT_PATTERN.test(columnContext)) return null;

  return {
    id: createId(),
    original,
    suggestion,
    decision: "accepted",
    column_context: columnContext,
    language,
    domains,
    created_at: now().toISOString(),
  };
}

function createIndexedDbAdapter(indexedDBRef = globalThis.indexedDB) {
  let databasePromise;
  const openDatabase = () => {
    if (!indexedDBRef) {
      return Promise.reject(new Error("IndexedDB tidak tersedia pada browser ini."));
    }
    if (!databasePromise) {
      databasePromise = new Promise((resolve, reject) => {
        const request = indexedDBRef.open(DB_NAME, CORRECTION_LIBRARY_VERSION);
        request.onupgradeneeded = () => {
          const database = request.result;
          if (!database.objectStoreNames.contains(STORE_NAME)) {
            const store = database.createObjectStore(STORE_NAME, { keyPath: "id" });
            store.createIndex("created_at", "created_at", { unique: false });
            store.createIndex("decision", "decision", { unique: false });
          }
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error || new Error("Gagal membuka riwayat koreksi lokal."));
        request.onblocked = () => reject(new Error("Riwayat koreksi sedang digunakan oleh tab lain."));
      });
    }
    return databasePromise;
  };

  const run = async (mode, action) => {
    const database = await openDatabase();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(STORE_NAME, mode);
      const store = transaction.objectStore(STORE_NAME);
      let request;
      try { request = action(store); }
      catch (error) { reject(error); return; }
      let result;
      if (request) {
        request.onsuccess = () => { result = request.result; };
        request.onerror = () => reject(request.error || new Error("Operasi riwayat koreksi gagal."));
      }
      transaction.oncomplete = () => resolve(result);
      transaction.onerror = () => reject(transaction.error || new Error("Transaksi riwayat koreksi gagal."));
      transaction.onabort = () => reject(transaction.error || new Error("Transaksi riwayat koreksi dibatalkan."));
    });
  };

  return {
    put: (record) => run("readwrite", (store) => store.put(record)),
    getAll: () => run("readonly", (store) => store.getAll()),
  };
}

export function createCorrectionLibrary({ adapter = createIndexedDbAdapter(), now = () => new Date() } = {}) {
  async function recordApprovedCorrection(input) {
    const record = sanitizeApprovedCorrection(input, { now });
    if (!record) throw new TypeError("Persetujuan koreksi tidak valid atau bukan satu token alfabetik.");
    const entries = await adapter.getAll();
    if (entries.length >= CORRECTION_LIBRARY_MAX_ENTRIES) {
      throw new Error("Kapasitas riwayat koreksi lokal tercapai; data lama tetap dipertahankan.");
    }
    await adapter.put(record);
    return record;
  }

  async function getAcceptedRules({ limit = 500 } = {}) {
    const boundedLimit = Math.max(1, Math.min(500, Number.isFinite(Number(limit)) ? Math.floor(Number(limit)) : 500));
    const entries = await adapter.getAll();
    const seen = new Set();
    const rules = [];
    entries
      .filter((entry) => entry?.decision === "accepted")
      .sort((left, right) => String(right.created_at).localeCompare(String(left.created_at)))
      .forEach((entry) => {
        const original = String(entry.original ?? "");
        const suggestion = String(entry.suggestion ?? "");
        const columnContext = String(entry.column_context ?? "");
        const language = String(entry.language ?? "auto");
        const domains = Array.isArray(entry.domains) ? entry.domains : [];
        const key = [original.toLocaleLowerCase(), suggestion.toLocaleLowerCase(), columnContext.toLocaleUpperCase(), language, [...domains].sort().join(",")].join("\u0000");
        if (seen.has(key) || rules.length >= boundedLimit) return;
        seen.add(key);
        rules.push({ original, suggestion, column_context: columnContext, language, domains });
      });
    return rules;
  }

  return { recordApprovedCorrection, getAcceptedRules };
}

export const correctionHistory = createCorrectionLibrary();
export const recordCorrectionDecision = (entry) => correctionHistory.recordApprovedCorrection(entry);
export const getAcceptedCorrectionRules = (options) => correctionHistory.getAcceptedRules(options);
