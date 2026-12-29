/**
 * v2.42 Joining cells: what happens to a block of cells when the user turns it
 * into one. This is not Excel's "Merge cells". The texts really become one
 * cell and rows that are empty afterwards go away, so a column has no covered
 * cells and can still be filtered and summed.
 *
 * No DOM in here: the selection and the edit actions ask the same functions.
 */

import { readItem } from "./hitung-formula.js";

const textOf = (value) => String(value ?? "").trim();

/** Two corners in any order → { row0, column0, row1, column1 }. */
export function rangeBetween(a, b) {
  return {
    row0: Math.min(a.row, b.row),
    row1: Math.max(a.row, b.row),
    column0: Math.min(a.column, b.column),
    column1: Math.max(a.column, b.column),
  };
}

/** A block grows until it holds every span it touches completely (header cells). */
export function expandRange(range, spans) {
  let area = { ...range };
  for (let changed = true; changed;) {
    changed = false;
    for (const span of spans) {
      const bottom = span.row + span.rowspan - 1;
      const right = span.column + span.colspan - 1;
      if (bottom < area.row0 || span.row > area.row1 || right < area.column0 || span.column > area.column1) continue;
      const next = {
        row0: Math.min(area.row0, span.row),
        row1: Math.max(area.row1, bottom),
        column0: Math.min(area.column0, span.column),
        column1: Math.max(area.column1, right),
      };
      if (Object.keys(next).some((key) => next[key] !== area[key])) {
        area = next;
        changed = true;
      }
    }
  }
  return area;
}

export const rangeSize = (range) => (range.row1 - range.row0 + 1) * (range.column1 - range.column0 + 1);

/**
 * What joining a block of cells does to the rows of a table:
 *   text      every text in reading order; cells of a row are joined by a
 *             space, rows start a new line. Nothing is left out, also not a
 *             text that occurs twice.
 *   target    the cell that gets it: always the first one of the block.
 *   removed   rows below it with nothing left, which go away.
 *   kept      rows below it that stay, because another column has a value.
 *   numbers   the texts that are numbers. Two or more in one cell are text and
 *             no longer count in a sum, so the user is asked first.
 *   filled    how many cells of the block have a text.
 */
export function planJoin(rows, range) {
  const lines = [];
  const numbers = [];
  const occupied = [];
  let filled = 0;
  for (let row = range.row0; row <= range.row1; row += 1) {
    const inside = [];
    let outside = false;
    (rows[row] ?? []).forEach((value, column) => {
      const text = textOf(value);
      if (!text) return;
      if (column < range.column0 || column > range.column1) outside = true;
      else inside.push(text);
    });
    if (outside) occupied.push(row);
    if (inside.length) lines.push(inside.join(" "));
    filled += inside.length;
    numbers.push(...inside.filter((text) => readItem({ text }).number !== null));
  }
  const removed = [];
  const kept = [];
  for (let row = range.row0 + 1; row <= range.row1; row += 1) (occupied.includes(row) ? kept : removed).push(row);
  return { text: lines.join("\n"), target: { row: range.row0, column: range.column0 }, removed, kept, numbers, filled };
}
