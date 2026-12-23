import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const correctionLibraryUrl = new URL("../frontend/src/js/correction-library.js", import.meta.url).href;
const documentInputUrl = new URL("../frontend/src/js/document-input.js", import.meta.url).href;
const toDataModuleUrl = (moduleSource) => `data:text/javascript;base64,${Buffer.from(moduleSource).toString("base64")}`;
const source = await readFile(new URL("../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const extractionSource = source.replaceAll('"./correction-library.js"', JSON.stringify(correctionLibraryUrl)).replaceAll('"./table-edit.js"', JSON.stringify(new URL("../frontend/src/js/table-edit.js", import.meta.url).href)).replaceAll('"./table-edit-menu.js"', JSON.stringify(new URL("../frontend/src/js/table-edit-menu.js", import.meta.url).href));
const extractionTable = await import(toDataModuleUrl(extractionSource));
const {
  filterTableRows,
  selectedTableRows,
  serializeTablesForCopy,
  serializeTablesForHtml,
  serializeTablesForCsv,
  addExcelCsvSeparatorDirective,
  buildXlsxWorkbook,
  copyTablesToClipboard,
  updateExtractedTableCell,
  applyOcrCorrectionSuggestion,
  updateExtractedTableHeaderCell,
  updateExtractedFormCell,
  renderDetectedTables,
  isSourceDataTable,
  pageHasReviewWarnings,
  getTableTitle,
  assignSheetNames,
  buildExportBook,
  serializeBookSheetCsv,
} = extractionTable;
const progressSource = await readFile(new URL("../frontend/src/js/progress.js", import.meta.url), "utf8");
const progressModule = await import(`data:text/javascript;base64,${Buffer.from(progressSource).toString("base64")}`);
const apiSource = await readFile(new URL("../frontend/src/js/api.js", import.meta.url), "utf8");
const apiSourceResolved = apiSource
  .replaceAll('"./correction-library.js"', JSON.stringify(correctionLibraryUrl)).replaceAll('"./table-edit.js"', JSON.stringify(new URL("../frontend/src/js/table-edit.js", import.meta.url).href)).replaceAll('"./table-edit-menu.js"', JSON.stringify(new URL("../frontend/src/js/table-edit-menu.js", import.meta.url).href))
  .replaceAll('"./document-input.js"', JSON.stringify(documentInputUrl));
const apiModule = await import(toDataModuleUrl(apiSourceResolved));
const concurrencySource = await readFile(new URL("../frontend/src/js/concurrency.js", import.meta.url), "utf8");
const concurrencyModule = await import(`data:text/javascript;base64,${Buffer.from(concurrencySource).toString("base64")}`);
const elapsedTimerSource = await readFile(new URL("../frontend/src/js/elapsed-timer.js", import.meta.url), "utf8");
const elapsedTimerModule = await import(`data:text/javascript;base64,${Buffer.from(elapsedTimerSource).toString("base64")}`);

const rows = [
  ["1001", "Stainless steel pipe", "EA", "2", "10", "20"],
  ["1002", "Carbon steel flange", "PCS", "1", "15", "15"],
  ["1003", "Rubber gasket", "SET", "4", "2.5", "10"],
];

class FakeClassList {
  constructor(owner) { this.owner = owner; this.values = new Set(); }
  add(...names) { names.forEach((name) => this.values.add(name)); }
  remove(...names) { names.forEach((name) => this.values.delete(name)); }
  contains(name) { return this.values.has(name); }
  toggle(name, force) {
    const shouldAdd = force === undefined ? !this.values.has(name) : Boolean(force);
    if (shouldAdd) this.values.add(name);
    else this.values.delete(name);
    return shouldAdd;
  }
}

class FakeElement {
  constructor(tagName) {
    this.tagName = tagName.toUpperCase();
    this.children = [];
    this.attributes = new Map();
    this.listeners = new Map();
    this.dataset = {};
    this.classList = new FakeClassList(this);
    this.style = {};
    this.disabled = false;
    this.checked = false;
    this.indeterminate = false;
    this._text = "";
  }
  set className(value) { this._className = value; this.classList = new FakeClassList(this); String(value).split(/\s+/).filter(Boolean).forEach((name) => this.classList.add(name)); }
  get className() { return this._className || ""; }
  set textContent(value) { this._text = String(value ?? ""); this.children = []; }
  get textContent() { return this.children.length ? this.children.map((child) => child.textContent).join("") : this._text; }
  set innerText(value) { this.textContent = value; }
  get innerText() { return this.textContent; }
  append(...nodes) { nodes.forEach((node) => this.children.push(node)); }
  prepend(...nodes) { this.children.unshift(...nodes); }
  replaceChildren(...nodes) { this.children = [...nodes]; this._text = ""; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  addEventListener(name, callback) {
    if (!this.listeners.has(name)) this.listeners.set(name, []);
    this.listeners.get(name).push(callback);
  }
  dispatch(name) { return (this.listeners.get(name) ?? []).map((callback) => callback({ target: this })); }
  querySelectorAll(selector) {
    const found = [];
    const visit = (node) => {
      for (const child of node.children ?? []) {
        if (selector === "input[data-row-index]" && child.tagName === "INPUT" && child.dataset.rowIndex !== undefined) found.push(child);
        visit(child);
      }
    };
    visit(this);
    return found;
  }
}


test("document review status includes page warnings even when no source table exists", () => {
  assert.equal(pageHasReviewWarnings({
    tables: [],
    page_review_issues: [{ code: "possible_visual_annotation_region" }],
    smart_review_summary: { pending_count: 1 },
  }), true);
  assert.equal(pageHasReviewWarnings({
    tables: [], page_review_issues: [], smart_review_summary: { pending_count: 0 },
  }), false);
  assert.equal(pageHasReviewWarnings({
    tables: [{ is_source_table: true, review_required: true }],
    page_review_issues: [],
  }), true);
});

test("renderer shows every table warning and page warnings even when no table exists", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const container = new FakeElement("div");
    const issues = Array.from({ length: 10 }, (_, index) => ({
      code: `warning_${index + 1}`,
      message: `Warning number ${index + 1}`,
      source_bbox: [10, 20, 30, 40],
      location_status: "available",
    }));
    const pageIssues = [{
      code: "possible_visual_annotation_region",
      message: "Colored region needs review.",
      matched_text: "STAMP TEXT",
      stamp_bbox: [40, 50, 80, 90],
      location_status: "available",
    }];
    renderDetectedTables({
      container,
      tables: [{
        table_role: "line_items", is_source_table: true, headers: ["Item"],
        rows: [["A1"]], row_count: 1, column_count: 1, review_required: true,
        review_issues: issues,
      }],
      pageReviewIssues: pageIssues,
      pageNumber: 4,
    });
    assert.match(container.textContent, /Warning number 1/);
    assert.match(container.textContent, /Warning number 10/);
    assert.match(container.textContent, /Colored region needs review/);
    assert.match(container.textContent, /STAMP TEXT/);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("v2.23: one small note above the table; reasons sit on the marked cells", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const container = new FakeElement("div");
    renderDetectedTables({
      container,
      tables: [{
        table_role: "line_items", is_source_table: true, headers: ["Unit", "Pack"],
        rows: [["KG", "PACK"], ["KG", "PAOK"]], row_count: 2, column_count: 2, review_required: true,
        review_issues: [{ code: "ocr_column_vocabulary_normalized", message: "PAOK dibaca sebagai PACK.", row_index: 1, column_index: 1 }],
      }],
      pageNumber: 1,
    });
    const all = [];
    const visit = (node) => { all.push(node); (node.children ?? []).forEach(visit); };
    visit(container);
    const notes = all.filter((node) => node.classList?.contains("table-review-note"));
    assert.equal(notes.length, 1);
    assert.match(notes[0].textContent, /^1 sel perlu dicek/);
    assert.equal(all.filter((node) => node.tagName === "BUTTON" && /Tanda berikutnya/.test(node.textContent)).length, 0);
    assert.ok(!all.some((node) => node.classList?.contains("table-review-summary")));
    const text = container.textContent;
    assert.ok(text.indexOf("perlu dicek") >= 0 && text.indexOf("perlu dicek") < text.indexOf("PAOK"), "note comes before the table");
    const marked = all.filter((node) => node.classList?.contains("cell-needs-review"));
    assert.equal(marked.length, 1);
    assert.equal(marked[0].title, "PAOK dibaca sebagai PACK.");
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("renderer presents page-level warning when a page has no data table", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const container = new FakeElement("div");
    renderDetectedTables({
      container,
      pageNumber: 6,
      status: "no_table_detected",
      tables: [],
      pageReviewIssues: [{
        code: "possible_visual_annotation_region",
        message: "A colored mark must be checked.",
        location_status: "available",
        stamp_bbox: [100, 200, 160, 240],
      }],
    });
    assert.match(container.textContent, /Tidak ada tabel terdeteksi/);
    assert.match(container.textContent, /Halaman 6: 1 area .* perlu dilihat langsung di PDF/);
    assert.match(container.textContent, /A colored mark must be checked/);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("aggregate progress uses reported work without claiming pages finished", () => {
  const progress = progressModule.aggregatePageProgress([
    { total_pages: 10, completed_pages: 0, progress_percent: 50 },
    { total_pages: 10, completed_pages: 0, progress_percent: 0 },
  ]);
  assert.equal(progress.percentage, 25);
  assert.equal(progress.completed_pages, 0);
  assert.equal(progress.total_pages, 20);
  assert.equal(progress.progress_mode, "processing_work");
});

test("search matches item numbers and descriptions across the full row", () => {
  assert.deepEqual(filterTableRows(rows, "1002").map(({ index }) => index), [1]);
  assert.deepEqual(filterTableRows(rows, "steel").map(({ index }) => index), [0, 1]);
});

test("search with no matches returns an empty result", () => {
  assert.deepEqual(filterTableRows(rows, "not present"), []);
});

test("manual edits update extracted row data used by copy and Excel export", () => {
  const table = {
    headers: ["Item", "Description", "Qty"],
    rows: [["1", "Valve", "2"]],
  };
  assert.equal(updateExtractedTableCell(table, 0, 1, "Valve assembly"), true);
  assert.equal(table.rows[0][1], "Valve assembly");
  table.manual_edits = true;
  const copied = serializeTablesForCopy({ tables: [table] });
  assert.match(copied, /1\tValve assembly\t2/);
  const workbook = buildXlsxWorkbook({ tables: [table] });
  assert.ok(workbook instanceof Uint8Array);
  assert.ok(new TextDecoder().decode(workbook).includes("Valve assembly"));
});

test("double-click edits a cell directly and updates the data used by copy and Excel", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const tableData = {
      table_index: 1,
      source_page: 1,
      headers: ["Item", "Description"],
      header_rows: [["Item", "Description"]],
      rows: [["1", "Original description"]],
      row_count: 1,
      column_count: 2,
    };
    const container = new FakeElement("div");
    renderDetectedTables({ container, tables: [tableData], pageNumber: 1 });
    const all = [];
    const visit = (node) => {
      for (const child of node.children ?? []) { all.push(child); visit(child); }
    };
    visit(container);
    const editButton = all.find((node) => node.tagName === "BUTTON" && node.textContent === "Edit Manual");
    const editableCells = all.filter((node) => node.tagName === "TD" && node.classList.contains("table-cell-editable"));
    const descriptionCell = editableCells[1];
    assert.equal(editButton, undefined);
    assert.ok(descriptionCell);
    assert.equal(descriptionCell.getAttribute("contenteditable"), "false");
    descriptionCell.dispatch("dblclick");
    assert.equal(descriptionCell.getAttribute("contenteditable"), "true");
    descriptionCell.innerText = "Corrected description";
    descriptionCell.dispatch("input");
    assert.equal(tableData.rows[0][1], "Corrected description");
    descriptionCell.dispatch("blur");
    assert.equal(descriptionCell.getAttribute("contenteditable"), "false");
    const copied = serializeTablesForCopy({ tables: [tableData] });
    assert.match(copied, /Corrected description/);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("renderer shows only source data tables, numbers them by page position, and hides metadata", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const container = new FakeElement("div");
    const subtitle = new FakeElement("span");
    const footer = new FakeElement("p");
    renderDetectedTables({
      container,
      pageNumber: 2,
      status: "table_found",
      subtitle,
      footer,
      metadataItems: [{ label: "REQUISITION NO.", value: "RQ-01" }],
      summaryItems: [{ label: "TOTAL", value: "100" }],
      tables: [
        { table_role: "document_header", layout_type: "document_form", is_source_table: true, form_rows: [[{ column: 0, text: "Header" }]], row_count: 1 },
        { layout_type: "document_metadata", is_source_table: false, rows: [["REQUISITION", "RQ-01"]] },
        { table_index: 7, table_role: "line_items", is_source_table: true, source_bbox: [10, 200, 90, 260], headers: ["B"], rows: [["second"]], row_count: 1, column_count: 1 },
        { table_index: 8, table_role: "line_items", is_source_table: true, source_bbox: [10, 80, 90, 150], headers: ["A"], rows: [["first"]], row_count: 1, column_count: 1 },
      ],
    });
    const sections = container.children.filter((node) => node.tagName === "SECTION");
    assert.equal(sections.length, 2);
    assert.match(sections[0].textContent, /Tabel 1/);
    assert.match(sections[1].textContent, /Tabel 2/);
    assert.doesNotMatch(container.textContent, /REQUISITION NO|Informasi dokumen|Ringkasan terdeteksi/);
    assert.match(subtitle.textContent, /2 tabel terdeteksi/);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});


test("legacy key-value pseudo tables are never rendered or exported as source tables", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const pseudo = {
      table_role: "key_value_group",
      layout_type: "key_value_group",
      is_source_table: true,
      headers: ["Field", "Value"],
      rows: [["Vessel", "MV MUST NOT BE A TABLE"]],
      row_count: 1,
      column_count: 2,
    };
    const physical = {
      table_role: "line_items",
      layout_type: "item_table",
      is_source_table: true,
      headers: ["Item", "Description"],
      rows: [["01", "Valve assembly"]],
      row_count: 1,
      column_count: 2,
    };
    assert.equal(isSourceDataTable(pseudo), false);
    assert.equal(isSourceDataTable(physical), true);
    const container = new FakeElement("div");
    renderDetectedTables({ container, tables: [pseudo, physical], pageNumber: 1 });
    const sections = container.children.filter((node) => node.tagName === "SECTION");
    assert.equal(sections.length, 1);
    assert.match(container.textContent, /Valve assembly/);
    assert.doesNotMatch(container.textContent, /MV MUST NOT BE A TABLE/);
    const copied = serializeTablesForCopy({ tables: [pseudo, physical] });
    assert.match(copied, /Valve assembly/);
    assert.doesNotMatch(copied, /MV MUST NOT BE A TABLE/);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("document information panels are not rendered because the product extracts tables only", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const container = new FakeElement("div");
    renderDetectedTables({
      container,
      tables: [],
      metadataGroups: [{
        kind: "information_panel",
        group_title: "VESSEL INFORMATION",
        items: [{ label: "Vessel", value: "MV ARUNIKA", text: "Vessel: MV ARUNIKA" }],
      }],
      status: "no_table_detected",
      pageNumber: 1,
    });
    assert.match(container.textContent, /Tidak ada tabel terdeteksi/);
    assert.doesNotMatch(container.textContent, /VESSEL INFORMATION|MV ARUNIKA|Informasi dokumen/);
    assert.equal(container.children.filter((node) => node.className === "document-information-group").length, 0);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("page without source data tables shows only the no-table state", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const container = new FakeElement("div");
    const subtitle = new FakeElement("span");
    renderDetectedTables({
      container,
      pageNumber: 3,
      status: "table_found",
      subtitle,
      metadataItems: [{ label: "DATE", value: "17 Nov 2026" }],
      summaryItems: [{ label: "TOTAL", value: "50" }],
      tables: [{ layout_type: "document_metadata", is_source_table: false, rows: [["DATE", "17 Nov 2026"]] }],
    });
    assert.match(container.textContent, /Tidak ada tabel terdeteksi/);
    assert.doesNotMatch(container.textContent, /17 Nov 2026|TOTAL|Informasi dokumen/);
    assert.match(subtitle.textContent, /tidak ada tabel terdeteksi/);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("double-click edits a flat header and the corrected label is used by copy and Excel export", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const tableData = {
      table_index: 1,
      source_page: 1,
      headers: ["No", "Descorption"],
      header_rows: [["No", "Descorption"]],
      header_cells: [],
      rows: [["1", "Hydraulic pump"]],
      row_count: 1,
      column_count: 2,
    };
    const container = new FakeElement("div");
    renderDetectedTables({ container, tables: [tableData], pageNumber: 1 });
    const all = [];
    const visit = (node) => {
      for (const child of node.children ?? []) { all.push(child); visit(child); }
    };
    visit(container);
    const headerCell = all.find((node) => (
      node.tagName === "TH" && node.dataset.sourceColumn === "1"
    ));
    assert.ok(headerCell);
    assert.equal(headerCell.getAttribute("contenteditable"), "false");
    headerCell.dispatch("dblclick");
    assert.equal(headerCell.getAttribute("contenteditable"), "true");
    headerCell.innerText = "Description";
    headerCell.dispatch("input");
    headerCell.dispatch("blur");
    assert.equal(tableData.headers[1], "Description");
    assert.equal(tableData.header_rows[0][1], "Description");
    assert.match(serializeTablesForCopy({ tables: [tableData] }), /^No\tDescription/);
    assert.ok(new TextDecoder().decode(buildXlsxWorkbook({ tables: [tableData] })).includes("Description"));
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("multi-document rendering keeps the original table object so decisions persist across rerenders", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const sourceTable = {
      table_index: 2,
      source_page: 3,
      headers: ["Item", "Part Nurber"],
      header_rows: [["Item", "Part Nurber"]],
      header_cells: [],
      rows: [["1", "PUMP-AX17"]],
      row_count: 1,
      column_count: 2,
    };
    const container = new FakeElement("div");
    renderDetectedTables({ container, tables: [sourceTable], pageNumber: 3 });
    const all = [];
    const visit = (node) => {
      for (const child of node.children ?? []) { all.push(child); visit(child); }
    };
    visit(container);
    const headerCell = all.find((node) => node.tagName === "TH" && node.dataset.sourceColumn === "1");
    assert.ok(headerCell);
    headerCell.dispatch("dblclick");
    headerCell.innerText = "Part Number";
    headerCell.dispatch("input");
    headerCell.dispatch("blur");
    assert.equal(sourceTable.headers[1], "Part Number");
    assert.equal(sourceTable.header_rows[0][1], "Part Number");
    assert.match(serializeTablesForCopy({ tables: [sourceTable] }), /Part Number/);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("blank and undetected header lanes can be filled by double-click editing", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const tableData = {
      headers: ["No", "", "Amount"],
      header_rows: [["No", "", "Amount"]],
      header_cells: [],
      rows: [["1", "2", "100.00"]],
      row_count: 1,
      column_count: 3,
    };
    const container = new FakeElement("div");
    renderDetectedTables({ container, tables: [tableData], pageNumber: 1 });
    const all = [];
    const visit = (node) => {
      for (const child of node.children ?? []) { all.push(child); visit(child); }
    };
    visit(container);
    const blankHeader = all.find((node) => node.tagName === "TH" && node.dataset.sourceColumn === "1");
    assert.ok(blankHeader);
    blankHeader.dispatch("dblclick");
    blankHeader.innerText = "Qty";
    blankHeader.dispatch("input");
    blankHeader.dispatch("blur");
    assert.equal(tableData.headers[1], "Qty");
    assert.equal(tableData.header_rows[0][1], "Qty");
    assert.match(serializeTablesForCopy({ tables: [tableData] }), /No\tQty\tAmount/);

    const fullyBlank = {
      headers: ["", ""],
      header_rows: [["", ""]],
      rows: [["A-1", "Value"]],
      row_count: 1,
      column_count: 2,
    };
    const blankContainer = new FakeElement("div");
    renderDetectedTables({ container: blankContainer, tables: [fullyBlank], pageNumber: 1 });
    const blankNodes = [];
    const visitBlank = (node) => {
      for (const child of node.children ?? []) { blankNodes.push(child); visitBlank(child); }
    };
    visitBlank(blankContainer);
    const firstBlankHeader = blankNodes.find((node) => node.tagName === "TH" && node.dataset.sourceColumn === "0");
    assert.ok(firstBlankHeader);
    firstBlankHeader.dispatch("dblclick");
    firstBlankHeader.innerText = "Code";
    firstBlankHeader.dispatch("input");
    firstBlankHeader.dispatch("blur");
    assert.equal(fullyBlank.headers[0], "Code");
    assert.equal(fullyBlank.header_rows[0][0], "Code");
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("editing a grouped multi-level header updates all covered columns and flattened exports", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const parent = { row: 0, column: 1, text: "Financials", rowspan: 1, colspan: 2, source_bbox: [20, 0, 100, 20] };
    const childBudget = { row: 1, column: 1, text: "Budget", rowspan: 1, colspan: 1, source_bbox: [20, 20, 60, 40] };
    const childActual = { row: 1, column: 2, text: "Actual", rowspan: 1, colspan: 1, source_bbox: [60, 20, 100, 40] };
    const tableData = {
      headers: ["No", "Financials / Budget", "Financials / Actual", "Description"],
      header_rows: [["No", "Financials", "Financials", "Description"], ["", "Budget", "Actual", ""]],
      header_cells: [
        { row: 0, column: 0, text: "No", rowspan: 2, colspan: 1, source_bbox: [0, 0, 20, 40] },
        parent,
        childBudget,
        childActual,
        { row: 0, column: 3, text: "Description", rowspan: 2, colspan: 1, source_bbox: [100, 0, 160, 40] },
      ],
      rows: [["1", "100", "90", "Service"]],
      row_count: 1,
      column_count: 4,
    };
    const container = new FakeElement("div");
    renderDetectedTables({ container, tables: [tableData], pageNumber: 1 });
    const all = [];
    const visit = (node) => {
      for (const child of node.children ?? []) { all.push(child); visit(child); }
    };
    visit(container);
    const parentCell = all.find((node) => node.tagName === "TH" && node.textContent === "Financials");
    assert.ok(parentCell);
    parentCell.dispatch("dblclick");
    parentCell.innerText = "Amounts";
    parentCell.dispatch("input");
    parentCell.dispatch("blur");
    assert.equal(parent.text, "Amounts");
    assert.equal(tableData.header_rows[0][1], "Amounts");
    assert.equal(tableData.header_rows[0][2], "Amounts");
    assert.equal(tableData.headers[1], "Amounts / Budget");
    assert.equal(tableData.headers[2], "Amounts / Actual");
    assert.match(serializeTablesForCopy({ tables: [tableData] }), /Amounts \/ Budget\tAmounts \/ Actual/);

    const childCell = all.find((node) => node.tagName === "TH" && node.textContent === "Budget");
    assert.ok(childCell);
    childCell.dispatch("dblclick");
    childCell.innerText = "Planned";
    childCell.dispatch("input");
    childCell.dispatch("blur");
    assert.equal(childBudget.text, "Planned");
    assert.equal(tableData.headers[1], "Amounts / Planned");
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("updateExtractedTableHeaderCell validates coordinates and stores empty OCR-header corrections", () => {
  const table = { headers: ["No", ""], header_rows: [["No", ""]], rows: [["1", "2"]], column_count: 2 };
  assert.equal(updateExtractedTableHeaderCell(table, { rowIndex: 0, columnIndex: 1 }, "Qty"), true);
  assert.equal(updateExtractedTableHeaderCell(table, { rowIndex: -1, columnIndex: 1 }, "Bad"), false);
  assert.equal(updateExtractedTableHeaderCell(null, { rowIndex: 0, columnIndex: 0 }, "Bad"), false);
  assert.deepEqual(table.headers, ["No", "Qty"]);
});

test("manual edits support object-shaped extracted rows", () => {
  const table = { rows: [{ item_no: "A-1", description: "Old text" }] };
  assert.equal(updateExtractedTableCell(table, 0, 1, "Corrected text"), true);
  assert.deepEqual(table.rows[0], { item_no: "A-1", description: "Corrected text" });
});

test("manual edits update document-form cell text without losing column placement", () => {
  const table = { form_rows: [[{ column: 0, text: "Invoice No", colspan: 1 }]] };
  assert.equal(updateExtractedFormCell(table, 0, 0, "Invoice Number"), true);
  assert.deepEqual(table.form_rows[0][0], { column: 0, text: "Invoice Number", colspan: 1 });
  assert.equal(updateExtractedFormCell(table, 0, 2, "Reference"), true);
  assert.equal(table.form_rows[0][1].column, 2);
  assert.equal(table.form_rows[0][1].text, "Reference");
});

test("copying one selected row includes dynamic headers without source metadata", () => {
  const selected = new Set([1]);
  const selectedRows = selectedTableRows(rows, selected);
  const tsv = serializeTablesForCopy({
    tables: [{ headers: ["Item", "Description", "Unit", "Qty", "Rate", "Amount"], rows: selectedRows }],
    sourceName: "purchase.pdf",
    pageNumber: 3,
  });
  assert.match(tsv, /^Item\tDescription\tUnit\tQty\tRate\tAmount/);
  assert.match(tsv, /1002\tCarbon steel flange\tPCS\t1\t15\t15/);
  assert.doesNotMatch(tsv, /Sumber file|purchase\.pdf/);
  assert.doesNotMatch(tsv, /1001|1003/);
});

test("clipboard HTML carries grid borders and dynamic table structure", () => {
  const html = serializeTablesForHtml({
    tables: [{ headers: ["Item", "Description"], rows: [["1", "Valve <A>"]] }],
    sourceName: "private.pdf",
    pageNumber: 4,
  });
  assert.match(html, /<table border="1"/);
  assert.match(html, /xmlns:x="urn:schemas-microsoft-com:office:excel"/);
  assert.match(html, /mso-width-alt:\d+/);
  assert.match(html, /border:1px solid #b8cbe5/);
  assert.match(html, /<th[^>]*>Item<\/th>/);
  assert.match(html, /Valve &lt;A&gt;/);
  assert.doesNotMatch(html, /Sumber file|private\.pdf|Halaman/);
});

test("clipboard HTML preserves marked continuation line breaks inside a cell", () => {
  const html = serializeTablesForHtml({
    tables: [{
      headers: ["No.", "Description"],
      rows: [["194", 'BUTTERFLY VALVE 4"\n┗OFFER = BODY DETAILS']],
      row_continuations: [[{
        column_index: 1,
        text: "┗OFFER = BODY DETAILS",
        kind: "marked_continuation",
      }]],
    }],
  });
  assert.match(html, /BUTTERFLY VALVE 4&quot;<br>┗OFFER = BODY DETAILS/);
});


test("copy writes bordered HTML plus a plain TSV fallback", async () => {
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const originalClipboardItem = Object.getOwnPropertyDescriptor(globalThis, "ClipboardItem");
  let writtenItem;
  class TestClipboardItem {
    constructor(formats) { this.formats = formats; }
  }
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: { clipboard: { write: async ([item]) => { writtenItem = item; } } },
  });
  Object.defineProperty(globalThis, "ClipboardItem", {
    configurable: true,
    value: TestClipboardItem,
  });
  try {
    await copyTablesToClipboard({
      tables: [{ headers: ["No.", "Description"], rows: [["1", "Valve"]] }],
      sourceName: "internal.pdf",
      pageNumber: 2,
    });
    assert.deepEqual(Object.keys(writtenItem.formats).sort(), ["text/html", "text/plain"]);
    assert.match(await writtenItem.formats["text/html"].text(), /border:1px solid/);
    assert.match(await writtenItem.formats["text/plain"].text(), /^No\.\tDescription/);
    assert.doesNotMatch(await writtenItem.formats["text/plain"].text(), /internal\.pdf/);
  } finally {
    if (originalNavigator) Object.defineProperty(globalThis, "navigator", originalNavigator);
    else delete globalThis.navigator;
    if (originalClipboardItem) Object.defineProperty(globalThis, "ClipboardItem", originalClipboardItem);
    else delete globalThis.ClipboardItem;
  }
});

test("copy retries rich HTML through native selection before plain-text fallback", async () => {
  const originalNavigator = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const originalSelection = Object.getOwnPropertyDescriptor(globalThis, "getSelection");
  const originalClipboardItem = Object.getOwnPropertyDescriptor(globalThis, "ClipboardItem");
  let selectedHtml = "";
  let plainFallbackUsed = false;
  let selected = false;
  const selection = {
    removeAllRanges() {},
    addRange() { selected = true; },
  };
  const fakeDocument = {
    body: { append(container) { selectedHtml = container.innerHTML; } },
    createElement() {
      return {
        style: {},
        setAttribute() {},
        remove() {},
      };
    },
    createRange() { return { selectNodeContents() {} }; },
    execCommand(command) { return command === "copy" && selected; },
  };
  class TestClipboardItem { constructor() {} }
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: { clipboard: {
      write: async () => { throw new Error("HTML clipboard blocked"); },
      writeText: async () => { plainFallbackUsed = true; },
    } },
  });
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  Object.defineProperty(globalThis, "getSelection", { configurable: true, value: () => selection });
  Object.defineProperty(globalThis, "ClipboardItem", { configurable: true, value: TestClipboardItem });
  try {
    await copyTablesToClipboard({ tables: [{ headers: ["Description"], rows: [["Long description"]] }] });
    assert.match(selectedHtml, /Long description/);
    assert.match(selectedHtml, /mso-width-alt/);
    assert.equal(plainFallbackUsed, false);
  } finally {
    if (originalNavigator) Object.defineProperty(globalThis, "navigator", originalNavigator);
    else delete globalThis.navigator;
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
    if (originalSelection) Object.defineProperty(globalThis, "getSelection", originalSelection);
    else delete globalThis.getSelection;
    if (originalClipboardItem) Object.defineProperty(globalThis, "ClipboardItem", originalClipboardItem);
    else delete globalThis.ClipboardItem;
  }
});

test("copying several selected rows retains source ordering", () => {
  const selectedRows = selectedTableRows(rows, new Set([0, 2]));
  assert.deepEqual(selectedRows, [rows[0], rows[2]]);
});

test("copy all rows ignores filtering and viewport state", () => {
  assert.equal(filterTableRows(rows, "1001").length, 1);
  assert.deepEqual(selectedTableRows(rows, new Set([0, 1, 2])), rows);
  const tsv = serializeTablesForCopy({ tables: [{ headers: ["ID", "Description"], rows }] });
  for (const itemNumber of ["1001", "1002", "1003"]) assert.ok(tsv.includes(itemNumber));
});

test("a search filter preserves hidden selections and selections are table-local", () => {
  const docASelection = new Map([["1:1", new Set([0, 2])]]);
  const docBSelection = new Map([["1:1", new Set([1])]]);
  assert.deepEqual(filterTableRows(rows, "1001").map(({ index }) => index), [0]);
  assert.deepEqual(selectedTableRows(rows, docASelection.get("1:1")), [rows[0], rows[2]]);
  assert.deepEqual(selectedTableRows(rows, docBSelection.get("1:1")), [rows[1]]);
});

test("CSV and TSV serializers preserve delimiters, quotes, and newlines", () => {
  const quote = String.fromCharCode(34);
  const newline = String.fromCharCode(10);
  const value = `Valve, ${quote}A${quote}${newline}assembly`;
  const table = [{ headers: ["Description"], rows: [[value]] }];
  const csv = serializeTablesForCsv({ tables: table });
  const tsv = serializeTablesForCopy({ tables: table });
  const quoted = `${quote}Valve, ${quote}${quote}A${quote}${quote}${newline}assembly${quote}`;
  assert.ok(csv.includes(quoted));
  assert.ok(tsv.includes(quoted));
});

test("CSV keeps extracted table columns first, separates tables, and appends provenance", () => {
  const csv = serializeTablesForCsv({
    tables: [
      { headers: ["Item", "Description", "Qty"], rows: [["1", "Valve, stainless", "2"]], table_index: 1 },
      { headers: ["No.", "Name"], rows: [["A2", "Gasket"]], table_index: 2 },
    ],
    sourceName: "vendor.pdf",
    pageNumber: 4,
    extraColumns: ["Jenis halaman"],
    extraValues: () => ["Digital/native"],
  });
  const content = csv.slice(1);
  assert.match(content, /^Item,Description,Qty,Sumber file,Halaman,Tabel,Jenis halaman\r\n/);
  assert.match(content, /1,"Valve, stainless",2,vendor\.pdf,4,1,Digital\/native/);
  assert.match(content, /\r\n\r\nNo\.,Name,Sumber file,Halaman,Tabel,Jenis halaman/);
  assert.match(content, /A2,Gasket,vendor\.pdf,4,2,Digital\/native/);
});

test("CSV downloads include an Excel delimiter directive while retaining UTF-8 BOM", () => {
  const csv = "\uFEFFItem,Description\r\n1,Valve";
  assert.equal(addExcelCsvSeparatorDirective(csv), "\uFEFFsep=,\r\nItem,Description\r\n1,Valve");
  assert.equal(addExcelCsvSeparatorDirective(csv, false), csv);
});

test("document-form records are excluded from table exports", () => {
  const csv = serializeTablesForCsv({
    tables: [{
      layout_type: "document_form",
      table_role: "document_header",
      column_count: 3,
      rows: [["TO:", "OWNER", "DATE"]],
      form_rows: [[
        { column: 0, text: "TO:" },
        { column: 1, text: "MASTER & OWNER" },
        { column: 2, text: "DATE: 06/07/2026" },
      ]],
    }],
    includeSourceColumns: false,
  });
  assert.equal(csv, "");
});

test("rich clipboard excludes document forms and keeps the actual data table", () => {
  const html = serializeTablesForHtml({
    tables: [
      { layout_type: "document_form", table_role: "document_header", column_count: 2, rows: [["TO:", "Owner"]], form_rows: [[
        { column: 0, text: "TO:" }, { column: 1, text: "Owner" },
      ]] },
      { headers: ["No.", "Description", "Qty"], rows: [["1", "Valve", "2"]] },
    ],
  });
  assert.equal((html.match(/<table\b/g) ?? []).length, 1);
  assert.ok(!html.includes("TO:"));
  assert.ok(html.includes("Valve"));
  assert.doesNotMatch(html, /Kolom [1-3]/);
  assert.match(html, /<col width="\d+" style="width:\d+px;mso-width-source:userset;mso-width-alt:\d+;">/);
  assert.match(html, /<td width="\d+" style="[^"]*min-width:\d+px;mso-width-source:userset;/);
  assert.match(html, /table-layout:auto/);
  assert.doesNotMatch(html, /table-layout:fixed/);
});

test("rich clipboard gives long description columns practical content-based widths", () => {
  const html = serializeTablesForHtml({
    tables: [{
      headers: ["Line", "Description", "Unit price"],
      rows: [["1.00", "DETECTOR TUBES\nBENZENE #121L 10 PCS\tGASTEC 4 DAYS DELIVERY", "206.70"]],
    }],
  });
  const descriptionWidth = Number(html.match(/<td width="(\d+)" style="[^"]*">DETECTOR TUBES/)?.[1]);
  assert.ok(descriptionWidth >= 500, `expected a roomy description column, got ${descriptionWidth}px`);
  assert.match(html, />DETECTOR TUBES BENZENE #121L 10 PCS GASTEC 4 DAYS DELIVERY<\/td>/);
  assert.doesNotMatch(html, /<br>/);
  assert.match(html, /white-space:normal;word-break:normal;overflow-wrap:normal/);
});

test("Excel workbook export is a styled XLSX archive with borders, widths, and separate tables", () => {
  const workbook = buildXlsxWorkbook({
    tables: [
      { layout_type: "document_form", table_role: "document_header", column_count: 2, rows: [["TO:", "Owner"]], form_rows: [[
        { column: 0, text: "TO:" }, { column: 1, text: "Owner & Company" },
      ]] },
      { headers: ["No.", "Description", "Qty"], rows: [["001", "Valve <A>", "2"]] },
    ],
    includeSourceColumns: false,
  });
  const archiveText = new TextDecoder().decode(workbook);
  const view = new DataView(workbook.buffer, workbook.byteOffset, workbook.byteLength);
  assert.equal(view.getUint32(0, true), 0x04034b50);
  assert.equal(view.getUint32(workbook.byteLength - 22, true), 0x06054b50);
  assert.ok(archiveText.includes("[Content_Types].xml"));
  assert.ok(archiveText.includes("xl/worksheets/sheet1.xml"));
  assert.ok(archiveText.includes('<borders count="2">'));
  assert.ok(archiveText.includes('customWidth="1"'));
  assert.ok(!archiveText.includes("Owner &amp; Company"));
  assert.ok(archiveText.includes("Valve &lt;A&gt;"));
  assert.ok(!archiveText.includes("Kolom 1"));
});

test("source context is inserted under Description and included in copy and CSV without counting as an item", () => {
  const table = {
    headers: ["Item No.", "Description", "Qty", "Unit"],
    column_count: 4,
    context_rows: [
      { type: "section_context", text: "SPARE PARTS F. INCINERATOR" },
      { type: "section_context", text: "ATLAS 800 SL WS P, 403616, 025-6" },
    ],
    rows: [["57K4012", "FLAME CONTROL BOX", "1", "PC"]],
    row_count: 1,
  };
  assert.deepEqual(extractionTable.getTableContextRows(table, 4), [
    ["", "SPARE PARTS F. INCINERATOR", "", ""],
    ["", "ATLAS 800 SL WS P, 403616, 025-6", "", ""],
  ]);
  const tsv = serializeTablesForCopy({ tables: [table] });
  assert.match(tsv, /^Item No\.\tDescription\tQty\tUnit\r\n\tSPARE PARTS F\. INCINERATOR\t\t\r\n/);
  assert.match(tsv, /57K4012\tFLAME CONTROL BOX\t1\tPC/);
  const csv = serializeTablesForCsv({ tables: [table] });
  assert.match(csv, /SPARE PARTS F\. INCINERATOR/);
  assert.equal(table.row_count, 1);
});

test("multi-document work is bounded and one rejection does not stop other documents", async () => {
  const { runBounded } = concurrencyModule;
  let active = 0;
  let maxActive = 0;
  const results = await runBounded([1, 2, 3, 4, 5], 2, async (value) => {
    active += 1;
    maxActive = Math.max(maxActive, active);
    await new Promise((resolve) => setTimeout(resolve, value === 1 ? 12 : 2));
    active -= 1;
    if (value === 2) throw new Error("single document failed");
    return value * 2;
  });

  assert.equal(maxActive, 2);
  assert.deepEqual(results.map((result) => result.status), [
    "fulfilled", "rejected", "fulfilled", "fulfilled", "fulfilled",
  ]);
  assert.equal(results[4].value, 10);
});

test("per-document and overall progress use completed pages over known total pages", () => {
  assert.equal(progressModule.calculatePageProgress(5, 10).percentage, 50);
  assert.deepEqual(progressModule.aggregatePageProgress([
    { completed_pages: 3, total_pages: 4 },
    { completed_pages: 2, total_pages: 6 },
  ]), {
    counts_known: true,
    completed_pages: 5,
    total_pages: 10,
    percentage: 50,
    progress_mode: "completed_pages",
  });
});

test("overall percentage stays unavailable until every document page count is known", () => {
  assert.deepEqual(progressModule.aggregatePageProgress([
    { completed_pages: 2, total_pages: 4 },
    { completed_pages: 0, total_pages: 0 },
  ]), {
    counts_known: false,
    completed_pages: 2,
    total_pages: null,
    percentage: null,
    progress_mode: "completed_pages",
  });
});

test("completed document progress overrides a stale last polling percentage", () => {
  assert.equal(progressModule.getProgressPercentage({
    status: "completed", progress_percent: 93, completed_pages: 12, total_pages: 12,
  }), 100);
  assert.equal(progressModule.getProgressPercentage({
    status: "processing", progress_percent: 93, completed_pages: 12, total_pages: 12,
  }), 93);
  assert.equal(progressModule.aggregatePageProgress([
    { status: "completed", progress_percent: 93, completed_pages: 12, total_pages: 12 },
  ]).percentage, 100);
  assert.equal(progressModule.aggregatePageProgress([
    { status: "completed", progress_percent: 93, completed_pages: 12, total_pages: 12 },
    { status: "processing", progress_percent: 82, completed_pages: 4, total_pages: 8 },
  ]).percentage, 93);
});

test("elapsed timer displays seconds while running and freezes when processing ends", () => {
  const originalWindow = Object.getOwnPropertyDescriptor(globalThis, "window");
  const originalNow = Date.now;
  let now = 1_000;
  let tick;
  let cleared = false;
  const element = { textContent: "" };
  Date.now = () => now;
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: {
      setInterval(callback) { tick = callback; return 1; },
      clearInterval() { cleared = true; },
    },
  });
  try {
    const timer = elapsedTimerModule.createElapsedTimer(element);
    timer.start();
    now = 4_200;
    tick();
    assert.equal(element.textContent, "Durasi 00:03");
    timer.stop();
    assert.equal(cleared, true);
    now = 9_000;
    tick();
    assert.equal(element.textContent, "Durasi 00:03");
    timer.reset();
    assert.equal(element.textContent, "Durasi 00:00");
  } finally {
    Date.now = originalNow;
    if (originalWindow) Object.defineProperty(globalThis, "window", originalWindow);
    else delete globalThis.window;
  }
});

test("API client polls opaque page progress while preserving the extraction response", async () => {
  const originalFetch = globalThis.fetch;
  const progressEvents = [];
  const requestHeaders = [];
  const file = new Blob(["pdf"], { type: "application/pdf" });
  Object.defineProperty(file, "name", { value: "progress.pdf" });
  let progressUrl = "";
  let startUrl = "";
  let inspectUrl = "";
  let resultUrl = "";
  let progressCalls = 0;
  const requestOrder = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = String(input);
    requestHeaders.push(new Headers(options.headers ?? {}));
    requestOrder.push({ url, method: String(options.method || "GET").toUpperCase() });
    const json = (body, status = 200) => new Response(JSON.stringify(body), {
      status, headers: { "Content-Type": "application/json" },
    });
    if (url.endsWith("/start")) {
      startUrl = url;
      return json({
        phase: "starting", status: "waiting", completed_pages: 0, total_pages: null,
        current_page: null, failed_pages: 0, cache_hit: false,
      });
    }
    if (url.includes("/documents/inspect?") && options.method === "POST") {
      inspectUrl = url;
      return json({ job_id: "job", status: "queued", async: true }, 202);
    }
    if (url.includes("/documents/inspect/jobs/")) {
      resultUrl = url;
      return json({ pages: [{ page_number: 1 }], total_tables_detected: 1 });
    }
    progressUrl = url;
    progressCalls += 1;
    return json({
      phase: progressCalls > 1 ? "completed" : "extracting_page",
      status: progressCalls > 1 ? "completed" : "processing",
      completed_pages: progressCalls > 1 ? 2 : 1,
      total_pages: 2,
      current_page: 2,
      failed_pages: 0,
    });
  };
  try {
    const result = await apiModule.inspectPdfDocument(file, { onProgress: (event) => progressEvents.push(event) });
    assert.equal(result.total_tables_detected, 1);
    assert.match(startUrl, /\/documents\/inspect\/progress\/.+\/start$/);
    assert.match(inspectUrl, /progress_id=/);
    assert.match(inspectUrl, /async_job=true/);
    assert.match(progressUrl, /\/documents\/inspect\/progress\//);
    assert.match(resultUrl, /\/documents\/inspect\/jobs\/.+\/result$/);
    assert.ok(requestOrder.findIndex((item) => item.url === startUrl) < requestOrder.findIndex((item) => item.url === inspectUrl));
    assert.ok(requestOrder.findIndex((item) => item.url === progressUrl) < requestOrder.findIndex((item) => item.url === resultUrl));
    assert.ok(requestHeaders.every((headers) => !headers.has("Authorization")));
    assert.equal("getAuthStatus" in apiModule, false);
    const processingEvent = progressEvents.find((event) => event.completed_pages === 1);
    assert.equal(processingEvent.completed_pages, 1);
    assert.equal(processingEvent.total_pages, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("v2.23: API client hands over digital pages once, before the full result", async () => {
  const originalFetch = globalThis.fetch;
  const file = new Blob(["pdf"], { type: "application/pdf" });
  Object.defineProperty(file, "name", { value: "mixed.pdf" });
  let progressCalls = 0;
  let partialCalls = 0;
  const order = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = String(input);
    const json = (body, status = 200) => new Response(JSON.stringify(body), {
      status, headers: { "Content-Type": "application/json" },
    });
    if (url.endsWith("/start")) return json({ status: "waiting" });
    if (url.includes("/documents/inspect?") && options.method === "POST") return json({ status: "queued" }, 202);
    if (url.endsWith("/partial")) {
      partialCalls += 1;
      order.push("partial");
      return json({ partial: true, pages: [{ page_number: 1, table_extraction_status: "table_found" }] });
    }
    if (url.includes("/documents/inspect/jobs/")) {
      if ((options.method || "GET").toUpperCase() === "DELETE") return new Response(null, { status: 204 });
      order.push("result");
      return json({ pages: [{ page_number: 1 }, { page_number: 2 }] });
    }
    progressCalls += 1;
    const done = progressCalls > 4;
    return json({ status: done ? "completed" : "processing", phase: done ? "completed" : "ocr_inference", partial_ready: progressCalls >= 2 });
  };
  try {
    const partials = [];
    const result = await apiModule.inspectPdfDocument(file, { onPartial: (payload) => partials.push(payload) });
    assert.equal(result.pages.length, 2);
    assert.equal(partialCalls, 1);
    assert.equal(partials.length, 1);
    assert.equal(partials[0].pages[0].table_extraction_status, "table_found");
    assert.ok(order.indexOf("partial") < order.indexOf("result"));
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("API client surfaces the server's reason when a background job fails", async () => {
  const originalFetch = globalThis.fetch;
  const file = new Blob(["pdf"], { type: "application/pdf" });
  Object.defineProperty(file, "name", { value: "locked.pdf" });
  globalThis.fetch = async (input, options = {}) => {
    const url = String(input);
    const json = (body, status = 200) => new Response(JSON.stringify(body), {
      status, headers: { "Content-Type": "application/json" },
    });
    if (url.endsWith("/start")) return json({ status: "waiting" });
    if (url.includes("/documents/inspect?") && options.method === "POST") return json({ status: "queued" }, 202);
    if (url.includes("/documents/inspect/jobs/")) return json({ detail: "PDF dilindungi kata sandi dan belum dapat dibaca." }, 400);
    return json({ status: "failed", phase: "failed" });
  };
  try {
    await assert.rejects(apiModule.inspectPdfDocument(file), /kata sandi/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("progress polling follows the network: quick on fast links, gentle on slow ones", () => {
  const { nextPollDelay } = apiModule;
  const localhost = nextPollDelay({ elapsedMs: 1000, roundTripMs: 3 });
  const office = nextPollDelay({ elapsedMs: 1000, roundTripMs: 120 });
  const vpn = nextPollDelay({ elapsedMs: 1000, roundTripMs: 700 });
  assert.ok(localhost <= 400, `fast link polls quickly (${localhost} ms)`);
  assert.ok(office >= localhost && vpn > office, "slower round trips space the polls out");
  assert.ok(vpn >= 700 * 4 || vpn === 5000, "never more often than every few round trips");
  assert.equal(nextPollDelay({ elapsedMs: 1000, roundTripMs: 3, connection: { saveData: true } }), 3000);
  assert.equal(nextPollDelay({ elapsedMs: 1000, roundTripMs: 3, connection: { effectiveType: "3g" } }), 1500);
  assert.equal(nextPollDelay({ elapsedMs: 1000, roundTripMs: 3, phase: "queued" }), 2000);
  assert.ok(nextPollDelay({ elapsedMs: 60000, roundTripMs: 3 }) > localhost, "long jobs back off");
  assert.ok(nextPollDelay({ elapsedMs: 0, roundTripMs: 60000 }) <= 5000, "bounded");
});

test("API client waits out a brief network outage instead of failing the job", async () => {
  const originalFetch = globalThis.fetch;
  const file = new Blob(["pdf"], { type: "application/pdf" });
  Object.defineProperty(file, "name", { value: "flaky.pdf" });
  let progressCalls = 0;
  globalThis.fetch = async (input, options = {}) => {
    const url = String(input);
    const json = (body, status = 200) => new Response(JSON.stringify(body), {
      status, headers: { "Content-Type": "application/json" },
    });
    if (url.endsWith("/start")) return json({ status: "waiting" });
    if (url.includes("/documents/inspect?") && options.method === "POST") return json({ status: "queued" }, 202);
    if (url.includes("/documents/inspect/jobs/")) return json({ pages: [{ page_number: 1 }] });
    progressCalls += 1;
    if (progressCalls <= 2) throw new TypeError("Failed to fetch");
    if (progressCalls === 3) return json({ detail: "busy" }, 503);
    return json({ status: "completed", phase: "completed", queue_position: null });
  };
  try {
    const result = await apiModule.inspectPdfDocument(file);
    assert.equal(result.pages.length, 1);
    assert.equal(progressCalls, 4);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("API client still accepts a synchronous full result from an older backend", async () => {
  const originalFetch = globalThis.fetch;
  const file = new Blob(["pdf"], { type: "application/pdf" });
  Object.defineProperty(file, "name", { value: "legacy.pdf" });
  globalThis.fetch = async (input, options = {}) => {
    const url = String(input);
    const json = (body, status = 200) => new Response(JSON.stringify(body), {
      status, headers: { "Content-Type": "application/json" },
    });
    if (url.endsWith("/start")) return json({ status: "waiting" });
    if (url.includes("/documents/inspect?") && options.method === "POST") return json({ pages: [{ page_number: 1 }] });
    return json({ status: "processing" });
  };
  try {
    const result = await apiModule.inspectPdfDocument(file);
    assert.equal(result.pages.length, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("frontend HTML opens on the workspace without an application login gate", async () => {
  const html = await readFile(new URL("../frontend/index.html", import.meta.url), "utf8");
  const app = await readFile(new URL("../frontend/src/js/app.js", import.meta.url), "utf8");

  assert.match(html, /<div class="app-shell">/);
  assert.match(html, /<details class="table-export-menu">[\s\S]*?id="digital-export-button"[\s\S]*?id="digital-xlsx-button"[\s\S]*?<\/details>/);
  assert.match(html, /<details class="table-export-menu multi-export-menu">[\s\S]*?id="multi-export-button"[\s\S]*?id="multi-xlsx-export-button"[\s\S]*?<\/details>/);
  assert.doesNotMatch(html, /auth-gate|auth-form|logout-button|Password akses/);
  assert.match(app, /void setMode\("single"\)/);
  assert.doesNotMatch(app, /createAccessSession|validateAccessSession|initializeAccess/);
});


test("approved OCR correction updates the canonical table but preserves raw OCR evidence", () => {
  const table = {
    headers: ["DESCRIPTION"],
    rows: [["INVOlCE received"]],
    cell_ocr_data: [[{
      raw_text: "INVOlCE received",
      final_value: "INVOlCE received",
      confidence: 0.62,
    }]],
  };
  const cellResult = { row_index: 0, column_index: 0, raw_value: "INVOlCE received" };
  const suggestion = { original: "INVOlCE", suggestion: "INVOICE", start: 0, end: 7 };

  const outcome = applyOcrCorrectionSuggestion(table, cellResult, suggestion);

  assert.deepEqual(outcome, { applied: true, value: "INVOICE received" });
  assert.equal(table.rows[0][0], "INVOICE received");
  assert.equal(table.cell_ocr_data[0][0].raw_text, "INVOlCE received");
  assert.equal(table.cell_ocr_data[0][0].final_value, "INVOlCE received");
  assert.equal(table.cell_ocr_data[0][0].user_approved_correction, undefined);
  assert.deepEqual(table.manual_ocr_corrections[0], {
    row_index: 0,
    column_index: 0,
    original: "INVOlCE",
    suggestion: "INVOICE",
    start: 0,
    end: 7,
    source_value: "INVOlCE received",
    effective_value: "INVOICE received",
    approved: true,
  });
  assert.equal(table.manual_edits, true);
  assert.match(serializeTablesForCopy({ tables: [table] }), /INVOICE received/);
});

test("OCR correction refuses to modify a cell changed after evidence was captured", () => {
  const table = {
    headers: ["DESCRIPTION"],
    rows: [["Manually changed value"]],
    cell_ocr_data: [[{ raw_text: "INVOlCE", final_value: "INVOlCE" }]],
  };
  const outcome = applyOcrCorrectionSuggestion(
    table,
    { row_index: 0, column_index: 0, raw_value: "INVOlCE" },
    { original: "INVOlCE", suggestion: "INVOICE", start: 0, end: 7 },
  );
  assert.deepEqual(outcome, { applied: false, reason: "cell_changed_since_ocr" });
  assert.equal(table.rows[0][0], "Manually changed value");
});


test("source-positioned C/F financial summary is rendered below item rows without becoming an item", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const container = new FakeElement("div");
    renderDetectedTables({
      container,
      pageNumber: 1,
      tables: [{
        table_index: 1,
        source_page: 1,
        headers: ["Item", "Description", "Amount"],
        rows: [["1", "Part A", "960,000"]],
        row_count: 1,
        column_count: 3,
        financial_summary_items: [{ label: "C/F", value: "960,000", placement: "table_footer" }],
      }],
    });
    const all = [];
    const visit = (node) => { for (const child of node.children ?? []) { all.push(child); visit(child); } };
    visit(container);
    const summaryRow = all.find((node) => node.className === "table-financial-summary-row");
    assert.ok(summaryRow);
    assert.ok(all.some((node) => node.className === "table-financial-summary-label" && node.textContent === "C/F"));
    assert.ok(all.some((node) => node.className === "table-financial-summary-value is-numeric" && node.textContent === "960,000"));
    assert.equal(all.some((node) => node.className === "table-row-checkbox" && node.getAttribute("aria-label") === "Pilih baris 2"), false);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("v2.36: words a suggestion would replace are marked inside the cell", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const tableData = {
      table_index: 1, source_page: 2, headers: ["No", "Description"],
      rows: [["1", "Ordered trom catalog"], ["2", "Ordered from catalog"]],
      row_count: 2, column_count: 2,
    };
    const opened = [];
    const suggestions = {
      marksFor: (table, rowIndex, columnIndex) => (table === tableData && rowIndex === 0 && columnIndex === 1
        ? [{ start: 8, end: 12, original: "trom", suggestion: "from" }]
        : []),
      open: (mark) => opened.push(mark),
    };
    const container = new FakeElement("div");
    renderDetectedTables({ container, tables: [tableData], pageNumber: 2, suggestions });
    const all = [];
    const visit = (node) => { all.push(node); (node.children ?? []).forEach(visit); };
    visit(container);
    const marks = all.filter((node) => node.classList?.contains("suggestion-mark"));
    assert.equal(marks.length, 1);
    assert.equal(marks[0].textContent, "trom");
    assert.equal(marks[0].getAttribute("role"), "button");
    const cell = all.find((node) => node.tagName === "TD" && node.children.includes(marks[0]));
    assert.equal(cell.textContent, "Ordered trom catalog", "the cell still reads as its text");
    assert.equal(tableData.rows[0][1], "Ordered trom catalog", "nothing changes before Ganti");
    assert.equal(all.some((node) => node.className === "ocr-correction-section"), false, "the old per-table panel is gone");
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("v2.36: a stale mark (cell text changed) is not drawn", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeDocument = { createElement: (tagName) => new FakeElement(tagName) };
  Object.defineProperty(globalThis, "document", { configurable: true, value: fakeDocument });
  try {
    const tableData = { table_index: 1, headers: ["Description"], rows: [["Ordered from catalog"]], row_count: 1, column_count: 1 };
    const container = new FakeElement("div");
    renderDetectedTables({
      container, tables: [tableData], pageNumber: 1,
      suggestions: { marksFor: () => [{ start: 8, end: 12, original: "trom", suggestion: "from" }], open() {} },
    });
    const all = [];
    const visit = (node) => { all.push(node); (node.children ?? []).forEach(visit); };
    visit(container);
    assert.equal(all.filter((node) => node.classList?.contains("suggestion-mark")).length, 0);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("v2.36: an approved suggestion keeps where it came from", () => {
  const table = { headers: ["Description"], rows: [["Ordered trom catalog"]] };
  const outcome = applyOcrCorrectionSuggestion(
    table,
    { row_index: 0, column_index: 0, raw_value: "Ordered trom catalog" },
    { original: "trom", suggestion: "from", start: 8, end: 12, basis: "document" },
  );
  assert.deepEqual(outcome, { applied: true, value: "Ordered from catalog" });
  assert.equal(table.manual_ocr_corrections[0].basis, "document");
  assert.equal(table.manual_ocr_corrections[0].source_value, "Ordered trom catalog");
});

test("local Excel export types numbers per column without guessing ambiguous values", () => {
  const { numericColumnConvention, parseNumericCell } = extractionTable;
  assert.equal(numericColumnConvention(["1.250.000", "350.000", "95.000"]), "id");
  assert.equal(numericColumnConvention(["1,250.00", "350.50"]), "en");
  assert.equal(numericColumnConvention(["1.250", "2.500"]), null);
  assert.equal(numericColumnConvention(["0014", "0015"]), null);
  assert.equal(numericColumnConvention(["Rp 73.000.000", "Rp 52.450.000"]), "id");
  assert.deepEqual(parseNumericCell("1.250,50", "id"), { number: 1250.5, decimals: 2 });

  const bytes = buildXlsxWorkbook({
    tables: [{
      is_source_table: true, is_data_table: true, table_role: "line_items", layout_type: "item_table",
      headers: ["No", "Amount", "Kode"], rows: [["1", "1.375.000", "0014"], ["2", "150.000", "0015"]],
    }],
    includeSourceColumns: false,
  });
  const sheet = new TextDecoder().decode(bytes);
  assert.match(sheet, /<c r="B2" s="3"><v>1375000<\/v><\/c>/);
  assert.match(sheet, /<c r="C2" s="2" t="inlineStr"><is><t xml:space="preserve">0014<\/t>/);
});

test("ambiguous single-group numbers follow an unambiguous document convention", () => {
  const { numericColumnConvention, numericDocumentConvention } = extractionTable;
  assert.equal(numericDocumentConvention([["15.000.000"], ["10.000"]]), "id");
  assert.equal(numericDocumentConvention([["1.250.000"], ["12.50"]]), null);
  assert.equal(numericColumnConvention(["10.000", "20.000"], "id"), "id");
  assert.equal(numericColumnConvention(["10.000", "20.000"], null), null);
});


test("table names come from the document, then the columns, and can be renamed", () => {
  assert.deepEqual(getTableTitle({ table_title: "A. Tiket Berdasarkan Kategori", table_title_source: "document", headers: ["Kategori"] }),
    { text: "A. Tiket Berdasarkan Kategori", source: "document" });
  assert.deepEqual(getTableTitle({ table_title: "A. Daftar Barang", table_title_source: "continued", table_title_page: 3 }),
    { text: "A. Daftar Barang", source: "continued", page: 3 });
  assert.deepEqual(getTableTitle({ headers: ["No", "Kode", "Barang", "Qty", "Harga"] }),
    { text: "Kolom: No, Kode, Barang, Qty, …", source: "columns" });
  assert.deepEqual(getTableTitle({ headers: ["Kolom 1", ""] }), { text: "", source: "none" });
  assert.equal(getTableTitle({ table_title: "Printed", user_title: "  Nama   saya " }).text, "Nama saya");

  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  Object.defineProperty(globalThis, "document", { configurable: true, value: { createElement: (tag) => new FakeElement(tag) } });
  try {
    const container = new FakeElement("div");
    const table = {
      table_role: "line_items", is_source_table: true, headers: ["Kategori", "Masuk"],
      rows: [["Akses akun", "42"]], row_count: 1, column_count: 2,
      table_title: "A. Tiket Berdasarkan Kategori", table_title_source: "document",
    };
    renderDetectedTables({ container, pageNumber: 6, status: "table_found", tables: [table] });
    const section = container.children.find((node) => node.tagName === "SECTION");
    const title = section.children[0];
    assert.match(title.textContent, /Tabel 1 · A\. Tiket Berdasarkan Kategori · 1 baris · halaman 6/);
    assert.match(title.textContent, /dari dokumen/);
    const rename = title.children.find((node) => node.tagName === "BUTTON");
    rename.dispatch("click");
    const input = title.children.find((node) => node.tagName === "INPUT");
    assert.equal(input.value, "A. Tiket Berdasarkan Kategori");
    input.value = "Tiket per kategori";
    input.listeners.get("keydown")[0]({ key: "Enter", preventDefault() {} });
    assert.equal(table.user_title, "Tiket per kategori");
    assert.match(title.textContent, /Tabel 1 · Tiket per kategori/);
    assert.match(title.textContent, /diubah manual/);
    title.children.find((node) => node.tagName === "BUTTON").dispatch("click");
    const again = title.children.find((node) => node.tagName === "INPUT");
    again.value = "";
    again.listeners.get("keydown")[0]({ key: "Enter", preventDefault() {} });
    assert.equal(table.user_title, undefined);
    assert.match(title.textContent, /A\. Tiket Berdasarkan Kategori/);
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});

test("sheet names are Excel-safe, unique and never collide with the contents sheet", () => {
  const names = assignSheetNames(["Daftar Isi", "PO: 2026/11", "PO  2026 11", "", "x".repeat(40), "po 2026 11"]);
  assert.notEqual(names[0], "Daftar Isi");
  assert.equal(new Set(names.map((name) => name.toLowerCase())).size, names.length);
  for (const name of names) {
    assert.ok(name.length <= 31, name);
    assert.doesNotMatch(name, /[\[\]:*?/\\]/);
  }
});

const exportPages = [
  { page_number: 2, tables: [
    { table_role: "line_items", is_source_table: true, source_bbox: [10, 300, 90, 360], headers: ["Perangkat", "Jumlah"], rows: [["Laptop", "86"]], table_title: "B. Inventaris Perangkat", table_title_source: "document" },
    { table_role: "line_items", is_source_table: true, source_bbox: [10, 100, 90, 160], headers: ["Kategori", "Masuk"], rows: [["Akses akun", "42"], ["Email", "19"]], table_title: "A. Tiket", table_title_source: "document", user_title: "Tiket per kategori" },
  ] },
  { page_number: 1, tables: [{ table_role: "line_items", is_source_table: true, headers: ["No", "Kode"], rows: [["1", "LP-01"]] }] },
  { page_number: 3, tables: [], table_extraction_status: "no_table_detected" },
];

test("export everything: one sheet per page with tables, in page and reading order", () => {
  const book = buildExportBook({ mode: "pages", documents: [{ name: "laporan.pdf", pages: exportPages }] });
  assert.deepEqual(book.sheets.map((sheet) => sheet.name), ["Halaman 1", "Halaman 2"]);
  const page2 = book.sheets[1];
  assert.equal(page2.heading, "Halaman 2 — laporan.pdf");
  assert.deepEqual(page2.blocks.map((block) => block.title), ["Tabel 1 · Tiket per kategori", "Tabel 2 · B. Inventaris Perangkat"]);
  assert.match(page2.blocks[0].subtitle, /Halaman 2 · 2 baris · nama diubah manual/);
  assert.deepEqual(page2.blocks[0].header, ["Kategori", "Masuk"]);
  assert.deepEqual(page2.blocks[0].rows, [["Akses akun", "42"], ["Email", "19"]]);
  assert.match(book.sheets[0].blocks[0].title, /Kolom: No, Kode/);
  assert.deepEqual(book.contents.map((entry) => [entry.label, entry.sheet, entry.note]), [
    ["Halaman 1", "Halaman 1", ""], ["Halaman 2", "Halaman 2", ""], ["Halaman 3", null, "tidak ada tabel terdeteksi"],
  ]);
  const csv = serializeBookSheetCsv(page2);
  assert.match(csv, /^﻿sep=,\r\nHalaman 2 — laporan\.pdf\r\n/);
  assert.match(csv, /Tabel 1 · Tiket per kategori\r\nHalaman 2 · 2 baris · nama diubah manual\r\nKategori,Masuk\r\nAkses akun,42\r\nEmail,19/);
});

test("export everything (multi-document): one sheet per document named after the file", () => {
  const book = buildExportBook({ mode: "documents", documents: [
    { name: "PO-2026-1188.pdf", status: "completed", pages: exportPages },
    { name: "PO-2026-1188 (1).pdf", status: "completed", pages: [{ page_number: 1, tables: [] }] },
  ] });
  assert.deepEqual(book.sheets.map((sheet) => sheet.name), ["PO-2026-1188", "PO-2026-1188 (1)"]);
  assert.deepEqual(book.sheets[0].blocks.map((block) => block.title), [
    "Hal. 1 · Tabel 1 · Kolom: No, Kode",
    "Hal. 2 · Tabel 1 · Tiket per kategori",
    "Hal. 2 · Tabel 2 · B. Inventaris Perangkat",
  ]);
  assert.match(book.sheets[0].info, /3 halaman · 3 tabel · 4 baris/);
  assert.equal(book.sheets[1].blocks.length, 0);
  assert.match(book.sheets[1].info, /tidak ada tabel terdeteksi/);
  assert.equal(book.contents[0].label, "PO-2026-1188.pdf");
});

test("v2.34: selected rows are collected per table for the card's Salin and Ekspor menus", () => {
  const tables = [
    { table_role: "line_items", is_source_table: true, table_index: 1, headers: ["No", "Item"], rows: [["1", "A"], ["2", "B"], ["3", "C"]], row_count: 3, column_count: 2, source_bbox: [10, 10, 200, 60] },
    { table_role: "line_items", is_source_table: true, table_index: 2, headers: ["No", "Item"], rows: [["9", "Z"]], row_count: 1, column_count: 2, source_bbox: [10, 300, 200, 360] },
    { table_role: "document_metadata", is_source_table: false, table_index: 3, rows: [["x", "y"]] },
  ];
  const selectionState = new Map([["4:1", new Set([0, 2])], ["4:2", new Set()], ["5:1", new Set([1])]]);
  const picked = extractionTable.collectSelectedTables({ tables, pageNumber: 4, selectionState });
  assert.equal(picked.length, 1);
  assert.deepEqual(picked[0].rows, [["1", "A"], ["3", "C"]]);
  assert.equal(picked[0].row_count, 2);
  assert.equal(extractionTable.countSelectedRows({ tables, pageNumber: 4, selectionState }), 2);
  assert.equal(extractionTable.countSelectedRows({ tables, pageNumber: 5, selectionState }), 1);
  assert.equal(extractionTable.countSelectedRows({ tables, pageNumber: 4, selectionState: null }), 0);
});

test("v2.34: a cell's source box comes from its own geometry, else from its row", () => {
  const table = {
    cell_source_bboxes: [[[10, 20, 40, 30], "50 20 90 30"], [null, null]],
    row_source_bboxes: [[10, 20, 90, 30], [10, 32, 90, 42]],
  };
  assert.deepEqual(extractionTable.sourceBoxForCell(table, 0, 0), [10, 20, 40, 30]);
  assert.deepEqual(extractionTable.sourceBoxForCell(table, 0, 1), [50, 20, 90, 30]);
  assert.deepEqual(extractionTable.sourceBoxForCell(table, 1, 0), [10, 32, 90, 42]);
  assert.deepEqual(extractionTable.sourceBoxForCell(table, 1, null), [10, 32, 90, 42]);
  assert.equal(extractionTable.sourceBoxForCell(table, 5, 0), null);
  assert.equal(extractionTable.sourceBoxForCell({ row_source_bboxes: [[5, 5, 5, 9]] }, 0, 0), null);
});

test("v2.35: alignment is decided per column, so a column has one straight edge", () => {
  const rows = [
    ["16", "08.26", "19.28", "", "x"],
    ["17", "08.29", "18:59", "Izin Sakit", ""],
    ["18", "08.21", "20:28", "", "Mn"],
    ["19", "", "18:33", "Lembur", ""],
    ["20", "08.11", "-", "", ""],
  ];
  const numeric = extractionTable.numericColumnIndexes(rows, 5);
  assert.deepEqual([...numeric].sort(), [0, 1, 2]);
  // Mostly text: left-aligned even if one value is a number.
  assert.equal(extractionTable.numericColumnIndexes([["Rp 1.000"], ["Lihat lampiran"], ["Belum"]], 1).size, 0);
  // Dates line up like numbers.
  assert.equal(extractionTable.numericColumnIndexes([["15/12/2026"], ["16-12-26"]], 1).size, 1);
});

test("v2.35: a times column and its header are aligned together", () => {
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  Object.defineProperty(globalThis, "document", { configurable: true, value: { createElement: (tagName) => new FakeElement(tagName) } });
  try {
    const container = new FakeElement("div");
    renderDetectedTables({
      container,
      tables: [{
        table_role: "line_items", is_source_table: true, headers: ["Tgl", "Pulang", "Keterangan", "Paraf"],
        rows: [["16", "19.28", "", "✓"], ["17", "18:59", "Izin", ""], ["18", "20:28", "", "✓"]],
        row_count: 3, column_count: 4, signature_columns: [3],
      }],
      pageNumber: 1,
    });
    const all = [];
    const visit = (node) => { all.push(node); (node.children ?? []).forEach(visit); };
    visit(container);
    const column = (index) => all.filter((node) => ["TD", "TH"].includes(node.tagName)
      && (node.dataset?.columnIndex === String(index) || node.dataset?.sourceColumn === String(index)));
    for (const index of [0, 1]) {
      const cells = column(index);
      assert.equal(cells.length, 4);
      assert.ok(cells.every((cell) => cell.classList.contains("is-numeric")), `column ${index} is one right edge`);
    }
    assert.ok(column(2).every((cell) => !cell.classList.contains("is-numeric")));
    assert.ok(column(3).every((cell) => cell.classList.contains("cell-signature") && !cell.classList.contains("is-numeric")));
  } finally {
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument);
    else delete globalThis.document;
  }
});
