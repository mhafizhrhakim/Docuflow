/**
 * v2.41 🧮 Hitung panel: labels, the formula bar, the list of saved checks,
 * and the marks on the tables and the PDF.
 *
 * The panel knows nothing about where values come from. A workspace (Single
 * PDF, Snip) passes an adapter:
 *   scopes()            elements whose cells and column headers can be labelled
 *   refAt(target)       the cell or column under a click: { kind: "cell"|"column", ... }
 *   readCell(ref)       { key, text, rowLabel, location, cellRef } or null
 *   readColumn(ref)     { items: [...] } or null
 *   describe(ref)       "Kolom Amount · Tabel 1 · hal. 1"
 *   kindOf(ref)         "text" | "date" | "number" | null
 *   cellsFor(ref)       elements of that cell or column that are on screen
 *   headerFor(ref)      the header element of a column, if shown
 *   rowFor(cellRef)     the row element of a cell, if shown
 *   setMarks(marks)     boxes on the PDF
 *   locate(location)    show a place in the PDF
 *   load() / save(state)
 */

import {
  LETTERS,
  describeResult,
  displayTokens,
  formatNumber,
  isLabel,
  labelColor,
  labelsIn,
  normalizeNumber,
  parse,
  readItem,
  runCheck,
} from "./hitung-formula.js";

const KEYPAD = [["+", "+"], ["-", "−"], ["*", "×"], ["/", "÷"], ["(", "("], [")", ")"], ["Σ", "Σ"], ["%", "%"]];
const STATUS = {
  ok: { icon: "✓", label: "cocok" },
  bad: { icon: "✗", label: "beda" },
  similar: { icon: "≈", label: "mirip" },
  error: { icon: "!", label: "tidak bisa dicek" },
  calc: { icon: "=", label: "hasil hitung" },
  skip: { icon: "–", label: "dilewati" },
};
const BAD_COLOR = "#b3261e";

function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = text;
  return node;
}

function btn(label, className = "button button-small", title = "") {
  const node = el("button", className, label);
  node.type = "button";
  if (title) node.title = title;
  return node;
}

export function badge(letter) {
  const node = el("span", "hitung-badge", letter);
  node.style.setProperty("--hitung-color", labelColor(letter));
  return node;
}

/** Tokens as badges and operators, for the formula fields and the result list. */
export function renderTokens(tokens, { empty = "" } = {}) {
  const wrap = el("span", "hitung-expr");
  if (!tokens?.length) {
    if (empty) wrap.append(el("span", "hitung-placeholder", empty));
    return wrap;
  }
  tokens.forEach((token) => {
    if (isLabel(token)) wrap.append(badge(token));
    else {
      const op = el("span", "hitung-op", { "*": "×", "/": "÷", "-": "−" }[token] ?? token);
      // "Σ(", "(" and ")" and "%" sit close to what they wrap.
      if (token === "(" || token === "Σ") op.classList.add("is-open");
      if (token === ")" || token === "%") op.classList.add("is-close");
      wrap.append(op);
    }
  });
  return wrap;
}

const numberish = (token) => /^[\d.,]+$/.test(token);
const prepare = (tokens) => tokens.map((token) => (numberish(token) ? normalizeNumber(token) : token));

function sameRef(a, b) {
  if (!a || !b) return false;
  const pick = ({ kind, source, table, field, doc, row, column }) => JSON.stringify([kind, source, table, field, doc, row, column]);
  return pick(a) === pick(b);
}

/** Σ(…) slices of a token list, in the order the evaluator numbers them. */
function sumSlices(tokens) {
  const slices = [];
  tokens.forEach((token, index) => {
    if (token !== "Σ" || tokens[index + 1] !== "(") return;
    let depth = 0;
    for (let end = index + 1; end < tokens.length; end += 1) {
      if (tokens[end] === "(") depth += 1;
      if (tokens[end] === ")") depth -= 1;
      if (depth === 0) { slices.push(tokens.slice(index + 2, end)); break; }
    }
  });
  return slices;
}

/** Labels used outside every Σ (they are per row, or single values). */
function labelsOutsideSums(tree, out = [], inSum = false) {
  if (!tree) return out;
  if (tree.type === "sum") return out;
  if (tree.type === "label" && !inSum && !out.includes(tree.letter)) out.push(tree.letter);
  ["arg", "left", "right"].forEach((key) => labelsOutsideSums(tree[key], out, inSum));
  return out;
}

export function createHitungPanel(adapter) {
  let state = normalizeState(adapter.load?.());
  let host = null;
  let active = false;
  let draft = { left: [], right: [], side: "left" };
  let group = null;
  let focusId = null;
  const open = new Set();
  let message = "";
  let messageTimer = null;
  let removed = null;
  let observer = null;
  let redecorateQueued = false;
  const listeners = new Set();

  function normalizeState(saved) {
    const labels = Array.isArray(saved?.labels) ? saved.labels.filter((label) => isLabel(label?.letter) && Array.isArray(label.refs)) : [];
    const checks = Array.isArray(saved?.checks) ? saved.checks.filter((check) => Array.isArray(check?.left)) : [];
    return { labels, checks: checks.map((check) => ({ excluded: [], right: [], ...check })) };
  }

  function save() {
    adapter.save?.(JSON.parse(JSON.stringify(state)));
    listeners.forEach((listener) => { try { listener(); } catch { /* a listener must not break Hitung */ } });
  }

  function say(text) {
    message = text;
    clearTimeout(messageTimer);
    messageTimer = setTimeout(() => { message = ""; renderBox(); }, 6000);
    renderBox();
  }

  // ---- labels and values ----------------------------------------------------------

  const label = (letter) => state.labels.find((entry) => entry.letter === letter) ?? null;

  function resolve(letter) {
    const entry = label(letter);
    if (!entry) return null;
    if (entry.type === "column") {
      const column = adapter.readColumn(entry.refs[0]);
      return column ? { kind: "vector", items: column.items } : { kind: "vector", items: [] };
    }
    if (entry.type === "cell") {
      const item = adapter.readCell(entry.refs[0]);
      return { kind: "scalar", item: item ?? { key: "missing", text: "", rowLabel: entry.name } };
    }
    return { kind: "vector", items: entry.refs.map((ref, index) => adapter.readCell(ref) ?? { key: `g${index}`, text: "", rowLabel: entry.name }) };
  }

  const kinds = () => Object.fromEntries(state.labels.map((entry) => [entry.letter, entry.type === "cell" || entry.type === "column" ? adapter.kindOf?.(entry.refs[0]) ?? null : null]));

  function nextLetter() {
    return LETTERS.find((letter) => !label(letter)) ?? null;
  }

  function addLabel(type, refs) {
    const letter = nextLetter();
    if (!letter) { say("Label sudah 26 (A sampai Z). Hapus label yang tidak dipakai dulu."); return null; }
    const name = type === "group" ? `${refs.length} sel` : adapter.describe(refs[0]);
    state.labels.push({ letter, type, refs, name });
    return letter;
  }

  function usedBy(letter) {
    return state.checks.filter((check) => [...check.left, ...check.right].includes(letter));
  }

  function removeLabel(letter) {
    const using = usedBy(letter);
    if (using.length && !globalThis.confirm?.(`Label ${letter} dipakai di ${using.length} cek. Kalau dihapus, cek itu tidak bisa dihitung sampai labelnya dibuat lagi. Hapus?`)) return;
    state.labels = state.labels.filter((entry) => entry.letter !== letter);
    draft.left = draft.left.filter((token) => token !== letter);
    draft.right = draft.right.filter((token) => token !== letter);
    if (group === letter) group = null;
    save();
    update();
  }

  /** A click on a cell or column header while Hitung is on. */
  function onPick(ref, { add = false } = {}) {
    if (!ref) return;
    if (ref.kind === "column") {
      group = null;
      const existing = state.labels.find((entry) => entry.type === "column" && sameRef(entry.refs[0], ref));
      const letter = existing?.letter ?? addLabel("column", [ref]);
      if (letter) insert(letter);
      if (!existing && letter) save();
      update();
      return;
    }
    if (add) {
      const building = group && label(group);
      if (building) {
        const index = building.refs.findIndex((item) => sameRef(item, ref));
        if (index >= 0) building.refs.splice(index, 1);
        else building.refs.push(ref);
        building.name = `${building.refs.length} sel`;
        if (!building.refs.length) {
          state.labels = state.labels.filter((entry) => entry !== building);
          draft.left = draft.left.filter((token) => token !== group);
          draft.right = draft.right.filter((token) => token !== group);
          group = null;
        }
        save();
        update();
        return;
      }
      const letter = addLabel("group", [ref]);
      if (letter) {
        group = letter;
        insert(letter);
        say(`Label ${letter} dibuat. Tahan Ctrl lalu klik sel lain untuk menambahkannya ke ${letter}.`);
        save();
      }
      update();
      return;
    }
    group = null;
    const existing = state.labels.find((entry) => entry.type === "cell" && sameRef(entry.refs[0], ref))
      ?? state.labels.find((entry) => entry.type === "group" && entry.refs.some((item) => sameRef(item, ref)));
    const letter = existing?.letter ?? addLabel("cell", [ref]);
    if (letter) insert(letter);
    if (!existing && letter) save();
    update();
  }

  // ---- the draft formula ----------------------------------------------------------

  function insert(token) {
    const tokens = draft[draft.side];
    if (token === "Σ") { tokens.push("Σ", "("); return; }
    tokens.push(token);
  }

  function backspace() {
    const tokens = draft[draft.side];
    const last = tokens[tokens.length - 1];
    if (last && numberish(last) && last.length > 1) tokens[tokens.length - 1] = last.slice(0, -1);
    else {
      tokens.pop();
      if (tokens[tokens.length - 1] === "Σ") tokens.pop();
    }
  }

  function typeKey(key) {
    const tokens = draft[draft.side];
    const last = tokens[tokens.length - 1];
    if (/^[0-9]$/.test(key) || ((key === "." || key === ",") && last && numberish(last))) {
      if (last && numberish(last)) tokens[tokens.length - 1] = last + key;
      else tokens.push(key);
      return true;
    }
    const op = { "+": "+", "-": "-", "*": "*", "/": "/", "(": "(", ")": ")", "%": "%", "×": "*", "÷": "/", "Σ": "Σ" }[key];
    if (op) { insert(op); return true; }
    if (/^[a-zA-Z]$/.test(key)) {
      const letter = key.toUpperCase();
      if (!label(letter)) { say(`Label ${letter} belum ada. Klik judul kolom atau sel di tabel untuk membuat label.`); return false; }
      insert(letter);
      return true;
    }
    return false;
  }

  function draftCheck() {
    if (!draft.left.length) return null;
    try {
      return { left: prepare(draft.left), right: prepare(draft.right), excluded: [] };
    } catch (error) {
      return { error: error.message };
    }
  }

  function saveDraft() {
    const check = draftCheck();
    if (!check) { say("Isi rumusnya dulu, misalnya klik kolom Qty, ×, lalu kolom Harga."); return; }
    if (check.error) { say(check.error); return; }
    try {
      parse(check.left);
      if (check.right.length) parse(check.right);
    } catch (error) {
      say(`Rumus belum benar: ${error.message}`);
      return;
    }
    if (![...check.left, ...check.right].some(isLabel)) { say("Rumus harus memakai paling sedikit satu label."); return; }
    const id = `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    state.checks.push({ id, left: check.left, right: check.right, excluded: [] });
    draft = { left: [], right: [], side: "left" };
    focusId = id;
    save();
    update();
    say("Cek disimpan.");
  }

  // ---- results ----------------------------------------------------------------------

  const result = (check) => runCheck(check, resolve, { kinds: kinds() });

  function focusCheck() {
    const pending = draftCheck();
    if (pending && !pending.error) {
      try {
        parse(pending.left);
        if (pending.right.length) parse(pending.right);
        return { check: pending, result: result(pending), draft: true };
      } catch { /* incomplete formula: no preview yet */ }
    }
    const saved = state.checks.find((check) => check.id === focusId);
    return saved ? { check: saved, result: result(saved), draft: false } : null;
  }

  function toggleExcluded(check, key) {
    const list = new Set(check.excluded ?? []);
    if (list.has(key)) list.delete(key);
    else list.add(key);
    check.excluded = [...list];
    save();
    update();
  }

  // ---- rendering the box ----------------------------------------------------------

  function renderBox() {
    if (!host) return;
    if (!active) {
      host.hidden = true;
      host.replaceChildren();
      return;
    }
    host.hidden = false;
    const hadFocus = host.contains(document.activeElement) ? document.activeElement?.dataset?.side : null;
    const box = el("div", "hitung-box");

    const row = el("div", "hitung-row");
    row.append(el("span", "hitung-caption", "Rumus"), field("left", "klik kolom atau sel"),
      el("span", "hitung-caption", "cocokkan dengan"), field("right", "opsional"));
    const focus = focusCheck();
    if (focus?.draft && focus.result.mode) {
      row.append(el("span", "hitung-chip", focus.result.mode === "rows" ? "per baris" : "satu nilai"));
    }
    row.append(el("span", "hitung-spacer"));
    const clear = btn("Hapus", "button button-small", "Kosongkan rumus");
    clear.addEventListener("click", () => { draft = { left: [], right: [], side: "left" }; update(); });
    const keep = btn("Simpan cek", "button button-small button-primary", "Enter");
    keep.addEventListener("click", saveDraft);
    row.append(clear, keep);

    const keys = el("div", "hitung-row hitung-keys-row");
    const pad = el("span", "hitung-keys");
    KEYPAD.forEach(([token, shown]) => {
      const key = btn(shown, "hitung-key", token === "Σ" ? "Jumlahkan satu kolom: Σ(C)" : token === "%" ? "Persen: 11% = 0,11" : "");
      key.addEventListener("mousedown", (event) => event.preventDefault());
      key.addEventListener("click", () => { insert(token); update(); refocus(); });
      pad.append(key);
    });
    const back = btn("⌫", "hitung-key", "Hapus tanda terakhir (Backspace)");
    back.addEventListener("mousedown", (event) => event.preventDefault());
    back.addEventListener("click", () => { backspace(); update(); refocus(); });
    pad.append(back);
    keys.append(pad, el("p", "hitung-hint",
      "Klik judul kolom atau sel untuk memberi label. Ctrl + klik beberapa sel = satu label. Kolom dengan kolom dihitung per baris, Σ menjumlah satu kolom. Esc untuk keluar."));
    box.append(row, keys);

    if (focus?.draft) box.append(previewLine(focus.result));
    else if (draft.left.length) {
      const pending = draftCheck();
      let problem = pending?.error ?? "";
      if (!problem) {
        try { parse(pending.left); if (pending.right.length) parse(pending.right); } catch (error) { problem = error.message; }
      }
      if (problem) box.append(el("p", "hitung-preview is-pending", problem));
    }
    if (message) box.append(el("p", "hitung-message", message));

    if (state.labels.length) {
      const strip = el("div", "hitung-labels");
      strip.append(el("span", "hitung-caption", "Label"));
      state.labels.forEach((entry) => {
        const chip = el("span", `hitung-label-chip${group === entry.letter ? " is-building" : ""}`);
        const pick = btn("", "hitung-label-pick", `Masukkan ${entry.letter} ke rumus`);
        pick.append(badge(entry.letter), el("span", "", entry.name));
        pick.addEventListener("mousedown", (event) => event.preventDefault());
        pick.addEventListener("click", () => { insert(entry.letter); update(); refocus(); });
        const remove = btn("✕", "hitung-label-remove", `Hapus label ${entry.letter}`);
        remove.setAttribute("aria-label", `Hapus label ${entry.letter}`);
        remove.addEventListener("click", () => removeLabel(entry.letter));
        chip.append(pick, remove);
        strip.append(chip);
      });
      box.append(strip);
    }

    box.append(resultList());
    box.append(el("p", "hitung-foot",
      "Selisih 1 pada digit terakhir yang tercetak dianggap pembulatan. Teks yang hanya beda huruf besar-kecil, spasi, atau tanda baca ditandai ≈ mirip. Hasil hitung ikut tersimpan dan masuk sheet Pengecekan saat ekspor Excel."));
    host.replaceChildren(box);
    // Focus goes back to the side being typed in (Tab may just have switched it).
    if (hadFocus) host.querySelector(`.hitung-field[data-side="${draft.side}"]`)?.focus({ preventScroll: true });
  }

  function refocus() {
    host?.querySelector(`.hitung-field[data-side="${draft.side}"]`)?.focus({ preventScroll: true });
  }

  function field(side, placeholder) {
    const node = el("div", `hitung-field${draft.side === side ? " is-active" : ""}`);
    node.dataset.side = side;
    node.tabIndex = 0;
    node.setAttribute("role", "textbox");
    node.setAttribute("aria-label", side === "left" ? "Rumus" : "Cocokkan dengan");
    node.append(renderTokens(draft[side], { empty: placeholder }));
    node.addEventListener("focus", () => {
      if (draft.side === side) return;
      draft.side = side;
      host.querySelectorAll(".hitung-field").forEach((item) => item.classList.toggle("is-active", item.dataset.side === side));
    });
    node.addEventListener("keydown", (event) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const key = event.key;
      if (key === "Enter") { event.preventDefault(); saveDraft(); return; }
      if (key === "Escape") { event.preventDefault(); close(); return; }
      if (key === "Tab" || key === "=") {
        event.preventDefault();
        draft.side = key === "=" ? "right" : side === "left" ? "right" : "left";
        update();
        refocus();
        return;
      }
      if (key === "Backspace" || key === "Delete") { event.preventDefault(); backspace(); update(); refocus(); return; }
      if (key.length === 1 && typeKey(key)) { event.preventDefault(); update(); refocus(); }
    });
    return node;
  }

  function previewLine(res) {
    const line = el("p", `hitung-preview is-${res.status}`);
    line.append(el("span", "hitung-status-dot", STATUS[res.status]?.icon ?? "?"), el("span", "", describeResult(res)));
    return line;
  }

  function resultList() {
    const wrap = el("div", "hitung-results");
    const results = state.checks.map((check) => ({ check, res: result(check) }));
    const count = (status) => results.filter((entry) => entry.res.status === status).length;
    const title = el("p", "hitung-results-title");
    title.append(el("strong", "", "Hasil hitung"));
    if (results.length) {
      const parts = [`${results.length} cek`, `${count("ok")} cocok`];
      if (count("bad")) parts.push(`${count("bad")} beda`);
      if (count("similar")) parts.push(`${count("similar")} mirip`);
      if (count("error")) parts.push(`${count("error")} tidak bisa dicek`);
      title.append(` · ${parts.join(" · ")}`);
    } else {
      title.append(" · belum ada cek. Susun rumus lalu klik Simpan cek.");
    }
    wrap.append(title);
    if (removed) {
      const undo = el("p", "hitung-message");
      const back = btn("Urungkan", "hitung-link");
      back.addEventListener("click", () => {
        state.checks.splice(Math.min(removed.index, state.checks.length), 0, removed.check);
        removed = null;
        save();
        update();
      });
      undo.append("Cek dihapus. ", back);
      wrap.append(undo);
    }
    results.forEach(({ check, res }) => {
      const item = el("div", `hitung-item is-${res.status}${focusId === check.id ? " is-focus" : ""}`);
      const head = el("div", "hitung-item-head");
      head.append(el("span", `hitung-status is-${res.status}`, STATUS[res.status]?.icon ?? "?"));
      const expr = el("span", "hitung-item-expr");
      expr.append(renderTokens(check.left));
      if (check.right.length) expr.append(el("span", "hitung-op", " = "), renderTokens(check.right));
      head.append(expr, el("span", "hitung-item-summary", describeResult(res)), el("span", "hitung-spacer"));
      const look = btn("Lihat", "button button-small", "Tandai di tabel dan PDF");
      look.addEventListener("click", () => { focusId = check.id; draft = { left: [], right: [], side: "left" }; update(); reveal(res); });
      const numbers = btn(open.has(check.id) ? "Sembunyikan angka" : "Angka", "button button-small", "Angka yang dipakai");
      numbers.addEventListener("click", () => {
        if (open.has(check.id)) open.delete(check.id);
        else open.add(check.id);
        focusId = check.id;
        update();
      });
      const remove = btn("✕", "hitung-item-remove", "Hapus cek ini");
      remove.setAttribute("aria-label", "Hapus cek ini");
      remove.addEventListener("click", () => {
        const index = state.checks.indexOf(check);
        state.checks.splice(index, 1);
        removed = { check, index };
        if (focusId === check.id) focusId = null;
        save();
        update();
      });
      head.append(look, numbers, remove);
      item.append(head);
      if (open.has(check.id)) item.append(details(check, res));
      wrap.append(item);
    });
    return wrap;
  }

  function details(check, res) {
    const wrap = el("div", "hitung-details");
    if (res.status === "error" && res.error) wrap.append(el("p", "hitung-details-note", res.error));
    (res.notes ?? []).filter((note) => note.type === "sum").forEach((note) => {
      const table = el("table", "hitung-used");
      const tbody = el("tbody");
      let total = 0;
      note.used.forEach((entry) => {
        const tr = el("tr", entry.excluded ? "is-excluded" : entry.skip ? "is-skip" : entry.err ? "is-error" : "");
        const tick = el("input");
        tick.type = "checkbox";
        tick.checked = !entry.excluded;
        tick.disabled = Boolean(entry.skip);
        tick.title = entry.skip ? "Sel kosong tidak ikut dihitung" : "Hilangkan centang kalau angka ini tidak seharusnya ikut";
        tick.addEventListener("change", () => toggleExcluded(check, entry.key));
        const first = el("td");
        first.append(tick);
        const text = entry.item?.text ?? "";
        const reading = entry.skip ? "kosong, tidak ikut" : entry.err ? entry.err : `"${text}" dibaca ${formatNumber(entry.v)}`;
        tr.append(first, el("td", "", entry.item?.rowLabel ?? `Nilai ${entry.index + 1}`), el("td", "hitung-muted", reading),
          el("td", "hitung-num", entry.v === null ? "—" : formatNumber(entry.v)));
        if (!entry.excluded && !entry.skip && entry.v !== null) total += entry.v;
        tr.addEventListener("click", (event) => { if (event.target !== tick && entry.item?.location) adapter.locate(entry.item.location); });
        tbody.append(tr);
      });
      const sum = el("tr", "is-total");
      sum.append(el("td"), el("td", "", "Jumlah"), el("td"), el("td", "hitung-num", formatNumber(Math.round(total * 1e9) / 1e9)));
      tbody.append(sum);
      table.append(tbody);
      wrap.append(el("p", "hitung-details-note", `Angka yang dijumlah Σ${(res.notes.filter((n) => n.type === "sum").length > 1) ? ` ke-${note.number + 1}` : ""}:`), table);
    });
    if (res.rows?.length && (res.mode === "rows" || !(res.notes ?? []).some((note) => note.type === "sum"))) {
      const table = el("table", "hitung-used");
      const thead = el("thead");
      const headRow = el("tr");
      const leftTitle = displayTokens(check.left);
      [res.mode === "rows" ? "" : null, "", leftTitle, check.right.length ? displayTokens(check.right) : null, "Cek"]
        .filter((value) => value !== null)
        .forEach((value) => headRow.append(el("th", "", value)));
      thead.append(headRow);
      const tbody = el("tbody");
      res.rows.forEach((row) => {
        const tr = el("tr", `is-${row.status}${row.excluded ? " is-excluded" : ""}`);
        if (res.mode === "rows") {
          const td = el("td");
          const tick = el("input");
          tick.type = "checkbox";
          tick.checked = !row.excluded;
          tick.title = "Hilangkan centang kalau baris ini tidak seharusnya ikut dicek";
          tick.addEventListener("change", () => toggleExcluded(check, row.key));
          td.append(tick);
          tr.append(td);
        }
        tr.append(el("td", "", row.rowLabel || "Nilai"));
        const show = (value) => (typeof value === "number" ? formatNumber(value) : String(value ?? "—"));
        if (row.difference) {
          const left = el("td");
          const right = el("td");
          [[left, row.difference.left], [right, row.difference.right]].forEach(([cell, part]) => {
            cell.append(part.before, el("mark", "hitung-diff", part.diff), part.after);
          });
          tr.append(left, right);
        } else {
          tr.append(el("td", typeof row.left === "number" ? "hitung-num" : "", show(row.left)));
          if (check.right.length) tr.append(el("td", typeof row.right === "number" ? "hitung-num" : "", show(row.right)));
        }
        let verdict = STATUS[row.status]?.icon ?? "";
        if (row.status === "bad" && typeof row.diff === "number") verdict = `✗ selisih ${formatNumber(Math.abs(row.diff))}`;
        else if (row.status === "error" || (row.status === "skip" && row.err)) verdict = `${STATUS[row.status].icon} ${row.err ?? ""}`;
        else if (row.status === "skip") verdict = "tidak ikut";
        tr.append(el("td", `hitung-verdict is-${row.status}`, verdict));
        tr.addEventListener("click", (event) => { if (event.target.tagName !== "INPUT" && row.location) adapter.locate(row.location); });
        tbody.append(tr);
      });
      table.append(thead, tbody);
      wrap.append(table);
    }
    return wrap;
  }

  /** Show the first difference (or the first value) of a check in the PDF. */
  function reveal(res) {
    const target = res.rows?.find((row) => row.status === "bad" || row.status === "error")?.location
      ?? res.rows?.find((row) => row.location)?.location;
    if (target) adapter.locate(target);
  }

  // ---- marks on the tables and the PDF ------------------------------------------

  const DECOR_CLASSES = ["hitung-tint", "hitung-row-ok", "hitung-row-bad", "hitung-row-similar", "hitung-row-error", "hitung-row-skip", "is-hitung-building"];

  function clearDecor(scope) {
    scope.querySelectorAll(".hitung-added").forEach((node) => {
      if (node.dataset?.hitungColspan) {
        node.colSpan = Number(node.dataset.hitungColspan);
        delete node.dataset.hitungColspan;
        node.classList.remove("hitung-added");
      } else node.remove();
    });
    scope.querySelectorAll("[data-hitung-colspan]").forEach((node) => {
      node.colSpan = Number(node.dataset.hitungColspan);
      delete node.dataset.hitungColspan;
    });
    scope.querySelectorAll(DECOR_CLASSES.map((name) => `.${name}`).join(",")).forEach((node) => {
      DECOR_CLASSES.forEach((name) => node.classList.remove(name));
      node.style.removeProperty("--hitung-color");
    });
    scope.classList.remove("is-hitung-on");
  }

  function decorate() {
    const scopes = adapter.scopes().filter(Boolean);
    observer?.disconnect();
    scopes.forEach(clearDecor);
    const marks = [];
    if (active) {
      scopes.forEach((scope) => scope.classList.add("is-hitung-on"));
      const focus = focusCheck();
      const shownLetters = focus ? new Set(labelsIn(safeTree(focus.check.left)).concat(labelsIn(safeTree(focus.check.right)))) : null;
      state.labels.forEach((entry) => {
        const color = labelColor(entry.letter);
        const dim = shownLetters && !shownLetters.has(entry.letter);
        entry.refs.forEach((ref, refIndex) => {
          adapter.cellsFor(ref).forEach((cell) => {
            cell.classList.add("hitung-tint");
            if (group === entry.letter) cell.classList.add("is-hitung-building");
            cell.style.setProperty("--hitung-color", dim ? "#8795ad" : color);
          });
          const header = entry.type === "column" ? adapter.headerFor?.(ref) : null;
          const anchor = header ?? (refIndex === 0 ? adapter.cellsFor(ref)[0] : null);
          if (anchor) {
            const tag = badge(entry.letter);
            tag.classList.add("hitung-added", "hitung-cell-badge");
            anchor.append(tag);
          }
        });
        if (!dim) marks.push(...labelMarks(entry, color));
      });
      if (focus?.result) {
        decorateRows(focus);
        focus.result.rows?.filter((row) => row.status === "bad" || row.status === "error").forEach((row) => {
          if (!row.location?.bbox) return;
          const text = row.status === "bad" && typeof row.diff === "number" ? `✗ selisih ${formatNumber(Math.abs(row.diff))}`
            : row.status === "bad" ? "✗ beda" : "! tidak bisa dicek";
          const where = focus.result.mode === "rows" && row.rowLabel ? `${row.rowLabel.split(" · ")[0]} · ` : "";
          marks.push({ ...row.location, label: `${where}${text}`, color: BAD_COLOR, tone: "focus" });
        });
      }
    }
    adapter.setMarks?.(marks);
    scopes.forEach((scope) => observer?.observe(scope, { childList: true, subtree: true }));
  }

  function safeTree(tokens) {
    try { return tokens?.length ? parse(tokens) : null; } catch { return null; }
  }

  function labelMarks(entry, color) {
    const value = resolve(entry.letter);
    const items = value?.kind === "vector" ? value.items : value?.item ? [value.item] : [];
    if (entry.type !== "column") {
      return items.filter((item) => item?.location?.bbox).map((item, index) => ({ ...item.location, label: index === 0 ? entry.letter : "", color }));
    }
    // A column: one box per page around its cells.
    const pages = new Map();
    items.forEach((item) => {
      const location = item?.location;
      if (!location?.bbox) return;
      const key = `${location.docKey ?? ""}:${location.pageNumber}`;
      const box = pages.get(key);
      if (!box) pages.set(key, { ...location, bbox: [...location.bbox] });
      else {
        box.bbox = [Math.min(box.bbox[0], location.bbox[0]), Math.min(box.bbox[1], location.bbox[1]),
          Math.max(box.bbox[2], location.bbox[2]), Math.max(box.bbox[3], location.bbox[3])];
      }
    });
    return [...pages.values()].map((location) => ({ ...location, label: entry.letter, color }));
  }

  /** Per-row checks: rows coloured, plus the "Hitungan" and "Cek" columns of the mockup. */
  function decorateRows(focus) {
    const { check, result: res } = focus;
    if (res.mode !== "rows") return;
    const anchorLetter = [...labelsIn(safeTree(check.right)), ...labelsIn(safeTree(check.left))]
      .find((letter) => resolve(letter)?.kind === "vector");
    if (!anchorLetter) return;
    const items = resolve(anchorLetter).items;
    const rowsShown = [];
    res.rows.forEach((row, index) => {
      const cellRef = items[index]?.cellRef;
      const tr = cellRef ? adapter.rowFor?.(cellRef) : null;
      if (!tr) return;
      tr.classList.add(`hitung-row-${row.status}`);
      rowsShown.push({ tr, row });
    });
    if (!rowsShown.length) return;
    const table = rowsShown[0].tr.closest("table");
    if (!table || rowsShown.some(({ tr }) => tr.closest("table") !== table)) return;
    const colgroup = table.querySelector(":scope > colgroup");
    if (colgroup) {
      [118, 128].forEach((width) => {
        const col = el("col", "hitung-added");
        col.style.width = `${width}px`;
        colgroup.append(col);
      });
    }
    const headRows = [...table.querySelectorAll(":scope > thead > tr")];
    if (headRows.length) {
      const leftHead = el("th", "hitung-added hitung-result-head", displayTokens(check.left));
      const checkHead = el("th", "hitung-added hitung-result-head", "Cek");
      [leftHead, checkHead].forEach((th) => { th.rowSpan = headRows.length; });
      headRows[0].append(leftHead, checkHead);
    }
    const shown = new Map(rowsShown.map(({ tr, row }) => [tr, row]));
    table.querySelectorAll(":scope > tbody > tr").forEach((tr) => {
      const row = shown.get(tr);
      if (!row) {
        const last = tr.lastElementChild;
        if (last && last.colSpan > 1) {
          last.dataset.hitungColspan = String(last.colSpan);
          last.colSpan += 2;
        } else {
          tr.append(el("td", "hitung-added"), el("td", "hitung-added"));
        }
        return;
      }
      const value = typeof row.left === "number" ? formatNumber(row.left) : String(row.left ?? "—");
      let verdict = STATUS[row.status]?.icon ?? "";
      if (row.status === "bad" && typeof row.diff === "number") verdict = `✗ selisih ${formatNumber(Math.abs(row.diff))}`;
      else if (row.status === "error") verdict = `! ${row.err ?? ""}`;
      else if (row.status === "skip") verdict = row.excluded ? "tidak ikut" : "dilewati";
      const result = el("td", "hitung-added hitung-result-cell", value);
      if (typeof row.left === "number") result.classList.add("is-numeric");
      tr.append(result, el("td", `hitung-added hitung-verdict is-${row.status}`, verdict));
    });
  }

  function update() {
    renderBox();
    decorate();
  }

  function queueDecorate() {
    if (redecorateQueued) return;
    redecorateQueued = true;
    requestAnimationFrame(() => {
      redecorateQueued = false;
      if (active) decorate();
    });
  }

  // ---- clicks in the tables ----------------------------------------------------------

  const passThrough = (target) => (adapter.passThrough
    ? adapter.passThrough(target)
    : Boolean(target?.closest?.("button, input, select, a, summary")));

  function interceptClick(event) {
    if (!active) return;
    const target = event.target;
    if (passThrough(target)) return;
    const ref = adapter.refAt(target);
    if (!ref) return;
    event.preventDefault();
    event.stopPropagation();
    onPick(ref, { add: event.ctrlKey || event.metaKey });
    refocus();
  }

  function blockEvent(event) {
    if (!active) return;
    if (passThrough(event.target)) return;
    if (!adapter.refAt(event.target)) return;
    event.preventDefault();
    event.stopPropagation();
  }

  const bound = new WeakSet();
  function bindScopes() {
    adapter.scopes().filter(Boolean).forEach((scope) => {
      if (bound.has(scope)) return;
      bound.add(scope);
      scope.addEventListener("click", interceptClick, true);
      scope.addEventListener("pointerdown", blockEvent, true);
      scope.addEventListener("mousedown", blockEvent, true);
      scope.addEventListener("dblclick", blockEvent, true);
    });
  }

  function onKey(event) {
    if (!active || event.key !== "Escape" || event.defaultPrevented) return;
    if (document.querySelector("dialog[open]")) return;
    if (group) { group = null; update(); return; }
    close();
  }

  // ---- public ----------------------------------------------------------------------------

  function openIn(box) {
    if (host && host !== box) { host.hidden = true; host.replaceChildren(); }
    host = box;
    active = true;
    bindScopes();
    if (!observer && typeof MutationObserver === "function") observer = new MutationObserver(queueDecorate);
    document.addEventListener("keydown", onKey);
    update();
    listeners.forEach((listener) => listener());
    refocus();
  }

  function close() {
    active = false;
    group = null;
    document.removeEventListener("keydown", onKey);
    renderBox();
    decorate();
    observer?.disconnect();
    listeners.forEach((listener) => listener());
  }

  return {
    open: openIn,
    close,
    toggle(box) {
      if (active && host === box) close();
      else openIn(box);
    },
    isActive: () => active,
    hostIs: (box) => host === box,
    /** A new document: labels and checks of that document. */
    reset(saved) {
      state = normalizeState(saved);
      draft = { left: [], right: [], side: "left" };
      group = null;
      focusId = null;
      removed = null;
      open.clear();
      if (active) update();
      listeners.forEach((listener) => listener());
    },
    refresh() { if (active) update(); },
    count: () => state.checks.length,
    onChange(listener) { listeners.add(listener); return () => listeners.delete(listener); },
    /** Checks for the Excel sheet "Pengecekan". */
    exportChecks: () => exportChecks(),
  };

  // ---- export ------------------------------------------------------------------------------

  function cellValue(item) {
    const read = readItem(item ?? {});
    const out = { t: read.text };
    if (!read.empty && read.number !== null) out.n = read.number;
    if (!read.empty && read.date) out.d = read.date;
    if (read.empty) out.empty = true;
    return out;
  }

  function exportChecks() {
    const kindMap = kinds();
    return state.checks.map((check, number) => {
      const res = result(check);
      const leftTree = safeTree(check.left);
      const rightTree = safeTree(check.right);
      const letters = [...new Set([...labelsIn(leftTree), ...labelsIn(rightTree)])];
      const outside = [...new Set([...labelsOutsideSums(leftTree), ...labelsOutsideSums(rightTree)])];
      const vectors = outside.filter((letter) => resolve(letter)?.kind === "vector");
      const scalars = outside.filter((letter) => resolve(letter)?.kind === "scalar");
      const textual = leftTree?.type === "label" && rightTree?.type === "label";
      const rows = res.mode === "rows" ? res.rows.map((row, index) => ({
        label: row.rowLabel,
        values: Object.fromEntries(vectors.map((letter) => [letter, cellValue(resolve(letter).items[index])])),
        status: row.status,
        excluded: Boolean(row.excluded),
        tolerance: row.tolerance ?? null,
        note: row.err ?? "",
      })) : [];
      const sums = sumSlices([...check.left, ...check.right]).map((slice, index) => {
        const inside = labelsIn(safeTree(slice));
        const note = (res.notes ?? []).find((entry) => entry.type === "sum" && entry.number === index);
        const length = note?.used?.length ?? 0;
        return {
          tokens: slice,
          labels: inside,
          items: Array.from({ length }, (_, i) => ({
            label: note.used[i]?.item?.rowLabel ?? `Nilai ${i + 1}`,
            excluded: Boolean(note.used[i]?.excluded),
            values: Object.fromEntries(inside.map((letter) => {
              const value = resolve(letter);
              return [letter, cellValue(value?.kind === "vector" ? value.items[i] : value?.item)];
            })),
          })),
        };
      });
      return {
        number: number + 1,
        title: `${displayTokens(check.left)}${check.right.length ? ` = ${displayTokens(check.right)}` : ""}`,
        left: check.left,
        right: check.right,
        mode: res.mode ?? "total",
        compare: textual ? (res.compare ?? "text") : (check.right.length ? "number" : "calc"),
        status: res.status,
        summary: describeResult(res),
        labels: letters.map((letter) => ({ letter, name: label(letter)?.name ?? "", kind: kindMap[letter] ?? null })),
        scalars: Object.fromEntries(scalars.map((letter) => [letter, { ...cellValue(resolve(letter).item), label: resolve(letter).item?.rowLabel ?? "" }])),
        rows,
        sums,
        tolerance: res.rows?.[0]?.tolerance ?? null,
        result: res.mode === "total" && res.rows?.[0] ? {
          left: res.rows[0].left, right: res.rows[0].right, status: res.rows[0].status, note: res.rows[0].err ?? "",
        } : null,
      };
    });
  }
}
