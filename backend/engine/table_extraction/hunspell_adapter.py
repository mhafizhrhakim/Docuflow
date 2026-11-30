"""Offline Hunspell dictionary adapter for DocuFlow.

The adapter loads bundled/downloaded Hunspell .aff/.dic pairs through Spylls,
a pure-Python implementation. Dictionary objects are process-cached and are
read-only after construction. If Spylls or its dictionary payloads are missing,
the correction engine degrades explicitly to the project's curated vocabulary.

Spylls implements Hunspell lookup and suggestions, including affix expansion;
it does not expose full morphological analysis and does not implement every
rare Hunspell directive. See docs/hunspell-dictionaries.md for that boundary.
"""
from __future__ import annotations

from functools import lru_cache
import threading
import importlib.metadata
import logging
from pathlib import Path
from typing import Any, Iterable

_LOGGER = logging.getLogger(__name__)
_DICTIONARY_ROOT = Path(__file__).resolve().parent / "dictionaries"
_LOCALES = ("id_ID", "en_US", "en_GB")
_LANGUAGE_LOCALES = {
    "auto": _LOCALES,
    "both": _LOCALES,
    "id": ("id_ID",),
    "indonesian": ("id_ID",),
    "indonesia": ("id_ID",),
    "ind": ("id_ID",),
    "en": ("en_US", "en_GB"),
    "english": ("en_US", "en_GB"),
    "eng": ("en_US", "en_GB"),
    "en_us": ("en_US",),
    "en-gb": ("en_GB",),
    "en_gb": ("en_GB",),
}


def _normalize_language(language: str | None) -> str:
    if language is None:
        return "auto"
    if not isinstance(language, str):
        raise TypeError("language must be a string")
    normalized = language.strip().casefold()
    if normalized not in _LANGUAGE_LOCALES:
        raise ValueError("language must be one of: auto, en, id")
    return normalized


def _locale_prefix(locale: str) -> Path:
    folder = "id" if locale == "id_ID" else "en"
    return _DICTIONARY_ROOT / folder / locale


def _dictionary_files_present(locale: str) -> bool:
    prefix = _locale_prefix(locale)
    return prefix.with_suffix(".aff").is_file() and prefix.with_suffix(".dic").is_file()


_LOAD_LOCK = threading.Lock()


def _load_dictionary(locale: str) -> Any | None:
    """Load a single read-only dictionary once per worker process.

    Serialised so a request arriving while start-up warm-up is still loading
    waits for that load instead of starting a second multi-second load.
    """
    with _LOAD_LOCK:
        return _load_dictionary_once(locale)


@lru_cache(maxsize=3)
def _load_dictionary_once(locale: str) -> Any | None:
    prefix = _locale_prefix(locale)
    if not _dictionary_files_present(locale):
        return None
    try:
        from spylls.hunspell import Dictionary
    except ImportError:
        return None

    try:
        return Dictionary.from_files(str(prefix))
    except Exception as exc:  # malformed/unsupported upstream dictionary
        _LOGGER.exception("Unable to load Hunspell dictionary locale=%s: %s", locale, type(exc).__name__)
        return None


def _selected_locales(language: str | None) -> tuple[str, ...]:
    return _LANGUAGE_LOCALES[_normalize_language(language)]


def is_hunspell_available(language: str | None = "auto") -> bool:
    """Return whether at least one dictionary for the requested language loaded."""
    return any(_load_dictionary(locale) is not None for locale in _selected_locales(language))


@lru_cache(maxsize=32768)
def _cached_lookup(word: str, language: str) -> bool:
    for locale in _selected_locales(language):
        dictionary = _load_dictionary(locale)
        if dictionary is None:
            continue
        try:
            if dictionary.lookup(word):
                return True
        except Exception as exc:
            _LOGGER.debug("Hunspell lookup failed locale=%s error=%s", locale, type(exc).__name__)
    return False


def is_hunspell_word(word: str, *, language: str | None = "auto") -> bool:
    """Check a single alphabetic token using Hunspell base and affix rules."""
    if not isinstance(word, str):
        return False
    normalized = word.strip().casefold()
    if len(normalized) < 2 or not normalized.isalpha():
        return False
    normalized_language = _normalize_language(language)
    return _cached_lookup(normalized, normalized_language)


@lru_cache(maxsize=16384)
def _cached_suggestions(word: str, language: str, limit: int) -> tuple[str, ...]:
    suggestions: list[str] = []
    seen: set[str] = set()
    for locale in _selected_locales(language):
        dictionary = _load_dictionary(locale)
        if dictionary is None:
            continue
        try:
            for candidate in dictionary.suggest(word):
                if not isinstance(candidate, str):
                    continue
                value = candidate.strip().casefold()
                if len(value) < 2 or len(value) > 64 or not value.isalpha() or value == word:
                    continue
                if value not in seen:
                    seen.add(value)
                    suggestions.append(value)
                    if len(suggestions) >= limit:
                        return tuple(suggestions)
        except Exception as exc:
            _LOGGER.debug("Hunspell suggestion failed locale=%s error=%s", locale, type(exc).__name__)
    return tuple(suggestions)


def get_hunspell_suggestions(
    word: str,
    *,
    language: str | None = "auto",
    max_suggestions: int = 16,
) -> tuple[str, ...]:
    """Return bounded candidate strings; the caller must rank and approve them."""
    if not isinstance(word, str):
        return ()
    normalized = word.strip().casefold()
    if len(normalized) < 4 or len(normalized) > 64 or not normalized.isalpha():
        return ()
    if isinstance(max_suggestions, bool) or not isinstance(max_suggestions, int):
        raise TypeError("max_suggestions must be an integer")
    if max_suggestions < 1:
        return ()
    normalized_language = _normalize_language(language)
    return _cached_suggestions(normalized, normalized_language, min(max_suggestions, 32))


def get_hunspell_dictionary_status() -> dict[str, Any]:
    """Return a safe diagnostic snapshot without exposing absolute paths."""
    try:
        version = importlib.metadata.version("spylls")
        engine_available = True
    except importlib.metadata.PackageNotFoundError:
        version = None
        engine_available = False

    dictionary_status: dict[str, dict[str, bool]] = {}
    for locale in _LOCALES:
        files_present = _dictionary_files_present(locale)
        loaded = _load_dictionary(locale) is not None if engine_available and files_present else False
        dictionary_status[locale] = {
            "files_present": files_present,
            "loaded": loaded,
        }

    return {
        "engine": "spylls_hunspell_port",
        "engine_version": version,
        "engine_available": engine_available,
        "dictionaries": dictionary_status,
        "ready_languages": sorted({
            "id" if locale == "id_ID" else "en"
            for locale, status in dictionary_status.items()
            if status["loaded"]
        }),
        "runtime_network_required": False,
        "affix_rules_enabled": any(item["loaded"] for item in dictionary_status.values()),
        "morphological_analysis_available": False,
    }


def clear_hunspell_caches() -> None:
    """Clear loader and token caches; useful for setup completion and tests."""
    _cached_lookup.cache_clear()
    _cached_suggestions.cache_clear()
    _load_dictionary_once.cache_clear()


__all__ = [
    "clear_hunspell_caches",
    "get_hunspell_dictionary_status",
    "get_hunspell_suggestions",
    "is_hunspell_available",
    "is_hunspell_word",
]


def warm_hunspell_dictionaries() -> dict[str, bool]:
    """Load every bundled dictionary now (server start-up), not on first use.

    Loading the pure-Python Hunspell dictionaries takes seconds; doing it on
    the first suggestion request made that request slow enough to time out.
    """
    loaded: dict[str, bool] = {}
    for locale in sorted({item for locales in _LANGUAGE_LOCALES.values() for item in locales}):
        loaded[locale] = _load_dictionary(locale) is not None
    return loaded
