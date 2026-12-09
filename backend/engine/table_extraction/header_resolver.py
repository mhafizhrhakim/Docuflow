"""Source-derived table header resolution primitives.

The functions in this module score candidate header rows from their shape and
neighboring data evidence. They do not depend on vendor names or fixed schemas.
"""
from __future__ import annotations

import re
from typing import Any

from .text_utils import (
    _MONEY_TOKEN_RE,
    _clean_cell,
    _is_item_identifier,
    _is_numeric_geometry_token,
    _is_numeric_token,
)

def _is_probable_column_header_line(line: dict[str, Any]) -> bool:
    """Reject page masthead/contact lines from OCR-derived table headers."""
    runs = line.get("runs", [])
    texts = [_clean_cell(run.get("text", "")) for run in runs]
    texts = [value for value in texts if value]
    if len(texts) < 2:
        return False

    combined = " ".join(texts)
    lowered = combined.casefold()
    # These markers identify contact or address bands, not column labels.
    if any(marker in lowered for marker in ("@", "email", "e-mail", "phone", "telephone", "fax", "http://", "https://")):
        return False
    if re.search(r"\b(?:ph|tel)\s*[:.]", lowered):
        return False
    if len(combined) > 90 or len(combined.split()) > 12:
        return False

    short_label_count = sum(
        1 for value in texts
        if len(value) <= 28 and re.search(r"[A-Za-zÀ-ž]", value)
    )
    return short_label_count >= 2


def _ocr_header_label_quality(line: dict[str, Any]) -> float:
    """Measure whether a candidate OCR baseline resembles column labels.

    Header candidates are ranked from their own text shape, not from document
    names or a vocabulary of invoice-specific terms. Compact labels are more
    plausible than person names, reference values, addresses, or prose.
    """
    runs = [run for run in line.get("runs", []) if _clean_cell(run.get("text", ""))]
    if len(runs) < 2:
        return 0.0
    plausible = 0
    for run in runs:
        text = re.sub(r"\s+", " ", _clean_cell(run.get("text", ""))).strip(" :_-|()")
        words = text.split()
        alpha = sum(character.isalpha() for character in text)
        digits = sum(character.isdigit() for character in text)
        if (
            text
            and alpha >= 2
            and len(text) <= 36
            and len(words) <= 5
            and digits <= max(2, alpha * 0.12)
        ):
            plausible += 1
    return plausible / len(runs)


def _header_cell_has_data_signature(value: str) -> bool:
    """Return whether a candidate header cell looks like a source data token."""
    text = _clean_cell(value).strip()
    if not text:
        return False
    if _is_numeric_geometry_token(text) or _MONEY_TOKEN_RE.search(text):
        return True
    if re.fullmatch(r"[()\-+−]?\d+(?:[.,]\d+)*(?:%|[A-Za-z]{1,3})?", text):
        return True
    return _is_item_identifier(text)


def _find_header_index(rows: list[list[str]]) -> int | None:
    """Find a source header using row shape and evidence in following rows.

    Three-or-more-column headers use the established compact-label test. A
    two-column header is accepted only when several following rows demonstrate
    a stable label/value pattern and the value lane contains measurable data.
    This avoids mistaking arbitrary two-cell prose for a header.
    """
    best_index: int | None = None
    best_score = 0.0
    for index, row in enumerate(rows[:10]):
        populated = [_clean_cell(cell) for cell in row if _clean_cell(cell)]
        if len(populated) == 2:
            if any(len(cell) > 36 for cell in populated):
                continue
            following = [
                candidate for candidate in rows[index + 1:index + 6]
                if len(candidate) >= 2 and _clean_cell(candidate[0]) and _clean_cell(candidate[1])
            ]
            if len(following) < 2:
                continue
            value_evidence = 0
            label_evidence = 0
            for candidate in following:
                label = _clean_cell(candidate[0])
                value = _clean_cell(candidate[1])
                if re.search(r"[A-Za-zÀ-ž]", label) and not _is_numeric_token(label):
                    label_evidence += 1
                if (
                    re.search(r"\d", value)
                    or _is_numeric_token(value)
                    or _MONEY_TOKEN_RE.search(value)
                    or re.search(r"\d\s*%", value)
                ):
                    value_evidence += 1
            if label_evidence < 2 or value_evidence < 2:
                continue
            if any(_header_cell_has_data_signature(cell) for cell in populated):
                continue
            score = 2.25 + min(label_evidence, value_evidence) * 0.20 - index * 0.15
            if score > best_score:
                best_index, best_score = index, score
            continue

        if len(populated) < 3:
            continue
        short_labels = sum(1 for cell in populated if len(cell) <= 20)
        numeric_cells = sum(1 for cell in populated if _header_cell_has_data_signature(cell))
        long_sentences = sum(1 for cell in populated if len(cell) > 45)
        # Header rows are normally spread across multiple columns, mostly short,
        # non-numeric labels. This is a shape test, not a list of known headers.
        if short_labels < 3 or numeric_cells > 0 or long_sentences > 0:
            continue
        score = short_labels + min(len(populated), 10) * 0.25 - index * 0.15
        if score > best_score:
            best_index, best_score = index, score
    return best_index


def _normalize_header_label(value: str) -> str:
    """Normalize a source header cell without introducing a fixed schema."""
    return re.sub(r"\s+", " ", _clean_cell(value)).strip(" _-:|")


def _is_header_like_run(run: dict[str, Any], *, ocr_page: bool = False) -> bool:
    text = _clean_cell(run.get("text", "")).strip(" _-:|•")
    if not text or not re.search(r"[A-Za-zÀ-ž]", text):
        return False
    if _MONEY_TOKEN_RE.search(text):
        return False
    # Short labels and multiword column titles are expected; sentence-sized
    # runs are more likely prose than a table header. OCR can combine adjacent
    # header cells into one run; allow a slightly longer run only on OCR pages,
    # where observed body lanes must still prove a valid split.
    if ocr_page:
        return len(text) <= 64 and len(text.split()) <= 10
    return len(text) <= 48 and len(text.split()) <= 6
