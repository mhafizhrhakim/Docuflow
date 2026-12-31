
import { createPdfViewer } from "./pdf-viewer.js";
import { convertDocumentToPdf, inspectPdfDocument } from "./api.js";
import {
  SUPPORTED_FORMATS_TEXT,
  describeSourceKind,
  ensurePdfFile,
  isSupportedDocument,
  needsConversion,
} from "./document-input.js";
import { isScanPage, pageHasNativeText, pageType } from "./page-classification.mjs";
import { buildExportBook, collectSelectedTables, copyTablesToClipboard, downloadExportBook, downloadLayoutXlsx, downloadTablesAsCsv, downloadTablesAsXlsx, renderDetectedTables, isSourceDataTable, notifyTableEdited } from "./extraction-table.js";
import { createHitungPanel } from "./hitung-panel.js";
import { continuedTables, findInPages, tableSource } from "./hitung-sources.js";
import { registerPane } from "./workspace-keys.js";
import { createElapsedTimer } from "./elapsed-timer.js";
import { addTableMaximizeButton } from "./table-maximize.js";
import { addTableZoom } from "./table-zoom.js";
import { getHistoryStore } from "./history-store.js";
import { createSuggestionPanel } from "./suggestion-panel.js";
import { createAreaSelector } from "./area-select.js";
import { createLineArranger } from "./line-arrange.js";
import { createPageLayout } from "./page-layout.js";
import { pagesNotShown } from "./page-filter.js";

const $ = (selector) => document.querySelector(selector);

export function createSinglePdfWorkflow({ onDocumentInfo = () => {}, onOpenInSnip = null } = {}) {
  const fileInput = $("#pdf-input");
  // v2.40: "✂ Buka di Snip" hands the finished document to the Snip tab.
  const openInSnipButton = $("#open-in-snip-button");
  const documentName = $("#document-name");
  const documentMeta = $("#document-meta");
  const classificationStatus = $("#classification-status");
  const documentBar = $(".document-bar");
  const singleProgress = $("#single-progress");
  const singleProgressPhase = $("#single-progress-phase");
  const singleProgressPercent = $("#single-progress-percent");
  const singleProgressElapsed = $("#single-progress-elapsed");
  const singleProgressBar = $("#single-progress-bar");
  const extractionTimer = createElapsedTimer(singleProgressElapsed);


  const digitalSubtitle = $("#digital-subtitle");
  const digitalPageBadge = $("#digital-page-badge");
  const digitalEmpty = $("#digital-empty");
  const digitalCanvas = $("#pdf-canvas");
  const digitalTableContainer = $("#digital-table-container");
  const digitalTableSubtitle = $("#digital-table-subtitle");
  const digitalTableFooter = $("#digital-table-footer");

  const scanSubtitle = $("#scan-subtitle");
  const scanPageBadge = $("#scan-page-badge");
  const scanEmpty = $("#scan-empty");
  const scanCanvas = $("#scan-pdf-canvas");
  const scanTableContainer = $("#scan-table-container");
  const scanTableSubtitle = $("#scan-table-subtitle");
  const scanTableFooter = $("#scan-table-footer");
  const digitalCopyButton = $("#digital-copy-button");
  for (const kind of ["digital", "scan"]) {
    const panel = document.querySelector(`.extraction-card[data-page-kind="${kind}"]`);
    const actions = panel?.querySelector(".table-actions");
    if (panel && actions) {
      addTableMaximizeButton(panel, actions, {
        label: `tabel halaman ${kind === "scan" ? "scan" : "digital"}`,
        companion: () => document.querySelector(`.preview-card[data-page-kind="${kind}"]`),
      });
      addTableZoom({
        panel,
        container: kind === "scan" ? scanTableContainer : digitalTableContainer,
        footer: kind === "scan" ? scanTableFooter : digitalTableFooter,
      });
    }
  }
  const digitalExportButton = $("#digital-export-button");
  const digitalXlsxButton = $("#digital-xlsx-button");
  const documentXlsxExportButton = $("#document-xlsx-export-button");
  const documentCsvExportButton = $("#document-csv-export-button");
  const documentExportStatus = $("#document-export-status");
  const scanCopyButton = $("#scan-copy-button");
  const scanExportButton = $("#scan-export-button");
  const scanXlsxButton = $("#scan-xlsx-button");
  const digitalCopySelectedButton = $("#digital-copy-selected-button");
  const digitalXlsxSelectedButton = $("#digital-xlsx-selected-button");
  const scanCopySelectedButton = $("#scan-copy-selected-button");
  const scanXlsxSelectedButton = $("#scan-xlsx-selected-button");
  const digitalSearch = $("#digital-search");
  const scanSearch = $("#scan-search");

  const digitalViewerContainer = $("#pdf-viewer-container");
  const scanViewerContainer = $("#scan-pdf-viewer-container");

  const digitalStatus = $("#pdf-viewer-status");
  const scanStatus = $("#scan-pdf-viewer-status");

  const digitalPageInput = $("#pdf-page-input");
  const digitalPageTotal = $("#pdf-page-total");
  const digitalZoomLabel = $("#pdf-zoom-label");
  const digitalFitButton = $("#pdf-fit-button");

  const scanPageInput = $("#scan-pdf-page-input");
  const scanPageTotal = $("#scan-pdf-page-total");
  const scanZoomLabel = $("#scan-pdf-zoom-label");
  const scanFitButton = $("#scan-pdf-fit-button");

  let selectedFile = null;
  // v2.23 "Digital / Scan" mode: "digital" skips OCR entirely, "scan" shows
  // only scanned pages; "all" is the normal Single PDF view.
  let pageFilter = "all";
  let lastSource = null;
  let selectionToken = 0;
  // v2.38 "Pilih area tabel", one per panel; set once the viewers exist.
  let digitalArea = null;
  let scanArea = null;
  let digitalLines = null;
  let scanLines = null;
  // v2.47 "Atas–bawah"; set once the panels exist.
  let pageLayout = null;
  let analysisAbortController = null;

  let analysisResult = null;
  let analysisState = "not_started";
  let analysisError = null;
  let latestSingleProgress = null;

  function updateProgress(progress, { active = false } = {}) {
    latestSingleProgress = progress;
    if (!progress) {
      extractionTimer.reset();
      singleProgress.hidden = true;
      singleProgress.classList.remove("is-active");
      singleProgressPhase.textContent = "Menunggu";
      singleProgressPercent.textContent = "—";
      singleProgressBar.value = 0;
      singleProgress.removeAttribute("data-state");
      return;
    }

    if (active) extractionTimer.start();
    else if (["completed", "partial_failure", "failed"].includes(progress.phase)
      || ["completed", "partial_failure", "failed"].includes(progress.status)) {
      extractionTimer.stop();
    }

    singleProgress.hidden = false;
    singleProgress.classList.toggle("is-active", active);
    const total = Number(progress.total_pages);
    const completed = Number(progress.completed_pages) || 0;
    const reportedPercentage = Number(progress.progress_percent);
    const percentage = Number.isFinite(reportedPercentage)
      ? Math.max(0, Math.min(100, Math.floor(reportedPercentage)))
      : Number.isFinite(total) && total > 0
        ? Math.min(100, Math.floor((completed / total) * 100))
        : 0;
    singleProgressBar.value = percentage;
    singleProgressPercent.textContent = `${percentage}%`;
    singleProgress.dataset.state = progress.status || "processing";

    const phase = progress.phase;
    if (phase === "queued") {
      const position = Number(progress.queue_position);
      singleProgressPhase.textContent = Number.isInteger(position) && position > 0
        ? `Menunggu giliran ekstraksi · antrean ke-${position}`
        : "Menunggu giliran ekstraksi";
    } else if (phase === "converting_document") {
      singleProgressPhase.textContent = progress.message || "Mengubah dokumen ke PDF";
    } else if (phase === "uploading_pdf") {
      singleProgressPhase.textContent = "Mengirim PDF ke backend";
    } else if (phase === "reading_pdf") {
      singleProgressPhase.textContent = "Membaca struktur PDF";
    } else if (phase === "classifying_page") {
      const page = Number(progress.current_page);
      singleProgressPhase.textContent = Number.isInteger(page) && total > 0
        ? `Mengklasifikasikan halaman ${page} dari ${total}`
        : "Mengklasifikasikan halaman";
    } else if (phase === "native_analysis") {
      const page = Number(progress.current_page);
      singleProgressPhase.textContent = Number.isInteger(page) && total > 0
        ? `Menganalisis struktur halaman digital ${page} dari ${total}`
        : "Menganalisis struktur halaman digital";
    } else if (phase === "preparing_ocr") {
      const page = Number(progress.current_page);
      singleProgressPhase.textContent = Number.isInteger(page) && total > 0
        ? `Menyiapkan halaman scan ${page} dari ${total} untuk OCR`
        : "Menyiapkan halaman scan untuk OCR";
    } else if (phase === "ocr_inference") {
      const page = Number(progress.current_page);
      const pageText = Number.isInteger(page) && total > 0 ? ` ${page} dari ${total}` : "";
      const ocrDone = Number(progress.ocr_pages_processed);
      const ocrTotal = Number(progress.ocr_pages_total);
      const ocrText = Number.isFinite(ocrDone) && Number.isFinite(ocrTotal) && ocrTotal > 0
        ? ` · OCR ${ocrDone}/${ocrTotal} halaman diproses`
        : "";
      const failedText = Number(progress.failed_pages) > 0
        ? ` · ${Number(progress.failed_pages)} gagal`
        : "";
      singleProgressPhase.textContent = `Membaca halaman OCR${pageText}${ocrText}${failedText}`;
    } else if (phase === "reconstructing_tables") {
      singleProgressPhase.textContent = "Menyusun tabel dari hasil halaman";
    } else if (phase === "extracting_page") {
      const page = Number(progress.current_page);
      const pageText = Number.isInteger(page) && total > 0
        ? ` · halaman ${page} dari ${total}`
        : "";
      singleProgressPhase.textContent = `Mengekstrak tabel${pageText}`;
    } else if (phase === "validating_tables") {
      singleProgressPhase.textContent = "Memvalidasi hasil";
    } else if (phase === "completed") {
      singleProgressBar.value = 100;
      singleProgressPercent.textContent = "100%";
      singleProgressPhase.textContent = "Selesai";
      // v2.34: the status pill reports the result; the bar steps aside.
      singleProgress.hidden = true;
    } else if (phase === "partial_failure") {
      singleProgressBar.value = 100;
      singleProgressPercent.textContent = "100%";
      singleProgressPhase.textContent = `Selesai · ${progress.failed_pages || 0} halaman perlu diperiksa`;
    } else if (phase === "failed" && progress.status === "partial_failure") {
      singleProgressBar.value = 100;
      singleProgressPercent.textContent = "100%";
      singleProgressPhase.textContent = `Selesai · ${progress.failed_pages || 0} halaman perlu diperiksa`;
    } else if (phase === "failed") {
      singleProgressPhase.textContent = "Gagal · " + (progress.message || "analisis tidak selesai");
    }
  }

  let allPages = [];
  let historyId = null;
  let digitalPages = [];
  let scanPages = [];
  let otherPages = [];

  let activeDigitalPage = 0;
  let activeScanPage = 0;
  let focusedPage = 0;
  const rowSelectionState = new Map();

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function getPageResult(pageNumber) {
    return allPages.find((page) => page.page_number === pageNumber) ?? null;
  }

  function pageTypeLabel(page) {
    const type = pageType(page);

    if (type === "digital") {
      return page.source_candidate === "mixed_candidate"
        ? "Teks tersedia · gambar juga ada"
        : "Teks dapat diekstrak";
    }

    if (type === "scan") {
      if (page.ocr_applied) return "Scan · hasil OCR";
      if (page.table_extraction_status === "ocr_failed") return "Scan · OCR gagal";
      if (page.table_extraction_status === "rotated_page") return "Scan · halaman terputar";
      if (page.source_candidate === "scan_with_text_layer") {
        return "Scan · teks bawaan diabaikan, dibaca ulang dengan OCR";
      }
      return "Scan · OCR sedang berjalan";
    }

    return "Belum dapat diklasifikasikan";
  }

  function setClassificationMessage(message, state = "pending") {
    classificationStatus.textContent = message;
    classificationStatus.className = `status-pill status-${["error", "success", "warning"].includes(state) ? state : "pending"}`;
  }

  function showPanelMessage(container, message) {
    if (!container) return;

    const element = document.createElement("div");
    element.className = "extraction-empty-state";
    element.setAttribute("role", "status");
    element.textContent = message;

    container.replaceChildren(element);
  }

  function clearTablePanel(container, subtitle, footer, message) {
    showPanelMessage(container, message);

    if (subtitle) subtitle.textContent = analysisState === "complete" ? "Tidak ada tabel untuk ditampilkan" : "Belum dianalisis";
    if (footer) footer.textContent = message;
  }

  function getTableSummary(page) {
    if (!page) return "Hasil ekstraksi belum tersedia";

    switch (page.table_extraction_status) {
      case "table_found": {
        const tables = Array.isArray(page.tables) ? page.tables : [];
        const sourceTables = tables.filter(isSourceDataTable);
        const sourceTableCount = sourceTables.length;
        const rowCount = sourceTables.reduce(
          (total, table) => total + (Number(table.row_count) || table.rows?.length || 0),
          0,
        );

        return `${sourceTableCount} tabel · ${rowCount} baris`;
      }

      case "no_table_detected":
        return "Tidak ada tabel terdeteksi";

      case "ocr_pending":
      case "ocr_processing":
        return "OCR sedang berjalan";

      case "ocr_failed":
        return "OCR gagal";

      case "rotated_page":
        return "Halaman terputar";

      case "blank_page":
        return "Halaman kosong";

      case "awaiting_ocr":
        return "Menunggu OCR";

      case "detection_error":
      case "extraction_error":
        return "Deteksi tabel gagal";

      case "not_processed":
      default:
        return "Belum dianalisis";
    }
  }

  /** Results can be shown: the full result, or the digital pages published early (v2.23). */
  function resultVisible() {
    return analysisState === "complete" || analysisState === "partial";
  }

  /**
   * Digital pages finished while the scan pages are still being read: show
   * them at once. The full result replaces this view when it arrives.
   */
  async function showPartialResult(partial, token, previewPromise) {
    const pages = Array.isArray(partial?.pages) ? partial.pages : [];
    if (!pages.length || token !== selectionToken || analysisState !== "analyzing") return;
    await previewPromise;
    if (token !== selectionToken || analysisState !== "analyzing") return;
    const pendingScan = pages.filter((page) => page.table_extraction_status === "ocr_processing").map((page) => page.page_number);
    allPages = pages;
    scanPages = pages.filter((page) => isScanPage(page)).map((page) => page.page_number);
    digitalPages = pages
      .filter((page) => pageHasNativeText(page) && !scanPages.includes(page.page_number))
      .map((page) => page.page_number);
    otherPages = pages
      .map((page) => page.page_number)
      .filter((number) => !digitalPages.includes(number) && !scanPages.includes(number));
    if (!digitalPages.length) return;
    analysisState = "partial";
    updateClassificationCounts();
    await digitalViewer.setNavigationPages(digitalPages);
    if (token !== selectionToken || analysisState !== "partial") return;
    digitalEmpty.hidden = true;
    digitalCanvas.hidden = false;
    renderDigitalPanel();
    digitalStatus.textContent = `${digitalPages.length} halaman digital siap diperiksa.`;
    pageLayout?.setCounts({ digital: digitalPages.length, scan: Math.max(scanPages.length, pendingScan.length) });
    scanStatus.textContent = pendingScan.length
      ? `${pendingScan.length} halaman scan sedang dibaca (OCR); hasilnya muncul otomatis.`
      : scanStatus.textContent;
  }

  function renderTableForPage({
    page,
    pageNumber,
    container,
    subtitle,
    footer,
    sourceName,
    searchInput,
    viewer,
  }) {
    if (analysisState === "analyzing") {
      showPanelMessage(container, "Analisis PDF sedang berjalan...");
      subtitle.textContent = `Halaman ${pageNumber} · sedang dianalisis`;
      footer.textContent = "Menunggu hasil analisis backend.";
      return;
    }

    if (analysisState === "failed") {
      showPanelMessage(
        container,
        analysisError || "Analisis PDF gagal.",
      );
      subtitle.textContent = `Halaman ${pageNumber} · analisis gagal`;
      footer.textContent = analysisError || "Analisis PDF gagal.";
      return;
    }

    if (analysisState === "partial" && (!page || page.table_extraction_status === "ocr_processing")) {
      showPanelMessage(container, "Halaman scan ini sedang dibaca (OCR). Hasilnya muncul otomatis begitu selesai.");
      subtitle.textContent = `Halaman ${pageNumber} · sedang dibaca OCR`;
      footer.textContent = "Hasil halaman digital sudah bisa diperiksa sambil menunggu.";
      return;
    }

    if (!resultVisible() || !page) {
      showPanelMessage(container, "Hasil ekstraksi belum tersedia.");
      subtitle.textContent = `Halaman ${pageNumber} · belum dianalisis`;
      footer.textContent = "Belum ada hasil analisis untuk halaman ini.";
      return;
    }

    const isScan = container === scanTableContainer;
    const area = isScan ? scanArea : digitalArea;
    if (area?.isActive()) {
      area.paint();
      subtitle.textContent = `Halaman PDF ${pageNumber} · pratinjau area pilihan`;
      return;
    }
    const lines = isScan ? scanLines : digitalLines;
    if (lines?.isActive()) {
      lines.paint();
      subtitle.textContent = `Halaman PDF ${pageNumber} · mengatur garis tabel`;
      return;
    }

    renderDetectedTables({
      container,
      tables: page.tables ?? [],
      infoBoxes: page.document_info_boxes ?? [],
      pageReviewIssues: page.page_review_issues ?? [],
      status: page.table_extraction_status,
      pageNumber,
      sourceName,
      searchText: searchInput?.value ?? "",
      selectionState: rowSelectionState,
      suggestions: isScan ? scanSuggestions : null,
      onLocateSource: (location) => viewer?.highlightSource(location),
      onTablesChanged: () => (isScan ? renderScanPanel() : renderDigitalPanel()),
      emptyAction: area ? { onClick: () => area.start() } : null,
      onRetakeTable: area ? (table) => area.start({ replaceTable: table }) : null,
      onArrangeTable: lines ? (table) => lines.start(table) : null,
      subtitle: null,
      footer,
    });

    if (page.table_extraction_status === "ocr_failed" && page.ocr_error) {
      footer.textContent = `OCR gagal: ${page.ocr_error}`;
    } else if (page.table_extraction_status === "rotated_page" && page.ocr_error) {
      footer.textContent = page.ocr_error;
    }

    subtitle.textContent =
      `Halaman PDF ${pageNumber} · ${getTableSummary(page)}`;
  }

  function renderDigitalPanel() {
    if (selectedFile && activeDigitalPage < 1 && analysisState === "complete" && digitalPages.length > 0) {
      // v2.33: same guard as the scan panel.
      const shown = digitalViewer.getCurrentPage();
      activeDigitalPage = digitalPages.includes(shown) ? shown : digitalPages[0];
      if (digitalViewer.getPageCount() > 0 && shown !== activeDigitalPage) void digitalViewer.goToPage(activeDigitalPage);
    }
    if (!selectedFile || activeDigitalPage < 1) {
      digitalPageBadge.textContent = "Belum tersedia";
      digitalCopyButton.disabled = true;
      digitalExportButton.disabled = true;
      digitalXlsxButton.disabled = true;
      digitalSearch.disabled = true;
      refreshSelectionButtons("digital");
      digitalArea?.refresh();
      digitalSubtitle.textContent = analysisState === "complete" ? "Tidak ada halaman digital" : "Belum ada halaman untuk ditampilkan";

      if (analysisState === "complete") {
        digitalEmpty.hidden = false;
        digitalCanvas.hidden = true;
        digitalEmpty.querySelector("strong").textContent =
          "Tidak ada halaman digital";
        digitalEmpty.querySelector("p").textContent =
          "Tidak ditemukan halaman dengan teks yang dapat diekstrak langsung.";

        clearTablePanel(
          digitalTableContainer,
          digitalTableSubtitle,
          digitalTableFooter,
          "Tidak ada halaman dalam kelompok digital.",
        );
      }

      return;
    }

    const page = getPageResult(activeDigitalPage);

    if (!page) return;

    if (digitalViewer.getPageCount() > 0) {
      digitalEmpty.hidden = true;
      digitalCanvas.hidden = false;
    }

    digitalPageBadge.textContent = pageTypeLabel(page);
    digitalSubtitle.textContent =
      `Halaman PDF ${activeDigitalPage} dari ${documentPageCount()}`;

    const digitalTables = (page.tables ?? []).filter(isSourceDataTable);
    digitalCopyButton.disabled = digitalTables.length === 0;
    digitalExportButton.disabled = digitalTables.length === 0;
    digitalXlsxButton.disabled = digitalTables.length === 0;
    digitalSearch.disabled = !resultVisible() || digitalTables.length === 0;

    renderTableForPage({
      page,
      pageNumber: activeDigitalPage,
      container: digitalTableContainer,
      subtitle: digitalTableSubtitle,
      footer: digitalTableFooter,
      sourceName: selectedFile.name,
      searchInput: digitalSearch,
      viewer: digitalViewer,
    });
    refreshSelectionButtons("digital");
    digitalArea?.refresh();
  }

  function renderScanPanel() {
    if (selectedFile && activeScanPage < 1 && analysisState === "complete" && scanPages.length > 0) {
      // v2.33: the scan group has pages, so "no scan pages" must never show.
      // A preview event can arrive with no page (the viewer still held the
      // previous file); take the group's first page instead.
      const shown = scanViewer.getCurrentPage();
      activeScanPage = scanPages.includes(shown) ? shown : scanPages[0];
      if (scanViewer.getPageCount() > 0 && shown !== activeScanPage) void scanViewer.goToPage(activeScanPage);
    }
    if (!selectedFile || activeScanPage < 1) {
      scanPageBadge.textContent = "Belum tersedia";
      scanCopyButton.disabled = true;
      scanExportButton.disabled = true;
      scanXlsxButton.disabled = true;
      scanSearch.disabled = true;
      refreshSelectionButtons("scan");
      scanArea?.refresh();
      scanSubtitle.textContent = analysisState === "complete" ? "Tidak ada halaman scan" : "Belum ada halaman scan untuk ditampilkan";

      if (analysisState === "complete") {
        scanEmpty.hidden = false;
        scanCanvas.hidden = true;

        scanEmpty.querySelector("strong").textContent =
          "Tidak ada halaman scan teridentifikasi";
        scanEmpty.querySelector("p").textContent =
          "Semua halaman yang memiliki teks tersedia di kelompok digital, atau tidak ada gambar scan yang terdeteksi.";

        clearTablePanel(
          scanTableContainer,
          scanTableSubtitle,
          scanTableFooter,
          "Tidak ada halaman scan dalam dokumen ini.",
        );

        scanStatus.textContent = "Tidak ada halaman scan yang perlu ditinjau.";
      }

      return;
    }

    const page = getPageResult(activeScanPage);

    if (!page) return;

    if (scanViewer.getPageCount() > 0) {
      // The preview shows this page: its empty notice cannot stay on top.
      scanEmpty.hidden = true;
      scanCanvas.hidden = false;
    }

    scanPageBadge.textContent = pageTypeLabel(page);
    scanSubtitle.textContent =
      `Halaman PDF ${activeScanPage} · urutan scan ${
        scanViewer.getNavigationPages().indexOf(activeScanPage) + 1
      } dari ${scanPages.length}`;

    const scanTables = (page.tables ?? []).filter(isSourceDataTable);
    scanCopyButton.disabled = scanTables.length === 0;
    scanExportButton.disabled = scanTables.length === 0;
    scanXlsxButton.disabled = scanTables.length === 0;
    scanSearch.disabled = !resultVisible() || scanTables.length === 0;

    renderTableForPage({
      page,
      pageNumber: activeScanPage,
      container: scanTableContainer,
      subtitle: scanTableSubtitle,
      footer: scanTableFooter,
      sourceName: selectedFile.name,
      searchInput: scanSearch,
      viewer: scanViewer,
    });
    refreshSelectionButtons("scan");
    scanArea?.refresh();

    if (
      page.table_extraction_status === "awaiting_ocr"
      || page.table_extraction_status === "ocr_pending"
    ) {
      scanStatus.textContent =
        `OCR halaman PDF ${activeScanPage} sedang berjalan...`;
    } else if (page.table_extraction_status === "ocr_failed") {
      scanStatus.textContent =
        `OCR gagal: ${page.ocr_error || "penyebab tidak diketahui"}`;
    } else if (page.table_extraction_status === "rotated_page") {
      scanStatus.textContent = page.ocr_error || "Halaman terputar 90°: putar lalu upload ulang.";
    } else if (page.table_extraction_status === "blank_page") {
      scanStatus.textContent = `Halaman kosong · PDF halaman ${activeScanPage}`;
    } else {
      scanStatus.textContent =
        `Preview halaman scan · PDF halaman ${activeScanPage}`;
    }
  }

  function updateActivePageChip() {
    // v2.34: page chips were removed; each preview navigates its own group.
  }

  function updateClassificationCounts() {
    // Shown in the status pill once the analysis is done.
  }

  /** All pages of the document, also those "Digital / Scan" leaves out. */
  function documentPageCount() {
    return Math.max(Number(analysisResult?.page_count) || 0, analysisResult?.pages?.length ?? 0, allPages.length);
  }

  function pageCountSummary() {
    if (pageFilter !== "all") {
      const total = documentPageCount();
      return allPages.length === total ? `${total} hal, ${pageFilter} semua`
        : `${allPages.length} dari ${total} hal, hanya ${pageFilter}`;
    }
    const parts = [`${digitalPages.length} digital`, `${scanPages.length} scan`];
    if (otherPages.length) parts.push(`${otherPages.length} lainnya`);
    return `${allPages.length} hal (${parts.join(", ")})`;
  }

  function updateSequenceInput({
    page,
    sequencePage,
    navigationCount,
    input,
    totalLabel,
  }) {
    if (!page || !sequencePage || navigationCount < 1) {
      input.value = "1";
      input.max = "1";
      input.disabled = true;
      totalLabel.textContent = "/ —";
      return;
    }

    input.value = String(sequencePage);
    input.max = String(navigationCount);
    input.disabled = false;
    totalLabel.textContent = `/ ${navigationCount}`;
  }

  const digitalViewer = createPdfViewer({
    canvas: digitalCanvas,
    container: digitalViewerContainer,

    // Page numbering is set from the sequence of digital pages below.
    pageLabel: {
      set textContent(_value) {},
    },

    prevButton: $("#pdf-prev"),
    nextButton: $("#pdf-next"),
    firstButton: $("#pdf-first"),
    lastButton: $("#pdf-last"),
    zoomInButton: $("#pdf-zoom-in"),
    zoomOutButton: $("#pdf-zoom-out"),
    fitButton: digitalFitButton,

    onStatus: (message) => {
      digitalStatus.textContent = message;
    },

    onPageChange: ({ page, sequencePage, navigationCount }) => {
      digitalArea?.syncPage(page);
      digitalLines?.syncPage(page);
      if (!page) {
        activeDigitalPage = 0;
        updateSequenceInput({
          page: null,
          sequencePage: null,
          navigationCount: 0,
          input: digitalPageInput,
          totalLabel: digitalPageTotal,
        });
        renderDigitalPanel();
        return;
      }

      activeDigitalPage = page;
      focusedPage = page;

      updateSequenceInput({
        page,
        sequencePage,
        navigationCount,
        input: digitalPageInput,
        totalLabel: digitalPageTotal,
      });

      updateActivePageChip();
      renderDigitalPanel();
    },

    onZoomChange: (zoom) => {
      digitalZoomLabel.textContent = `${zoom}%`;
    },
  });

  const scanViewer = createPdfViewer({
    canvas: scanCanvas,
    container: scanViewerContainer,

    pageLabel: {
      set textContent(_value) {},
    },

    prevButton: $("#scan-pdf-prev"),
    nextButton: $("#scan-pdf-next"),
    firstButton: $("#scan-pdf-first"),
    lastButton: $("#scan-pdf-last"),
    zoomInButton: $("#scan-pdf-zoom-in"),
    zoomOutButton: $("#scan-pdf-zoom-out"),
    fitButton: scanFitButton,

    onStatus: (message) => {
      scanStatus.textContent = message;
    },

    onPageChange: ({ page, sequencePage, navigationCount }) => {
      scanArea?.syncPage(page);
      scanLines?.syncPage(page);
      if (!page) {
        activeScanPage = 0;
        updateSequenceInput({
          page: null,
          sequencePage: null,
          navigationCount: 0,
          input: scanPageInput,
          totalLabel: scanPageTotal,
        });
        renderScanPanel();
        return;
      }

      activeScanPage = page;
      focusedPage = page;

      updateSequenceInput({
        page,
        sequencePage,
        navigationCount,
        input: scanPageInput,
        totalLabel: scanPageTotal,
      });

      updateActivePageChip();
      renderScanPanel();
    },

    onZoomChange: (zoom) => {
      scanZoomLabel.textContent = `${zoom}%`;
    },
  });

  // v2.41 🧮 Hitung: one set of labels and checks per document, shared by
  // the digital and the scan panel; the box shows in the panel it was opened from.
  const hitungButtons = { digital: $("#digital-hitung-button"), scan: $("#scan-hitung-button") };
  const hitungHosts = { digital: $("#digital-hitung-host"), scan: $("#scan-hitung-host") };
  const hitungTables = tableSource({
    find: (key) => findInPages(analysisResult?.pages ?? allPages, key),
    // v2.42: a table continued on the next pages is labelled as one column.
    siblings: (key) => continuedTables(analysisResult?.pages ?? allPages, key),
    scopes: () => [digitalTableContainer, scanTableContainer],
    // v2.46: a value corrected in Hitung shows in the table right away.
    onEdited: () => {
      notifyTableEdited();
      if (digitalPages.length) renderDigitalPanel();
      if (scanPages.length) renderScanPanel();
    },
  });
  const hitung = createHitungPanel({
    ...hitungTables,
    scopes: () => [digitalTableContainer, scanTableContainer],
    setMarks: (marks) => {
      digitalViewer.setMarks(marks);
      scanViewer.setMarks(marks);
    },
    locate: (location) => {
      const onScan = scanPages.includes(Number(location?.pageNumber));
      if (location?.pageNumber) pageLayout?.show(onScan ? "scan" : "digital");
      void (onScan ? scanViewer : digitalViewer).highlightSource(location);
    },
    load: () => analysisResult?.hitung ?? null,
    save: (state) => {
      if (!analysisResult) return;
      analysisResult.hitung = state;
      notifyTableEdited();
    },
  });

  function refreshHitungButtons() {
    const ready = analysisState === "complete";
    // While Hitung is open its panel takes the full width (the extra
    // "A × B" and "Cek" columns need the room); the other panel goes below.
    const grid = digitalTableContainer.closest(".extraction-grid");
    const openKind = Object.keys(hitungHosts).find((kind) => hitung.isActive() && hitung.hostIs(hitungHosts[kind]));
    grid?.classList.toggle("is-hitung-wide", Boolean(openKind));
    grid?.querySelectorAll(".extraction-card").forEach((card) => card.classList.toggle("is-hitung-first", card.dataset.pageKind === openKind));
    Object.entries(hitungButtons).forEach(([kind, button]) => {
      if (!button) return;
      const pages = kind === "scan" ? scanPages : digitalPages;
      button.disabled = !ready || !pages.length;
      const on = hitung.isActive() && hitung.hostIs(hitungHosts[kind]);
      button.classList.toggle("is-on", on);
      button.setAttribute("aria-pressed", String(on));
      const count = hitung.count();
      button.replaceChildren("🧮 Hitung");
      if (count && !button.disabled) {
        const chip = document.createElement("span");
        chip.className = "hitung-count";
        chip.textContent = String(count);
        button.append(chip);
      }
    });
  }
  hitung.onChange(refreshHitungButtons);

  // v2.47: one kind of page at a time; Hitung and the keys go along with it.
  pageLayout = createPageLayout({
    root: $("#single-workflow"),
    switcher: $("#layout-switch"),
    tabs: $("#view-tabs"),
    tables: { digital: digitalTableContainer, scan: scanTableContainer },
    onView: (view) => {
      if (!view || analysisState !== "complete") return;
      const pages = view === "scan" ? scanPages : digitalPages;
      if (!pages.length) return;
      focusedPage = (view === "scan" ? activeScanPage : activeDigitalPage) || pages[0];
      (view === "scan" ? scanPane : digitalPane).activate();
      if (hitung.isActive() && !hitung.hostIs(hitungHosts[view])) hitung.toggle(hitungHosts[view]);
    },
  });

  const filterNote = $("#page-filter-note");
  const filterButton = filterNote?.querySelector("button");
  filterButton?.addEventListener("click", () => {
    document.querySelector(`input[name="page-filter"][value="${filterButton.dataset.kind}"]`)?.click();
  });

  /** v2.47: say which pages of the document "Digital / Scan" leaves out. */
  function refreshFilterNote() {
    if (!filterNote) return;
    const note = analysisState === "complete" && pageFilter !== "all"
      ? pagesNotShown(analysisResult?.pages ?? [], pageFilter) : null;
    filterNote.hidden = !note;
    if (!note) return;
    filterNote.classList.toggle("is-empty", note.empty);
    filterNote.querySelector("span").textContent = note.text;
    filterButton.hidden = !note.button;
    filterButton.textContent = note.button ?? "";
    filterButton.dataset.kind = note.kind;
  }

  // v2.42: "Sertakan hasil Hitung" in the Excel menus, one choice for all of them.
  let includeHitung = true;
  const hitungExportOptions = ["#digital-hitung-export-option", "#scan-hitung-export-option", "#document-hitung-export-option"]
    .map((selector) => $(selector)).filter(Boolean);
  function refreshHitungExportOptions() {
    const count = hitung.count();
    const titles = [...new Set(hitung.rowCheckTitles())];
    const detail = titles.length
      ? `kolom ${titles.slice(0, 2).join(", ")}, Cek, Selisih di samping tabel, plus sheet Pengecekan (${count} cek)`
      : `sheet Pengecekan berisi rumus (${count} cek)`;
    hitungExportOptions.forEach((option) => {
      option.hidden = count === 0;
      const box = option.querySelector("input");
      if (box) box.checked = includeHitung;
      const small = option.querySelector("small");
      if (small) small.textContent = detail;
    });
  }
  hitungExportOptions.forEach((option) => {
    option.querySelector("input")?.addEventListener("change", (event) => {
      includeHitung = event.currentTarget.checked;
      refreshHitungExportOptions();
    });
  });
  hitung.onChange(refreshHitungExportOptions);
  const hitungChecksForExport = () => (includeHitung && hitung.count() ? hitung.exportChecks() : []);
  Object.entries(hitungButtons).forEach(([kind, button]) => {
    button?.addEventListener("click", () => hitung.toggle(hitungHosts[kind]));
  });

  function resetHitung(saved = null) {
    if (hitung.isActive()) hitung.close();
    hitung.reset(saved);
    refreshHitungButtons();
    refreshHitungExportOptions();
  }

  // v2.36: "Saran (n)" — only scan pages are read by OCR, so only the scan
  // table gets suggestions; digital pages still count as evidence.
  const scanCard = document.querySelector('.extraction-card[data-page-kind="scan"]');
  const scanSuggestions = createSuggestionPanel({
    actions: scanCard.querySelector(".table-actions"),
    before: scanCard.querySelector(".table-actions .table-copy-menu"),
    panelBefore: scanTableContainer,
    getPages: () => (analysisState === "complete" ? allPages : []),
    showPage: async (pageNumber) => {
      if (!pageNumber || pageNumber === activeScanPage) return;
      if (scanViewer.getPageCount() > 0) await scanViewer.goToPage(pageNumber);
      if (activeScanPage !== pageNumber) {
        activeScanPage = pageNumber;
        renderScanPanel();
      }
    },
    rerender: () => renderScanPanel(),
    tableRoot: () => scanTableContainer,
    label: "halaman scan",
  });

  // v2.38: "Pilih area tabel" on each preview.
  const areaContext = (pageNumber) => {
    // Only on the full result: a partial one is replaced when OCR finishes.
    if (!selectedFile || analysisState !== "complete" || pageNumber < 1) return null;
    const page = getPageResult(pageNumber);
    return page ? { page, pageNumber, sourceName: selectedFile.name } : null;
  };
  const digitalAreaButton = $("#pdf-area-button");
  digitalArea = createAreaSelector({
    viewer: digitalViewer,
    button: digitalAreaButton,
    toolbar: digitalAreaButton?.closest(".viewer-toolbar"),
    tableContainer: digitalTableContainer,
    getContext: () => (digitalLines?.isActive() ? null : areaContext(activeDigitalPage)),
    onExit: () => renderDigitalPanel(),
  });
  // v2.43: "Atur garis" for a table of that page. One of the two at a time.
  digitalLines = createLineArranger({
    viewer: digitalViewer,
    toolbar: digitalAreaButton?.closest(".viewer-toolbar"),
    tableContainer: digitalTableContainer,
    getContext: () => (digitalArea.isActive() ? null : areaContext(activeDigitalPage)),
    onExit: () => renderDigitalPanel(),
    onToggle: () => { digitalArea.refresh(); if (digitalLines.isActive()) renderDigitalPanel(); },
  });
  const scanAreaButton = $("#scan-pdf-area-button");
  scanArea = createAreaSelector({
    viewer: scanViewer,
    button: scanAreaButton,
    toolbar: scanAreaButton?.closest(".viewer-toolbar"),
    tableContainer: scanTableContainer,
    getContext: () => (scanLines?.isActive() ? null : areaContext(activeScanPage)),
    onExit: () => renderScanPanel(),
  });
  scanLines = createLineArranger({
    viewer: scanViewer,
    toolbar: scanAreaButton?.closest(".viewer-toolbar"),
    tableContainer: scanTableContainer,
    getContext: () => (scanArea.isActive() ? null : areaContext(activeScanPage)),
    onExit: () => renderScanPanel(),
    onToggle: () => { scanArea.refresh(); if (scanLines.isActive()) renderScanPanel(); },
  });

  function resetUi() {
    analysisAbortController?.abort();
    analysisAbortController = null;
    updateProgress(null);
    selectedFile = null;
    analysisResult = null;
    analysisState = "not_started";
    analysisError = null;
    if (openInSnipButton) openInSnipButton.hidden = true;
    resetHitung(null);

    allPages = [];
    digitalPages = [];
    scanPages = [];
    otherPages = [];
    pageLayout?.setCounts({ digital: 0, scan: 0 }, { reset: true });
    refreshFilterNote();

    digitalArea?.cancel();
    scanArea?.cancel();
    void digitalLines?.cancel({ ask: false });
    void scanLines?.cancel({ ask: false });
    activeDigitalPage = 0;
    activeScanPage = 0;
    focusedPage = 0;
    rowSelectionState.clear();
    scanSuggestions.reset();
    digitalSearch.value = "";
    digitalSearch.disabled = true;
    scanSearch.value = "";
    scanSearch.disabled = true;

    documentName.textContent = "Belum ada dokumen";
    documentMeta.textContent =
      "Pilih PDF, Word, atau gambar untuk memulai · file diproses lokal";
    if (documentBar) documentBar.dataset.state = "empty";

    setClassificationMessage("Belum ada dokumen");


    digitalSubtitle.textContent = "Menunggu dokumen";
    digitalPageBadge.textContent = "Belum diklasifikasi";
    digitalCopyButton.disabled = true;
    digitalExportButton.disabled = true;
    digitalXlsxButton.disabled = true;

    scanSubtitle.textContent = "Menunggu klasifikasi per halaman";
    scanPageBadge.textContent = "Belum diketahui";
    scanCopyButton.disabled = true;
    scanExportButton.disabled = true;
    scanXlsxButton.disabled = true;
    if (documentXlsxExportButton) documentXlsxExportButton.disabled = true;
    if (documentCsvExportButton) documentCsvExportButton.disabled = true;
    if (documentExportStatus) documentExportStatus.textContent = "";
    if (historyId) {
      // Save edits still waiting for their timer before letting go.
      const store = getHistoryStore();
      const id = historyId;
      historyId = null;
      void store.flushEdits().finally(() => store.untrack(id));
    }

    digitalEmpty.hidden = false;
    digitalEmpty.querySelector("strong").textContent =
      "Pratinjau halaman digital";
    digitalEmpty.querySelector("p").textContent =
      "Klik ＋ Pilih dokumen, atau tarik file dari folder lalu lepas di halaman ini.";

    scanEmpty.hidden = false;
    scanEmpty.querySelector("strong").textContent =
      "Belum ada halaman scan teridentifikasi";
    scanEmpty.querySelector("p").textContent =
      "Halaman scan akan muncul di sini setelah analisis.";

    digitalCanvas.hidden = true;
    scanCanvas.hidden = true;

    digitalStatus.textContent = "Pilih PDF untuk melihat pratinjau.";
    scanStatus.textContent = "Halaman scan belum dianalisis.";

    digitalPageInput.value = "1";
    digitalPageInput.max = "1";
    digitalPageInput.disabled = true;
    digitalPageTotal.textContent = "/ —";
    digitalZoomLabel.textContent = "100%";
    digitalFitButton.disabled = true;

    scanPageInput.value = "1";
    scanPageInput.max = "1";
    scanPageInput.disabled = true;
    scanPageTotal.textContent = "/ —";
    scanZoomLabel.textContent = "100%";
    scanFitButton.disabled = true;

    clearTablePanel(
      digitalTableContainer,
      digitalTableSubtitle,
      digitalTableFooter,
      "Pilih PDF untuk memulai ekstraksi.",
    );

    clearTablePanel(
      scanTableContainer,
      scanTableSubtitle,
      scanTableFooter,
      "Pilih PDF untuk memulai ekstraksi.",
    );


    onDocumentInfo(
      "Belum ada dokumen",
      "Pilih PDF untuk memulai · file diproses lokal",
    );
  }

  async function clear() {
    selectionToken++;
    lastSource = null;
    analysisAbortController?.abort();
    analysisAbortController = null;

    await Promise.all([
      digitalViewer.clear(),
      scanViewer.clear(),
    ]);

    await Promise.all([
      digitalViewer.setNavigationPages(null),
      scanViewer.setNavigationPages(null),
    ]);

    resetUi();
  }

  /** Pages shown for the current mode; "digital" and "scan" drop the other kind. */
  function pagesForFilter(pages) {
    if (pageFilter === "digital") return pages.filter((page) => !isScanPage(page) && page.table_extraction_status !== "ocr_pending");
    if (pageFilter === "scan") return pages.filter((page) => isScanPage(page));
    return pages;
  }

  /** Switch the page filter; a document already open is processed again for the new choice. */
  async function setPageFilter(filter) {
    const next = ["digital", "scan"].includes(filter) ? filter : "all";
    if (next === pageFilter) return;
    pageFilter = next;
    if (lastSource) await handleFiles([lastSource]);
  }

  /**
   * Open files for extraction. ``stored`` (v2.35) opens a result kept in
   * Riwayat instead: the same screen, nothing is sent to the server, and edits
   * go back to that Riwayat entry.
   */
  async function handleFiles(fileList, { stored = null } = {}) {
    const token = ++selectionToken;
    analysisAbortController?.abort();
    analysisAbortController = new AbortController();
    extractionTimer.reset();
    if (!stored) updateProgress({ phase: "reading_pdf", status: "processing", total_pages: null }, { active: true });

    const incoming = [...(fileList ?? [])];
    const pdfs = incoming.filter(isSupportedDocument);

    if (!pdfs.length) {
      analysisAbortController?.abort();
      analysisAbortController = null;
      updateProgress(null);
      digitalStatus.textContent = incoming.length
        ? `Format belum didukung. Pilih ${SUPPORTED_FORMATS_TEXT}.`
        : "Tidak ada file yang dipilih.";
      return;
    }

    selectedFile = pdfs[0];
    lastSource = pdfs[0];
    analysisResult = null;
    analysisState = "analyzing";
    analysisError = null;
    if (openInSnipButton) openInSnipButton.hidden = true;
    resetHitung(null);

    allPages = [];
    refreshDocumentExport();
    digitalPages = [];
    scanPages = [];
    otherPages = [];
    pageLayout?.setCounts({ digital: 0, scan: 0 }, { reset: true });
    refreshFilterNote();

    digitalArea?.cancel();
    scanArea?.cancel();
    void digitalLines?.cancel({ ask: false });
    void scanLines?.cancel({ ask: false });
    activeDigitalPage = 0;
    activeScanPage = 0;
    focusedPage = 0;
    rowSelectionState.clear();
    digitalSearch.value = "";
    scanSearch.value = "";
    digitalSearch.disabled = true;
    scanSearch.disabled = true;

    await Promise.all([
      digitalViewer.clear(),
      scanViewer.clear(),
    ]);

    await Promise.all([
      digitalViewer.setNavigationPages(null),
      scanViewer.setNavigationPages(null),
    ]);

    if (token !== selectionToken) return;

    documentName.textContent = selectedFile.name;
    documentMeta.textContent = stored
      ? `${formatBytes(selectedFile.size)} · membuka dari Riwayat`
      : `${formatBytes(selectedFile.size)} · sedang dianalisis`;
    if (documentBar) documentBar.dataset.state = "active";

    digitalStatus.textContent = stored ? `Membuka ${selectedFile.name}...` : `Menganalisis ${selectedFile.name}...`;
    scanStatus.textContent = "Menunggu hasil klasifikasi halaman.";

    setClassificationMessage(stored ? "Membuka" : "Sedang dianalisis");

    clearTablePanel(
      digitalTableContainer,
      digitalTableSubtitle,
      digitalTableFooter,
      "Analisis PDF sedang berjalan...",
    );

    clearTablePanel(
      scanTableContainer,
      scanTableSubtitle,
      scanTableFooter,
      "Menunggu klasifikasi halaman scan...",
    );

    onDocumentInfo(
      selectedFile.name,
      `${formatBytes(selectedFile.size)} · diproses lokal`,
    );

    if (!stored && needsConversion(selectedFile)) {
      // Word files and images become PDF on the server first; from here on the
      // workflow (preview, extraction, Riwayat, export) is the PDF one.
      const source = selectedFile;
      const label = describeSourceKind(source);
      documentName.textContent = source.name;
      documentMeta.textContent = `${formatBytes(source.size)} · ${label} sedang diubah ke PDF`;
      digitalStatus.textContent = `Mengubah ${source.name} ke PDF...`;
      updateProgress({
        phase: "converting_document",
        status: "processing",
        message: `Mengubah ${label} ke PDF`,
        total_pages: null,
      }, { active: true });
      try {
        selectedFile = await ensurePdfFile(source, {
          convert: convertDocumentToPdf,
          signal: analysisAbortController.signal,
        });
      } catch (error) {
        if (token !== selectionToken || error?.name === "AbortError") return;
        selectedFile = null;
        analysisState = "failed";
        updateProgress({ phase: "failed", status: "failed" });
        const reason = `${source.name} tidak dapat diubah ke PDF: ${error?.message ?? "kesalahan tidak diketahui"}`;
        digitalStatus.textContent = reason;
        scanStatus.textContent = "Tidak ada halaman untuk diklasifikasi.";
        setClassificationMessage("Dokumen gagal diubah ke PDF");
        clearTablePanel(digitalTableContainer, digitalTableSubtitle, digitalTableFooter, reason);
        clearTablePanel(scanTableContainer, scanTableSubtitle, scanTableFooter, "Tidak ada hasil.");
        documentMeta.textContent = `${formatBytes(source.size)} · gagal diubah ke PDF`;
        onDocumentInfo(source.name, "Gagal diubah ke PDF");
        return;
      }
      if (token !== selectionToken) return;
      documentMeta.textContent = `${formatBytes(selectedFile.size)} · sedang dianalisis`;
      digitalStatus.textContent = `Menganalisis ${selectedFile.name}...`;
    }

    try {
      // Start backend inspection immediately. PDF.js preview loading runs in
      // parallel and must not hold the extraction request behind a canvas render.
      if (!stored) {
        updateProgress({
          phase: "uploading_pdf",
          status: "processing",
          completed_pages: 0,
          total_pages: null,
          progress_percent: 0,
        }, { active: true });
      }

      let previewReady = null;
      const previewGate = new Promise((resolve) => { previewReady = resolve; });
      const resultPromise = stored ? Promise.resolve(stored.result) : inspectPdfDocument(selectedFile, {
        ocr: pageFilter !== "digital",
        signal: analysisAbortController.signal,
        onProgress: (progress) => {
          if (token === selectionToken) updateProgress(progress, { active: true });
        },
        onPartial: (partial) => {
          if (pageFilter === "scan") return;
          void showPartialResult(partial, token, previewGate).catch((error) => {
            console.warn("Early digital result could not be shown; the full result follows:", error);
          });
        },
      });

      const previewPromise = digitalViewer.loadFile(selectedFile)
        .then((pageCount) => {
          if (token === selectionToken) {
            digitalEmpty.hidden = true;
            digitalCanvas.hidden = false;
          }
          return pageCount;
        })
        .catch((previewError) => {
          console.warn("PDF preview could not be loaded; extraction continues:", previewError);
          return 0;
        });
      void previewPromise.then(previewReady);

      const result = await resultPromise;
      const previewPageCount = await previewPromise;
      const totalPages = previewPageCount || Number(result.page_count) || (result.pages?.length ?? 0);

      if (token !== selectionToken) return;

      if (!previewPageCount) {
        digitalCanvas.hidden = true;
        digitalEmpty.hidden = false;
        digitalEmpty.querySelector("strong").textContent = "Pratinjau PDF tidak tersedia";
        digitalEmpty.querySelector("p").textContent =
          "Ekstraksi tetap berjalan, tetapi pratinjau dokumen gagal dimuat.";
      }

      analysisResult = result;
      allPages = pagesForFilter(Array.isArray(result.pages) ? result.pages : []);

      scanPages = allPages
        .filter((page) => isScanPage(page))
        .map((page) => page.page_number);

      digitalPages = allPages
        .filter(
          (page) =>
            pageHasNativeText(page)
            && !scanPages.includes(page.page_number),
        )
        .map((page) => page.page_number);

      otherPages = allPages
        .filter((page) => !digitalPages.includes(page.page_number))
        .filter((page) => !scanPages.includes(page.page_number))
        .map((page) => page.page_number);

      analysisState = "complete";
      pageLayout?.setCounts({ digital: digitalPages.length, scan: scanPages.length });
      refreshFilterNote();
      if (openInSnipButton) openInSnipButton.hidden = typeof onOpenInSnip !== "function";
      resetHitung(result.hitung ?? null);

      updateClassificationCounts();
      refreshDocumentExport();
      if (stored) keepHistoryEntry(stored.id, result);
      else void rememberInHistory(selectedFile, pageFilter === "all" ? result : { ...result, pages: allPages });
  
      // Restrict the left viewer to pages with extractable native text.
      await digitalViewer.setNavigationPages(digitalPages);

      if (token !== selectionToken) return;

      if (digitalPages.length > 0 && !previewPageCount) {
        // Preview unavailable: keep its notice, show the tables anyway.
        activeDigitalPage = digitalPages[0];
      } else if (digitalPages.length > 0) {
        digitalEmpty.hidden = true;
        digitalCanvas.hidden = false;
      } else {
        await digitalViewer.clear();
        await digitalViewer.setNavigationPages([]);

        digitalEmpty.hidden = false;
        digitalCanvas.hidden = true;

        digitalEmpty.querySelector("strong").textContent =
          "Tidak ada halaman dengan teks digital";
        digitalEmpty.querySelector("p").textContent =
          "Halaman dokumen mungkin memerlukan OCR untuk dibaca.";
      }

      // Load the same PDF into an independent viewer, restricted to scan pages.
      if (scanPages.length > 0) {
        await scanViewer.setNavigationPages(scanPages);
        let scanPreviewLoaded = Boolean(previewPageCount);
        if (scanPreviewLoaded) {
          try {
            await scanViewer.loadFile(selectedFile);
          } catch (scanPreviewError) {
            scanPreviewLoaded = false;
            console.warn("Scan preview could not be loaded; results stay visible:", scanPreviewError);
          }
        }

        if (token !== selectionToken) return;

        if (scanPreviewLoaded) {
          scanEmpty.hidden = true;
          scanCanvas.hidden = false;
        } else {
          activeScanPage = scanPages[0];
          scanCanvas.hidden = true;
          scanEmpty.hidden = false;
          scanEmpty.querySelector("strong").textContent = "Pratinjau PDF tidak tersedia";
          scanEmpty.querySelector("p").textContent =
            "Hasil ekstraksi tetap ditampilkan di tabel, tetapi pratinjau halaman gagal dimuat.";
        }
      } else {
        await scanViewer.clear();
        await scanViewer.setNavigationPages([]);

        scanEmpty.hidden = false;
        scanCanvas.hidden = true;

        scanEmpty.querySelector("strong").textContent =
          "Tidak ada halaman scan teridentifikasi";
        scanEmpty.querySelector("p").textContent =
          "Tidak ada halaman tanpa teks dengan gambar yang terdeteksi.";
      }

      // v2.47: a kind without pages has no page number either.
      if (!digitalPages.length) updateSequenceInput({ page: null, input: digitalPageInput, totalLabel: digitalPageTotal });
      if (!scanPages.length) updateSequenceInput({ page: null, input: scanPageInput, totalLabel: scanPageTotal });
      scanSuggestions.refresh();
      renderDigitalPanel();
      renderScanPanel();
  
      const totalTables = result.total_native_tables_detected ?? 0;
      const scanResults = allPages.filter((page) => scanPages.includes(page.page_number));
      const failedScanPages = scanResults.filter((page) => page.table_extraction_status === "ocr_failed");
      const failedPages = allPages.filter((page) => ["ocr_failed", "detection_error", "extraction_error", "rotated_page"].includes(page.table_extraction_status)).length;
      updateProgress({
        phase: failedPages ? "partial_failure" : "completed",
        status: failedPages ? "partial_failure" : "completed",
        completed_pages: totalPages,
        total_pages: totalPages,
        failed_pages: failedPages,
      });
      const ocrPages = scanResults.filter((page) => page.ocr_applied);
      const ocrSeconds = ocrPages.reduce((sum, page) => sum + (page.ocr_elapsed_seconds ?? 0), 0);

      const nothingShown = pageFilter !== "all" && !digitalPages.length && !scanPages.length;
      setClassificationMessage(failedScanPages.length
        ? `Selesai · OCR gagal di ${failedScanPages.length} halaman scan`
        : nothingShown ? `Tidak ada halaman ${pageFilter}`
          : `Selesai · ${pageCountSummary()}`,
        failedScanPages.length ? "error" : nothingShown ? "pending" : "success");
      // v2.32: a damaged/cut-off PDF was rebuilt by the reader; say so loudly.
      if (result.document_repaired) {
        setClassificationMessage(
          "PERHATIAN: file PDF ini rusak/terpotong dan diperbaiki otomatis. Sebagian isi bisa hilang; minta file aslinya.",
          "error",
        );
      }

      const elapsed = String(singleProgressElapsed.textContent || "").replace(/^Durasi\s*/, "");
      documentMeta.textContent = stored
        ? `${formatBytes(selectedFile.size)} · ${totalPages} halaman · dari Riwayat, diekstrak ${stored.extractedLabel}`
        : `${formatBytes(selectedFile.size)} · ${totalPages} halaman · analisis selesai${elapsed ? ` dalam ${elapsed}` : ""}`;

      digitalStatus.textContent =
        `Analisis selesai · ${digitalPages.length} halaman digital · ${totalTables} tabel terdeteksi`;

      scanStatus.textContent = failedScanPages.length
        ? `OCR gagal pada ${failedScanPages.length} halaman scan.`
        : !scanPages.length ? "Tidak ada halaman scan di dokumen ini."
          : `OCR selesai · ${ocrPages.length} halaman · ${ocrSeconds.toFixed(1)} detik`;

      onDocumentInfo(selectedFile.name, documentMeta.textContent);

      if (pdfs.length > 1) {
        digitalStatus.textContent +=
          " · Mode Single PDF hanya menggunakan file pertama.";
      }

      // v2.34: keyboard keys go to the digital pane first (scan if none);
      // v2.47: in one column, to the pane on screen.
      const onScreen = pageLayout?.view();
      const digitalFirst = onScreen ? onScreen === "digital" : digitalPages.length > 0;
      (digitalFirst ? digitalPane : scanPane).activate();

    } catch (error) {
      if (token !== selectionToken) return;

      console.error("PDF inspection failed:", error);

      analysisState = "failed";
      analysisError =
        error?.message || "Terjadi kesalahan saat menganalisis PDF.";

      updateProgress({
        phase: "failed",
        status: "failed",
        completed_pages: latestSingleProgress?.completed_pages || 0,
        total_pages: latestSingleProgress?.total_pages || digitalViewer.getPageCount() || null,
        message: analysisError,
      });

      setClassificationMessage("Analisis gagal", "error");

      digitalStatus.textContent = analysisError;
      scanStatus.textContent = "Analisis halaman belum berhasil.";

      clearTablePanel(
        digitalTableContainer,
        digitalTableSubtitle,
        digitalTableFooter,
        analysisError,
      );

      clearTablePanel(
        scanTableContainer,
        scanTableSubtitle,
        scanTableFooter,
        analysisError,
      );

      documentMeta.textContent =
        `${formatBytes(selectedFile.size)} · analisis gagal`;
    }
  }

  function handleSequenceInput({
    input,
    viewer,
    pages,
  }) {
    const sequence = Number(input.value);

    if (
      !Number.isInteger(sequence) ||
      sequence < 1 ||
      sequence > pages.length
    ) {
      const currentPage = viewer.getCurrentPage();
      const currentSequence = pages.indexOf(currentPage) + 1;
      input.value = String(Math.max(1, currentSequence));
      return;
    }

    void viewer.goToPage(pages[sequence - 1]);
  }

  function selectedRowsFor(kind) {
    const pageNumber = kind === "digital" ? activeDigitalPage : activeScanPage;
    const page = resultVisible() ? getPageResult(pageNumber) : null;
    return {
      pageNumber,
      tables: page ? collectSelectedTables({ tables: page.tables ?? [], pageNumber, selectionState: rowSelectionState }) : [],
    };
  }

  /** "Salin > Baris terpilih" and "Ekspor > Excel baris terpilih" (v2.34). */
  function refreshSelectionButtons(kind) {
    const [copyButton, xlsxButton] = kind === "digital"
      ? [digitalCopySelectedButton, digitalXlsxSelectedButton]
      : [scanCopySelectedButton, scanXlsxSelectedButton];
    const count = selectedRowsFor(kind).tables.reduce((sum, table) => sum + table.rows.length, 0);
    copyButton.disabled = count === 0;
    xlsxButton.disabled = count === 0;
    copyButton.textContent = count ? `Baris terpilih (${count})` : "Baris terpilih";
    xlsxButton.textContent = count ? `Excel baris terpilih (${count})` : "Excel baris terpilih";
  }

  function bindSelectedRowActions(kind) {
    const [copyButton, xlsxButton, container, statusElement] = kind === "digital"
      ? [digitalCopySelectedButton, digitalXlsxSelectedButton, digitalTableContainer, digitalStatus]
      : [scanCopySelectedButton, scanXlsxSelectedButton, scanTableContainer, scanStatus];
    container.addEventListener("docuflow:selection", () => refreshSelectionButtons(kind));
    copyButton.addEventListener("click", async () => {
      copyButton.closest("details")?.removeAttribute("open");
      const { pageNumber, tables } = selectedRowsFor(kind);
      if (!tables.length) return;
      const count = tables.reduce((sum, table) => sum + table.rows.length, 0);
      try {
        await copyTablesToClipboard({ tables, sourceName: selectedFile?.name, pageNumber });
        statusElement.textContent = `${count} baris terpilih dari halaman ${pageNumber} disalin.`;
      } catch (error) {
        statusElement.textContent = error?.message || "Baris gagal disalin.";
      }
    });
    xlsxButton.addEventListener("click", () => {
      xlsxButton.closest("details")?.removeAttribute("open");
      const { pageNumber, tables } = selectedRowsFor(kind);
      if (!tables.length) return;
      const count = tables.reduce((sum, table) => sum + table.rows.length, 0);
      try {
        downloadTablesAsXlsx({
          tables,
          sourceName: selectedFile?.name,
          pageNumber,
          includeSourceColumns: false,
          filename: `${(selectedFile?.name || "docuflow").replace(/\.(pdf|docx|png|jpe?g)$/i, "")}-halaman-${pageNumber}-baris-terpilih.xlsx`,
        });
        statusElement.textContent = `Excel ${count} baris terpilih dari halaman ${pageNumber} diunduh.`;
      } catch (error) {
        statusElement.textContent = error?.message || "Excel baris terpilih gagal dibuat.";
      }
    });
  }

  function bindTableActions(copyButton, exportButton, xlsxButton, getPageNumber, label) {
    copyButton.addEventListener("click", async () => {
      copyButton.closest("details")?.removeAttribute("open");
      const pageNumber = getPageNumber();
      const page = getPageResult(pageNumber);
      try {
        await copyTablesToClipboard({ tables: page?.tables, sourceName: selectedFile?.name, pageNumber });
        (label === "digital" ? digitalStatus : scanStatus).textContent = `Tabel halaman ${pageNumber} disalin.`;
      } catch (error) {
        (label === "digital" ? digitalStatus : scanStatus).textContent = error?.message || "Tabel gagal disalin.";
      }
    });
    exportButton.addEventListener("click", () => {
      exportButton.closest("details")?.removeAttribute("open");
      const pageNumber = getPageNumber();
      const page = getPageResult(pageNumber);
      try {
        downloadTablesAsCsv({
          tables: (page?.tables ?? []).map((table) => ({ ...table, source_page: pageNumber })),
          sourceName: selectedFile?.name,
          pageNumber,
          includeSourceColumns: false,
          filename: `${(selectedFile?.name || "docuflow").replace(/\.(pdf|docx|png|jpe?g)$/i, "")}-halaman-${pageNumber}.csv`,
        });
        (label === "digital" ? digitalStatus : scanStatus).textContent = `CSV halaman ${pageNumber} diunduh.`;
      } catch (error) {
        (label === "digital" ? digitalStatus : scanStatus).textContent = error?.message || "CSV gagal dibuat.";
      }
    });
    xlsxButton.addEventListener("click", async () => {
      xlsxButton.closest("details")?.removeAttribute("open");
      const pageNumber = getPageNumber();
      const page = getPageResult(pageNumber);
      const statusElement = label === "digital" ? digitalStatus : scanStatus;
      xlsxButton.disabled = true;
      statusElement.textContent = `Menyiapkan Excel halaman ${pageNumber}…`;
      try {
        const checks = hitungChecksForExport();
        const mode = await downloadLayoutXlsx({
          tables: (page?.tables ?? []).map((table) => ({ ...table, source_page: pageNumber })),
          infoBoxes: page?.document_info_boxes ?? [],
          sourceName: selectedFile?.name,
          pageNumber,
          filename: `${(selectedFile?.name || "docuflow").replace(/\.(pdf|docx|png|jpe?g)$/i, "")}-halaman-${pageNumber}.xlsx`,
          checks,
        });
        statusElement.textContent = mode === "layout"
          ? `Excel halaman ${pageNumber} diunduh (tampilan seperti dokumen + sheet data${checks.length ? ` + Pengecekan (${checks.length} cek)` : ""}).`
          : `Excel halaman ${pageNumber} diunduh (format sederhana; ekspor tata letak tidak tersedia).`;
      } catch (error) {
        statusElement.textContent = error?.message || "Workbook Excel gagal dibuat.";
      } finally {
        xlsxButton.disabled = false;
      }
    });
  }

  /** A result opened from Riwayat keeps saving its edits to that entry. */
  function keepHistoryEntry(id, result) {
    const store = getHistoryStore();
    const previous = historyId;
    historyId = id;
    store.track(id, result);
    if (previous && previous !== id) void store.flushEdits().finally(() => store.untrack(previous));
  }

  async function rememberInHistory(file, result) {
    try {
      const store = getHistoryStore();
      if (historyId) {
        await store.flushEdits();
        store.untrack(historyId);
      }
      historyId = await store.saveExtraction({ file, result, source: "single" });
      if (historyId) store.track(historyId, result);
    } catch (error) {
      console.warn("Riwayat tidak dapat disimpan:", error);
    }
  }

  function refreshDocumentExport() {
    const hasTables = allPages.some((page) => (page?.tables ?? []).some(isSourceDataTable));
    if (documentXlsxExportButton) documentXlsxExportButton.disabled = !hasTables;
    if (documentCsvExportButton) documentCsvExportButton.disabled = !hasTables;
    if (documentExportStatus && !hasTables) documentExportStatus.textContent = "";
  }

  function bindDocumentExport(button, format) {
    button?.addEventListener("click", async () => {
      button.closest("details")?.removeAttribute("open");
      const name = selectedFile?.name || "dokumen.pdf";
      const book = buildExportBook({
        mode: "pages",
        documents: [{ name, pages: allPages }],
      });
      // v2.41: the checks go into a "Pengecekan" sheet with real formulas;
      // v2.42: per-row checks also as formula columns next to their table.
      if (format === "xlsx") {
        const checks = hitungChecksForExport();
        if (checks.length) book.checks = checks;
      }
      button.disabled = true;
      if (documentExportStatus) documentExportStatus.textContent = "Menyiapkan ekspor semua halaman…";
      try {
        const what = await downloadExportBook({
          book,
          format,
          baseName: `${name.replace(/\.(pdf|docx|png|jpe?g)$/i, "")}-semua-halaman`,
          sourceName: name,
        });
        if (documentExportStatus) documentExportStatus.textContent = `${what} diunduh.`;
      } catch (error) {
        if (documentExportStatus) documentExportStatus.textContent = error?.message || "Ekspor gagal.";
      } finally {
        refreshDocumentExport();
      }
    });
  }

  bindDocumentExport(documentXlsxExportButton, "xlsx");
  bindDocumentExport(documentCsvExportButton, "csv");

  bindTableActions(digitalCopyButton, digitalExportButton, digitalXlsxButton, () => activeDigitalPage, "digital");
  bindTableActions(scanCopyButton, scanExportButton, scanXlsxButton, () => activeScanPage, "scan");
  bindSelectedRowActions("digital");
  bindSelectedRowActions("scan");

  const digitalPane = registerPane({
    elements: () => [$('.preview-card[data-page-kind="digital"]'), $('.extraction-card[data-page-kind="digital"]')],
    viewer: digitalViewer,
  });
  const scanPane = registerPane({
    elements: () => [$('.preview-card[data-page-kind="scan"]'), $('.extraction-card[data-page-kind="scan"]')],
    viewer: scanViewer,
  });

  digitalPageInput.addEventListener("change", () => {
    handleSequenceInput({
      input: digitalPageInput,
      viewer: digitalViewer,
      pages: digitalPages,
    });
  });

  digitalSearch.addEventListener("input", () => renderDigitalPanel());
  scanSearch.addEventListener("input", () => renderScanPanel());

  digitalPageInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") digitalPageInput.blur();
  });

  scanPageInput.addEventListener("change", () => {
    handleSequenceInput({
      input: scanPageInput,
      viewer: scanViewer,
      pages: scanPages,
    });
  });

  scanPageInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") scanPageInput.blur();
  });


  openInSnipButton?.addEventListener("click", () => {
    if (analysisState !== "complete" || typeof onOpenInSnip !== "function") return;
    void onOpenInSnip({ page: focusedPage || activeDigitalPage || activeScanPage || 1 });
  });

  resetUi();

  return {
    handleFiles,
    /**
     * v2.40: the finished document for the Snip tab. ``ocrSkipped`` is true
     * in "Digital / Scan" with digital pages only, where scans have no OCR.
     */
    getCurrentDocument: () => (analysisState === "complete" && selectedFile && analysisResult
      ? {
        file: selectedFile,
        name: lastSource?.name ?? selectedFile.name,
        result: analysisResult,
        historyId,
        ocrSkipped: pageFilter === "digital",
      }
      : null),
    /** v2.42: what is open here, for a file drop: { name, busy } or null. */
    getOpenState: () => (["not_started", "failed"].includes(analysisState) ? null : {
      name: lastSource?.name ?? selectedFile?.name ?? "Dokumen ini",
      busy: analysisState !== "complete",
    }),
    /** Show a Riwayat result exactly as Single PDF showed it (v2.35). */
    openStored: ({ file, result, id, extractedLabel }) =>
      handleFiles([file], { stored: { result, id, extractedLabel } }),
    clear,
    setPageFilter,
    /** The tab or its page choice changed (v2.47). */
    refreshLayout: () => {
      pageLayout?.refresh();
      refreshFilterNote();
    },
    getPageCount: () => allPages.length,
  };
}
