/**
 * "Perbesar" toggle for an extraction-table panel (v2.33).
 *
 * The panel is lifted over the page (position: fixed) so the table can use
 * the whole screen; Esc or the same button puts it back. Only one panel is
 * enlarged at a time. Pure DOM + CSS class, no Fullscreen API, so the export
 * menu and the cell editor keep working inside it.
 */

let activePanel = null;

function setState(panel, button, enlarged) {
  panel.classList.toggle("is-maximized", enlarged);
  button.setAttribute("aria-pressed", String(enlarged));
  button.textContent = enlarged ? "⤡ Kecilkan" : "⤢ Perbesar";
  button.title = enlarged ? "Kembalikan ukuran tabel (Esc)" : "Perbesar tabel memenuhi layar";
}

export function addTableMaximizeButton(panel, actions, { label = "tabel" } = {}) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "button button-small table-maximize-button";
  button.setAttribute("aria-label", `Perbesar ${label}`);

  const close = () => {
    setState(panel, button, false);
    if (activePanel?.panel === panel) {
      activePanel = null;
      document.body.classList.remove("has-maximized-table");
    }
  };
  const open = () => {
    if (activePanel && activePanel.panel !== panel) activePanel.close();
    setState(panel, button, true);
    document.body.classList.add("has-maximized-table");
    activePanel = { panel, close };
    button.focus({ preventScroll: true });
  };

  button.addEventListener("click", () => {
    if (panel.classList.contains("is-maximized")) close();
    else open();
  });
  setState(panel, button, false);
  actions.append(button);
  return { button, open, close };
}

if (typeof document !== "undefined") {
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !activePanel) return;
    // Esc first closes an open export menu or a cell being edited.
    const target = event.target;
    if (target instanceof Element && target.closest("input, textarea, [contenteditable='true'], details[open]")) return;
    activePanel.close();
  });
}
