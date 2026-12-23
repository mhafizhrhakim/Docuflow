/**
 * v2.41 Hitung: values from extracted tables (Single PDF, Riwayat, Table snip).
 *
 * A table is found again by a key stored on the table itself
 * (``hitung_key``), so a label keeps pointing at the same table after edits,
 * a retake ("Ambil ulang tabel") or a reload from Riwayat.
 */

import { orderedSourceTables } from "./extraction-table.js";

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
export function tableSource({ find, scopes, location = (pageNumber, bbox) => ({ pageNumber, bbox }) }) {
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
      location: bbox ? location(pageNumber, bbox, found) : null,
      cellRef: { kind: "cell", source: "table", table: ref.table, row, column: ref.column },
    };
  }

  return {
    refAt(target) {
      const cell = target?.closest?.("td[data-column-index], th[data-source-column]");
      if (!cell) return null;
      const block = cell.closest(".extracted-table-block");
      const table = block?.__docuflowTable;
      if (!table) return null;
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
      return found && ref.row < (found.table.rows?.length ?? 0) ? item(found, ref, ref.row) : null;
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
      const label = rowLabel(found.table, ref.row, ref.column).replace(/^Baris \d+ · /, "");
      const text = cellText(found.table, ref.row, ref.column) || "(kosong)";
      return `${label && label !== `Baris ${ref.row + 1}` ? `${label}: ` : ""}${text} · ${found.where}`;
    },
    kindOf: () => null,
    cellsFor(ref) {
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
