/**
 * v2.41 🧮 Hitung: formulas over labelled values, without any DOM.
 *
 * A label (A–Z) stands for one value (a cell), or a list of values (a column,
 * or several cells picked together). A check is "left = right": the left side
 * is computed, the right side is usually what the document printed.
 *
 * Rules, the way an auditor expects them:
 * - Arithmetic (+ − × ÷, Σ, %) is for numbers only. A value that is not a
 *   number ("N/A", "Included") is reported, never counted as 0.
 * - A list next to a list is computed position by position (per row); a single
 *   value next to a list is used for every row; Σ adds a list up.
 * - Lists of different lengths are an error, not a silent mismatch.
 * - A difference of one unit in the last printed digit is rounding.
 * - "=" also compares text (✓ same, ≈ only case, spaces or punctuation
 *   differ, ✗ different) and dates (written differently, same day = ✓).
 */

import { parseDate, parseNumber } from "./snip-values.js";

export const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");
export const LABEL_COLORS = [
  "#1264f5", "#7a3fd1", "#0f8a7e", "#c26a00", "#c2185b", "#2f7d4f", "#5b6b00", "#0b6aa2", "#a8325e",
  "#6d4c41", "#00796b", "#8e24aa", "#d84315", "#3949ab", "#558b2f", "#ad1457", "#00838f", "#5d4037",
  "#283593", "#9e7c00", "#2e7d32", "#c62828", "#4527a0", "#00695c", "#ef6c00", "#37474f",
];

export const labelColor = (letter) => LABEL_COLORS[Math.max(0, LETTERS.indexOf(letter))] ?? LABEL_COLORS[0];

const OPERATORS = new Set(["+", "-", "*", "/", "(", ")", "%", "Σ"]);
const DISPLAY = { "*": "×", "/": "÷", "-": "−" };

/** "A × B + 11%" → ["A", "*", "B", "+", "11", "%"]. Lower-case letters are labels too. */
export function tokenize(text) {
  const tokens = [];
  const source = String(text ?? "");
  let index = 0;
  while (index < source.length) {
    const character = source[index];
    if (/\s/.test(character)) { index += 1; continue; }
    if (/[0-9]/.test(character) || ((character === "." || character === ",") && /[0-9]/.test(source[index + 1] ?? ""))) {
      let end = index;
      while (end < source.length && /[0-9.,]/.test(source[end])) end += 1;
      tokens.push(normalizeNumber(source.slice(index, end)));
      index = end;
      continue;
    }
    const mapped = { "×": "*", "÷": "/", ":": "/", "−": "-", "–": "-", "∑": "Σ" }[character] ?? character;
    if (OPERATORS.has(mapped)) { tokens.push(mapped); index += 1; continue; }
    if (/[A-Za-z]/.test(character)) {
      // "SUM(" is accepted as Σ(.
      if (/^sum\s*\(/i.test(source.slice(index))) { tokens.push("Σ"); index += 3; continue; }
      tokens.push(character.toUpperCase());
      index += 1;
      continue;
    }
    throw new Error(`Tanda "${character}" tidak dikenal.`);
  }
  return tokens;
}

/**
 * A typed constant, read like the numbers in documents: "1,5" and "1.5" are
 * one and a half, "1,000" and "1.000" one thousand.
 */
export function normalizeNumber(text) {
  const parsed = parseNumber(text);
  if (!parsed) throw new Error(`Angka "${text}" tidak terbaca.`);
  // "1.250,50" keeps its two decimals: they set the rounding allowance.
  return parsed.value.toFixed(Math.min(parsed.decimals, 10));
}

export const isLabel = (token) => /^[A-Z]$/.test(token);
export const isNumberToken = (token) => /^\d*\.?\d+$/.test(token) || /^\d+\.$/.test(token);

/** Tokens as people read them: "A × B", "Σ(C)", "D × 11%". */
export function displayTokens(tokens) {
  let text = "";
  (tokens ?? []).forEach((token, index) => {
    const previous = tokens[index - 1];
    const shown = DISPLAY[token] ?? token;
    if (index === 0) { text = shown; return; }
    const tight = token === ")" || token === "%" || previous === "(" || previous === "Σ" || token === "(" && previous === "Σ";
    text += tight ? shown : ` ${shown}`;
  });
  return text;
}

// ---- parsing -----------------------------------------------------------------

export function parse(tokens) {
  const list = Array.isArray(tokens) ? tokens : tokenize(tokens);
  let position = 0;
  const peek = () => list[position];
  const take = () => list[position++];
  const fail = (message) => { throw new Error(message); };

  function expression() {
    let node = term();
    while (peek() === "+" || peek() === "-") {
      const op = take();
      node = { type: "bin", op, left: node, right: term() };
    }
    return node;
  }
  function term() {
    let node = factor();
    while (peek() === "*" || peek() === "/") {
      const op = take();
      node = { type: "bin", op, left: node, right: factor() };
    }
    return node;
  }
  function factor() {
    if (peek() === "-") { take(); return { type: "neg", arg: factor() }; }
    if (peek() === "+") { take(); return factor(); }
    let node = primary();
    while (peek() === "%") { take(); node = { type: "pct", arg: node }; }
    return node;
  }
  function primary() {
    const token = take();
    if (token === undefined) return fail("Rumus belum selesai.");
    if (isNumberToken(token)) return { type: "num", value: Number(token), decimals: token.includes(".") ? token.split(".")[1].length : 0 };
    if (isLabel(token)) return { type: "label", letter: token };
    if (token === "Σ") {
      if (take() !== "(") return fail("Σ harus diikuti kurung buka, misalnya Σ(C).");
      const arg = expression();
      if (take() !== ")") return fail("Kurung Σ( belum ditutup.");
      return { type: "sum", arg };
    }
    if (token === "(") {
      const node = expression();
      if (take() !== ")") return fail("Kurung belum ditutup.");
      return node;
    }
    return fail(`"${DISPLAY[token] ?? token}" tidak bisa di sini.`);
  }

  if (!list.length) return null;
  const tree = expression();
  // Two values next to each other: a column clicked by mistake, or a sign that is missing.
  if (isLabel(list[position]) || isNumberToken(list[position]) || ["Σ", "("].includes(list[position])) {
    fail(`Belum ada tanda sebelum "${list[position]}". Klik + − × ÷ dulu, atau Ctrl+Z kalau salah klik.`);
  }
  if (position < list.length) fail(`"${DISPLAY[list[position]] ?? list[position]}" tidak bisa di sini.`);
  return tree;
}

/** Labels used by a tree, in order of first use. */
export function labelsIn(tree, out = []) {
  if (!tree) return out;
  if (tree.type === "label" && !out.includes(tree.letter)) out.push(tree.letter);
  ["arg", "left", "right"].forEach((key) => labelsIn(tree[key], out));
  return out;
}

const isBareLabel = (tree) => tree?.type === "label";

// ---- values ------------------------------------------------------------------

/** Marks OCR leaves behind a number: "5." or "1,250 ·". */
const STRAY_END = /[\s.,:;|_·•~`]+$/;
const STRAY_START = /^[\s:;|_·•~`]+/;

/**
 * v2.46: a number with a stray mark around it ("5." is 5). Only marks that
 * cannot change the value are dropped; a dot or comma in front stays, since
 * ",5" may be a half. Null when it is no number without them either.
 */
function tidyNumber(text) {
  const clean = text.replace(STRAY_START, "").replace(STRAY_END, "");
  return clean !== text && clean ? parseNumber(clean) : null;
}

/**
 * What a misread number probably was: "5.O" → "5.0", "25 KGS" → "25". Only
 * offered in the field where it is corrected, never used by itself.
 */
export function guessNumber(text) {
  const raw = String(text ?? "").trim();
  if (!/\d/.test(raw)) return "";
  const swapped = raw.replace(/[OoQD]/g, "0").replace(/[Il|!]/g, "1").replace(/[Ss]/g, "5").replace(/B/g, "8").replace(/\s+/g, "");
  const alone = raw.match(/^[^\d]*(\d[\d.,]*)[^\d]*$/)?.[1] ?? "";
  // Letters inside a number are misread digits; a word behind it is a unit.
  const order = /\d\s*[a-z]{2,}\.?$/i.test(raw) ? [alone] : [swapped, alone];
  return order.map((option) => option.replace(STRAY_END, "")).find((option) => option && parseNumber(option)) ?? "";
}

/**
 * One value as read from the document: { key, text, rowLabel, location,
 * kind } where kind is "number" | "date" | "text" | null (unknown: guess).
 * read() adds { number, decimals, empty, date }, and tidied when a stray
 * mark was left out to read the number (v2.46).
 */
export function readItem(item) {
  const text = String(item?.text ?? "").trim();
  const exact = text ? parseNumber(text) : null;
  const date = text ? parseDate(text) : null;
  const parsed = exact ?? (text && !date ? tidyNumber(text) : null);
  return {
    ...item,
    text,
    tidied: Boolean(parsed && !exact),
    empty: !text || Boolean(item?.skipped),
    number: parsed ? (parsed.percent ? parsed.value / 100 : parsed.value) : null,
    decimals: parsed ? parsed.decimals + (parsed.percent ? 2 : 0) : 0,
    date,
  };
}

/** The number of decimal places of a typed constant ("0.5" → 1). */
const constantDecimals = (value) => {
  const text = String(value);
  return text.includes(".") ? text.split(".")[1].length : 0;
};

function scalar(v, extra = {}) {
  return { kind: "scalar", v, ...extra };
}

/**
 * Evaluate a tree. ``resolve(letter)`` returns { kind: "scalar", item } or
 * { kind: "vector", items }, or null for a label that does not exist.
 * ``excluded`` holds "Σn#i" keys (element i of the n-th Σ is left out).
 * Elements: { v, err, skip, decimals }.
 */
export function evaluate(tree, resolve, { excluded = new Set(), sums = { count: 0 }, notes = [] } = {}) {
  if (!tree) return { kind: "scalar", v: null, err: "Rumus kosong." };
  switch (tree.type) {
    case "num":
      return scalar(tree.value, { decimals: tree.decimals ?? constantDecimals(tree.value) });
    case "label": {
      const value = resolve(tree.letter);
      if (!value) return scalar(null, { err: `Label ${tree.letter} belum ada.` });
      const element = (raw) => {
        const item = readItem(raw);
        if (item.empty) return { v: null, skip: "kosong", decimals: 0, item };
        if (item.number === null) return { v: null, err: `"${item.text}" bukan angka`, bad: item, decimals: 0, item };
        return { v: item.number, decimals: item.decimals, item };
      };
      if (value.kind === "vector") return { kind: "vector", items: value.items.map(element), letter: tree.letter };
      const one = element(value.item);
      return { kind: "scalar", ...one, letter: tree.letter };
    }
    case "neg":
    case "pct": {
      const inner = evaluate(tree.arg, resolve, { excluded, sums, notes });
      const apply = (v) => (v === null ? null : tree.type === "neg" ? -v : v / 100);
      const shift = tree.type === "pct" ? 2 : 0;
      if (inner.kind === "vector") {
        return { kind: "vector", items: inner.items.map((e) => ({ ...e, v: apply(e.v), decimals: e.decimals + shift })) };
      }
      return { ...inner, v: apply(inner.v), decimals: (inner.decimals ?? 0) + shift };
    }
    case "sum": {
      const number = sums.count;
      sums.count += 1;
      const inner = evaluate(tree.arg, resolve, { excluded, sums, notes });
      const elements = inner.kind === "vector" ? inner.items : [inner];
      let total = 0;
      let decimals = 0;
      const used = [];
      const problems = [];
      elements.forEach((element, index) => {
        const key = `Σ${number}#${index}`;
        const entry = { ...element, key, index, excluded: excluded.has(key) };
        used.push(entry);
        if (entry.excluded || element.skip) return;
        if (element.err || element.v === null) { problems.push({ index, err: element.err ?? "tidak bisa dihitung" }); return; }
        total += element.v;
        decimals = Math.max(decimals, element.decimals ?? 0);
      });
      notes.push({ type: "sum", number, used });
      if (problems.length) {
        const first = problems[0];
        const label = elements[first.index]?.item?.rowLabel ?? `nilai ${first.index + 1}`;
        return scalar(null, { err: `Σ belum bisa dihitung: ${label}, ${first.err}${problems.length > 1 ? ` (+${problems.length - 1} lagi)` : ""}.`, decimals });
      }
      return scalar(roundFloat(total), { decimals });
    }
    case "bin": {
      const left = evaluate(tree.left, resolve, { excluded, sums, notes });
      const right = evaluate(tree.right, resolve, { excluded, sums, notes });
      return combine(tree.op, left, right);
    }
    default:
      return scalar(null, { err: "Rumus tidak dikenal." });
  }
}

function roundFloat(value) {
  return Number.isFinite(value) ? Math.round(value * 1e9) / 1e9 : value;
}

function operate(op, a, b) {
  if (a.skip || b.skip) return { v: null, skip: a.skip || b.skip, decimals: 0, item: a.item ?? b.item };
  if (a.err) return { v: null, err: a.err, bad: a.bad, decimals: 0, item: a.item ?? b.item };
  if (b.err) return { v: null, err: b.err, bad: b.bad, decimals: 0, item: a.item ?? b.item };
  if (a.v === null || b.v === null) return { v: null, err: "tidak bisa dihitung", decimals: 0, item: a.item ?? b.item };
  const decimals = Math.max(a.decimals ?? 0, b.decimals ?? 0);
  const item = a.item ?? b.item;
  switch (op) {
    case "+": return { v: roundFloat(a.v + b.v), decimals, item };
    case "-": return { v: roundFloat(a.v - b.v), decimals, item };
    case "*": return { v: roundFloat(a.v * b.v), decimals, item };
    case "/":
      if (b.v === 0) return { v: null, err: "dibagi nol", decimals, item };
      return { v: roundFloat(a.v / b.v), decimals, item };
    default: return { v: null, err: "operator tidak dikenal", decimals, item };
  }
}

function combine(op, left, right) {
  if (left.kind === "scalar" && right.kind === "scalar") {
    const result = operate(op, left, right);
    return { kind: "scalar", ...result };
  }
  if (left.kind === "vector" && right.kind === "vector" && left.items.length !== right.items.length) {
    return scalar(null, { err: `Jumlah baris berbeda (${left.items.length} dan ${right.items.length}), jadi tidak bisa dihitung per baris.` });
  }
  const length = left.kind === "vector" ? left.items.length : right.items.length;
  const at = (side, index) => (side.kind === "vector" ? side.items[index] : side);
  const items = Array.from({ length }, (_, index) => operate(op, at(left, index), at(right, index)));
  return { kind: "vector", items };
}

// ---- comparing ------------------------------------------------------------------

/** Text that differs only in case, spaces or punctuation is "mirip". */
export function compareText(a, b) {
  const left = String(a ?? "").trim();
  const right = String(b ?? "").trim();
  if (left === right) return "ok";
  const simple = (value) => value.normalize("NFKC").toLocaleLowerCase("id").replace(/[^\p{L}\p{N}]+/gu, "");
  return simple(left) && simple(left) === simple(right) ? "similar" : "bad";
}

/** The part where two texts differ, for showing them side by side. */
export function textDifference(a, b) {
  const left = String(a ?? "");
  const right = String(b ?? "");
  let start = 0;
  while (start < left.length && start < right.length && left[start] === right[start]) start += 1;
  let end = 0;
  while (end < left.length - start && end < right.length - start && left[left.length - 1 - end] === right[right.length - 1 - end]) end += 1;
  const split = (value) => ({ before: value.slice(0, start), diff: value.slice(start, value.length - end), after: value.slice(value.length - end) });
  return { left: split(left), right: split(right) };
}

const UNIT = (decimals) => 10 ** -Math.max(0, Math.min(6, decimals ?? 0));

/**
 * Check ``left = right``. ``kinds`` gives the declared kind of a label
 * ("text" / "date" / "number") when it has one (Text snip columns).
 * Returns { status, mode, rows: [...], value?, error? } where status is
 * "ok" | "bad" | "similar" | "error" | "calc" and each row is
 * { index, status, left, right, diff, rowLabel, err, excluded }.
 */
export function runCheck({ left: leftTokens, right: rightTokens = [], excluded = [] }, resolve, { kinds = {} } = {}) {
  const excludedSet = new Set(excluded);
  let leftTree;
  let rightTree;
  try {
    leftTree = parse(leftTokens);
    rightTree = rightTokens?.length ? parse(rightTokens) : null;
  } catch (error) {
    return { status: "error", error: error.message, rows: [], notes: [] };
  }
  if (!leftTree) return { status: "error", error: "Rumus masih kosong.", rows: [], notes: [] };

  const missing = [...labelsIn(leftTree), ...labelsIn(rightTree)].filter((letter) => !resolve(letter));
  if (missing.length) return { status: "error", error: `Label ${[...new Set(missing)].join(", ")} sudah dihapus.`, rows: [], notes: [] };

  // Text and dates: only "label = label" (or a single label against a typed number).
  const textual = rightTree && isBareLabel(leftTree) && isBareLabel(rightTree);
  if (textual) {
    const declared = [kinds[leftTree.letter], kinds[rightTree.letter]];
    return compareLabels(leftTree.letter, rightTree.letter, resolve, excludedSet, declared);
  }

  const notes = [];
  const sums = { count: 0 };
  const left = evaluate(leftTree, resolve, { excluded: excludedSet, sums, notes });
  const right = rightTree ? evaluate(rightTree, resolve, { excluded: excludedSet, sums, notes }) : null;
  if (left.kind === "scalar" && left.err && !left.item) return { status: "error", error: left.err, rows: [], notes };
  if (right && right.kind === "scalar" && right.err && !right.item) return { status: "error", error: right.err, rows: [], notes };

  const vector = left.kind === "vector" || right?.kind === "vector";
  if (left.kind === "vector" && right?.kind === "vector" && left.items.length !== right.items.length) {
    return { status: "error", error: `Jumlah baris berbeda (${left.items.length} dan ${right.items.length}), jadi tidak bisa dicocokkan per baris.`, rows: [], notes };
  }
  const length = vector ? (left.kind === "vector" ? left.items.length : right.items.length) : 1;
  const at = (side, index) => (side?.kind === "vector" ? side.items[index] : side);
  const rows = [];
  for (let index = 0; index < length; index += 1) {
    const a = at(left, index);
    const b = right ? at(right, index) : null;
    const rowLabel = a?.item?.rowLabel ?? b?.item?.rowLabel ?? (vector ? `Baris ${index + 1}` : "");
    const location = b?.item?.location ?? a?.item?.location ?? null;
    const key = `row#${index}`;
    const row = { index, key, rowLabel, location, left: a?.v ?? null, right: b?.v ?? null, excluded: vector && excludedSet.has(key) };
    if (row.excluded) row.status = "skip";
    else if (a?.skip || b?.skip) { row.status = "skip"; row.err = "ada sel kosong"; }
    else if (a?.err || (b && b.err)) { row.status = "error"; row.err = a?.err || b.err; row.bad = a?.err ? a.bad : b.bad; }
    else if (!b) row.status = "calc";
    else {
      const tolerance = UNIT(b.decimals ?? 0);
      row.diff = roundFloat(b.v - a.v);
      row.tolerance = tolerance;
      row.status = Math.abs(row.diff) <= tolerance + 1e-9 ? "ok" : "bad";
    }
    rows.push(row);
  }
  return finish({ mode: vector ? "rows" : "total", rows, notes, compare: right ? "number" : "calc" });
}

function compareLabels(leftLetter, rightLetter, resolve, excludedSet, declared) {
  const leftValue = resolve(leftLetter);
  const rightValue = resolve(rightLetter);
  const leftItems = leftValue.kind === "vector" ? leftValue.items : [leftValue.item];
  const rightItems = rightValue.kind === "vector" ? rightValue.items : [rightValue.item];
  const vector = leftValue.kind === "vector" || rightValue.kind === "vector";
  if (leftValue.kind === "vector" && rightValue.kind === "vector" && leftItems.length !== rightItems.length) {
    return { status: "error", error: `Jumlah baris berbeda (${leftItems.length} dan ${rightItems.length}), jadi tidak bisa dicocokkan per baris.`, rows: [], notes: [] };
  }
  const length = Math.max(leftItems.length, rightItems.length);
  const pick = (items, index) => readItem(items.length === 1 ? items[0] : items[index]);
  const forced = declared[0] && declared[0] === declared[1] ? declared[0] : null;
  const kindsSeen = new Set();
  const rows = [];
  for (let index = 0; index < length; index += 1) {
    const a = pick(leftItems, index);
    const b = pick(rightItems, index);
    const key = `row#${index}`;
    const row = {
      index, key, rowLabel: a.rowLabel ?? b.rowLabel ?? `Baris ${index + 1}`, location: b.location ?? a.location ?? null,
      left: a.text, right: b.text, excluded: vector && excludedSet.has(key),
    };
    if (row.excluded) { row.status = "skip"; rows.push(row); continue; }
    if (a.empty || b.empty) { row.status = "skip"; row.err = "ada sel kosong"; rows.push(row); continue; }
    const kind = forced ?? (a.number !== null && b.number !== null ? "number" : a.date && b.date ? "date" : "text");
    kindsSeen.add(kind);
    row.kind = kind;
    if (kind === "number") {
      if (a.number === null || b.number === null) {
        row.status = "error";
        row.err = `"${a.number === null ? a.text : b.text}" bukan angka`;
        row.bad = a.number === null ? a : b;
      } else {
        row.left = a.number;
        row.right = b.number;
        row.diff = roundFloat(b.number - a.number);
        row.tolerance = UNIT(b.decimals);
        row.status = Math.abs(row.diff) <= row.tolerance + 1e-9 ? "ok" : "bad";
      }
    } else if (kind === "date") {
      if (!a.date || !b.date) {
        row.status = "error";
        row.err = `"${!a.date ? a.text : b.text}" tidak terbaca sebagai tanggal`;
      } else {
        row.leftDate = a.date;
        row.rightDate = b.date;
        row.status = a.date === b.date ? "ok" : "bad";
      }
    } else {
      row.status = compareText(a.text, b.text);
      if (row.status !== "ok") row.difference = textDifference(a.text, b.text);
    }
    rows.push(row);
  }
  const compare = kindsSeen.size === 1 ? [...kindsSeen][0] : kindsSeen.size ? "mixed" : forced ?? "text";
  return finish({ mode: vector ? "rows" : "total", rows, notes: [], compare });
}

function finish(result) {
  const counted = result.rows.filter((row) => row.status !== "skip");
  const count = (status) => counted.filter((row) => row.status === status).length;
  const summary = {
    total: counted.length,
    ok: count("ok"),
    bad: count("bad"),
    similar: count("similar"),
    error: count("error"),
    calc: count("calc"),
    skipped: result.rows.length - counted.length,
  };
  let status = "ok";
  if (summary.bad) status = "bad";
  else if (summary.error) status = "error";
  else if (summary.similar) status = "similar";
  else if (summary.calc) status = "calc";
  else if (!summary.total) status = "error";
  return { ...result, status, summary, error: !summary.total && !result.rows.length ? "Tidak ada nilai untuk dicek." : !summary.total ? "Semua baris kosong atau tidak ikut." : null };
}

// ---- formatting ------------------------------------------------------------------

export function formatNumber(value, decimals = null) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const digits = decimals === null ? Math.min(6, (String(value).split(".")[1] ?? "").length) : Math.max(0, Math.min(6, decimals));
  return value.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: Math.max(digits, 0) });
}

/** "3 dari 4 cocok · 1 selisih" and the like. */
export function describeResult(result) {
  if (result.status === "error" && result.error) return result.error;
  const s = result.summary ?? {};
  if (result.mode === "rows") {
    if (result.compare === "calc") return `per baris · ${s.calc} baris dihitung${s.error ? ` · ${s.error} tidak bisa dihitung` : ""}`;
    const parts = [`per baris · ${s.ok} dari ${s.total} cocok`];
    if (s.similar) parts.push(`${s.similar} mirip`);
    if (s.bad) {
      const firstBad = result.rows.find((row) => row.status === "bad");
      const detail = typeof firstBad?.diff === "number" ? ` (${firstBad.rowLabel.split(" · ")[0].toLowerCase()} selisih ${formatNumber(Math.abs(firstBad.diff))})` : "";
      parts.push(`${s.bad} beda${detail}`);
    }
    if (s.error) parts.push(`${s.error} tidak bisa dicek`);
    if (s.skipped) parts.push(`${s.skipped} dilewati`);
    return parts.join(" · ");
  }
  const row = result.rows[0];
  if (!row) return result.error ?? "";
  if (row.status === "error") return row.err;
  if (row.status === "skip") return row.err ?? "dilewati";
  if (row.status === "calc") return `= ${formatNumber(row.left)}`;
  if (row.kind === "date") return `${row.left} ${row.status === "ok" ? "=" : "≠"} ${row.right}`;
  if (row.kind === "text") return `"${row.left}" ${row.status === "ok" ? "=" : row.status === "similar" ? "≈" : "≠"} "${row.right}"`;
  const sign = row.status === "ok" ? "=" : "≠";
  const diff = row.status === "bad" ? ` · selisih ${formatNumber(Math.abs(row.diff))}` : row.diff ? ` · beda ${formatNumber(Math.abs(row.diff))} (pembulatan)` : "";
  return `${formatNumber(row.left)} ${sign} ${formatNumber(row.right)}${diff}`;
}

/** "1–3" for 1, 2, 3; "1, 3" when a page is missing in between. */
export function pageRange(pages) {
  const sorted = [...new Set(pages.map(Number).filter(Number.isFinite))].sort((a, b) => a - b);
  if (!sorted.length) return "";
  const contiguous = sorted.every((page, index) => index === 0 || page === sorted[index - 1] + 1);
  return sorted.length === 1 ? String(sorted[0]) : contiguous ? `${sorted[0]}–${sorted[sorted.length - 1]}` : sorted.join(", ");
}
