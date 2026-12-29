/**
 * v2.43.1 "Layar penuh": the whole app without the browser's bars. One button
 * in the header, and one in an enlarged table, because that covers the header.
 *
 * The page itself goes full screen, not one panel: dialogs, menus and messages
 * are placed on the page and would not be seen over a single panel.
 *
 * Esc closes menus, popups and "Atur garis" in this app, so where the browser
 * allows it (Chrome and Edge, on HTTPS or localhost) Esc stays with the app and
 * holding it leaves full screen. Elsewhere Esc leaves full screen at once.
 */

const doc = typeof document === "undefined" ? null : document;
const buttons = new Set();
let listening = false;

const currentElement = () => doc?.fullscreenElement ?? doc?.webkitFullscreenElement ?? null;

export const isFullScreen = () => Boolean(currentElement());

export function canFullScreen() {
  const root = doc?.documentElement;
  if (doc?.fullscreenEnabled === false) return false;
  return typeof (root?.requestFullscreen ?? root?.webkitRequestFullscreen) === "function";
}

/** Turn it on or off. Resolves to whether the page is full screen afterwards. */
export async function toggleFullScreen() {
  try {
    if (isFullScreen()) {
      await (doc.exitFullscreen ?? doc.webkitExitFullscreen).call(doc);
    } else {
      const root = doc.documentElement;
      await (root.requestFullscreen ?? root.webkitRequestFullscreen).call(root, { navigationUI: "hide" });
      // Not every browser has this, and it may be refused; both are fine.
      await globalThis.navigator?.keyboard?.lock?.(["Escape"])?.catch?.(() => {});
    }
  } catch {
    // Refused by the browser or by a company policy: the page stays as it is.
  }
  return isFullScreen();
}

const SVG = "http://www.w3.org/2000/svg";
const CORNERS = {
  enter: "M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4",
  leave: "M6 2v4H2M14 6h-4V2M10 14v-4h4M2 10h4v4",
};

function icon(shape) {
  const svg = doc.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "full-screen-icon");
  const path = doc.createElementNS(SVG, "path");
  path.setAttribute("d", CORNERS[shape]);
  svg.append(path);
  return svg;
}

function paint(button) {
  const on = isFullScreen();
  const label = doc.createElement("span");
  label.className = "full-screen-label";
  label.textContent = on ? "Keluar layar penuh" : "Layar penuh";
  button.replaceChildren(icon(on ? "leave" : "enter"), label);
  button.title = on ? "Keluar dari layar penuh (atau tahan Esc)" : "Pakai seluruh layar, tanpa bar browser";
  button.setAttribute("aria-label", label.textContent);
  button.setAttribute("aria-pressed", String(on));
}

/** Make a button switch full screen. Hidden where the browser cannot do it. */
export function attachFullScreenButton(button) {
  if (!button) return;
  button.hidden = !canFullScreen();
  if (button.hidden) return;
  if (!listening) {
    listening = true;
    const refresh = () => {
      if (!isFullScreen()) globalThis.navigator?.keyboard?.unlock?.();
      // Document cards come and go with their buttons.
      buttons.forEach((item) => { if (item.isConnected) paint(item); else buttons.delete(item); });
    };
    doc.addEventListener("fullscreenchange", refresh);
    doc.addEventListener("webkitfullscreenchange", refresh);
  }
  buttons.add(button);
  button.addEventListener("click", () => { void toggleFullScreen(); });
  paint(button);
}
