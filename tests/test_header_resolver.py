from backend.engine import table_extractor
from backend.engine.table_extraction import header_resolver


def test_find_header_index_recognizes_compact_multicolumn_header():
    rows = [
        ["L.no", "Qty", "UOM", "Description", "Unit price", "Total price"],
        ["1", "2", "PCE", "Valve", "10.00", "20.00"],
        ["2", "1", "SET", "Actuator", "15.00", "15.00"],
    ]
    assert header_resolver._find_header_index(rows) == 0


def test_find_header_index_does_not_treat_numeric_item_row_as_header():
    rows = [
        ["195", "2", "PCE", "BUTTERFLY VALVE", "10.00", "20.00"],
        ["196", "1", "SET", "ACTUATOR", "15.00", "15.00"],
    ]
    assert header_resolver._find_header_index(rows) is None


def test_ocr_header_detector_rejects_contact_band():
    contact = {"runs": [{"text": "E-mail"}, {"text": "supply@example.com"}, {"text": "Phone"}]}
    assert not header_resolver._is_probable_column_header_line(contact)


def test_ocr_header_quality_prefers_compact_labels():
    compact = {"runs": [{"text": "NO."}, {"text": "DESCRIPTION"}, {"text": "Q'TY"}, {"text": "UNIT"}]}
    prose = {"runs": [{"text": "Master and Owner of Gas Quila"}, {"text": "Invoice information"}]}
    assert header_resolver._ocr_header_label_quality(compact) > header_resolver._ocr_header_label_quality(prose)


def test_legacy_table_extractor_keeps_header_helper_import_surface():
    assert table_extractor._find_header_index is header_resolver._find_header_index
    assert table_extractor._is_header_like_run is header_resolver._is_header_like_run


def test_legacy_table_extractor_keeps_shared_text_helper_import_surface():
    assert table_extractor._clean_cell("  A   B  ") == "A B"
    assert table_extractor._is_numeric_token("1,250.00")
    assert table_extractor._is_item_identifier("VLV100")
