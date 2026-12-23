# DocuFlow Phase 6 — Integrated OCR Correction Engine

> Dokumen historis (fase 6). Sejak v2.36, `frontend/src/js/document-word-frequency.js` dan tesnya diganti `frontend/src/js/document-suggestions.js` dan `tests/frontend_document_suggestions_v2_36.test.mjs` (fitur Saran).

## Delivery contract

Phase 6 is one integrated implementation. Backend evidence, candidate generation, local decision history, frontend approval workflow, PDF source navigation, and regression coverage ship together. There are no sub-phase patch packages.

## Implemented behavior

1. **Unified word evidence** — Native PDF words and RapidOCR words use `cell_word_evidence`. Each word preserves source text, method, page, word bbox, and OCR confidence when available. Native confidence is `null`.
2. **Conservative cell association** — Source words are attached to a cell only when geometric overlap and assignment margin support one unambiguous cell.
3. **Candidate index** — SymSpell-style deletion variants narrow vocabulary candidates; exact Levenshtein verification and similarity ranking follow candidate retrieval.
4. **Evidence-aware ranking** — OCR confidence, native-vs-OCR source method, protected column context, document-wide repetition, character similarity, and accepted correction rules can support ranking. Native PDF suggestions use stricter no-confidence thresholds. This is not a statistical sentence-level language model.
5. **Protected values** — Numeric/mixed identifier tokens and protected column contexts are not fuzzily corrected. Codes, IDs, part numbers, quantity, units, dates, money, and references remain conservative.
6. **Explicit approval** — Candidates are proposals only. `Ganti` applies a candidate only when the current cell still matches the captured source value. `Abaikan` hides that candidate for the current in-memory table.
7. **Raw evidence preservation** — Original word evidence is not rewritten. Approved changes are represented in the effective value plus separate correction provenance.
8. **Local internal history** — Only accepted single-token pairs, context, language, and domains are stored in browser-local IndexedDB. Existing store name and version remain unchanged. No server-side history synchronization is used.
9. **Frontend workflow** — Candidate checks are automatic when source word evidence exists. The panel is shown only when candidates exist. There is no manual `Periksa OCR` trigger, language selector, Library history UI, import, or export UI.
10. **Source navigation** — `Lihat sumber` navigates to the PDF page and highlights the word bbox, with cell bbox fallback where necessary.
11. **Document isolation** — Single and multi-document workflows calculate document frequency independently. Correction request caching is keyed by stable evidence identity to avoid repeated work on table rerenders.
12. **Smart Review isolation** — Smart Review findings remain separate. A lexical candidate never resolves a structural/geometric warning.

## Dictionary and Hunspell integration

The project-maintained seed vocabulary remains as a conservative fallback. The integrated Hunspell adapter uses `spylls==0.1.7` to load upstream `.aff` and `.dic` pairs for Indonesian (`id_ID`), English (US), and English (UK). The affix files are preserved and loaded by the Hunspell-compatible parser; entries are not flattened into an uninflected plain-word list. Hunspell lookup suppresses false spelling warnings for valid inflected forms, while Hunspell suggestions join the candidate pool for DocuFlow's independent SymSpell/contextual ranking.

The patch includes `scripts/setup-phase6-hunspell.ps1` and `scripts/install-hunspell-dictionaries.ps1`. After activating `.venv`, run `powershell -ExecutionPolicy Bypass -File .\scripts\setup-phase6-hunspell.ps1`. The wrapper installs only the pinned Spylls dependency and invokes the dictionary installer, which downloads the exact upstream files from LibreOffice/dictionaries at the commit recorded in `backend/engine/table_extraction/dictionaries/manifest.json`. Each downloaded file is verified against its pinned Git blob SHA-1 before installation. The script also installs the corresponding license and attribution files. First-time dictionary setup requires internet; the correction runtime is offline once `spylls` and the dictionary payloads are installed.

Spylls implements lookup and suggestions and supports affix rules, but its documentation notes some rare directives are not fully implemented and it does not provide full morphological analysis. This is not described as 100% native-Hunspell parity. The real locale payload integration tests must run after dictionary installation. Diagnostics in the correction API report the installed engine and which locales actually load; if unavailable, the engine transparently falls back to the curated seed terms.

The correction engine never changes a raw source word automatically. Hunspell suggestions remain candidates, and contextual ranking, protected-value checks, provenance, and explicit user approval remain mandatory. Context support is column-aware and document-frequency-based; it does not claim full sentence-level linguistic modeling.

See [`hunspell-dictionaries.md`](hunspell-dictionaries.md) for upstream provenance, licensing boundaries, setup, and supported behavior.

## Data and privacy contract

- Raw document text and complete cell values are not written to IndexedDB correction history.
- Accepted history contains only an individual original token, approved token, language/domain, and column context.
- Document-wide repetition is sent to the same-origin correction endpoint as a bounded map of normalized word counts, with no filenames, page text, bbox, or complete rows. The map is request-scoped and is not persisted by the correction endpoint.
- OCR text and native source evidence remain available as source evidence after approval.
- Existing IndexedDB database/store/version are retained; legacy records are not deleted as part of migration.
- PDF source files, samples, user storage, environment files, and runtime databases are not part of the patch.

## Required verification

Run from the project root after overlaying the patch:

```powershell
.\.venv\Scripts\python.exe -m compileall -q backend
.\.venv\Scripts\python.exe -m pytest tests -q
node --test tests/*.test.mjs
npm run build
```

The patch workspace verification for this delivery is recorded in the completion message. Tests requiring local official PDFs, external regression PDFs, or an installed RapidOCR/ONNX runtime can skip when those resources are absent; a skipped test is not evidence of real-document parity.

## Files changed in the integrated patch

The patch ZIP includes only these files:

- `backend/api/routes/documents.py`
- `backend/engine/table_extractor.py`
- `backend/engine/table_extraction/dictionaries/manifest.json`
- `backend/engine/table_extraction/hunspell_adapter.py` (new)
- `scripts/install-hunspell-dictionaries.ps1` (new)
- `scripts/setup-phase6-hunspell.ps1` (new)
- `docs/hunspell-dictionaries.md` (new)
- `backend/requirements.txt`
- `backend/engine/table_extraction/local_dictionary.py`
- `backend/engine/table_extraction/models.py`
- `backend/engine/table_extraction/ocr_correction.py`
- `backend/engine/table_extraction/pipeline.py`
- `backend/engine/table_extraction/symspell_index.py` (new)
- `backend/engine/table_extraction/validation.py`
- `backend/engine/table_extraction/word_evidence.py` (new)
- `docs/architecture.md`
- `docs/phase4e-final-audit-review-design.md`
- `docs/phase6-acceptance.md` (new)
- `frontend/src/css/styles.css`
- `frontend/src/js/api.js`
- `frontend/src/js/correction-library.js`
- `frontend/src/js/document-word-frequency.js` (new)
- `frontend/src/js/extraction-table.js`
- `frontend/src/js/multi-document.js`
- `frontend/src/js/pdf-viewer.js`
- `frontend/src/js/single-pdf.js`
- `tests/document_word_frequency.test.mjs` (new)
- `tests/test_correction_library.test.mjs`
- `tests/test_ocr_correction.py`
- `tests/test_ocr_correction_api.py`
- `tests/test_validation_models_module.py`
- `tests/test_word_evidence.py` (new)
- `tests/test_symspell_index.py` (new)
- `tests/frontend_anonymous_session.test.mjs`
- `tests/frontend_table_interactions.test.mjs`
- `tests/test_local_dictionary.py`
- `tests/test_hunspell_adapter.py` (new)
- `tests/test_hunspell_dictionaries.py` (new; run after dictionary setup)

## Known verification boundaries

- This source-only workspace does not contain the user's local PDFs or RapidOCR/ONNX model runtime, so this delivery cannot claim a fresh real-scan OCR accuracy benchmark.
- The source ZIP did not contain installed frontend `node_modules`; Vite production build verification must be run in the user's installed project after dependencies are available.
- Hunspell dictionary payloads are installed by the one-time PowerShell setup script; the overlay ZIP itself does not embed the multi-megabyte upstream dictionary data. Run the script before expecting Hunspell locales to report ready. In an environment without network access, the setup script cannot retrieve the dictionaries; the curated vocabulary remains available as an explicit fallback.
