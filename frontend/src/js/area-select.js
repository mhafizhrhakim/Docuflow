/**
 * v2.38 "Pilih area tabel": the user draws a box around a table on the PDF
 * preview, adjusts the column guides, and sees the table it gives right away
 * in the table panel. "Ambil tabel" adds it to the page like a detected table,
 * so it can be edited, copied and exported the same way.
 *
 * v2.39 "Ambil ulang tabel": started from a table's right-click menu, the box
 * and column lines are put where that table is, and the result replaces it
 * ("Ganti Tabel N") instead of being added. Started from the toolbar, a box
 * that covers a detected table offers both "Ganti" and "Tambah". Replacing a
 * table that was edited by hand asks first. Every replacement can be undone.
 *
 * The words come from what the browser already holds: the OCR words of a scan
 * page (page.ocr_words) or the PDF text layer of a digital page. Nothing is
 * read again by OCR and nothing is stored on the server.
 */

import { buildAreaTable } from "./api.js";
import { coveredTable, tableArea, tableColumnLines } from "./area-geometry.js";
import { notifyTableEdited, orderedSourceTables } from "./extraction-table.js";
import { editCount, replaceTableContent, undoTableEdit } from "./table-edit.js";
import { dismissTableToast, noteEditedTable, showTableToast } from "./table-edit-menu.js";

const PREVIEW_DELAY_MS = 200;
const NO_TABLE_STATUSES = new Set(["no_table_detected", "no_tables", "table_found", "not_processed"]);

function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function wordsInside(words, bbox, margin = 2) {
  const [x0, y0, x1, y1] = bbox;
  return words.filter((word) => {
    const values = Array.isArray(word)
      ? word.slice(1, 5).map(Number)
      : [word?.x0, word?.y0, word?.x1, word?.y1].map(Number);
    if (!values.every(Number.isFinite)) return false;
    const cx = (values[0] + values[2]) / 2;
    const cy = (values[1] + values[3]) / 2;
    return cx >= x0 - margin && cx <= x1 + margin && cy >= y0 - margin && cy <= y1 + margin;
  });
}

/**
 * @param {object} options
 * @param {object} options.viewer       pdf-viewer instance of this panel
 * @param {HTMLButtonElement} options.button  toolbar button "Pilih area tabel"
 * @param {HTMLElement} options.toolbar  the viewer toolbar; the mode bar goes under it
 * @param {HTMLElement} options.tableContainer  where the table panel draws its tables
 * @param {Function} options.getContext  () => ({ page, pageNumber, sourceName }) | null
 * @param {Function} options.onExit      redraws the table panel after the mode ends
 */
export function createAreaSelector({ viewer, button, toolbar, tableContainer, getContext, onExit }) {
  let active = null;
  let timer = null;
  let request = null;

  const bar = element("div", "area-mode-bar");
  bar.hidden = true;
  bar.setAttribute("role", "region");
  bar.setAttribute("aria-label", "Pilih area tabel");
  const text = element("p", "area-mode-text");
  const headerLabel = element("label", "area-mode-check");
  const headerCheck = document.createElement("input");
  headerCheck.type = "checkbox";
  headerLabel.append(headerCheck, " Baris pertama jadi header");
  const cancelButton = element("button", "button button-small", "Batal");
  cancelButton.type = "button";
  const takeButton = element("button", "button button-small button-primary", "Ambil tabel");
  takeButton.type = "button";
  takeButton.disabled = true;
  const addButton = element("button", "button button-small", "Tambah sebagai tabel baru");
  addButton.type = "button";
  addButton.hidden = true;
  const overlapTag = element("span", "area-mode-overlap");
  overlapTag.hidden = true;
  const actions = element("div", "area-mode-actions");
  actions.append(headerLabel, cancelButton, addButton, takeButton);
  const info = element("div", "area-mode-info");
  info.append(text, overlapTag);
  bar.append(info, actions);
  toolbar?.after(bar);

  function setBarText() {
    const target = active?.retake;
    const lead = element("strong", "", target ? `Ambil ulang Tabel ${target.number}.` : "Pilih area tabel.");
    text.replaceChildren(lead, target
      ? ` Kotak dan garis kolom sudah diambil dari Tabel ${target.number}. Geser garis yang salah, klik dua kali di dalam kotak untuk menambah garis, lalu klik Ganti Tabel ${target.number}.`
      : " Tarik kotak di sekitar tabel, lalu geser garis biru untuk mengatur batas kolom. Klik dua kali di dalam kotak untuk menambah garis.");
  }

  /** The table the result would replace: the one picked from its menu, or one the box covers. */
  function replaceTarget() {
    if (!active) return null;
    if (active.retake) return active.retake;
    return active.covered ?? null;
  }

  function setActionButtons() {
    const target = replaceTarget();
    const ready = canTake();
    takeButton.textContent = target ? `Ganti Tabel ${target.number}` : "Ambil tabel";
    takeButton.disabled = !ready;
    // From the menu the choice is already made; from the toolbar both stay open.
    addButton.hidden = !(target && !active?.retake);
    addButton.disabled = !ready;
    overlapTag.hidden = !(target && !active?.retake);
    overlapTag.textContent = target ? `⚠ Kotak ini menimpa Tabel ${target.number}` : "";
  }

  function setButtonState() {
    if (!button) return;
    button.classList.toggle("is-active", Boolean(active));
    button.setAttribute("aria-pressed", active ? "true" : "false");
    const context = getContext?.();
    button.disabled = !active && !(context?.page && viewer.isReady());
  }

  async function pageWords() {
    if (active.words) return active.words;
    const { page, pageNumber } = active.context;
    if (Array.isArray(page?.ocr_words) && page.ocr_words.length) {
      active.words = page.ocr_words;
    } else if (page?.ocr_applied) {
      active.words = [];
      active.wordsMissing = true;
    } else {
      active.words = await viewer.getPageTextWords(pageNumber);
    }
    return active.words;
  }

  function previewNote(content) {
    const note = element("div", "area-preview-note");
    if (typeof content === "string") note.textContent = content;
    else note.append(...content);
    return note;
  }

  /** Draw the current preview (or the instructions) into the table panel. */
  function paint() {
    if (!active || !tableContainer) return;
    const { pageNumber } = active.context;
    const wrap = element("div", "area-preview");
    const title = element("div", "extracted-table-title");
    const table = active.table;
    const columns = table ? Number(table.column_count) || 0 : 0;
    const rows = table ? Number(table.row_count) || 0 : 0;
    const target = replaceTarget();
    const name = active.retake ? `Pengganti Tabel ${active.retake.number}` : "Tabel dari area pilihan";
    title.append(element(
      "span",
      "extracted-table-title-text",
      table ? `${name} · ${columns} kolom · ${rows} baris · halaman ${pageNumber}` : `${name} · halaman ${pageNumber}`,
    ));
    if (active.loading) title.append(element("span", "area-preview-busy", "Memperbarui…"));
    wrap.append(title);

    if (active.error) {
      wrap.append(previewNote(active.error));
    } else if (!active.selection?.bbox) {
      wrap.append(previewNote("Tarik kotak di sekeliling tabel pada pratinjau PDF. Hasilnya langsung muncul di sini."));
    } else if (table && rows === 0 && !(table.headers ?? []).some((value) => String(value ?? "").trim())) {
      wrap.append(previewNote("Tidak ada teks di dalam kotak. Perbesar kotaknya sampai menutupi isi tabel."));
    } else if (table) {
      if (active.retake) {
        wrap.append(previewNote([
          `Pratinjau, belum disimpan. Tabel ${target.number} baru diganti setelah `,
          element("strong", "", `Ganti Tabel ${target.number}`),
          ", dan masih bisa diurungkan.",
        ]));
      } else if (target) {
        wrap.append(previewNote([
          "Pratinjau, belum disimpan. Pilih ",
          element("strong", "", `Ganti Tabel ${target.number}`),
          " untuk mengganti tabel hasil deteksi, atau ",
          element("strong", "", "Tambah sebagai tabel baru"),
          " untuk menyimpan keduanya.",
        ]));
      } else {
        wrap.append(previewNote([
          "Pratinjau, belum disimpan. Isinya ikut berubah saat kotak atau garis kolom digeser. Tabel baru disimpan setelah ",
          element("strong", "", "Ambil tabel"),
          ".",
        ]));
      }
      const doubtful = Array.isArray(table.review_issues) ? table.review_issues.length : 0;
      if (doubtful) {
        const flag = element("div", "area-preview-flag");
        flag.append(
          element("strong", "", `${doubtful} sel perlu dicek`),
          " · dibaca OCR dengan yakin rendah, cocokkan dengan PDF",
        );
        wrap.append(flag);
      }
      wrap.append(previewTable(target ? replacementContent(target) : table));
    }
    tableContainer.replaceChildren(wrap);
  }

  function previewTable(table) {
    const node = element("table", "data-table extracted-data-table area-preview-table");
    const width = Math.max(1, Number(table.column_count) || 0);
    const headers = Array.isArray(table.headers) ? table.headers : [];
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");
    for (let column = 0; column < width; column += 1) {
      headRow.append(element("th", "", String(headers[column] ?? "")));
    }
    thead.append(headRow);
    const tbody = document.createElement("tbody");
    const flags = Array.isArray(table.cell_review_flags) ? table.cell_review_flags : [];
    (Array.isArray(table.rows) ? table.rows : []).forEach((row, rowIndex) => {
      const tr = document.createElement("tr");
      for (let column = 0; column < width; column += 1) {
        const value = String((Array.isArray(row) ? row[column] : "") ?? "");
        const cell = element("td", "", value);
        if (/^[-–(]?\s*[$€£¥₹]?\s*\d[\d.,]*\)?%?$/.test(value.trim())) cell.classList.add("is-numeric");
        if (flags[rowIndex]?.[column]) {
          cell.classList.add("cell-needs-review");
          cell.title = "Dibaca OCR dengan yakin rendah; cocokkan dengan PDF";
        }
        tr.append(cell);
      }
      tbody.append(tr);
    });
    node.append(thead, tbody);
    return node;
  }

  function schedulePreview() {
    clearTimeout(timer);
    timer = setTimeout(() => { void refreshPreview(); }, PREVIEW_DELAY_MS);
  }

  async function refreshPreview() {
    if (!active?.selection?.bbox) return;
    const session = active;
    request?.abort();
    const controller = new AbortController();
    request = controller;
    session.loading = true;
    session.error = "";
    paint();
    try {
      const words = await pageWords();
      if (session !== active) return;
      if (session.wordsMissing) {
        session.table = null;
        session.error = "Teks hasil OCR untuk halaman ini belum tersedia di hasil yang sedang dibuka. Analisis ulang PDF-nya dulu, lalu coba lagi.";
        return;
      }
      const { bbox, columns } = session.selection;
      const inside = wordsInside(words, bbox);
      let tableLines = null;
      if (!session.retake) {
        const covered = coveredTable(orderedSourceTables(session.context.page.tables), bbox);
        session.covered = covered ? { table: covered.table, number: covered.number } : null;
        // A box over a detected table starts from that table's column lines.
        if (covered && !session.columnsTouched) {
          const lines = tableColumnLines(covered.table, wordsInside(words, bbox, 4));
          if (lines.length) tableLines = lines;
        }
      }
      const table = await buildAreaTable({
        words: inside,
        bbox,
        columns: session.columnsTouched ? columns : tableLines,
        firstRowHeader: headerCheck.checked,
        signal: controller.signal,
      });
      if (session !== active) return;
      session.table = table;
      if (!session.columnsTouched) viewer.setAreaColumns(table.columns ?? []);
    } catch (error) {
      if (error?.name === "AbortError" || session !== active) return;
      session.table = null;
      session.error = error?.message || "Tabel dari area ini gagal dibuat.";
    } finally {
      if (session === active && request === controller) {
        session.loading = false;
        setActionButtons();
        paint();
      }
    }
  }

  function canTake() {
    const table = active?.table;
    if (!table || active.loading || active.error) return false;
    return (Number(table.row_count) || 0) > 0;
  }

  /**
   * Start the mode. With ``replaceTable`` (from the table's right-click
   * menu) the box and the column lines are put where that table is.
   */
  function start({ replaceTable = null } = {}) {
    const context = getContext?.();
    if (active || !context?.page || !viewer.isReady()) return false;
    let retake = null;
    if (replaceTable) {
      const ordered = orderedSourceTables(context.page.tables);
      const position = ordered.indexOf(replaceTable);
      if (position < 0 || !tableArea(replaceTable)) return false;
      retake = { table: replaceTable, number: position + 1 };
    }
    active = {
      context,
      retake,
      covered: null,
      selection: null,
      columnsTouched: false,
      table: null,
      words: null,
      loading: false,
      error: "",
    };
    headerCheck.checked = false;
    setBarText();
    setActionButtons();
    // A toast about an earlier edit would cover the preview.
    dismissTableToast();
    viewer.startAreaSelection({
      onChange: (selection) => {
        if (!active) return;
        active.selection = selection;
        if (selection.reason === "columns") active.columnsTouched = true;
        if (selection.reason === "box" && !active.columnsTouched) active.selection.columns = [];
        takeButton.disabled = true;
        addButton.disabled = true;
        schedulePreview();
      },
    });
    bar.hidden = false;
    setButtonState();
    paint();
    if (retake) void placeOnTable(active);
    return true;
  }

  async function placeOnTable(session) {
    const words = await pageWords();
    if (session !== active) return;
    const bbox = tableArea(session.retake.table);
    const columns = tableColumnLines(session.retake.table, wordsInside(words, bbox, 4));
    if (!viewer.setAreaSelection({ bbox, columns })) return;
    session.selection = { ...viewer.getAreaSelection(), reason: "box" };
    session.columnsTouched = true;
    schedulePreview();
  }

  function finish() {
    clearTimeout(timer);
    request?.abort();
    request = null;
    active = null;
    viewer.stopAreaSelection();
    bar.hidden = true;
    setButtonState();
  }

  function cancel() {
    if (!active) return;
    finish();
    onExit?.();
  }

  function take() {
    if (!canTake()) return;
    const target = replaceTarget();
    if (!target) {
      addTable();
      return;
    }
    if (editCount(target.table) > 0) {
      confirmReplace(target);
      return;
    }
    replaceTable(target);
  }

  /** The new table's content, with the old headers kept when nothing else names the columns. */
  function replacementContent(target) {
    const content = { ...active.table, table_title: "Area pilihan", table_title_source: "area" };
    const headers = Array.isArray(target.table.headers) ? target.table.headers : [];
    const hasHeaders = (content.headers ?? []).some((value) => String(value ?? "").trim());
    if (!hasHeaders && headers.length === Number(content.column_count) && headers.some((value) => String(value ?? "").trim())) {
      content.headers = [...headers];
      content.header_rows = [[...headers]];
      content.header_detected = true;
    }
    return content;
  }

  function replaceTable(target) {
    const content = replacementContent(target);
    const { pageNumber } = active.context;
    if (!replaceTableContent(target.table, content)) return;
    target.table.source_page = pageNumber;
    target.table.page_number = pageNumber;
    finish();
    noteEditedTable(tableContainer, target.table);
    notifyTableEdited();
    onExit?.();
    showTableToast(tableContainer, `Tabel ${target.number} diganti dengan tabel dari area pilihan.`, () => {
      undoTableEdit(target.table);
      notifyTableEdited();
      onExit?.();
    });
  }

  function confirmReplace(target) {
    const dialog = element("dialog", "split-dialog area-replace-dialog");
    const form = element("form", "split-dialog-form");
    form.method = "dialog";
    const count = editCount(target.table);
    const list = element("ul", "area-replace-points");
    const undoItem = element("li");
    undoItem.append("Masih bisa diurungkan lewat ", element("strong", "", "Urungkan"), " atau Ctrl+Z.");
    const keepItem = element("li");
    keepItem.append("Kalau ingin menyimpan keduanya, pilih ", element("strong", "", "Tambah sebagai tabel baru"), ".");
    list.append(undoItem, keepItem);
    const actionsRow = element("div", "split-dialog-actions");
    const cancel = element("button", "button button-small", "Batal");
    cancel.type = "button";
    const keep = element("button", "button button-small", "Tambah sebagai tabel baru");
    keep.type = "button";
    const confirm = element("button", "button button-small button-primary", `Ganti Tabel ${target.number}`);
    confirm.type = "button";
    actionsRow.append(cancel, keep, confirm);
    form.append(
      element("h3", "", `Ganti Tabel ${target.number}?`),
      element("p", "split-dialog-intro", `Tabel ${target.number} sudah diubah manual (${count} perubahan). Kalau diganti, perubahan itu ikut terganti oleh tabel dari area pilihan.`),
      list,
      actionsRow,
    );
    dialog.append(form);
    cancel.addEventListener("click", () => dialog.close());
    keep.addEventListener("click", () => { dialog.close(); if (active) addTable(); });
    confirm.addEventListener("click", () => { dialog.close(); if (active) replaceTable(target); });
    dialog.addEventListener("close", () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
    confirm.focus();
  }

  function addTable() {
    if (!canTake()) return;
    const { page, pageNumber } = active.context;
    const tables = Array.isArray(page.tables) ? page.tables : (page.tables = []);
    const indexes = tables.map((item) => Number(item?.table_index)).filter(Number.isFinite);
    const table = {
      ...active.table,
      table_index: indexes.length ? Math.max(...indexes) + 1 : 0,
      source_page: pageNumber,
      page_number: pageNumber,
      table_title: "Area pilihan",
      table_title_source: "area",
    };
    const previousStatus = page.table_extraction_status;
    tables.push(table);
    if (NO_TABLE_STATUSES.has(String(previousStatus))) page.table_extraction_status = "table_found";
    finish();
    notifyTableEdited();
    onExit?.();
    showTableToast(tableContainer, "Tabel dari area pilihan ditambahkan ke halaman ini.", () => {
      const position = tables.indexOf(table);
      if (position >= 0) tables.splice(position, 1);
      page.table_extraction_status = previousStatus;
      notifyTableEdited();
      onExit?.();
    });
  }

  button?.addEventListener("click", () => {
    if (active) cancel();
    else start();
  });
  cancelButton.addEventListener("click", cancel);
  takeButton.addEventListener("click", take);
  addButton.addEventListener("click", addTable);
  headerCheck.addEventListener("change", () => {
    if (active?.selection?.bbox) {
      takeButton.disabled = true;
      addButton.disabled = true;
      schedulePreview();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (!active || event.key !== "Escape") return;
    if (document.querySelector("dialog[open]")) return;
    event.preventDefault();
    cancel();
  });

  return {
    start,
    cancel,
    paint,
    isActive: () => Boolean(active),
    /** The view calls this on every page event; another page ends the mode. */
    syncPage(pageNumber) {
      if (active && Number(pageNumber) !== Number(active.context.pageNumber)) cancel();
      setButtonState();
    },
    refresh: setButtonState,
  };
}
