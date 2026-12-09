"""Small, deterministic SymSpell-style index for offline OCR candidates.

The implementation stores deletion keys, then verifies candidates with an
exact Levenshtein distance check. It has no external service or mutable global
state; callers may cache instances by immutable vocabulary version.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable


def deletion_variants(value: str, max_distance: int = 2) -> set[str]:
    """Return the value and all unique strings formed by up to N deletions."""
    if not isinstance(value, str):
        return set()
    value = value.casefold()
    if not value:
        return {""}
    try:
        distance = max(0, min(3, int(max_distance)))
    except (TypeError, ValueError):
        distance = 2
    variants = {value}
    frontier = {value}
    for _ in range(distance):
        next_frontier: set[str] = set()
        for item in frontier:
            for index in range(len(item)):
                candidate = item[:index] + item[index + 1:]
                if candidate not in variants:
                    variants.add(candidate)
                    next_frontier.add(candidate)
        frontier = next_frontier
        if not frontier:
            break
    return variants


def levenshtein_distance(left: str, right: str, limit: int | None = None) -> int:
    """Compute Levenshtein distance with an optional early-abort bound."""
    left = left.casefold()
    right = right.casefold()
    if left == right:
        return 0
    if limit is not None and abs(len(left) - len(right)) > limit:
        return limit + 1
    if len(left) > len(right):
        left, right = right, left
    previous = list(range(len(left) + 1))
    for row_index, right_char in enumerate(right, start=1):
        current = [row_index]
        row_minimum = row_index
        for column_index, left_char in enumerate(left, start=1):
            cost = 0 if left_char == right_char else 1
            value = min(
                current[column_index - 1] + 1,
                previous[column_index] + 1,
                previous[column_index - 1] + cost,
            )
            current.append(value)
            row_minimum = min(row_minimum, value)
        if limit is not None and row_minimum > limit:
            return limit + 1
        previous = current
    return previous[-1]


class SymSpellIndex:
    """Immutable deletion-key index for a vocabulary."""

    def __init__(self, terms: Iterable[str], *, max_edit_distance: int = 2):
        self.max_edit_distance = max(0, min(3, int(max_edit_distance)))
        normalized = {
            term.strip().casefold()
            for term in terms
            if isinstance(term, str) and term.strip().isalpha() and len(term.strip()) >= 4
        }
        self.terms = tuple(sorted(normalized))
        index: dict[str, set[str]] = defaultdict(set)
        for term in self.terms:
            for key in deletion_variants(term, self.max_edit_distance):
                index[key].add(term)
        self._index = {key: frozenset(values) for key, values in index.items()}

    def lookup(self, token: str, *, max_edit_distance: int | None = None) -> list[str]:
        query = str(token or "").strip().casefold()
        if not query:
            return []
        limit = self.max_edit_distance if max_edit_distance is None else max(0, min(3, int(max_edit_distance)))
        if len(query) < 4:
            return []
        candidate_terms: set[str] = set()
        for key in deletion_variants(query, limit):
            candidate_terms.update(self._index.get(key, ()))
        verified = [
            term for term in candidate_terms
            if levenshtein_distance(query, term, limit) <= limit
        ]
        return sorted(verified, key=lambda term: (levenshtein_distance(query, term, limit), term))


__all__ = ["SymSpellIndex", "deletion_variants", "levenshtein_distance"]
