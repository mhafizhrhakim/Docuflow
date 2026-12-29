/**
 * "Riwayat" page: documents extracted in this browser during the last 24 hours.
 *
 * The list shows each document with what it contains, whether it needs review
 * and how long it stays. Opening one shows it in a single panel (preview, page
 * chips marked digital/scan, tables with all edits) without extracting again.
 */
import { deleteDocumentCache } from "./api.js";
import { buildExportBook, downloadExportBook } from "./extraction-table.js";
import { createHitungPanel } from "./hitung-panel.js";
import { continuedTables, findInPages, tableSource } from "./hitung-sources.js";
import { formatRemaining, getHistoryStore } from "./history-store.js";
import { createDocumentCard } from "./multi-document.js";

function el(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function button(label, className, title) {
  const element = el("button", className, label);
  element.type = "button";
  if (title) {
    element.title = title;
    element.setAttribute("aria-label", title);
  }
  return element;
}

function formatTime(ms) {
  const date = new Date(ms);
  const today = new Date();
  const time = date.toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === today.toDateString()) return time;
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === yesterday.toDateString()) return `kemarin ${time}`;
  return `${date.toLocaleDateString("id-ID")} ${time}`;
}

function contentText(summary) {
  const types = [];
  if (summary.digitalPages) types.push(`${summary.digitalPages} digital`);
  if (summary.scanPages) types.push(`${summary.scanPages} scan`);
  return {
    main: `${summary.pages} hal · ${summary.tables} tabel`,
    detail: summary.digitalPages && summary.scanPages ? types.join(" · ") : summary.scanPages ? "scan" : "digital",
  };
}

function statusBadge(summary) {
  if (summary.status === "partial") return ["Sebagian gagal", "history-status history-status-danger"];
  if (summary.reviewCells) return [`Cek ${summary.reviewCells} sel`, "history-status history-status-warning"];
  if (summary.status === "review") return ["Perlu ditinjau", "history-status history-status-warning"];
  return ["Berhasil", "history-status history-status-ok"];
}

export function createHistoryWorkflow({ root, countBadge, onDocumentInfo = () => {}, onOpenSingle = null } = {}) {
  const store = getHistoryStore();
  const listView = root.querySelector("#history-list-view");
  const detailView = root.querySelector("#history-detail-view");
  const tableBody = root.querySelector("#history-table-body");
  const emptyState = root.querySelector("#history-empty");
  const searchInput = root.querySelector("#history-search");
  const clearButton = root.querySelector("#history-clear-button");
  const statusElement = root.querySelector("#history-status");

  let entries = [];
  let openCard = null;
  let openId = null;
  let clearArmedUntil = 0;
  let ticker = null;

  async function deleteEverywhere(meta) {
    await store.remove(meta.id);
    if (meta.documentSha256) {
      try {
        await deleteDocumentCache(meta.documentSha256, meta.summary?.pages ?? 0);
      } catch (error) {
        console.warn("Cache server untuk dokumen ini tidak dapat dihapus sekarang:", error);
      }
    }
  }

  /** v2.42: the saved 🧮 Hitung checks of an entry, computed without opening it. */
  function savedChecks(result) {
    if (!Array.isArray(result?.hitung?.checks) || !result.hitung.checks.length) return [];
    const pages = result.pages ?? [];
    const source = tableSource({
      find: (key) => findInPages(pages, key),
      siblings: (key) => continuedTables(pages, key),
      scopes: () => [],
    });
    try {
      return createHitungPanel({ ...source, scopes: () => [], load: () => result.hitung, save: () => {} }).exportChecks();
    } catch (error) {
      console.warn("Hasil Hitung tidak dapat disertakan:", error);
      return [];
    }
  }

  async function exportEntry(meta, format) {
    const opened = await store.open(meta.id);
    if (!opened) throw new Error("Dokumen ini sudah tidak ada di riwayat.");
    const book = buildExportBook({ mode: "pages", documents: [{ name: meta.name, pages: opened.result.pages ?? [] }] });
    if (format === "xlsx") {
      const checks = savedChecks(opened.result);
      if (checks.length) book.checks = checks;
    }
    return downloadExportBook({
      book,
      format,
      baseName: `${meta.name.replace(/\.(pdf|docx|png|jpe?g)$/i, "")}-semua-halaman`,
      sourceName: meta.name,
    });
  }

  function exportMenu(meta) {
    const details = el("details", "table-export-menu history-export-menu");
    const summary = el("summary", "button button-small", "⇩");
    summary.title = "Ekspor semua halaman";
    summary.setAttribute("aria-label", `Ekspor ${meta.name}`);
    const options = el("div", "table-export-menu-options");
    for (const [label, format] of [["Excel (.xlsx) · sheet per halaman", "xlsx"], ["CSV · file per halaman", "csv"]]) {
      const option = button(label, "button button-small");
      option.addEventListener("click", async () => {
        details.open = false;
        statusElement.textContent = `Menyiapkan ekspor ${meta.name}…`;
        try {
          statusElement.textContent = `${await exportEntry(meta, format)} diunduh · ${meta.name}`;
        } catch (error) {
          statusElement.textContent = error?.message || "Ekspor gagal.";
        }
      });
      options.append(option);
    }
    details.append(summary, options);
    return details;
  }

  function renderList() {
    const query = String(searchInput.value ?? "").trim().toLocaleLowerCase();
    const visible = entries.filter((meta) => !query || meta.name.toLocaleLowerCase().includes(query));
    tableBody.replaceChildren();
    emptyState.hidden = entries.length > 0;
    const head = tableBody.parentElement?.querySelector?.("thead");
    if (head) head.hidden = entries.length === 0;
    clearButton.disabled = entries.length === 0;
    if (countBadge) {
      countBadge.textContent = entries.length ? String(entries.length) : "";
      countBadge.hidden = entries.length === 0;
    }
    for (const meta of visible) {
      const summary = meta.summary ?? {};
      const row = el("tr", "history-row");
      row.dataset.historyId = meta.id;
      row.tabIndex = 0;

      const nameCell = el("td", "history-name-cell");
      nameCell.append(el("strong", "", meta.name),
        el("span", "history-subtle", `${({ multi: "Multi-document", snip: "Snip" })[meta.source] ?? "Single PDF"} · ${formatTime(meta.extractedAt)}`));
      const content = contentText(summary);
      const contentCell = el("td", "");
      contentCell.append(el("span", "", content.main), el("span", "history-subtle", content.detail));
      const [statusLabel, statusClass] = statusBadge(summary);
      const statusCell = el("td", "");
      statusCell.append(el("span", statusClass, statusLabel));
      const remaining = Number(meta.expiresAt) - Date.now();
      const remainingCell = el("td", remaining < 60 * 60 * 1000 ? "history-remaining history-remaining-soon" : "history-remaining",
        formatRemaining(remaining));
      remainingCell.title = `Terhapus otomatis ${new Date(meta.expiresAt).toLocaleString("id-ID")}`;

      const actions = el("td", "history-actions");
      const openButton = button("Buka", "button button-small", `Buka ${meta.name}`);
      openButton.addEventListener("click", (event) => { event.stopPropagation(); void openEntry(meta.id); });
      const deleteButton = button("Hapus", "button button-small history-delete", `Hapus ${meta.name} dari riwayat`);
      deleteButton.addEventListener("click", async (event) => {
        event.stopPropagation();
        deleteButton.disabled = true;
        await deleteEverywhere(meta);
        statusElement.textContent = `${meta.name} dihapus dari riwayat dan cache server.`;
      });
      const menu = exportMenu(meta);
      menu.addEventListener("click", (event) => event.stopPropagation());
      actions.append(openButton, menu, deleteButton);

      row.append(nameCell, contentCell, statusCell, remainingCell, actions);
      row.addEventListener("click", () => { void openEntry(meta.id); });
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter") void openEntry(meta.id);
      });
      tableBody.append(row);
    }
    if (entries.length && !visible.length) {
      const row = el("tr", "");
      const cell = el("td", "history-subtle", "Tidak ada dokumen yang cocok dengan pencarian.");
      cell.colSpan = 5;
      row.append(cell);
      tableBody.append(row);
    }
  }

  async function refresh() {
    try {
      entries = await store.list();
    } catch (error) {
      entries = [];
      statusElement.textContent = error?.message || "Riwayat tidak dapat dibaca di browser ini.";
    }
    if (openId && !entries.some((meta) => meta.id === openId)) {
      await closeDetail();
      statusElement.textContent = "Dokumen yang dibuka sudah tidak ada di riwayat.";
    }
    renderList();
  }

  async function closeDetail() {
    // Detach first: "back" and a tab switch can close the detail at the same
    // time, and the second call must not reach a card the first one cleared.
    const card = openCard;
    const id = openId;
    openCard = null;
    openId = null;
    if (card) {
      await store.flushEdits();
      if (id) store.untrack(id);
      await card.clear().catch(() => {});
    }
    detailView.querySelector("#history-detail-card")?.replaceChildren();
    detailView.hidden = true;
    listView.hidden = false;
    onDocumentInfo("Riwayat ekstraksi", "Tersimpan di browser ini · 24 jam");
  }

  async function openEntry(id) {
    const opened = await store.open(id);
    if (!opened) {
      statusElement.textContent = "Dokumen ini sudah tidak ada di riwayat.";
      await refresh();
      return;
    }
    await closeDetail();
    const { meta, pdf, result } = opened;
    // Riwayat keeps the PDF (a Word file or image is stored as its converted
    // PDF) under the name the user chose, e.g. "invoice.docx".
    const name = meta.name || "dokumen.pdf";
    const file = new File([pdf ?? new Blob([], { type: "application/pdf" })], name, { type: "application/pdf" });
    // v2.35: a document extracted in Single PDF (or Digital / Scan) opens in
    // the Single PDF screen it came from; a Multi-document one in its card.
    if (meta.source !== "multi" && typeof onOpenSingle === "function") {
      await onOpenSingle({ file, result, id, extractedLabel: formatTime(meta.extractedAt) });
      return;
    }
    const card = createDocumentCard(file, 0, { saveToHistory: false });
    openCard = card;
    openId = id;

    listView.hidden = true;
    detailView.hidden = false;
    detailView.querySelector("#history-detail-name").textContent = meta.name;
    detailView.querySelector("#history-detail-meta").textContent =
      `Diekstrak ${formatTime(meta.extractedAt)} · terhapus otomatis dalam ${formatRemaining(Number(meta.expiresAt) - Date.now())}`;
    const chips = detailView.querySelector("#history-page-chips");
    chips.replaceChildren();
    for (const entry of meta.summary?.pageTypes ?? []) {
      const chip = button(`${entry.page} · ${entry.type}`, `history-page-chip history-page-chip-${entry.type}`,
        `Ke halaman ${entry.page} (${entry.type})`);
      chip.addEventListener("click", () => { void card.goToPage(entry.page); });
      chips.append(chip);
    }
    detailView.querySelector("#history-detail-card").replaceChildren(card.element);
    onDocumentInfo(meta.name, `Dari riwayat · ${meta.summary?.pages ?? 0} halaman`);

    if (pdf) await card.preparePreview();
    card.showResult(result, { stateMessage: `Dari riwayat · diekstrak ${formatTime(meta.extractedAt)}` });
    store.track(id, result);
  }

  searchInput.addEventListener("input", renderList);
  clearButton.addEventListener("click", async () => {
    if (Date.now() > clearArmedUntil) {
      clearArmedUntil = Date.now() + 4000;
      clearButton.textContent = "Yakin? Klik lagi";
      setTimeout(() => {
        if (Date.now() >= clearArmedUntil) clearButton.textContent = "Hapus semua";
      }, 4100);
      return;
    }
    clearArmedUntil = 0;
    clearButton.textContent = "Hapus semua";
    await closeDetail();
    const removed = await store.clear();
    for (const meta of removed) {
      if (!meta.documentSha256) continue;
      try { await deleteDocumentCache(meta.documentSha256, meta.summary?.pages ?? 0); } catch { /* best effort */ }
    }
    statusElement.textContent = `${removed.length} dokumen dihapus dari riwayat dan cache server.`;
  });
  root.querySelector("#history-back-button")?.addEventListener("click", () => { void closeDetail(); });
  root.querySelector("#history-detail-delete")?.addEventListener("click", async () => {
    const meta = entries.find((entry) => entry.id === openId);
    if (!meta) return;
    await closeDetail();
    await deleteEverywhere(meta);
    statusElement.textContent = `${meta.name} dihapus dari riwayat dan cache server.`;
  });
  for (const [selector, format] of [["#history-detail-xlsx", "xlsx"], ["#history-detail-csv", "csv"]]) {
    root.querySelector(selector)?.addEventListener("click", async (event) => {
      event.currentTarget.closest("details")?.removeAttribute("open");
      const meta = entries.find((entry) => entry.id === openId);
      if (!meta) return;
      await store.flushEdits();
      try {
        statusElement.textContent = `${await exportEntry(meta, format)} diunduh · ${meta.name}`;
      } catch (error) {
        statusElement.textContent = error?.message || "Ekspor gagal.";
      }
    });
  }

  store.onChange(() => { void refresh(); });

  return {
    /** Called when the Riwayat tab is shown. */
    async show() {
      await refresh();
      clearInterval(ticker);
      ticker = setInterval(() => { void refresh(); }, 60 * 1000);
      if (!openId) onDocumentInfo("Riwayat ekstraksi", "Tersimpan di browser ini · 24 jam");
    },
    /** Called when another tab is shown. */
    async hide() {
      clearInterval(ticker);
      ticker = null;
      await closeDetail();
    },
    refresh,
  };
}
