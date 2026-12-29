/**
 * v2.43 "Atur garis": the lines of a table as something the user can move.
 *
 * readLines() looks at a table and the words of its page and gives
 *   source  what never changes while the lines are edited: every text of the
 *           table cut into tokens, each with its place on the page;
 *   state   the lines: the box, column lines (xs), row lines (ys), the line
 *           under the header (limit) and which header segments are switched off.
 * arrange(source, state) puts every token in the cell its place falls in and
 * gives the new rows and header. The first state gives back the table as it is.
 *
 * Tokens come from the table, not from the page: what the user typed and what
 * OCR checks corrected moves along with a line. A text without a word on the
 * page (typed by hand) sits in the middle of its cell. Words of the page that
 * the table does not have are only taken when a line gives them a place: a row
 * or column that was missed, or an area that was made larger.
 *
 * Every function returns a new state, so the caller can keep old ones for undo.
 * No DOM in here. All positions are page points with a top-left origin.
 */

import { readItem } from "./hitung-formula.js";
import { columnCountOf, shownRows } from "./table-edit.js";

const MIN_GAP = 1.5;
const LOW_OCR_CONFIDENCE = 0.75;

const textOf = (value) => String(value ?? "");
const filled = (value) => textOf(value).trim() !== "";
const range = (count) => Array.from({ length: Math.max(0, count) }, (_, index) => index);
const middle = (from, to) => (from + to) / 2;

function validBox(value) {
  if (!Array.isArray(value) || value.length < 4) return null;
  const box = value.slice(0, 4).map(Number);
  return box.every(Number.isFinite) && box[2] > box[0] && box[3] > box[1] ? box : null;
}

function union(boxes) {
  const valid = boxes.filter(Boolean);
  if (!valid.length) return null;
  return [
    Math.min(...valid.map((box) => box[0])), Math.min(...valid.map((box) => box[1])),
    Math.max(...valid.map((box) => box[2])), Math.max(...valid.map((box) => box[3])),
  ];
}

const normal = (text) => textOf(text).toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, "") || textOf(text).trim();

function readWords(words) {
  return (Array.isArray(words) ? words : []).map((word) => {
    const values = Array.isArray(word) ? word : [word?.text, word?.x0, word?.y0, word?.x1, word?.y1, word?.confidence];
    const box = validBox(values.slice(1, 5));
    const text = textOf(values[0]).trim();
    if (!box || !text) return null;
    const score = values[5] === null || values[5] === undefined ? null : Number(values[5]);
    return {
      text, norm: normal(text), box, x: middle(box[0], box[2]), y: middle(box[1], box[3]),
      confidence: Number.isFinite(score) ? score : null, owner: null, hidden: false, group: null,
    };
  }).filter(Boolean);
}

/** The words a table brings along itself, for pages whose words are gone. */
export function wordsOfTable(table) {
  const evidence = Array.isArray(table?.cell_word_evidence) ? table.cell_word_evidence
    : Array.isArray(table?.cell_ocr_data) ? table.cell_ocr_data : [];
  return evidence.flat().flatMap((cell) => (Array.isArray(cell?.words) ? cell.words : []))
    .filter((word) => validBox(word?.source_bbox))
    .map((word) => [word.text, ...word.source_bbox.slice(0, 4), word.confidence ?? null]);
}

/**
 * Where a line goes between what ends before it and what starts after it.
 * Other words in the gap stay whole; when both sides overlap, as little as
 * possible ends up on the wrong side. ``hug`` keeps the line close to the first
 * side (the line under the header: what follows belongs to the data).
 */
function splitPoint(ends, starts, blocks = [], hug = false) {
  const from = Math.max(...ends);
  const to = Math.min(...starts);
  if (to >= from) {
    const between = blocks.filter(([low, high]) => high > from && low < to).sort((a, b) => a[0] - b[0]);
    if (!between.length) return middle(from, to);
    if (hug) return middle(from, Math.max(from, between[0][0]));
    let best = { size: -1, at: middle(from, to) };
    let cursor = from;
    [...between, [to, to]].forEach(([low, high]) => {
      if (low - cursor > best.size) best = { size: low - cursor, at: middle(cursor, low) };
      cursor = Math.max(cursor, high);
    });
    return best.at;
  }
  const cost = (at) => ends.reduce((sum, end) => sum + Math.max(0, end - at), 0)
    + starts.reduce((sum, start) => sum + Math.max(0, at - start), 0);
  const spots = [...new Set([...ends, ...starts].filter((at) => at >= to && at <= from))].sort((a, b) => a - b);
  const lowest = Math.min(...spots.map(cost));
  const good = spots.filter((at) => cost(at) <= lowest + 1e-6);
  return middle(good[0], good.at(-1));
}

/** Lines in rising order, never on top of each other. */
function spread(values, low, high) {
  const sorted = [...values];
  for (let index = 0; index < sorted.length; index += 1) {
    const least = (index ? sorted[index - 1] : low) + MIN_GAP;
    if (sorted[index] < least) sorted[index] = least;
  }
  for (let index = sorted.length - 1; index >= 0; index -= 1) {
    const most = (index < sorted.length - 1 ? sorted[index + 1] : high) - MIN_GAP;
    if (sorted[index] > most) sorted[index] = most;
  }
  return sorted;
}

const bandOf = (lines, at) => {
  let index = 0;
  while (index < lines.length && at >= lines[index].at) index += 1;
  return index;
};

const rising = (values) => values.every((value, index) => !index || value >= values[index - 1] - 0.5);

function similar(a, b) {
  if (a === b) return true;
  if (!a || !b || Math.abs(a.length - b.length) > 2) return false;
  const allowed = Math.max(1, Math.floor(Math.max(a.length, b.length) * 0.34));
  let row = range(b.length + 1);
  for (let i = 1; i <= a.length; i += 1) {
    const next = [i];
    for (let j = 1; j <= b.length; j += 1) {
      next[j] = Math.min(next[j - 1] + 1, row[j] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    row = next;
  }
  return row[b.length] <= allowed && Math.min(a.length, b.length) > 1;
}

// ---- reading a table -----------------------------------------------------------

/** Header cells with their spans, and their box when the source gave one. */
function headerCells(table, width) {
  const given = (Array.isArray(table.header_cells) ? table.header_cells : []).filter((cell) => cell && typeof cell === "object");
  if (given.length) {
    return given.map((cell) => ({
      row: Number(cell.row) || 0,
      column: Number(cell.column) || 0,
      rowspan: Math.max(1, Number(cell.rowspan) || 1),
      colspan: Math.max(1, Number(cell.colspan) || 1),
      text: textOf(cell.text),
      box: validBox(cell.source_bbox),
    })).filter((cell) => cell.column < width);
  }
  const rows = (Array.isArray(table.header_rows) ? table.header_rows : []).filter((row) => Array.isArray(row) && row.some(filled));
  const lines = rows.length ? rows : [Array.isArray(table.headers) ? table.headers : []];
  return lines.flatMap((row, index) => range(width).map((column) => ({
    row: index, column, rowspan: 1, colspan: 1, text: textOf(row[column]), box: null,
  })));
}

/**
 * Boxes for header cells the source gave none for, from the words above the
 * first row: label by label, from left to right, so that "Unit" and "Unit
 * price" each get their own word.
 */
function findHeaderBoxes(cells, words, bottom, area) {
  const wanted = cells.filter((cell) => filled(cell.text));
  let near = words.filter((word) => (area ? word.x >= area[0] - 2 && word.x <= area[2] + 2 && word.y >= area[1] - 2 && word.y <= area[3] + 2
    : word.y < bottom + 1 && word.y > bottom - 90));
  if (!area) {
    // Titles above the table use the same words; the labels stand lowest.
    const lowest = wanted.flatMap((cell) => cell.text.split(/\s+/).filter(Boolean))
      .map((token) => Math.max(...near.filter((word) => word.norm === normal(token)).map((word) => word.y))).filter(Number.isFinite).sort((a, b) => a - b);
    const line = lowest[Math.floor(lowest.length / 2)];
    near = near.filter((word) => Math.abs(word.y - line) < 25);
  }
  const used = new Set();
  let found = 0;
  [...new Set(wanted.map((cell) => cell.row))].forEach((row) => {
    let right = -Infinity;
    wanted.filter((cell) => cell.row === row).sort((a, b) => a.column - b.column).forEach((cell) => {
      const own = [];
      cell.text.split(/\s+/).filter(Boolean).forEach((token) => {
        const same = near.filter((word) => !used.has(word) && word.norm === normal(token) && word.x > right);
        const before = own.at(-1);
        const word = same.sort((a, b) => (before
          ? Math.hypot(a.x - before.x, 2 * (a.y - before.y)) - Math.hypot(b.x - before.x, 2 * (b.y - before.y)) : a.x - b.x))[0];
        if (word) { used.add(word); own.push(word); }
      });
      cell.box = union(own.map((word) => word.box));
      if (!cell.box) return;
      right = Math.max(right, cell.box[2] - 1);
      found += 1;
    });
  });
  if (!wanted.length || found / wanted.length < 0.6) {
    cells.forEach((cell) => { cell.box = null; });
    return false;
  }
  return true;
}

/** "Invoice No | 123 | Date | …" and lone totals have no header to look for. */
function firstRowLooksLikeHeader(table, rows) {
  if (["document_info", "summary"].includes(textOf(table.table_role)) || rows.length < 2) return false;
  const first = rows[0].filter(filled);
  if (first.length < 2 || first.length < rows[0].length * 0.6) return false;
  if (first.some((value) => readItem({ text: value }).number !== null || /\d{3,}/.test(value))) return false;
  return rows.slice(1).some((row) => row.some((value) => filled(value) && readItem({ text: value }).number !== null));
}

/**
 * The lines of a table, or null when it has no place on the page (or one that
 * cannot be drawn as straight lines, such as rows that are not below each other).
 */
export function readLines(table, pageWords = []) {
  const width = columnCountOf(table);
  const rows = shownRows(table).map((row) => range(width).map((column) => textOf(row[column])));
  if (!rows.length) return null;
  const evidence = Array.isArray(table.cell_word_evidence) ? table.cell_word_evidence : [];
  const words = readWords(pageWords.length ? pageWords : wordsOfTable(table));
  const cellBox = (row, column) => validBox(table.cell_source_bboxes?.[row]?.[column])
    ?? union((evidence[row]?.[column]?.words ?? []).map((word) => validBox(word?.source_bbox)));
  const boxes = rows.map((_row, row) => range(width).map((column) => cellBox(row, column)));
  const rowBox = (row) => validBox(table.row_source_bboxes?.[row]);
  // Some tables only know where their rows are (totals under a table): their
  // cells are found by their words.
  if (!boxes.some((row) => row.some(Boolean))) {
    const used = new Set();
    rows.forEach((row, r) => {
      const area = rowBox(r);
      if (!area) return;
      const near = words.filter((word) => word.x >= area[0] - 2 && word.x <= area[2] + 2 && word.y >= area[1] - 2 && word.y <= area[3] + 2)
        .sort((a, b) => a.x - b.x);
      row.forEach((text, column) => {
        const own = text.split(/\s+/).filter(Boolean).map((token) => {
          const word = near.find((item) => !used.has(item) && item.norm === normal(token));
          if (word) used.add(word);
          return word?.box ?? null;
        });
        boxes[r][column] = union(own);
      });
    });
  }
  const placedRows = range(rows.length).filter((row) => boxes[row].some(Boolean) || rowBox(row));
  if (!placedRows.length) return null;
  const median = (values) => { const sorted = [...values].sort((a, b) => a - b); return sorted[Math.floor(sorted.length / 2)]; };
  const rowSpans = (row) => {
    const own = boxes[row].filter(Boolean).map((box) => [box[1], box[3]]);
    return own.length ? own : [[rowBox(row)[1], rowBox(row)[3]]];
  };
  const firstTop = Math.min(...rowSpans(placedRows[0]).map((span) => span[0]));
  const labels = headerCells(table, width);
  const hasLabels = labels.some((cell) => filled(cell.text));
  let labelled = hasLabels && (labels.some((cell) => cell.box) || findHeaderBoxes(labels, words, firstTop, validBox(table.header_source_bbox)));
  // Header boxes that do not stand above the rows cannot be drawn as lines.
  if (labelled && median(labels.filter((cell) => cell.box).map((cell) => middle(cell.box[1], cell.box[3]))) >= firstTop + 2) labelled = false;
  const bounds = Array.isArray(table.column_source_bounds) ? table.column_source_bounds
    : Array.isArray(table.column_bounds) ? table.column_bounds : [];
  const columnBoxes = range(width).map((column) => {
    const own = boxes.map((row) => row[column]).filter(Boolean);
    if (own.length) return own.map((box) => [box[0], box[2]]);
    const label = labels.filter((cell) => labelled && cell.box && cell.column === column && cell.colspan === 1);
    if (label.length) return label.map((cell) => [cell.box[0], cell.box[2]]);
    const bound = bounds[column];
    return Array.isArray(bound) && Number(bound[1]) > Number(bound[0]) ? [[Number(bound[0]), Number(bound[1])]] : [];
  });
  const placedColumns = range(width).filter((column) => columnBoxes[column].length);
  if (!placedColumns.length) return null;
  if (!rising(placedRows.map((row) => median(rowSpans(row).map((span) => span[0]))))) return null;
  if (!rising(placedColumns.map((column) => median(columnBoxes[column].map((span) => middle(...span)))))) return null;

  const headerCount = labelled ? Math.max(...labels.map((cell) => cell.row + cell.rowspan)) : 0;

  // Grid boxes share their edges; the outline then lies on them.
  let touching = 0;
  let pairs = 0;
  boxes.forEach((row) => row.forEach((box, column) => {
    if (!box || !row[column + 1]) return;
    pairs += 1;
    if (Math.abs(row[column + 1][0] - box[2]) < 1) touching += 1;
  }));
  const grid = pairs > 0 && touching / pairs >= 0.6;
  const outer = union([
    ...boxes.flat(), ...placedRows.map(rowBox), ...(labelled ? labels.map((cell) => cell.box) : []),
  ].map((box) => box ?? null)) ?? [columnBoxes[placedColumns[0]][0][0], firstTop, columnBoxes[placedColumns.at(-1)][0][1], firstTop + 10];
  // Which words the table already has, as far as its boxes tell.
  const cells = [];
  placedRows.forEach((row, r) => placedColumns.forEach((column, c) => {
    cells.push({
      header: false, row, column, r: headerCount + r, c, rowspan: 1, colspan: 1, text: rows[row][column], box: boxes[row][column],
      flagged: Boolean(table.cell_review_flags?.[row]?.[column]), typed: Boolean(table.manual_cell_marks?.[row]?.[column]),
    });
  }));
  if (labelled) {
    labels.forEach((cell) => {
      const covered = placedColumns.map((column, c) => (column >= cell.column && column < cell.column + cell.colspan ? c : -1)).filter((c) => c >= 0);
      if (!covered.length) return;
      cells.push({
        header: true, row: cell.row, column: cell.column, r: cell.row, c: covered[0], rowspan: cell.rowspan, colspan: covered.length,
        text: cell.text, box: cell.box, flagged: Boolean(table.header_review_flags?.[cell.column]),
        typed: Boolean(table.manual_header_marks?.[cell.row]?.[cell.column]),
      });
    });
  }
  cells.forEach((cell, index) => {
    cell.index = index;
    cell.tokens = [];
    textOf(cell.text).split(/\r?\n/).map((line) => line.split(/\s+/).filter(Boolean)).filter((line) => line.length)
      .forEach((line, at) => line.forEach((text, position) => cell.tokens.push({
        text, norm: normal(text), cell: index, order: cell.tokens.length, separator: position ? " " : at ? "\n" : "", word: null,
      })));
  });
  const inside = (word, area, margin = 1.5) => area && word.x >= area[0] - margin && word.x <= area[2] + margin
    && word.y >= area[1] - margin && word.y <= area[3] + margin;
  const claim = (areaOf, matches) => cells.forEach((cell) => {
    const open = cell.tokens.filter((token) => !token.word);
    const area = open.length ? areaOf(cell) : null;
    if (!area) return;
    const near = words.filter((word) => word.owner === null && inside(word, area)).sort((a, b) => a.y - b.y || a.x - b.x);
    open.forEach((token) => {
      const same = near.filter((word) => word.owner === null && matches(word.norm, token.norm));
      // In reading order: "1 1" are two words, and the first is the first.
      const line = Math.min(...same.map((word) => word.box[3]));
      const word = same.filter((item) => item.y <= line).sort((a, b) => a.x - b.x)[0];
      if (word) { word.owner = cell.index; token.word = word; }
    });
  });
  const exact = (a, b) => a === b;
  claim((cell) => cell.box, exact);
  // The upper line of a label may stand just above the box of its cell.
  claim((cell) => (cell.header && cell.box ? [cell.box[0] - 20, cell.box[1] - 14, cell.box[2] + 20, cell.box[3]] : null), exact);
  // The outline holds every word the table has, also where its boxes are tight.
  const pad = grid ? 0 : 3;
  const whole = union([outer, ...words.filter((word) => word.owner !== null).map((word) => word.box)]);
  const box = grid ? outer.map((value, side) => (Math.abs(value - whole[side]) > 2 ? whole[side] : value))
    : [whole[0] - pad, whole[1] - pad, whole[2] + pad, whole[3] + pad];

  // The lines of the table as it is.
  const free = () => words.filter((word) => word.owner === null && inside(word, box));
  const columnFree = free().filter((word) => word.y >= firstTop).map((word) => [word.box[0], word.box[2]]);
  const rowFree = free().map((word) => [word.box[1], word.box[3]]);
  const columnAt = placedColumns.slice(0, -1).map((column, index) => splitPoint(
    columnBoxes[column].map((span) => span[1]), columnBoxes[placedColumns[index + 1]].map((span) => span[0]), columnFree,
  ));
  const headerAt = range(Math.max(0, headerCount - 1)).map((row) => {
    const ends = labels.filter((cell) => cell.box && cell.row + cell.rowspan === row + 1).map((cell) => cell.box[3]);
    const starts = labels.filter((cell) => cell.box && cell.row === row + 1).map((cell) => cell.box[1]);
    if (ends.length && starts.length) return splitPoint(ends, starts);
    return ends.length ? Math.max(...ends) : starts.length ? Math.min(...starts) : box[1];
  });
  const limitAt = labelled ? [splitPoint(
    labels.filter((cell) => cell.box && cell.row + cell.rowspan === headerCount).map((cell) => cell.box[3]).concat(
      labels.some((cell) => cell.box && cell.row + cell.rowspan === headerCount) ? [] : [box[1]],
    ),
    rowSpans(placedRows[0]).map((span) => span[0]), rowFree, true,
  )] : [];
  const rowAt = placedRows.slice(0, -1).map((row, index) => {
    const next = placedRows[index + 1];
    const ends = rowSpans(row).map((span) => span[1]);
    const starts = rowSpans(next).map((span) => span[0]);
    if (Math.max(...ends) > Math.min(...starts)) {
      // A cell over several rows says nothing about the line between two of
      // them; cells of the same column on both sides do.
      const shared = range(width).filter((column) => boxes[row][column] && boxes[next][column]);
      if (shared.length) {
        return splitPoint(shared.map((column) => boxes[row][column][3]), shared.map((column) => boxes[next][column][1]), rowFree);
      }
    }
    return splitPoint(ends, starts, rowFree);
  });
  let seq = 0;
  const line = (at) => ({ id: `g${seq += 1}`, at });
  const xs = spread(columnAt, box[0], box[2]).map(line);
  const ys = spread([...headerAt, ...limitAt, ...rowAt], box[1], box[3]).map(line);

  // Every token gets its place, inside the cell it is in now.
  const xEdges = [box[0], ...xs.map((item) => item.at), box[2]];
  const yEdges = [box[1], ...ys.map((item) => item.at), box[3]];
  cells.forEach((cell) => {
    cell.rect = [xEdges[cell.c], yEdges[cell.r], xEdges[Math.min(xEdges.length - 1, cell.c + cell.colspan)], yEdges[Math.min(yEdges.length - 1, cell.r + cell.rowspan)]];
  });
  claim((cell) => cell.rect, exact);
  // A label over two columns is stored with one of them; its word may stand
  // over the other.
  claim((cell) => (cell.header ? [box[0], cell.rect[1], box[2], cell.rect[3]] : null), exact);
  claim((cell) => cell.box ?? cell.rect, similar);
  // Words that were replaced one for one ("O.64" by "0.64") are still where
  // the new ones belong.
  cells.forEach((cell) => {
    const open = cell.tokens.filter((token) => !token.word);
    const near = open.length ? words.filter((word) => word.owner === null && inside(word, cell.rect, 0)) : [];
    if (near.length !== open.length) return;
    near.sort((a, b) => (Math.abs(a.y - b.y) < (a.box[3] - a.box[1]) * 0.5 ? a.x - b.x : a.y - b.y));
    open.forEach((token, index) => { near[index].owner = cell.index; token.word = near[index]; });
  });
  words.forEach((word) => {
    if (word.owner !== null || !inside(word, box, 0)) return;
    // The text of this cell was replaced, by the user or by a check of the OCR.
    const cell = cells.find((item) => inside(word, item.rect, 0));
    if (cell && (cell.typed || cell.tokens.some((token) => !token.word))) word.hidden = true;
  });
  // One label over two columns is often read as "Harga Satuan" and "Harga
  // Total": the second "Harga" is the same word. It goes where the first is.
  const known = cells.filter((cell) => cell.header).flatMap((cell) => cell.tokens.filter((token) => token.word));
  cells.filter((cell) => cell.header).forEach((cell) => cell.tokens.forEach((token) => {
    if (!token.word) token.shadow = known.find((item) => item.cell !== cell.index && item.norm === token.norm) ?? null;
  }));
  const tokens = cells.flatMap((cell) => {
    const [left, top, right, bottom] = cell.rect;
    const inset = Math.min(0.5, (right - left) / 4, (bottom - top) / 4);
    cell.tokens.forEach((token, index) => {
      // Without a word of its own a token stays with the one before or after it.
      const word = token.word ?? token.shadow?.word ?? cell.tokens.slice(0, index).reverse().find((item) => item.word)?.word
        ?? cell.tokens.slice(index + 1).find((item) => item.word)?.word ?? null;
      token.known = Boolean(token.word);
      token.seenX = word ? word.x : middle(left, right);
      token.seenY = word ? word.y : middle(top, bottom);
      token.height = word ? word.box[3] - word.box[1] : 8;
      token.span = token.word ? [token.word.box[0], token.word.box[2]] : null;
      token.x = Math.min(right - inset, Math.max(left + inset, token.seenX));
      token.y = Math.min(bottom - inset, Math.max(top + inset, token.seenY));
    });
    return cell.tokens;
  });
  const groups = [];
  const group = (kind, index, area) => {
    const own = words.filter((word) => word.owner === null && !word.hidden && inside(word, area, 0.5));
    if (!own.length) return;
    own.forEach((word) => { word.group = groups.length; });
    groups.push({ kind, index });
  };
  (Array.isArray(table.context_rows) ? table.context_rows : []).forEach((item, index) => group("context", index, validBox(item?.source_bbox)));
  (Array.isArray(table.financial_summary_items) ? table.financial_summary_items : [])
    .forEach((item, index) => group("summary", index, validBox(item?.source_bbox)));

  // What the header looks like now: the segments inside a label are off.
  const toggles = [];
  if (headerCount) {
    const owner = Array.from({ length: headerCount }, () => Array(placedColumns.length).fill(null));
    cells.filter((cell) => cell.header).forEach((cell) => range(cell.rowspan).forEach((r) => range(cell.colspan).forEach((c) => {
      if (owner[cell.r + r]) owner[cell.r + r][cell.c + c] = cell.index;
    })));
    const same = (a, b) => a !== null && a === b;
    range(headerCount).forEach((r) => xs.forEach((item, c) => toggles.push({
      line: item.id, along: middle(yEdges[r], yEdges[r + 1]), off: same(owner[r][c], owner[r][c + 1]), by: "table",
    })));
    range(headerCount - 1).forEach((r) => placedColumns.forEach((_column, c) => toggles.push({
      line: ys[r].id, along: middle(xEdges[c], xEdges[c + 1]), off: same(owner[r][c], owner[r + 1][c]), by: "table",
    })));
  }
  const proposed = !hasLabels && firstRowLooksLikeHeader(table, placedRows.map((row) => rows[row])) && ys.length > 0;
  const source = {
    rows, width, placedRows, placedColumns, headerCount, cells, tokens, words, groups, grid,
    carried: hasLabels && !labelled, labels, start: { box, xs, ys }, proposed, printed: null,
  };
  const state = {
    box, xs, ys, toggles, limit: headerCount ? ys[headerCount - 1].id : proposed ? ys[0].id : null, seq,
  };
  return { source, state };
}

// ---- the header ------------------------------------------------------------------

/** Which header segments are off: chosen by the user, given by the table, or guessed. */
function headerSegments(source, state, xEdges, yEdges, count, bandTokens) {
  const { xs, ys } = state;
  const columns = xEdges.length - 1;
  const chosen = (lineId, from, to) => {
    let found = null;
    state.toggles.forEach((item) => {
      if (item.line !== lineId || item.along < from || item.along >= to) return;
      // A label the table had on its own may get a second row below it now, so
      // only its joins count then.
      if (item.by === "table" && !item.off && count !== source.headerCount) return;
      found = item.off;
    });
    return found;
  };
  const at = range(count).map((r) => range(columns).map((c) => bandTokens(r, c)));
  const has = (r, c) => at[r][c].length > 0;
  // The same words read for both sides of a line.
  const copies = (one, other) => one.length > 0 && one.length === other.length && [...one, ...other].some((token) => token.shadow)
    && one.every((token) => other.some((item) => (item.shadow ?? item) === (token.shadow ?? token)));
  // One phrase on both sides of a line: a word on it, or only a space's width between.
  const crosses = (r, x) => {
    const row = at[r].flat().filter((token) => token.span);
    if (row.some((token) => token.span[0] < x - 1 && token.span[1] > x + 1)) return true;
    const left = row.filter((token) => token.span[1] <= x + 1);
    const right = row.filter((token) => token.span[0] >= x - 1);
    return left.some((a) => right.some((b) => Math.abs(a.seenY - b.seenY) < a.height * 0.5 && b.span[0] - a.span[1] < a.height * 0.5));
  };
  const printed = source.printed;
  const ruleV = (r, c) => {
    const x = xs[c].at;
    const spans = at[r].flat().map((token) => token.span).filter(Boolean);
    if (!printed || spans.some((span) => span[0] < x - 1 && span[1] > x + 1)) return false;
    return printed("v", x, yEdges[r], yEdges[r + 1], {
      low: Math.max(-Infinity, ...spans.filter((span) => span[1] <= x + 1).map((span) => span[1] + 0.5)),
      high: Math.min(Infinity, ...spans.filter((span) => span[0] >= x - 1).map((span) => span[0] - 0.5)),
    });
  };
  const ruleH = (r, c) => Boolean(printed?.("h", ys[r].at, xEdges[c], xEdges[c + 1]));
  const vertical = range(count).map(() => Array(columns - 1).fill(false));
  const horizontal = range(Math.max(0, count - 1)).map(() => Array(columns).fill(false));

  range(count).forEach((r) => {
    const guess = Array(columns - 1).fill(false);
    const open = xs.map((item) => chosen(item.id, yEdges[r], yEdges[r + 1]));
    if (open.some((value) => value === null)) {
      const drawn = xs.map((_item, c) => ruleV(r, c));
      // Lines are printed in the lowest header row: a gap in them higher up is meant.
      const ruled = drawn.some(Boolean) || (count > 1 && xs.some((_item, c) => ruleV(count - 1, c)));
      xs.forEach((item, c) => {
        if (drawn[c]) return;
        if (copies(at[r][c], at[r][c + 1]) || crosses(r, item.at)) guess[c] = true;
        else if (ruled && r < count - 1 && (!has(r, c) || !has(r, c + 1))) guess[c] = true;
      });
      if (!ruled && r < count - 1) {
        // Without lines: a label centred over several labels below it.
        const below = range(columns).map((c) => has(r + 1, c));
        range(columns).filter((c) => has(r, c) && below[c]).forEach((c) => {
          const spans = at[r][c].map((token) => token.span).filter(Boolean);
          if (!spans.length) return;
          const centre = middle(Math.min(...spans.map((span) => span[0])), Math.max(...spans.map((span) => span[1])));
          let best = { from: c, to: c, miss: Math.abs(middle(xEdges[c], xEdges[c + 1]) - centre) };
          for (let from = c; from >= 0 && below[from] && (from === c || !has(r, from)); from -= 1) {
            for (let to = c; to < columns && below[to] && (to === c || !has(r, to)); to += 1) {
              const texts = at[r + 1].slice(from, to + 1).flat().map((token) => token.span).filter(Boolean);
              const middleBelow = texts.length ? middle(Math.min(...texts.map((span) => span[0])), Math.max(...texts.map((span) => span[1]))) : centre;
              const miss = Math.min(Math.abs(middle(xEdges[from], xEdges[to + 1]) - centre), Math.abs(middleBelow - centre));
              if (miss < best.miss - 1) best = { from, to, miss };
            }
          }
          for (let index = best.from; index < best.to; index += 1) guess[index] = true;
        });
      }
    }
    open.forEach((value, c) => { vertical[r][c] = value === null ? guess[c] : value; });
  });

  range(Math.max(0, count - 1)).forEach((r) => {
    const open = range(columns).map((c) => chosen(ys[r].id, xEdges[c], xEdges[c + 1]));
    if (open.every((value) => value !== null)) {
      open.forEach((value, c) => { horizontal[r][c] = value; });
      return;
    }
    const drawn = range(columns).map((c) => ruleH(r, c));
    const ruled = drawn.some(Boolean);
    // A label over several columns is one cell; what stands below it stays apart.
    const grouped = range(columns).map((c) => (c > 0 && vertical[r][c - 1]) || (c < columns - 1 && vertical[r][c]));
    open.forEach((value, c) => {
      const alone = !grouped[c] && !((c > 0 && vertical[r + 1][c - 1]) || (c < columns - 1 && vertical[r + 1][c]));
      const guess = alone && !drawn[c] && (ruled || !has(r, c) || !has(r + 1, c));
      horizontal[r][c] = value === null ? guess : value;
    });
  });
  return { vertical, horizontal };
}

/** Joined header cells are rectangles: grow each group until it is one. */
function headerBlocks(count, columns, vertical, horizontal) {
  const blocks = range(count).flatMap((r) => range(columns).map((c) => ({ r0: r, r1: r, c0: c, c1: c })));
  const touches = (a, b) => a.r0 <= b.r1 && b.r0 <= a.r1 && a.c0 <= b.c1 && b.c0 <= a.c1;
  const find = (r, c) => blocks.findIndex((block) => r >= block.r0 && r <= block.r1 && c >= block.c0 && c <= block.c1);
  const join = (a, b) => {
    if (a === b) return;
    let area = {
      r0: Math.min(blocks[a].r0, blocks[b].r0), r1: Math.max(blocks[a].r1, blocks[b].r1),
      c0: Math.min(blocks[a].c0, blocks[b].c0), c1: Math.max(blocks[a].c1, blocks[b].c1),
    };
    for (let grown = true; grown;) {
      grown = false;
      blocks.forEach((block) => {
        if (!touches(block, area)) return;
        const next = {
          r0: Math.min(area.r0, block.r0), r1: Math.max(area.r1, block.r1), c0: Math.min(area.c0, block.c0), c1: Math.max(area.c1, block.c1),
        };
        if (Object.keys(next).some((key) => next[key] !== area[key])) { area = next; grown = true; }
      });
    }
    const rest = blocks.filter((block) => !touches(block, area));
    blocks.splice(0, blocks.length, ...rest, area);
  };
  vertical.forEach((row, r) => row.forEach((off, c) => { if (off) join(find(r, c), find(r, c + 1)); }));
  horizontal.forEach((row, r) => row.forEach((off, c) => { if (off) join(find(r, c), find(r + 1, c)); }));
  return blocks.sort((a, b) => a.r0 - b.r0 || a.c0 - b.c0);
}

// ---- putting the texts in their cells ------------------------------------------------

/**
 * One text from tokens. Whole cells keep their text and are joined in order;
 * parts of cells are read from the page: by line, from left to right.
 */
function textFrom(tokens, cells, between = "\n") {
  if (!tokens.length) return "";
  const counts = new Map();
  tokens.forEach((token) => { if (token.cell !== null) counts.set(token.cell, (counts.get(token.cell) ?? 0) + 1); });
  const whole = tokens.every((token) => token.cell !== null && counts.get(token.cell) === cells[token.cell].tokens.length);
  if (whole) {
    const parts = [...counts.keys()].map((index) => cells[index]).sort((a, b) => a.r - b.r || a.c - b.c);
    return parts.reduce((text, cell, index) => {
      const own = textOf(cell.text).trim();
      return index ? `${text}${parts[index - 1].r === cell.r ? " " : between}${own}` : own;
    }, "");
  }
  const here = new Set(tokens);
  const sorted = tokens.filter((token) => !here.has(token.shadow)).sort((a, b) => a.seenY - b.seenY || a.seenX - b.seenX);
  const lines = [];
  sorted.forEach((token) => {
    const line = lines.at(-1);
    if (line && Math.abs(token.seenY - line.y) <= Math.max(1.5, Math.min(token.height, line.height) * 0.5)) {
      line.tokens.push(token);
      line.y += (token.seenY - line.y) / line.tokens.length;
    } else lines.push({ y: token.seenY, height: token.height, tokens: [token] });
  });
  let last = null;
  let text = "";
  lines.forEach((line) => {
    line.tokens.sort((a, b) => (a.cell !== null && a.cell === b.cell ? a.order - b.order : a.seenX - b.seenX || a.order - b.order));
    line.tokens.forEach((token, index) => {
      const follows = last && last.cell !== null && last.cell === token.cell && token.order === last.order + 1;
      text += last === null ? token.text : `${follows ? token.separator || " " : index ? " " : between}${token.text}`;
      last = token;
    });
  });
  return text;
}

/** The table that the lines give. See applyArrangement() for how it is stored. */
export function arrange(source, state) {
  const { box } = state;
  const xs = state.xs.filter((item) => item.at > box[0] && item.at < box[2]);
  const ys = state.ys.filter((item) => item.at > box[1] && item.at < box[3]);
  const shown = { ...state, xs, ys };
  const xEdges = [box[0], ...xs.map((item) => item.at), box[2]];
  const yEdges = [box[1], ...ys.map((item) => item.at), box[3]];
  const headerCount = ys.findIndex((item) => item.id === state.limit) + 1;
  const columns = xEdges.length - 1;
  const bands = yEdges.length - 1;
  const inBox = (x, y) => x >= box[0] && x <= box[2] && y >= box[1] && y <= box[3];
  const at = Array.from({ length: bands }, () => Array.from({ length: columns }, () => []));
  const left = [];
  source.tokens.forEach((token) => {
    if (!inBox(token.x, token.y)) { left.push(token); return; }
    at[bandOf(ys, token.y)][bandOf(xs, token.x)].push(token);
  });

  // Where each old band went: to the new one with most of its texts.
  const homeOf = (oldLines, newLines, tokenAt, oldIndex, edges, low, high) => range(oldLines.length + 1).map((old) => {
    const own = source.tokens.filter((token) => oldIndex(token) === old && inBox(token.x, token.y));
    const votes = new Map();
    own.forEach((token) => { const band = bandOf(newLines, tokenAt(token)); votes.set(band, (votes.get(band) ?? 0) + 1); });
    if (votes.size) return [...votes].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0][0];
    const from = old ? oldLines[old - 1].at : edges[0];
    const to = old < oldLines.length ? oldLines[old].at : edges[1];
    const centre = middle(from, to);
    return centre > low && centre < high ? bandOf(newLines, centre) : null;
  });
  const start = source.start;
  const homeRow = homeOf(start.ys, ys, (token) => token.y, (token) => bandOf(start.ys, token.y), [start.box[1], start.box[3]], box[1], box[3]);
  // Labels over several columns say nothing about where one column went.
  const single = (token) => (source.cells[token.cell].colspan > 1 ? -1 : bandOf(start.xs, token.x));
  const homeColumn = homeOf(start.xs, xs, (token) => token.x, single, [start.box[0], start.box[2]], box[0], box[2]);

  // Words the table did not have, where a line gave them a place of their own.
  const emptyBand = at.map((row) => row.every((cell) => !cell.length));
  const emptyColumn = range(columns).map((c) => at.every((row) => !row[c].length));
  const taken = new Set();
  const usedGroups = new Set();
  const place = (word) => {
    taken.add(word);
    at[bandOf(ys, word.y)][bandOf(xs, word.x)].push({
      text: word.text, cell: null, order: 0, separator: " ", known: true, seenX: word.x, seenY: word.y, x: word.x, y: word.y,
      height: word.box[3] - word.box[1], span: [word.box[0], word.box[2]], doubtful: word.confidence !== null && word.confidence < LOW_OCR_CONFIDENCE,
    });
  };
  const spare = source.words.filter((word) => word.owner === null && !word.hidden && inBox(word.x, word.y));
  const inStart = (word) => word.x >= start.box[0] && word.x <= start.box[2] && word.y >= start.box[1] && word.y <= start.box[3];
  spare.forEach((word) => {
    const row = bandOf(ys, word.y);
    const column = bandOf(xs, word.x);
    const moved = !inStart(word) || emptyBand[row] || emptyColumn[column]
      || homeRow[bandOf(start.ys, word.y)] !== row || homeColumn[bandOf(start.xs, word.x)] !== column;
    if (!moved) return;
    if (word.group !== null) usedGroups.add(word.group);
    place(word);
  });
  // A line that is shown apart from the rows moves as a whole, never in parts.
  spare.filter((word) => word.group !== null && usedGroups.has(word.group) && !taken.has(word)).forEach(place);

  // Rows and columns the user added have no place on the page: they stay
  // behind the row or column they followed.
  const sequence = (count, placed, extras, home) => {
    const order = [];
    const after = (index) => { const before = placed.filter((item) => item < index); return before.length ? home(placed.indexOf(before.at(-1))) : null; };
    const waiting = extras.map((index) => ({ index, after: after(index) }));
    const push = (value) => waiting.filter((item) => item.after === value).forEach((item) => order.push({ extra: item.index }));
    push(null);
    range(count).forEach((index) => { order.push({ band: index }); push(index); });
    return order;
  };
  const extraRows = range(source.rows.length).filter((row) => !source.placedRows.includes(row));
  const extraColumns = range(source.width).filter((column) => !source.placedColumns.includes(column));
  const dataBands = bands - headerCount;
  const homeData = (index) => { const band = homeRow[source.headerCount + index]; return band === null || band < headerCount ? null : band - headerCount; };
  const rowOrder = sequence(dataBands, source.placedRows, extraRows, homeData);
  const columnOrder = sequence(columns, source.placedColumns, extraColumns, (index) => homeColumn[index]);

  const oldRowsIn = range(dataBands).map((band) => source.placedRows.filter((_row, index) => homeData(index) === band));
  const oldColumnsIn = range(columns).map((band) => source.placedColumns.filter((_column, index) => homeColumn[index] === band));
  const mostly = (tokens, key) => {
    const votes = new Map();
    tokens.forEach((token) => { const cell = token.cell === null ? null : source.cells[token.cell]; if (cell && !cell.header) votes.set(cell[key], (votes.get(cell[key]) ?? 0) + 1); });
    return votes.size ? [...votes].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0][0] : null;
  };
  const rowSources = rowOrder.map((item) => (item.extra !== undefined ? item.extra
    : oldRowsIn[item.band][0] ?? mostly(at[headerCount + item.band].flat(), "row")));
  const columnSources = columnOrder.map((item) => (item.extra !== undefined ? item.extra
    : oldColumnsIn[item.band][0] ?? mostly(at.slice(headerCount).flatMap((row) => row[item.band]), "column")));

  const joinTexts = (texts, by) => texts.map((text) => textOf(text).trim()).filter(Boolean).join(by);
  // A column without a place on the page follows the rows: its texts of rows
  // that are header now are in the header, and a label that is data now is not.
  const labelsOf = (column) => source.labels.filter((cell) => column >= cell.column && column < cell.column + cell.colspan && filled(cell.text));
  const inHeader = (band) => { const home = homeRow[band]; return home !== null && home < headerCount; };
  const extraLabels = (column, header) => (source.carried ? [] : labelsOf(column).filter((cell) => cell.column === column && inHeader(cell.row) === header));
  const extraLabel = (column) => joinTexts([
    ...extraLabels(column, true).map((cell) => cell.text),
    ...source.placedRows.filter((_row, index) => inHeader(source.headerCount + index)).map((row) => source.rows[row][column]),
  ], " ");
  const numbers = [];
  const rows = rowOrder.map((row, r) => columnOrder.map((column, c) => {
    let text = "";
    let flagged = false;
    let rect = null;
    if (row.band !== undefined && column.band !== undefined) {
      const band = headerCount + row.band;
      const tokens = at[band][column.band];
      text = textFrom(tokens, source.cells);
      flagged = tokens.some((token) => token.doubtful || (token.cell !== null && source.cells[token.cell].flagged));
      rect = [xEdges[column.band], yEdges[band], xEdges[column.band + 1], yEdges[band + 1]];
      const parts = new Map();
      tokens.forEach((token, index) => { const key = token.cell ?? `w${index}`; parts.set(key, [...(parts.get(key) ?? []), token.text]); });
      if ([...parts.values()].filter((part) => readItem({ text: part.join(" ") }).number !== null).length > 1) numbers.push({ row: r, column: c, text });
    } else {
      const fromRows = row.extra !== undefined ? [row.extra] : oldRowsIn[row.band];
      const fromColumns = column.extra !== undefined ? [column.extra] : oldColumnsIn[column.band];
      const label = column.extra !== undefined && row.band !== undefined
        ? extraLabels(column.extra, false).filter((cell) => (homeRow[cell.row] ?? headerCount) === headerCount + row.band).map((cell) => cell.text) : [];
      text = joinTexts([...label, ...fromRows.map((old) => joinTexts(fromColumns.map((item) => source.rows[old][item]), " "))], "\n");
    }
    const before = rowSources[r] === null || columnSources[c] === null ? "" : source.rows[rowSources[r]][columnSources[c]];
    return { text, box: rect, flagged, changed: text !== before };
  }));

  const bandTokens = (r, c) => at[r][c];
  const { vertical, horizontal } = headerSegments(source, shown, xEdges, yEdges, headerCount, bandTokens);
  const blocks = headerCount ? headerBlocks(headerCount, columns, vertical, horizontal) : [];
  const segments = [
    ...vertical.flatMap((row, r) => row.map((off, c) => ({
      kind: "v", line: xs[c].id, at: xs[c].at, from: yEdges[r], to: yEdges[r + 1], off: blocks.some((item) => r >= item.r0 && r <= item.r1 && c >= item.c0 && c + 1 <= item.c1),
    }))),
    ...horizontal.flatMap((row, r) => row.map((off, c) => ({
      kind: "h", line: ys[r].id, at: ys[r].at, from: xEdges[c], to: xEdges[c + 1], off: blocks.some((item) => c >= item.c0 && c <= item.c1 && r >= item.r0 && r + 1 <= item.r1),
    }))),
  ];

  // Header cells in the final columns. Labels without a place on the page stay
  // with their columns, above what the lines give.
  const finalColumn = range(columns).map((band) => columnOrder.findIndex((item) => item.band === band));
  const lift = source.carried && headerCount ? 1 : 0;
  const carriedLabel = (c) => {
    // A column cut off from another one starts without a label.
    const own = columnOrder[c].band !== undefined ? oldColumnsIn[columnOrder[c].band] : [columnOrder[c].extra];
    const label = (index) => [...new Set(labelsOf(index).map((cell) => cell.text.trim()))].join(" / ");
    return joinTexts(own.map(label), " ");
  };
  const header = blocks.map((block) => {
    const tokens = range(block.r1 - block.r0 + 1).flatMap((r) => range(block.c1 - block.c0 + 1).flatMap((c) => at[block.r0 + r][block.c0 + c]));
    return {
      row: block.r0 + lift, column: finalColumn[block.c0], rowspan: block.r1 - block.r0 + 1,
      colspan: finalColumn[block.c1] - finalColumn[block.c0] + 1, text: textFrom(tokens, source.cells, " "),
      source_bbox: [xEdges[block.c0], yEdges[block.r0], xEdges[block.c1 + 1], yEdges[block.r1 + 1]],
    };
  });
  if (headerCount) {
    columnOrder.forEach((item, c) => {
      if (item.extra === undefined) return;
      const open = range(headerCount).map((r) => r + lift)
        .filter((r) => !header.some((cell) => c >= cell.column && c < cell.column + cell.colspan && r >= cell.row && r < cell.row + cell.rowspan));
      const label = extraLabel(item.extra);
      if (!open.length) {
        const over = header.find((cell) => c >= cell.column && c < cell.column + cell.colspan && cell.row + cell.rowspan === headerCount + lift);
        over.text = joinTexts([over.text, label], " ");
        return;
      }
      // Under a label that covers it, the lowest free part names the column.
      const runs = [];
      open.forEach((r) => { if (runs.length && runs.at(-1).at(-1) === r - 1) runs.at(-1).push(r); else runs.push([r]); });
      runs.forEach((run, index) => header.push({
        row: run[0], column: c, rowspan: run.length, colspan: 1, text: index === runs.length - 1 ? label : "", source_bbox: null,
      }));
    });
  }
  if (source.carried) {
    columnOrder.forEach((_item, c) => header.push({ row: 0, column: c, rowspan: 1, colspan: 1, text: carriedLabel(c), source_bbox: null }));
  }
  const oldHeader = source.labels.filter((cell) => filled(cell.text))
    .map((cell) => `${cell.row}:${cell.column}:${cell.rowspan}:${cell.colspan}:${cell.text.trim()}`).sort().join("|");
  const newHeader = header.filter((cell) => filled(cell.text))
    .map((cell) => `${cell.row}:${cell.column}:${cell.rowspan}:${cell.colspan}:${cell.text.trim()}`).sort().join("|");

  const lineMoved = (list, first) => list.length !== first.length || list.some((item, index) => item.id !== first[index].id || Math.abs(item.at - first[index].at) > 0.05);
  const headerChanged = oldHeader !== newHeader;
  return {
    rows, rowSources, columnSources,
    // Old rows that are part of another one now.
    joinedRows: rowOrder.flatMap((item, r) => (item.band === undefined ? [] : oldRowsIn[item.band].filter((old) => old !== rowSources[r]).map((old) => ({ from: old, to: rowSources[r] })))),
    rowBoxes: rowOrder.map((item) => (item.band === undefined ? null : [box[0], yEdges[headerCount + item.band], box[2], yEdges[headerCount + item.band + 1]])),
    columnBounds: columnOrder.map((item) => (item.band === undefined ? null : [xEdges[item.band], xEdges[item.band + 1]])),
    header: header.sort((a, b) => a.row - b.row || a.column - b.column),
    headerRows: headerCount + (source.carried ? 1 : 0),
    headerBox: headerCount ? [box[0], box[1], box[2], yEdges[headerCount]] : null,
    headerChanged,
    keepBoxes: source.grid && !lineMoved(xs, start.xs) && !lineMoved(ys, start.ys),
    box: [...box],
    used: [...usedGroups].map((index) => source.groups[index]),
    segments, numbers,
    left: [...new Set(left.map((token) => token.cell))].map((index) => source.cells[index].text.replace(/\s+/g, " ").trim()),
    changed: headerChanged || rows.length !== source.rows.length || columnSources.length !== source.width || rows.some((row) => row.some((cell) => cell.changed)),
    lines: { xs, ys, limit: state.limit, headerCount },
  };
}

// ---- changing the lines ----------------------------------------------------------------

const round = (value) => Math.round(value * 100) / 100;
const listOf = (kind) => (kind === "column" ? "xs" : "ys");

/** Which list a line is in: "column", "row" or null. */
export function kindOfLine(state, id) {
  if (state.xs.some((item) => item.id === id)) return "column";
  return state.ys.some((item) => item.id === id) ? "row" : null;
}

/** Move a line, at most up to its neighbours. */
export function moveLine(state, id, at) {
  const kind = kindOfLine(state, id);
  if (!kind) return state;
  const key = listOf(kind);
  const index = state[key].findIndex((item) => item.id === id);
  const [low, high] = kind === "column" ? [state.box[0], state.box[2]] : [state.box[1], state.box[3]];
  const least = (index ? state[key][index - 1].at : low) + MIN_GAP;
  const most = (index < state[key].length - 1 ? state[key][index + 1].at : high) - MIN_GAP;
  if (most < least) return state;
  const next = round(Math.min(most, Math.max(least, at)));
  return { ...state, [key]: state[key].map((item) => (item.id === id ? { ...item, at: next } : item)) };
}

/** Add a line; null when another one is already there. */
export function addLine(state, kind, at) {
  const key = listOf(kind);
  const [low, high] = kind === "column" ? [state.box[0], state.box[2]] : [state.box[1], state.box[3]];
  if (at <= low + MIN_GAP || at >= high - MIN_GAP || state[key].some((item) => Math.abs(item.at - at) < MIN_GAP)) return null;
  const line = { id: `g${state.seq + 1}`, at: round(at) };
  return { state: { ...state, seq: state.seq + 1, [key]: [...state[key], line].sort((a, b) => a.at - b.at) }, id: line.id };
}

/** Remove a line. The line under the header can only be moved. */
export function removeLine(state, id) {
  const kind = kindOfLine(state, id);
  if (!kind || id === state.limit) return state;
  const key = listOf(kind);
  return { ...state, [key]: state[key].filter((item) => item.id !== id), toggles: state.toggles.filter((item) => item.line !== id) };
}

/** Switch one segment of a line in the header off, or on again. */
export function toggleSegment(state, segment) {
  const kind = kindOfLine(state, segment.line);
  if (!kind) return state;
  const rest = state.toggles.filter((item) => item.line !== segment.line || item.along < segment.from || item.along >= segment.to);
  return { ...state, toggles: [...rest, { line: segment.line, along: middle(segment.from, segment.to), off: !segment.off, by: "user" }] };
}

/**
 * Drag the line under the header, from the state the drag started in. Where it
 * leaves texts behind, the old place keeps an ordinary line, so a second header
 * row is one drag; at the top edge there is no header any more.
 */
export function moveLimit(source, from, at) {
  const [, top, , bottom] = from.box;
  const old = from.ys.find((item) => item.id === from.limit) ?? null;
  const oldAt = old ? old.at : top;
  const target = Math.min(bottom - MIN_GAP, Math.max(top, at));
  if (target <= top + MIN_GAP * 2) return { ...from, limit: null };
  // Close to a line: that line becomes the limit.
  const others = from.ys.filter((item) => item.id !== from.limit);
  const near = [...others].sort((a, b) => Math.abs(a.at - target) - Math.abs(b.at - target))[0];
  const texts = source.tokens.map((token) => token.y).concat(source.words.filter((word) => word.owner === null && !word.hidden).map((word) => word.y));
  const between = (a, b) => texts.some((y) => y > Math.min(a, b) && y < Math.max(a, b) && y > top && y < bottom);
  if (near && (Math.abs(near.at - target) < 3 || !between(near.at, target))) {
    if (!old || !between(old.at, near.at)) return { ...from, limit: near.id, ys: old && !between(old.at, near.at) ? others : from.ys };
    return { ...from, limit: near.id };
  }
  if (old && !between(oldAt, target)) return { ...from, ys: from.ys.map((item) => (item.id === old.id ? { ...item, at: round(target) } : item)).sort((a, b) => a.at - b.at) };
  const line = { id: `g${from.seq + 1}`, at: round(target) };
  return { ...from, seq: from.seq + 1, limit: line.id, ys: [...from.ys, line].sort((a, b) => a.at - b.at) };
}

/**
 * A place for a new line close to where the user points: beside a word instead
 * of through it, when there is room within ``reach``, and with words on both
 * sides, so that no empty row or column comes out of it.
 */
export function clearPlace(source, state, kind, at, reach = 6) {
  const [x0, y0, x1, y1] = state.box;
  const [low, high] = kind === "column" ? [0, 2] : [1, 3];
  const boxes = source.words.filter((word) => !word.hidden && word.x > x0 && word.x < x1 && word.y > y0 && word.y < y1).map(({ box }) => {
    // Boxes of lines of text that stand close together overlap a little.
    const rim = kind === "row" ? (box[3] - box[1]) * 0.18 : 0;
    return [box[0], box[1] + rim, box[2], box[3] - rim];
  });
  const crossed = (value) => boxes.filter((box) => box[low] < value - 0.2 && box[high] > value + 0.2).length;
  const spots = [at, ...boxes.flatMap((box) => [box[low] - 0.6, box[high] + 0.6]).filter((value) => Math.abs(value - at) <= reach)];
  const lines = [kind === "column" ? x0 : y0, ...state[listOf(kind)].map((item) => item.at), kind === "column" ? x1 : y1];
  const before = Math.max(...lines.filter((value) => value <= at));
  const after = Math.min(...lines.filter((value) => value > at));
  const centres = boxes.map((box) => middle(box[low], box[high]));
  const useful = (value) => value > before && value < after && centres.some((centre) => centre > before && centre < value)
    && centres.some((centre) => centre > value && centre < after);
  const best = spots.map((value) => ({ value, idle: Number(!useful(value)), crossed: crossed(value), away: Math.abs(value - at) }))
    .sort((a, b) => a.idle - b.idle || a.crossed - b.crossed || a.away - b.away)[0];
  return best.value;
}

/** Row lines between lines of text, for a part of the page that was added. */
function linesBetweenTexts(words, low, high) {
  const spans = words.map((word) => [word.box[1], word.box[3], word.y]).sort((a, b) => a[2] - b[2]);
  const lines = [];
  let current = null;
  spans.forEach(([top, bottom, y]) => {
    if (current && y - current.y < (current.bottom - current.top) * 0.6) {
      current.bottom = Math.max(current.bottom, bottom);
      return;
    }
    if (current) lines.push(middle(current.bottom, Math.max(top, current.bottom)));
    current = { top, bottom, y };
  });
  return lines.filter((at) => at > low + MIN_GAP && at < high - MIN_GAP);
}

/**
 * A new size for the area. Texts that come into it get lines of their own: a
 * row for each line of text below, one header row above, one column beside.
 */
export function resizeBox(source, state, next) {
  const [x0, y0, x1, y1] = [Math.min(next[0], next[2]), Math.min(next[1], next[3]), Math.max(next[0], next[2]), Math.max(next[1], next[3])];
  const box = [round(x0), round(y0), round(Math.max(x1, x0 + 10)), round(Math.max(y1, y0 + 6))];
  const old = state.box;
  let result = { ...state, box };
  const spare = source.words.filter((word) => word.owner === null && !word.hidden
    && word.x > box[0] && word.x < box[2] && word.y > box[1] && word.y < box[3]);
  const add = (kind, at) => { const added = addLine(result, kind, at); if (added) result = added.state; return added?.id ?? null; };
  const has = (test) => source.tokens.some(test);
  const above = spare.filter((word) => word.y < old[1]);
  if (above.length && has((token) => token.y > old[1])) {
    const id = add("row", Math.max(old[1], Math.max(...above.map((word) => word.box[3]))));
    // "The top row is the header": what is added above a table without one.
    if (id && !state.limit && !source.carried) result = { ...result, limit: id };
  }
  const below = spare.filter((word) => word.y > old[3]);
  if (below.length) {
    add("row", old[3]);
    linesBetweenTexts(below, old[3], box[3]).forEach((at) => add("row", at));
  }
  if (spare.some((word) => word.x < old[0])) add("column", old[0]);
  if (spare.some((word) => word.x > old[2])) add("column", old[2]);
  const keepX = result.xs.filter((item) => item.at > box[0] + MIN_GAP && item.at < box[2] - MIN_GAP);
  const keepY = result.ys.filter((item) => item.at > box[1] + MIN_GAP && item.at < box[3] - MIN_GAP);
  return { ...result, xs: keepX, ys: keepY, limit: keepY.some((item) => item.id === result.limit) ? result.limit : null };
}
