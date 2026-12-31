/**
 * v2.40 "✂ Snip" tab.
 *
 * Text snip: the user names columns (Nomor dokumen, Tanggal, Total, ...) and
 * fills one row per document by drawing a box around the value on the PDF.
 * After a cell is filled the next cell to the right becomes active; after the
 * last column, the next document that is ready opens.
 *
 * Table snip: a box with column lines, as in "Pilih area tabel", whose table
 * is kept in a list instead of being added to an extraction result.
 *
 * Documents are processed one by one in the background with the normal
 * extraction (so scans get OCR words), saved to Riwayat, and the session
 * itself is kept in this browser for 24 hours.
 */

import {
  buildAreaTable,
  convertDocumentToPdf,
  exportSnipWorkbook,
  inspectPdfDocument,
} from "./api.js";
import {
  ACCEPT_ATTRIBUTE,
  SUPPORTED_FORMATS_TEXT,
  describeSourceKind,
  ensurePdfFile,
  isSupportedDocument,
  needsConversion,
} from "./document-input.js";
import { renderDetectedTables } from "./extraction-table.js";
import { getHistoryStore, historyIdFor } from "./history-store.js";
import { createPdfViewer } from "./pdf-viewer.js";
import { createSnipSession } from "./snip-session.js";
import { LOW_CONFIDENCE, describeReading, readValue, textInBox } from "./snip-values.js";
import { dismissTableToast, showTableToast } from "./table-edit-menu.js";
import { registerPane } from "./workspace-keys.js";
import { createHitungPanel } from "./hitung-panel.js";
import { tableSource } from "./hitung-sources.js";

const STORAGE_KEY = "docuflow-snip-session";
const SESSION_TTL_MS = 24 * 60 * 60 * 1000;
const SAVE_DELAY_MS = 400;
const PREVIEW_DELAY_MS = 200;
const KIND_LABELS = { text: "Teks", date: "Tanggal", number: "Angka" };
const STATUS_LABELS = {
  queued: "Antre",
  converting: "Diubah ke PDF",
  processing: "Diproses",
  ready: "Siap",
  failed: "Gagal",
  expired: "Kedaluwarsa",
};

function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = text;
  return node;
}

function button(label, className = "button button-small", title = "") {
  const node = element("button", className, label);
  node.type = "button";
  if (title) node.title = title;
  return node;
}

function loadSaved() {
  try {
    const raw = globalThis.localStorage?.getItem(STORAGE_KEY);
    if (!raw) return null;
    const saved = JSON.parse(raw);
    if (!saved || Number(saved.savedAt) + SESSION_TTL_MS < Date.now()) {
      globalThis.localStorage?.removeItem(STORAGE_KEY);
      return null;
    }
    return saved.session ?? null;
  } catch {
    return null;
  }
}

function wordsInside(words, bbox, margin = 2) {
  const [x0, y0, x1, y1] = bbox;
  return (words ?? []).filter((word) => {
    const values = Array.isArray(word) ? word.slice(1, 5).map(Number) : [word?.x0, word?.y0, word?.x1, word?.y1].map(Number);
    if (!values.every(Number.isFinite)) return false;
    const cx = (values[0] + values[2]) / 2;
    const cy = (values[1] + values[3]) / 2;
    return cx >= x0 - margin && cx <= x1 + margin && cy >= y0 - margin && cy <= y1 + margin;
  });
}

function tsv(rows) {
  return rows
    .map((row) => row.map((value) => String(value ?? "").replace(/[\t\r\n]+/g, " ")).join("\t"))
    .join("\n");
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function today() {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

export function createSnipWorkflow({ root, getSingleDocument = () => null }) {
  const $ = (id) => root.querySelector(`#${id}`);
  const modeTextButton = $("snip-mode-text");
  const modeTableButton = $("snip-mode-table");
  const docPrev = $("snip-doc-prev");
  const docNext = $("snip-doc-next");
  const docName = $("snip-doc-name");
  const docCount = $("snip-doc-count");
  const addButton = $("snip-add-button");
  const fromSingleButton = $("snip-from-single-button");
  const fileInput = $("snip-file-input");
  const newButton = $("snip-new-button");
  const copyButton = $("snip-copy-button");
  const exportButton = $("snip-export-button");
  const statusLine = $("snip-status");
  const pageTag = $("snip-page-tag");
  const pageSubtitle = $("snip-page-subtitle");
  const pageLabel = $("snip-page-label");
  const zoomLabel = $("snip-zoom-label");
  const viewerEmpty = $("snip-viewer-empty");
  const viewerStatus = $("snip-viewer-status");
  const canvas = $("snip-pdf-canvas");
  const textPanel = $("snip-text-panel");
  const tablePanel = $("snip-table-panel");

  const store = getHistoryStore();
  let session = createSnipSession(loadSaved());
  const runtime = new Map();
  const wordCache = new Map();
  const expanded = new Set();
  let visible = false;
  let shownKey = null;
  let loadedKey = null;
  let queueRunning = false;
  let saveTimer = null;
  let statusTimer = null;
  let tableDraft = null;
  let previewTimer = null;
  let previewRequest = null;
  let editing = null;
  let hintNode = null;
  let restored = false;
  let lastWhere = "";
  const emptyTitle = viewerEmpty.querySelector("strong").textContent;
  const emptyText = viewerEmpty.querySelector("p").textContent;

  fileInput.accept = ACCEPT_ATTRIBUTE;
  const viewer = createPdfViewer({
    canvas,
    container: $("snip-viewer-container"),
    pageLabel: null,
    prevButton: $("snip-pdf-prev"),
    nextButton: $("snip-pdf-next"),
    firstButton: $("snip-pdf-first"),
    lastButton: $("snip-pdf-last"),
    zoomInButton: $("snip-zoom-in"),
    zoomOutButton: $("snip-zoom-out"),
    fitButton: $("snip-zoom-fit"),
    onStatus: (message) => { if (viewerStatus) viewerStatus.textContent = message ?? ""; },
    onPageChange: ({ page, totalPages }) => {
      if (pageLabel) pageLabel.textContent = page ? `Halaman ${page} / ${totalPages}` : "Halaman 1 / 1";
      const entry = session.doc(shownKey);
      if (entry && page) pageSubtitle.textContent = `${entry.name} · halaman ${page} dari ${totalPages}`;
      updatePageTag();
      const where = `${shownKey}:${page}`;
      if (where === lastWhere) return;
      lastWhere = where;
      // A box drawn on another page is dropped; the mode stays on.
      if (tableDraft && (tableDraft.pageNumber !== page || tableDraft.docKey !== shownKey)) cancelTableDraft();
      viewer.clearAreaBox?.();
      refreshMarks();
    },
    onZoomChange: (zoom) => { if (zoomLabel) zoomLabel.textContent = `${zoom}%`; },
  });

  // The keyboard keys of the other tabs (pages, zoom, Space to pan) work here too.
  registerPane({
    elements: () => [root.querySelector(".snip-preview-card"), root.querySelector(".snip-result-card")],
    viewer,
  });

  // ---- 🧮 Hitung (v2.41) ----------------------------------------------------
  // Labels on Text snip columns and cells (one row per document) and on
  // Table snips; the session keeps the labels and checks.
  const hitungButton = $("snip-hitung-button");
  const hitungHost = $("snip-hitung-host");
  let hitungMarks = [];
  const textSource = {
    refAt(target) {
      const head = target?.closest?.("th[data-field]");
      if (head && textPanel.contains(head)) return { kind: "column", source: "snip", field: head.dataset.field };
      const cell = target?.closest?.("td.snip-cell");
      if (cell && textPanel.contains(cell)) return { kind: "cell", source: "snip", field: cell.dataset.field, doc: cell.dataset.doc };
      return null;
    },
    /** v2.45.1: the column or document is no longer in the session. */
    isGone(ref) {
      return [ref.field, ref.fieldEnd].some((id) => id !== undefined && !session.field(id))
        || [ref.doc, ref.docEnd].some((key) => key !== undefined && !session.doc(key));
    },
    readCell(ref) {
      const entry = session.doc(ref.doc);
      if (!entry || !session.field(ref.field)) return null;
      const value = session.cell(ref.doc, ref.field);
      return {
        key: `${ref.doc}:${ref.field}`,
        text: value?.skipped ? "" : value?.text ?? "",
        skipped: Boolean(value?.skipped),
        rowLabel: entry.name,
        location: value?.page && Array.isArray(value?.bbox) ? { docKey: ref.doc, pageNumber: value.page, bbox: value.bbox } : null,
        cellRef: { kind: "cell", source: "snip", field: ref.field, doc: ref.doc },
        ref: { kind: "cell", source: "snip", field: ref.field, doc: ref.doc },
      };
    },
    writeCell(ref, { from, to }) {
      if (String(session.cell(ref.doc, ref.field)?.text ?? "").trim() !== from) return false;
      session.editCell(ref.doc, ref.field, to);
      persist();
      renderText();
      return true;
    },
    readColumn(ref) {
      if (!session.field(ref.field)) return null;
      return { items: session.state.docs.map((entry) => this.readCell({ field: ref.field, doc: entry.key })) };
    },
    /** v2.42: a block of cells, documents below and columns next to each other. */
    rangeBetween(a, b) {
      const between = (list, from, to) => {
        const ends = [list.indexOf(from), list.indexOf(to)].sort((x, y) => x - y);
        return ends[0] < 0 ? null : ends.map((index) => list[index]);
      };
      const docs = between(session.state.docs.map((entry) => entry.key), a.doc, b.doc);
      const fields = between(session.state.fields.map((field) => field.id), a.field, b.field);
      return docs && fields ? [{ kind: "range", source: "snip", doc: docs[0], docEnd: docs[1], field: fields[0], fieldEnd: fields[1] }] : null;
    },
    rangeCells(ref) {
      const slice = (list, from, to) => {
        const ends = [list.indexOf(from), list.indexOf(to)];
        return ends.some((index) => index < 0) ? [] : list.slice(Math.min(...ends), Math.max(...ends) + 1);
      };
      const fields = slice(session.state.fields.map((field) => field.id), ref.field, ref.fieldEnd);
      return slice(session.state.docs.map((entry) => entry.key), ref.doc, ref.docEnd)
        .flatMap((doc) => fields.map((field) => ({ kind: "cell", source: "snip", field, doc })));
    },
    readRange(ref) {
      const cells = this.rangeCells(ref);
      return cells.length ? { items: cells.map((cell) => this.readCell(cell)).filter(Boolean) } : null;
    },
    describeRange([ref]) {
      const names = [ref.field, ref.fieldEnd].map((id) => session.field(id)?.name ?? "?");
      const docs = [ref.doc, ref.docEnd].map((key) => session.doc(key)?.name ?? "?");
      return `Kolom ${ref.field === ref.fieldEnd ? names[0] : names.join("–")} · ${ref.doc === ref.docEnd ? docs[0] : docs.join(" sampai ")}`;
    },
    describe(ref) {
      const field = session.field(ref.field);
      if (ref.kind === "column") return `Kolom ${field?.name ?? "?"} · Text snip`;
      const entry = session.doc(ref.doc);
      const text = session.cell(ref.doc, ref.field)?.text || "(kosong)";
      return `${field?.name ?? "?"} ${entry?.name ?? ""}: ${text}`;
    },
    kindOf: (ref) => session.field(ref.field)?.kind ?? null,
    cellsFor(ref) {
      if (ref.kind === "range") return this.rangeCells(ref).flatMap((cell) => this.cellsFor(cell));
      const field = CSS.escape(ref.field);
      if (ref.kind === "column") return [...textPanel.querySelectorAll(`td.snip-cell[data-field="${field}"]`)];
      return [...textPanel.querySelectorAll(`td.snip-cell[data-field="${field}"][data-doc="${CSS.escape(ref.doc)}"]`)];
    },
    headerFor: (ref) => textPanel.querySelector(`th[data-field="${CSS.escape(ref.field)}"]`),
    rowFor: (ref) => textPanel.querySelector(`tbody tr[data-doc="${CSS.escape(ref.doc)}"]`),
  };
  const snipTables = tableSource({
    find(key) {
      const snip = session.state.tableSnips.find((item) => item.table?.hitung_key === key);
      return snip ? { table: snip.table, pageNumber: snip.pageNumber, where: `Table snip ${snip.number}`, docKey: snip.docKey } : null;
    },
    scopes: () => [tablePanel],
    onEdited: () => { persist(); renderTables(); },
    location: (pageNumber, bbox, found) => ({ docKey: found.docKey, pageNumber, bbox }),
  });
  const pick = (ref) => (ref?.source === "snip" ? textSource : snipTables);
  const hitung = createHitungPanel({
    scopes: () => [textPanel, tablePanel],
    refAt: (target) => textSource.refAt(target) ?? snipTables.refAt(target),
    // The column name in a Text snip header is a button (rename); with Hitung on it gives a label.
    passThrough: (target) => Boolean(target?.closest?.("input, select, a, summary, .snip-field-remove, .snip-doc-remove, .snip-add-column, .snip-doc-name, .table-maximize-button, .extracted-table-title button")),
    readCell: (ref) => pick(ref).readCell(ref),
    isGone: (ref) => pick(ref).isGone(ref),
    writeCell: (ref, change) => pick(ref).writeCell(ref, change),
    readColumn: (ref) => pick(ref).readColumn(ref),
    describe: (ref) => pick(ref).describe(ref),
    kindOf: (ref) => pick(ref).kindOf(ref),
    cellsFor: (ref) => pick(ref).cellsFor(ref),
    rangeBetween: (a, b) => (a?.source === b?.source ? pick(a).rangeBetween(a, b) : null),
    readRange: (ref) => pick(ref).readRange(ref),
    tidyRanges: (refs) => (refs.every((ref) => ref?.source === "table") ? snipTables.tidyRanges(refs) : refs),
    describeRange: (refs) => (refs.every((ref) => ref?.source === "table") ? snipTables.describeRange(refs)
      : refs.map((ref) => pick(ref).describeRange([ref])).join(" + ")),
    headerFor: (ref) => pick(ref).headerFor(ref),
    rowFor: (ref) => pick(ref).rowFor(ref),
    // v2.42: a column label can join the same column of several Table snips.
    describeColumns: (refs) => (refs.every((ref) => ref?.source === "table") ? snipTables.describeColumns(refs) : textSource.describe(refs[0])),
    orderOf: (ref) => pick(ref).orderOf?.(ref) ?? [0, 0],
    headerOf: (ref) => pick(ref).headerOf?.(ref) ?? "",
    pageOf: (ref) => pick(ref).pageOf?.(ref) ?? null,
    setMarks(marks) {
      hitungMarks = marks;
      refreshMarks();
    },
    locate: (location) => { if (location?.docKey) void locate(location.docKey, location.pageNumber, location.bbox); },
    load: () => session.state.hitung,
    save(state) {
      session.state.hitung = state;
      persist();
    },
  });
  function refreshHitungButton() {
    const on = hitung.isActive();
    hitungButton.classList.toggle("is-on", on);
    hitungButton.setAttribute("aria-pressed", String(on));
    hitungButton.replaceChildren("🧮 Hitung");
    if (hitung.count()) {
      const chip = document.createElement("span");
      chip.className = "hitung-count";
      chip.textContent = String(hitung.count());
      hitungButton.append(chip);
    }
    refreshMarks();
  }
  hitung.onChange(refreshHitungButton);
  hitungButton.addEventListener("click", () => hitung.toggle(hitungHost));
  refreshHitungButton();

  // ---- persistence ---------------------------------------------------------

  function persist() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try {
        globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify({ savedAt: Date.now(), session: session.toJSON() }));
      } catch (error) {
        console.warn("Sesi Snip tidak dapat disimpan di browser:", error);
      }
    }, SAVE_DELAY_MS);
  }

  function say(message, { sticky = false } = {}) {
    clearTimeout(statusTimer);
    statusLine.textContent = message;
    statusLine.title = message;
    if (!sticky && message) statusTimer = setTimeout(() => { statusLine.textContent = ""; statusLine.title = ""; }, 6000);
  }

  async function restore() {
    if (restored) return;
    restored = true;
    for (const entry of session.state.docs) {
      if (!entry.historyId) continue;
      try {
        const stored = await store.open(entry.historyId);
        if (stored?.pdf && stored?.result) {
          const pdf = new File([stored.pdf], stored.meta?.name || entry.name, { type: "application/pdf" });
          runtime.set(entry.key, { file: null, pdf, result: stored.result });
          session.updateDoc(entry.key, { status: "ready", error: "" });
        } else {
          session.updateDoc(entry.key, { status: "expired", error: "Dokumen sudah lewat 24 jam di Riwayat. Isi yang sudah di-snip tetap ada; tambahkan dokumennya lagi untuk melihat asalnya." });
        }
      } catch {
        session.updateDoc(entry.key, { status: "expired", error: "Dokumen tidak dapat dibuka dari Riwayat." });
      }
    }
    const first = session.state.active?.docKey ?? session.state.docs[0]?.key ?? null;
    if (first) await showDoc(first);
    render();
  }

  // ---- documents -----------------------------------------------------------

  const isReady = (entry) => entry?.status === "ready";

  async function addFiles(fileList) {
    const incoming = [...(fileList ?? [])];
    const files = incoming.filter(isSupportedDocument);
    if (!files.length) {
      say(incoming.length ? `Format belum didukung. Pilih ${SUPPORTED_FORMATS_TEXT}.` : "Tidak ada file yang dipilih.");
      return;
    }
    let firstKey = null;
    files.forEach((file) => {
      const key = session.addDoc({ name: file.name, status: "queued" });
      runtime.set(key, { file, pdf: needsConversion(file) ? null : file, result: null });
      firstKey ??= key;
    });
    say(`${files.length} dokumen ditambahkan. Diproses satu per satu; yang sudah Siap bisa langsung di-snip.`);
    if (!shownKey || !session.doc(shownKey)) await showDoc(firstKey);
    render();
    persist();
    void processQueue();
  }

  /** Add the document that is open in Single PDF, with its result: no OCR again. */
  async function addFromSingle({ page = 1 } = {}) {
    const current = getSingleDocument?.();
    if (!current?.file || !current?.result) {
      say("Belum ada dokumen yang selesai diekstrak di Single PDF.");
      return false;
    }
    const name = current.name ?? current.file.name;
    const historyId = current.historyId ?? historyIdFor(current.file, current.result);
    const existing = session.state.docs.find((entry) => entry.historyId === historyId && runtime.get(entry.key)?.result);
    if (existing) {
      await showDoc(existing.key, { page });
      render();
      say(`${existing.name} sudah ada di sesi ini.`);
      return true;
    }
    if (current.ocrSkipped) {
      // "Digital / Scan" with digital pages only: scans were not read, so the
      // document is processed again here, with OCR.
      const key = session.addDoc({ name, status: "queued" });
      runtime.set(key, { file: current.file, pdf: current.file, result: null });
      await showDoc(key, { page });
      render();
      say(`${name} diproses ulang dengan OCR supaya halaman scan juga bisa di-snip.`);
      void processQueue();
      return true;
    }
    const key = session.addDoc({ name, status: "ready", historyId });
    runtime.set(key, { file: current.file, pdf: current.file, result: current.result });
    session.setActive(key, session.state.fields[0].id);
    await showDoc(key, { page });
    render();
    persist();
    say(`${name} dipakai dari Single PDF.`);
    return true;
  }

  function percentOf(progress) {
    const direct = Number(progress?.progress_percent);
    if (Number.isFinite(direct) && direct > 0) return Math.max(0, Math.min(99, Math.round(direct)));
    const done = Number(progress?.completed_pages);
    const total = Number(progress?.total_pages);
    return Number.isFinite(done) && Number.isFinite(total) && total > 0 ? Math.round((done / total) * 100) : null;
  }

  async function processQueue() {
    if (queueRunning) return;
    queueRunning = true;
    try {
      for (;;) {
        const entry = session.state.docs.find((item) => item.status === "queued");
        if (!entry) break;
        await processDoc(entry.key);
      }
    } finally {
      queueRunning = false;
    }
  }

  async function processDoc(key) {
    const entry = session.doc(key);
    const data = runtime.get(key);
    if (!entry || !data?.file) return;
    const controller = new AbortController();
    data.abort = controller;
    try {
      if (!data.pdf) {
        session.updateDoc(key, { status: "converting" });
        renderText();
        data.pdf = await ensurePdfFile(data.file, { convert: convertDocumentToPdf, signal: controller.signal });
        if (shownKey === key) await showDoc(key);
      }
      session.updateDoc(key, { status: "processing", progress: null });
      renderText();
      const result = await inspectPdfDocument(data.pdf, {
        ocr: true,
        signal: controller.signal,
        onProgress: (progress) => {
          const current = session.doc(key);
          if (!current) return;
          const percent = percentOf(progress);
          const ocr = Number(progress?.ocr_pages_total) > 0;
          if (percent !== current.progress || ocr !== current.ocr) {
            current.progress = percent;
            current.ocr = ocr;
            renderDocStatus(key);
          }
        },
      });
      if (!session.doc(key)) return;
      data.result = result;
      let historyId = null;
      try {
        historyId = await store.saveExtraction({ file: data.pdf, result, source: "snip" });
      } catch (error) {
        console.warn("Dokumen Snip tidak tersimpan ke Riwayat:", error);
      }
      session.updateDoc(key, { status: "ready", historyId, progress: null, error: "" });
      if (shownKey === key) updatePageTag();
      persist();
    } catch (error) {
      if (error?.name === "AbortError" || !session.doc(key)) return;
      const label = needsConversion(data.file) ? describeSourceKind(data.file) : "PDF";
      session.updateDoc(key, { status: "failed", error: `${label} gagal diproses: ${error?.message ?? "kesalahan tidak diketahui"}` });
    } finally {
      data.abort = null;
      render();
    }
  }

  async function showDoc(key, { page = null } = {}) {
    const entry = session.doc(key);
    if (!entry) {
      shownKey = null;
      loadedKey = null;
      lastWhere = "";
      await viewer.clear();
      viewerEmpty.hidden = false;
      canvas.hidden = true;
      viewerEmpty.querySelector("strong").textContent = emptyTitle;
      viewerEmpty.querySelector("p").textContent = emptyText;
      pageTag.hidden = true;
      pageLabel.textContent = "Halaman 1 / 1";
      pageSubtitle.textContent = "Tambahkan dokumen untuk mulai";
      renderDocNav();
      return;
    }
    shownKey = key;
    renderDocNav();
    markCurrentRow();
    const data = runtime.get(key);
    if (!data?.pdf) {
      loadedKey = null;
      await viewer.clear();
      viewerEmpty.hidden = false;
      canvas.hidden = true;
      viewerEmpty.querySelector("strong").textContent = entry.name;
      viewerEmpty.querySelector("p").textContent = entry.status === "expired"
        ? entry.error
        : "Dokumen masih diubah ke PDF. Pratinjau muncul sebentar lagi.";
      pageSubtitle.textContent = entry.name;
      pageTag.hidden = true;
      return;
    }
    if (loadedKey !== key) {
      try {
        await viewer.loadFile(data.pdf);
        loadedKey = key;
      } catch (error) {
        say(`${entry.name} tidak dapat ditampilkan: ${error?.message ?? "kesalahan"}`);
        return;
      }
    }
    viewerEmpty.hidden = true;
    canvas.hidden = false;
    if (page && Number(page) !== viewer.getCurrentPage()) await viewer.goToPage(Number(page));
    updatePageTag();
    armArea();
    refreshMarks();
  }

  function updatePageTag() {
    const data = runtime.get(shownKey);
    const page = data?.result?.pages?.find((item) => Number(item.page_number) === viewer.getCurrentPage());
    if (!page) {
      pageTag.hidden = true;
      return;
    }
    const scan = Boolean(page.ocr_applied) || ["scan_candidate", "scan_with_text_layer"].includes(page.source_candidate);
    pageTag.hidden = false;
    pageTag.textContent = scan ? "Scan" : "Digital";
    pageTag.className = `pane-tag ${scan ? "pane-tag-scan" : "pane-tag-digital"}`;
  }

  async function pageWords(key, pageNumber) {
    const cacheKey = `${key}:${pageNumber}`;
    if (wordCache.has(cacheKey)) return wordCache.get(cacheKey);
    const page = runtime.get(key)?.result?.pages?.find((item) => Number(item.page_number) === Number(pageNumber));
    let words = [];
    if (Array.isArray(page?.ocr_words) && page.ocr_words.length) words = page.ocr_words;
    else if (page?.ocr_applied) words = [];
    else if (loadedKey === key) words = await viewer.getPageTextWords(pageNumber);
    wordCache.set(cacheKey, words);
    return words;
  }

  function removeDoc(key) {
    const entry = session.doc(key);
    if (!entry) return;
    const filled = session.state.fields.some((field) => session.cell(key, field.id));
    if (filled && !globalThis.confirm?.(`Hapus ${entry.name} dari sesi Snip? Isi yang sudah di-snip dari dokumen ini ikut terhapus.`)) return;
    runtime.get(key)?.abort?.abort();
    runtime.delete(key);
    [...wordCache.keys()].filter((cacheKey) => cacheKey.startsWith(`${key}:`)).forEach((cacheKey) => wordCache.delete(cacheKey));
    session.removeDoc(key);
    const next = session.state.active?.docKey ?? session.state.docs[0]?.key ?? null;
    void showDoc(next);
    render();
    persist();
    void processQueue();
  }

  // ---- area modes ----------------------------------------------------------

  function armArea() {
    viewer.stopAreaSelection();
    if (!visible || !viewer.isReady()) return;
    if (session.state.mode === "text") {
      viewer.startAreaSelection({ onChange: onTextBox, guides: false, hint: "Tarik kotak di sekitar teks", anyPage: true });
    } else {
      viewer.startAreaSelection({ onChange: onTableBox, guides: true, hint: "Tarik kotak di sekitar tabel", anyPage: true });
    }
  }

  async function onTextBox(selection) {
    if (selection.reason !== "box" || !selection.bbox) return;
    const key = shownKey;
    const entry = session.doc(key);
    if (!isReady(entry)) {
      say(entry?.status === "failed" ? "Dokumen ini gagal diproses." : "Dokumen ini masih diproses. Snip bisa dimulai setelah statusnya Siap.");
      viewer.clearAreaBox();
      return;
    }
    const words = await pageWords(key, selection.pageNumber);
    const found = textInBox(words, selection.bbox);
    viewer.clearAreaBox();
    if (!found.text) {
      say("Tidak ada teks di dalam kotak. Coba tarik kotak yang menutupi teksnya.");
      return;
    }
    const active = session.state.active;
    const fieldId = active?.fieldId && session.field(active.fieldId) ? active.fieldId : session.state.fields[0].id;
    session.snipCell(key, fieldId, {
      text: found.text,
      page: selection.pageNumber,
      bbox: found.bbox ?? selection.bbox,
      confidence: found.confidence,
    });
    const next = session.nextCell({ docKey: key, fieldId }, isReady);
    if (next) {
      session.setActive(next.docKey, next.fieldId);
      if (next.docKey !== key) {
        const nextEntry = session.doc(next.docKey);
        say(`Baris ${entry.name} selesai. Lanjut ke ${nextEntry?.name ?? "dokumen berikutnya"}.`);
        setTimeout(() => { void showDoc(next.docKey, { page: 1 }); }, 450);
      }
    } else if (session.state.fields.findIndex((field) => field.id === fieldId) === session.state.fields.length - 1) {
      const waiting = session.state.docs.some((item) => ["queued", "converting", "processing"].includes(item.status));
      say(waiting ? "Baris terakhir yang siap sudah terisi. Dokumen berikutnya masih diproses." : "Semua baris sudah sampai kolom terakhir.");
    }
    persist();
  }

  // ---- Table snip ----------------------------------------------------------

  function onTableBox(selection) {
    if (!selection.bbox) return;
    const entry = session.doc(shownKey);
    if (!isReady(entry)) {
      say(entry?.status === "failed" ? "Dokumen ini gagal diproses." : "Dokumen ini masih diproses. Snip bisa dimulai setelah statusnya Siap.");
      viewer.clearAreaBox();
      return;
    }
    tableDraft = {
      docKey: shownKey,
      pageNumber: selection.pageNumber,
      selection,
      columnsTouched: tableDraft?.docKey === shownKey && tableDraft?.pageNumber === selection.pageNumber
        ? tableDraft.columnsTouched || selection.reason === "columns"
        : selection.reason === "columns",
      table: tableDraft?.table ?? null,
      loading: true,
      error: "",
      firstRowHeader: tableDraft?.firstRowHeader ?? false,
    };
    renderTables();
    clearTimeout(previewTimer);
    previewTimer = setTimeout(() => { void refreshTablePreview(); }, PREVIEW_DELAY_MS);
  }

  async function refreshTablePreview() {
    const draft = tableDraft;
    if (!draft) return;
    previewRequest?.abort();
    const controller = new AbortController();
    previewRequest = controller;
    try {
      const words = await pageWords(draft.docKey, draft.pageNumber);
      const { bbox, columns } = draft.selection;
      const table = await buildAreaTable({
        words: wordsInside(words, bbox),
        bbox,
        columns: draft.columnsTouched ? columns : null,
        firstRowHeader: draft.firstRowHeader,
        signal: controller.signal,
      });
      if (draft !== tableDraft) return;
      draft.table = table;
      draft.error = "";
      if (!draft.columnsTouched) viewer.setAreaColumns(table.columns ?? []);
    } catch (error) {
      if (error?.name === "AbortError" || draft !== tableDraft) return;
      draft.table = null;
      draft.error = error?.message || "Tabel dari kotak ini gagal dibuat.";
    } finally {
      if (draft === tableDraft && previewRequest === controller) {
        draft.loading = false;
        renderTables();
      }
    }
  }

  function cancelTableDraft() {
    tableDraft = null;
    clearTimeout(previewTimer);
    previewRequest?.abort();
    viewer.clearAreaBox?.();
    renderTables();
  }

  function saveTableDraft() {
    const draft = tableDraft;
    if (!draft?.table || !(Number(draft.table.row_count) > 0)) return;
    const number = session.state.tableSnips.reduce((max, snip) => Math.max(max, Number(snip.number) || 0), 0) + 1;
    const table = {
      ...draft.table,
      table_index: 0,
      source_page: draft.pageNumber,
      page_number: draft.pageNumber,
      table_title: `Table snip ${number}`,
      table_title_source: "area",
    };
    const id = session.addTableSnip({ docKey: draft.docKey, pageNumber: draft.pageNumber, table });
    expanded.add(id);
    tableDraft = null;
    viewer.clearAreaBox();
    renderTables();
    refreshMarks();
    persist();
    say(`Table snip ${number} disimpan.`);
  }

  async function locate(docKey, pageNumber, bbox) {
    if (shownKey !== docKey) await showDoc(docKey, { page: pageNumber });
    if (Array.isArray(bbox) && bbox.length === 4) await viewer.highlightSource({ pageNumber, bbox });
    else await viewer.goToPage(pageNumber);
  }

  // ---- rendering: shared ---------------------------------------------------

  function render() {
    renderDocNav();
    modeTextButton.classList.toggle("is-active", session.state.mode === "text");
    modeTableButton.classList.toggle("is-active", session.state.mode === "table");
    modeTextButton.setAttribute("aria-checked", String(session.state.mode === "text"));
    modeTableButton.setAttribute("aria-checked", String(session.state.mode === "table"));
    textPanel.hidden = session.state.mode !== "text";
    tablePanel.hidden = session.state.mode !== "table";
    if (session.state.mode === "text") renderText();
    else renderTables();
    refreshMarks();
    const hasDocs = session.state.docs.length > 0;
    copyButton.disabled = !hasDocs;
    exportButton.disabled = !hasDocs;
    newButton.disabled = !hasDocs && !session.state.tableSnips.length;
  }

  function markCurrentRow() {
    textPanel.querySelectorAll("tbody tr[data-doc]").forEach((row) => row.classList.toggle("is-current", row.dataset.doc === shownKey));
  }

  function renderDocNav() {
    const docs = session.state.docs;
    const index = docs.findIndex((entry) => entry.key === shownKey);
    docName.textContent = index >= 0 ? docs[index].name : "Belum ada dokumen";
    docCount.textContent = docs.length ? `· ${index + 1} dari ${docs.length}` : "";
    docPrev.disabled = index <= 0;
    docNext.disabled = index < 0 || index >= docs.length - 1;
  }

  function refreshMarks() {
    if (!shownKey) {
      viewer.setMarks?.([]);
      return;
    }
    // v2.41: while Hitung is open, the PDF shows its labels instead.
    if (hitung?.isActive()) {
      viewer.setMarks?.(hitungMarks.filter((mark) => mark.docKey === shownKey));
      return;
    }
    const marks = [];
    if (session.state.mode === "text") {
      const active = session.state.active;
      session.state.fields.forEach((field) => {
        const value = session.cell(shownKey, field.id);
        if (!value?.bbox || !value.page) return;
        const focus = active?.docKey === shownKey && active?.fieldId === field.id;
        marks.push({ pageNumber: value.page, bbox: value.bbox, label: field.name, tone: focus ? "focus" : "saved" });
      });
    } else {
      session.state.tableSnips
        .filter((snip) => snip.docKey === shownKey && Array.isArray(snip.table?.source_bbox))
        .forEach((snip) => marks.push({ pageNumber: snip.pageNumber, bbox: snip.table.source_bbox, label: `Table snip ${snip.number}`, tone: "saved" }));
    }
    viewer.setMarks?.(marks);
  }

  // ---- rendering: Text snip -------------------------------------------------

  function statusPill(entry) {
    const label = entry.status === "processing" && Number.isFinite(entry.progress) && entry.progress !== null
      ? `${entry.ocr ? "OCR" : "Diproses"} ${entry.progress}%`
      : STATUS_LABELS[entry.status] ?? entry.status;
    const pill = element("span", `snip-pill is-${entry.status}`, label);
    if (entry.error) pill.title = entry.error;
    return pill;
  }

  function renderDocStatus(key) {
    const entry = session.doc(key);
    if (!entry) return;
    textPanel.querySelectorAll(`[data-doc-status="${CSS.escape(key)}"]`).forEach((pill) => {
      const fresh = statusPill(entry);
      fresh.dataset.docStatus = key;
      pill.replaceWith(fresh);
    });
  }

  function renderText() {
    if (session.state.mode !== "text") return;
    const stats = session.stats();
    const head = element("div", "snip-panel-head");
    const copy = element("div");
    copy.append(element("h3", "", "Text snip"));
    copy.append(element("p", "", stats.documents
      ? `${stats.documents} dokumen · ${stats.fields} kolom · ${stats.filled} dari ${stats.total} sel terisi${stats.skipped ? ` · ${stats.skipped} dilewati` : ""}`
      : "Belum ada dokumen"));
    head.append(copy);

    hintNode = buildHint(stats);
    const table = element("table", "snip-grid-table");
    const colgroup = element("colgroup");
    colgroup.append(Object.assign(element("col"), { style: "width:180px" }));
    session.state.fields.forEach(() => colgroup.append(element("col")));
    colgroup.append(Object.assign(element("col"), { style: "width:78px" }));
    table.append(colgroup);
    const thead = element("thead");
    const headRow = element("tr");
    headRow.append(element("th", "snip-doc-head", "Dokumen"));
    session.state.fields.forEach((field) => headRow.append(fieldHeader(field)));
    const addCell = element("th", "snip-add-col");
    const addColumn = button("＋ Kolom", "snip-add-column", "Tambah kolom");
    addColumn.addEventListener("click", () => {
      const id = session.addField();
      persist();
      requestAnimationFrame(() => startRename(id));
    });
    addCell.append(addColumn);
    headRow.append(addCell);
    thead.append(headRow);
    const tbody = element("tbody");
    session.state.docs.forEach((entry) => {
      const row = element("tr", entry.key === shownKey ? "is-current" : "");
      row.dataset.doc = entry.key;
      const docCell = element("td", "snip-doc-cell");
      docCell.dataset.doc = entry.key;
      const nameButton = button(entry.name, "snip-doc-name", "Tampilkan dokumen ini");
      nameButton.addEventListener("click", () => { void showDoc(entry.key); render(); });
      const pill = statusPill(entry);
      pill.dataset.docStatus = entry.key;
      const remove = button("✕", "snip-doc-remove", "Hapus dokumen ini dari sesi");
      remove.setAttribute("aria-label", `Hapus ${entry.name} dari sesi`);
      remove.addEventListener("click", () => removeDoc(entry.key));
      docCell.append(nameButton, pill, remove);
      row.append(docCell);
      session.state.fields.forEach((field) => row.append(valueCell(entry, field)));
      row.append(element("td", "snip-spacer-cell"));
      tbody.append(row);
    });
    table.append(thead, tbody);

    const legend = element("p", "snip-legend",
      "Klik sel yang terisi untuk melihat asalnya di PDF (kotak hijau). Klik dua kali untuk mengoreksi isinya. Sel kuning dibaca OCR dengan yakin rendah. Kolom Angka masuk Excel sebagai angka asli, dan Tanggal sebagai tanggal.");
    const scroller = element("div", "snip-grid-scroll");
    scroller.append(table);
    textPanel.replaceChildren(head, hintNode, scroller, legend);
  }

  function buildHint(stats = session.stats()) {
    const active = session.state.active;
    const activeDoc = session.doc(active?.docKey);
    const activeField = session.field(active?.fieldId);
    const hint = element("div", "snip-hint");
    const hintText = element("p");
    if (!stats.documents) {
      hintText.append(element("strong", "", "Mulai dengan menambahkan dokumen."), " Bisa beberapa sekaligus; setiap dokumen menjadi satu baris. Ganti nama kolom dengan klik judulnya, atau tambah kolom baru.");
      hint.append(hintText);
      return hint;
    }
    hintText.append(
      element("strong", "", `Sel aktif: ${activeField?.name ?? "-"} · ${activeDoc?.name ?? "-"}.`),
      " Tarik kotak di PDF untuk mengisinya. Salah ambil? ",
      element("kbd", "", "Ctrl"), "+", element("kbd", "", "Z"),
      ", atau klik sel mana saja untuk mengulang.",
    );
    const skip = button("Lewati sel ini", "button button-small", "Untuk isian yang memang tidak ada di dokumen ini");
    skip.disabled = !activeDoc || !activeField;
    skip.addEventListener("click", () => {
      const current = session.state.active;
      if (!current || !session.skipCell(current.docKey, current.fieldId)) return;
      const next = session.nextCell(current, isReady);
      if (next) {
        session.setActive(next.docKey, next.fieldId);
        if (next.docKey !== shownKey) void showDoc(next.docKey, { page: 1 });
      }
      persist();
    });
    hint.append(hintText, skip);
    return hint;
  }

  /** A new active cell: cells are repainted where they are, so a double-click still lands. */
  function repaintActive() {
    textPanel.querySelectorAll("td.snip-cell").forEach(paintCell);
    const fresh = buildHint();
    hintNode?.replaceWith(fresh);
    hintNode = fresh;
  }

  function fieldHeader(field) {
    const th = element("th", "snip-field-head");
    th.dataset.field = field.id;
    const name = button(field.name, "snip-field-name", "Klik untuk mengganti nama kolom");
    name.addEventListener("click", () => startRename(field.id));
    const kind = element("select", `snip-kind is-${field.kind}`);
    kind.title = "Tipe kolom";
    kind.setAttribute("aria-label", `Tipe kolom ${field.name}`);
    Object.entries(KIND_LABELS).forEach(([value, label]) => {
      const option = element("option", "", label);
      option.value = value;
      option.selected = value === field.kind;
      kind.append(option);
    });
    kind.addEventListener("change", () => {
      session.setFieldKind(field.id, kind.value);
      persist();
    });
    const remove = button("✕", "snip-field-remove", "Hapus kolom ini");
    remove.setAttribute("aria-label", `Hapus kolom ${field.name}`);
    remove.disabled = session.state.fields.length <= 1;
    remove.addEventListener("click", () => {
      if (session.fieldHasValues(field.id)
        && !globalThis.confirm?.(`Hapus kolom "${field.name}"? Isinya di semua dokumen ikut terhapus (bisa diurungkan dengan Ctrl+Z).`)) return;
      session.removeField(field.id);
      persist();
    });
    const line = element("div", "snip-field-line");
    line.append(name, remove);
    th.append(line, kind);
    return th;
  }

  function startRename(fieldId) {
    const th = textPanel.querySelector(`th[data-field="${CSS.escape(fieldId)}"]`);
    const field = session.field(fieldId);
    if (!th || !field) return;
    const input = element("input", "snip-rename-input");
    input.value = field.name;
    input.setAttribute("aria-label", "Nama kolom");
    const line = th.querySelector(".snip-field-line");
    line.replaceChildren(input);
    input.focus();
    input.select();
    let done = false;
    const finish = (save) => {
      if (done) return;
      done = true;
      if (save) session.renameField(fieldId, input.value);
      persist();
      renderText();
    };
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); finish(true); }
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); finish(false); }
    });
    input.addEventListener("blur", () => finish(true));
  }

  function valueCell(entry, field) {
    const td = element("td", "snip-cell");
    td.dataset.doc = entry.key;
    td.dataset.field = field.id;
    td.tabIndex = -1;
    paintCell(td);
    td.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      if (editing) {
        if (editing.key === entry.key && editing.fieldId === field.id) return;
        editing.finish(true);
      }
      const value = session.cell(entry.key, field.id);
      session.setActive(entry.key, field.id);
      if (shownKey !== entry.key || (value?.page && value.page !== viewer.getCurrentPage())) {
        void showDoc(entry.key, { page: value?.page ?? null });
      }
    });
    td.addEventListener("dblclick", () => {
      const current = textPanel.querySelector(`td.snip-cell[data-doc="${CSS.escape(entry.key)}"][data-field="${CSS.escape(field.id)}"]`) ?? td;
      startEdit(current, entry, field);
    });
    return td;
  }

  function paintCell(td) {
    const entry = session.doc(td.dataset.doc);
    const field = session.field(td.dataset.field);
    if (!entry || !field || td.querySelector("input")) return;
    td.className = "snip-cell";
    td.removeAttribute("title");
    const value = session.cell(entry.key, field.id);
    const active = session.state.active;
    const isActive = active?.docKey === entry.key && active?.fieldId === field.id;
    if (isActive) td.classList.add("is-active");
    if (value?.skipped) {
      td.classList.add("is-skipped");
      td.textContent = "dilewati";
    } else if (value?.text) {
      td.textContent = value.text;
      const reading = readValue(value.text, field.kind);
      const notes = [];
      if (value.page) notes.push(`${entry.name}, halaman ${value.page}`);
      const described = describeReading(value.text, field.kind);
      if (described) notes.push(described);
      if (value.edited) notes.push("dikoreksi manual");
      if (field.kind === "number") td.classList.add("is-number");
      if (!reading.ok) td.classList.add("is-unreadable");
      if (!value.edited && Number.isFinite(value.confidence) && value.confidence < LOW_CONFIDENCE) {
        td.classList.add("is-low");
        notes.push(`OCR yakin ${Math.round(value.confidence * 100)}%, cocokkan dengan PDF`);
      }
      td.title = notes.join(" · ");
    } else if (isActive) {
      td.classList.add("is-prompt");
      td.textContent = isReady(entry) ? "Tarik kotak di PDF…" : "Menunggu dokumen siap…";
    } else {
      td.classList.add("is-empty");
      td.textContent = "—";
    }
  }

  function startEdit(td, entry, field) {
    const value = session.cell(entry.key, field.id);
    const input = element("input", "snip-edit-input");
    input.value = value?.text ?? "";
    input.setAttribute("aria-label", `Isi ${field.name} untuk ${entry.name}`);
    let done = false;
    const finish = (save) => {
      if (done) return;
      done = true;
      editing = null;
      if (save) session.editCell(entry.key, field.id, input.value);
      persist();
      renderText();
    };
    editing = { key: entry.key, fieldId: field.id, finish };
    td.replaceChildren(input);
    input.focus();
    input.select();
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); finish(true); }
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); finish(false); }
    });
    input.addEventListener("blur", () => finish(true));
  }

  // ---- rendering: Table snip ------------------------------------------------

  function renderTables() {
    if (session.state.mode !== "table") return;
    const head = element("div", "snip-panel-head");
    const copy = element("div");
    const count = session.state.tableSnips.length;
    const docsWithSnips = new Set(session.state.tableSnips.map((snip) => snip.docKey)).size;
    copy.append(element("h3", "", "Table snip"), element("p", "", count ? `${count} tersimpan · dari ${docsWithSnips} dokumen` : "Belum ada table snip"));
    head.append(copy);
    const hint = element("div", "snip-hint");
    const hintText = element("p");
    hintText.append(
      element("strong", "", "Tarik kotak di sekitar tabel,"),
      " lalu geser garis biru untuk mengatur batas kolom. Klik dua kali di dalam kotak untuk menambah garis; tarik garis keluar kotak untuk menghapusnya.",
    );
    hint.append(hintText);
    const nodes = [head, hint];
    if (tableDraft) nodes.push(draftCard());
    if (count) nodes.push(element("p", "snip-section-label", "Tersimpan"));
    session.state.tableSnips.forEach((snip) => nodes.push(snipCard(snip)));
    if (count) nodes.push(element("p", "snip-legend", "Isi table snip bisa dirapikan lewat klik kanan (sisip/hapus kolom, pisah kolom, dan lainnya), sama seperti tabel hasil ekstraksi."));
    tablePanel.replaceChildren(...nodes);
  }

  function draftCard() {
    const draft = tableDraft;
    const card = element("section", "snip-card is-new");
    const header = element("div", "snip-card-head");
    const entry = session.doc(draft.docKey);
    const table = draft.table;
    header.append(element("strong", "", "Table snip baru"));
    header.append(element("span", "snip-card-meta", table
      ? `· ${table.column_count} kolom · ${table.row_count} baris · ${entry?.name ?? ""} hal. ${draft.pageNumber}`
      : `· ${entry?.name ?? ""} hal. ${draft.pageNumber}`));
    if (draft.loading) header.append(element("span", "snip-card-meta", "Memperbarui…"));
    header.append(element("span", "toolbar-spacer"));
    const label = element("label", "snip-check");
    const check = element("input");
    check.type = "checkbox";
    check.checked = Boolean(draft.firstRowHeader);
    check.addEventListener("change", () => {
      draft.firstRowHeader = check.checked;
      draft.loading = true;
      renderTables();
      void refreshTablePreview();
    });
    label.append(check, " Baris pertama jadi header");
    const cancel = button("Batal");
    cancel.addEventListener("click", cancelTableDraft);
    const save = button("Simpan snip", "button button-small button-primary");
    save.disabled = draft.loading || !table || !(Number(table.row_count) > 0);
    save.addEventListener("click", saveTableDraft);
    header.append(label, cancel, save);
    card.append(header);
    if (draft.error) card.append(element("p", "snip-card-note", draft.error));
    else if (table && !(Number(table.row_count) > 0)) card.append(element("p", "snip-card-note", "Tidak ada teks di dalam kotak. Perbesar kotaknya sampai menutupi isi tabel."));
    else if (table) card.append(previewTable(table));
    return card;
  }

  function previewTable(table) {
    const node = element("table", "data-table snip-preview-table");
    const width = Math.max(1, Number(table.column_count) || 0);
    const headers = Array.isArray(table.headers) ? table.headers : [];
    const flags = Array.isArray(table.cell_review_flags) ? table.cell_review_flags : [];
    const thead = element("thead");
    const headRow = element("tr");
    for (let column = 0; column < width; column += 1) headRow.append(element("th", "", String(headers[column] ?? "")));
    thead.append(headRow);
    // No header read yet: no empty header band.
    thead.hidden = !headers.some((value) => String(value ?? "").trim());
    const tbody = element("tbody");
    (table.rows ?? []).forEach((row, rowIndex) => {
      const tr = element("tr");
      for (let column = 0; column < width; column += 1) {
        const value = String(row?.[column] ?? "");
        const td = element("td", "", value);
        if (/^[-–(]?\s*[$€£¥₹]?\s*\d[\d.,]*\)?%?$/.test(value.trim())) td.classList.add("is-numeric");
        if (flags[rowIndex]?.[column]) td.classList.add("cell-needs-review");
        tr.append(td);
      }
      tbody.append(tr);
    });
    node.append(thead, tbody);
    return node;
  }

  function snipCard(snip) {
    const card = element("section", "snip-card");
    const header = element("div", "snip-card-head");
    const open = expanded.has(snip.id);
    const toggle = button(open ? "▾" : "▸", "snip-card-toggle", open ? "Tutup" : "Buka");
    toggle.setAttribute("aria-expanded", String(open));
    toggle.addEventListener("click", () => {
      if (expanded.has(snip.id)) expanded.delete(snip.id);
      else expanded.add(snip.id);
      renderTables();
    });
    header.append(toggle, element("strong", "", `Table snip ${snip.number}`),
      element("span", "snip-card-meta", snipMeta(snip)),
      element("span", "toolbar-spacer"));
    const look = button("Lihat di PDF");
    look.disabled = !runtime.get(snip.docKey)?.pdf;
    look.addEventListener("click", () => { void locate(snip.docKey, snip.pageNumber, snip.table?.source_bbox); });
    const copySnip = button("Salin");
    copySnip.addEventListener("click", () => { void copyText(tableTsv(snip), `Table snip ${snip.number} disalin.`); });
    const remove = button("Hapus", "button button-small", "Hapus table snip ini");
    remove.addEventListener("click", () => {
      const position = session.state.tableSnips.indexOf(snip);
      session.removeTableSnip(snip.id);
      persist();
      showTableToast(tablePanel, `Table snip ${snip.number} dihapus.`, () => {
        session.restoreTableSnip(snip, position);
        persist();
      });
    });
    header.append(look, copySnip, remove);
    card.append(header);
    if (open) {
      const body = element("div", "snip-card-body extracted-table-container");
      card.append(body);
      renderSnipBody(body, snip, header.querySelector(".snip-card-meta"));
    }
    return card;
  }

  /** Draw one saved snip's table with the usual right-click editing. */
  function renderSnipBody(body, snip, meta) {
    const tables = [snip.table];
    renderDetectedTables({
      container: body,
      tables,
      status: "table_found",
      pageNumber: snip.pageNumber,
      sourceName: snip.docName,
      subtitle: null,
      footer: null,
      onLocateSource: (location) => { void locate(snip.docKey, location?.pageNumber ?? snip.pageNumber, location?.bbox); },
      onTablesChanged: () => {
        if (!tables.length) {
          // "Hapus tabel" from the menu: the snip goes, with its own undo.
          setTimeout(() => {
            const position = session.state.tableSnips.indexOf(snip);
            session.removeTableSnip(snip.id);
            persist();
            showTableToast(tablePanel, `Table snip ${snip.number} dihapus.`, () => {
              session.restoreTableSnip(snip, position);
              persist();
            });
          }, 0);
          return;
        }
        snip.table = tables[0];
        if (meta) meta.textContent = snipMeta(snip);
        renderSnipBody(body, snip, meta);
        persist();
      },
    });
  }

  function snipMeta(snip) {
    const rows = Array.isArray(snip.table?.rows) ? snip.table.rows.length : 0;
    const columns = Math.max(0, ...((snip.table?.rows ?? []).map((row) => row.length)), (snip.table?.headers ?? []).length);
    return `· ${snip.docName} hal. ${snip.pageNumber} · ${columns} kolom · ${rows} baris`;
  }

  function tableTsv(snip) {
    const headers = Array.isArray(snip.table?.headers) ? snip.table.headers : [];
    const rows = Array.isArray(snip.table?.rows) ? snip.table.rows : [];
    return tsv([...(headers.some((value) => String(value ?? "").trim()) ? [headers] : []), ...rows]);
  }

  // ---- copy and export -------------------------------------------------------

  async function copyText(text, message) {
    try {
      await navigator.clipboard.writeText(text);
      say(message);
    } catch {
      say("Gagal menyalin ke clipboard. Coba lagi, atau pakai Ekspor Excel.");
    }
  }

  function textRows() {
    const header = ["Dokumen", ...session.state.fields.map((field) => field.name)];
    const rows = session.state.docs.map((entry) => [
      entry.name,
      ...session.state.fields.map((field) => session.cell(entry.key, field.id)?.text ?? ""),
    ]);
    return [header, ...rows];
  }

  function onCopy() {
    if (session.state.mode === "text") {
      void copyText(tsv(textRows()), `Text snip disalin: ${session.state.docs.length} baris. Tempel di Excel.`);
      return;
    }
    if (!session.state.tableSnips.length) {
      say("Belum ada table snip untuk disalin.");
      return;
    }
    const parts = [...session.state.tableSnips].reverse().map((snip) => `Table snip ${snip.number} · ${snip.docName} hal. ${snip.pageNumber}\n${tableTsv(snip)}`);
    void copyText(parts.join("\n\n"), `${session.state.tableSnips.length} table snip disalin.`);
  }

  function exportPayload() {
    const fields = session.state.fields.map((field) => ({ name: field.name, kind: field.kind }));
    const documents = session.state.docs.map((entry) => ({
      name: entry.name,
      cells: session.state.fields.map((field) => {
        const value = session.cell(entry.key, field.id);
        if (!value) return null;
        const reading = readValue(value.text, field.kind);
        return {
          text: value.text ?? "",
          skipped: Boolean(value.skipped),
          page: value.page ?? null,
          edited: Boolean(value.edited),
          low: !value.edited && Number.isFinite(value.confidence) && value.confidence < LOW_CONFIDENCE,
          number: reading.number ?? null,
          date: reading.date ?? null,
        };
      }),
    }));
    const tables = [...session.state.tableSnips].reverse().map((snip) => ({
      title: `Table snip ${snip.number}`,
      source: snip.docName,
      page: snip.pageNumber,
      headers: Array.isArray(snip.table?.headers) ? snip.table.headers : [],
      rows: Array.isArray(snip.table?.rows) ? snip.table.rows : [],
    }));
    const checks = hitung.count() ? hitung.exportChecks() : [];
    return { filename: `snip_${today()}.xlsx`, fields, documents, tables, checks };
  }

  async function onExport() {
    exportButton.disabled = true;
    say("Menyiapkan Excel…", { sticky: true });
    try {
      const payload = exportPayload();
      const blob = await exportSnipWorkbook(payload);
      downloadBlob(blob, payload.filename);
      say(`Excel diunduh: ${payload.filename}`);
    } catch (error) {
      say(`Ekspor gagal: ${error?.message ?? "kesalahan tidak diketahui"}`);
    } finally {
      exportButton.disabled = !session.state.docs.length;
    }
  }

  function newSession() {
    if ((session.state.docs.length || session.state.tableSnips.length)
      && !globalThis.confirm?.("Mulai sesi Snip baru? Isi Text snip dan Table snip di sesi ini dihapus. Dokumen yang sudah diproses tetap ada di Riwayat.")) return;
    runtime.forEach((data) => data.abort?.abort());
    runtime.clear();
    wordCache.clear();
    expanded.clear();
    tableDraft = null;
    session = createSnipSession(null);
    session.subscribe(onSessionChange);
    if (hitung.isActive()) hitung.close();
    hitung.reset(null);
    try { globalThis.localStorage?.removeItem(STORAGE_KEY); } catch { /* nothing to remove */ }
    void showDoc(null);
    render();
    say("Sesi baru dimulai.");
  }

  // ---- events --------------------------------------------------------------

  function onSessionChange(reason) {
    if (reason === "docs") renderDocNav();
    if (reason === "mode") {
      render();
      armArea();
      return;
    }
    if (session.state.mode === "text") {
      if (reason === "active" && hintNode?.isConnected) repaintActive();
      else renderText();
    } else if (reason === "tables" || reason === "docs") {
      renderTables();
    }
    refreshMarks();
    persist();
  }
  session.subscribe(onSessionChange);

  modeTextButton.addEventListener("click", () => {
    if (tableDraft) cancelTableDraft();
    session.setMode("text");
  });
  modeTableButton.addEventListener("click", () => session.setMode("table"));
  docPrev.addEventListener("click", () => {
    const index = session.state.docs.findIndex((entry) => entry.key === shownKey);
    if (index > 0) void showDoc(session.state.docs[index - 1].key).then(render);
  });
  docNext.addEventListener("click", () => {
    const index = session.state.docs.findIndex((entry) => entry.key === shownKey);
    if (index >= 0 && index < session.state.docs.length - 1) void showDoc(session.state.docs[index + 1].key).then(render);
  });
  addButton.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    const files = [...(fileInput.files ?? [])];
    fileInput.value = "";
    void addFiles(files);
  });
  fromSingleButton.addEventListener("click", () => { void addFromSingle(); });
  newButton.addEventListener("click", newSession);
  copyButton.addEventListener("click", onCopy);
  exportButton.addEventListener("click", () => { void onExport(); });

  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || !visible || session.state.mode !== "text" || editing) return;
    if (document.querySelector("dialog[open]")) return;
    const target = event.target;
    if (target?.closest?.("input, textarea, select, [contenteditable=true], dialog")) return;
    const key = String(event.key || "").toLowerCase();
    if ((event.ctrlKey || event.metaKey) && !event.altKey && (key === "z" || key === "y")) {
      const redo = key === "y" || event.shiftKey;
      const done = redo ? session.redo() : session.undo();
      if (done) {
        event.preventDefault();
        dismissTableToast();
        say(redo ? "Diulangi." : "Diurungkan.");
        const active = session.state.active;
        if (active?.docKey && active.docKey !== shownKey) void showDoc(active.docKey);
      }
      return;
    }
    if ((key === "delete" || key === "backspace") && !event.ctrlKey && !event.metaKey) {
      const active = session.state.active;
      if (active && session.clearCell(active.docKey, active.fieldId)) {
        event.preventDefault();
        say("Isi sel dihapus. Ctrl+Z untuk mengurungkan.");
      }
    }
  });

  return {
    async show() {
      visible = true;
      await restore();
      render();
      armArea();
    },
    hide() {
      visible = false;
      if (hitung.isActive()) hitung.close();
      viewer.stopAreaSelection();
      if (tableDraft) cancelTableDraft();
    },
    addFiles,
    addFromSingle,
    isVisible: () => visible,
  };
}
