import "../css/styles.css";
import { checkApiHealth } from "./api.js";
import { createSinglePdfWorkflow } from "./single-pdf.js";
import { createMultiDocumentWorkflow } from "./multi-document.js";
import { createHistoryWorkflow } from "./history-view.js";
import { createSnipWorkflow } from "./snip-workflow.js";
import { createFileDrop } from "./drop-files.js";
import { attachFullScreenButton } from "./full-screen.js";
import "./workspace-keys.js";

const $ = (selector) => document.querySelector(selector);
const modeButtons = [...document.querySelectorAll("[data-mode]")];
const fileInput = $("#pdf-input");
const chooseButton = $("#choose-pdf-button");
const replaceButton = $("#replace-document-button");
const singleWorkflowElement = $("#single-workflow");
const multiWorkflowElement = $("#multi-workflow");
const historyWorkflowElement = $("#history-workflow");
const snipWorkflowElement = $("#snip-workflow");
const pageFilterBar = $("#page-filter-bar");
const pageFilterInputs = [...document.querySelectorAll('input[name="page-filter"]')];
const documentName = $("#document-name");
const documentMeta = $("#document-meta");
const apiStatus = $("#api-status");
const apiDetail = $("#api-detail");
const statusDot = $(".api-status-wrap .status-dot");

let currentMode = "single";
let lastWorkMode = "single";

function updateDocumentIdentity(name, meta) {
  documentName.textContent = name;
  documentMeta.textContent = meta;
}

const singleWorkflow = createSinglePdfWorkflow({
  onDocumentInfo: updateDocumentIdentity,
  onOpenInSnip: async ({ page }) => {
    await setMode("snip");
    await snipWorkflow.addFromSingle({ page });
  },
});

const multiWorkflow = createMultiDocumentWorkflow({
  container: $("#multi-document-grid"),
  emptyState: $("#multi-empty"),
  statusElement: $("#multi-status"),
  combinedExportButton: $("#multi-export-button"),
  combinedXlsxExportButton: $("#multi-xlsx-export-button"),
  overallProgressContainer: $("#multi-overall-progress"),
  overallProgressBar: $("#multi-overall-progress-bar"),
  overallProgressLabel: $("#multi-overall-progress-label"),
  overallElapsedLabel: $("#multi-overall-progress-elapsed"),
  onDocumentInfo: updateDocumentIdentity,
});

const historyWorkflow = createHistoryWorkflow({
  root: historyWorkflowElement,
  countBadge: $("#history-count"),
  onDocumentInfo: (name, meta) => {
    if (currentMode === "history") updateDocumentIdentity(name, meta);
  },
  onOpenSingle: async (entry) => {
    await setMode("single");
    await singleWorkflow.openStored(entry);
  },
});

// v2.40 Snip: like Riwayat, visiting it keeps the open Single/Multi work.
const snipWorkflow = createSnipWorkflow({
  root: snipWorkflowElement,
  getSingleDocument: () => singleWorkflow.getCurrentDocument(),
});

async function setMode(mode) {
  const previousMode = currentMode;
  currentMode = mode;
  document.body.dataset.mode = mode;

  modeButtons.forEach((button) => {
    const active = button.dataset.mode === mode;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });

  singleWorkflowElement.hidden = mode !== "single" && mode !== "pages";
  // v2.23 "Digital / Scan": the Single PDF view with one kind of page only.
  pageFilterBar.hidden = mode !== "pages";
  const filter = mode === "pages" ? selectedPageFilter() : "all";
  singleWorkflowElement.dataset.pageFilter = filter;
  singleWorkflow.refreshLayout();
  multiWorkflowElement.hidden = mode !== "multi";
  historyWorkflowElement.hidden = mode !== "history";
  snipWorkflowElement.hidden = mode !== "snip";
  fileInput.multiple = mode === "multi" || mode === "snip";
  fileInput.value = "";

  chooseButton.textContent = mode === "multi" || mode === "snip" ? "＋ Pilih beberapa dokumen" : "＋ Pilih dokumen";
  replaceButton.textContent = "Ganti dokumen";
  if (previousMode === "history" && mode !== "history") await historyWorkflow.hide();
  if (previousMode === "snip" && mode !== "snip") snipWorkflow.hide();
  if (mode === "history") {
    await historyWorkflow.show();
    return;
  }
  if (mode === "snip") {
    await snipWorkflow.show();
    return;
  }
  // Switching between Single and Multi starts fresh (results stay in Riwayat);
  // a visit to Riwayat in between does not discard the open work.
  if (mode !== lastWorkMode || previousMode === mode) {
    await Promise.all([singleWorkflow.clear(), multiWorkflow.clear()]);
    await singleWorkflow.setPageFilter(filter);
    if (mode === "multi") {
      updateDocumentIdentity("Belum ada dokumen", "Pilih beberapa PDF, Word, atau gambar · file diproses lokal");
    } else {
      updateDocumentIdentity("Belum ada dokumen", "Pilih PDF, Word, atau gambar untuk memulai · file diproses lokal");
    }
  }
  lastWorkMode = mode;
}

function selectedPageFilter() {
  return pageFilterInputs.find((input) => input.checked)?.value === "scan" ? "scan" : "digital";
}

pageFilterInputs.forEach((input) => {
  input.addEventListener("change", () => {
    if (currentMode !== "pages") return;
    const filter = selectedPageFilter();
    singleWorkflowElement.dataset.pageFilter = filter;
    singleWorkflow.refreshLayout();
    void singleWorkflow.setPageFilter(filter);
  });
});

chooseButton.addEventListener("click", () => fileInput.click());
replaceButton.addEventListener("click", () => fileInput.click());

/** Open documents in the tab that is active, picked or dropped. */
async function openFiles(files, { append = false } = {}) {
  if (currentMode === "history") {
    // Picking a PDF from Riwayat starts a new extraction in Single PDF.
    await setMode("single");
  }
  if (currentMode === "multi") {
    void multiWorkflow.handleFiles(files, { append });
  } else if (currentMode === "snip") {
    void snipWorkflow.addFiles(files);
  } else {
    void singleWorkflow.handleFiles(files);
  }
}

fileInput.addEventListener("change", () => {
  const files = [...(fileInput.files ?? [])];
  // Picking the same file again (after dropping another one) must count too.
  fileInput.value = "";
  void openFiles(files);
});

// v2.42: documents can be dropped anywhere on the page, in every tab.
createFileDrop({
  context: () => ({
    mode: currentMode,
    open: currentMode === "multi" ? multiWorkflow.getOpenState()
      : currentMode === "snip" ? null : singleWorkflow.getOpenState(),
  }),
  onOpen: async (files, choice) => {
    if (choice === "multi") await setMode("multi");
    await openFiles(choice === "first" ? files.slice(0, 1) : files, { append: choice === "append" });
  },
});

// v2.34: an open "Salin" / "Ekspor" menu closes on a click elsewhere or Esc.
document.addEventListener("pointerdown", (event) => {
  document.querySelectorAll("details.table-export-menu[open]").forEach((menu) => {
    if (!menu.contains(event.target)) menu.removeAttribute("open");
  });
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const open = [...document.querySelectorAll("details.table-export-menu[open]")];
  if (!open.length) return;
  open.forEach((menu) => menu.removeAttribute("open"));
  open[0].querySelector("summary")?.focus({ preventScroll: true });
  event.preventDefault();
}, true);

attachFullScreenButton($("#full-screen-button"));

const guideDialog = $("#guide-dialog");
$("#guide-button")?.addEventListener("click", () => {
  if (typeof guideDialog?.showModal === "function") guideDialog.showModal();
});
$("#guide-close-button")?.addEventListener("click", () => guideDialog?.close());
guideDialog?.addEventListener("click", (event) => {
  if (event.target === guideDialog) guideDialog.close();
});
$("#guide-print-button")?.addEventListener("click", () => {
  document.body.classList.add("printing-guide");
  window.print();
  document.body.classList.remove("printing-guide");
});

modeButtons.forEach((button) => {
  button.addEventListener("click", () => {
    if (button.dataset.mode !== currentMode) {
      void setMode(button.dataset.mode);
    }
  });
});

async function updateApiStatus() {
  try {
    const health = await checkApiHealth();
    apiStatus.textContent = "Backend terhubung";
    statusDot?.classList.add("online");
    statusDot?.classList.remove("offline");
    // Word needs LibreOffice on the server (v2.20); say so before someone tries.
    const wordNote = health.formats && health.formats.docx === false
      ? " · Word (.docx) belum tersedia: LibreOffice belum terpasang"
      : "";
    apiDetail.textContent = `· ${health.app_name ?? "DocuFlow API"}${wordNote}`;
  } catch {
    apiStatus.textContent = "Backend tidak tersedia";
    statusDot?.classList.add("offline");
    statusDot?.classList.remove("online");
    apiDetail.textContent = "· jalankan backend untuk mengaktifkan API";
  }
}

void setMode("single");
void historyWorkflow.refresh();
void updateApiStatus();
