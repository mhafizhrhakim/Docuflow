/**
 * v2.45.1 Where a row or column of a table is now, whatever was done to the
 * table in the meantime.
 *
 * A Hitung label remembers which column it stands for. A column number is no
 * good for that: insert a column in front and number 4 is another column, and
 * the total is wrong without anyone noticing. So every row and column has an
 * id. As long as a table was never restructured the ids are simply the numbers
 * and nothing is stored. The first edit that moves something writes them down
 * in ``table.hitung_places``, and every edit after that moves them along
 * (moveIds, called by table-edit.js):
 *
 *   rows, columns   the id of each row and column, in the present order
 *   joined          rows or columns that went into another one: { id: id }
 *   pieces          rows cut out of another one: { id: id of that row }
 *
 * It is a field of the table, so undo, redo, "Kembalikan ke hasil asli" and
 * Riwayat bring back the ids that belong to that state.
 */

const SIZE = {
  rows: (table) => (Array.isArray(table?.rows) ? table.rows.length : 0),
  columns: (table) => Math.max(
    Number(table?.column_count) || 0,
    Array.isArray(table?.headers) ? table.headers.length : 0,
    ...(Array.isArray(table?.rows) ? table.rows : []).map((row) => (Array.isArray(row) ? row.length : 0)),
  ),
};

/** An id no table number can be, and that is not given out a second time. */
const newId = () => 1e6 + Math.floor(Math.random() * 1e12);

function idsOf(table, kind) {
  const ids = table?.hitung_places?.[kind];
  return Array.isArray(ids) ? ids : null;
}

/** The id of the row or column at a position. */
export function idAt(table, kind, index) {
  const ids = idsOf(table, kind);
  if (!ids) return index;
  while (ids.length <= index) ids.push(newId());
  return ids[index];
}

/** The position of an id now, or -1 when that row or column is gone. */
export function placeOf(table, kind, id) {
  const ids = idsOf(table, kind);
  if (!ids) return Number.isInteger(id) && id >= 0 && id < SIZE[kind](table) ? id : -1;
  const joined = table.hitung_places.joined?.[kind] ?? {};
  let wanted = id;
  for (let steps = 0; steps < 1000; steps += 1) {
    const place = ids.indexOf(wanted);
    if (place >= 0) return place < SIZE[kind](table) ? place : -1;
    if (joined[wanted] === undefined) return -1;
    wanted = joined[wanted];
  }
  return -1;
}

/** Like placeOf, but the last piece of a row that was cut into several. */
export function lastPlaceOf(table, kind, id) {
  const place = placeOf(table, kind, id);
  const pieces = table?.hitung_places?.pieces?.[kind];
  if (place < 0 || !pieces) return place;
  const ids = idsOf(table, kind);
  const from = ids[place];
  const belongs = (piece) => {
    let origin = pieces[piece];
    for (let steps = 0; origin !== undefined && steps < 1000; steps += 1) {
      if (origin === from) return true;
      origin = pieces[origin];
    }
    return false;
  };
  for (let index = ids.length - 1; index > place; index -= 1) if (belongs(ids[index])) return index;
  return place;
}

/**
 * Rows or columns were rebuilt: ``sources`` holds the old position of each new
 * one (null = new). ``joined`` lists [from, to], old positions of what became
 * part of another row or column. Call it before the rows themselves change.
 */
export function moveIds(table, kind, sources, joined = []) {
  const old = idsOf(table, kind) ?? Array.from({ length: SIZE[kind](table) }, (_, index) => index);
  const places = table.hitung_places ?? {};
  const kept = new Set();
  const pieces = { ...places.pieces?.[kind] };
  const ids = sources.map((source) => {
    if (source === null || source === undefined || old[source] === undefined) return newId();
    if (!kept.has(source)) { kept.add(source); return old[source]; }
    const piece = newId();
    pieces[piece] = old[source];
    return piece;
  });
  const into = { ...places.joined?.[kind] };
  joined.forEach(([from, to]) => {
    if (old[from] !== undefined && old[to] !== undefined && from !== to) into[old[from]] = old[to];
  });
  table.hitung_places = {
    ...places,
    [kind]: ids,
    joined: { ...places.joined, [kind]: into },
    pieces: { ...places.pieces, [kind]: pieces },
  };
}

const plain = (value) => String(value ?? "").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");

/** Old position of each new entry, by equal text that stands on both sides once; else null. */
function pairUp(before, after) {
  const once = (list, text) => text && list.filter((item) => item === text).length === 1;
  return after.map((text) => (once(after, text) && once(before, text) ? before.indexOf(text) : null));
}

/**
 * "Ambil ulang tabel": the rows and columns were read again. A column is the
 * same one when its header is, a row when its text is. What cannot be told is
 * new, so a label on it asks to be picked again instead of guessing.
 */
export function placesAfterRetake(before, after) {
  const headers = (table) => Array.from({ length: SIZE.columns(table) }, (_, index) => plain(table.headers?.[index]));
  const rows = (table) => (Array.isArray(table.rows) ? table.rows : []).map((row) => plain(Array.isArray(row) ? row.join("") : ""));
  const shell = { headers: before.headers, rows: before.rows, column_count: before.column_count, hitung_places: before.hitung_places };
  moveIds(shell, "columns", pairUp(headers(before), headers(after)));
  moveIds(shell, "rows", pairUp(rows(before), rows(after)));
  return shell.hitung_places;
}
