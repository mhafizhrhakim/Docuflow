/**
 * v2.42 Dropping documents on the page instead of picking them in a folder.
 *
 * The whole window takes files, in every tab. What happens with them is what
 * "＋ Pilih dokumen" does in that tab; an open document is only replaced after
 * asking, and several files in a tab that shows one document are offered to
 * Multi-document instead of dropping all but the first in silence.
 *
 * planDrop() decides and has no DOM; createFileDrop() listens, shows where the
 * files will go and asks.
 */

import { askChoice } from "./ask-dialog.js";
import { SUPPORTED_FORMATS_TEXT, isSupportedDocument } from "./document-input.js";

const TAB_NAMES = { single: "Single PDF", pages: "Digital / Scan", multi: "Multi-document", snip: "Snip", history: "Single PDF" };

const counted = (count) => ({ 2: "keduanya", 3: "ketiganya" }[count] ?? `${count} dokumen ini`);

/** Text on the page while files are held over it. */
export function dropHint(mode) {
  if (mode === "snip") return "Lepas untuk menambahkan ke Snip";
  return `Lepas untuk membuka di ${TAB_NAMES[mode] ?? "DocuFlow"}`;
}

function skippedNote(skipped, folders) {
  const parts = [];
  if (skipped.length) {
    const names = skipped.slice(0, 3).join(", ") + (skipped.length > 3 ? `, dan ${skipped.length - 3} lainnya` : "");
    parts.push(`${names} dilewati: format belum didukung (hanya ${SUPPORTED_FORMATS_TEXT}).`);
  }
  if (folders.length) parts.push("Folder dilewati. Buka foldernya, lalu tarik dokumennya ke sini.");
  return parts.join(" ");
}

/**
 * What to do with dropped files. ``mode`` is the open tab, ``open`` what is
 * open there: { name, busy } for one document, { count, busy } in
 * Multi-document, or null. ``folders`` are names of dropped folders.
 *
 * Returns { files, note, action, title, text, choices }. action is "none"
 * (only the note), "open" or "ask"; choices are [{ id, label }] with id
 * "open" | "first" | "multi" | "append" | "replace", the first one suggested.
 */
export function planDrop(incoming, { mode = "single", open = null, folders = [] } = {}) {
  const candidates = [...(incoming ?? [])].filter((file) => !folders.includes(file?.name) || isSupportedDocument(file));
  const files = candidates.filter(isSupportedDocument);
  const skipped = candidates.filter((file) => !isSupportedDocument(file)).map((file) => file.name);
  const note = skippedNote(skipped, folders);
  if (!files.length) return { files, note: note || "Tidak ada dokumen yang bisa dibuka.", action: "none", choices: [] };

  if (mode === "snip") return { files, note, action: "open", choices: [{ id: "open", label: "Tambahkan" }] };

  if (mode === "multi") {
    if (!open?.count) return { files, note, action: "open", choices: [{ id: "open", label: "Buka" }] };
    return {
      files,
      note,
      action: "ask",
      title: `Tambahkan ${files.length === 1 ? files[0].name : `${files.length} dokumen`}?`,
      text: `Multi-document sedang memuat ${open.count} dokumen. Yang baru bisa ditambahkan di bawahnya, atau menggantikan semuanya.${open.busy ? " Kalau diganti, proses yang masih berjalan dihentikan." : " Hasil yang sudah selesai tetap ada di Riwayat."}`,
      choices: [{ id: "append", label: "Tambahkan" }, { id: "replace", label: "Ganti semua" }],
    };
  }

  const tab = TAB_NAMES[mode] ?? TAB_NAMES.single;
  const closing = open?.name
    ? open.busy ? `${open.name} masih diproses; prosesnya dihentikan.` : `${open.name} ditutup, hasilnya tetap ada di Riwayat.`
    : "";
  if (files.length > 1) {
    return {
      files,
      note,
      action: "ask",
      title: `Buka ${files.length} dokumen?`,
      text: `${tab} menampilkan satu dokumen. Untuk membuka ${counted(files.length)} sekaligus, pakai Multi-document.${closing ? ` ${closing}` : ""}`,
      choices: [{ id: "multi", label: "Buka semua di Multi-document" }, { id: "first", label: `Buka ${files[0].name} saja` }],
    };
  }
  if (!open?.name) return { files, note, action: "open", choices: [{ id: "open", label: "Buka" }] };
  return {
    files,
    note,
    action: "ask",
    title: "Ganti dokumen yang sedang terbuka?",
    text: `${files[0].name} akan dibuka di ${tab}. ${closing}`,
    choices: [{ id: "open", label: "Ganti dokumen" }],
  };
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/**
 * Listen for files on the whole window. ``context()`` returns { mode, open }
 * for planDrop, ``onOpen(files, choice)`` opens them.
 */
export function createFileDrop({ context, onOpen }) {
  let overlay = null;
  let fromPage = false;
  let noteTimer = null;

  const hasFiles = (event) => !fromPage && [...(event.dataTransfer?.types ?? [])].includes("Files");
  const blocked = () => Boolean(document.querySelector("dialog[open]"));

  function hide() {
    overlay?.remove();
    overlay = null;
  }

  function show() {
    if (overlay) return;
    overlay = element("div", "file-drop-overlay");
    const box = element("div", "file-drop-box");
    const icon = element("div", "file-drop-icon", "⇩");
    icon.setAttribute("aria-hidden", "true");
    box.append(icon, element("strong", null, dropHint(context().mode)), element("span", null, SUPPORTED_FORMATS_TEXT));
    overlay.append(box);
    document.body.append(overlay);
  }

  function say(text) {
    document.querySelector(".file-drop-note")?.remove();
    clearTimeout(noteTimer);
    if (!text) return;
    const note = element("div", "table-edit-toast file-drop-note", text);
    note.setAttribute("role", "status");
    document.body.append(note);
    noteTimer = setTimeout(() => note.remove(), 8000);
  }

  // Dragging something of the page itself (the logo, selected text) is not a drop.
  window.addEventListener("dragstart", () => { fromPage = true; }, true);
  window.addEventListener("dragend", () => { fromPage = false; }, true);

  ["dragenter", "dragover"].forEach((type) => window.addEventListener(type, (event) => {
    if (!hasFiles(event)) return;
    // Without this the browser would open the file in place of DocuFlow.
    event.preventDefault();
    const allowed = !blocked();
    event.dataTransfer.dropEffect = allowed ? "copy" : "none";
    if (allowed) show();
    else hide();
  }));
  window.addEventListener("dragleave", (event) => { if (!event.relatedTarget) hide(); });
  window.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    hide();
    if (blocked()) return;
    // Only readable during the event itself.
    const folders = [...(event.dataTransfer.items ?? [])].map((item) => item.webkitGetAsEntry?.())
      .filter((entry) => entry?.isDirectory).map((entry) => entry.name);
    void take([...event.dataTransfer.files], folders);
  });

  async function take(incoming, folders = []) {
    const plan = planDrop(incoming, { ...context(), folders });
    say("");
    if (plan.action === "none") { say(plan.note); return; }
    const choice = plan.action === "ask" ? await askChoice(plan) : plan.choices[0].id;
    if (!choice) return;
    if (plan.action === "open") say(plan.note);
    await onOpen(plan.files, choice);
  }

  return { take };
}
