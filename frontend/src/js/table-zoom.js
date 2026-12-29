/**
 * v2.44 Zoom for the extracted table, at the bottom right of its panel like in
 * Excel: smaller, larger, 100% and "Pas" (every column in view).
 *
 * An enlarged table (⤢ Perbesar) starts at "Pas", because half a screen is
 * often too narrow for all columns; there it does not go below 70% by itself.
 * The panel in the page starts at 100%. Each keeps what the user picks.
 *
 * Only the size on screen changes. Copying and exports are the same.
 */

export const MIN_TABLE_ZOOM = 0.5;
export const MAX_TABLE_ZOOM = 2;
const AUTO_MINIMUM = 0.7;
const STEP = 0.1;

const clamp = (value, low = MIN_TABLE_ZOOM, high = MAX_TABLE_ZOOM) => Math.min(high, Math.max(low, value));

/** The next step up (1) or down (-1): 0.83 goes to 0.9 or 0.8. */
export function stepTableZoom(zoom, direction) {
  const steps = zoom / STEP;
  const next = direction > 0 ? Math.floor(steps + 1e-6) + 1 : Math.ceil(steps - 1e-6) - 1;
  return clamp(Math.round(next * STEP * 100) / 100);
}

/** The zoom at which a table of ``needed`` pixels fits in ``available``; never above 100%. */
export function fitTableZoom(available, needed, minimum = MIN_TABLE_ZOOM) {
  if (!(available > 0) || !(needed > available + 1)) return 1;
  return clamp(Math.floor((available / needed) * 100) / 100, minimum, 1);
}

function makeButton(text, className, title) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = text;
  button.title = title;
  return button;
}

/**
 * @param {object} options
 * @param {HTMLElement} options.panel      the panel that ⤢ Perbesar enlarges
 * @param {HTMLElement} options.container  the scrolling box with the tables
 * @param {HTMLElement} options.footer     the line under it; the buttons go beside it
 */
export function addTableZoom({ panel, container, footer }) {
  if (!panel || !container || !footer || !globalThis.CSS?.supports?.("zoom", "0.5")) return null;
  const chosen = { page: 1, popup: "auto" };
  let zoom = 1;
  let frame = 0;

  const smaller = makeButton("−", "toolbar-button zoom-button", "Perkecil tabel (Ctrl + scroll)");
  const larger = makeButton("+", "toolbar-button zoom-button", "Perbesar tulisan tabel (Ctrl + scroll)");
  const level = makeButton("100%", "toolbar-button table-zoom-level", "Kembali ke 100%");
  const fit = makeButton("Pas", "toolbar-button toolbar-text-button", "Tampilkan semua kolom tanpa menggeser");
  smaller.setAttribute("aria-label", "Perkecil tabel");
  larger.setAttribute("aria-label", "Perbesar tulisan tabel");
  const group = document.createElement("div");
  group.className = "table-zoom";
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "Zoom tabel");
  group.append(smaller, level, larger, fit);
  const bar = document.createElement("div");
  bar.className = "table-status-bar";
  footer.before(bar);
  bar.append(footer, group);

  const place = () => (panel.classList.contains("is-maximized") ? "popup" : "page");
  const write = (value) => {
    zoom = value;
    container.style.setProperty("--table-zoom", String(value));
  };

  /** Measured at 100%, in one go, so nothing is seen of it. */
  function fitted(minimum) {
    const { scrollLeft, scrollTop } = container;
    write(1);
    let value = fitTableZoom(container.clientWidth, container.scrollWidth, minimum);
    write(value);
    // Borders and rounding may still need a percent or two.
    for (let tries = 0; tries < 3 && value > minimum && container.scrollWidth > container.clientWidth + 1; tries += 1) {
      value = Math.round((value - 0.01) * 100) / 100;
      write(value);
    }
    container.scrollLeft = scrollLeft;
    container.scrollTop = scrollTop;
    return value;
  }

  function apply() {
    cancelAnimationFrame(frame);
    frame = 0;
    group.hidden = !container.querySelector("table");
    if (!container.clientWidth) return;
    const wanted = chosen[place()];
    if (wanted === "auto") fitted(AUTO_MINIMUM);
    else if (wanted === "fit") fitted(MIN_TABLE_ZOOM);
    else if (wanted !== zoom) write(wanted);
    level.textContent = `${Math.round(zoom * 100)}%`;
    smaller.disabled = zoom <= MIN_TABLE_ZOOM + 1e-6;
    larger.disabled = zoom >= MAX_TABLE_ZOOM - 1e-6;
    // Lit only when it is true: at its lower limit a very wide table still scrolls.
    fit.setAttribute("aria-pressed", String(typeof wanted === "string" && container.scrollWidth <= container.clientWidth + 1));
  }

  const later = () => { if (!frame) frame = requestAnimationFrame(apply); };

  /** Zoom with the point under the mouse (or the top left corner) held still. */
  function zoomTo(value, clientX = null, clientY = null) {
    const box = container.getBoundingClientRect();
    const x = clientX === null ? 0 : clientX - box.left;
    const y = clientY === null ? 0 : clientY - box.top;
    const at = [(container.scrollLeft + x) / zoom, (container.scrollTop + y) / zoom];
    chosen[place()] = clamp(value);
    apply();
    container.scrollLeft = at[0] * zoom - x;
    container.scrollTop = at[1] * zoom - y;
  }

  smaller.addEventListener("click", () => zoomTo(stepTableZoom(zoom, -1)));
  larger.addEventListener("click", () => zoomTo(stepTableZoom(zoom, 1)));
  level.addEventListener("click", () => zoomTo(1));
  fit.addEventListener("click", () => { chosen[place()] = "fit"; apply(); container.scrollLeft = 0; });
  // Without this Ctrl + scroll would zoom the whole page.
  container.addEventListener("wheel", (event) => {
    if (!event.ctrlKey || !event.deltaY) return;
    event.preventDefault();
    const amount = Math.max(-1, Math.min(1, event.deltaY / 100));
    zoomTo(Math.round(zoom * (1 - amount * STEP) * 100) / 100, event.clientX, event.clientY);
  }, { passive: false });
  panel.addEventListener("docuflow:table-popup", apply);
  // Another page or document, and another width of the panel, fit differently.
  new MutationObserver(later).observe(container, { childList: true });
  new ResizeObserver(later).observe(container);
  apply();
  return { apply, getZoom: () => zoom };
}
