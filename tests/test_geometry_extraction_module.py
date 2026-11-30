from __future__ import annotations

from backend.engine.table_extraction import geometry_extraction


def test_page_identity_band_uses_generic_pagination_syntax() -> None:
    helpers = {"_clean_cell": lambda value: str(value or "").strip()}
    assert geometry_extraction.is_page_identity_band(
        {"runs": [{"text": "Page: 3/9"}]}, helpers=helpers,
    )
    assert geometry_extraction.is_page_identity_band(
        {"runs": [{"text": "Pg. 2-8"}]}, helpers=helpers,
    )
    assert not geometry_extraction.is_page_identity_band(
        {"runs": [{"text": "Invoice No. 12345"}]}, helpers=helpers,
    )


def test_page_identity_band_is_suppressed_only_when_stronger_aligned_header_follows() -> None:
    def quality(header):
        return float(header.get("quality", 0.0))

    helpers = {
        "_is_page_identity_band": lambda header: any(
            "page" in str(run.get("text", "")).casefold()
            for run in header.get("runs", [])
        ),
        "_ocr_header_label_quality": quality,
    }
    page_band = {"y": 100.0, "x0": 40.0, "x1": 500.0, "quality": 0.2,
                 "runs": [{"text": "GAS QUILA Page: 3/9"}]}
    real_header = {"y": 118.0, "x0": 45.0, "x1": 495.0, "quality": 1.0,
                   "runs": [{"text": "NO."}, {"text": "DESCRIPTION"},
                            {"text": "Q'TY"}, {"text": "UNIT"}]}

    result = geometry_extraction.suppress_page_identity_header_bands(
        [page_band, real_header], 600.0, helpers=helpers,
    )
    assert result == [real_header]

    isolated = geometry_extraction.suppress_page_identity_header_bands(
        [page_band], 600.0, helpers=helpers,
    )
    assert isolated == [page_band]
