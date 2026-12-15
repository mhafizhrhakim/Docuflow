/**
 * v2.34 keyboard navigation, the same in Single PDF,
 * Multi-document and Riwayat.
 *
 * A "pane" is one PDF preview with its extraction table (Single PDF: the
 * digital pane and the scan pane; Multi-document: one document card). The
 * pane last clicked is the active pane, outlined in blue; the keys act on it:
 *
 *   ← / →, Page Up / Page Down   previous / next page
 *   Home / End                   first / last page
 *   Ctrl + =  /  Ctrl + −        zoom in / out (at the centre of the preview)
 *   Ctrl + 0                     fit the page width
 *   Space (hold)                 hand cursor; drag the preview to move it
 *
 * The keys follow Adobe Acrobat. They do nothing while typing (search, page
 * number, a cell being edited) or while a dialog is open. With an enlarged
 * table open (⤢ Perbesar), the pane of that table is the active pane.
 */

const panes = new Set();
let activePane = null;

function paneVisible(pane) {
  return pane.elements().some((element) => element?.isConnected && element.getClientRects().length > 0);
}

function paneReady(pane) {
  return pane.viewer?.isReady?.() && paneVisible(pane);
}

function refreshOutline() {
  for (const pane of panes) {
    const on = pane === activePane && paneReady(pane);
    pane.elements().forEach((element) => element?.classList.toggle("is-active-pane", on));
  }
}

function setActivePane(pane) {
  if (activePane === pane) {
    refreshOutline();
    return;
  }
  activePane = pane;
  refreshOutline();
}

function paneOf(node) {
  if (!node || typeof node.closest !== "function") return null;
  for (const pane of panes) {
    if (pane.elements().some((element) => element?.contains(node))) return pane;
  }
  return null;
}

function prune() {
  for (const pane of panes) {
    if (!pane.elements().some((element) => element?.isConnected)) panes.delete(pane);
  }
  if (activePane && !panes.has(activePane)) activePane = null;
}

/** The active pane, or the first ready one on screen. */
function currentPane() {
  prune();
  if (activePane && paneReady(activePane)) return activePane;
  const ordered = [...panes].filter(paneReady).sort((left, right) => {
    const a = left.elements()[0];
    const b = right.elements()[0];
    if (!a || !b) return 0;
    return a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
  });
  if (ordered[0]) setActivePane(ordered[0]);
  return ordered[0] ?? null;
}

/** Register a pane. ``elements`` returns the pane's boxes (preview + table). */
export function registerPane({ elements, viewer }) {
  const pane = {
    elements: () => (typeof elements === "function" ? elements() : elements).filter(Boolean),
    viewer,
  };
  panes.add(pane);
  return {
    activate: () => setActivePane(pane),
    refresh: refreshOutline,
    unregister: () => {
      panes.delete(pane);
      pane.elements().forEach((element) => element?.classList.remove("is-active-pane"));
      if (activePane === pane) activePane = null;
    },
  };
}

function isTyping(target) {
  if (!target || typeof target.closest !== "function") return false;
  if (target.closest("textarea, select, [contenteditable='true']")) return true;
  const input = target.closest("input");
  return Boolean(input) && !["checkbox", "button", "submit", "reset"].includes(input.type);
}

function handleKeydown(event) {
  if (event.defaultPrevented || event.altKey || event.metaKey) return;
  if (document.querySelector("dialog[open]")) return;
  if (isTyping(event.target)) return;
  const pane = currentPane();
  if (!pane) return;
  const viewer = pane.viewer;
  const key = event.key;

  if (event.ctrlKey) {
    if (key === "=" || key === "+") viewer.zoomIn();
    else if (key === "-" || key === "_") viewer.zoomOut();
    else if (key === "0") viewer.fitWidth();
    else return;
    event.preventDefault();
    return;
  }

  const onButton = typeof event.target?.closest === "function" && event.target.closest("button, summary, a, input[type='checkbox']");
  switch (key) {
    case "ArrowLeft":
    case "PageUp":
      void viewer.goPrevious();
      break;
    case "ArrowRight":
    case "PageDown":
      void viewer.goNext();
      break;
    case "Home":
      void viewer.goFirst();
      break;
    case "End":
      void viewer.goLast();
      break;
    case " ":
      // Space on a focused button keeps pressing that button.
      if (onButton) return;
      document.body.classList.add("is-hand-tool");
      break;
    default:
      return;
  }
  event.preventDefault();
}

if (typeof document !== "undefined") {
  // The pane under a press becomes the active pane (capture: before the
  // preview starts a drag or a menu opens).
  document.addEventListener("pointerdown", (event) => {
    const pane = paneOf(event.target);
    if (pane) setActivePane(pane);
  }, true);
  document.addEventListener("focusin", (event) => {
    const pane = paneOf(event.target);
    if (pane) setActivePane(pane);
  });
  document.addEventListener("keydown", handleKeydown);
  document.addEventListener("keyup", (event) => {
    if (event.key === " ") document.body.classList.remove("is-hand-tool");
  });
  window.addEventListener("blur", () => document.body.classList.remove("is-hand-tool"));
  // An enlarged table makes its pane the active pane.
  document.addEventListener("docuflow:table-popup", (event) => {
    const pane = paneOf(event.target);
    if (pane && event.detail?.open) setActivePane(pane);
    else refreshOutline();
  });
}
