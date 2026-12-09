# Phase 4E — Final Audit & Review System Design

## Status

**Smart Review contract retained; the integrated Phase 6 correction workflow is implemented in the current source baseline. Real-document acceptance still depends on the user's local PDFs and OCR runtime.**

This document locks the Smart Review contract and the OCR Correction Suggestions product behavior. Phase 6 now implements the correction workflow in one integrated backend/frontend change set; see `docs/phase6-acceptance.md` for the as-built contract and verification boundaries.

## 1. Goals and non-goals

### Goals

- Every review finding must point to a page and table, and to a row/item/column when source evidence makes that possible.
- Findings that refer to the same table row are grouped into one Smart Review item without losing their individual codes, messages, or evidence.
- A multi-row finding is attached to each explicitly affected row.
- An unresolved finding remains unresolved. A bounding box alone must not be converted into a guessed item number.
- Missing values and geometry conflicts remain review findings, not automatic correction instructions.
- OCR spelling suggestions are a separate workflow and must never be mixed into Smart Review findings.
- Raw OCR text and source evidence remain available for audit; accepted corrections are additive decisions, not destructive replacements of source evidence.

### Non-goals for Phase 4E

- Smart Review remains structurally separate from lexical correction; its existing contract must not be weakened by correction suggestions.
- No automatic application of lexical corrections.
- No user-managed correction Library import/export workflow.
- No remote service or external API dependency for local correction history.
- No inferred value is written into a blank cell solely from neighboring rows, arithmetic, or a repeated description.

## 2. Smart Review contract

The backend emits a table-level `smart_review_report` and a page-level `smart_review_summary`.

### Review item location

Each Smart Review item can include:

- `page_number`
- `table_index`
- `row_index` (zero-based, API compatibility)
- `row_number` (one-based, user-facing table row)
- `item_identifier` (only when an explicit identifier header maps to that column)
- `source_bbox`
- one or more `findings`, each carrying its original issue code/message and optional column/cell/stamp/OCR evidence

No item identifier is inferred from a numeric-looking CODE, quantity, price, or amount cell.

### Grouping and deduplication

- Findings with the same explicit row reference are grouped into one review item.
- Individual findings remain separate within that item.
- A multi-row issue is attached to every explicitly referenced row.
- Findings without a valid row reference stay in an unresolved-location item.
- Stable review IDs are deterministic from page, table, row/identifier, and issue codes.
- Duplicate suppression must use source identity/evidence, not text similarity alone. Repeated text at distinct source positions remains distinct evidence.

### Categories and priority

| Category | Examples | Default priority |
|---|---|---|
| `missing_value` | Empty required numeric/cell lane | High |
| `stamp_overlap` | Text possibly obscured by stamp/watermark | High |
| `cell_assignment` | Unexpected text in a numeric lane | Medium |
| `row_alignment` | Source row order or row alignment mismatch | Medium |
| `sequence_gap` | Possible item sequence gap | Medium |
| `geometry` | Missing/ambiguous cell or bounding box | Medium |
| `structural_ambiguity` | Unclassified context or conflicting parent relation | Normal |

Priority is a review ordering aid, not a confidence score and not an automatic decision.

### Review state

New items start as `pending`. Future UI actions may move them to `reviewed`, `confirmed`, or `ignored`. The backend must not mark a finding resolved merely because a correction candidate exists.

### No automatic repair

A missing CODE, QTY, UNIT, price, date, identifier, or description stays missing until there is sufficient source evidence or a user explicitly corrects it. Arithmetic consistency and repeated values are supporting evidence only; they are not permission to fabricate a value.

## 3. Separation from OCR Correction Suggestions

Smart Review reports structural/geometric/data-integrity problems:

- missing values;
- stamp/watermark overlap;
- ambiguous row/column assignment;
- source-order mismatch;
- cell geometry unavailable;
- parent/child or continuation linkage ambiguity.

OCR Correction Suggestions reports lexical recognition candidates:

- likely letter/character confusion;
- spelling candidates;
- technical or company terminology candidates;
- context/repetition-supported candidates.

The two workflows must have different item schemas, status transitions, and actions. A spelling suggestion must not resolve a missing-cell or geometry warning.

## 4. OCR Correction Engine architecture decision for Phase 6

The integrated Phase 6 implementation uses the following local-first pipeline:

1. Build a common `WordEvidence` representation from native PDF words and OCR words. Preserve original text, confidence, page, word bbox, and source method.
2. Generate lexical candidates using SymSpell-style deletion indexing (or a verified equivalent) rather than scanning the entire vocabulary for every token.
3. Use curated Indonesian and English dictionaries.
4. Add technical, procurement, shipping, invoice, and company vocabulary as additive domain terms.
5. Rank candidates with word confidence, character similarity, protected column context, document-wide repetition, and approved correction history. The current engine does not claim a statistical sentence-level language model.
6. Keep numeric, identifier, code, quantity, unit, date, amount, and other protected contexts conservative. No fuzzy replacement is applied to these fields without explicit supporting evidence.
7. Return suggestions with original token, candidate, score, reason, page/row/column, source bbox, and supporting evidence.
8. Require explicit user approval through **Ganti** or **Abaikan**. Do not auto-apply suggestions.
9. Keep raw OCR evidence immutable. Store the approved decision as a separate correction overlay/value with provenance.
10. Persist approved correction history locally and internally. It is not a user-managed Library and does not require export/import controls or server-side synchronization.

The implementation keeps candidate generation non-destructive and uses a SymSpell-style deletion index. Native PDF words and RapidOCR words enter a shared evidence contract. The bundled vocabulary is an intentionally bounded project-maintained seed corpus, not a complete general-language dictionary; this boundary is recorded in `docs/phase6-acceptance.md`.

## 5. Legacy UI migration decision

The integrated Phase 6 frontend applies these decisions:

- Remove the user-facing dictionary-language selector if language selection is not required for the document workflow.
- Remove `Riwayat Library`, `Ekspor Library`, and `Impor Library` controls.
- Replace manual `Periksa OCR` with the agreed automatic correction-suggestion flow.
- Show the OCR Correction Suggestions panel only when candidates exist.
- Keep Smart Review in a separate panel/report.
- Keep approved correction history local and internal; do not expose user-managed browsing, delete/clear, import, or export operations.
- Never overwrite a manual user edit with a later automatic suggestion.

## 6. Security and provenance

- Source PDF words and bboxes remain the authority for evidence.
- Review and correction telemetry must not copy full document text unnecessarily.
- Local approved correction records should store only the minimum fields needed for future ranking: original token, approved token, language/domain/context, decision time, and schema version. Avoid storing entire source documents or full row text.
- No external network is required for the correction engine's core path.

## 7. Acceptance criteria for the Smart Review contract

- Smart Review is separate from OCR Correction Suggestions.
- Every resolvable item maps to page/table/row/item/column and source bbox where available.
- Unresolved locations are explicitly labeled and never guessed.
- Duplicate findings for one row are grouped without deleting distinct evidence.
- Multi-row issues map to every referenced row.
- Empty values remain empty unless verified source evidence or explicit user correction exists.
- Correction suggestions require approval and do not mutate raw OCR.
- Library import/export/history UI is excluded from the future workflow; internal local approved history remains.
- Real-document audit register records which findings are verified, unresolved, or blocked by missing source files.
