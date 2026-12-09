"""Shared text and token primitives for table extraction.

These helpers are kept independent from the extraction pipeline so native and
OCR resolvers use exactly the same normalization and numeric evidence.
"""
from __future__ import annotations

import re
from typing import Any

_NUMERIC_TOKEN_RE = re.compile(r"^[()\-−+]?\d[\d,]*(?:\.\d+)?[)]?$")


_MONEY_TOKEN_RE = re.compile(
    # Accept common formatted money values with or without a decimal component.
    # Grouping separators or a decimal fraction help distinguish amounts from
    # dates, item IDs, and unformatted account numbers.
    # Locale forms: 1,234.56 (en) | 1.234,56 / 43.050.000 (id, de) |
    # 11 507,00 (Nordic/fr, needs decimals so two tight numbers are never
    # read as one) | 505,00 (comma decimals, exactly two digits).
    r"(?<![A-Za-z0-9/])(?:[$€£¥₹]\s*)?\(?-?(?:"
    r"\d{1,3}(?:,\d{3})+(?:\.\d{1,4})?"
    r"|\d{1,3}(?:\.\d{3})+(?:,\d{1,4})?"
    r"|\d{1,3}(?:[ \u00a0\u202f]\d{3})+[.,]\d{2}"
    r"|\d+\.\d{2,4}"
    r"|\d+,\d{2}(?!\d)"
    r")\)?(?![A-Za-z0-9/])"
)


_OCR_NUMERIC_EDGE_QUOTES = "'`‘’\"“”"


_OCR_NUMERIC_CONFUSABLES = str.maketrans({"S": "5", "s": "5", "O": "0", "o": "0"})


def _clean_cell(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _is_numeric_token(value: str) -> bool:
    return bool(_NUMERIC_TOKEN_RE.fullmatch(_clean_cell(value)))


def _ocr_numeric_recovery_candidate(value: Any) -> str | None:
    """Return an unambiguous numeric reading of common OCR character noise.

    This is deliberately limited to numeric-shaped cells: edge quote marks are
    ignored and S/O are mapped only when the resulting token is a valid number.
    Callers still need independent numeric-column evidence before applying it.
    """
    text = _clean_cell(value)
    normalized = text.strip(_OCR_NUMERIC_EDGE_QUOTES).translate(_OCR_NUMERIC_CONFUSABLES)
    if normalized == text or not re.search(r"\d", text):
        return None
    if not re.fullmatch(r"[0-9.,()+\-−]+", normalized) or not _is_numeric_token(normalized):
        return None
    return normalized


def _is_numeric_geometry_token(value: Any) -> bool:
    """Recognize OCR numeric tokens with harmless quote marks at their edges."""
    return _is_numeric_token(value) or _ocr_numeric_recovery_candidate(value) is not None


def _is_item_identifier(value: str) -> bool:
    """Recognize common compact row identifiers without assuming a schema."""
    value = _clean_cell(value).strip()
    if not value or len(value) > 16:
        return False
    patterns = (
        r"\(?\d+(?:[.,]\d+)?[.)]?",       # 1, 1), 1.00
        r"[A-Za-z][.)]?",                  # a, b), A.
        r"[A-Za-z]{1,4}[-_/]?\d+[A-Za-z0-9._/-]*",  # A-01, VLV100
        r"[A-Z0-9][A-Z0-9._/-]*\d[A-Z0-9._/-]*",    # compact codes with digits
    )
    return any(re.fullmatch(pattern, value) for pattern in patterns)
