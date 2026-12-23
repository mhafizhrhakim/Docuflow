import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../frontend/src/js/extraction-table.js", import.meta.url), "utf8");
const correctionLibraryUrl = new URL("../frontend/src/js/correction-library.js", import.meta.url).href;
const resolvedSource = source.replaceAll('"./correction-library.js"', JSON.stringify(correctionLibraryUrl)).replaceAll('"./table-edit.js"', JSON.stringify(new URL("../frontend/src/js/table-edit.js", import.meta.url).href)).replaceAll('"./table-edit-menu.js"', JSON.stringify(new URL("../frontend/src/js/table-edit-menu.js", import.meta.url).href));
const module = await import(`data:text/javascript;base64,${Buffer.from(resolvedSource).toString("base64")}`);

test("row-linked item attributes are merged into their parent source cell", () => {
  const table = {
    column_count: 4,
    headers: ["No", "Qty", "Description", "Amount"],
    rows: [["1", "250", "Wiping Rags", "287,50"]],
    context_rows: [
      { type: "item_attribute_continuation", row_index: 0, column_index: 2, text: "Suppliers Ref: 232905", source_bbox: [120, 130, 240, 142] },
      { type: "item_attribute_continuation", row_index: 0, column_index: 2, text: "Type: White 100% cotton", source_bbox: [120, 146, 250, 158] },
    ],
  };
  assert.deepEqual(module.getTableDisplayRows(table, 4), [[
    "1", "250", "Wiping Rags\nSuppliers Ref: 232905\nType: White 100% cotton", "287,50",
  ]]);
  assert.equal(table.rows[0][2], "Wiping Rags", "canonical raw extraction row stays immutable");
  assert.deepEqual(module.getTableContextRows(table, 4), []);
});

test("post-table and unclassified page text are not rendered as table context", () => {
  const table = {
    column_count: 3,
    headers: ["No", "Description", "Amount"],
    rows: [["1", "Service", "100"]],
    context_rows: [
      { type: "post_table_context", text: "Please remit payment by bank transfer", source_bbox: [20, 220, 400, 240] },
      { type: "unclassified_context", text: "Page footer 2/30", source_bbox: [20, 750, 400, 765] },
      { type: "section_context", text: "Items without linked component", source_bbox: [20, 80, 400, 95] },
    ],
  };
  const context = module.getTableContextRows(table, 3);
  assert.equal(context.length, 1);
  assert.equal(context[0][1], "Items without linked component");
});

test("headerless parent context is placed by source cell geometry, not column zero", () => {
  const table = {
    column_count: 5,
    headers: ["", "", "", "", ""],
    rows: [
      ["a", "2 sets", "Main valve soft parts sets", "320,000", "640,000"],
      ["b", "2 sets", "Pilot valve soft parts sets", "160,000", "320,000"],
    ],
    cell_source_bboxes: [
      [[40, 200, 52, 212], [70, 200, 96, 212], [120, 200, 270, 212], [320, 200, 360, 212], [400, 200, 450, 212]],
      [[40, 240, 52, 252], [70, 240, 96, 252], [120, 240, 278, 252], [320, 240, 360, 252], [400, 240, 450, 252]],
    ],
    parent_item_context: {
      identifier: null,
      description: "Cargo Tank Safety Relief Valve Spares",
      source_bbox: [120, 150, 292, 160],
      column_index: 2,
    },
  };

  assert.deepEqual(module.getTableContextRows(table, 5), [
    ["", "", "Cargo Tank Safety Relief Valve Spares", "", ""],
  ]);
});

test("unclassified context without source-backed region type is not promoted to a table row", () => {
  const table = {
    column_count: 4,
    headers: ["", "", "", ""],
    rows: [["A", "X", "1", "2"]],
    context_rows: [{ type: "unclassified_context", text: "Text outside the physical table" }],
  };
  assert.deepEqual(module.getTableContextRows(table, 4), []);
});

test("parent context preserves multiline description details", () => {
  const table = {
    column_count: 5,
    headers: ["", "", "", "", ""],
    rows: [["a", "2 sets", "Main valve soft parts sets", "320,000", "640,000"]],
    cell_source_bboxes: [
      [[40, 300, 52, 312], [70, 300, 96, 312], [120, 300, 270, 312], [320, 300, 360, 312], [400, 300, 450, 312]],
    ],
    parent_item_context: {
      identifier: "1",
      description: "Cargo Tank Safety Relief Valve Spares",
      detail_lines: ["Model: PSL-MP21-264(B)", "Size: 6 x 8"],
      source_bbox: [40, 75, 292, 145],
      column_index: 2,
    },
  };
  const rows = module.getTableContextRows(table, 5);
  assert.equal(rows[0][2], "1) Cargo Tank Safety Relief Valve Spares\nModel: PSL-MP21-264(B)\nSize: 6 x 8");
});

test("column proportions follow source PDF geometry when source bounds are available", () => {
  const widths = module.getAdaptiveColumnWidths({
    headers: ["No", "Deskripsi Barang", "Qty", "Jumlah"],
    rows: [["1", "Jasa pengiriman antargudang", "12", "5.400.000"]],
    column_source_bounds: [[0, 36], [36, 276], [276, 326], [326, 406]],
  }, 4);
  assert.equal(widths.length, 4);
  assert.ok(widths.every((value) => Number.isFinite(value) && value > 0));
  assert.ok(widths[1] > widths[0] * 3, "the source-wide description column remains proportionally wider");
  assert.ok(widths[3] > widths[2], "the source amount column remains wider than the quantity column");
});

test("narrow source columns keep short words whole instead of letter-by-letter", async () => {
  const module = await import("../frontend/src/js/extraction-table.js");
  const minimum = module.getMinimumColumnPixels({
    headers: ["Line", "Unit", "Description"],
    rows: [["1.00", "PCK", "DETECTOR TUBES BENZENE #121L 10 PCS GASTEC"]],
  }, 3);
  assert.ok(minimum[1] >= 4 * 7.2 + 24, "the 'Unit' header fits on one line");
  assert.ok(minimum[2] <= 16 * 7.6 + 24, "long text is capped and wraps instead of widening forever");
});

test("context rows between items keep their source position", async () => {
  const module = await import("../frontend/src/js/extraction-table.js");
  const table = { row_source_bboxes: [[40, 100, 500, 120], [40, 120, 500, 140], [40, 160, 500, 180]] };
  assert.equal(module.contextRowPosition(table, [60, 143, 400, 155]), 2, "struck-out line sits above the third row");
  assert.equal(module.contextRowPosition(table, [60, 80, 400, 92]), 0, "heading above the table stays on top");
  assert.equal(module.contextRowPosition(table, null), 0, "no geometry keeps the old top placement");
});


test("only short identifier columns are code columns; descriptions with numbers keep wrapping", async () => {
  const module = await import("../frontend/src/js/extraction-table.js");
  const rows = [
    ["1.00", "7500999", "DETECTOR TUBES BENZENE #121L 10 PCS GASTEC"],
    ["2.00", "IMPA 990051", "DETECTOR TUBES CARBON DIOXIDE #4H 10 PCS GASTEC"],
    ["3.00", "811289-B", "GAS DETECTION TUBE MERCAPTANS,70LN"],
  ];
  const codes = module.detectCodeColumns(rows, 3);
  assert.ok(codes.has(1), "short identifiers stay on one line");
  assert.ok(!codes.has(2), "multi-word description is not a code column");
});

test("Excel typing: 500,000 next to 1,250,000 is English thousands; 11 507,00 is a number", async () => {
  const module = await import("../frontend/src/js/extraction-table.js");
  assert.equal(module.numericColumnConvention(["1,250,000", "1,800,000", "500,000"]), "en");
  assert.equal(module.numericColumnConvention(["11 002,00", "0,00", "505,00"]), "id");
});

test("multi-line source cells stay in one Excel cell when pasted", async () => {
  const module = await import("../frontend/src/js/extraction-table.js");
  const html = module.serializeTablesForHtml({ tables: [{
    headers: ["QUOTATION TO", "QUOTE DETAILS"], multiline_cells: true,
    rows: [["PT CAKRAWALA MARITIM\nVessel: MV ARUNIKA", "Issue date: 10 November 2026\nValid until: 24 November 2026"]],
  }] });
  assert.match(html, /PT CAKRAWALA MARITIM<br style="mso-data-placement:same-cell">Vessel: MV ARUNIKA/);
});

test("a section banner across the table is rendered full width, not in the first column", async () => {
  const module = await import("../frontend/src/js/extraction-table.js");
  const table = { source_bbox: [11, 628, 583, 746] };
  assert.equal(module.spansMostOfTable(table, [11, 686, 583, 703]), true);
  assert.equal(module.spansMostOfTable(table, [15, 691, 120, 699]), false);
});

test("section heading printed from the left edge spans the table; uncertain context is marked", () => {
  const table = {
    column_count: 4,
    source_bbox: [80, 200, 560, 400],
    headers: ["L.no", "Qty", "Description", "Total"],
    rows: [["1", "300", "Wiping Rags", "0.00"], ["2", "2", "Hoist chain", "0.00"]],
    cell_source_bboxes: [
      [[80, 230, 130, 240], [130, 230, 195, 240], [195, 230, 500, 240], [500, 230, 560, 240]],
      [[80, 270, 130, 280], [130, 270, 195, 280], [195, 270, 500, 280], [500, 270, 560, 280]],
    ],
    row_source_bboxes: [[80, 230, 560, 240], [80, 270, 560, 280]],
    context_rows: [
      { type: "possible_section_heading", text: "Chain Hoists Spur-gear", source_bbox: [82, 250, 190, 262] },
      { type: "possible_section_heading", text: "Box 12.50", source_bbox: [300, 290, 360, 300], review_required: true },
    ],
  };
  const rows = module.getTableContextRows(table, 4);
  const heading = rows.find((row) => row[0] === "Chain Hoists Spur-gear");
  assert.ok(heading && heading.__fullWidth, "left-edge heading is a full-width row");
  const uncertain = rows.find((row) => row.includes("Box 12.50"));
  assert.ok(uncertain && uncertain.__review, "uncertain context row carries the review mark");
  assert.equal(module.startsInFirstColumn(table, [300, 290, 360, 300]), false);
});

test("a parent heading that repeats one of the table's own items is not shown", () => {
  const table = {
    column_count: 4,
    headers: ["No", "Code", "Description", "Amount"],
    rows: [
      ["1", "99000000012", "PAIL GALVANISED 12LTR, Ordered from catalog", "19.20"],
      ["2", "99000000027", "HULL SURVEY KIT", "4.50"],
    ],
    parent_item_context: {
      identifier: "99000000012",
      identifier_column_index: 1,
      description: "PAIL GALVANISED 12LTR,",
      detail_lines: ["Ordered from catalog"],
      source_bbox: [62, 240, 257, 276],
      column_index: 2,
    },
  };
  assert.deepEqual(module.getTableContextRows(table, 4), []);
  table.parent_item_context = { ...table.parent_item_context, identifier: null };
  assert.deepEqual(module.getTableContextRows(table, 4), []);
  table.parent_item_context = { identifier: "4", identifier_column_index: 0, description: "DECK STORES GROUP", column_index: 2, source_bbox: [40, 150, 250, 160] };
  assert.equal(module.getTableContextRows(table, 4).length, 1, "a real group heading is still shown");
});

test("values that look like spreadsheet formulas are exported as text", () => {
  assert.equal(module.neutralizeSpreadsheetFormula('=HYPERLINK("http://x","klik")'), `'=HYPERLINK("http://x","klik")`);
  assert.equal(module.neutralizeSpreadsheetFormula("+62 812 0000 1111"), "'+62 812 0000 1111");
  assert.equal(module.neutralizeSpreadsheetFormula("@SUM(1+1)"), "'@SUM(1+1)");
  assert.equal(module.neutralizeSpreadsheetFormula("-Diskon"), "'-Diskon");
  assert.equal(module.neutralizeSpreadsheetFormula("-5.00"), "-5.00");
  assert.equal(module.neutralizeSpreadsheetFormula("-1.250,50"), "-1.250,50");
  assert.equal(module.neutralizeSpreadsheetFormula("-"), "-");
  assert.equal(module.neutralizeSpreadsheetFormula("PAIL 12LTR"), "PAIL 12LTR");
  const csv = module.serializeTablesForCsv({
    tables: [{ headers: ["No", "Description", "Amount"], rows: [["1", "=1+1", "-5.00"]] }],
    sourceName: "x.pdf", pageNumber: 1, includeSourceColumns: false,
  });
  assert.ok(csv.includes("'=1+1"), csv);
  assert.ok(csv.includes("-5.00"));
});

test("values Excel would change on paste are marked as text in the HTML copy", () => {
  assert.equal(module.keepAsTextInExcel("0520700"), true);
  assert.equal(module.keepAsTextInExcel("12345678".repeat(2)), true); // 16 digits
  assert.equal(module.keepAsTextInExcel("1/2"), true);
  assert.equal(module.keepAsTextInExcel("=1+1"), true);
  assert.equal(module.keepAsTextInExcel("1441745"), false);
  assert.equal(module.keepAsTextInExcel("12.50"), false);
  assert.equal(module.keepAsTextInExcel("PAIL 12LTR"), false);
  const html = module.serializeTablesForHtml({
    tables: [{ headers: ["Code", "Qty"], rows: [["0520700", "12"]] }], sourceName: "x.pdf", pageNumber: 1,
  });
  assert.ok(html.includes("mso-number-format:'\\@';"), html.slice(0, 400));
});
