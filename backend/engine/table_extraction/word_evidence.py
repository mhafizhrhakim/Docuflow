"""Normalization helpers for source-positioned native and OCR word evidence."""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from typing import Any, Iterator

_TOKEN_RE = re.compile(r"(?u)\b[^\W\d_]{4,}\b")


def valid_bbox(value: Any) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        box = [float(item) for item in value]
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(item == item and abs(item) != float("inf") for item in box):
        return None
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return [round(item, 2) for item in box]


def get_cell_evidence_rows(table: Mapping[str, Any]) -> list[list[dict[str, Any]]]:
    """Prefer the canonical word-evidence field, retaining legacy OCR compatibility."""
    for key in ("cell_word_evidence", "cell_ocr_data"):
        rows = table.get(key)
        if isinstance(rows, list):
            return rows
    return []


def iter_table_words(table: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield normalized word records, preserving their source and cell indices."""
    page_number = table.get("source_page")
    table_index = table.get("table_index")
    for row_index, row in enumerate(get_cell_evidence_rows(table)):
        if not isinstance(row, list):
            continue
        for column_index, cell in enumerate(row):
            if not isinstance(cell, Mapping):
                continue
            words = cell.get("words")
            if isinstance(words, list) and words:
                for word_index, word in enumerate(words):
                    if not isinstance(word, Mapping):
                        continue
                    text = str(word.get("text") or "").strip()
                    if not text:
                        continue
                    yield {
                        "text": text,
                        "confidence": word.get("confidence", cell.get("confidence")),
                        "source_bbox": valid_bbox(word.get("source_bbox") or cell.get("source_bbox")),
                        "source_method": str(word.get("source_method") or cell.get("source_method") or "rapidocr"),
                        "page_number": word.get("page_number", cell.get("page_number", page_number)),
                        "row_index": row_index,
                        "column_index": column_index,
                        "word_index": word_index,
                        "raw_text": str(cell.get("raw_text") or ""),
                        "final_value": str(cell.get("final_value") or ""),
                        "cell_source_bbox": valid_bbox(cell.get("source_bbox")),
                    }
                continue

            raw_text = str(cell.get("raw_text") or "")
            for word_index, match in enumerate(_TOKEN_RE.finditer(raw_text)):
                yield {
                    "text": match.group(0),
                    "confidence": cell.get("confidence"),
                    "source_bbox": valid_bbox(cell.get("source_bbox")),
                    "source_method": str(cell.get("source_method") or "rapidocr"),
                    "page_number": cell.get("page_number", page_number),
                    "row_index": row_index,
                    "column_index": column_index,
                    "word_index": word_index,
                    "start": match.start(),
                    "end": match.end(),
                    "raw_text": raw_text,
                    "final_value": str(cell.get("final_value") or ""),
                    "cell_source_bbox": valid_bbox(cell.get("source_bbox")),
                }


def document_dictionary_frequency(table: Mapping[str, Any], dictionary_terms: set[str]) -> Counter[str]:
    """Count exact known terms elsewhere in this table as weak context evidence."""
    counts: Counter[str] = Counter()
    for item in iter_table_words(table):
        token = item["text"].casefold()
        if token in dictionary_terms:
            counts[token] += 1
    return counts


__all__ = ["document_dictionary_frequency", "get_cell_evidence_rows", "iter_table_words", "valid_bbox"]
