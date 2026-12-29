/**
 * v2.41 Hitung: values from extracted tables (Single PDF, Riwayat, Table snip).
 *
 * A table is found again by a key stored on the table itself
 * (``hitung_key``), so a label keeps pointing at the same table after edits,
 * a retake ("Ambil ulang tabel") or a reload from Riwayat.
 *
 * v2.42: a column label can cover the same column of a table that continues
 * on the next pages (backend ``continuation_group``), or columns joined by
 * hand with Ctrl + click, so one label holds the rows of several pages. A
 * range label covers a block of cells: { kind: "range", source: "table",
 * table, row, column, rowEnd, columnEnd }, one per page. The total printed
 * under a table ({ kind: "cell", table, summary }) can be picked like a cell.
 */

import { orderedSourceTables } from "./extraction-table.js";
import { pageRange } from "./hitung-formula.js";

export { pageRange };

export function tableKey(table) {
  if (!table.hitung_key) table.hitung_key = `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
  return table.hitung_key;
}

export function cellText(table, row, column) {
  const values = table?.rows?.[row];
  const value = Array.isArray(values) ? values[column] : values && typeof values === "object" ? Object.values(values)[column] : "";
  return String(value ?? "").trim();
}

export function headerText(table, column) {
  const direct = String(table?.headers?.[column] ?? "").trim();
  if (direct) return direct;
  const rows = Array.isArray(table?.header_rows) ? table.header_rows : [];
  for (let index = rows.length - 1; index >= 0; index -= 1) {
    const text = String(rows[index]?.[column] ?? "").trim();
    if (text) return text;
  }
  return "";
}

/** "Baris 3 · Test valve spring": the row number and the first wordy cell. */
export function rowLabel(table, row, column = -1) {
  const values = Array.isArray(table?.rows?.[row]) ? table.rows[row] : [];
  const words = values
    .map((value, index) => ({ index, text: String(value ?? "").trim() }))
    .find(({ index, text }) => index !== column && /\p{L}{2,}/u.test(text) && !/^\p{Lu}{1,3}$/u.test(text));
  const short = words ? (words.text.length > 40 ? `${words.text.slice(0, 38)}…` : words.text) : "";
  return short ? `Baris ${row + 1} · ${short}` : `Baris ${row + 1}`;
}

const headerKey = (text) => String(text ?? "").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");

function tableWidth(table) {
  const rows = Array.isArray(table?.rows) ? table.rows : [];
  return Math.max(Number(table?.column_count) || 0, table?.headers?.length || 0, ...rows.map((row) => (Array.isArray(row) ? row.length : 0)));
}

/**
 * The column of ``other`` that continues ``column`` of ``table``: the same
 * position when its header matches (or both have no header), else the one
 * column with the same header, else the same position when both tables are
 * equally wide. -1 when there is no such column.
 */
export function matchingColumn(table, column, other) {
  const wanted = headerKey(headerText(table, column));
  const width = tableWidth(other);
  if (column < width && headerKey(headerText(other, column)) === wanted) return column;
  if (wanted) {
    const matches = Array.from({ length: width }, (_, index) => index).filter((index) => headerKey(headerText(other, index)) === wanted);
    if (matches.length === 1) return matches[0];
  }
  return width === tableWidth(table) && column < width ? column : -1;
}

export function cellBox(table, row, column) {
  const cell = table?.cell_source_bboxes?.[row]?.[column];
  if (Array.isArray(cell) && cell.length === 4 && cell.every(Number.isFinite)) return cell.map(Number);
  const line = table?.row_source_bboxes?.[row];
  return Array.isArray(line) && line.length === 4 ? line.map(Number) : null;
}

/**
 * The adapter half that reads tables. ``find(key)`` returns { table, pageNumber,
 * number, where } (where = "Tabel 1 · hal. 2", "Table snip 3"), ``location``
 * turns a page and box into what the viewer needs.
 */
export function tableSource({ find, scopes, siblings = null, location = (pageNumber, bbox) => ({ pageNumber, bbox }) }) {
  function blocksFor(key) {
    return scopes().filter(Boolean).flatMap((scope) => [...scope.querySelectorAll(".extracted-table-block")])
      .filter((block) => block.__docuflowTable?.hitung_key === key);
  }

  function item(found, ref, row) {
    const { table, pageNumber } = found;
    const text = cellText(table, row, ref.column);
    const bbox = cellBox(table, row, ref.column);
    return {
      key: `${ref.table}:${row}:${ref.column}`,
      text,
      rowLabel: rowLabel(table, row, ref.column),
      page: Number(pageNumber) || null,
      location: bbox ? location(pageNumber, bbox, found) : null,
      cellRef: { kind: "cell", source: "table", table: ref.table, row, column: ref.column },
    };
  }

  const printedTotals = (table) => (Array.isArray(table?.financial_summary_items) ? table.financial_summary_items : []);

  /** The total printed under a table, shown as its last row. */
  function totalItem({ table, pageNumber, ...found }, ref) {
    const total = printedTotals(table)[ref.summary];
    if (!total) return null;
    const bbox = Array.isArray(total.source_bbox) && total.source_bbox.length === 4 ? total.source_bbox.map(Number) : null;
    return {
      key: `${ref.table}:total:${ref.summary}`,
      text: String(total.value ?? "").trim(),
      rowLabel: String(total.label ?? "").trim() || "Total",
      page: Number(pageNumber) || null,
      location: bbox ? location(pageNumber, bbox, { table, pageNumber, ...found }) : null,
      cellRef: { kind: "cell", source: "table", table: ref.table, summary: ref.summary },
    };
  }

  /** "Amount", or "Qty–Amount" for a block several columns wide. */
  function columnsText(table, ref) {
    const name = (column) => headerText(table, column) || `ke-${column + 1}`;
    return ref.columnEnd > ref.column ? `${name(ref.column)}–${name(ref.columnEnd)}` : name(ref.column);
  }

  const rowsText = (ref) => (ref.rowEnd > ref.row ? `${ref.row + 1}–${ref.rowEnd + 1}` : `${ref.row + 1}`);

  const inBlock = (ref, row, column) => row >= ref.row && row <= ref.rowEnd && column >= ref.column && column <= ref.columnEnd;

  return {
    refAt(target) {
      const total = target?.closest?.("td[data-summary-index]");
      const cell = total ?? target?.closest?.("td[data-column-index], th[data-source-column]");
      if (!cell) return null;
      const block = cell.closest(".extracted-table-block");
      const table = block?.__docuflowTable;
      if (!table) return null;
      if (total) return { kind: "cell", source: "table", table: tableKey(table), summary: Number(total.dataset.summaryIndex) };
      if (cell.tagName === "TH") {
        const column = Number(cell.dataset.sourceColumn);
        return Number.isInteger(column) ? { kind: "column", source: "table", table: tableKey(table), column } : null;
      }
      const tr = cell.closest("tr[data-row-index]");
      const row = Number(tr?.dataset.rowIndex);
      const column = Number(cell.dataset.columnIndex);
      if (!Number.isInteger(row) || !Number.isInteger(column)) return null;
      return { kind: "cell", source: "table", table: tableKey(table), row, column };
    },
    handles: (ref) => ref?.source === "table",
    readCell(ref) {
      const found = find(ref.table);
      if (found && Number.isInteger(ref.summary)) return totalItem(found, ref);
      return found && ref.row < (found.table.rows?.length ?? 0) ? item(found, ref, ref.row) : null;
    },
    /**
     * v2.42: the block between two cells, as one ref per table. The second
     * cell may be on another page of the same continued table: the block then
     * runs to the end of the first page and on from the top of the next. Null
     * when the tables have nothing to do with each other.
     */
    rangeBetween(a, b) {
      const body = (ref) => ref?.source === "table" && Number.isInteger(ref.row) && Number.isInteger(ref.column);
      if (!body(a) || !body(b)) return null;
      const block = (table, rows, columns) => ({
        kind: "range", source: "table", table, row: Math.min(...rows), rowEnd: Math.max(...rows), column: Math.min(...columns), columnEnd: Math.max(...columns),
      });
      if (a.table === b.table) return [block(a.table, [a.row, b.row], [a.column, b.column])];
      const members = typeof siblings === "function" ? siblings(a.table) : [];
      const at = (ref) => members.findIndex((member) => member.key === ref.table);
      if (at(a) < 0 || at(b) < 0) return null;
      const [first, last] = at(a) < at(b) ? [a, b] : [b, a];
      const start = members[at(first)].table;
      const lastColumn = matchingColumn(members[at(last)].table, last.column, start);
      if (lastColumn < 0) return null;
      const refs = members.slice(at(first), at(last) + 1).map((member) => {
        const end = (member.table.rows?.length ?? 0) - 1;
        const columns = [first.column, lastColumn].map((column) => (member.key === first.table ? column : matchingColumn(start, column, member.table)));
        const rows = [member.key === first.table ? first.row : 0, member.key === last.table ? last.row : end];
        return columns.some((column) => column < 0) || end < 0 ? null : block(member.key, rows, columns);
      });
      return refs.every(Boolean) ? refs : null;
    },
    /** Blocks of the same columns that overlap or follow each other become one block. */
    tidyRanges(refs) {
      const blocks = [];
      refs.forEach((ref) => {
        let block = { ...ref };
        for (let index = blocks.length - 1; index >= 0; index -= 1) {
          const other = blocks[index];
          if (other.table !== block.table || other.column !== block.column || other.columnEnd !== block.columnEnd
            || other.row > block.rowEnd + 1 || block.row > other.rowEnd + 1) continue;
          block = { ...other, row: Math.min(other.row, block.row), rowEnd: Math.max(other.rowEnd, block.rowEnd) };
          blocks.splice(index, 1);
        }
        blocks.push(block);
      });
      const order = (ref) => this.orderOf(ref);
      return blocks.map((block, index) => ({ block, index, at: order(block) }))
        .sort((a, b) => (a.at[0] - b.at[0]) || (a.at[1] - b.at[1]) || (a.block.table === b.block.table ? a.block.row - b.block.row : a.index - b.index))
        .map((entry) => entry.block);
    },
    readRange(ref) {
      const found = find(ref.table);
      if (!found) return null;
      const items = [];
      for (let row = ref.row; row <= Math.min(ref.rowEnd, (found.table.rows?.length ?? 0) - 1); row += 1) {
        for (let column = ref.column; column <= ref.columnEnd; column += 1) {
          const value = item(found, { table: ref.table, column }, row);
          // Several columns: the column says more than the item's name does.
          if (ref.columnEnd > ref.column) value.rowLabel = `Baris ${row + 1} · ${headerText(found.table, column) || `kolom ${column + 1}`}`;
          items.push(value);
        }
      }
      return { items };
    },
    /** "Kolom Amount baris 3–8 · Tabel 1 · hal. 1", or over pages "Kolom Amount baris 3 (hal. 1) sampai baris 4 (hal. 2)". */
    describeRange(refs) {
      const parts = refs.map((ref) => ({ ref, found: find(ref.table) })).filter((part) => part.found);
      if (!parts.length) return "Tabel tidak ditemukan";
      const [first] = parts;
      const last = parts[parts.length - 1];
      const joined = parts.length > 1 && new Set(parts.map((part) => part.ref.table)).size === parts.length
        && parts.every((part, index) => (index === 0 || part.ref.row === 0)
          && (index === parts.length - 1 || part.ref.rowEnd === (part.found.table.rows?.length ?? 0) - 1));
      if (joined && first.found.pageNumber !== last.found.pageNumber) {
        return `Kolom ${columnsText(first.found.table, first.ref)} baris ${first.ref.row + 1} (hal. ${first.found.pageNumber}) sampai baris ${last.ref.rowEnd + 1} (hal. ${last.found.pageNumber})`;
      }
      return parts.map(({ ref, found }, index) => {
        const where = parts[index + 1]?.found.where === found.where ? "" : ` · ${found.where}`;
        return `Kolom ${columnsText(found.table, ref)} baris ${rowsText(ref)}${where}`;
      }).join(" + ");
    },
    readColumn(ref) {
      const found = find(ref.table);
      if (!found) return null;
      return { items: (found.table.rows ?? []).map((_, row) => item(found, ref, row)) };
    },
    describe(ref) {
      const found = find(ref.table);
      if (!found) return "Tabel tidak ditemukan";
      if (ref.kind === "column") {
        const header = headerText(found.table, ref.column);
        return `Kolom ${header || `ke-${ref.column + 1}`} · ${found.where}`;
      }
      if (Number.isInteger(ref.summary)) {
        const total = totalItem(found, ref);
        return total ? `${total.rowLabel}: ${total.text || "(kosong)"} · ${found.where}` : "Total tidak ditemukan";
      }
      const label = rowLabel(found.table, ref.row, ref.column).replace(/^Baris \d+ · /, "");
      const text = cellText(found.table, ref.row, ref.column) || "(kosong)";
      return `${label && label !== `Baris ${ref.row + 1}` ? `${label}: ` : ""}${text} · ${found.where}`;
    },
    kindOf: () => null,
    /** v2.42: the same column in every part of a table continued over several pages. */
    linkedColumns(ref) {
      if (ref?.kind !== "column" || typeof siblings !== "function") return [ref];
      const found = find(ref.table);
      const members = found ? siblings(ref.table) : [];
      if (!Array.isArray(members) || members.length < 2) return [ref];
      const refs = members.map((member) => {
        if (member.key === ref.table) return ref;
        const column = matchingColumn(found.table, ref.column, member.table);
        return column >= 0 ? { kind: "column", source: "table", table: member.key, column } : null;
      }).filter(Boolean);
      return refs.some((item) => item === ref) ? refs : [ref];
    },
    /** "Kolom Amount · Tabel 1 · hal. 1–2" for a column label that spans pages. */
    describeColumns(refs) {
      const found = refs.map((ref) => find(ref.table)).filter(Boolean);
      if (!found.length) return "Tabel tidak ditemukan";
      const header = headerText(found[0].table, refs[0].column);
      const name = `Kolom ${header || `ke-${refs[0].column + 1}`}`;
      if (found.length === 1) return `${name} · ${found[0].where}`;
      if (found.every((entry) => /^Tabel \d+ · hal\. \d+$/.test(entry.where))) {
        return `${name} · ${found[0].where.replace(/ · hal\. \d+$/, "")} · hal. ${pageRange(found.map((entry) => entry.pageNumber))}`;
      }
      return `${name} · ${found.map((entry) => entry.where).join(" + ")}`;
    },
    /** For sorting the parts of a label: page, then table number. */
    orderOf(ref) {
      const found = find(ref?.table);
      return found ? [Number(found.pageNumber) || 0, Number(found.number) || 0] : [Infinity, 0];
    },
    headerOf(ref) {
      const found = find(ref?.table);
      return found && ref?.kind === "column" ? headerText(found.table, ref.column) : "";
    },
    pageOf(ref) {
      return Number(find(ref?.table)?.pageNumber) || null;
    },
    cellsFor(ref) {
      if (Number.isInteger(ref.summary)) return blocksFor(ref.table).flatMap((block) => [...block.querySelectorAll(`tfoot td[data-summary-index="${ref.summary}"]`)]);
      if (ref.kind === "range") {
        return blocksFor(ref.table).flatMap((block) => [...block.querySelectorAll("tbody tr[data-row-index] > td[data-column-index]")])
          .filter((cell) => inBlock(ref, Number(cell.parentElement.dataset.rowIndex), Number(cell.dataset.columnIndex)));
      }
      return blocksFor(ref.table).flatMap((block) => (ref.kind === "column"
        ? [...block.querySelectorAll(`tbody tr[data-row-index] > td[data-column-index="${ref.column}"]`)]
        : [...block.querySelectorAll(`tbody tr[data-row-index="${ref.row}"] > td[data-column-index="${ref.column}"]`)]));
    },
    headerFor(ref) {
      const block = blocksFor(ref.table)[0];
      if (!block) return null;
      const headers = [...block.querySelectorAll(`thead th[data-source-column="${ref.column}"]`)];
      return headers[headers.length - 1] ?? null;
    },
    rowFor(ref) {
      return blocksFor(ref.table)[0]?.querySelector(`tbody tr[data-row-index="${ref.row}"]`) ?? null;
    },
  };
}

/**
 * v2.42: every part of the continued table that ``key`` belongs to, in page
 * order, as { key, table, pageNumber }. Only complete chains count; [] when
 * the table does not continue.
 */
export function continuedTables(pages, key) {
  const found = findInPages(pages, key);
  const group = found?.table?.continuation_group;
  if (!group?.id) return [];
  const members = [];
  for (const page of pages ?? []) {
    for (const table of Array.isArray(page?.tables) ? page.tables : []) {
      if (table?.continuation_group?.id === group.id) members.push({ table, pageNumber: Number(page.page_number) || 1 });
    }
  }
  members.sort((a, b) => Number(a.table.continuation_group.position) - Number(b.table.continuation_group.position));
  const complete = members.length >= 2 && members.length === Number(group.count)
    && members.every((member, position) => Number(member.table.continuation_group.position) === position);
  return complete ? members.map((member) => ({ ...member, key: tableKey(member.table) })) : [];
}

/** Find a table by key in a list of pages: { table, pageNumber, where }. */
export function findInPages(pages, key) {
  for (const page of pages ?? []) {
    const tables = Array.isArray(page?.tables) ? page.tables : [];
    const table = tables.find((candidate) => candidate?.hitung_key === key);
    if (!table) continue;
    const ordered = orderedSourceTables(tables);
    const number = ordered.indexOf(table) + 1 || tables.indexOf(table) + 1;
    const pageNumber = Number(page.page_number) || 1;
    return { table, pageNumber, number, where: `Tabel ${number} · hal. ${pageNumber}` };
  }
  return null;
}
