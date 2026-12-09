from __future__ import annotations



def test_correction_suggestion_api_returns_review_candidates_without_storing_text(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    payload = {
        "headers": ["DESCRIPTION", "Q'TY"],
        "cell_ocr_data": [[
            {
                "raw_text": "INVOlCE",
                "confidence": 0.62,
                "final_value": "INVOlCE",
                "source_bbox": [10, 20, 100, 35],
            },
            {
                "raw_text": "2O",
                "confidence": 0.40,
                "final_value": "20",
                "source_bbox": [110, 20, 130, 35],
            },
        ]],
        "dictionary_language": "auto",
        "dictionary_domains": ["invoice", "procurement", "shipping"],
    }

    response = client.post(
        "/api/documents/corrections/suggest",
        json=payload,
        headers=csrf,
        # Functional check (candidates returned, nothing stored). The first
        # suggestion pays for pure-Python Hunspell search (~0.2 s per word per
        # locale); speed is tracked separately in the typo-engine work, so a
        # busy test machine must not turn this into a flaky failure.
        timeout=30,
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["suggestion_count"] == 1
    assert result["cells_reviewed"] == 2
    assert result["requires_approval"] is True
    assert result["stored"] is False
    assert "dictionary_engine" in result
    assert result["dictionary_engine"]["runtime_network_required"] is False
    suggestion = result["suggestions"][0]
    assert suggestion["row_index"] == 0
    assert suggestion["column_index"] == 0
    assert suggestion["raw_value"] == "INVOlCE"
    assert suggestion["suggestions"][0]["suggestion"] == "INVOICE"


def test_correction_suggestion_api_rejects_unknown_dictionary_domain(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/corrections/suggest",
        json={
            "headers": ["DESCRIPTION"],
            "cell_ocr_data": [[{"raw_text": "INVOlCE", "confidence": 0.6}]],
            "dictionary_domains": ["unknown-domain"],
        },
        headers=csrf,
        timeout=5,
    )
    assert response.status_code == 422


def test_correction_suggestion_api_bounds_raw_text_size(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/corrections/suggest",
        json={
            "headers": ["DESCRIPTION"],
            "cell_ocr_data": [[{"raw_text": "X" * 5001, "confidence": 0.6}]],
        },
        headers=csrf,
        timeout=5,
    )
    assert response.status_code == 422


def test_correction_suggestion_api_accepts_empty_evidence(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/corrections/suggest",
        json={"headers": ["DESCRIPTION"], "cell_ocr_data": []},
        headers=csrf,
        timeout=5,
    )
    assert response.status_code == 200, response.text
    assert response.json()["suggestions"] == []
    assert response.json()["stored"] is False


def test_correction_suggestion_api_uses_approved_browser_rule_only_as_a_suggestion(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/corrections/suggest",
        json={
            "headers": ["DESCRIPTION"],
            "cell_ocr_data": [[{
                "raw_text": "INVOlCE",
                "confidence": 0.62,
                "final_value": "INVOlCE",
            }]],
            "dictionary_language": "en",
            "dictionary_domains": ["invoice"],
            "accepted_corrections": [{
                "original": "INVOlCE",
                "suggestion": "INVOICE",
                "column_context": "DESCRIPTION",
                "language": "en",
                "domains": ["invoice"],
            }],
        },
        headers=csrf,
        timeout=5,
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["accepted_corrections_used"] == 1
    suggestion = result["suggestions"][0]["suggestions"][0]
    assert suggestion["suggestion"] == "INVOICE"
    assert suggestion["dictionary_source"] == "user_approved_correction_library"
    assert suggestion["requires_approval"] is True
    assert suggestion["auto_applied"] is False
    assert result["stored"] is False


def test_correction_suggestion_api_rejects_non_alphabetic_approved_rules(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/corrections/suggest",
        json={
            "headers": ["DESCRIPTION"],
            "cell_ocr_data": [],
            "accepted_corrections": [{
                "original": "PO-2026",
                "suggestion": "PO-2027",
                "column_context": "DESCRIPTION",
            }],
        },
        headers=csrf,
        timeout=5,
    )
    assert response.status_code == 422


def test_correction_suggestion_api_uses_bounded_document_word_frequency(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/corrections/suggest",
        json={
            "headers": ["DESCRIPTION"],
            "cell_word_evidence": [[{
                "raw_text": "INVOlCE",
                "source_method": "rapidocr",
                "words": [{"text": "INVOlCE", "confidence": 0.62, "source_method": "rapidocr"}],
            }]],
            "document_term_frequency": {"invoice": 4},
        },
        headers=csrf,
        timeout=5,
    )
    assert response.status_code == 200, response.text
    suggestion = response.json()["suggestions"][0]["suggestions"][0]
    assert suggestion["supporting_evidence"]["document_repeat_count"] == 4


def test_correction_suggestion_api_rejects_invalid_document_frequency_tokens(live_http_server, browser_session_client_factory):
    client, csrf = browser_session_client_factory()
    response = client.post(
        "/api/documents/corrections/suggest",
        json={
            "headers": ["DESCRIPTION"],
            "cell_word_evidence": [],
            "document_term_frequency": {"PO-2026": 8},
        },
        headers=csrf,
        timeout=5,
    )
    assert response.status_code == 422


def test_correction_suggestion_api_rejects_invalid_word_bbox():
    from backend.api.routes.documents import OCRCorrectionSuggestionRequest
    from pydantic import ValidationError

    try:
        OCRCorrectionSuggestionRequest.model_validate({
            "cell_word_evidence": [[{
                "raw_text": "invoice",
                "words": [{"text": "invoice", "source_bbox": [1, 2, 0, 4], "source_method": "native_pdf"}],
            }]],
        })
    except ValidationError:
        return
    raise AssertionError("Invalid word bounding box was accepted")


def test_correction_suggestion_api_rejects_out_of_range_word_confidence():
    from backend.api.routes.documents import OCRCorrectionSuggestionRequest
    from pydantic import ValidationError

    try:
        OCRCorrectionSuggestionRequest.model_validate({
            "cell_word_evidence": [[{
                "raw_text": "invoice",
                "words": [{"text": "invoice", "confidence": 1.2}],
            }]],
        })
    except ValidationError:
        return
    raise AssertionError("Out-of-range word confidence was accepted")
