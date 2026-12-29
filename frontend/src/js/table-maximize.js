/**
 * "Perbesar" for an extraction-table panel (v2.33): a side popup.
 *
 * The panel opens as a popup over the half of the screen it belongs to: a
 * panel on the left half (digital pages, left document card) fills the left
 * half, one on the right half (scan pages, right card) the right half. A
 * panel spanning the whole width opens on the right. The other half stays
 * uncovered and usable, so the PDF beside it can be read and scrolled while
 * checking the table. A placeholder keeps the page layout from jumping.
 * Close with ✕, the same button, or Esc. One popup at a time.
 *
 * With a ``companion`` (the panel's PDF preview) the preview opens on the
 * other half at the same time: scan table on the right, its scan preview on
 * the left, and the other way round for digital pages. Below 1100 px there
 * is no room for both halves; the table then opens alone, nearly full width.
 */

import { attachFullScreenButton } from "./full-screen.js";

let activePanel = null;

function sideOf(panel) {
  const rect = panel.getBoundingClientRect();
  const viewport = window.innerWidth || document.documentElement.clientWidth || 0;
  const centre = rect.left + rect.width / 2;
  // A panel wider than ~70% of the screen sits in both halves: use the right.
  if (rect.width > viewport * 0.7) return "right";
  return centre < viewport / 2 ? "left" : "right";
}

function setLabels(button, enlarged) {
  button.setAttribute("aria-pressed", String(enlarged));
  button.textContent = enlarged ? "⤡ Kecilkan" : "⤢ Perbesar";
  button.title = enlarged ? "Tutup popup tabel (Esc)" : "Buka tabel sebagai popup di separuh layar";
}

const SIDE_BY_SIDE_MIN_WIDTH = 1100;

function blockHeight(element) {
  const rect = element.getBoundingClientRect();
  if (rect.height > 0) return rect.height;
  // display: contents wrappers have no box of their own: measure the children.
  const boxes = Array.from(element.children).map((child) => child.getBoundingClientRect()).filter((box) => box.height > 0);
  if (!boxes.length) return 0;
  return Math.max(...boxes.map((box) => box.bottom)) - Math.min(...boxes.map((box) => box.top));
}

function lift(element, side, className) {
  const placeholder = document.createElement("div");
  placeholder.className = "table-popup-placeholder";
  placeholder.style.height = `${Math.round(blockHeight(element))}px`;
  element.after(placeholder);
  element.classList.add(className, side === "left" ? "is-popup-left" : "is-popup-right");
  return placeholder;
}

/** Tell the keyboard navigation which pane is enlarged (v2.34). */
function announce(panel, open) {
  if (typeof CustomEvent !== "function") return;
  panel.dispatchEvent(new CustomEvent("docuflow:table-popup", { bubbles: true, detail: { open } }));
}

export function addTableMaximizeButton(panel, actions, { label = "tabel", companion = null } = {}) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "button button-small table-maximize-button";
  button.setAttribute("aria-label", `Perbesar ${label}`);

  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.className = "button button-small table-popup-close";
  closeButton.textContent = "✕";
  closeButton.title = "Tutup popup (Esc)";
  closeButton.setAttribute("aria-label", `Tutup popup ${label}`);
  closeButton.hidden = true;

  // The popup covers the header, so it has its own "Layar penuh" (v2.43.1).
  const fullScreenButton = document.createElement("button");
  fullScreenButton.type = "button";
  fullScreenButton.className = "button button-small full-screen-button table-popup-full-screen";
  attachFullScreenButton(fullScreenButton);

  let placeholder = null;
  let companionPlaceholder = null;
  let liftedCompanion = null;

  const close = () => {
    if (!panel.classList.contains("is-maximized")) return;
    panel.classList.remove("is-maximized", "is-popup-left", "is-popup-right");
    panel.removeAttribute("role");
    panel.removeAttribute("aria-label");
    placeholder?.remove();
    placeholder = null;
    liftedCompanion?.classList.remove("is-companion-popup", "is-popup-left", "is-popup-right");
    liftedCompanion = null;
    document.body.classList.remove("has-table-popup-pair");
    companionPlaceholder?.remove();
    companionPlaceholder = null;
    closeButton.hidden = true;
    setLabels(button, false);
    if (activePanel?.panel === panel) activePanel = null;
    announce(panel, false);
    button.focus({ preventScroll: true });
  };

  const open = () => {
    if (activePanel && activePanel.panel !== panel) activePanel.close();
    const side = sideOf(panel);
    const preview = typeof companion === "function" ? companion() : companion;
    const sideBySide = Boolean(preview) && !preview.closest("[hidden]")
      && (window.innerWidth || 0) >= SIDE_BY_SIDE_MIN_WIDTH;
    placeholder = lift(panel, side, "is-maximized");
    if (sideBySide) {
      companionPlaceholder = lift(preview, side === "left" ? "right" : "left", "is-companion-popup");
      liftedCompanion = preview;
      document.body.classList.add("has-table-popup-pair");
    }
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", `Popup ${label}`);
    closeButton.hidden = false;
    setLabels(button, true);
    activePanel = { panel, close };
    announce(panel, true);
    closeButton.focus({ preventScroll: true });
  };

  button.addEventListener("click", () => {
    if (panel.classList.contains("is-maximized")) close();
    else open();
  });
  closeButton.addEventListener("click", close);
  setLabels(button, false);
  actions.append(button, fullScreenButton, closeButton);
  return { button, closeButton, open, close };
}

if (typeof document !== "undefined") {
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !activePanel || event.defaultPrevented) return;
    // Esc first closes an open export menu or a cell being edited.
    const target = event.target;
    if (target instanceof Element && target.closest("input, textarea, [contenteditable='true'], details[open]")) return;
    activePanel.close();
  });
}
