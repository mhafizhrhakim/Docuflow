from __future__ import annotations

from backend.engine.table_extraction import hunspell_adapter
from backend.engine.table_extraction.hunspell_adapter import (
    get_hunspell_suggestions,
    is_hunspell_available,
    is_hunspell_word,
)


class FakeHunspellDictionary:
    def __init__(self, words=(), suggestions=None):
        self.words = {word.casefold() for word in words}
        self.suggestions = suggestions or {}

    def lookup(self, word):
        return word.casefold() in self.words

    def suggest(self, word):
        yield from self.suggestions.get(word.casefold(), ())


def test_hunspell_adapter_uses_affix_expanded_lookup_from_loaded_dictionary(monkeypatch):
    fake = FakeHunspellDictionary(words={"baca", "membaca", "dibaca", "pembacaan"})
    monkeypatch.setattr(hunspell_adapter, "_load_dictionary", lambda locale: fake if locale == "id_ID" else None)
    hunspell_adapter._cached_lookup.cache_clear()

    try:
        assert is_hunspell_available("id") is True
        assert is_hunspell_word("MEMBACA", language="id") is True
        assert is_hunspell_word("pembacaan", language="id") is True
        assert is_hunspell_word("bacaaa", language="id") is False
    finally:
        hunspell_adapter._cached_lookup.cache_clear()


def test_hunspell_suggestions_are_bounded_deduplicated_and_alphabetic(monkeypatch):
    fake = FakeHunspellDictionary(suggestions={
        "involce": ["invoice", "Invoice", "inv0ice", "involve", "x" * 70],
    })
    monkeypatch.setattr(hunspell_adapter, "_load_dictionary", lambda locale: fake)
    hunspell_adapter._cached_suggestions.cache_clear()

    try:
        assert get_hunspell_suggestions("INVOlCE", language="en", max_suggestions=5) == (
            "invoice", "involve"
        )
        assert get_hunspell_suggestions("INVOlCE", language="en", max_suggestions=1) == (
            "invoice",
        )
    finally:
        hunspell_adapter._cached_suggestions.cache_clear()


def test_hunspell_adapter_rejects_unknown_language():
    import pytest
    with pytest.raises(ValueError, match="language"):
        is_hunspell_available("fr")


def test_hunspell_adapter_status_does_not_claim_engine_when_dependency_is_missing(monkeypatch):
    def missing_version(_name):
        raise hunspell_adapter.importlib.metadata.PackageNotFoundError

    monkeypatch.setattr(hunspell_adapter.importlib.metadata, "version", missing_version)
    status = hunspell_adapter.get_hunspell_dictionary_status()
    assert status["engine_available"] is False
    assert status["ready_languages"] == []
    assert status["runtime_network_required"] is False
