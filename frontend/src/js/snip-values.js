/**
 * v2.40 Snip: turning the words inside a box into a value, and reading
 * numbers and dates the way an auditor would type them into Excel.
 * No DOM here.
 */

/** Below this OCR confidence a value is marked yellow (as in validation.py). */
export const LOW_CONFIDENCE = 0.75;

function wordParts(word) {
  if (Array.isArray(word)) {
    const [text, x0, y0, x1, y1, confidence] = word;
    return { text: String(text ?? ""), box: [x0, y0, x1, y1].map(Number), confidence };
  }
  return {
    text: String(word?.text ?? ""),
    box: [word?.x0, word?.y0, word?.x1, word?.y1].map(Number),
    confidence: word?.confidence,
  };
}

/**
 * One line of words, left to right. OCR sometimes returns a number one
 * character at a time ("9", "8", "0", ",", ...); characters that touch are
 * joined without a space, so "980,000" stays one value.
 */
function joinLine(words) {
  let text = "";
  words.forEach((word, index) => {
    const value = word.text.trim();
    if (index === 0) {
      text = value;
      return;
    }
    const previous = words[index - 1];
    const height = Math.max(1, Math.min(previous.box[3] - previous.box[1], word.box[3] - word.box[1]));
    const gap = word.box[0] - previous.box[2];
    const single = previous.text.trim().length === 1 || value.length === 1;
    text += single && gap < height * 0.18 ? value : ` ${value}`;
  });
  return text;
}

/**
 * Tidy a snipped value: full-width characters from OCR become normal ones
 * ("￥" → "¥", "１" → "1"), and a label separator caught at the edge of the
 * box (": 14 Nov 2026") is dropped. A leading minus sign is kept.
 */
export function cleanSnippet(text) {
  return String(text ?? "")
    .replace(/[\uFF01-\uFF5E]/g, (character) => String.fromCharCode(character.charCodeAt(0) - 0xFEE0))
    .replace(/\uFFE5/g, "¥")
    .replace(/\u3000/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^[:;|•·]+\s*/, "")
    .replace(/\s*[:;|,]+$/, "")
    .trim();
}

/**
 * The text inside a box: words whose centre lies in it, line by line, left
 * to right. Lines are joined with a space, so an address over two lines
 * becomes one cell value.
 */
export function textInBox(words, bbox) {
  const [bx0, by0, bx1, by1] = (bbox ?? []).map(Number);
  if (![bx0, by0, bx1, by1].every(Number.isFinite)) return { text: "", confidence: null, bbox: null, words: 0 };
  const inside = (words ?? [])
    .map(wordParts)
    .filter(({ text, box }) => {
      if (!text.trim() || !box.every(Number.isFinite)) return false;
      const cx = (box[0] + box[2]) / 2;
      const cy = (box[1] + box[3]) / 2;
      return cx >= bx0 && cx <= bx1 && cy >= by0 && cy <= by1;
    });
  if (!inside.length) return { text: "", confidence: null, bbox: null, words: 0 };
  const heights = inside.map(({ box }) => box[3] - box[1]).sort((a, b) => a - b);
  const tolerance = Math.max(2, heights[Math.floor(heights.length / 2)] * 0.5);
  const lines = [];
  inside
    .sort((a, b) => (a.box[1] + a.box[3]) / 2 - (b.box[1] + b.box[3]) / 2)
    .forEach((word) => {
      const centre = (word.box[1] + word.box[3]) / 2;
      const line = lines.find((entry) => Math.abs(entry.centre - centre) <= tolerance);
      if (line) {
        line.words.push(word);
        line.centre = (line.centre * (line.words.length - 1) + centre) / line.words.length;
      } else {
        lines.push({ centre, words: [word] });
      }
    });
  const text = cleanSnippet(lines
    .sort((a, b) => a.centre - b.centre)
    .map((line) => joinLine(line.words.sort((a, b) => a.box[0] - b.box[0])))
    .join(" "));
  const scores = inside.map(({ confidence }) => Number(confidence)).filter((value) => Number.isFinite(value) && value >= 0 && value <= 1);
  return {
    text,
    confidence: scores.length ? Math.min(...scores) : null,
    bbox: [
      Math.min(...inside.map(({ box }) => box[0])),
      Math.min(...inside.map(({ box }) => box[1])),
      Math.max(...inside.map(({ box }) => box[2])),
      Math.max(...inside.map(({ box }) => box[3])),
    ].map((value) => Math.round(value * 10) / 10),
    words: inside.length,
  };
}

const CURRENCIES = [
  ["Rp", /^(?:rp\.?|idr)$/i],
  ["USD", /^(?:usd|us\$)$/i],
  ["SGD", /^(?:sgd|s\$)$/i],
  ["EUR", /^eur$/i],
  ["JPY", /^jpy$/i],
  ["$", /^\$$/],
  ["€", /^€$/],
  ["£", /^£$/],
  ["¥", /^[¥￥]$/],
];

/**
 * A number as printed ("¥ 800,000", "Rp 1.250.000,50", "(3,500)", "12%").
 * Returns { value, decimals, currency, percent } or null. Separators follow
 * the text: with both "." and "," the last one is the decimal mark; with one
 * kind only, groups of exactly three digits mean thousands.
 */
export function parseNumber(text) {
  let raw = String(text ?? "").trim();
  if (!raw) return null;
  let currency = "";
  const symbol = raw.match(/^(rp\.?|idr|usd|us\$|sgd|s\$|eur|jpy|[$€£¥￥])\s*/i) ?? raw.match(/\s*(rp\.?|idr|usd|sgd|eur|jpy|[$€£¥￥])$/i);
  if (symbol) {
    const found = CURRENCIES.find(([, pattern]) => pattern.test(symbol[1].trim()));
    currency = found ? found[0] : "";
    raw = raw.replace(symbol[0], "").trim();
  }
  let negative = false;
  if (/^\(.*\)$/.test(raw)) {
    negative = true;
    raw = raw.slice(1, -1).trim();
  }
  if (/^[-–−]/.test(raw)) {
    negative = true;
    raw = raw.replace(/^[-–−]\s*/, "");
  }
  if (/-$/.test(raw)) {
    negative = true;
    raw = raw.replace(/-$/, "");
  }
  let percent = false;
  if (/%$/.test(raw)) {
    percent = true;
    raw = raw.replace(/\s*%$/, "");
  }
  raw = raw.replace(/\s+/g, "");
  if (!/^\d[\d.,]*$/.test(raw) || /[.,]{2}/.test(raw) || /[.,]$/.test(raw)) return null;
  let integer = raw;
  let fraction = "";
  const lastDot = raw.lastIndexOf(".");
  const lastComma = raw.lastIndexOf(",");
  if (lastDot >= 0 && lastComma >= 0) {
    const decimalMark = lastDot > lastComma ? "." : ",";
    const groupMark = decimalMark === "." ? "," : ".";
    const parts = raw.split(decimalMark);
    if (parts.length !== 2) return null;
    integer = parts[0].split(groupMark).join("");
    fraction = parts[1];
    if (fraction.includes(groupMark)) return null;
  } else if (lastDot >= 0 || lastComma >= 0) {
    const mark = lastDot >= 0 ? "." : ",";
    const parts = raw.split(mark);
    const grouped = parts.length > 1 && parts.slice(1).every((part) => part.length === 3) && parts[0].length <= 3 && parts[0].length > 0;
    if (grouped) {
      integer = parts.join("");
    } else if (parts.length === 2) {
      integer = parts[0];
      fraction = parts[1];
    } else {
      return null;
    }
  }
  if (!/^\d+$/.test(integer) || (fraction && !/^\d+$/.test(fraction))) return null;
  // Excel keeps 15 significant digits; a longer "number" is an ID, kept as text.
  if ((integer.replace(/^0+/, "") + fraction).length > 15) return null;
  const value = Number(`${integer}${fraction ? `.${fraction}` : ""}`) * (negative ? -1 : 1);
  if (!Number.isFinite(value)) return null;
  return { value, decimals: fraction.length, currency, percent };
}

const MONTHS = {
  jan: 1, januari: 1, january: 1,
  feb: 2, februari: 2, february: 2, peb: 2, pebruari: 2,
  mar: 3, maret: 3, march: 3,
  apr: 4, april: 4,
  mei: 5, may: 5,
  jun: 6, juni: 6, june: 6,
  jul: 7, juli: 7, july: 7,
  agu: 8, agt: 8, agustus: 8, aug: 8, august: 8,
  sep: 9, sept: 9, september: 9,
  okt: 10, oktober: 10, oct: 10, october: 10,
  nov: 11, nopember: 11, november: 11,
  des: 12, desember: 12, dec: 12, december: 12,
};

function isoDate(year, month, day) {
  const y = Number(year) < 100 ? 2000 + Number(year) : Number(year);
  const date = new Date(Date.UTC(y, Number(month) - 1, Number(day)));
  if (date.getUTCFullYear() !== y || date.getUTCMonth() !== Number(month) - 1 || date.getUTCDate() !== Number(day)) return null;
  if (y < 1900 || y > 2200) return null;
  return `${String(y).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

/**
 * A date as printed: "3 Nov 2026", "14 November 2026", "Nov 3, 2026",
 * "14/11/2026" and "14-11-2026" (day first, as in Indonesia), "2026-11-14".
 * Returns "YYYY-MM-DD" or null.
 */
export function parseDate(text) {
  const raw = String(text ?? "").trim().replace(/^(?:date|tanggal|tgl\.?)\s*:?\s*/i, "").replace(/[,.]+$/, "");
  if (!raw) return null;
  let match = raw.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/);
  if (match) return isoDate(match[1], match[2], match[3]);
  match = raw.match(/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})$/);
  if (match) return isoDate(match[3], match[2], match[1]);
  match = raw.match(/^(\d{1,2})(?:st|nd|rd|th)?[\s-]+([A-Za-z]+)\.?,?[\s-]+(\d{2,4})$/);
  if (match && MONTHS[match[2].toLowerCase()]) return isoDate(match[3], MONTHS[match[2].toLowerCase()], match[1]);
  match = raw.match(/^([A-Za-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{2,4})$/);
  if (match && MONTHS[match[1].toLowerCase()]) return isoDate(match[3], MONTHS[match[1].toLowerCase()], match[2]);
  return null;
}

/** "number", "date" or "text" for a first value in a column whose type is not set. */
export function guessKind(text) {
  if (parseDate(text)) return "date";
  if (parseNumber(text)) return "number";
  return "text";
}

/**
 * How a value reads for its column kind: the number or ISO date it becomes
 * in Excel, or that it could not be read as one.
 */
export function readValue(text, kind) {
  if (kind === "number") {
    const number = parseNumber(text);
    return number ? { ok: true, number } : { ok: !String(text ?? "").trim(), number: null };
  }
  if (kind === "date") {
    const date = parseDate(text);
    return date ? { ok: true, date } : { ok: !String(text ?? "").trim(), date: null };
  }
  return { ok: true };
}

/** Short Indonesian description of how a value was read, for tooltips. */
export function describeReading(text, kind) {
  const reading = readValue(text, kind);
  if (kind === "number") {
    if (!reading.number) return String(text ?? "").trim() ? "Tidak terbaca sebagai angka" : "";
    const { value, currency, percent } = reading.number;
    return `Dibaca ${value}${percent ? "%" : ""}${currency ? ` (${currency})` : ""}`;
  }
  if (kind === "date") {
    if (!reading.date) return String(text ?? "").trim() ? "Tidak terbaca sebagai tanggal" : "";
    const [year, month, day] = reading.date.split("-");
    return `Dibaca ${Number(day)}-${Number(month)}-${year}`;
  }
  return "";
}
