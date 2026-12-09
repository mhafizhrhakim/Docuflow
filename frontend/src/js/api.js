import { getAcceptedCorrectionRules } from "./correction-library.js";
import { buildDocumentWordFrequency } from "./document-word-frequency.js";
import { pdfUploadName } from "./document-input.js";

/** DocuFlow API client with automatic anonymous browser-session isolation. */
const configuredApiBaseUrl = import.meta.env?.VITE_API_BASE_URL?.trim();
const API_BASE_URL = configuredApiBaseUrl
  ? configuredApiBaseUrl.replace(/\/+$/, "")
  : "/api";

const browserRuntime = typeof window !== "undefined" && typeof document !== "undefined";
let csrfTokenMemory = "";
let sessionBootstrapPromise = null;
const correctionRequestCache = new WeakMap();
const documentFrequencyCache = new WeakMap();

async function readResponse(response) {
  try { return await response.json(); } catch { return {}; }
}

function getErrorMessage(payload, status) {
  const detail = payload?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg || "Request tidak valid").join("; ");
  return `API mengembalikan HTTP ${status}.`;
}

async function ensureAnonymousSession({ force = false } = {}) {
  if (!browserRuntime) return null;
  if (csrfTokenMemory && !force) return { csrf_token: csrfTokenMemory };
  if (sessionBootstrapPromise) return sessionBootstrapPromise;

  sessionBootstrapPromise = (async () => {
    const response = await fetch(`${API_BASE_URL}/session`, {
      headers: { Accept: "application/json" },
      credentials: "include",
      cache: "no-store",
    });
    const payload = await readResponse(response);
    if (!response.ok || payload.session_ready !== true || typeof payload.csrf_token !== "string") {
      throw new Error(getErrorMessage(payload, response.status));
    }
    csrfTokenMemory = payload.csrf_token;
    return payload;
  })();

  try { return await sessionBootstrapPromise; }
  finally { sessionBootstrapPromise = null; }
}

/** Fetch wrapper: every write receives CSRF and every browser request sends its cookie. */
export async function apiFetch(url, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  headers.set("Accept", headers.get("Accept") || "application/json");

  if (browserRuntime) {
    await ensureAnonymousSession();
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      headers.set("X-DocuFlow-CSRF", csrfTokenMemory);
    }
  }

  const requestOptions = {
    ...options,
    method,
    headers,
    credentials: "include",
  };
  let response = await fetch(url, requestOptions);
  if (browserRuntime && response.status === 401) {
    csrfTokenMemory = "";
    await ensureAnonymousSession({ force: true });
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      headers.set("X-DocuFlow-CSRF", csrfTokenMemory);
    }
    response = await fetch(url, requestOptions);
  }
  return response;
}

/** Check the backend; this also initializes an opaque session in this browser profile. */
export async function checkApiHealth() {
  const response = await apiFetch(`${API_BASE_URL}/health`);
  const payload = await readResponse(response);
  if (!response.ok) throw new Error(getErrorMessage(payload, response.status));
  return payload;
}

export async function endAnonymousSession() {
  if (!browserRuntime) return false;
  await ensureAnonymousSession();
  const response = await apiFetch(`${API_BASE_URL}/session/end`, { method: "POST" });
  const payload = await readResponse(response);
  if (!response.ok) throw new Error(getErrorMessage(payload, response.status));
  csrfTokenMemory = "";
  return true;
}

/** Ask the backend for non-destructive OCR correction suggestions. */
export async function suggestTableCorrections(
  table,
  { signal, language = "auto", domains = ["invoice", "procurement", "shipping"], documentPages = [] } = {},
) {
  const cellWordEvidence = Array.isArray(table?.cell_word_evidence)
    ? table.cell_word_evidence
    : Array.isArray(table?.cell_ocr_data) ? table.cell_ocr_data : [];
  if (!cellWordEvidence.length) {
    return { suggestions: [], suggestion_count: 0, cells_reviewed: 0, requires_approval: true, stored: false };
  }

  let documentTermFrequency = {};
  if (Array.isArray(documentPages)) {
    documentTermFrequency = documentFrequencyCache.get(documentPages);
    if (!documentTermFrequency) {
      documentTermFrequency = buildDocumentWordFrequency(documentPages);
      documentFrequencyCache.set(documentPages, documentTermFrequency);
    }
  }

  let acceptedCorrections = [];
  try { acceptedCorrections = await getAcceptedCorrectionRules({ limit: 500 }); }
  catch { acceptedCorrections = []; }

  const cacheKey = JSON.stringify({
    evidence: cellWordEvidence,
    acceptedCorrections,
    language,
    domains,
    documentTermFrequency,
    sourcePage: table?.source_page,
    tableIndex: table?.table_index,
  });
  const cacheable = Array.isArray(cellWordEvidence) && !signal?.aborted;
  const cached = cacheable ? correctionRequestCache.get(cellWordEvidence) : null;
  if (cached?.key === cacheKey) return cached.promise;

  const request = (async () => {
    const response = await apiFetch(`${API_BASE_URL}/documents/corrections/suggest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        headers: Array.isArray(table?.headers) ? table.headers : [],
        cell_word_evidence: cellWordEvidence,
        dictionary_language: language,
        dictionary_domains: domains,
        accepted_corrections: acceptedCorrections,
        document_term_frequency: documentTermFrequency,
        max_suggestions_per_cell: 3,
      }),
      signal,
    });
    const payload = await readResponse(response);
    if (!response.ok) throw new Error(getErrorMessage(payload, response.status));
    if (!Array.isArray(payload.suggestions)) throw new Error("Response koreksi OCR tidak memiliki daftar saran yang valid.");
    return payload;
  })();
  if (cacheable) {
    correctionRequestCache.set(cellWordEvidence, { key: cacheKey, promise: request });
    request.catch(() => {
      if (correctionRequestCache.get(cellWordEvidence)?.promise === request) correctionRequestCache.delete(cellWordEvidence);
    });
  }
  return request;
}

/** RFC 4122 v4 id; crypto.randomUUID is unavailable on plain-HTTP origins. */
function createJobId() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    try { return crypto.randomUUID(); } catch { /* insecure context: fall through */ }
  }
  const bytes = new Uint8Array(16);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(bytes);
  } else {
    for (let index = 0; index < bytes.length; index += 1) bytes[index] = Math.floor(Math.random() * 256);
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

const TERMINAL_STATUSES = new Set(["completed", "partial_failure", "failed"]);

/** How long the browser keeps waiting through a network outage before giving up. */
const OFFLINE_TOLERANCE_MS = 180000;
/** How long a finished job's result may take to become fetchable. */
const RESULT_READY_TIMEOUT_MS = 60000;

function connectionInfo() {
  if (typeof navigator === "undefined") return null;
  return navigator.connection || navigator.mozConnection || navigator.webkitConnection || null;
}

/**
 * Delay before the next progress poll, adapted to the network.
 *
 * Extraction runs on the server's CPU, so the network cannot make it faster.
 * It decides how quickly the browser sees progress and the finished result:
 * on a fast link (short round trips) progress is polled often so the page
 * feels live; on a slow or data-saving link polls are spaced out so they never
 * pile up behind each other. A job waiting in line is polled gently.
 */
export function nextPollDelay({ elapsedMs = 0, roundTripMs = null, phase = "", connection = null } = {}) {
  let delay = elapsedMs < 20000 ? 400 : 1000;
  if (Number.isFinite(roundTripMs) && roundTripMs >= 0) {
    // Never ask more often than every few round trips.
    delay = Math.max(delay, roundTripMs * 4);
    if (roundTripMs < 40) delay = Math.max(250, delay * 0.75); // LAN or this computer
  }
  const effectiveType = String(connection?.effectiveType || "");
  if (connection?.saveData || effectiveType === "slow-2g" || effectiveType === "2g") {
    delay = Math.max(delay, 3000);
  } else if (effectiveType === "3g") {
    delay = Math.max(delay, 1500);
  }
  if (phase === "queued") delay = Math.max(delay, 2000);
  return Math.round(Math.min(5000, delay));
}

function abortError() {
  try { return new DOMException("Pemrosesan dibatalkan.", "AbortError"); }
  catch { const error = new Error("Pemrosesan dibatalkan."); error.name = "AbortError"; return error; }
}

/**
 * Upload a PDF as a background job, poll its progress, then fetch the result.
 *
 * The upload request returns immediately (HTTP 202), so long scans never hold
 * one HTTP request open through company reverse proxies. Progress and results
 * are scoped to this browser profile's anonymous session.
 */
export async function inspectPdfDocument(file, { signal, ocr = true, onProgress, onPartial } = {}) {
  if (!file) throw new Error("Pilih PDF terlebih dahulu.");
  const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  if (!isPdf) throw new Error("File harus berformat PDF.");
  if (signal?.aborted) throw abortError();

  if (browserRuntime) await ensureAnonymousSession();
  const formData = new FormData();
  // A Word file or image converted to PDF keeps its own name in the UI
  // ("invoice.docx"); the extraction upload is named as the PDF it is.
  formData.append("file", file, pdfUploadName(file.name));

  const jobId = createJobId();
  const pollController = new AbortController();
  const stopPolling = () => pollController.abort();
  signal?.addEventListener("abort", stopPolling, { once: true });
  let latestProgress = null;
  const report = (value) => {
    latestProgress = value;
    if (typeof onProgress !== "function") return;
    try { onProgress(value); } catch { /* UI callbacks cannot change extraction. */ }
  };
  const sleep = (milliseconds) => new Promise((resolve) => {
    if (pollController.signal.aborted) return resolve();
    const finish = () => {
      clearTimeout(timer);
      pollController.signal.removeEventListener("abort", finish);
      resolve();
    };
    const timer = setTimeout(finish, milliseconds);
    pollController.signal.addEventListener("abort", finish, { once: true });
  });
  const progressUrl = `${API_BASE_URL}/documents/inspect/progress/${encodeURIComponent(jobId)}`;
  let partialRequested = false;
  /**
   * Digital pages finished while scan pages are still in OCR (v2.23). Fetched
   * once, in the background; a failure only means the full result arrives
   * without the early preview.
   */
  const deliverPartial = () => {
    if (partialRequested || typeof onPartial !== "function") return;
    partialRequested = true;
    apiFetch(`${API_BASE_URL}/documents/inspect/jobs/${encodeURIComponent(jobId)}/partial`, { signal: pollController.signal })
      .then(async (response) => {
        if (!response.ok) return;
        const payload = await readResponse(response);
        if (Array.isArray(payload?.pages)) onPartial(payload);
      })
      .catch(() => {});
  };

  /**
   * Poll until the job reaches a terminal status. The cadence follows the
   * measured round trip (see nextPollDelay); a network outage is waited out
   * for a few minutes with growing pauses instead of failing a long job.
   */
  const waitForTerminal = async () => {
    const started = Date.now();
    let lastContact = Date.now();
    let consecutiveErrors = 0;
    let roundTripMs = null;
    let phase = "";
    while (!pollController.signal.aborted) {
      const requestStarted = Date.now();
      try {
        const progressResponse = await apiFetch(progressUrl, { signal: pollController.signal });
        const measured = Date.now() - requestStarted;
        roundTripMs = roundTripMs === null ? measured : roundTripMs * 0.7 + measured * 0.3;
        if (progressResponse.ok) {
          consecutiveErrors = 0;
          lastContact = Date.now();
          const progress = await readResponse(progressResponse);
          phase = String(progress?.phase || "");
          report(progress);
          if (progress?.partial_ready && !TERMINAL_STATUSES.has(progress.status)) deliverPartial();
          if (TERMINAL_STATUSES.has(progress.status)) return progress;
        } else if (progressResponse.status === 404) {
          throw new Error("Job ekstraksi tidak ditemukan di server (sesi kedaluwarsa atau server restart).");
        } else {
          consecutiveErrors += 1;
          if (Date.now() - lastContact > OFFLINE_TOLERANCE_MS) {
            throw new Error(`Server tidak merespons progress (HTTP ${progressResponse.status}).`);
          }
        }
      } catch (error) {
        if (error?.name === "AbortError") break;
        if (error instanceof Error && error.message.startsWith("Job ekstraksi")) throw error;
        if (error instanceof Error && error.message.startsWith("Server tidak merespons")) throw error;
        consecutiveErrors += 1;
        if (Date.now() - lastContact > OFFLINE_TOLERANCE_MS) {
          throw new Error("Koneksi ke server terputus saat menunggu hasil ekstraksi.");
        }
      }
      const delay = consecutiveErrors > 0
        ? Math.min(5000, 500 * 2 ** Math.min(4, consecutiveErrors - 1))
        : nextPollDelay({ elapsedMs: Date.now() - started, roundTripMs, phase, connection: connectionInfo() });
      await sleep(delay);
    }
    throw abortError();
  };

  const fetchResult = async () => {
    const deadline = Date.now() + RESULT_READY_TIMEOUT_MS;
    for (;;) {
      const response = await apiFetch(
        `${API_BASE_URL}/documents/inspect/jobs/${encodeURIComponent(jobId)}/result`,
        { signal: pollController.signal },
      );
      const payload = await readResponse(response);
      if (response.ok) {
        if (!Array.isArray(payload.pages)) throw new Error("Response API tidak memiliki daftar halaman yang valid.");
        // The browser now holds the result: the server copy is removed at once
        // instead of waiting for its expiry (best effort).
        void apiFetch(`${API_BASE_URL}/documents/inspect/jobs/${encodeURIComponent(jobId)}/result`, { method: "DELETE" })
          .catch(() => {});
        return payload;
      }
      if (response.status !== 409) throw new Error(getErrorMessage(payload, response.status));
      if (Date.now() > deadline) break;
      await sleep(500);
      if (pollController.signal.aborted) throw abortError();
    }
    throw new Error("Hasil ekstraksi belum tersedia. Coba lagi beberapa saat.");
  };

  try {
    const startResponse = await apiFetch(`${progressUrl}/start`, { method: "POST", signal });
    const startPayload = await readResponse(startResponse);
    if (!startResponse.ok) throw new Error(getErrorMessage(startPayload, startResponse.status));
    report(startPayload);

    const query = new URLSearchParams({ ocr: ocr ? "true" : "false", progress_id: jobId, async_job: "true" });
    const response = await apiFetch(`${API_BASE_URL}/documents/inspect?${query}`, {
      method: "POST",
      body: formData,
      signal,
    });
    const payload = await readResponse(response);
    if (!response.ok) throw new Error(getErrorMessage(payload, response.status));
    // Older backends answer synchronously with the full result.
    if (Array.isArray(payload.pages)) return payload;

    if (payload.status !== "completed") await waitForTerminal();
    return await fetchResult();
  } catch (error) {
    report({ ...(latestProgress ?? {}), phase: "failed", status: "failed" });
    throw error;
  } finally {
    signal?.removeEventListener("abort", stopPolling);
    pollController.abort();
  }
}

const LAYOUT_EXPORT_FIELDS = [
  "headers", "header_rows", "header_cells", "rows", "cell_source_bboxes", "header_source_bboxes",
  "row_source_bboxes", "source_bbox", "table_index", "source_page", "column_count", "layout_type", "table_role",
  "column_source_bounds",
];

/** Keep only what the layout export needs; word evidence and review data stay in the browser. */
export function compactTablesForLayoutExport(tables) {
  return (Array.isArray(tables) ? tables : []).map((table) => {
    const compact = {};
    for (const field of LAYOUT_EXPORT_FIELDS) {
      if (table?.[field] !== undefined) compact[field] = table[field];
    }
    // OCR tables have no per-cell boxes; send only word positions (no text) so
    // the server can rebuild column edges for the layout sheet.
    const hasCellBoxes = Array.isArray(table?.cell_source_bboxes)
      && table.cell_source_bboxes.some((row) => Array.isArray(row) && row.some(Boolean));
    const evidence = Array.isArray(table?.cell_word_evidence) ? table.cell_word_evidence : null;
    if (!hasCellBoxes && evidence) {
      compact.cell_word_evidence = evidence.map((row) => (Array.isArray(row) ? row : []).map((cell) => ({
        words: (Array.isArray(cell?.words) ? cell.words : [])
          .filter((word) => Array.isArray(word?.source_bbox))
          .map((word) => ({ source_bbox: word.source_bbox })),
      })));
    }
    return compact;
  });
}

/**
 * Ask the backend for an .xlsx that mirrors the source layout ("Tampilan" sheets)
 * plus filter/SUM-ready "Data" sheets. Tables are sent as currently held by the
 * page, so approved OCR corrections are included. Resolves to a Blob.
 */
export async function exportLayoutWorkbook({ sourceName, pages, filename } = {}) {
  const response = await apiFetch(`${API_BASE_URL}/documents/export/xlsx`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      source_name: sourceName || "dokumen",
      filename,
      pages: (Array.isArray(pages) ? pages : []).map((page) => ({
        page_number: page?.page_number,
        tables: compactTablesForLayoutExport(page?.tables),
        document_info_boxes: (Array.isArray(page?.document_info_boxes) ? page.document_info_boxes : [])
          .map((box) => ({ kind: "ruled_info_box", source_bbox: box.source_bbox, rows: box.rows, cells: box.cells })),
      })),
    }),
  });
  if (!response.ok) throw new Error(getErrorMessage(await readResponse(response), response.status));
  return response.blob();
}

/**
 * Ask the backend for the "export everything" workbook: one sheet per page
 * (Single PDF) or per document (Multi-document), plus a contents sheet. The
 * book is built in the browser from the tables as currently held, so manual
 * renames and approved corrections are included. Resolves to a Blob.
 */
export async function exportBookWorkbook({ book, filename, sourceName } = {}) {
  const response = await apiFetch(`${API_BASE_URL}/documents/export/workbook`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      filename,
      source_name: sourceName || "dokumen",
      mode: book?.mode,
      sheets: book?.sheets ?? [],
      contents: book?.contents ?? [],
    }),
  });
  if (!response.ok) throw new Error(getErrorMessage(await readResponse(response), response.status));
  return response.blob();
}

/**
 * Remove what the server still caches for one PDF in this browser session
 * (extraction result and page OCR words). Called when a history entry is
 * deleted, so "hapus" means gone on the server too.
 */
/**
 * Convert a Word (.docx) or image (PNG/JPG) file to PDF on the server (v2.20).
 * Resolves to the PDF Blob; throws with the server's message on failure.
 */
export async function convertDocumentToPdf(file, { signal } = {}) {
  if (!file) throw new Error("Pilih file terlebih dahulu.");
  if (signal?.aborted) throw abortError();
  if (browserRuntime) await ensureAnonymousSession();
  const formData = new FormData();
  formData.append("file", file, file.name);
  const response = await apiFetch(`${API_BASE_URL}/documents/convert`, {
    method: "POST",
    body: formData,
    signal,
  });
  if (!response.ok) {
    throw new Error(getErrorMessage(await readResponse(response), response.status));
  }
  return response.blob();
}

export async function deleteDocumentCache(documentSha256, pageCount = 0) {
  if (!/^[0-9a-f]{64}$/.test(String(documentSha256 ?? ""))) return null;
  const query = new URLSearchParams({ pages: String(Math.max(0, Number(pageCount) || 0)) });
  const response = await apiFetch(`${API_BASE_URL}/documents/cache/${documentSha256}?${query}`, { method: "DELETE" });
  if (!response.ok) throw new Error(getErrorMessage(await readResponse(response), response.status));
  return readResponse(response);
}
