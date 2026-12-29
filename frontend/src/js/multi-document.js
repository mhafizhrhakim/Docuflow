import { createPdfViewer } from "./pdf-viewer.js";
import { createAreaSelector } from "./area-select.js";
import { createLineArranger } from "./line-arrange.js";
import { convertDocumentToPdf, inspectPdfDocument } from "./api.js";
import { addTableMaximizeButton } from "./table-maximize.js";
import { addTableZoom } from "./table-zoom.js";
import {
  SUPPORTED_FORMATS_TEXT,
  describePdfOpenError,
  describeSourceKind,
  ensurePdfFile,
  formatBadge,
  isSupportedDocument,
  needsConversion,
} from "./document-input.js";
import { pageHasNativeText } from "./page-classification.mjs";
import { runBounded } from "./concurrency.js";
import { aggregatePageProgress, calculatePageProgress, getProgressPercentage } from "./progress.js";
import { createElapsedTimer } from "./elapsed-timer.js";
import { getHistoryStore } from "./history-store.js";
import { registerPane } from "./workspace-keys.js";
import { createSuggestionPanel } from "./suggestion-panel.js";
import {
  buildExportBook,
  collectSelectedTables,
  copyTablesToClipboard,
  downloadExportBook,
  downloadLayoutXlsx,
  downloadTablesAsCsv,
  downloadTablesAsXlsx,
  renderDetectedTables,
  isSourceDataTable,
  pageHasReviewWarnings,
  showExtractionPending,
} from "./extraction-table.js";

function createElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function makeButton(label, className, ariaLabel) {
  const button = createElement("button", className, label);
  button.type = "button";
  if (ariaLabel) button.setAttribute("aria-label", ariaLabel);
  return button;
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function createDocumentCard(sourceFile, index, { onState = () => {}, saveToHistory = true } = {}) {
  // A Word file or image is replaced by its converted PDF in preparePreview();
  // the name stays the one the user chose.
  let file = sourceFile;
  const article = createElement("article", "panel multi-document-card");
  article.dataset.documentIndex = String(index);

  const header = createElement("div", "multi-card-heading");
  const identity = createElement("div", "multi-card-identity");
  const badge = createElement("span", "file-badge", formatBadge(sourceFile));
  const fileInfo = createElement("div", "multi-card-file-info");
  const fileName = createElement("strong", "multi-card-file-name", file.name);
  fileName.title = file.name;
  const fileMeta = createElement("span", "multi-card-file-meta", `${formatBytes(file.size)} · membaca PDF…`);
  fileInfo.append(fileName, fileMeta);
  identity.append(badge, fileInfo);
  const classificationBadge = createElement("span", "category-badge multi-classification-badge", "Belum diklasifikasi");
  header.append(identity, classificationBadge);

  const toolbar = createElement("div", "multi-card-toolbar");
  const previousButton = makeButton("←", "toolbar-button", "Halaman sebelumnya");
  previousButton.disabled = true;
  const pageLabel = createElement("span", "multi-page-label", "Halaman 1 / —");
  const nextButton = makeButton("→", "toolbar-button", "Halaman berikutnya");
  nextButton.disabled = true;
  const spacer = createElement("span", "toolbar-spacer");
  const zoomOutButton = makeButton("−", "toolbar-button zoom-button", "Perkecil");
  zoomOutButton.disabled = true;
  const zoomLabel = createElement("span", "zoom-label", "100%");
  const zoomInButton = makeButton("+", "toolbar-button zoom-button", "Perbesar");
  zoomInButton.disabled = true;
  const fitButton = makeButton("Pas", "toolbar-button toolbar-text-button", "Pas lebar panel");
  fitButton.disabled = true;
  const firstButton = makeButton("Home", "toolbar-button toolbar-text-button", "Ke halaman pertama");
  const lastButton = makeButton("End", "toolbar-button toolbar-text-button", "Ke halaman terakhir");
  firstButton.disabled = true;
  lastButton.disabled = true;
  previousButton.title = "Halaman sebelumnya (←)";
  nextButton.title = "Halaman berikutnya (→)";
  firstButton.title = "Ke halaman pertama (Home)";
  lastButton.title = "Ke halaman terakhir (End)";
  zoomOutButton.title = "Perkecil (Ctrl + −)";
  zoomInButton.title = "Perbesar (Ctrl + =)";
  fitButton.title = "Pas lebar panel (Ctrl+0)";
  // v2.38: "Pilih area tabel".
  const areaButton = makeButton("⬚ Pilih area tabel", "toolbar-button toolbar-text-button toolbar-area-button", "Pilih area tabel");
  areaButton.disabled = true;
  areaButton.setAttribute("aria-pressed", "false");
  areaButton.title = "Tarik kotak di sekeliling tabel yang tidak terdeteksi atau terbaca salah";
  toolbar.append(firstButton, previousButton, pageLabel, nextButton, lastButton, spacer, areaButton, zoomOutButton, zoomLabel, zoomInButton, fitButton);

  const status = createElement("div", "viewer-status multi-card-status", "Menyiapkan pratinjau PDF…");
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  const progressPanel = createElement("div", "multi-card-progress");
  const progressCopy = createElement("div", "multi-card-progress-copy");
  const progressSpinner = createElement("span", "multi-progress-spinner");
  progressSpinner.setAttribute("aria-hidden", "true");
  const progressPhase = createElement("strong", "multi-progress-phase", "Menunggu");
  const progressElapsed = createElement("span", "multi-progress-elapsed", "Durasi 00:00");
  progressElapsed.setAttribute("aria-live", "off");
  const progressPercent = createElement("span", "multi-progress-percent", "—");
  progressCopy.append(progressSpinner, progressPhase, progressElapsed, progressPercent);
  const progressBar = document.createElement("progress");
  progressBar.className = "multi-progress-bar";
  progressBar.max = 100;
  progressBar.value = 0;
  progressBar.setAttribute("aria-label", `Progres ekstraksi ${file.name}`);
  progressPanel.append(progressCopy, progressBar);
  const extractionTimer = createElapsedTimer(progressElapsed);

  const viewerContainer = createElement("div", "multi-pdf-viewer-container");
  const empty = createElement("div", "empty-preview multi-card-empty");
  empty.append(
    createElement("div", "empty-document-icon", "PDF"),
    createElement("strong", "", "Membuka dokumen…"),
    createElement("p", "", "Pratinjau diproses secara lokal di browser.")
  );
  const canvas = createElement("canvas", "multi-pdf-canvas");
  canvas.hidden = true;
  canvas.setAttribute("aria-label", `Pratinjau ${file.name}`);
  viewerContainer.append(empty, canvas);
  status.classList.add("multi-card-status-line");

  const extractionSection = createElement("section", "multi-card-extraction");
  const extractionHeader = createElement("div", "multi-card-extraction-heading");
  const extractionTitle = createElement("h3", "", "Tabel ekstraksi");
  const extractionSubtitle = createElement("p", "", "Halaman 1 · belum dianalisis");
  extractionHeader.append(extractionTitle, extractionSubtitle);

  const extractionActions = createElement("div", "multi-extraction-actions");
  const searchLabel = createElement("label", "search-box");
  const searchIcon = createElement("span", "", "⌕");
  const searchInput = document.createElement("input");
  searchInput.type = "search";
  searchInput.placeholder = "Cari dalam tabel…";
  searchInput.setAttribute("aria-label", `Cari tabel ${file.name}`);
  searchInput.disabled = true;
  searchLabel.append(searchIcon, searchInput);
  // v2.34: the same "Salin ▾" and "Ekspor ▾" menus as Single PDF.
  const copyMenu = createElement("details", "table-export-menu table-copy-menu");
  const copyMenuSummary = createElement("summary", "button button-small", "Salin ▾");
  copyMenuSummary.title = "Salin ke clipboard, lalu tempel di Excel";
  const copyMenuOptions = createElement("div", "table-export-menu-options");
  const copyButton = makeButton("Semua tabel di halaman ini", "button button-small", `Salin tabel halaman aktif dari ${file.name}`);
  const copySelectedButton = makeButton("Baris terpilih", "button button-small", `Salin baris terpilih dari ${file.name}`);
  copyMenuOptions.append(copyButton, copySelectedButton);
  copyMenu.append(copyMenuSummary, copyMenuOptions);
  const exportMenu = createElement("details", "table-export-menu");
  const exportMenuSummary = createElement("summary", "button button-small", "Ekspor ▾");
  exportMenuSummary.title = "Pilih format unduhan";
  const exportMenuOptions = createElement("div", "table-export-menu-options");
  const csvButton = makeButton("CSV", "button button-small", `Unduh tabel halaman aktif dari ${file.name} sebagai CSV`);
  const xlsxButton = makeButton("Excel (.xlsx)", "button button-small", `Unduh tabel halaman aktif dari ${file.name} sebagai Excel: tampilan seperti dokumen + sheet data`);
  const xlsxSelectedButton = makeButton("Excel baris terpilih", "button button-small", `Unduh baris terpilih dari ${file.name} sebagai Excel`);
  exportMenuOptions.append(csvButton, xlsxButton, xlsxSelectedButton);
  exportMenu.append(exportMenuSummary, exportMenuOptions);
  copyButton.disabled = true;
  copySelectedButton.disabled = true;
  csvButton.disabled = true;
  xlsxButton.disabled = true;
  xlsxSelectedButton.disabled = true;
  extractionActions.append(searchLabel, copyMenu, exportMenu);
  // The preview pieces share one wrapper (display: contents, so the card
  // layout is unchanged) that opens beside the enlarged table.
  const previewGroup = createElement("div", "multi-card-preview");
  addTableMaximizeButton(extractionSection, extractionActions, { label: `tabel ${file.name}`, companion: previewGroup });
  const tableWrap = createElement("div", "data-table-wrap multi-data-table-wrap");
  const footer = createElement("div", "table-footnote", `Sumber: ${file.name} · halaman 1`);
  extractionSection.append(extractionHeader, extractionActions, tableWrap, footer);
  addTableZoom({ panel: extractionSection, container: tableWrap, footer });
  // v2.36: "Saran (n)" for this document; filled once its result is in.
  const suggestions = createSuggestionPanel({
    actions: extractionActions,
    before: copyMenu,
    panelBefore: tableWrap,
    getPages: () => pageResults(),
    showPage: async (pageNumber) => {
      if (!pageNumber || pageNumber === currentPage) return;
      if (viewer.getPageCount() > 0) await viewer.goToPage(pageNumber);
      if (currentPage !== pageNumber) {
        currentPage = pageNumber;
        renderCurrentPage();
      }
    },
    rerender: () => renderCurrentPage(),
    tableRoot: () => tableWrap,
    label: file.name,
  });

  previewGroup.append(toolbar, progressPanel, viewerContainer, status);
  article.append(header, previewGroup, extractionSection);

  showExtractionPending({
    container: tableWrap,
    subtitle: extractionSubtitle,
    footer,
    pageNumber: 1,
    sourceName: file.name,
    context: "halaman",
  });

  let currentPage = 1;
  let historyId = null;
  let inspectionResult = null;
  let areaSelector = null;
  let lineArranger = null;
  let cardState = "pending";
  let abortController = null;
  let previewLoaded = false;
  let progressSnapshot = {
    phase: "waiting",
    status: "waiting",
    completed_pages: 0,
    total_pages: 0,
    current_page: null,
    failed_pages: 0,
  };
  const rowSelectionState = new Map();
  const pageResults = () => (Array.isArray(inspectionResult?.pages) ? inspectionResult.pages : []);
  const getPageResult = () => pageResults().find((page) => Number(page.page_number) === currentPage) ?? null;
  const hasTables = (page) => Array.isArray(page?.tables)
    && page.tables.some((table) => isSourceDataTable(table) && Array.isArray(table?.rows) && table.rows.length > 0);
  const setCardState = (state, message) => {
    cardState = state;
    article.dataset.processingState = state;
    status.textContent = message;
    onState({ state, file, result: inspectionResult, progress: { ...progressSnapshot } });
  };
  const updateProgress = (next = {}) => {
    progressSnapshot = {
      ...progressSnapshot,
      ...next,
      total_pages: next.total_pages ?? progressSnapshot.total_pages,
    };
    const pageProgress = calculatePageProgress(progressSnapshot.completed_pages, progressSnapshot.total_pages);
    const total = pageProgress.total_pages;
    const percentage = getProgressPercentage(progressSnapshot);
    progressBar.value = percentage;
    progressPercent.textContent = total > 0 ? `${percentage}%` : "—";
    progressPanel.classList.toggle("is-active", progressSnapshot.status === "processing");
    const failedPages = Number(progressSnapshot.failed_pages) || 0;
    if (progressSnapshot.status === "failed" || progressSnapshot.status === "partial_failure") {
      progressPhase.textContent = failedPages > 0 ? `Gagal · ${failedPages} halaman bermasalah` : "Gagal";
    } else if (progressSnapshot.phase === "queued") {
      const position = Number(progressSnapshot.queue_position);
      progressPhase.textContent = Number.isInteger(position) && position > 0
        ? `Menunggu giliran · antrean ke-${position}`
        : "Menunggu giliran";
    } else if (progressSnapshot.phase === "converting_document") {
      progressPhase.textContent = "Mengubah ke PDF";
    } else if (progressSnapshot.phase === "reading_pdf") {
      progressPhase.textContent = "Membaca PDF";
    } else if (progressSnapshot.phase === "classifying_page") {
      const current = Number(progressSnapshot.current_page);
      progressPhase.textContent = current > 0 && total > 0
        ? `Mengklasifikasikan halaman ${current}/${total}`
        : "Mengklasifikasikan halaman";
    } else if (progressSnapshot.phase === "preparing_ocr") {
      progressPhase.textContent = "Menyiapkan halaman scan untuk OCR";
    } else if (progressSnapshot.phase === "ocr_inference") {
      const current = Number(progressSnapshot.current_page);
      const ocrDone = Number(progressSnapshot.ocr_pages_processed) || 0;
      const ocrTotal = Number(progressSnapshot.ocr_pages_total) || 0;
      const pageText = current > 0 && total > 0 ? ` halaman ${current}/${total}` : "";
      const failureText = failedPages > 0 ? ` · ${failedPages} gagal` : "";
      progressPhase.textContent = `Membaca OCR${pageText}${ocrTotal ? ` · ${ocrDone}/${ocrTotal} scan diproses` : ""}${failureText}`;
    } else if (progressSnapshot.phase === "reconstructing_tables") {
      progressPhase.textContent = "Menyusun tabel hasil ekstraksi";
    } else if (progressSnapshot.phase === "extracting_page") {
      progressPhase.textContent = progressSnapshot.current_page && total
        ? `Mengekstrak halaman ${progressSnapshot.current_page}/${total}`
        : "Mengekstrak halaman";
    } else if (progressSnapshot.phase === "validating_tables") {
      progressPhase.textContent = "Memvalidasi tabel";
    } else if (progressSnapshot.status === "completed") {
      progressPhase.textContent = Number(progressSnapshot.review_pages) > 0 ? "Selesai · perlu ditinjau" : "Berhasil";
    } else {
      progressPhase.textContent = "Menunggu";
    }
    onState({ state: cardState, file, result: inspectionResult, progress: { ...progressSnapshot } });
  };
  const renderCurrentPage = () => {
    const page = getPageResult();
    const resultPages = pageResults();
    areaSelector?.refresh();
    if (inspectionResult && page && areaSelector?.isActive()) {
      areaSelector.paint();
      extractionSubtitle.textContent = `Halaman PDF ${page.page_number} · pratinjau area pilihan`;
      return;
    }
    if (inspectionResult && page && lineArranger?.isActive()) {
      lineArranger.paint();
      extractionSubtitle.textContent = `Halaman PDF ${page.page_number} · mengatur garis tabel`;
      return;
    }
    if (!inspectionResult || !page) {
      copyButton.disabled = true;
      csvButton.disabled = true;
      xlsxButton.disabled = true;
      searchInput.disabled = true;
      showExtractionPending({
        container: tableWrap,
        subtitle: extractionSubtitle,
        footer,
        pageNumber: currentPage,
        sourceName: file.name,
        context: "halaman",
      });
      return;
    }
    const scan = page.ocr_applied || ["scan_candidate", "scan_with_text_layer"].includes(page.source_candidate);
    classificationBadge.textContent = scan ? "Scan · OCR"
      : page.source_candidate === "mixed_candidate" ? "Campuran · native"
        : pageHasNativeText(page) ? "Digital · native" : "Belum diklasifikasikan";
    renderDetectedTables({
      container: tableWrap,
      tables: page.tables ?? [],
      infoBoxes: page.document_info_boxes ?? [],
      pageReviewIssues: page.page_review_issues ?? [],
      status: page.table_extraction_status,
      pageNumber: page.page_number,
      sourceName: file.name,
      searchText: searchInput.value,
      selectionState: rowSelectionState,
      suggestions,
      onLocateSource: (location) => viewer.highlightSource(location),
      onTablesChanged: () => renderCurrentPage(),
      emptyAction: areaSelector ? { onClick: () => areaSelector.start() } : null,
      onRetakeTable: areaSelector ? (table) => areaSelector.start({ replaceTable: table }) : null,
      onArrangeTable: lineArranger ? (table) => lineArranger.start(table) : null,
      subtitle: extractionSubtitle,
      footer,
    });
    copyButton.disabled = !hasTables(page);
    csvButton.disabled = !hasTables(page);
    xlsxButton.disabled = !hasTables(page);
    searchInput.disabled = !hasTables(page);
    refreshSelectionButtons();
    const ocrLabel = {
      ready_no_scan_pages: "tanpa halaman scan",
      completed: "OCR selesai",
      pending: "OCR menunggu",
      partial_failure: "OCR sebagian gagal",
    }[inspectionResult.ocr_status] ?? "selesai";
    fileMeta.textContent = `${formatBytes(file.size)} · ${resultPages.length} halaman · ${ocrLabel}`;
  };
  const selectedTables = () => {
    const page = inspectionResult ? getPageResult() : null;
    return page ? collectSelectedTables({ tables: page.tables ?? [], pageNumber: page.page_number, selectionState: rowSelectionState }) : [];
  };
  function refreshSelectionButtons() {
    const count = selectedTables().reduce((sum, table) => sum + table.rows.length, 0);
    copySelectedButton.disabled = count === 0;
    xlsxSelectedButton.disabled = count === 0;
    copySelectedButton.textContent = count ? `Baris terpilih (${count})` : "Baris terpilih";
    xlsxSelectedButton.textContent = count ? `Excel baris terpilih (${count})` : "Excel baris terpilih";
  }
  tableWrap.addEventListener("docuflow:selection", refreshSelectionButtons);
  copySelectedButton.addEventListener("click", async () => {
    copyMenu.open = false;
    const tables = selectedTables();
    if (!tables.length) return;
    const count = tables.reduce((sum, table) => sum + table.rows.length, 0);
    try {
      await copyTablesToClipboard({ tables, sourceName: file.name, pageNumber: currentPage });
      status.textContent = `${count} baris terpilih dari halaman ${currentPage} disalin.`;
    } catch (error) {
      status.textContent = error?.message || "Baris gagal disalin.";
    }
  });
  xlsxSelectedButton.addEventListener("click", () => {
    exportMenu.open = false;
    const tables = selectedTables();
    if (!tables.length) return;
    const count = tables.reduce((sum, table) => sum + table.rows.length, 0);
    try {
      downloadTablesAsXlsx({
        tables,
        sourceName: file.name,
        pageNumber: currentPage,
        includeSourceColumns: false,
        filename: `${file.name.replace(/\.(pdf|docx|png|jpe?g)$/i, "")}-halaman-${currentPage}-baris-terpilih.xlsx`,
      });
      status.textContent = `Excel ${count} baris terpilih dari halaman ${currentPage} diunduh.`;
    } catch (error) {
      status.textContent = error?.message || "Excel baris terpilih gagal dibuat.";
    }
  });
  searchInput.addEventListener("input", renderCurrentPage);
  copyButton.addEventListener("click", async () => {
    copyMenu.open = false;
    const page = getPageResult();
    if (!hasTables(page)) return;
    try {
      await copyTablesToClipboard({ tables: page.tables, sourceName: file.name, pageNumber: currentPage });
      status.textContent = `Tabel halaman ${currentPage} disalin.`;
    } catch (error) {
      status.textContent = error?.message || "Tabel gagal disalin.";
    }
  });
  csvButton.addEventListener("click", () => {
    exportMenu.open = false;
    const page = getPageResult();
    if (!hasTables(page)) return;
    try {
      downloadTablesAsCsv({
        tables: page.tables,
        sourceName: file.name,
        pageNumber: currentPage,
        includeSourceColumns: false,
        filename: `${file.name.replace(/\.(pdf|docx|png|jpe?g)$/i, "")}-halaman-${currentPage}.csv`,
      });
      status.textContent = `CSV halaman ${currentPage} diunduh.`;
    } catch (error) {
      status.textContent = error?.message || "CSV gagal dibuat.";
    }
  });
  xlsxButton.addEventListener("click", async () => {
    exportMenu.open = false;
    const page = getPageResult();
    if (!hasTables(page)) return;
    const pageNumber = currentPage;
    xlsxButton.disabled = true;
    status.textContent = `Menyiapkan Excel halaman ${pageNumber}…`;
    try {
      const mode = await downloadLayoutXlsx({
        tables: page.tables,
        infoBoxes: page.document_info_boxes ?? [],
        sourceName: file.name,
        pageNumber,
        filename: `${file.name.replace(/\.(pdf|docx|png|jpe?g)$/i, "")}-halaman-${pageNumber}.xlsx`,
      });
      status.textContent = mode === "layout"
        ? `Excel halaman ${pageNumber} diunduh (tampilan seperti dokumen + sheet data).`
        : `Excel halaman ${pageNumber} diunduh (format sederhana; ekspor tata letak tidak tersedia).`;
    } catch (error) {
      status.textContent = error?.message || "Workbook Excel gagal dibuat.";
    } finally {
      xlsxButton.disabled = !hasTables(getPageResult());
    }
  });
  const pageLabelProxy = {
    set textContent(value) {
      const match = String(value).match(/Page\s+(\d+)\s+of\s+(\d+)/i);
      pageLabel.textContent = match ? `Halaman ${match[1]} / ${match[2]}` : String(value);
    },
  };

  const viewer = createPdfViewer({
    canvas,
    container: viewerContainer,
    pageLabel: pageLabelProxy,
    prevButton: previousButton,
    nextButton,
    firstButton,
    lastButton,
    zoomInButton,
    zoomOutButton,
    fitButton,
    onStatus: (message) => {
      status.textContent = message;
    },
    onPageChange: ({ page, totalPages }) => {
      areaSelector?.syncPage(page);
      lineArranger?.syncPage(page);
      currentPage = page;
      pageLabel.textContent = `Halaman ${page} / ${totalPages}`;
      fileMeta.textContent = `${formatBytes(file.size)} · ${totalPages} halaman`;
      renderCurrentPage();
    },
    onZoomChange: (zoom) => {
      zoomLabel.textContent = `${zoom}%`;
    },
  });
  const pane = registerPane({ elements: [article], viewer });
  const pageContext = () => {
    const page = inspectionResult && ["completed", "needs_review", "failed"].includes(cardState) ? getPageResult() : null;
    return page ? { page, pageNumber: Number(page.page_number), sourceName: file.name } : null;
  };
  areaSelector = createAreaSelector({
    viewer,
    button: areaButton,
    toolbar,
    tableContainer: tableWrap,
    getContext: () => (lineArranger?.isActive() ? null : pageContext()),
    onExit: () => renderCurrentPage(),
  });
  // v2.43: "Atur garis". One of the two at a time.
  lineArranger = createLineArranger({
    viewer,
    toolbar,
    tableContainer: tableWrap,
    getContext: () => (areaSelector.isActive() ? null : pageContext()),
    onExit: () => renderCurrentPage(),
    onToggle: () => { areaSelector.refresh(); if (lineArranger.isActive()) renderCurrentPage(); },
  });

  async function preparePreview({ isCurrent = () => true } = {}) {
    empty.hidden = true;
    canvas.hidden = false;
    if (needsConversion(file)) {
      const label = describeSourceKind(file);
      status.textContent = `Mengubah ${file.name} ke PDF…`;
      fileMeta.textContent = `${formatBytes(file.size)} · ${label} sedang diubah ke PDF`;
      updateProgress({ phase: "converting_document", status: "processing", completed_pages: 0, total_pages: 0 });
      setCardState("processing", `Mengubah ${label} ke PDF · ${file.name}`);
      abortController = new AbortController();
      try {
        file = await ensurePdfFile(file, { convert: convertDocumentToPdf, signal: abortController.signal });
      } catch (error) {
        if (!isCurrent() || error?.name === "AbortError") return false;
        canvas.hidden = true;
        empty.hidden = false;
        empty.querySelector("strong").textContent = `${label[0].toUpperCase()}${label.slice(1)} tidak dapat diubah ke PDF`;
        empty.querySelector("p").textContent = error?.message ?? "Kesalahan tidak diketahui.";
        updateProgress({ phase: "failed", status: "failed", total_pages: 0 });
        setCardState("failed", `Gagal mengubah ${file.name} ke PDF: ${error?.message ?? "kesalahan tidak diketahui"}`);
        classificationBadge.textContent = "Gagal diubah ke PDF";
        extractionSubtitle.textContent = "Tidak ada hasil";
        tableWrap.replaceChildren(createElement(
          "div",
          "extraction-empty-state",
          `Tidak ada tabel: file gagal diubah ke PDF. ${error?.message ?? ""}`.trim(),
        ));
        fileMeta.textContent = `${formatBytes(file.size)} · gagal diubah ke PDF`;
        return false;
      }
      if (!isCurrent()) return false;
    }
    status.textContent = `Membuka ${file.name}…`;
    updateProgress({ phase: "reading_pdf", status: "processing", completed_pages: 0, total_pages: 0 });
    try {
      const totalPages = await viewer.loadFile(file);
      if (!isCurrent()) return false;
      previewLoaded = true;
      classificationBadge.textContent = "Belum diklasifikasi";
      fileMeta.textContent = `${formatBytes(file.size)} · ${totalPages} halaman · menunggu analisis`;
      updateProgress({ phase: "waiting", status: "waiting", completed_pages: 0, total_pages: totalPages });
      setCardState("waiting", `Menunggu · ${file.name} siap diproses`);
      renderCurrentPage();
      return true;
    } catch (error) {
      if (!isCurrent()) return false;
      canvas.hidden = true;
      empty.hidden = false;
      const reason = describePdfOpenError(error);
      if (reason.title === "File PDF rusak atau terpotong") {
        reason.hint += " Bagian yang masih terbaca bisa dicek lewat mode Single PDF.";
      }
      empty.querySelector("strong").textContent = reason.title;
      empty.querySelector("p").textContent = reason.hint;
      updateProgress({ phase: "failed", status: "failed", total_pages: 0 });
      setCardState("failed", `${file.name}: ${reason.title}. ${reason.hint}`);
      classificationBadge.textContent = reason.title;
      return false;
    }
  }

  async function processDocument({ isCurrent = () => true } = {}) {
    if (!previewLoaded || !isCurrent()) return;
    extractionTimer.reset();
    extractionTimer.start();
    updateProgress({ phase: "reading_pdf", status: "processing" });
    setCardState("processing", `Membaca PDF · ${file.name}`);
    renderCurrentPage();
    abortController = new AbortController();
    try {
      inspectionResult = await inspectPdfDocument(file, {
        ocr: true,
        signal: abortController.signal,
        onProgress: updateProgress,
      });
      if (!isCurrent()) return;
      const pages = pageResults();
      const failedStatuses = new Set(["ocr_failed", "detection_error", "extraction_error", "rotated_page", "ocr_pending", "awaiting_ocr"]);
      const failedPages = pages.filter((page) => failedStatuses.has(page.table_extraction_status));
      const reviewPages = pages.filter(pageHasReviewWarnings);
      const scanned = pages.filter((page) => page.ocr_applied).length;
      const resultFailed = failedPages.length > 0;
      extractionTimer.stop();
      updateProgress({
        phase: resultFailed ? "failed" : "completed",
        status: resultFailed ? "partial_failure" : "completed",
        completed_pages: pages.length,
        total_pages: pages.length,
        failed_pages: failedPages.length,
        review_pages: reviewPages.length,
      });
      const damaged = Boolean(inspectionResult?.document_repaired);
      setCardState(
        resultFailed ? "failed" : (reviewPages.length || damaged) ? "needs_review" : "completed",
        failedPages.length
          ? `Tidak selesai pada ${failedPages.length} halaman · periksa hasil dan pesan halaman aktif`
          : damaged
            ? "PERHATIAN: file PDF rusak/terpotong dan diperbaiki otomatis · sebagian isi bisa hilang"
            : reviewPages.length
              ? `Selesai · ${scanned} halaman scan dibaca · perlu ditinjau di ${reviewPages.length} halaman`
              : `Selesai · ${pages.length} halaman diperiksa · ${scanned} halaman scan dibaca OCR`,
      );
      suggestions.refresh();
      renderCurrentPage();
      if (saveToHistory) {
        try {
          const store = getHistoryStore();
          historyId = await store.saveExtraction({ file, result: inspectionResult, source: "multi" });
          if (historyId) store.track(historyId, inspectionResult);
        } catch (error) {
          console.warn("Riwayat tidak dapat disimpan:", error);
        }
      }
    } catch (error) {
      if (!isCurrent()) return;
      extractionTimer.stop();
      updateProgress({ phase: "failed", status: "failed" });
      copyButton.disabled = true;
      csvButton.disabled = true;
      xlsxButton.disabled = true;
      searchInput.disabled = true;
      extractionSubtitle.textContent = `Halaman ${currentPage} · ekstraksi gagal`;
      tableWrap.replaceChildren(createElement(
        "div",
        "extraction-empty-state",
        `Hasil ekstraksi tidak tersedia: ${error?.message ?? "kesalahan tidak diketahui"}`,
      ));
      footer.textContent = `Sumber: ${file.name} · halaman ${currentPage}. Preview tetap mengacu pada PDF ini.`;
      setCardState("failed", `Gagal memproses ${file.name}: ${error?.message ?? "kesalahan tidak diketahui"}`);
      classificationBadge.textContent = "Ekstraksi gagal";
    }
  }

  /** Show a result extracted earlier (browser history) without re-extracting. */
  function showResult(result, { stateMessage } = {}) {
    inspectionResult = result;
    const pages = pageResults();
    const reviewPages = pages.filter(pageHasReviewWarnings);
    updateProgress({
      phase: "completed",
      status: "completed",
      completed_pages: pages.length,
      total_pages: pages.length,
      review_pages: reviewPages.length,
    });
    setCardState(reviewPages.length ? "needs_review" : "completed",
      stateMessage ?? `Dari riwayat · ${pages.length} halaman`);
    // Nothing is being processed when a result comes from Riwayat.
    progressPanel.hidden = true;
    suggestions.refresh();
    renderCurrentPage();
  }

  return {
    element: article,
    preparePreview,
    processDocument,
    showResult,
    goToPage: (page) => viewer.goToPage(page),
    getCurrentPage: () => currentPage,
    clear: async () => {
      abortController?.abort();
      extractionTimer.stop();
      pane.unregister();
      suggestions.destroy();
      if (historyId) getHistoryStore().untrack(historyId);
      await viewer.clear();
    },
    get file() { return file; },
    getResult: () => inspectionResult,
    getState: () => cardState,
    getProgress: () => ({ ...progressSnapshot }),
  };
}

export function createMultiDocumentWorkflow({
  container,
  emptyState,
  statusElement,
  combinedExportButton,
  combinedXlsxExportButton,
  overallProgressContainer,
  overallProgressBar,
  overallProgressLabel,
  overallElapsedLabel,
  onDocumentInfo = () => {},
} = {}) {
  let cards = [];
  let selectionToken = 0;
  let queue = Promise.resolve();
  const overallElapsedTimer = createElapsedTimer(overallElapsedLabel);

  function refreshOverallProgress() {
    if (!cards.length) {
      if (overallProgressContainer) {
        overallProgressContainer.hidden = true;
        overallProgressContainer.classList.remove("is-active");
      }
      if (overallProgressBar) overallProgressBar.value = 0;
      if (overallProgressLabel) overallProgressLabel.textContent = "Menunggu dokumen";
      return;
    }
    if (overallProgressContainer) overallProgressContainer.hidden = false;
    if (overallProgressContainer) overallProgressContainer.classList.toggle(
      "is-active",
      cards.some((card) => card.getProgress().status === "processing" || card.getState() === "waiting"),
    );
    // A document that failed before its pages were known (could not be opened
    // or converted to PDF) has no pages to add up; it still counts as failed.
    const counted = cards.filter((card) => !(card.getState() === "failed" && !(Number(card.getProgress().total_pages) > 0)));
    const snapshots = counted.map((card) => card.getProgress());
    const aggregate = aggregatePageProgress(snapshots);
    const knownPageCounts = snapshots.filter((progress) => Number(progress.total_pages) > 0).length;
    const countsKnown = aggregate.counts_known;
    const failedDocuments = cards.filter((card) => card.getState() === "failed").length;
    const finishedDocuments = cards.filter((card) => ["completed", "needs_review", "failed"].includes(card.getState())).length;
    const terminal = finishedDocuments === cards.length;
    if (terminal) overallElapsedTimer.stop();
    if (!counted.length) {
      if (overallProgressBar) overallProgressBar.hidden = true;
      const message = `Semua dokumen gagal dibuka · ${failedDocuments} gagal`;
      if (overallProgressLabel) overallProgressLabel.textContent = message;
      statusElement.textContent = message;
      statusElement.className = "status-pill status-error";
      return;
    }
    if (!countsKnown) {
      if (overallProgressBar) overallProgressBar.hidden = true;
      if (overallProgressLabel) {
        overallProgressLabel.textContent = `Membaca PDF · ${knownPageCounts}/${cards.length} dokumen siap${failedDocuments ? ` · ${failedDocuments} gagal` : ""}`;
      }
      statusElement.textContent = `Membaca PDF · ${knownPageCounts}/${cards.length} dokumen siap${failedDocuments ? ` · ${failedDocuments} gagal` : ""}`;
      statusElement.className = failedDocuments ? "status-pill status-error" : "status-pill status-pending";
      return;
    }
    const totalPages = aggregate.total_pages;
    const completedPages = aggregate.completed_pages;
    const percentage = aggregate.percentage ?? 0;
    if (overallProgressBar) {
      overallProgressBar.hidden = false;
      overallProgressBar.value = percentage;
    }
    const active = cards.some((card) => card.getState() === "processing");
    const stage = snapshots.find((progress) => progress.status === "processing")?.phase;
    const stageLabel = stage === "validating_tables" ? "Memvalidasi tabel"
      : stage === "extracting_page" ? "Mengekstrak halaman"
        : stage === "ocr_inference" ? "Membaca OCR"
          : stage === "classifying_page" ? "Mengklasifikasikan halaman"
        : active ? "Membaca PDF" : "Menunggu";
    const reviewDocuments = cards.filter((card) => card.getState() === "needs_review").length;
    const suffix = failedDocuments
      ? ` · ${failedDocuments} gagal`
      : reviewDocuments
        ? ` · ${reviewDocuments} perlu ditinjau`
        : terminal ? " · Berhasil" : ` · ${stageLabel}`;
    const label = aggregate.progress_mode === "processing_work"
      ? `${percentage}% proses · ${completedPages}/${totalPages} halaman selesai${suffix}`
      : `${completedPages}/${totalPages} halaman · ${percentage}%${suffix}`;
    if (overallProgressLabel) overallProgressLabel.textContent = label;
    statusElement.textContent = `${finishedDocuments}/${cards.length} dokumen · ${label}`;
    statusElement.className = failedDocuments
      ? "status-pill status-error"
      : terminal ? "status-pill status-success" : "status-pill status-pending";
  }

  function refreshWorkflowStatus() {
    refreshCombinedExport();
    refreshOverallProgress();
  }

  function refreshCombinedExport() {
    const terminal = cards.length > 0 && cards.every((card) =>
      ["completed", "needs_review", "failed"].includes(card.getState())
    );
    const ready = terminal && cards.some((card) => card.getResult()?.pages?.some((page) =>
      (page.tables ?? []).some((table) => isSourceDataTable(table) && table?.rows?.length)
    ));
    if (combinedExportButton) combinedExportButton.disabled = !ready;
    if (combinedXlsxExportButton) combinedXlsxExportButton.disabled = !ready;
  }

  /** One sheet (or CSV) per document with all its tables, in upload order. */
  function getExportBook() {
    return buildExportBook({
      mode: "documents",
      documents: cards
        .filter((card) => card.getResult())
        .map((card) => ({
          name: card.file.name,
          status: card.getState(),
          pages: card.getResult()?.pages ?? [],
        })),
    });
  }

  async function exportCombined(button, format) {
    button.closest("details")?.removeAttribute("open");
    const book = getExportBook();
    button.disabled = true;
    statusElement.textContent = "Menyiapkan ekspor per dokumen…";
    try {
      const what = await downloadExportBook({
        book,
        format,
        baseName: "docuflow-hasil-per-dokumen",
        sourceName: `${book.sheets.length} dokumen`,
      });
      const failedWithoutResults = cards.filter((card) => card.getState() === "failed" && !card.getResult());
      statusElement.textContent = failedWithoutResults.length
        ? `${what} diunduh · ${failedWithoutResults.length} dokumen gagal tanpa hasil tabel`
        : `${what} diunduh (satu ${format === "csv" ? "file" : "sheet"} per dokumen).`;
    } catch (error) {
      statusElement.textContent = error?.message || "Ekspor gabungan gagal dibuat.";
    } finally {
      refreshCombinedExport();
    }
  }

  combinedExportButton?.addEventListener("click", () => exportCombined(combinedExportButton, "csv"));
  combinedXlsxExportButton?.addEventListener("click", () => exportCombined(combinedXlsxExportButton, "xlsx"));

  async function disposeCards() {
    overallElapsedTimer.stop();
    overallElapsedTimer.reset();
    const oldCards = cards;
    cards = [];
    queue = Promise.resolve();
    await Promise.all(oldCards.map((card) => card.clear().catch(() => {})));
    container.replaceChildren();
  }

  async function clear() {
    selectionToken++;
    await disposeCards();
    emptyState.hidden = false;
    statusElement.textContent = "Belum ada dokumen";
    statusElement.className = "status-pill status-pending";
    refreshWorkflowStatus();
    onDocumentInfo("Belum ada dokumen", "Pilih beberapa PDF untuk memulai · file diproses lokal");
  }

  /**
   * Open documents. ``append`` (v2.42, files dropped on the page) keeps the
   * documents that are open and adds the new ones below them.
   */
  async function handleFiles(fileList, { append = false } = {}) {
    const incoming = [...(fileList ?? [])];
    const pdfs = incoming.filter(isSupportedDocument);
    if (append && cards.length) {
      if (pdfs.length) await openCards(pdfs, selectionToken);
      return;
    }
    const token = ++selectionToken;

    await disposeCards();
    if (token !== selectionToken) return;
    refreshWorkflowStatus();

    if (!pdfs.length) {
      emptyState.hidden = false;
      statusElement.textContent = "Tidak ada dokumen terpilih";
      statusElement.className = "status-pill status-pending";
      refreshWorkflowStatus();
      onDocumentInfo("Belum ada dokumen", `Pilih ${SUPPORTED_FORMATS_TEXT}`);
      return;
    }

    emptyState.hidden = true;
    await openCards(pdfs, token);
  }

  async function openCards(files, token) {
    const total = cards.length + files.length;
    statusElement.textContent = `${total} dokumen dipilih`;
    statusElement.className = "status-pill status-pending";
    onDocumentInfo(`${total} dokumen dipilih`, `${total} kartu · diproses lokal`);

    // Documents added to a finished list are timed on their own.
    if (cards.every((card) => ["completed", "needs_review", "failed"].includes(card.getState()))) overallElapsedTimer.reset();
    const added = files.map((file, index) => createDocumentCard(file, cards.length + index, {
      onState: () => refreshWorkflowStatus(),
    }));
    cards = [...cards, ...added];
    overallElapsedTimer.start();
    refreshWorkflowStatus();
    const fragment = document.createDocumentFragment();
    added.forEach((card) => fragment.append(card.element));
    container.append(fragment);

    // Prepare each browser preview first so the overall page denominator is
    // known before backend extraction starts. Run at most two independent
    // document requests at once; the backend still serializes shared OCR-model
    // inference, avoiding duplicate model memory while allowing native work
    // and per-request setup to overlap.
    await Promise.all(added.map((card) => card.preparePreview({
      isCurrent: () => token === selectionToken,
    })));
    if (token !== selectionToken) return;

    // Added documents wait for the ones before them: still two at once.
    const before = queue;
    queue = (async () => {
      await before;
      if (token !== selectionToken) return;
      await runBounded(added, 2, async (card) => {
        if (token !== selectionToken) return;
        await card.processDocument({ isCurrent: () => token === selectionToken });
      });
    })();
    await queue;
  }

  return {
    handleFiles,
    clear,
    /** v2.42: what is open here, for a file drop: { count, busy } or null. */
    getOpenState: () => (cards.length ? {
      count: cards.length,
      busy: cards.some((card) => !["completed", "needs_review", "failed"].includes(card.getState())),
    } : null),
  };
}
