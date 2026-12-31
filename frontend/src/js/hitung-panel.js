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
 *   isGone(ref)         the cell or column is no longer there (v2.45.1)
 * Optional (v2.42, a column label over several pages):
 *   linkedColumns(ref)  the same column in every part of a continued table
 *   describeColumns(refs), orderOf(ref), headerOf(ref), pageOf(ref)
 * Optional (v2.42, the sum of a range of cells):
 *   rangeBetween(a, b)  refs of the block between two cells, or null
 *   tidyRanges(refs)    overlapping blocks joined
 *   readRange(ref), describeRange(refs)
 *
 * v2.45: every change to the labels, the formula or the checks is a step that
 * Ctrl+Z takes back and Ctrl+Y brings again (see "undo and redo"), and Σ
 * after a column adds that column up: click its header, then Σ.
 *
 * v2.46: a value that is no number is listed under the formula with what can
 * be done about it (writeCell(ref, { from, to, back }) corrects the table), and
 * values can be left out before the check is saved.
 */

import { askChoice } from "./ask-dialog.js";
import {
  LETTERS,
  describeResult,
  displayTokens,
  formatNumber,
  guessNumber,
  isLabel,
  labelColor,
  labelsIn,
  normalizeNumber,
  pageRange,
  parse,
  readItem,
  runCheck,
} from "./hitung-formula.js";
import { followCellDrag } from "./cell-drag.js";

const KEYPAD = [["+", "+"], ["-", "−"], ["*", "×"], ["/", "÷"], ["(", "("], [")", ")"], ["%", "%"]];
const UNDO_LIMIT = 200;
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
  const pick = ({ kind, source, table, field, doc, row, column, rowEnd, columnEnd, docEnd, fieldEnd, summary }) => JSON.stringify(
    [kind, source, table, field, doc, row, column, rowEnd, columnEnd, docEnd, fieldEnd, summary],
  );
  return pick(a) === pick(b);
}

const sameRefs = (a, b) => a.length === b.length && a.every((ref, index) => sameRef(ref, b[index]));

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

const isOperator = (token) => ["+", "-", "*", "/"].includes(token);

/** Where the "(" that are still open stand; { at, sum } with sum = part of "Σ(". */
function openParens(tokens) {
  const stack = [];
  tokens.forEach((token, index) => {
    if (token === "(") stack.push({ at: index, sum: tokens[index - 1] === "Σ" });
    else if (token === ")") stack.pop();
  });
  return stack;
}

/** Cut a token list at the given operators, outside parentheses: [{ start, end }]. */
function splitAt(tokens, start, end, operators) {
  const parts = [];
  let depth = 0;
  let from = start;
  for (let index = start; index < end; index += 1) {
    const token = tokens[index];
    if (token === "(") depth += 1;
    if (token === ")") depth -= 1;
    // A sign ("× −B") belongs to the value behind it.
    if (depth === 0 && index > from && operators.includes(token) && !isOperator(tokens[index - 1])) {
      parts.push({ start: from, end: index });
      from = index + 1;
    }
  }
  parts.push({ start: from, end });
  return parts;
}

/**
 * v2.45: Σ pressed after what it should add up. Every term that still has a
 * list of values in it gets its own Σ: "A" becomes Σ(A), "A × B" becomes
 * Σ(A × B), and "D + A" with a single value D becomes D + Σ(A), so D is not
 * counted once per row. A "Σ(" that is still open is closed. Null when there
 * is nothing left to add up.
 */
export function sumUp(tokens, isList) {
  const open = openParens(tokens);
  const outer = open.findIndex((paren) => paren.sum);
  if (outer >= 0) return [...tokens, ...open.slice(outer).map(() => ")")];
  const lists = (part) => {
    let depth = 0;
    const inside = [];
    for (let index = part.start; index < part.end; index += 1) {
      if (tokens[index] === "(") { depth += 1; inside.push(tokens[index - 1] === "Σ"); }
      if (tokens[index] === ")") { depth -= 1; inside.pop(); }
      if (isLabel(tokens[index]) && !inside.includes(true) && isList(tokens[index])) return true;
    }
    return false;
  };
  const start = open.length ? open[open.length - 1].at + 1 : 0;
  const wrap = splitAt(tokens, start, tokens.length, ["+", "-"])
    // Next to a sum ("Σ(A) × B") only the other factors are added up.
    .flatMap((term) => (tokens.slice(term.start, term.end).includes("Σ") ? splitAt(tokens, term.start, term.end, ["*", "/"]) : [term]))
    .filter(lists);
  if (!wrap.length) return null;
  const out = [...tokens];
  wrap.reverse().forEach((part) => {
    out.splice(part.end, 0, ")");
    out.splice(part.start, 0, "Σ", "(");
  });
  return out;
}

/** Labels used outside every Σ (they are per row, or single values). */
function labelsOutsideSums(tree, out = [], inSum = false) {
  if (!tree) return out;
  if (tree.type === "sum") return out;
  if (tree.type === "label" && !inSum && !out.includes(tree.letter)) out.push(tree.letter);
  ["arg", "left", "right"].forEach((key) => labelsOutsideSums(tree[key], out, inSum));
  return out;
}

/** ``excluded``: keys of values the formula being built leaves out (v2.46). */
const emptyDraft = () => ({ left: [], right: [], side: "left", excluded: [] });

export function createHitungPanel(adapter) {
  let state = normalizeState(adapter.load?.());
  let host = null;
  let active = false;
  let draft = emptyDraft();
  let group = null;
  let lastColumn = null;
  // v2.42: what the last click on a cell put into the formula ({ ref, letter,
  // created, side, start, tokens }), for Shift + click; the range label used
  // last, for Ctrl + drag; and whether the right side became active by itself.
  let lastPick = null;
  let lastRange = null;
  let autoSide = false;
  let rangeTip = null;
  // v2.45: "Σ Jumlahkan" next to the header that was just clicked.
  let sumTip = null;
  let focusId = null;
  const open = new Set();
  let message = "";
  let messageTimer = null;
  let stepMessage = false;
  // v2.45: the instructions show until the first label, then behind "?".
  let hintOpen = null;
  // v2.45.1: a saved check that is being looked at, also while a new formula
  // is half finished; and the labels that are waiting to be picked again.
  let looking = false;
  let relink = null;
  // v2.46: corrected cells ({ ref, from, to }) in the order they were made, so
  // Ctrl+Z can take them back; what is typed in a correction field; the open
  // list of values under the formula; and long lists shown in full.
  let fixes = [];
  const typed = new Map();
  let draftOpen = false;
  const showAll = new Set();
  let removed = false;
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
    stepMessage = false;
    clearTimeout(messageTimer);
    messageTimer = setTimeout(() => { message = ""; renderBox(); }, 6000);
    renderBox();
  }

  // ---- undo and redo (v2.45) ------------------------------------------------------

  // A step is what one click or key changed in the labels, the formula or the
  // checks. update() runs after every change, so it notices steps by itself.
  const past = [];
  const future = [];
  let current = "";
  let joinStep = false;

  const takeSnapshot = () => JSON.stringify({ state, draft, fixes, group, lastColumn, lastPick, lastRange, autoSide, focusId });

  /** What counts as a change: not which field is active, or which check is marked. */
  function contentOf(snapshot) {
    const { state: { labels, checks }, draft: { left, right, excluded }, fixes: corrected } = JSON.parse(snapshot);
    return JSON.stringify([labels, checks, left, right, excluded, corrected]);
  }

  function forgetSteps() {
    past.length = 0;
    future.length = 0;
    current = takeSnapshot();
  }

  function noteStep() {
    if (!draft.left.length && !draft.right.length) { draft.excluded = []; draftOpen = false; }
    const now = takeSnapshot();
    if (contentOf(now) !== contentOf(current)) {
      // The digits of one number are one step.
      if (!joinStep || !past.length) past.push(current);
      if (past.length > UNDO_LIMIT) past.shift();
      future.length = 0;
      removed = false;
      looking = false;
      if (stepMessage) message = "";
    }
    joinStep = false;
    current = now;
  }

  function travel(from, to) {
    const target = from.pop();
    if (!target) return false;
    to.push(takeSnapshot());
    const labelsAndChecks = JSON.stringify(state);
    const made = fixes;
    ({ state, draft, fixes, group, lastColumn, lastPick, lastRange, autoSide, focusId } = JSON.parse(target));
    removed = false;
    looking = false;
    relink = null;
    current = target;
    // One of the two lists is the beginning of the other.
    made.slice(fixes.length).reverse().forEach(({ ref, from: before, to: after }) => adapter.writeCell(ref, { from: after, to: before, back: true }));
    fixes.slice(made.length).forEach(({ ref, from: before, to: after }) => adapter.writeCell(ref, { from: before, to: after }));
    if (JSON.stringify(state) !== labelsAndChecks) save();
    update();
    return true;
  }

  function undo() {
    say(travel(past, future) ? "Diurungkan. Ctrl+Y untuk mengulangi." : "Tidak ada lagi yang bisa diurungkan di Hitung.");
    stepMessage = true;
  }

  function redo() {
    say(travel(future, past) ? "Diulangi." : "Tidak ada lagi yang bisa diulangi di Hitung.");
    stepMessage = true;
  }

  // ---- labels and values ----------------------------------------------------------

  const label = (letter) => state.labels.find((entry) => entry.letter === letter) ?? null;

  /** v2.45.1: what the label stood for was deleted, or its table was. */
  const isGone = (entry) => Boolean(adapter.isGone) && entry.refs.some((ref) => adapter.isGone(ref));

  /** The name as the table is now; the stored one when there is nothing to name any more. */
  function nameOf(entry) {
    if (!adapter.isGone || isGone(entry)) return entry.name;
    return nameFor(entry.type, entry.refs);
  }

  function nameFor(type, refs) {
    if (type === "group") return `${refs.length} sel`;
    if (type === "column") return columnName(refs);
    return type === "range" ? adapter.describeRange(refs) : adapter.describe(refs[0]);
  }

  function resolve(letter) {
    const entry = label(letter);
    if (!entry) return null;
    if (entry.type === "column") {
      if (entry.refs.length === 1) {
        const column = adapter.readColumn(entry.refs[0]);
        return column ? { kind: "vector", items: column.items } : { kind: "vector", items: [] };
      }
      // v2.42: one column over several pages. Rows are numbered on through
      // the parts ("Baris 6" is the first row on page 2 of an 5 + 3 table).
      let number = 0;
      const items = entry.refs.flatMap((ref, part) => (adapter.readColumn(ref)?.items ?? []).map((item) => {
        number += 1;
        return { ...item, part, rowLabel: String(item.rowLabel ?? "").replace(/^Baris \d+/, `Baris ${number}`) };
      }));
      return { kind: "vector", items };
    }
    if (entry.type === "range") {
      // Blocks added with Ctrl + drag may overlap: every cell counts once.
      const seen = new Set();
      const items = entry.refs.flatMap((ref, part) => (adapter.readRange?.(ref)?.items ?? []).map((item) => ({ ...item, part })))
        .filter((item) => !seen.has(item.key) && seen.add(item.key));
      return { kind: "vector", items };
    }
    if (entry.type === "cell") {
      const item = adapter.readCell(entry.refs[0]);
      return { kind: "scalar", item: item ?? { key: "missing", text: "", rowLabel: entry.name } };
    }
    // Two cells of a group that were joined in the table are one value now.
    const seen = new Set();
    const items = entry.refs.map((ref, index) => adapter.readCell(ref) ?? { key: `g${index}`, text: "", rowLabel: entry.name })
      .filter((item) => !seen.has(item.key) && seen.add(item.key));
    return { kind: "vector", items };
  }

  const kinds = () => Object.fromEntries(state.labels.map((entry) => [entry.letter, entry.type === "cell" || entry.type === "column" ? adapter.kindOf?.(entry.refs[0]) ?? null : null]));

  function nextLetter() {
    return LETTERS.find((letter) => !label(letter)) ?? null;
  }

  function columnName(refs) {
    return refs.length > 1 && adapter.describeColumns ? adapter.describeColumns(refs) : adapter.describe(refs[0]);
  }

  function addLabel(type, refs) {
    const letter = nextLetter();
    if (!letter) { say("Label sudah 26 (A sampai Z). Hapus label yang tidak dipakai dulu."); return null; }
    state.labels.push({ letter, type, refs, name: nameFor(type, refs) });
    return letter;
  }

  /**
   * v2.42: a table continued on other pages brings the same column of those
   * pages along (parts already in another label stay there).
   */
  function linkedRefs(ref, letter = null) {
    const taken = (item) => state.labels.some((entry) => entry.letter !== letter && entry.type === "column" && entry.refs.some((other) => sameRef(other, item)));
    const linked = (adapter.linkedColumns?.(ref) ?? [ref]).filter((item) => sameRef(item, ref) || !taken(item));
    return linked.length ? linked : [ref];
  }

  // ---- labels that lost their column (v2.45.1) --------------------------------------

  /** Labels of a check that stand for nothing: deleted by hand, or gone with their column. */
  function brokenLabels(check) {
    const letters = checkLetters(check);
    return {
      deleted: letters.filter((letter) => !label(letter)),
      gone: letters.filter((letter) => label(letter) && isGone(label(letter))),
    };
  }

  /** "B (Kolom Harga · Tabel 1 · hal. 1) dan C" */
  function lettersText(check, letters) {
    const texts = letters.map((letter) => {
      const name = label(letter)?.name ?? check.names?.[letter];
      return name ? `${letter} (${name})` : letter;
    });
    return texts.length > 1 ? `${texts.slice(0, -1).join(", ")} dan ${texts[texts.length - 1]}` : texts[0];
  }

  function brokenText(check, { deleted, gone }) {
    const parts = [];
    if (deleted.length) parts.push(`Label ${lettersText(check, deleted)} sudah dihapus.`);
    if (gone.length) parts.push(`Isi label ${lettersText(check, gone)} sudah tidak ada di tabel.`);
    return parts.join(" ");
  }

  /** The next column, cell or range that is clicked gets the letter that is missing. */
  function startRelink(check) {
    const { deleted, gone } = brokenLabels(check);
    relink = { letters: [...deleted, ...gone].sort(), names: Object.fromEntries([...deleted, ...gone].map((letter) => [letter, label(letter)?.name ?? check.names?.[letter] ?? ""])) };
    focusId = check.id;
    looking = true;
    group = null;
    update();
    refocus();
  }

  function relinkTo(type, refs) {
    const letter = relink.letters.shift();
    const entry = { letter, type, refs, name: nameFor(type, refs) };
    const at = state.labels.findIndex((item) => item.letter >= letter);
    if (at < 0) state.labels.push(entry);
    else state.labels.splice(at, label(letter) ? 1 : 0, entry);
    const done = !relink.letters.length;
    if (done) relink = null;
    lastPick = null;
    save();
    update();
    // The check that was repaired stays marked.
    looking = true;
    if (done) say(`Label ${letter} sekarang ${entry.name}.`);
    decorate();
  }

  function stopRelink() {
    relink = null;
    looking = false;
    update();
  }

  /** Pages of a label's values: [1, 2] for a column over two pages. */
  function labelPages(entry) {
    if (!entry || !adapter.pageOf) return [];
    return [...new Set(entry.refs.map((ref) => adapter.pageOf(ref)).filter(Boolean))].sort((a, b) => a - b);
  }

  function sortParts(refs) {
    if (!adapter.orderOf) return refs;
    return refs
      .map((ref, index) => ({ ref, index, order: adapter.orderOf(ref) }))
      .sort((a, b) => (a.order[0] - b.order[0]) || (a.order[1] - b.order[1]) || (a.index - b.index))
      .map((entry) => entry.ref);
  }

  /** The row set of a label changed: unticked rows of checks using it no longer point at the same rows. */
  function resetExclusions(letter) {
    let cleared = false;
    state.checks.forEach((check) => {
      if (check.excluded?.length && [...check.left, ...check.right].includes(letter)) {
        check.excluded = [];
        cleared = true;
      }
    });
    return cleared ? " Centang yang tadi dihilangkan di cek yang memakai label ini dikembalikan." : "";
  }

  function partsText(entry) {
    const pages = labelPages(entry);
    const rows = resolve(entry.letter)?.items?.length ?? 0;
    return pages.length > 1 ? `${rows} baris dari halaman ${pageRange(pages)}` : `${rows} baris${pages.length ? ` dari halaman ${pages[0]}` : ""}`;
  }

  const sameHeader = (a, b) => {
    const key = (text) => String(text ?? "").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
    return Boolean(adapter.headerOf) && key(adapter.headerOf(a)) !== "" && key(adapter.headerOf(a)) === key(adapter.headerOf(b));
  };

  /**
   * Ctrl + click on a column header (v2.42). A column that is part of a label
   * over several pages is taken out of it; any other column is joined to the
   * column label it continues (same header, another table; else the column
   * label used last). Returns false when there is nothing to join to.
   */
  function joinColumn(ref) {
    if (ref?.source !== "table") return false;
    const owner = state.labels.find((entry) => entry.type === "column" && entry.refs.some((item) => sameRef(item, ref)));
    if (owner && owner.refs.length > 1) {
      owner.refs = owner.refs.filter((item) => !sameRef(item, ref));
      owner.name = columnName(owner.refs);
      lastColumn = owner.letter;
      const page = adapter.pageOf?.(ref);
      const cleared = resetExclusions(owner.letter);
      save();
      say(`Kolom ${adapter.headerOf?.(ref) || "ini"}${page ? ` di halaman ${page}` : ""} dilepas dari label ${owner.letter}. ${owner.letter} sekarang berisi ${partsText(owner)}.${cleared}`);
      update();
      return true;
    }
    if (owner) return false;
    const candidates = state.labels.filter((entry) => entry.type === "column"
      && entry.refs.every((item) => item.source === "table") && !entry.refs.some((item) => item.table === ref.table));
    const byHeader = candidates.filter((entry) => sameHeader(entry.refs[0], ref));
    const target = byHeader.find((entry) => entry.letter === lastColumn) ?? byHeader[byHeader.length - 1]
      ?? candidates.find((entry) => entry.letter === lastColumn) ?? null;
    if (!target) return false;
    target.refs = sortParts([...target.refs, ref]);
    target.name = columnName(target.refs);
    lastColumn = target.letter;
    const page = adapter.pageOf?.(ref);
    const cleared = resetExclusions(target.letter);
    save();
    say(`Kolom ${adapter.headerOf?.(ref) || "ini"}${page ? ` di halaman ${page}` : ""} disambung ke label ${target.letter}. Sekarang ${target.letter} berisi ${partsText(target)}. Ctrl + klik judul kolomnya lagi untuk melepas sambungan.${cleared}`);
    update();
    return true;
  }

  function usedBy(letter) {
    return state.checks.filter((check) => [...check.left, ...check.right].includes(letter));
  }

  function removeLabel(letter) {
    const using = usedBy(letter);
    if (using.length && !globalThis.confirm?.(`Label ${letter} dipakai di ${using.length} cek. Kalau dihapus, cek itu tidak bisa dihitung sampai kolom atau selnya dipilih ulang. Hapus?`)) return;
    // So the check can still say what it is missing.
    const name = label(letter) ? nameOf(label(letter)) : "";
    using.forEach((check) => { check.names = { ...check.names, [letter]: name }; });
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
    if (relink) {
      relinkTo(ref.kind === "column" ? "column" : "cell", ref.kind === "column" ? linkedRefs(ref, relink.letters[0]) : [ref]);
      return;
    }
    lastPick = null;
    if (ref.kind === "column") {
      group = null;
      if (add && joinColumn(ref)) return;
      const existing = state.labels.find((entry) => entry.type === "column" && entry.refs.some((item) => sameRef(item, ref)));
      if (existing) {
        lastColumn = existing.letter;
        insertColumn(existing.letter);
        update();
        offerSum(existing.letter, ref);
        return;
      }
      const linked = linkedRefs(ref);
      const letter = addLabel("column", linked);
      if (letter) {
        lastColumn = letter;
        insertColumn(letter);
        save();
        if (linked.length > 1) {
          say(`Tabel ini bersambung, jadi label ${letter} langsung berisi ${partsText(label(letter))}. Ctrl + klik judul kolom di salah satu halaman untuk melepasnya.`);
        }
      }
      update();
      if (letter) offerSum(letter, ref);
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
    if (letter) {
      insert(letter);
      lastPick = { ref, letter, created: !existing, side: draft.side, start: draft[draft.side].length - 1, tokens: [letter] };
    }
    if (!existing && letter) save();
    update();
  }

  // ---- a range of cells (v2.42) ---------------------------------------------------

  /**
   * A block of cells, dragged over or given with Shift + click, becomes one
   * label and goes into the formula as its total: Σ(A). With Ctrl held it is
   * added to the range used last, so one total can cover several places.
   */
  function pickRange(refs, { add = false } = {}) {
    if (relink) { relinkTo("range", refs); return; }
    group = null;
    const target = add && label(lastRange)?.type === "range" ? label(lastRange) : null;
    if (target) {
      const joined = [...target.refs, ...refs.filter((ref) => !target.refs.some((other) => sameRef(other, ref)))];
      target.refs = adapter.tidyRanges?.(joined) ?? joined;
      target.name = adapter.describeRange(target.refs);
      const cleared = resetExclusions(target.letter);
      lastPick = null;
      save();
      say(`Rentang ditambahkan ke label ${target.letter}. Sekarang ${target.letter} berisi ${rangeText(target.refs)}.${cleared}`);
      update();
      return;
    }
    const existing = state.labels.find((entry) => entry.type === "range" && sameRefs(entry.refs, refs));
    const letter = existing?.letter ?? addLabel("range", refs);
    if (letter) {
      lastRange = letter;
      insertTotal(letter, { created: !existing });
      if (!existing) save();
    }
    update();
  }

  /** Shift + click: from the cell clicked before up to this one. */
  function pickUntil(ref) {
    const from = lastPick;
    const refs = adapter.rangeBetween?.(from.ref, ref);
    if (!refs) {
      say("Rentang hanya bisa di tabel yang sama, atau di tabel yang bersambung ke halaman lain. Untuk menambah angka dari tabel lain ke jumlah yang sama, tahan Ctrl lalu tarik selnya.");
      return;
    }
    takeBack(from);
    pickRange(refs);
    // Another Shift + click moves the end; the start stays.
    if (lastPick) lastPick.ref = from.ref;
  }

  /** Take out what a click added, as long as it is still the last thing there. */
  function takeBack(pick) {
    const tokens = draft[pick.side];
    if (tokens.slice(pick.start).join(" ") !== pick.tokens.join(" ")) return;
    tokens.splice(pick.start);
    draft.side = pick.side;
    const used = draft.left.includes(pick.letter) || draft.right.includes(pick.letter) || usedBy(pick.letter).length > 0;
    if (pick.created && !used) state.labels = state.labels.filter((entry) => entry.letter !== pick.letter);
  }

  /** "6 angka, jumlah 499.48", for a range that is being dragged or was made. */
  function rangeText(refs) {
    const seen = new Set();
    return itemsText(refs.flatMap((ref) => adapter.readRange(ref)?.items ?? [])
      .filter((item) => !seen.has(item.key) && seen.add(item.key)));
  }

  function itemsText(values) {
    const items = values.map(readItem).filter((item) => !item.empty);
    const numbers = items.filter((item) => item.number !== null);
    const total = Math.round(numbers.reduce((sum, item) => sum + item.number, 0) * 1e9) / 1e9;
    const other = items.length - numbers.length;
    return `${numbers.length} angka, jumlah ${formatNumber(total, Math.max(0, ...numbers.map((item) => item.decimals)))}${other ? ` · ${other} bukan angka` : ""}`;
  }

  /** Press on a cell while Hitung is on: a drag to another cell makes a range. */
  function followRange(event) {
    const start = adapter.refAt(event.target);
    if (event.button !== 0 || event.pointerType === "touch" || event.shiftKey || !adapter.rangeBetween) return;
    if (start?.kind !== "cell" || Number.isInteger(start.summary)) return;
    let refs = null;
    const clear = () => {
      document.querySelectorAll(".is-hitung-range").forEach((cell) => cell.classList.remove("is-hitung-range"));
      rangeTip?.remove();
      rangeTip = null;
    };
    followCellDrag(event, {
      cellAt: (target) => {
        const ref = target ? adapter.refAt(target) : null;
        return ref?.kind === "cell" && !Number.isInteger(ref.summary) ? ref : null;
      },
      same: sameRef,
      onMove: (ref, element) => {
        const next = adapter.rangeBetween(start, ref);
        if (!next) return;
        refs = next;
        clear();
        refs.flatMap((part) => adapter.cellsFor(part)).forEach((cell) => cell.classList.add("is-hitung-range"));
        rangeTip = el("div", "hitung-range-tip", `Σ ${rangeText(refs)}`);
        document.body.append(rangeTip);
        const box = element.getBoundingClientRect();
        const below = box.bottom + 6 + rangeTip.offsetHeight <= window.innerHeight;
        rangeTip.style.top = `${Math.round(below ? box.bottom + 6 : box.top - rangeTip.offsetHeight - 6)}px`;
        rangeTip.style.left = `${Math.round(Math.max(8, Math.min(box.left, window.innerWidth - rangeTip.offsetWidth - 8)))}px`;
      },
      onEnd: () => {
        clear();
        // Back on the cell it started from: that is a click.
        const [only] = refs ?? [];
        if (!active || !refs || (refs.length === 1 && (only.source === "table"
          ? only.row === only.rowEnd && only.column === only.columnEnd : only.doc === only.docEnd && only.field === only.fieldEnd))) return;
        pickRange(refs, { add: event.ctrlKey || event.metaKey });
        refocus();
      },
      onCancel: clear,
    });
  }

  // ---- the draft formula ----------------------------------------------------------

  function insert(token) {
    // After a total the matching side is active by itself. An operator can
    // only mean that the left side goes on: Σ(A) + …
    if (autoSide && draft.side === "right" && !draft.right.length && ["+", "-", "*", "/", "%", ")"].includes(token)) draft.side = "left";
    autoSide = false;
    const tokens = draft[draft.side];
    if (token === "Σ") { tokens.push("Σ", "("); return; }
    tokens.push(token);
  }

  /** A range goes in as Σ(A); then the side to match it with is next. */
  function insertTotal(letter, { created = false } = {}) {
    const tokens = draft[draft.side];
    const open = tokens[tokens.length - 1] === "(" && tokens[tokens.length - 2] === "Σ";
    const added = open ? [letter, ")"] : ["Σ", "(", letter, ")"];
    lastPick = { ref: null, letter, created, side: draft.side, start: tokens.length, tokens: added };
    tokens.push(...added);
    autoSide = draft.side === "left" && !draft.right.length && tokens.length === 4;
    if (autoSide) draft.side = "right";
  }

  /**
   * The Σ key. Behind a column it adds that column up (v2.45), so clicking the
   * Qty header and then Σ gives Σ(A); in an empty field or behind an operator
   * it opens "Σ(" for what is clicked next.
   */
  function pressSum() {
    const tokens = draft[draft.side];
    const last = tokens[tokens.length - 1];
    if (!tokens.length || last === "(" || isOperator(last)) { insert("Σ"); return; }
    const summed = sumUp(tokens, (letter) => Boolean(label(letter)) && label(letter).type !== "cell");
    if (!summed) {
      say(sumSlices(tokens).length ? "Bagian ini sudah dijumlah."
        : "Belum ada yang bisa dijumlah. Klik judul kolomnya dulu, lalu Σ Jumlahkan.");
      return;
    }
    draft[draft.side] = summed;
    lastPick = null;
    // The total is there: what it should match is next.
    autoSide = draft.side === "left" && !draft.right.length && isTotal(summed);
    if (autoSide) draft.side = "right";
  }

  /** Σ next to the header just clicked, with the total it will give. */
  function offerSum(letter, ref) {
    const tokens = draft[draft.side];
    const before = tokens[tokens.length - 2];
    // Only where Σ adds up this column alone; "A × B" is a check per row, and
    // so is its other side.
    if (!active || tokens[tokens.length - 1] !== letter || (before && !["(", "+", "-"].includes(before))) return;
    if (draft.side === "right" && draft.left.length) return;
    const items = resolve(letter)?.items ?? [];
    if (!mostlyNumbers(items)) return;
    const node = btn("", "hitung-sum-tip", "Jumlahkan seluruh kolom ini");
    node.append(el("b", "", "Σ Jumlahkan"), el("span", "", itemsText(items)));
    node.addEventListener("mousedown", (event) => event.preventDefault());
    node.addEventListener("click", () => { pressSum(); update(); refocus(); });
    document.body.append(node);
    sumTip = { node, ref };
    placeSumTip();
  }

  function mostlyNumbers(items) {
    const filled = items.map(readItem).filter((item) => !item.empty);
    return filled.filter((item) => item.number !== null).length * 2 > filled.length;
  }

  /** The label when the formula is one column and nothing else yet. */
  function loneColumn(check) {
    const entry = check.left.length === 1 && !check.right.length ? label(check.left[0]) : null;
    return entry && entry.type !== "cell" ? entry : null;
  }

  function hideSumTip() {
    sumTip?.node.remove();
    sumTip = null;
  }

  /** Above the header, also after scrolling; gone when the header is out of view. */
  function placeSumTip() {
    if (!sumTip) return;
    const header = adapter.headerFor?.(sumTip.ref);
    const box = header?.getBoundingClientRect();
    if (!box?.width) { hideSumTip(); return; }
    const { node } = sumTip;
    const frame = header.closest?.(".data-table-wrap, .snip-grid-scroll")?.getBoundingClientRect();
    const left = Math.max(0, frame?.left ?? 0);
    const right = Math.min(window.innerWidth, frame?.right ?? window.innerWidth);
    node.hidden = box.bottom < 0 || box.top > window.innerHeight || box.right < left || box.left > right;
    if (node.hidden) return;
    const above = box.top - node.offsetHeight - 6;
    node.style.top = `${Math.round(above >= 4 ? above : box.bottom + 6)}px`;
    node.style.left = `${Math.round(Math.max(8, Math.min(Math.max(box.left, left), window.innerWidth - node.offsetWidth - 8)))}px`;
  }

  /** Is this side one total, like Σ(A) or Σ(A) × 11%? */
  function isTotal(tokens) {
    const tree = safeTree(tokens);
    return Boolean(tree) && sumSlices(tokens).length > 0 && !labelsOutsideSums(tree).length;
  }

  /** A column to match a total with is a total too. */
  function insertColumn(letter) {
    if (draft.side === "right" && !draft.right.length && isTotal(draft.left)) {
      draft.right.push("Σ", "(", letter, ")");
      autoSide = false;
    } else insert(letter);
  }

  function backspace() {
    // Nothing on the right yet: go on deleting on the left.
    if (draft.side === "right" && !draft.right.length) draft.side = "left";
    autoSide = false;
    lastPick = null;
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
      joinStep = Boolean(last && numberish(last));
      if (joinStep) tokens[tokens.length - 1] = last + key;
      else tokens.push(key);
      return true;
    }
    const op = { "+": "+", "-": "-", "*": "*", "/": "/", "(": "(", ")": ")", "%": "%", "×": "*", "÷": "/", "Σ": "Σ" }[key];
    if (op) { if (op === "Σ") pressSum(); else insert(op); return true; }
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
      const [left, right] = [prepare(draft.left), prepare(draft.right)];
      // A value left out counts nowhere: not in any Σ, not as a row.
      const places = ["row", ...sumSlices([...left, ...right]).map((_, index) => `Σ${index}`)];
      return { left, right, excluded: draft.excluded.flatMap((key) => places.map((place) => `${place}@${key}`)), draft: true };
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
    const rows = result(check).mode === "rows";
    const excluded = check.excluded.filter((key) => (rows || !key.startsWith("row@")) && excludedNow({ ...check, excluded: [key] }).length);
    state.checks.push({ id, left: check.left, right: check.right, excluded });
    draft = emptyDraft();
    lastPick = null;
    autoSide = false;
    focusId = id;
    save();
    update();
    say("Cek disimpan.");
  }

  // ---- results ----------------------------------------------------------------------

  function checkLetters(check) {
    return [...new Set([...labelsIn(safeTree(check.left)), ...labelsIn(safeTree(check.right))])];
  }

  /** Pages the values of a check come from, when that is more than one page. */
  function checkPages(check) {
    const pages = [...new Set(checkLetters(check).flatMap((letter) => labelPages(label(letter))))].sort((a, b) => a - b);
    return pages.length > 1 ? pages : [];
  }

  /** "Jumlah baris berbeda": say which label misses a page, and how to add it. */
  function lengthHint(check) {
    const parts = checkLetters(check).map(label).filter((entry) => entry?.type === "column")
      .map((entry) => ({ entry, pages: labelPages(entry) }));
    if (parts.length < 2) return "";
    const widest = parts.reduce((best, part) => (part.pages.length > best.pages.length ? part : best), parts[0]);
    const short = parts.filter((part) => part.pages.length < widest.pages.length);
    if (!short.length) return "";
    const missing = widest.pages.filter((page) => !short[0].pages.includes(page));
    return ` Label ${widest.entry.letter} berisi halaman ${pageRange(widest.pages)}, label ${short.map((part) => part.entry.letter).join(", ")} hanya halaman ${pageRange(short[0].pages)}. Ctrl + klik judul kolom ${short[0].entry.letter} di halaman ${pageRange(missing)} untuk menyambungnya.`;
  }

  /**
   * v2.45.1: a value whose tick was taken away is remembered by its row
   * ("row@…"), not by its number ("row#4"), so it stays the same value when
   * rows are added or deleted. Numbers of checks saved before that still work.
   */
  function tickedItems(check, prefix) {
    if (prefix === "row") return anchorItems(check);
    const slice = sumSlices([...check.left, ...check.right])[Number(prefix.slice(1))];
    const letter = labelsIn(safeTree(slice)).find((candidate) => resolve(candidate)?.kind === "vector");
    return letter ? resolve(letter).items : [];
  }

  function excludedNow(check) {
    return (check.excluded ?? []).flatMap((key) => {
      const at = key.indexOf("@");
      if (at < 0) return [key];
      const prefix = key.slice(0, at);
      const index = tickedItems(check, prefix).findIndex((item) => item.key === key.slice(at + 1));
      return index < 0 ? [] : [`${prefix}#${index}`];
    });
  }

  function result(check) {
    const broken = brokenLabels(check);
    if (broken.deleted.length || broken.gone.length) {
      return { status: "error", error: brokenText(check, broken), broken, rows: [], notes: [] };
    }
    const res = runCheck({ ...check, excluded: excludedNow(check) }, resolve, { kinds: kinds() });
    if (res.status === "error" && /^Jumlah baris berbeda/.test(res.error ?? "")) res.error += lengthHint(check);
    return res;
  }

  function summaryOf(check, res) {
    const pages = res.status === "error" ? [] : checkPages(check);
    const parts = [describeResult(res)];
    if (pages.length) parts.push(`halaman ${pageRange(pages)}`);
    // Per row "dilewati" is counted already.
    const out = leftOut(res).length;
    if (out) parts.push(`${out} tidak dihitung`);
    const tidied = tidiedItems(check, res).length;
    if (tidied) parts.push(`${tidied} angka dirapikan`);
    return parts.join(" · ");
  }

  // ---- values that are no number, and values left out (v2.46) ------------------------

  const sumEntries = (res) => (res.notes ?? []).filter((note) => note.type === "sum").flatMap((note) => note.used);

  /** Values taken out of a Σ: [{ key, item }]. */
  const leftOut = (res) => sumEntries(res).filter((entry) => entry.excluded);

  /** What keeps a check from being computed: [{ key, item }], key null when it cannot be left out. */
  function problemsOf(res) {
    const found = sumEntries(res).filter((entry) => !entry.excluded && !entry.skip && entry.bad).map((entry) => ({ key: entry.key, item: entry.bad }));
    (res.rows ?? []).filter((row) => row.status === "error" && row.bad)
      .forEach((row) => found.push({ key: res.mode === "rows" ? row.key : null, item: row.bad }));
    return found.filter((entry, index) => found.findIndex((other) => other.key === entry.key && other.item.key === entry.item.key) === index);
  }

  /** Numbers read without a stray mark ("5." as 5), as far as they count. */
  function tidiedItems(check, res) {
    if (res.broken) return [];
    const out = new Set(leftOut(res).map((entry) => entry.item?.key));
    return checkLetters(check).flatMap((letter) => {
      const value = resolve(letter);
      return value?.kind === "vector" ? value.items : value?.item ? [value.item] : [];
    }).map(readItem).filter((item, index, list) => item.tidied && !out.has(item.key) && list.findIndex((other) => other.key === item.key) === index);
  }

  /** Correct a cell from the list: the table itself is edited. */
  function fixValue(item, text) {
    const to = String(text ?? "").trim();
    if (readItem({ text: to }).number === null) { say("Isi dengan angka, misalnya 5 atau 1,250.50."); return; }
    if (!adapter.writeCell?.(item.ref, { from: item.text, to })) { say("Sel ini sudah berubah. Cek lagi isinya di tabel."); return; }
    fixes = [...fixes, { ref: item.ref, from: item.text, to }];
    typed.delete(item.key);
    say(`${item.rowLabel}: "${item.text}" diganti jadi ${to} di tabel. Salah? Tekan Ctrl+Z.`);
    update();
    refocus();
  }

  async function leaveOutAll(check, problems) {
    const ask = adapter.ask ?? askChoice;
    const answer = await ask({
      title: `Keluarkan ${problems.length} isi yang bukan angka dari hitungan?`,
      text: "Yang tidak akan dihitung:",
      items: problems.map(({ item }) => `${item.rowLabel}: "${item.text}"`),
      note: "Isi tabel tidak dihapus. Bisa dibatalkan dengan Ctrl+Z.",
      choices: [{ id: "yes", label: "Ya, jangan dihitung" }],
    });
    if (answer !== "yes") { refocus(); return; }
    setExcluded(check, problems.map((entry) => entry.key), true);
    say(`${problems.length} isi yang bukan angka tidak dihitung.`);
    refocus();
  }

  /** The row a value is in, as a link to its place in the PDF. */
  function placeLink(item) {
    const node = btn(item.rowLabel || "Nilai", "hitung-fix-place", "Lihat di PDF");
    node.addEventListener("click", () => { if (item.location) adapter.locate(item.location); });
    return node;
  }

  /** "2 isi bukan angka": every value with its two ways out, right where the problem is reported. */
  function problemList(check, res) {
    const problems = problemsOf(res);
    if (!problems.length) return null;
    const box = el("div", "hitung-fix");
    const counted = sumEntries(res).filter((entry) => entry.v !== null && !entry.excluded).length + (res.rows ?? []).filter((row) => typeof row.left === "number").length;
    // Misread numbers ("4.O") say nothing about the column.
    const words = problems.filter(({ item }) => !guessNumber(item.text)).length;
    const wrongColumn = words > 2 && words > counted;
    const intro = el("p", "hitung-fix-title");
    intro.append(el("strong", "", `${problems.length} isi bukan angka. `), wrongColumn
      ? "Sepertinya kolom ini memang bukan kolom angka. Kalau salah pilih, tekan Ctrl+Z."
      : "Salah baca? Betulkan angkanya. Memang bukan angka? Pilih Jangan dihitung.");
    box.append(intro);
    const id = check.draft ? "draft" : check.id;
    const shown = showAll.has(id) ? problems : problems.slice(0, wrongColumn ? 3 : 5);
    shown.forEach(({ key, item }) => {
      const line = el("div", "hitung-fix-row");
      line.append(placeLink(item), el("span", "hitung-fix-text", `"${item.text}"`));
      const buttons = el("span", "hitung-fix-actions");
      if (item.ref && adapter.writeCell) {
        const input = el("input", "hitung-fix-input");
        input.type = "text";
        input.inputMode = "decimal";
        input.dataset.fix = `${id}:${item.key}`;
        input.value = typed.get(item.key) ?? guessNumber(item.text);
        input.placeholder = "angka";
        input.setAttribute("aria-label", `Angka yang benar untuk ${item.rowLabel}`);
        input.addEventListener("input", () => typed.set(item.key, input.value));
        input.addEventListener("keydown", (event) => {
          if (event.key === "Enter") { event.preventDefault(); fixValue(item, input.value); }
          if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); refocus(); }
        });
        const fix = btn("Betulkan", "button button-small", "Ganti isi sel ini di tabel dengan angka di sebelah kiri");
        fix.addEventListener("click", () => fixValue(item, input.value));
        buttons.append(input, fix);
      }
      if (key) {
        const skip = btn("Jangan dihitung", "button button-small", "Isi sel tetap ada di tabel, hanya tidak ikut dihitung");
        skip.addEventListener("click", () => { setExcluded(check, [key], true); refocus(); });
        buttons.append(skip);
      }
      line.append(buttons);
      box.append(line);
    });
    const foot = el("div", "hitung-fix-foot");
    if (shown.length < problems.length) {
      const more = btn(`Tampilkan ${problems.length - shown.length} lagi`, "hitung-link");
      more.addEventListener("click", () => { showAll.add(id); renderBox(); });
      foot.append(more);
    }
    const removable = problems.filter((entry) => entry.key);
    if (removable.length > 1) {
      const all = btn(`Jangan hitung semua yang bukan angka (${removable.length})`, "hitung-link", "Daftarnya ditampilkan dulu sebelum dikeluarkan");
      all.addEventListener("click", () => { void leaveOutAll(check, removable); });
      foot.append(all);
    }
    if (foot.children.length) box.append(foot);
    return box;
  }

  /** Under the formula: what is left out, and numbers that were tidied up. */
  function draftNotes(check, res) {
    const nodes = [];
    const out = leftOut(res);
    if (out.length) {
      const line = el("p", "hitung-out-note");
      line.append(el("strong", "", `Tidak dihitung (${out.length}): `));
      out.slice(0, 4).forEach((entry, index) => {
        const again = btn("Hitung lagi", "hitung-link");
        again.addEventListener("click", () => { setExcluded(check, [entry.key], false); refocus(); });
        line.append(`${index ? " · " : ""}${entry.item?.rowLabel ?? "Nilai"} "${entry.item?.text ?? ""}" `, again);
      });
      if (out.length > 4) line.append(` · dan ${out.length - 4} lagi`);
      nodes.push(line);
    }
    const tidied = tidiedItems(check, res);
    if (tidied.length) {
      const line = el("p", "hitung-out-note is-tidied");
      line.append(el("strong", "", "Dirapikan otomatis: "));
      tidied.slice(0, 4).forEach((item, index) => line.append(index ? " · " : "", placeLink(item), ` "${item.text}" dibaca ${formatNumber(item.number, item.decimals)}`));
      line.append(`${tidied.length > 4 ? ` · dan ${tidied.length - 4} lagi` : ""}. Cocokkan dengan PDF.`);
      nodes.push(line);
    }
    return nodes;
  }

  /** Items of the first column label of a check: what its rows are. */
  function anchorItems(check) {
    const letter = [...labelsIn(safeTree(check.right)), ...labelsIn(safeTree(check.left))]
      .find((candidate) => resolve(candidate)?.kind === "vector");
    return letter ? resolve(letter).items : [];
  }

  /** A "Halaman 2 · 3 baris" row before each page's values, when they come from several pages. */
  function pageGroups(pages) {
    const known = pages.filter(Boolean);
    if (new Set(known).size < 2) return null;
    const counts = new Map();
    known.forEach((page) => counts.set(page, (counts.get(page) ?? 0) + 1));
    return (index, columns) => {
      const page = pages[index];
      if (!page || (index > 0 && pages[index - 1] === page)) return null;
      const tr = el("tr", "hitung-used-group");
      const td = el("td", "", `Halaman ${page} · ${counts.get(page)} baris`);
      td.colSpan = columns;
      tr.append(td);
      return tr;
    };
  }

  function focusCheck() {
    const pending = looking ? null : draftCheck();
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
    setExcluded(check, [key], !excludedNow(check).includes(key));
  }

  /** Leave values out of a check, or take them in again; also while it is still a formula (v2.46). */
  function setExcluded(check, keys, out) {
    const list = new Set(check.draft ? draft.excluded : check.excluded ?? []);
    keys.forEach((key) => {
      const [prefix, index] = key.split("#");
      const item = tickedItems(check, prefix)[Number(index)];
      const stable = check.draft ? item?.key : item?.key ? `${prefix}@${item.key}` : key;
      if (!stable) return;
      if (out) list.add(stable);
      else { list.delete(stable); list.delete(key); }
    });
    if (check.draft) draft.excluded = [...list];
    else { check.excluded = [...list]; save(); }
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
    const within = host.contains(document.activeElement) ? document.activeElement : null;
    const hadFocus = within?.dataset?.side;
    const fixing = within?.dataset?.fix;
    const box = el("div", "hitung-box");

    const row = el("div", "hitung-row");
    row.append(el("span", "hitung-caption", "Rumus"), field("left", "klik kolom atau sel"),
      el("span", "hitung-caption", "cocokkan dengan"), field("right", "opsional"));
    const focus = focusCheck();
    if (focus?.draft && focus.result.mode === "rows") row.append(el("span", "hitung-chip", "per baris"));
    row.append(el("span", "hitung-spacer"));
    const clear = btn("Hapus", "button button-small", "Kosongkan rumus");
    clear.addEventListener("click", () => { draft = emptyDraft(); lastPick = null; autoSide = false; update(); });
    const keep = btn("Simpan cek", "button button-small button-primary", "Enter");
    keep.addEventListener("click", saveDraft);
    row.append(clear, keep);

    const keys = el("div", "hitung-row hitung-keys-row");
    const pad = el("span", "hitung-keys");
    KEYPAD.forEach(([token, shown]) => {
      const key = btn(shown, "hitung-key", token === "%" ? "Persen: 11% = 0,11" : "");
      key.addEventListener("mousedown", (event) => event.preventDefault());
      key.addEventListener("click", () => { insert(token); update(); refocus(); });
      pad.append(key);
    });
    const tool = (text, className, title, action) => {
      const node = btn(text, `hitung-key ${className}`.trim(), title);
      node.addEventListener("mousedown", (event) => event.preventDefault());
      node.addEventListener("click", action);
      pad.append(node);
      return node;
    };
    tool("Σ Jumlahkan", "hitung-key-sum", "Klik judul kolomnya dulu, lalu tombol ini: Σ(A). Bisa juga diklik lebih dulu, sebelum kolomnya.", (event) => {
      // The second half of a double click would open another Σ( on the other side.
      if (event.detail > 1) return;
      pressSum();
      update();
      refocus();
    });
    tool("⌫", "", "Hapus tanda terakhir (Backspace)", () => { backspace(); update(); refocus(); });
    [["↶", "Urungkan", "Ctrl+Z", past, undo], ["↷", "Ulangi", "Ctrl+Y", future, redo]].forEach(([sign, name, keys, steps, action]) => {
      const node = tool(sign, "", `${name} langkah terakhir di Hitung (${keys})`, () => { action(); refocus(); });
      node.setAttribute("aria-label", name);
      node.disabled = !steps.length;
    });
    const showHint = hintOpen ?? !(state.labels.length || state.checks.length || draft.left.length || draft.right.length);
    const help = tool("?", "", showHint ? "Tutup cara pakai" : "Cara pakai Hitung", () => { hintOpen = !showHint; renderBox(); refocus(); });
    help.setAttribute("aria-label", "Cara pakai Hitung");
    help.setAttribute("aria-expanded", String(showHint));
    keys.append(pad);
    if (showHint) keys.append(el("p", "hitung-hint",
      "Klik judul kolom atau sel untuk memberi label; tabel yang bersambung ke halaman lain ikut otomatis. Total satu kolom: klik judul kolomnya, lalu Σ Jumlahkan. Kolom dengan kolom (A × B) dihitung per baris. Tarik dari sel awal ke sel akhir, atau klik lalu Shift + klik = jumlah rentang. Ctrl + klik beberapa sel = satu label; Ctrl + klik judul kolom di halaman lain = sambung atau lepas. Salah klik: Ctrl+Z, ulangi dengan Ctrl+Y. Esc untuk keluar."));
    box.append(row, keys);

    const lone = focus?.draft ? loneColumn(focus.check) : null;
    if (lone && mostlyNumbers(resolve(lone.letter).items)) {
      // v2.45: a column by itself is not a calculation yet; its total usually is what is wanted.
      box.append(el("p", "hitung-preview", `${lone.letter}: ${itemsText(resolve(lone.letter).items)}. Klik Σ Jumlahkan untuk memakai jumlahnya, atau lanjutkan rumusnya.`));
    } else if (focus?.draft) {
      const problems = problemList(focus.check, focus.result);
      // The list below says which values; no need to say it twice.
      const line = previewLine(problems && focus.result.error ? { ...focus.result, error: "Belum bisa dihitung. Bereskan dulu yang di bawah ini." } : focus.result);
      const pickable = focus.result.mode === "rows" || sumEntries(focus.result).length;
      if (pickable) {
        const choose = btn(draftOpen ? "Tutup daftar" : "Pilih yang dihitung", "button button-small", "Daftar semua angkanya, dengan centang untuk yang ikut dihitung");
        choose.setAttribute("aria-expanded", String(draftOpen));
        choose.addEventListener("click", () => { draftOpen = !draftOpen; renderBox(); refocus(); });
        line.append(el("span", "hitung-spacer"), choose);
      }
      box.append(line);
      if (problems) box.append(problems);
      box.append(...draftNotes(focus.check, focus.result));
      if (draftOpen && pickable) box.append(details(focus.check, focus.result));
    }
    else if (draft.left.length) {
      const pending = draftCheck();
      let problem = pending?.error ?? "";
      if (!problem) {
        try { parse(pending.left); if (pending.right.length) parse(pending.right); } catch (error) { problem = error.message; }
      }
      if (problem) box.append(el("p", "hitung-preview is-pending", problem));
    }
    if (relink) {
      const [letter] = relink.letters;
      const ask = el("p", "hitung-relink");
      ask.append("Klik judul kolom atau sel di tabel untuk label ", badge(letter), relink.names[letter] ? ` (tadinya ${relink.names[letter]}). ` : ". ");
      const cancel = btn("Batal", "hitung-link", "Esc");
      cancel.addEventListener("click", () => { stopRelink(); refocus(); });
      ask.append(cancel);
      box.append(ask);
    }
    if (message) box.append(el("p", "hitung-message", message));

    if (state.labels.length) {
      const strip = el("div", "hitung-labels");
      strip.append(el("span", "hitung-caption", "Label"));
      state.labels.forEach((entry) => {
        const gone = isGone(entry);
        const chip = el("span", `hitung-label-chip${group === entry.letter ? " is-building" : ""}${gone ? " is-gone" : ""}`);
        const pick = btn("", "hitung-label-pick", gone ? "Kolom atau selnya sudah tidak ada di tabel" : `Masukkan ${entry.letter} ke rumus`);
        pick.append(badge(entry.letter), el("span", "", gone ? `${entry.name} (sudah tidak ada)` : nameOf(entry)));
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
    if (fixing) [...host.querySelectorAll(".hitung-fix-input")].find((input) => input.dataset.fix === fixing)?.focus({ preventScroll: true });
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
      if (key === "Escape") { event.preventDefault(); if (relink) { stopRelink(); refocus(); } else close(); return; }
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
    // A sum with nothing to compare it to reads "= 499.48", with one sign.
    line.append(el("span", "hitung-status-dot", STATUS[res.status]?.icon ?? "?"), el("span", "", describeResult(res).replace(/^= /, "")));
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
      const note = el("p", "hitung-message");
      const back = btn("Urungkan", "hitung-link");
      back.addEventListener("click", undo);
      note.append("Cek dihapus. ", back);
      wrap.append(note);
    }
    results.forEach(({ check, res }) => {
      const item = el("div", `hitung-item is-${res.status}${focusId === check.id ? " is-focus" : ""}`);
      const head = el("div", "hitung-item-head");
      head.append(el("span", `hitung-status is-${res.status}`, STATUS[res.status]?.icon ?? "?"));
      const expr = el("span", "hitung-item-expr");
      expr.append(renderTokens(check.left));
      if (check.right.length) expr.append(el("span", "hitung-op", " = "), renderTokens(check.right));
      head.append(expr, el("span", "hitung-item-summary", res.broken ? `${summaryOf(check, res)} Klik Pilih ulang, atau hapus cek ini dengan ✕.` : summaryOf(check, res)), el("span", "hitung-spacer"));
      const actions = [];
      if (res.broken) {
        const again = btn("Pilih ulang", "button button-small", "Klik lagi kolom atau sel untuk label yang hilang");
        again.addEventListener("click", () => startRelink(check));
        actions.push(again);
      } else {
        // The whole line shows where the check is (v2.45.1; it was a button "Lihat").
        const look = () => { focusId = check.id; looking = true; update(); reveal(res); };
        head.classList.add("is-clickable");
        head.title = "Klik untuk melihat letaknya di tabel dan PDF";
        head.tabIndex = 0;
        head.addEventListener("click", (event) => { if (!event.target.closest?.("button")) look(); });
        head.addEventListener("keydown", (event) => {
          if (event.key !== "Enter" || event.target !== head) return;
          event.preventDefault();
          look();
        });
        const numbers = btn(open.has(check.id) ? "Tutup rincian" : "Rincian", "button button-small", "Angka yang dipakai per baris, dan baris mana yang ikut dihitung");
        numbers.setAttribute("aria-expanded", String(open.has(check.id)));
        numbers.addEventListener("click", () => {
          if (open.has(check.id)) open.delete(check.id);
          else open.add(check.id);
          focusId = check.id;
          looking = true;
          update();
        });
        actions.push(numbers);
      }
      const remove = btn("✕", "hitung-item-remove", "Hapus cek ini");
      remove.setAttribute("aria-label", "Hapus cek ini");
      remove.addEventListener("click", () => {
        state.checks.splice(state.checks.indexOf(check), 1);
        if (focusId === check.id) focusId = null;
        save();
        update();
        removed = true;
        renderBox();
      });
      head.append(...actions, remove);
      item.append(head);
      const problems = res.broken ? null : problemList(check, res);
      if (problems) item.append(problems);
      if (open.has(check.id) && !res.broken) item.append(details(check, res));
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
      const groupRow = pageGroups(note.used.map((entry) => entry.item?.page ?? null));
      note.used.forEach((entry, index) => {
        const heading = groupRow?.(index, 4);
        if (heading) tbody.append(heading);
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
        const reading = entry.skip ? "kosong, tidak ikut" : entry.err ? entry.err : `"${text}" dibaca ${formatNumber(entry.v)}${entry.item?.tidied ? " (dirapikan, cek PDF)" : ""}`;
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
      const anchors = anchorItems(check);
      const groupRow = pageGroups(res.rows.map((_, index) => anchors[index]?.page ?? null));
      res.rows.forEach((row, index) => {
        const heading = groupRow?.(index, headRow.children.length);
        if (heading) tbody.append(heading);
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
      ?? res.rows?.find((row) => row.location)?.location
      ?? res.notes?.flatMap((note) => note.used ?? []).find((entry) => entry.item?.location)?.item.location;
    if (target) adapter.locate(target);
  }

  // ---- marks on the tables and the PDF ------------------------------------------

  const DECOR_CLASSES = ["hitung-tint", "hitung-out", "hitung-not-number", "hitung-row-ok", "hitung-row-bad", "hitung-row-similar", "hitung-row-error", "hitung-row-skip", "is-hitung-building"];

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
        const paint = (item, name) => { if (item?.ref) adapter.cellsFor(item.ref).forEach((cell) => cell.classList.add(name)); };
        leftOut(focus.result).forEach((entry) => paint(entry.item, "hitung-out"));
        problemsOf(focus.result).forEach((entry) => paint(entry.item, "hitung-not-number"));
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
    if (entry.type !== "column" && entry.type !== "range") {
      return items.filter((item) => item?.location?.bbox).map((item, index) => ({ ...item.location, label: index === 0 ? entry.letter : "", color }));
    }
    // A column: one box per page around its cells. A range: one per block.
    const pages = new Map();
    items.forEach((item) => {
      const location = item?.location;
      if (!location?.bbox) return;
      const key = `${location.docKey ?? ""}:${location.pageNumber}:${entry.type === "range" ? item.part : ""}`;
      const box = pages.get(key);
      if (!box) pages.set(key, { ...location, bbox: [...location.bbox] });
      else {
        box.bbox = [Math.min(box.bbox[0], location.bbox[0]), Math.min(box.bbox[1], location.bbox[1]),
          Math.max(box.bbox[2], location.bbox[2]), Math.max(box.bbox[3], location.bbox[3])];
      }
    });
    const spread = labelPages(entry);
    const tag = spread.length > 1 ? `${entry.letter} · hal. ${pageRange(spread)}` : entry.letter;
    return [...pages.values()].map((location) => ({ ...location, label: tag, color }));
  }

  /** Per-row checks: rows coloured, plus the "Hitungan" and "Cek" columns of the mockup. */
  function decorateRows(focus) {
    const { check, result: res, draft: pending } = focus;
    // A column that was only just picked would be shown twice.
    if (res.mode !== "rows" || (pending && loneColumn(check))) return;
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
    noteStep();
    hideSumTip();
    renderBox();
    decorate();
  }

  function queueDecorate() {
    if (redecorateQueued) return;
    redecorateQueued = true;
    requestAnimationFrame(() => {
      redecorateQueued = false;
      if (active) decorate();
      placeSumTip();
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
    if (event.shiftKey && ref.kind === "cell" && lastPick?.ref && !Number.isInteger(ref.summary)) pickUntil(ref);
    else onPick(ref, { add: event.ctrlKey || event.metaKey });
    refocus();
  }

  function blockEvent(event) {
    if (!active) return;
    if (passThrough(event.target)) return;
    if (!adapter.refAt(event.target)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.type === "pointerdown") followRange(event);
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
    if (relink) { event.preventDefault(); stopRelink(); return; }
    if (group) { group = null; update(); return; }
    close();
  }

  /**
   * Ctrl+Z and Ctrl+Y belong to Hitung while it is on (v2.45): a table cannot
   * be edited then, so its own undo must not run unseen underneath.
   */
  function onHistoryKey(event) {
    if (!active || event.defaultPrevented || event.altKey || !(event.ctrlKey || event.metaKey)) return;
    const key = String(event.key || "").toLowerCase();
    if (key !== "z" && key !== "y") return;
    if (!host || host.closest("[hidden]") || document.querySelector("dialog[open]")) return;
    const typing = event.target?.closest?.("input, textarea, select, [contenteditable=true]");
    if (typing && typing.type !== "checkbox") return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (key === "y" || event.shiftKey) redo();
    else undo();
    refocus();
  }

  // ---- public ----------------------------------------------------------------------------

  function openIn(box) {
    if (host && host !== box) { host.hidden = true; host.replaceChildren(); }
    host = box;
    active = true;
    bindScopes();
    if (!observer && typeof MutationObserver === "function") observer = new MutationObserver(queueDecorate);
    document.addEventListener("keydown", onKey);
    document.addEventListener("keydown", onHistoryKey, true);
    document.addEventListener("scroll", placeSumTip, true);
    update();
    listeners.forEach((listener) => listener());
    refocus();
  }

  function close() {
    active = false;
    group = null;
    relink = null;
    document.removeEventListener("keydown", onKey);
    document.removeEventListener("keydown", onHistoryKey, true);
    document.removeEventListener("scroll", placeSumTip, true);
    hideSumTip();
    renderBox();
    decorate();
    observer?.disconnect();
    listeners.forEach((listener) => listener());
  }

  forgetSteps();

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
      draft = emptyDraft();
      group = null;
      lastPick = null;
      lastRange = null;
      autoSide = false;
      focusId = null;
      removed = false;
      looking = false;
      relink = null;
      fixes = [];
      typed.clear();
      showAll.clear();
      draftOpen = false;
      open.clear();
      forgetSteps();
      if (active) update();
      listeners.forEach((listener) => listener());
    },
    refresh() { if (active) update(); },
    count: () => state.checks.length,
    /** v2.42: formulas of the per-row checks ("A × B"), for the export menu. */
    rowCheckTitles: () => state.checks
      .filter((check) => { const res = result(check); return res.mode === "rows" && res.compare === "number"; })
      .map((check) => displayTokens(check.left)),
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
      // v2.42: rows of several pages say which page they are on, and each
      // row says which table cells it used, so the export can put the
      // formula next to those cells.
      const spread = checkPages(check).length > 1;
      const onPage = (text, item) => (spread && item?.page ? `${text} · hal. ${item.page}` : text);
      const cellsOf = (index) => {
        const cells = {};
        for (const letter of vectors) {
          const ref = resolve(letter).items[index]?.cellRef;
          if (ref?.source !== "table" || !Number.isInteger(ref.row) || !Number.isInteger(ref.column)) return null;
          // A block several columns wide has no single place in a table row.
          if (label(letter)?.refs.some((part) => part.kind === "range" && part.columnEnd !== part.column)) return null;
          cells[letter] = { table: ref.table, row: ref.row, column: ref.column };
        }
        return vectors.length ? cells : null;
      };
      const anchors = anchorItems(check);
      const rows = res.mode === "rows" ? res.rows.map((row, index) => ({
        label: onPage(row.rowLabel, anchors[index]),
        cells: cellsOf(index),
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
            label: onPage(note.used[i]?.item?.rowLabel ?? `Nilai ${i + 1}`, note.used[i]?.item),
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
        summary: summaryOf(check, res),
        labels: letters.map((letter) => ({ letter, name: label(letter) ? nameOf(label(letter)) : check.names?.[letter] ?? "", kind: kindMap[letter] ?? null })),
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
