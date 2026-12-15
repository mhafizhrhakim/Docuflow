import assert from "node:assert/strict";
import test from "node:test";

const {
  computeDocumentSuggestions,
  describeSuggestion,
  formatPageList,
  isPlausibleMisread,
  matchCase,
  pageNumbersOf,
  tokenizeCell,
} = await import(new URL("../frontend/src/js/document-suggestions.js", import.meta.url).href);

const scanPage = (pageNumber, tables) => ({ page_number: pageNumber, ocr_applied: true, tables });
const digitalPage = (pageNumber, tables) => ({ page_number: pageNumber, has_extractable_text: true, tables });
const itemTable = (descriptions, extra = {}) => ({
  headers: ["No", "Description", "Qty"],
  rows: descriptions.map((text, index) => [String(index + 1), text, "2"]),
  ...extra,
});

test("tokens keep their position in the cell", () => {
  assert.deepEqual(tokenizeCell("Ordered trom catalog, 1.250,00").map((t) => [t.text, t.start, t.end]), [
    ["Ordered", 0, 7], ["trom", 8, 12], ["catalog", 13, 20], [",", 20, 21], ["1.250,00", 22, 30],
  ]);
});

test("a word repeated across pages corrects its one misread copy", () => {
  const pages = [
    scanPage(1, [itemTable(Array(6).fill("Ordered from catalog"))]),
    scanPage(2, [itemTable(["Ordered trom catalog", "Ordered from catalog", "Ordered from catalog"])]),
  ];
  const { groups, marksFor } = computeDocumentSuggestions(pages);
  assert.equal(groups.length, 1);
  const [group] = groups;
  assert.equal(group.original, "trom");
  assert.equal(group.suggestion, "from");
  assert.deepEqual(group.occurrences.map((o) => [o.pageNumber, o.rowIndex, o.columnIndex, o.start, o.end]), [[2, 0, 1, 8, 12]]);
  assert.equal(marksFor(pages[1].tables[0], 0, 1).length, 1);
  assert.equal(marksFor(pages[1].tables[0], 1, 1).length, 0);
  assert.equal(describeSuggestion(group), 'Di kolom Description, "Ordered from catalog" tertulis 8 kali.');
});

test("numbers are never suggested, even when one differs from the rest", () => {
  const pages = [scanPage(1, [{
    headers: ["Description", "Unit price"],
    rows: [...Array(8).fill(["Valve", "12.50"]), ["Valve", "17.50"]],
  }])];
  assert.equal(computeDocumentSuggestions(pages).groups.length, 0);
});

test("a spelling written twice is treated as the document's own word", () => {
  const pages = [scanPage(1, [itemTable([...Array(12).fill("GALV. PIPE 1 INCH"), "GALVO PIPE 1 INCH", "GALVO PIPE 1 INCH"])])];
  assert.equal(computeDocumentSuggestions(pages).groups.length, 0);
});

test("support must be most of what is written in that spot", () => {
  // 4 of 7 = 57% "from": not clear enough.
  const pages = [scanPage(1, [itemTable([...Array(4).fill("Ordered from catalog"), ...Array(2).fill("Ordered via catalog"), "Ordered trom catalog"])])];
  assert.equal(computeDocumentSuggestions(pages).groups.length, 0);
});

test("only scan pages are corrected; digital pages still count as evidence", () => {
  const digital = digitalPage(1, [itemTable(Array(6).fill("Ordered from catalog"))]);
  const scan = scanPage(2, [itemTable(["Ordered trom catalog"])]);
  const { groups } = computeDocumentSuggestions([digital, scan]);
  assert.equal(groups.length, 1);
  assert.deepEqual(groups[0].occurrences.map((o) => o.pageNumber), [2]);
});

test("columns with different names are not compared", () => {
  const pages = [scanPage(1, [
    { headers: ["Description"], rows: Array(8).fill(["Ordered from catalog"]) },
    { headers: ["Remarks"], rows: [["Ordered trom catalog"]] },
  ])];
  assert.equal(computeDocumentSuggestions(pages).groups.length, 0);
});

test("signature columns are skipped", () => {
  const pages = [scanPage(1, [{
    headers: ["Name", "Paraf"],
    signature_columns: [1],
    rows: [...Array(8).fill(["Chief Officer", "✓"]), ["Chief Officer", "*"]],
  }])];
  assert.equal(computeDocumentSuggestions(pages).groups.length, 0);
});

test("punctuation is only swapped within its own family", () => {
  assert.equal(isPlausibleMisread(".", ","), true);
  assert.equal(isPlausibleMisread("“", '"'), true);
  assert.equal(isPlausibleMisread(".", "-"), false);
  assert.equal(isPlausibleMisread("x", ","), false);
  assert.equal(isPlausibleMisread("trom", "from"), true);
  assert.equal(isPlausibleMisread("MPA", "IMPA"), true);
  assert.equal(isPlausibleMisread("IMPORTED", "ASSORTED"), false);
  assert.equal(isPlausibleMisread("PIPE", "PIPA"), true);
  assert.equal(isPlausibleMisread("BOX", "BAG"), false);
});

test("a cell holding one word is its own value", () => {
  const pages = [scanPage(1, [{ headers: ["Item", "Unit"], rows: [...Array(10).fill(["Valve", "PIECES"]), ["Valve", "PIECE"]] }])];
  assert.equal(computeDocumentSuggestions(pages).groups.length, 0);
  assert.equal(isPlausibleMisread("PK", "PC"), false);
});

test("case follows the text being replaced", () => {
  assert.equal(matchCase("TROM", "from"), "FROM");
  assert.equal(matchCase("Trom", "from"), "From");
  assert.equal(matchCase("trom", "from"), "from");
  assert.equal(matchCase(".", ","), ",");
});

test("case variants of the same word support each other", () => {
  const pages = [scanPage(1, [itemTable([
    ...Array(3).fill("Ordered from catalog"), ...Array(3).fill("ORDERED FROM CATALOG"), "ORDERED TROM CATALOG",
  ])])];
  const { groups } = computeDocumentSuggestions(pages);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].occurrences[0].suggestion, "FROM");
});

test("ignored suggestions stay hidden for that cell", () => {
  const table = itemTable([...Array(6).fill("Ordered from catalog"), "Ordered trom catalog"]);
  table.manual_ignored_ocr_corrections = [{ row_index: 6, column_index: 1, original: "trom", suggestion: "from" }];
  assert.equal(computeDocumentSuggestions([scanPage(1, [table])]).groups.length, 0);
});

test("approved replacements from earlier documents are offered in the same column", () => {
  const pages = [scanPage(1, [itemTable(["Ordered trom catalog", "Spare parts"])])];
  const learnedRules = [{ original: "trom", suggestion: "from", column_context: "Description" }];
  const { groups } = computeDocumentSuggestions(pages, { learnedRules });
  assert.equal(groups.length, 1);
  assert.equal(groups[0].basis, "learned");
  assert.equal(describeSuggestion(groups[0]), "Kamu pernah menyetujui penggantian ini di kolom Description.");
  assert.equal(computeDocumentSuggestions(pages, { learnedRules: [{ ...learnedRules[0], column_context: "Remarks" }] }).groups.length, 0);
});

test("an approved replacement is not offered where the document keeps using the original", () => {
  const pages = [scanPage(1, [itemTable(Array(5).fill("GALV PIPE"))])];
  const learnedRules = [{ original: "GALV", suggestion: "GALVO", column_context: "Description" }];
  assert.equal(computeDocumentSuggestions(pages, { learnedRules }).groups.length, 0);
});

test("page lists are short", () => {
  assert.equal(formatPageList([2]), "hal. 2");
  assert.equal(formatPageList([2, 3]), "hal. 2, 3");
  assert.equal(formatPageList([2, 3, 4, 5, 8]), "hal. 2–5, 8");
  const pages = [scanPage(3, [itemTable([...Array(6).fill("Ordered from catalog"), "Ordered trom catalog"])])];
  assert.deepEqual(pageNumbersOf(computeDocumentSuggestions(pages).groups[0]), [3]);
});
