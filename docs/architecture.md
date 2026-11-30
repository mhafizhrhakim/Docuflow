# Arsitektur DocuFlow

## Alur aplikasi

```text
Browser (Vite + PDF.js)
        │ /api/*
        ▼
FastAPI (backend.main:app)
        │
        ├── PyMuPDF: buka PDF, baca teks/struktur native, klasifikasikan halaman
        ├── RapidOCR + ONNX Runtime: baca halaman scan secara lokal
        └── table_extractor: deteksi tabel, rekonstruksi baris/kolom, tandai hasil yang perlu ditinjau
```

`npm run dev` menjalankan Vite di `127.0.0.1:5173` dan Uvicorn di `127.0.0.1:8000`. Vite meneruskan route `/api` ke backend. Entry point backend adalah `backend.main:app`.

## Alur pemrosesan dokumen

1. Frontend memuat preview menggunakan PDF.js.
2. Frontend mengirim PDF ke `POST /api/documents/inspect`.
3. `document_parser.inspect_pdf()` memeriksa setiap halaman dan memakai klasifikasi per halaman:
   - Halaman dengan teks/struktur native diproses melalui jalur PyMuPDF.
   - Halaman scan atau halaman dengan gambar halaman penuh diarahkan ke OCR lokal RapidOCR.
   - Dokumen campuran dapat menggunakan jalur berbeda pada halaman berbeda.
4. `table_extractor.extract_tables_from_page()` mencari kandidat tabel native dan membentuk baris/kolom dari struktur atau posisi teks. Untuk scan, hasil kata OCR dan koordinatnya dapat dipakai dalam rekonstruksi geometri.
5. Hasil tabel, metadata halaman, koordinat sumber yang tersedia, status OCR, dan indikator yang perlu ditinjau dikirim ke frontend.
6. Frontend menampilkan hasil pada halaman/dokumen yang sesuai. Copy memakai TSV; ekspor CSV dibuat dari tabel.

Header yang tidak ditemukan tidak selalu menghentikan ekstraksi. Header continuation dapat diwarisi dalam kondisi yang memenuhi aturan parser. Nilai yang meragukan tidak seharusnya dianggap benar tanpa pemeriksaan sumber.

## Workflow frontend

### Single PDF

Workflow Single menerima satu PDF, menampilkan preview dan navigasi halaman, klasifikasi halaman, serta tabel hasil. Progress memakai endpoint progress yang sama dengan workflow Multi-document.

### Multi-document

Workflow Multi membuat kartu dan viewer terpisah untuk setiap dokumen. Setiap dokumen dikirim dan diproses secara independen melalui endpoint inspeksi yang sama; progress kartu dan progres keseluruhan didasarkan pada halaman yang dilaporkan selesai.

## Progress API, Session, dan Penyimpanan

DocuFlow menggunakan SQLite untuk menyimpan anonymous browser session dan metadata progress inspection job.

Database menggunakan mode WAL dan foreign key. Lokasi database secara default berada di `backend/storage/data/docuflow.sqlite3` dan dapat diubah melalui `DOCUFLOW_DATABASE_PATH` atau `DOCUFLOW_DATA_DIR`.

### Browser Session

- Tidak menggunakan login, signup, akun, atau role.
- Setiap browser session memiliki opaque cookie token.
- Database hanya menyimpan SHA-256 hash token, CSRF token, dan metadata masa berlaku.
- Default session TTL adalah 24 jam.
- Inspection job terhubung dengan pemilik browser session.

### Inspection Job dan Progress

Metadata job disimpan dalam tabel `inspection_jobs`, termasuk status, progress, waktu pembuatan, pembaruan, dan kedaluwarsa.

Progress menyimpan informasi numerik/status pemrosesan, bukan isi dokumen atau hasil tabel.

Job yang masih berjalan ketika aplikasi restart ditandai sebagai interrupted/failed.

### Storage dan Cache

Direktori penyimpanan default:

- `backend/storage/data/`: persistent application data.
- `uploads/`: temporary upload staging.
- `result-cache/`: reusable document result cache.

Lokasi dapat disesuaikan melalui environment configuration.

Default konfigurasi:

- Upload TTL: 30 menit.
- Session TTL: 24 jam.
- Result cache idle TTL: 24 jam.
- Result cache maximum age: 24 jam (v2.19; sama dengan umur Riwayat di browser).
- OCR cache maximum age: 24 jam (v2.19).
- Job result: dihapus begitu diambil browser; paling lama 1 jam.
- Riwayat: di browser pengguna (IndexedDB), 24 jam sejak ekstraksi. Menghapus dari Riwayat juga menghapus cache hasil dan cache OCR dokumen itu di server.
- Cleanup interval: 30 menit.
- Result cache maximum size: otomatis, 5% ruang disk yang tersedia (min. 512 MB).
- Maximum PDF upload: tidak dibatasi; upload hanya ditolak bila disk server tidak cukup (v2.16).

### Temporary Data Lifecycle

Cleanup dijalankan saat startup dan secara berkala ketika aplikasi aktif.

Komponen cleanup meliputi:

1. Abandoned upload staging.
2. OCR cache.
3. Legacy OCR cache.
4. Document result cache.
5. Expired session dan inspection job data.

Kegagalan cleanup dicatat dan tidak dimaksudkan untuk menghentikan keseluruhan proses inspeksi dokumen.
### Arsitektur Backend Modular

Backend dipisahkan berdasarkan tanggung jawab:

- `backend/api/`: endpoint dan routing API.
- `backend/cache/`: pengelolaan cache.
- `backend/config/`: konfigurasi aplikasi.
- `backend/engine/`: pemrosesan dokumen, PDF, OCR, dan ekstraksi.
- `backend/runtime/`: scheduler dan pengelolaan resource.
- `backend/sessions/`: browser session dan inspection job.
- `backend/storage/`: penyimpanan data runtime.

### Modul Table Extraction

Direktori: `backend/engine/table_extraction/`

- `page_analysis.py`: analisis halaman.
- `native_detector.py`: deteksi kandidat tabel native.
- `geometry_extraction.py`: ekstraksi berbasis geometri.
- `header_resolver.py`: resolusi header.
- `ocr_geometry.py`: analisis geometri OCR.
- `ocr_raster_detector.py`: deteksi tabel pada raster.
- `ocr_text_recovery.py`: pemulihan teks OCR.
- `ocr_correction.py`: koreksi hasil OCR.
- `local_dictionary.py`: pengelolaan kosakata lokal.
- `numeric_recovery.py`: pemulihan nilai numerik.
- `key_value_extraction.py`: ekstraksi pasangan key-value.
- `models.py`: model dan struktur data.
- `parent_child.py`: penanganan relasi parent-child.
- `text_utils.py`: utilitas pemrosesan teks.
- `reconciliation.py`: rekonsiliasi kandidat tabel.
- `row_reconstructor.py`: rekonstruksi baris.
- `table_classifier.py`: klasifikasi tabel.
- `table_continuation.py`: penanganan tabel lanjutan.
- `summary_extraction.py`: ekstraksi bagian ringkasan.
- `validation.py`: validasi hasil.
- `pipeline.py`: koordinasi proses ekstraksi.

### Structural Recognition Phase 4D

`table_extraction.structural_recognition` menambahkan anotasi struktural tanpa
mengubah kontrak `headers` dan `rows` yang sudah dipakai frontend. Output
menyediakan header elements, klasifikasi baris (`table_header` dan
`data_row`), cell-to-source geometry, status provenance OCR, context elements
(`section_context`, `parent_item_context`, `continuation`, dan `needs_review`),
continuation segments, serta relasi parent-child.

Urutan `rows` tidak diurutkan ulang oleh anotasi struktural. Jika geometri
sumber menunjukkan urutan vertikal yang bertentangan, hasil dipertahankan dan
ditandai untuk review. Status urutan membedakan `verified`, `partial`,
`mismatch`, dan `unavailable`, sehingga tidak adanya geometri tidak dianggap
sebagai bukti urutan yang benar.

Konteks sebelum baris pertama dan parent-item context memakai jalur pemrosesan
bersama untuk halaman digital dan OCR. Langkah OCR-specific cleanup tetap
terpisah. Continuation yang ditemukan pada ekstraksi geometri maupun rekonsiliasi
baris menyimpan row/column reference dan bounding box sumber bila tersedia.

Kontrak ini merupakan fondasi Phase 4D, bukan klaim bahwa seluruh audit
dokumen vendor atau seluruh klasifikasi struktural telah selesai.
Test terkait berada di `tests/test_structural_recognition.py`,
`tests/test_phase4d_continuation_provenance.py`, dan
`tests/test_ocr_continuation_geometry.py`.

### Klasifikasi Region dan Acceptance Phase 5E–5F

`table_classifier.classify_table_regions()` membedakan kandidat menjadi
`physical_table`, `document_form`, `non_table`, dan `needs_review`. Diagnostik
per halaman memuat ringkasan jumlah region serta kandidat ambigu dengan alasan
dan bounding box sumber, tanpa menyalin isi sel ke telemetry.

Kandidat geometri yang membentang beberapa region ruled independen hanya ditolak
sebagai kandidat gabungan ketika bukti bounding box, header, dan row-band
alignment mendukung keputusan tersebut. Overlap saja tidak cukup.

Acceptance integration Phase 5F berada di
`tests/test_phase5f_integration_acceptance.py`.

## Dependency dan eksperimen

- `frontend/vite.config.js`: root frontend, dev server, dan proxy API.
- `package.json` / `package-lock.json`: Vite, `concurrently`, PDF.js.
- `backend/requirements.txt`: FastAPI, Uvicorn, PyMuPDF, RapidOCR, ONNX Runtime, dan dependency backend lainnya.
- `tools/rapidocr_pilot/` serta `tools/paddleocr_vl_pilot/` adalah eksperimen pendukung; keduanya bukan bagian dari request aplikasi.

## Tes

Tes backend berada di `tests/`. Jalankan pytest dengan direktori tersebut secara eksplisit agar discovery tidak mengimpor skrip eksperimen OCR di `tools/` atau salinan di `scripts/tools/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
node --test tests/frontend_table_interactions.test.mjs
npm run build
```


### OCR Correction Engine — Integrated Phase 6

OCR Correction Suggestions are a separate, non-destructive workflow from Smart Review. The extraction pipeline attaches a canonical `cell_word_evidence` representation to both native digital tables and OCR tables. Each word retains its source text, word-level bounding box, source method (`native_pdf` or `rapidocr`), page number, and OCR confidence where applicable. Native PDF confidence remains `null`; it is not synthesized as an OCR score. `cell_ocr_data` remains a compatibility alias during the contract migration.

The backend maps evidence words to a table cell only when geometric assignment is sufficiently unambiguous. Candidate generation uses a SymSpell-style deletion index followed by exact edit-distance verification and similarity ranking. It incorporates confidence, protected column context, accepted same-context corrections, and document-wide term repetition supplied as a bounded token-count map. The current offline bilingual vocabulary is a project-maintained seed corpus for invoice, procurement, and shipping terminology; it is not a comprehensive Indonesian or English dictionary. No remote lookup is required.

Suggestions remain proposals. The frontend does not replace a token until the user selects **Ganti**; **Abaikan** suppresses that candidate for the current in-memory table. Raw word evidence remains unchanged, while the effective cell value and correction provenance are maintained separately. **Lihat sumber** navigates to the source page and highlights the word/cell bounding box in the PDF viewer. Single-PDF and multi-document workflows scope candidate data to their own document.

Only accepted single-token decisions are stored in browser-local IndexedDB. The existing database name, object store, and version are retained so the upgrade does not discard existing entries. The correction engine reads accepted rules internally; no Library history, delete/clear, import, or export controls are exposed. Raw document text, filenames, bounding boxes, and complete cell values are not stored in the correction history.

Smart Review continues to report structural/geometric findings independently. A correction candidate never resolves or removes a Smart Review finding. The complete Phase 6 scope, touched-file manifest, tests, and verification limits are recorded in `docs/phase6-acceptance.md`.

### Smart Review report contract (Phase 4D/4E)

Each extracted table carries a read-only `smart_review_report` built from existing `review_issues`. Findings are grouped by explicit table row; cell-level details remain separate within the item. Multi-row issues are attached to each referenced row. An issue without a valid row reference stays unresolved rather than being located from an approximate bounding box. The page result includes `smart_review_summary`.

Smart Review handles geometry and structural integrity only. OCR spelling candidates belong to the separate OCR Correction Suggestions workflow implemented in integrated Phase 6. The two reports have separate schemas and status handling. Neither report mutates canonical `headers` or `rows`.

The Phase 4E review and correction workflow decision is documented in `docs/phase4e-final-audit-review-design.md`.

## OCR correction dictionary engine

OCR correction uses a local Hunspell adapter (`spylls`) with pinned Indonesian, English-US, and English-UK `.aff`/`.dic` payloads, plus a project-curated domain vocabulary and SymSpell-style candidate index. The setup script installs upstream dictionaries once and verifies each file against a pinned upstream Git blob ID. After setup, dictionary lookup and suggestions are offline. Hunspell only provides lexical validity and suggestions; DocuFlow still performs contextual candidate ranking, protected-value checks, and explicit user approval. Raw OCR/native evidence remains immutable. Spylls does not implement every rare Hunspell directive or full morphological analysis; see `hunspell-dictionaries.md` for the tested compatibility boundary.
