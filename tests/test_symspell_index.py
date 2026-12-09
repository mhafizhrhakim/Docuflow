from backend.engine.table_extraction.symspell_index import (
    SymSpellIndex,
    deletion_variants,
    levenshtein_distance,
)


def test_deletion_variants_are_unique_bounded_and_include_original():
    variants = deletion_variants("invoice", 2)
    assert "invoice" in variants
    assert "invoce" in variants
    assert len(variants) == len(set(variants))
    assert len(deletion_variants("invoice", 1)) < len(variants)


def test_symspell_index_finds_insert_delete_and_substitution_candidates():
    index = SymSpellIndex(["invoice", "description", "gasket", "pengiriman"])
    assert "invoice" in index.lookup("involce", max_edit_distance=1)
    assert "gasket" in index.lookup("gaskt", max_edit_distance=1)
    assert "pengiriman" in index.lookup("pengir im an".replace(" ", ""), max_edit_distance=2)
    assert index.lookup("123456", max_edit_distance=2) == []


def test_symspell_index_returns_deterministic_candidates_and_verifies_distance():
    index = SymSpellIndex(["invoice", "invited", "involve", "invoices"])
    assert index.lookup("involce", max_edit_distance=1) == sorted(
        index.lookup("involce", max_edit_distance=1),
        key=lambda term: (levenshtein_distance("involce", term, 1), term),
    )
    assert all(levenshtein_distance("involce", term, 1) <= 1 for term in index.lookup("involce", max_edit_distance=1))
