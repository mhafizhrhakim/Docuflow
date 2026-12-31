/**
 * v2.47 How Single PDF is laid out: "Kiri–kanan" (digital left, scan right) or
 * "Atas–bawah" (preview on top, its table right under it).
 *
 * Atas–bawah and the Digital / Scan tab show one kind of page at a time, in one
 * column as wide as the sheet of paper, so the eye does not travel across the
 * whole screen. A document with both kinds gets the tabs "Digital" and "Scan"
 * above the preview; both are already extracted, so switching is instant.
 * A table with many columns makes the column wider, up to the full screen.
 *
 * Only what is on screen changes: results, edits, Hitung and exports are the same.
 */

const STORAGE_KEY = "docuflow.single-layout";
/** Width of the column: a page at 100% with its margins. */
export const SHEET_WIDTH = 1000;
/** Room a column needs before its text wraps into a tall, narrow strip. */
const COLUMN_WIDTH = 96;

/** The column width for a table: the sheet, or wider when the table needs it. */
export function sheetWidth({ available, columns = 0, overflow = 0, current = SHEET_WIDTH }) {
  const wanted = Math.max(SHEET_WIDTH, columns * COLUMN_WIDTH, overflow > 1 ? current + overflow + 2 : 0);
  return Math.round(Math.min(Math.max(320, available), wanted));
}

/** Which kind is on screen in Atas–bawah, and whether the tabs are needed. */
export function chooseView({ digital = 0, scan = 0, wanted = "digital" }) {
  if (digital && scan) return { view: wanted === "scan" ? "scan" : "digital", tabs: true };
  return { view: scan ? "scan" : "digital", tabs: false };
}

function readLayout() {
  try {
    return globalThis.localStorage?.getItem(STORAGE_KEY) === "stack" ? "stack" : "side";
  } catch {
    return "side";
  }
}

/**
 * @param {object} options
 * @param {HTMLElement} options.root      the Single PDF screen
 * @param {HTMLElement} options.switcher  the two layout buttons ([data-layout-choice])
 * @param {HTMLElement} options.tabs      the Digital / Scan tabs ([data-view-choice])
 * @param {object} options.tables         { digital, scan }: the boxes that hold the tables
 * @param {(view: string) => void} options.onView  another kind of page came on screen
 */
export function createPageLayout({ root, switcher, tabs, tables, onView = () => {} }) {
  let layout = readLayout();
  let counts = { digital: 0, scan: 0 };
  let wanted = "digital";
  let shown = "";
  let frame = 0;

  const filter = () => (["digital", "scan"].includes(root.dataset.pageFilter) ? root.dataset.pageFilter : "");
  const oneColumn = () => Boolean(filter()) || layout === "stack";
  const currentView = () => filter() || chooseView({ ...counts, wanted }).view;

  function measure() {
    frame = 0;
    if (!oneColumn()) {
      root.style.removeProperty("--sheet-width");
      return;
    }
    const box = tables[currentView()];
    if (!box?.isConnected || !root.clientWidth || box.closest(".is-maximized")) return;
    const available = root.clientWidth;
    const columns = Math.max(0, ...[...box.querySelectorAll("table.data-table")]
      .map((table) => Math.max(0, (table.tHead?.rows[0] ?? table.rows[0])?.cells.length - 1 || 0)));
    // Measured at the narrow width first, all in one go, so nothing flickers.
    const { scrollLeft, scrollTop } = box;
    const base = sheetWidth({ available, columns });
    root.style.setProperty("--sheet-width", `${base}px`);
    const width = sheetWidth({ available, columns, overflow: box.scrollWidth - box.clientWidth, current: base });
    root.style.setProperty("--sheet-width", `${width}px`);
    box.scrollLeft = scrollLeft;
    box.scrollTop = scrollTop;
  }

  const later = () => {
    if (!frame) frame = globalThis.requestAnimationFrame(measure);
  };

  function refresh() {
    const choice = chooseView({ ...counts, wanted });
    const stacked = layout === "stack" && !filter();
    root.dataset.layout = oneColumn() ? "stack" : "side";
    root.dataset.view = currentView();
    switcher?.querySelectorAll("[data-layout-choice]").forEach((button) => {
      const on = button.dataset.layoutChoice === layout;
      button.classList.toggle("active", on);
      button.setAttribute("aria-pressed", String(on));
    });
    if (switcher) switcher.hidden = Boolean(filter());
    if (tabs) {
      tabs.hidden = !(stacked && choice.tabs);
      tabs.querySelectorAll("[data-view-choice]").forEach((button) => {
        const kind = button.dataset.viewChoice;
        const on = kind === choice.view;
        button.classList.toggle("active", on);
        button.setAttribute("aria-pressed", String(on));
        button.textContent = `${kind === "scan" ? "Scan" : "Digital"} · ${counts[kind]} halaman`;
      });
    }
    const view = oneColumn() ? currentView() : "";
    if (view !== shown) {
      shown = view;
      onView(view);
    }
    later();
  }

  switcher?.addEventListener("click", (event) => {
    const button = event.target.closest?.("[data-layout-choice]");
    if (!button || button.dataset.layoutChoice === layout) return;
    layout = button.dataset.layoutChoice === "stack" ? "stack" : "side";
    try { globalThis.localStorage?.setItem(STORAGE_KEY, layout); } catch { /* kept for this visit only */ }
    refresh();
  });
  tabs?.addEventListener("click", (event) => {
    const button = event.target.closest?.("[data-view-choice]");
    if (!button) return;
    wanted = button.dataset.viewChoice === "scan" ? "scan" : "digital";
    refresh();
  });

  if (typeof ResizeObserver !== "undefined") new ResizeObserver(later).observe(root);
  if (typeof MutationObserver !== "undefined") {
    const watcher = new MutationObserver(later);
    Object.values(tables).forEach((box) => box && watcher.observe(box, { childList: true, subtree: true }));
  }

  return {
    refresh,
    /** Pages per kind in the open document; a new document starts at its first kind. */
    setCounts(next, { reset = false } = {}) {
      counts = { digital: Number(next.digital) || 0, scan: Number(next.scan) || 0 };
      if (reset) wanted = "digital";
      refresh();
    },
    /** Bring one kind on screen, for example the table a check points to. */
    show(kind) {
      if (!["digital", "scan"].includes(kind) || wanted === kind) return;
      wanted = kind;
      refresh();
    },
    /** "digital" or "scan" when only that kind is on screen, else "". */
    view: () => (oneColumn() ? currentView() : ""),
  };
}
