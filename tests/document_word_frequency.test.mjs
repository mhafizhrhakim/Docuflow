import test from "node:test";
import assert from "node:assert/strict";
import { buildDocumentWordFrequency } from "../frontend/src/js/document-word-frequency.js";

test("document word frequency combines native and OCR evidence without sending cell text", () => {
  const pages = [
    { tables: [{ cell_word_evidence: [[{
      raw_text: "INVOlCE description",
      words: [{ text: "INVOlCE" }, { text: "description" }],
    }]] }] },
    { tables: [{ cell_ocr_data: [[{
      raw_text: "invoice description delivery",
      words: [{ text: "invoice" }, { text: "description" }, { text: "delivery" }],
    }]] }] },
  ];

  assert.deepEqual(buildDocumentWordFrequency(pages), {
    description: 2,
    delivery: 1,
    invoice: 1,
    involce: 1,
  });
});

test("document frequency is bounded to 2000 normalized alphabetic tokens", () => {
  const toLetters = (value) => {
    let number = value;
    let suffix = "";
    do {
      suffix = String.fromCharCode(97 + (number % 26)) + suffix;
      number = Math.floor(number / 26);
    } while (number > 0);
    return `word${suffix}`;
  };
  const words = Array.from({ length: 2200 }, (_, index) => toLetters(index));
  const result = buildDocumentWordFrequency([{ tables: [{ cell_word_evidence: [[{
    words: words.map((text) => ({ text })),
  }]] }] }]);
  assert.ok(Object.keys(result).length <= 2000);
  assert.ok(Object.keys(result).every((token) => /^[a-z]+$/i.test(token)));
});
