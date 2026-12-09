"""Non-destructive OCR correction suggestions for extracted table cells.

This module is deliberately framework-independent and stateless. It does not
change OCR text, extracted rows, or cell evidence. Callers may present the
returned suggestions to a user and persist only explicitly approved decisions.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any, Iterable, Mapping

from .local_dictionary import get_local_dictionary_domain_terms, get_local_dictionary_terms
from .hunspell_adapter import (
    get_hunspell_suggestions,
    is_hunspell_available,
    is_hunspell_word,
)
from .symspell_index import SymSpellIndex
from .word_evidence import document_dictionary_frequency, get_cell_evidence_rows

try:  # RapidFuzz is already an application dependency; keep a safe fallback.
    from rapidfuzz.fuzz import ratio as _rapidfuzz_ratio
except Exception:  # pragma: no cover - exercised only when dependency is absent
    _rapidfuzz_ratio = None


# The bundled bilingual vocabulary is maintained in local_dictionary.py.

# Columns where a lexical suggestion is unsafe without domain-specific evidence.
_PROTECTED_CONTEXTS = frozenset({
    "AMOUNT", "BALANCE", "CODE", "CURRENCY", "DATE", "DUE DATE", "ID",
    "IDENTIFIER", "INVOICE NO", "INVOICE NUMBER", "ITEM NO", "ITEM NUMBER",
    "MONEY", "NUMBER", "PART NO", "PART NUMBER", "PO", "PO NO", "PO NUMBER",
    "PRICE", "QTY", "Q'TY", "QUANTITY", "QUANTITY UNIT", "REFERENCE",
    "REF", "SERIAL", "SERIAL NO", "SERIAL NUMBER", "TAX", "TOTAL", "UNIT",
})

_WORD_RE = re.compile(r"(?u)\b[^\W\d_]{4,}\b")
_CONTEXT_NORMALIZE_RE = re.compile(r"[^A-Z0-9']+")


def _normalize_context(value: Any) -> str:
    return _CONTEXT_NORMALIZE_RE.sub(" ", str(value or "").upper()).strip()


def _is_protected_context(value: Any) -> bool:
    normalized = _normalize_context(value)
    if not normalized:
        return False
    compact = normalized.replace(" ", "")
    if normalized in _PROTECTED_CONTEXTS or compact in {
        item.replace(" ", "") for item in _PROTECTED_CONTEXTS
    }:
        return True
    # Catch semantic variants such as "Unit Price", "Part Code", and "Invoice ID".
    tokens = set(normalized.replace("'", " ").split())
    protected_tokens = {
        "CODE", "CURRENCY", "DATE", "IDENTIFIER", "NUMBER", "MONEY",
        "PRICE", "QTY", "QUANTITY", "SERIAL", "TOTAL", "UNIT", "AMOUNT",
        "REFERENCE", "REF",
    }
    return bool(tokens & protected_tokens)


@lru_cache(maxsize=24)
def _cached_symspell_index(terms: tuple[str, ...]) -> SymSpellIndex:
    return SymSpellIndex(terms, max_edit_distance=2)


def _similarity(left: str, right: str) -> float:
    if _rapidfuzz_ratio is not None:
        return float(_rapidfuzz_ratio(left, right))
    return SequenceMatcher(None, left, right).ratio() * 100.0


def _candidate_terms(
    dictionary_terms: Iterable[str] | None,
    *,
    dictionary_language: str = "auto",
    dictionary_domains: Iterable[str] | None = None,
) -> tuple[set[str], str]:
    if dictionary_terms is None:
        return (
            set(get_local_dictionary_terms(
                language=dictionary_language,
                domains=dictionary_domains,
            )),
            "builtin_local_dictionary",
        )
    terms = {
        str(term).strip().casefold()
        for term in dictionary_terms
        if isinstance(term, str) and str(term).strip().isalpha()
    }
    return terms, "provided_dictionary"


def suggest_ocr_corrections(
    raw_text: str,
    *,
    confidence: float | None = None,
    column_context: str | None = None,
    dictionary_terms: Iterable[str] | None = None,
    dictionary_language: str = "auto",
    dictionary_domains: Iterable[str] | None = None,
    accepted_corrections: Iterable[Mapping[str, Any]] | None = None,
    max_suggestions: int = 3,
    source_method: str = "rapidocr",
    document_term_frequency: Mapping[str, int] | None = None,
    page_number: int | None = None,
) -> list[dict[str, Any]]:
    """Return conservative token-level suggestions without applying changes.

    Only alphabetic words of at least four characters are considered. Numeric,
    mixed alphanumeric, identifier-like, and protected-column content is left
    untouched. Every returned item explicitly requires user approval.
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        return []
    if isinstance(max_suggestions, bool) or not isinstance(max_suggestions, int):
        raise TypeError("max_suggestions must be an integer")
    if max_suggestions < 1:
        return []
    if _is_protected_context(column_context):
        return []

    normalized_confidence: float | None
    try:
        normalized_confidence = float(confidence) if confidence is not None else None
    except (TypeError, ValueError):
        normalized_confidence = None
    if normalized_confidence is not None:
        if not 0.0 <= normalized_confidence <= 1.0:
            normalized_confidence = None
        elif normalized_confidence >= 0.94:
            return []

    terms, _dictionary_source = _candidate_terms(
        dictionary_terms,
        dictionary_language=dictionary_language,
        dictionary_domains=dictionary_domains,
    )
    # Keep request-provided terms and domain lexicon membership explicit so
    # candidate ranking can prefer contextual evidence without weakening the
    # raw character-similarity threshold. Hunspell-only neighbors remain valid
    # candidates, but must not tie a domain-supported word by default.
    domain_terms = (
        set(get_local_dictionary_domain_terms(
            language=dictionary_language, domains=dictionary_domains
        ))
        if dictionary_terms is None
        else set()
    )
    approved_rules = tuple(accepted_corrections or ())
    # A request-scoped dictionary is the highest-priority vocabulary source,
    # but Hunspell may still supply fallback candidates absent from that list.
    # Source tiers below ensure those fallback suggestions cannot displace a
    # sufficiently close explicit candidate or misreport its provenance.
    use_hunspell = is_hunspell_available(dictionary_language)
    if not terms and not approved_rules and not use_hunspell:
        return []

    # Lower OCR confidence permits a lower similarity threshold. When confidence
    # is unavailable, require a much stronger lexical match.
    source_method = str(source_method or "rapidocr").strip().lower()
    if normalized_confidence is None:
        minimum_score = 97.0 if source_method == "native_pdf" else 94.0
        minimum_margin = 7.0 if source_method == "native_pdf" else 5.0
    elif normalized_confidence < 0.70:
        minimum_score = 82.0
        minimum_margin = 4.0
    elif normalized_confidence < 0.85:
        minimum_score = 87.0
        minimum_margin = 4.0
    else:
        minimum_score = 91.0
        minimum_margin = 5.0

    suggestions: list[dict[str, Any]] = []
    normalized_current_context = _normalize_context(column_context)
    current_domains = {str(value).strip().lower() for value in (dictionary_domains or ())}
    document_frequency = document_term_frequency or {}
    candidate_index = _cached_symspell_index(tuple(sorted(terms))) if terms else None
    for match in _WORD_RE.finditer(raw_text):
        original = match.group(0)
        folded = original.casefold()
        # Hunspell lookup applies the selected language's .aff morphology rules,
        # so valid inflected forms are not mistaken for OCR spelling errors.
        if folded in terms or is_hunspell_word(folded, language=dictionary_language):
            continue

        learned_targets: set[str] = set()
        for rule in approved_rules:
            if not isinstance(rule, Mapping):
                continue
            rule_original = rule.get("original")
            rule_suggestion = rule.get("suggestion")
            if not isinstance(rule_original, str) or not isinstance(rule_suggestion, str):
                continue
            if (
                rule_original.casefold() != folded
                or not (2 <= len(rule_original) <= 64)
                or not (2 <= len(rule_suggestion) <= 64)
                or not rule_original.isalpha()
                or not rule_suggestion.isalpha()
                or rule_original.casefold() == rule_suggestion.casefold()
            ):
                continue
            rule_context = _normalize_context(rule.get("column_context"))
            # A learned rule is context-bound. Empty context only matches an
            # equally empty column context, avoiding accidental global rewrites.
            if rule_context != normalized_current_context:
                continue
            rule_language = str(rule.get("language") or "auto").lower()
            if dictionary_language != "auto" and rule_language not in {"auto", dictionary_language}:
                continue
            rule_domains = {str(value).strip().lower() for value in (rule.get("domains") or ())}
            if rule_domains and current_domains and not rule_domains.intersection(current_domains):
                continue
            learned_targets.add(rule_suggestion)

        if len(learned_targets) == 1:
            learned_target = next(iter(learned_targets))
            suggestions.append({
                "original": original,
                "suggestion": learned_target,
                "similarity": 1.0,
                "confidence": normalized_confidence,
                "start": match.start(),
                "end": match.end(),
                "dictionary_source": "user_approved_correction_library",
                "reason": "previously_user_approved_in_same_context",
                "source_method": source_method,
                "page_number": page_number,
                "requires_approval": True,
                "auto_applied": False,
            })
            if len(suggestions) >= max_suggestions:
                break
            continue
        if len(learned_targets) > 1:
            # Conflicting history must not pick a winner or surface a guessed
            # candidate for this token.
            continue

        # Avoid changing unusually short words or proper names with no strong evidence.
        # SymSpell-style deletion keys narrow the vocabulary before the more
        # expensive similarity ranking. This avoids scanning every dictionary
        # entry for every token as the bilingual vocabulary grows.
        # Short OCR tokens can contain two edit operations even when the
        # visual error is plausible (e.g. WIDGTT -> WIDGET). Native PDF text is
        # treated more conservatively because it has no OCR confidence signal.
        max_edit_distance = 1 if source_method == "native_pdf" else 2
        indexed_candidates = candidate_index.lookup(folded, max_edit_distance=max_edit_distance) if candidate_index else []
        hunspell_candidates = get_hunspell_suggestions(
            folded,
            language=dictionary_language,
            max_suggestions=16,
        ) if use_hunspell else ()

        # Keep each candidate's provenance. Comparing all sources in one flat
        # margin is unsafe: Hunspell may return valid but contextually unrelated
        # neighbors (for example INVOLVE beside invoice). Prefer the strongest
        # available evidence tier, while still requiring a strong raw spelling
        # match and rejecting ambiguity within that tier.
        candidate_sources: dict[str, str] = {}
        for term in indexed_candidates:
            if dictionary_terms is not None:
                candidate_sources[term] = "provided"
            elif term in domain_terms:
                candidate_sources[term] = "domain"
            else:
                candidate_sources[term] = "local"
        for term in hunspell_candidates:
            if term != folded and term not in candidate_sources:
                candidate_sources[term] = "hunspell"

        source_priority = {"hunspell": 0, "local": 1, "domain": 2, "provided": 3}
        ranked: list[dict[str, Any]] = []
        for term, candidate_source in candidate_sources.items():
            if term == folded:
                continue
            base_score = _similarity(folded, term)
            if base_score < minimum_score:
                continue
            repeat_count = max(0, int(document_frequency.get(term, 0)))
            repeat_bonus = min(2.0, max(0, repeat_count - 1) * 0.75)
            ranked.append({
                "term": term,
                "source": candidate_source,
                "priority": source_priority[candidate_source],
                "base_score": base_score,
                "repeat_count": repeat_count,
                "adjusted_score": base_score + repeat_bonus,
            })

        if not ranked:
            continue

        best_raw_score = max(item["base_score"] for item in ranked)
        # A contextual vocabulary entry may win a near-tie with a generic
        # spelling suggestion, but it cannot displace a materially better
        # character match. Keep this window small and independent of confidence.
        contextual_window = 2.0
        near_best = [
            item for item in ranked
            if item["base_score"] >= best_raw_score - contextual_window
        ]
        selected_priority = max(item["priority"] for item in near_best)
        selected_pool = [item for item in near_best if item["priority"] == selected_priority]
        selected_pool.sort(key=lambda item: (-item["adjusted_score"], -item["base_score"], item["term"]))
        winner = selected_pool[0]
        runner_up_score = selected_pool[1]["adjusted_score"] if len(selected_pool) > 1 else 0.0
        if len(selected_pool) > 1 and (winner["adjusted_score"] - runner_up_score) < minimum_margin:
            continue

        best_term = winner["term"]
        raw_score = winner["base_score"]
        repeat_count = winner["repeat_count"]
        selected_source = winner["source"]

        letters = [character for character in original if character.isalpha()]
        uppercase_count = sum(character.isupper() for character in letters)
        lowercase_count = sum(character.islower() for character in letters)
        if letters and uppercase_count > lowercase_count:
            proposed = best_term.upper()
        elif original.istitle():
            proposed = best_term.title()
        else:
            proposed = best_term

        suggestions.append({
            "original": original,
            "suggestion": proposed,
            "similarity": round(raw_score / 100.0, 4),
            "confidence": normalized_confidence,
            "source_method": source_method,
            "page_number": page_number,
            "supporting_evidence": {"document_repeat_count": repeat_count, "dictionary_domains": sorted(current_domains)},
            "start": match.start(),
            "end": match.end(),
            # Report the source of the selected winner, not every source that
            # happened to return unrelated alternatives. This preserves the
            # long-standing provided_dictionary contract while still making
            # Hunspell-only winners observable.
            "dictionary_source": (
                "provided_dictionary"
                if selected_source == "provided"
                else (
                    "hunspell+symspell+provided_dictionary"
                    if selected_source == "hunspell" and dictionary_terms is not None
                    else (
                        "hunspell+symspell+builtin_local_dictionary"
                        if selected_source == "hunspell" and terms
                        else "hunspell"
                    )
                )
                if selected_source == "hunspell"
                else "builtin_local_dictionary"
            ),
            "candidate_source_tier": selected_source,
            "reason": "possible_ocr_spelling_error",
            "requires_approval": True,
            "auto_applied": False,
        })
        if len(suggestions) >= max_suggestions:
            break
    return suggestions


def suggest_table_cell_corrections(
    table: Mapping[str, Any],
    *,
    column_contexts: list[str] | None = None,
    dictionary_terms: Iterable[str] | None = None,
    dictionary_language: str = "auto",
    dictionary_domains: Iterable[str] | None = None,
    accepted_corrections: Iterable[Mapping[str, Any]] | None = None,
    max_suggestions_per_cell: int = 3,
    document_term_frequency: Mapping[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Build suggestions from canonical word evidence or legacy OCR evidence.

    The function reads, but never mutates, raw source evidence or table values.
    Native PDF words are assigned the ``native_pdf`` source method and retain a
    null confidence; they use stricter lexical thresholds than OCR words.
    """
    if not isinstance(table, Mapping):
        return []
    evidence_rows = get_cell_evidence_rows(table)
    if not evidence_rows:
        return []
    if dictionary_terms is not None:
        dictionary_terms = tuple(dictionary_terms)
    terms, _dictionary_source = _candidate_terms(
        dictionary_terms,
        dictionary_language=dictionary_language,
        dictionary_domains=dictionary_domains,
    )
    document_frequency = document_dictionary_frequency(table, terms)
    if isinstance(document_term_frequency, Mapping):
        for token, count in document_term_frequency.items():
            if not isinstance(token, str) or token.casefold() not in terms:
                continue
            if isinstance(count, bool):
                continue
            try:
                normalized_count = max(0, min(10000, int(count)))
            except (TypeError, ValueError, OverflowError):
                continue
            document_frequency[token.casefold()] = max(document_frequency.get(token.casefold(), 0), normalized_count)
    headers = table.get("headers") if isinstance(table.get("headers"), list) else []
    results: list[dict[str, Any]] = []

    for row_index, evidence_row in enumerate(evidence_rows):
        if not isinstance(evidence_row, list):
            continue
        for column_index, evidence in enumerate(evidence_row):
            if not isinstance(evidence, Mapping):
                continue
            raw_text = evidence.get("raw_text")
            if not isinstance(raw_text, str) or not raw_text.strip():
                continue
            context = None
            if column_contexts and column_index < len(column_contexts):
                context = column_contexts[column_index]
            elif column_index < len(headers):
                context = str(headers[column_index])

            cell_suggestions: list[dict[str, Any]] = []
            words = evidence.get("words")
            word_items = words if isinstance(words, list) and words else []
            if not word_items:
                # Legacy cell evidence may contain only raw_text and a cell bbox.
                # Word offsets remain exact; bbox is explicitly cell-level.
                word_items = [
                    {"text": match.group(0), "confidence": evidence.get("confidence"),
                     "source_bbox": evidence.get("source_bbox"),
                     "source_method": evidence.get("source_method", "rapidocr"),
                     "page_number": evidence.get("page_number", table.get("source_page")),
                     "start": match.start(), "end": match.end()}
                    for match in _WORD_RE.finditer(raw_text)
                ]

            search_from = 0
            for word in word_items:
                if not isinstance(word, Mapping):
                    continue
                word_text = word.get("text")
                if not isinstance(word_text, str) or not word_text.strip():
                    continue
                word_position = word.get("start")
                word_end = word.get("end")
                if not isinstance(word_position, int) or not isinstance(word_end, int):
                    word_position = raw_text.find(word_text, search_from)
                    if word_position < 0:
                        word_position = raw_text.find(word_text)
                    word_end = word_position + len(word_text) if word_position >= 0 else -1
                word_confidence = word.get("confidence")
                if word_confidence is None:
                    word_confidence = evidence.get("confidence")
                source_method = str(word.get("source_method") or evidence.get("source_method") or "rapidocr")
                word_suggestions = suggest_ocr_corrections(
                    word_text,
                    confidence=word_confidence,
                    column_context=context,
                    dictionary_terms=dictionary_terms,
                    dictionary_language=dictionary_language,
                    dictionary_domains=dictionary_domains,
                    accepted_corrections=accepted_corrections,
                    max_suggestions=max_suggestions_per_cell,
                    source_method=source_method,
                    document_term_frequency=document_frequency,
                    page_number=word.get("page_number", evidence.get("page_number", table.get("source_page"))),
                )
                if word_position >= 0:
                    search_from = max(search_from, word_end)
                for suggestion in word_suggestions:
                    if word_position >= 0:
                        suggestion["start"] += word_position
                        suggestion["end"] += word_position
                    suggestion["source_bbox"] = word.get("source_bbox") or evidence.get("source_bbox")
                    suggestion["word_index"] = word.get("word_index")
                    cell_suggestions.append(suggestion)
                if len(cell_suggestions) >= max_suggestions_per_cell:
                    cell_suggestions = cell_suggestions[:max_suggestions_per_cell]
                    break

            if not cell_suggestions:
                continue
            results.append({
                "row_index": row_index,
                "column_index": column_index,
                "column_context": context,
                "raw_value": raw_text,
                "final_value": str(evidence.get("final_value", "")),
                "source_bbox": evidence.get("source_bbox"),
                "source_method": evidence.get("source_method", "rapidocr"),
                "page_number": evidence.get("page_number", table.get("source_page")),
                "cell_confidence": evidence.get("confidence"),
                "suggestions": cell_suggestions,
            })
    return results


__all__ = [
    "suggest_ocr_corrections",
    "suggest_table_cell_corrections",
]
