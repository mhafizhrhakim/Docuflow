"""Shared structural types for the PDF table extraction pipeline.

The runtime pipeline intentionally continues to use dictionaries so older
callers and the frontend JSON contract remain compatible. These TypedDicts
make the existing data contracts explicit without introducing serialization
or validation side effects.
"""
from __future__ import annotations

from typing import Any, Literal, TypedDict


BBox = list[float]
TableRow = list[str]


class OCRWordEvidence(TypedDict, total=False):
    text: str
    confidence: float | None
    source_bbox: BBox
    source_method: Literal["rapidocr", "native_pdf"]
    page_number: int


class CellOCREvidence(TypedDict, total=False):
    raw_text: str
    words: list[OCRWordEvidence]
    confidence: float | None
    status: Literal[
        "bbox_unavailable",
        "no_text_detected",
        "no_direct_ocr_word",
        "ocr_text_not_assigned",
        "final_value_differs_from_raw_ocr",
        "source_text_not_assigned",
        "final_value_differs_from_source_text",
        "recognized",
    ]
    source_bbox: BBox | None
    source_method: Literal["rapidocr", "native_pdf", "mixed"]
    page_number: int
    final_value: str
    blankness: Literal["unknown"] | None




class StructuralHeaderCell(TypedDict, total=False):
    type: Literal["header_cell"]
    column_index: int
    text: str
    rowspan: int
    colspan: int
    source_bbox: BBox | None
    geometry_status: Literal["available", "unavailable"]


class StructuralHeaderElement(TypedDict, total=False):
    type: Literal["table_header"]
    header_row_index: int
    cells: list[StructuralHeaderCell]
    source_bbox: BBox | None
    geometry_status: Literal["available", "unavailable"]


class StructuralDataCell(TypedDict, total=False):
    type: Literal["data_cell"]
    column_index: int
    column_name: str | None
    assignment_status: Literal["mapped_by_header", "column_unlabeled"]
    value: str
    value_present: bool
    source_bbox: BBox | None
    bbox_source: Literal["table_cell_geometry", "ocr_cell_evidence"] | None
    geometry_status: Literal["available", "unavailable"]
    ocr_status: str | None
    ocr_confidence: float | None
    ocr_word_count: int | None
    ocr_words: list[OCRWordEvidence]


class StructuralRowClassification(TypedDict, total=False):
    type: Literal["table_header", "data_row"]
    row_index: int
    row_number: int
    source_page: int | None
    source_order: int
    source_bbox: BBox | None
    cells: list[StructuralDataCell]
    review_required: bool
    source_order_consistent: bool | None
    parent_identifier: str | None
    child_identifier: str | None
    parent_relation_status: str


class StructuralContextElement(TypedDict, total=False):
    type: Literal["section_context", "parent_item_context", "continuation", "needs_review"]
    source_type: str
    text: str
    source_bbox: BBox | None
    row_index: int | None
    row_number: int | None
    source_row_index: int | None
    column_index: int | None
    source_column_index: int | None
    review_required: bool
    identifier: str | None
    detail_lines: list[str]
    description_source_bbox: BBox | None
    identifier_column_index: int | None
    child_item_ids: list[str]
    source_page: int | None


class ContinuationSegment(TypedDict, total=False):
    type: Literal["continuation"]
    row_index: int | None
    row_number: int | None
    source_row_index: int | None
    column_index: int | None
    source_column_index: int | None
    column_name: str | None
    text: str
    kind: str
    marker: str | None
    source_bbox: BBox | None
    source_page: int | None
    attachment_status: Literal[
        "attached", "row_unresolved", "row_out_of_range",
        "column_unresolved", "column_out_of_range",
    ]
    review_required: bool


class StructuralRecognitionSummary(TypedDict, total=False):
    table_header_count: int
    data_row_count: int
    repeated_header_row_count: int
    section_context_count: int
    continuation_count: int
    continuation_attachment_status_counts: dict[str, int]
    parent_child_link_count: int
    parent_child_link_status_counts: dict[str, int]
    row_source_order_valid: bool | None
    row_source_order_status: Literal["verified", "partial", "mismatch", "unavailable"]
    row_source_order_coverage: float
    cell_count: int
    cell_geometry_count: int


class StructuralRecognition(TypedDict, total=False):
    version: int
    header_elements: list[StructuralHeaderElement]
    row_classifications: list[StructuralRowClassification]
    context_elements: list[StructuralContextElement]
    continuation_segments: list[ContinuationSegment]
    parent_child_links: list[dict[str, Any]]
    parent_child_link_evidence: list[dict[str, Any]]
    summary: StructuralRecognitionSummary


class DocumentHeaderRegion(TypedDict, total=False):
    type: Literal["document_header"]
    source_bbox: BBox | None
    detection_strategy: str | None
    detection_confidence: float | None
    source_page: int | None


class ReviewIssue(TypedDict, total=False):
    code: str
    message: str
    row_index: int
    column_index: int
    row_indices: list[int]
    identifier: str
    identifiers: list[str]
    confidence: float
    value: str
    source_bbox: BBox | list[BBox] | None
    # Additive, user-facing source location metadata. Legacy indexes remain 0-based.
    page_number: int
    table_index: int
    row_number: int
    column_number: int
    item_identifier: str
    item_identifier_column_index: int
    column_name: str
    cell_value: str
    cell_source_bbox: BBox | None
    row_source_bbox: BBox | None
    affected_rows: list[dict[str, Any]]
    ocr_words: list[dict[str, Any]]
    stamp_bbox: BBox | None
    region_bbox: BBox | None
    location_status: Literal["available", "unresolved"]
    location_source: str


class SmartReviewFinding(TypedDict, total=False):
    code: str
    category: str
    message: str
    column_index: int | None
    column_number: int | None
    column_name: str | None
    cell_value: str | None
    cell_source_bbox: BBox | None
    row_source_bbox: BBox | None
    source_bbox: BBox | None
    stamp_bbox: BBox | None
    region_bbox: BBox | None
    location_bbox: BBox | None
    location_status: Literal["available", "unresolved"]
    location_source: str | None
    ocr_words: list[OCRWordEvidence]


class SmartReviewItem(TypedDict, total=False):
    review_id: str
    status: Literal["pending", "reviewed", "confirmed", "ignored"]
    priority: Literal["high", "medium", "normal"]
    category: str
    categories: list[str]
    page_number: int | None
    table_index: int | None
    row_index: int | None
    row_number: int | None
    item_identifier: str | None
    source_bbox: BBox | None
    location_status: Literal["available", "unresolved"]
    findings: list[SmartReviewFinding]
    requires_source_verification: bool
    auto_corrected: bool


class SmartReviewReport(TypedDict, total=False):
    schema_version: int
    source_page: int | None
    table_index: int | None
    items: list[SmartReviewItem]
    summary: dict[str, Any]


class SmartReviewSummary(TypedDict, total=False):
    schema_version: int
    review_item_count: int
    finding_count: int
    pending_count: int
    unresolved_location_count: int
    unresolved_row_association_count: int
    tables_with_review_items: int
    page_review_item_count: int
    category_counts: dict[str, int]
    correction_suggestions_separate: bool


class TableResult(TypedDict, total=False):
    headers: list[str]
    header_rows: list[list[str]]
    rows: list[TableRow]
    row_count: int
    column_count: int
    header_detected: bool
    table_role: str
    layout_type: str
    group_title: str
    source_bbox: BBox
    row_source_bboxes: list[BBox]
    cell_source_bboxes: list[list[BBox | None]]
    cell_word_evidence: list[list[CellOCREvidence]]
    cell_ocr_data: list[list[CellOCREvidence]]  # compatibility alias
    rows_need_review: list[bool]
    row_review_reasons: list[list[str]]
    row_classifications: list[dict[str, Any]]
    row_continuations: list[list[dict[str, Any]]]
    row_continuation_evidence: list[list[dict[str, Any]]]
    structural_recognition: StructuralRecognition
    smart_review_report: SmartReviewReport
    structural_review_required: bool
    continuation_segments: list[ContinuationSegment]
    cell_review_flags: list[list[bool]]
    row_confidence: list[float | None]
    cell_confidence: list[list[float | None]]
    review_issues: list[ReviewIssue]
    review_required: bool
    validation_status: Literal["needs_review", "no_detected_anomalies"] | str
    source_page: int
    source_method: str
    table_index: int


class PageExtractionResult(TypedDict, total=False):
    status: Literal["table_found", "no_table_detected", "detection_error"]
    tables: list[TableResult]
    source_table_count: int
    data_table_count: int
    document_value_evidence: list[dict[str, Any]]
    document_metric_evidence: list[dict[str, Any]]
    repeated_header_evidence: list[dict[str, Any]]
    key_value_group_count: int
    metadata_items: list[dict[str, Any]]
    metadata_groups: list[dict[str, Any]]
    document_metadata_table: TableResult | None
    summary_items: list[dict[str, Any]]
    document_value_evidence: list[dict[str, Any]]
    repeated_header_evidence: list[dict[str, Any]]
    methods_attempted: list[str]
    methods_failed: list[str]
    region_classification: dict[str, int]
    region_review_candidates: list[dict[str, Any]]
    region_document_forms: list[dict[str, Any]]
    document_info_boxes: list[dict[str, Any]]
    region_non_table_candidates: list[dict[str, Any]]
    document_header_regions: list[DocumentHeaderRegion]
    smart_review_summary: SmartReviewSummary
    page_visual_regions: list[BBox]
    page_review_issues: list[ReviewIssue]


class ValidationFinding(TypedDict):
    code: str
    message: str
    path: str
