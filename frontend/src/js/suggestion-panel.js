/**
 * v2.36 "Saran (n)": the table toolbar button, its list of suggestions, the
 * marks inside table cells and the small box that opens on a mark.
 *
 * One panel per document (Single PDF scan table, each Multi-document card).
 * Suggestions come from document-suggestions.js; applying one goes through
 * applyOcrCorrectionSuggestion, so the source text and provenance are kept and
 * the change reaches copy, export and Riwayat like any other edit.
 */
import {
  computeDocumentSuggestions,
  describeSuggestion,
  formatPageList,
  pageNumbersOf,
  suggestionCellValue,
} from "./document-suggestions.js";
import { applyOcrCorrectionSuggestion, notifyTableEdited } from "./extraction-table.js";
import { markCellEdited, recordEdit, snapshotTable } from "./table-edit.js";
import { getAcceptedCorrectionRules, recordCorrectionDecision } from "./correction-library.js";

const PUNCTUATION_NAMES = {
  ".": "titik", ",": "koma", ";": "titik koma", ":": "titik dua",
  '"': "tanda kutip", "“": "tanda kutip buka", "”": "tanda kutip tutup", "'": "apostrof",
  "`": "aksen", "°": "tanda derajat", "*": "bintang",
};
const isWord = (text) => /^[\p{L}\p{M}]+$/u.test(text);

let learnedRulesPromise = null;
function loadLearnedRules() {
  if (!learnedRulesPromise) {
    learnedRulesPromise = getAcceptedCorrectionRules({ limit: 500 }).catch(() => []);
  }
  return learnedRulesPromise;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function button(text, className, title) {
  const node = element("button", `button button-small ${className}`.trim(), text);
  node.type = "button";
  if (title) node.title = title;
  return node;
}

/** "trom → from", or "titik → koma" for punctuation. */
function changeLabel(group) {
  const label = element("span", "suggestion-change");
  // A lone "." or "," is hard to see; punctuation is named instead.
  const name = (text) => (isWord(text) ? text : PUNCTUATION_NAMES[text] ?? text);
  const from = element("del", "", name(group.original));
  const to = element("ins", "", name(group.suggestion));
  label.append(from, element("span", "suggestion-arrow", "→"), to);
  return label;
}

const sameOccurrence = (left, right) => left.table === right.table
  && left.rowIndex === right.rowIndex && left.columnIndex === right.columnIndex && left.start === right.start;

/* ---------- The box that opens on a mark in a cell ---------- */

let popover = null;
let popoverAnchor = null;
function closePopover({ restoreFocus = false } = {}) {
  if (!popover || popover.hidden) return;
  popover.hidden = true;
  const anchor = popoverAnchor;
  popoverAnchor?.classList.remove("is-open");
  popoverAnchor = null;
  if (restoreFocus && anchor?.isConnected) anchor.focus({ preventScroll: true });
}
function ensurePopover() {
  if (popover) return popover;
  popover = element("div", "suggestion-popover");
  popover.hidden = true;
  popover.setAttribute("role", "dialog");
  popover.setAttribute("aria-label", "Saran penggantian");
  document.body.append(popover);
  document.addEventListener("pointerdown", (event) => {
    if (popover.hidden) return;
    if (popover.contains(event.target) || popoverAnchor?.contains(event.target)) return;
    closePopover();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || popover.hidden) return;
    event.preventDefault();
    event.stopPropagation();
    closePopover({ restoreFocus: true });
  }, true);
  window.addEventListener("resize", () => closePopover());
  // Arrow keys move between the box's buttons instead of turning the page.
  popover.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"].includes(event.key)) return;
    event.stopPropagation();
    event.preventDefault();
    const buttons = [...popover.querySelectorAll("button")];
    const index = buttons.indexOf(document.activeElement);
    const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0;
    if (step) buttons[(index + step + buttons.length) % buttons.length]?.focus();
  });
  // The box follows its word when the table or the page scrolls (a scroll
  // event can arrive a frame after the click that opened the box), and closes
  // once the word has scrolled out of sight.
  let following = false;
  document.addEventListener("scroll", () => {
    if (popover.hidden || following) return;
    following = true;
    requestAnimationFrame(() => {
      following = false;
      if (popover.hidden || !popoverAnchor) return;
      if (!popoverAnchor.isConnected) { closePopover(); return; }
      const box = popoverAnchor.getBoundingClientRect();
      const frame = popoverAnchor.closest(".data-table-wrap")?.getBoundingClientRect();
      const inView = box.bottom > 0 && box.top < document.documentElement.clientHeight
        && (!frame || (box.bottom > frame.top && box.top < frame.bottom));
      if (inView) placePopover(popoverAnchor);
      else closePopover();
    });
  }, true);
  return popover;
}
function placePopover(anchor) {
  const box = anchor.getBoundingClientRect();
  const width = popover.offsetWidth;
  const height = popover.offsetHeight;
  const viewportWidth = document.documentElement.clientWidth;
  const viewportHeight = document.documentElement.clientHeight;
  let left = Math.min(Math.max(8, box.left), viewportWidth - width - 8);
  let top = box.bottom + 6;
  if (top + height > viewportHeight - 8) top = Math.max(8, box.top - height - 6);
  popover.style.left = `${Math.round(left + window.scrollX)}px`;
  popover.style.top = `${Math.round(top + window.scrollY)}px`;
}

/* ---------- The panel ---------- */

/**
 * @param {object} options
 *   actions: the table toolbar the "Saran" button joins.
 *   before: toolbar element the button goes in front of (optional).
 *   panelBefore: the element the list is placed above (the table container).
 *   getPages(): the document's result pages.
 *   showPage(pageNumber): open that page in the pane; resolves once rendered.
 *   rerender(): render the current page again after a change.
 *   tableRoot(): where the rendered tables are (for marks and highlights).
 *   label: what the button's aria-label calls the document.
 */
export function createSuggestionPanel({
  actions,
  before = null,
  panelBefore,
  getPages,
  showPage = async () => {},
  rerender = () => {},
  tableRoot,
  label = "dokumen",
}) {
  const toggle = button("", "suggestion-toggle", "Saran penggantian dari teks yang berulang di dokumen ini");
  toggle.hidden = true;
  toggle.setAttribute("aria-expanded", "false");
  const toggleText = element("span", "", "Saran");
  const toggleCount = element("span", "suggestion-count", "0");
  toggle.append(toggleText, toggleCount);
  if (before && before.parentNode === actions) actions.insertBefore(toggle, before);
  else actions.append(toggle);

  const panel = element("section", "suggestion-panel");
  panel.hidden = true;
  panel.setAttribute("aria-label", `Saran penggantian ${label}`);
  const head = element("div", "suggestion-panel-head");
  const summary = element("p", "suggestion-summary");
  const close = button("✕", "button-quiet suggestion-panel-close", "Tutup daftar saran");
  close.setAttribute("aria-label", "Tutup daftar saran");
  head.append(summary, close);
  const list = element("ul", "suggestion-list");
  panel.append(head, list);
  panelBefore.parentNode.insertBefore(panel, panelBefore);

  let state = computeDocumentSuggestions([], {});
  let learnedRules = [];
  let open = false;
  const nextIndex = new Map();

  const currentGroup = (group) => state.groups.find((item) => item.id === group.id) ?? null;
  const renderedMarks = () => [...(tableRoot()?.querySelectorAll?.(".suggestion-mark") ?? [])];

  function setOpen(value) {
    open = value;
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    toggle.classList.toggle("is-open", open);
    if (!open) highlight(null);
    updateToggle();
  }

  function updateToggle() {
    const count = state.groups.length;
    toggleCount.textContent = String(count);
    toggle.hidden = count === 0 && !open;
    toggle.setAttribute("aria-label", count
      ? `Saran penggantian: ${count} saran untuk ${state.cellCount} sel`
      : "Saran penggantian: tidak ada saran");
  }

  function highlight(group) {
    renderedMarks().forEach((mark) => {
      mark.classList.toggle("is-highlighted", Boolean(group) && mark.__suggestion?.group.id === group.id);
    });
  }

  function renderList() {
    const groups = state.groups;
    summary.replaceChildren();
    if (!groups.length) {
      summary.textContent = "Semua saran sudah ditangani.";
      list.replaceChildren();
      return;
    }
    summary.append(
      element("strong", "", `${groups.length} saran`),
      ` untuk ${state.cellCount} sel, dari teks yang berulang di dokumen ini. Tidak ada yang berubah sebelum kamu pilih Ganti.`,
    );
    list.replaceChildren(...groups.map((group) => {
      const item = element("li", "suggestion-item");
      const count = group.occurrences.length;
      const meta = element("span", "suggestion-meta", [`${count} sel`, formatPageList(pageNumbersOf(group))].filter(Boolean).join(" · "));
      const reason = element("p", "suggestion-reason", describeSuggestion(group));
      const show = button("Lihat", "button-quiet suggestion-show", "Tunjukkan sel berikutnya dan lokasinya di PDF");
      const apply = button(count > 1 ? `Ganti semua (${count})` : "Ganti", "suggestion-apply",
        count > 1 ? `Ganti di ${count} sel` : "Ganti di sel ini");
      const ignore = button("Abaikan", "button-quiet suggestion-ignore", count > 1 ? `Biarkan ${count} sel apa adanya` : "Biarkan sel ini apa adanya");
      show.addEventListener("click", () => void showNext(group));
      apply.addEventListener("click", () => void applyGroup(group, group.occurrences));
      ignore.addEventListener("click", () => ignoreGroup(group, group.occurrences));
      const buttons = element("div", "suggestion-actions");
      buttons.append(show, apply, ignore);
      item.append(changeLabel(group), meta, buttons, reason);
      item.addEventListener("pointerenter", () => highlight(group));
      item.addEventListener("pointerleave", () => highlight(null));
      item.addEventListener("focusin", () => highlight(group));
      item.addEventListener("focusout", () => highlight(null));
      return item;
    }));
  }

  function refresh() {
    state = computeDocumentSuggestions(getPages() ?? [], { learnedRules });
    updateToggle();
    if (open) renderList();
    closePopover();
  }

  function afterChange() {
    notifyTableEdited();
    refresh();
    rerender();
  }

  async function applyGroup(group, occurrences) {
    const live = currentGroup(group);
    if (!live) return;
    // Within one cell, apply from the end so earlier positions stay valid.
    const wanted = live.occurrences
      .filter((occurrence) => occurrences.some((item) => sameOccurrence(item, occurrence)))
      .sort((left, right) => right.start - left.start);
    let applied = 0;
    // v2.38: a replacement is an edit like any other: undoable per table and
    // marked on the cell.
    const before = new Map();
    const changed = new Map();
    wanted.forEach((occurrence) => {
      if (!before.has(occurrence.table)) before.set(occurrence.table, snapshotTable(occurrence.table));
    });
    wanted.forEach((occurrence) => {
      const value = suggestionCellValue(occurrence.table, occurrence.rowIndex, occurrence.columnIndex);
      if (value.slice(occurrence.start, occurrence.end) !== occurrence.original) return;
      const outcome = applyOcrCorrectionSuggestion(
        occurrence.table,
        { row_index: occurrence.rowIndex, column_index: occurrence.columnIndex, raw_value: value },
        { start: occurrence.start, end: occurrence.end, original: occurrence.original, suggestion: occurrence.suggestion, basis: live.basis },
      );
      if (outcome.applied) {
        applied += 1;
        if (!changed.has(occurrence.table)) changed.set(occurrence.table, []);
        changed.get(occurrence.table).push([occurrence.rowIndex, occurrence.columnIndex]);
      }
    });
    if (!applied) return;
    changed.forEach((cells, table) => {
      recordEdit(table, before.get(table));
      cells.forEach(([row, column]) => markCellEdited(table, row, column));
    });
    afterChange();
    if (live.basis === "document" && isWord(live.original)) {
      // Remember it: the same misreading in this column of a later document is
      // offered even when that document repeats the text too few times.
      try {
        await recordCorrectionDecision({
          original: live.original,
          suggestion: live.suggestion,
          decision: "accepted",
          column_context: live.columns[0] ?? "",
          language: "auto",
          domains: ["invoice", "procurement", "shipping"],
        });
        learnedRulesPromise = null;
        learnedRules = await loadLearnedRules();
      } catch { /* The change itself is kept; only the reminder is lost. */ }
    }
  }

  function ignoreGroup(group, occurrences) {
    const live = currentGroup(group);
    if (!live) return;
    live.occurrences
      .filter((occurrence) => occurrences.some((item) => sameOccurrence(item, occurrence)))
      .forEach((occurrence) => {
        const table = occurrence.table;
        table.manual_ignored_ocr_corrections = [
          ...(Array.isArray(table.manual_ignored_ocr_corrections) ? table.manual_ignored_ocr_corrections : []),
          { row_index: occurrence.rowIndex, column_index: occurrence.columnIndex, original: occurrence.original, suggestion: occurrence.suggestion },
        ];
      });
    afterChange();
  }

  function findMark(occurrence) {
    return renderedMarks().find((mark) => mark.__suggestion && sameOccurrence(mark.__suggestion, occurrence)) ?? null;
  }

  async function showNext(group) {
    const live = currentGroup(group);
    if (!live) return;
    const index = (nextIndex.get(live.id) ?? 0) % live.occurrences.length;
    nextIndex.set(live.id, index + 1);
    const occurrence = live.occurrences[index];
    await showPage(occurrence.pageNumber);
    const mark = findMark(occurrence);
    if (!mark) return;
    mark.scrollIntoView({ block: "center", inline: "nearest", behavior: "smooth" });
    mark.classList.remove("is-flash");
    void mark.offsetWidth;
    mark.classList.add("is-flash");
    if (open) highlight(live);
    const cell = mark.closest("td");
    cell?.dispatchEvent(new CustomEvent("docuflow:locate", { bubbles: true }));
  }

  function openPopover(mark) {
    const occurrence = mark.__suggestion;
    const live = occurrence ? currentGroup(occurrence.group) : null;
    if (!live) return;
    ensurePopover();
    if (popoverAnchor === mark && !popover.hidden) {
      closePopover();
      return;
    }
    closePopover();
    const count = live.occurrences.length;
    const reason = element("p", "suggestion-reason", describeSuggestion(live));
    const buttons = element("div", "suggestion-actions");
    const applyOne = button("Ganti", "button-primary", "Ganti di sel ini");
    applyOne.addEventListener("click", () => { closePopover(); void applyGroup(live, [occurrence]); });
    buttons.append(applyOne);
    if (count > 1) {
      const applyAll = button(`Ganti semua (${count})`, "", `Ganti di ${count} sel${formatPageList(pageNumbersOf(live)) ? `, ${formatPageList(pageNumbersOf(live))}` : ""}`);
      applyAll.addEventListener("click", () => { closePopover(); void applyGroup(live, live.occurrences); });
      buttons.append(applyAll);
    }
    const ignoreOne = button("Abaikan", "", "Biarkan sel ini apa adanya");
    ignoreOne.addEventListener("click", () => { closePopover(); ignoreGroup(live, [occurrence]); });
    buttons.append(ignoreOne);
    popover.replaceChildren(changeLabel(live), reason, buttons);
    popover.hidden = false;
    popoverAnchor = mark;
    mark.classList.add("is-open");
    placePopover(mark);
    applyOne.focus({ preventScroll: true });
  }

  toggle.addEventListener("click", () => {
    setOpen(!open);
    if (open) renderList();
  });
  close.addEventListener("click", () => {
    setOpen(false);
    toggle.focus({ preventScroll: true });
  });
  // Any edit (a typed cell, an accepted suggestion elsewhere) can change what
  // the document repeats; the count follows. The table itself is not redrawn
  // here, so a cell being typed in is never interrupted.
  const onEdited = () => {
    if (!getPages()?.length) return;
    state = computeDocumentSuggestions(getPages(), { learnedRules });
    updateToggle();
    if (open) renderList();
  };
  document.addEventListener("docuflow:table-edited", onEdited);

  void loadLearnedRules().then((rules) => {
    learnedRules = rules;
    if (getPages()?.length) {
      refresh();
      rerender();
    }
  });

  return {
    /** Recompute for the document now shown. */
    refresh,
    reset() {
      state = computeDocumentSuggestions([], {});
      nextIndex.clear();
      setOpen(false);
      closePopover();
    },
    // Used by the table renderer.
    marksFor: (table, rowIndex, columnIndex) => state.marksFor(table, rowIndex, columnIndex),
    open: openPopover,
    close: () => closePopover(),
    /** The document card is gone (Multi-document). */
    destroy() {
      document.removeEventListener("docuflow:table-edited", onEdited);
      closePopover();
    },
    get count() { return state.groups.length; },
  };
}
