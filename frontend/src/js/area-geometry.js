/**
 * Geometry for "Ambil ulang tabel" (v2.39): where a detected table sits on
 * the page, where its column lines are, and whether a box the user drew
 * covers it. All boxes are page points with a top-left origin, as the
 * backend gives them. No DOM here, so it is easy to test.
 */

const CURRENCY_ONLY = /^(?:[$€£¥₹]|USD|IDR|EUR|JPY|SGD|Rp\.?)$/i;

function validBox(box) {
  if (!Array.isArray(box) || box.length < 4) return null;
  const values = box.slice(0, 4).map(Number);
  if (!values.every(Number.isFinite)) return null;
  const [x0, y0, x1, y1] = values;
  if (x1 <= x0 || y1 <= y0) return null;
  return values;
}

function union(boxes) {
  const valid = boxes.map(validBox).filter(Boolean);
  if (!valid.length) return null;
  return [
    Math.min(...valid.map((box) => box[0])),
    Math.min(...valid.map((box) => box[1])),
    Math.max(...valid.map((box) => box[2])),
    Math.max(...valid.map((box) => box[3])),
  ];
}

function wordBox(word) {
  if (Array.isArray(word)) return validBox(word.slice(1, 5));
  return validBox([word?.x0, word?.y0, word?.x1, word?.y1]);
}

function wordText(word) {
  return String(Array.isArray(word) ? word[0] : word?.text ?? "").trim();
}

/**
 * The area of a table's data rows. The header row is left out: when the
 * table is taken again its headers are carried over.
 */
export function tableArea(table, padding = 4) {
  const rows = Array.isArray(table?.row_source_bboxes) ? table.row_source_bboxes : [];
  const cells = Array.isArray(table?.cell_source_bboxes) ? table.cell_source_bboxes.flat() : [];
  const box = union(rows) ?? union(cells) ?? validBox(table?.source_bbox);
  if (!box) return null;
  return [box[0] - padding, box[1] - padding * 0.5, box[2] + padding, box[3] + padding * 0.5];
}

/**
 * Column lines between the columns of a table, from where its cells were
 * read. Between two columns the line goes in the widest gap that no word
 * crosses; a lone currency sign stays with the amount on its right.
 */
export function tableColumnLines(table, words = []) {
  const rows = Array.isArray(table?.cell_source_bboxes) ? table.cell_source_bboxes : [];
  const width = Math.max(0, Number(table?.column_count) || 0, ...rows.map((row) => (Array.isArray(row) ? row.length : 0)));
  if (width < 2) return [];
  const area = tableArea(table, 0);
  const inside = (words ?? [])
    .map((word) => ({ text: wordText(word), box: wordBox(word) }))
    .filter(({ box }) => box && (!area || ((box[1] + box[3]) / 2 >= area[1] - 1 && (box[1] + box[3]) / 2 <= area[3] + 1)));
  const edges = [];
  for (let column = 0; column < width; column += 1) {
    const boxes = rows.map((row) => validBox(Array.isArray(row) ? row[column] : null)).filter(Boolean);
    edges.push(boxes.length ? [Math.min(...boxes.map((box) => box[0])), Math.max(...boxes.map((box) => box[2]))] : null);
  }
  const lines = [];
  let left = null;
  for (let column = 0; column < width; column += 1) {
    const current = edges[column];
    if (!current) continue;
    if (left) {
      const from = left[1];
      const to = current[0];
      lines.push(placeLine(from, to, inside));
    }
    left = current;
  }
  return lines.filter((value) => Number.isFinite(value)).map((value) => Math.round(value * 10) / 10);
}

function placeLine(from, to, words) {
  if (to <= from) return (from + to) / 2;
  const between = words
    .filter(({ box }) => (box[0] + box[2]) / 2 > from && (box[0] + box[2]) / 2 < to)
    .sort((a, b) => a.box[0] - b.box[0]);
  if (!between.length) return (from + to) / 2;
  if (between.every(({ text }) => CURRENCY_ONLY.test(text))) {
    // "2 sets | ¥ 310,000": the sign belongs to the amount.
    const first = Math.min(...between.map(({ box }) => box[0]));
    return from < first ? (from + first) / 2 : first - 0.5;
  }
  let best = { size: -1, at: (from + to) / 2 };
  let cursor = from;
  for (const { box } of between) {
    if (box[0] - cursor > best.size) best = { size: box[0] - cursor, at: (cursor + box[0]) / 2 };
    cursor = Math.max(cursor, box[2]);
  }
  if (to - cursor > best.size) best = { size: to - cursor, at: (cursor + to) / 2 };
  return best.at;
}

/** Share of the smaller of two boxes that the other one covers (0..1). */
export function boxOverlap(first, second) {
  const a = validBox(first);
  const b = validBox(second);
  if (!a || !b) return 0;
  const width = Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
  const height = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
  if (width <= 0 || height <= 0) return 0;
  const smaller = Math.min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]));
  return smaller > 0 ? (width * height) / smaller : 0;
}

/**
 * The table a drawn box mostly covers, with its number as shown in the
 * panel ("Tabel 2"), or null. ``ordered`` is the page's tables in the order
 * the panel numbers them.
 */
export function coveredTable(ordered, bbox, minimum = 0.5) {
  let best = null;
  (ordered ?? []).forEach((table, index) => {
    const share = boxOverlap(tableArea(table, 0), bbox);
    if (share >= minimum && (!best || share > best.share)) best = { table, number: index + 1, share };
  });
  return best;
}
