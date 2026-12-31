# Arsitektur DocuFlow

Dokumen ini menjelaskan bagian-bagian DocuFlow dan bagaimana sebuah dokumen diproses dari upload sampai menjadi tabel di layar. Cara instalasi ada di [DEPLOYMENT.md](../DEPLOYMENT.md), dan alasan di balik aturan ekstraksi ada di [DECISIONS.md](DECISIONS.md).

## Komponen

```text
Browser (Vite + PDF.js)
        |  /api/*
        v
Nginx (container frontend)
        |
        v
FastAPI (container backend, satu proses)
        |-- antrean job dan scheduler sumber daya
        |-- PyMuPDF dan PDF.js (Node): teks dan garis halaman digital
        |-- RapidOCR + ONNX Runtime: halaman scan
        |-- LibreOffice, Pillow: konversi Word dan gambar ke PDF
        |-- SQLite: sesi browser dan progres job
        '-- folder data: upload sementara, cache, hasil job
```

Saat pengembangan, `npm run dev` menjalankan Vite di `127.0.0.1:5173` dan Uvicorn di `127.0.0.1:8000`. Vite meneruskan `/api` ke backend. Di server, Nginx menyajikan hasil build frontend dan meneruskan `/api` ke container backend. Titik masuk backend adalah `backend.main:app`.

## Alur satu dokumen

1. Kalau file berupa Word atau gambar, browser mengirimnya ke `POST /api/documents/convert` dan menerima PDF. PDF itu yang dipakai untuk pratinjau dan ekstraksi.
2. Browser membuat ID progres (`POST /api/documents/inspect/progress/{id}/start`), lalu mengunggah PDF ke `POST /api/documents/inspect` dengan `async_job=true`. Server menyimpan file dengan nama acak, memasukkannya ke antrean, dan langsung menjawab HTTP 202.
3. Scheduler (`backend/runtime/resource_scheduler.py`) menjalankan job kalau ada CPU dan RAM yang cukup. Selama menunggu, browser melihat posisinya di antrean.
4. `document_parser.inspect_pdf()` memeriksa setiap halaman. `page_classifier.py` menentukan apakah halaman itu digital atau scan berdasarkan teks bawaan dan luas gambar di halaman.
   - Halaman digital dibaca dari teks dan garis di dalam PDF (PyMuPDF, dibantu PDF.js lewat `pdfjs_native.py`).
   - Halaman scan dirender, diluruskan, dibersihkan dari stempel berwarna, lalu dibaca OCR (`ocr_adapter.py`). Deteksi teks memakai RapidOCR, sedangkan pembaca teksnya PP-OCRv6 small.
5. `table_extraction/pipeline.py` mencari tabel di halaman, menyusun baris dan kolom, mengisi judul tabel, menjalankan pemeriksaan silang, dan memberi tanda kuning pada bagian yang meragukan.
6. Browser memantau progres lewat `GET /api/documents/inspect/progress/{id}`. Begitu halaman digital selesai, hasil sementara bisa diambil dari `.../jobs/{id}/partial` sehingga tabel digital tampil lebih dulu.
7. Setelah job selesai, browser mengambil hasil lengkap dari `GET /api/documents/inspect/jobs/{id}/result` (JSON yang dikompres gzip), lalu langsung menghapus salinannya di server.
8. Di browser, tabel ditampilkan, bisa dikoreksi, dicari kata yang perlu Saran, disimpan ke Riwayat (IndexedDB), dan diekspor. Ekspor Excel dibuat di server (`/api/documents/export/xlsx` dan `/workbook`) dari tabel yang dikirim browser, termasuk koreksinya.

Kalau dokumen yang sama diunggah lagi oleh sesi yang sama dan versi mesin ekstraksinya belum berubah, hasilnya diambil dari cache.

## Backend

| Folder | Isi |
| --- | --- |
| `backend/api/routes/` | Endpoint dokumen (konversi, upload, progres, hasil, cache), ekspor Excel, sesi, dan health. |
| `backend/engine/` | Pemrosesan dokumen: klasifikasi halaman, OCR, ekstraksi tabel, konversi, dan pembuatan Excel. |
| `backend/runtime/` | Antrean job, scheduler CPU/RAM, dan deteksi sumber daya mesin atau container. |
| `backend/cache/` | Cache hasil, hasil job yang menunggu diambil, dan pembersihan berkala. |
| `backend/sessions/` | Sesi browser anonim dan progres job di SQLite. |
| `backend/config/` | Pembacaan konfigurasi dari environment dan `.env`. |

File penting di `backend/engine/`:

- `document_parser.py`: mengatur proses per halaman dan menggabungkan hasilnya.
- `page_classifier.py`: menentukan halaman digital atau scan.
- `ocr_adapter.py`: render halaman, pelurusan, penghapusan stempel, OCR, dan cache OCR per halaman.
- `pdfjs_native.py` dan `pdfjs_table_bridge.mjs`: membaca teks dan garis PDF digital lewat PDF.js.
- `render_budget.py`: membatasi ukuran render supaya halaman raksasa tidak menghabiskan memori.
- `document_conversion.py`: konversi Word (LibreOffice) dan gambar (Pillow, PyMuPDF) ke PDF.
- `book_xlsx.py` dan `layout_xlsx.py`: Excel semua halaman dan Excel yang meniru tata letak tabel.
- `hitung_xlsx.py`: sheet *Pengecekan* untuk cek Hitung. Nilai yang dipakai ditulis di sheet, dan kolom hasilnya berupa rumus Excel (`=B9*C9`, `SUMPRODUCT` dengan kolom *Ikut*, `IF(ROUND(ABS(...),8)<=toleransi,"✓","✗")`). Sheet ini ditulis setelah `neutralize_formulas`, karena rumusnya memang disengaja; nilai dari dokumen tetap disimpan sebagai teks. `add_row_formulas` (v2.42) menaruh cek per baris sebagai kolom rumus di samping tabelnya di sheet data (`book_xlsx.py` dan `layout_xlsx.py`), memakai sel di baris yang sama.
- `snip_xlsx.py`: Excel dari tab Snip (sheet *Text snip* dengan angka, tanggal, dan catatan asal tiap sel, ditambah satu sheet per Table snip).

### Ekstraksi tabel

Semua ada di `backend/engine/table_extraction/`, diatur oleh `pipeline.py`. Kelompok utamanya:

- Deteksi tabel: `native_detector.py` (tabel bergaris di PDF digital), `ocr_raster_detector.py` (garis tabel di gambar scan), `geometry_extraction.py` (tabel tanpa garis, dari posisi teks), `table_classifier.py` (membedakan tabel, formulir, dan bukan tabel), `reconciliation.py` (memilih kandidat yang paling cocok).
- Header dan kolom: `header_resolver.py`, `ocr_geometry.py` (header dan baris dari posisi kata OCR), `column_split.py`, `table_titles.py`.
- Garis tipis: `faint_rules.py` (v2.47) mencari garis tabel yang pudar, putus-putus, atau miring di gambar scan dengan menghitung suara dari potongan-potongan pendek. Hanya dipakai kalau `ocr_raster_detector.py` tidak menemukan tabel yang sama. `form_headers.py` menyamakan nama kolom antar halaman formulir yang sama kalau cetakannya terlalu pudar untuk dibaca.
- Barang tanpa garis pemisah: `open_rows.py` (v2.42) memisah satu baris grid yang tinggi menjadi satu baris per barang, untuk tabel yang hanya bergaris kolom. Dipakai oleh `native_detector.py` dan `ocr_raster_detector.py`. Tabel tanpa garis kolom ditangani dengan aturan yang sejenis di `geometry_extraction.py`. `document_parser.py` lalu menyambung sisa deskripsi di awal halaman ke barang terakhir halaman sebelumnya.
- Baris: `row_reconstructor.py`, `row_repair.py` (baris bernomor), `table_continuation.py` (tabel yang bersambung ke halaman berikutnya), `parent_child.py` (judul grup dan item di bawahnya).
- Perbaikan nilai scan: `numeric_recovery.py`, `ocr_text_recovery.py`, `scan_cell_repairs.py`, `occlusion_repair.py` (sel tertutup stempel atau coretan), `column_vocabulary.py`.
- Kolom khusus: `signature_cells.py` (kolom Paraf/TTD berisi ✓ atau kosong), `key_value_extraction.py` (panel label dan nilai), `summary_extraction.py` (blok total).
- Pemeriksaan dan tanda kuning: `consistency_checks.py` (misalnya Qty × harga dibanding jumlah), `validation.py`, `smart_review.py` (alasan setiap tanda, dikelompokkan per baris), `structural_recognition.py` (anotasi asal setiap sel).
- Kamus: `hunspell_adapter.py`, `local_dictionary.py`, dan `symspell_index.py`. Kamus Hunspell (Indonesia dan Inggris) dipakai antara lain untuk memulihkan spasi yang hilang di kata hasil OCR. Rinciannya di [hunspell-dictionaries.md](hunspell-dictionaries.md).

Hasil tabel selalu membawa `headers` dan `rows` untuk ditampilkan, ditambah koordinat sumber setiap baris dan sel, tanda tinjau, dan alasannya. Isi asli dari PDF atau OCR tidak pernah ditimpa; koreksi pengguna disimpan terpisah.

Tabel dari *Pilih area tabel* dibuat oleh `backend/engine/area_table.py` lewat `POST /api/documents/area-table`. Browser mengirim kata-kata di dalam kotak yang ditarik pengguna (dari `ocr_words` hasil OCR halaman itu, atau dari teks PDF lewat PDF.js) beserta garis kolomnya, dan server menyusunnya menjadi baris dan kolom. Tidak ada file yang diunggah ulang dan tidak ada yang disimpan di server.

Cek Hitung ikut dikirim dalam permintaan ekspor (`checks` di `/api/documents/export/xlsx`, `/api/documents/export/workbook`, dan `/api/snips/export/xlsx`), lalu ditulis ke sheet *Pengecekan*. Setiap baris cek per baris membawa sel tabel yang dipakainya (`cells`: kunci tabel, baris, kolom), dan setiap tabel di ekspor membawa asal tiap barisnya (`hitung_key` pada ekspor per halaman, `row_refs` pada blok Ekspor dokumen), sehingga server bisa menaruh rumusnya di baris yang benar, termasuk tabel bersambung yang digabung. Isian yang tidak berbentuk benar diabaikan, bukan membuat ekspor gagal.

Ekspor tab Snip lewat `POST /api/snips/export/xlsx`. Browser mengirim isi sesi Snip (nama dan tipe kolom, isi tiap sel beserta halaman asalnya, dan Table snip); server hanya menyusun file Excel dan tidak menyimpan apa pun. Pembacaan angka dan tanggal dilakukan di browser dan dicek ulang di server sebelum ditulis sebagai angka atau tanggal Excel. Batasnya sama dengan ekspor lain (32 MB, 500 ribu sel).

Endpoint `/documents/compare` dan `/documents/corrections/suggest` masih ada dari tahap pengembangan sebelumnya, tetapi tidak dipanggil oleh tampilan saat ini.

## Frontend

Frontend memakai Vite dengan JavaScript biasa (tanpa framework) dan PDF.js untuk pratinjau. File di `frontend/src/js/`:

- `app.js`: titik masuk, memilih alur kerja.
- `single-pdf.js`, `multi-document.js`, `history-view.js`: tiga alur kerja (Single PDF dan Digital / Scan, Multi-document, Riwayat).
- `hitung-formula.js`, `hitung-panel.js`, `hitung-sources.js`: 🧮 Hitung. `hitung-formula.js` membaca rumus (+ − × ÷, kurung, Σ, %), menghitung nilai tunggal dan daftar (per baris, dengan satu nilai berlaku untuk semua baris), dan mencocokkan angka (toleransi satu satuan digit terakhir yang tercetak), teks (✓/≈/✗), dan tanggal, tanpa DOM. `hitung-panel.js` adalah panelnya (label, kotak rumus, daftar hasil, kolom hasil di tabel, kotak berwarna di PDF) dan tidak tahu asal nilainya; Single PDF dan Snip memberinya adapter. `hitung-sources.js` membaca nilai dari tabel hasil ekstraksi lewat `hitung_key` yang disimpan di tabel, supaya label tetap menunjuk tabel yang sama setelah diedit, diambil ulang, atau dibuka dari Riwayat. Sejak v2.42 satu label kolom bisa berisi kolom yang sama dari beberapa tabel: tabel bersambung (`continuation_group` dari backend) ikut otomatis, dan Ctrl + klik judul kolom menyambung atau melepas bagian lain. Label juga bisa berupa rentang sel (ditarik, atau klik lalu Shift + klik), termasuk rentang yang berlanjut ke halaman berikutnya. Label dan cek disimpan di `result.hitung` (Riwayat) atau di sesi Snip.
  Sejak v2.45 `hitung-panel.js` juga menyimpan langkah untuk Urungkan dan Ulangi: `update()` membandingkan label, rumus, dan cek dengan keadaan sebelumnya dan mencatat satu langkah kalau ada yang berubah. `sumUp()` memasang Σ pada kolom yang sudah ada di rumus.
  Sejak v2.46 panel juga mendaftar isi yang bukan angka (`problemList`) dan bisa membetulkan sel di tabel lewat `writeCell` dari `hitung-sources.js`.
- `page-layout.js` (v2.47): tampilan *Kiri–kanan* dan *Atas–bawah*, tab Digital dan Scan, dan lebar kolomnya (`--sheet-width`). `page-filter.js` menyusun keterangan halaman yang tidak ditampilkan di Digital / Scan.
- `table-places.js` (v2.45.1): pengenal untuk setiap baris dan kolom tabel (`hitung_places` di tabel). `table-edit.js` memindahkannya bersama isi tabel, dan `hitung-sources.js` memakainya untuk mencari kolom sebuah label. Tabel yang belum pernah diubah susunannya tidak menyimpan apa pun; pengenalnya sama dengan nomor urutnya.
- `snip-workflow.js`: tab Snip (antrean dokumen, pratinjau, Text snip, Table snip, Salin, Ekspor Excel, dan penyimpanan sesi di localStorage). Status sesinya dipegang `snip-session.js` (kolom, dokumen, isi sel, Urungkan/Ulangi, Table snip) tanpa DOM, dan pembacaan teks di dalam kotak, angka, serta tanggal ada di `snip-values.js`. Seperti Riwayat, membuka tab Snip tidak menghapus pekerjaan yang sedang terbuka di Single PDF atau Multi-document.
- `api.js`: semua request ke backend, termasuk upload, pemantauan progres, dan pengambilan hasil.
- `extraction-table.js`: tampilan tabel, tanda kuning, koreksi, salin, dan ekspor.
- `table-edit.js`, `table-edit-menu.js`: perubahan susunan tabel (sisip/hapus baris dan kolom, header, pisah/gabung kolom dan baris), menu klik kanan, Urungkan/Ulangi, dan Kembalikan ke hasil asli. Setiap perubahan ikut menggeser data pendamping tabel (koordinat sumber, tanda kuning, koreksi) supaya tetap menunjuk ke sel yang benar.
- `cell-select.js`, `cell-merge.js`, `cell-drag.js` (v2.42): memilih beberapa sel dengan menarik mouse atau Shift + klik, menggabungkannya jadi satu sel, dan gerakan menarik yang juga dipakai Hitung untuk rentang.
- `ask-dialog.js` (v2.42): pertanyaan singkat dengan beberapa tombol, dipakai sebelum mengganti dokumen dan sebelum menggabungkan angka.
- `table-lines.js`, `line-arrange.js`, `printed-lines.js` (v2.43): *Atur garis*. `table-lines.js` membaca garis sebuah tabel, memberi setiap kata di tabel posisi di halaman, lalu menyusun ulang tabel dari garis yang baru; tanpa DOM, jadi bisa diuji sendiri. `line-arrange.js` menggambar garisnya di atas pratinjau (`openOverlay` di `pdf-viewer.js`), menangani mouse dan keyboard, dan menampilkan pratinjau tabel. `printed-lines.js` mencari garis yang tercetak di gambar halaman untuk menebak header bertingkat. Hasilnya disimpan oleh `applyArrangement` di `table-edit.js` sebagai satu perubahan. Semuanya berjalan di browser.
- `drop-files.js` (v2.42): menerima file yang ditarik ke halaman, untuk semua tab, dan bertanya dulu kalau ada dokumen yang masih terbuka.
- `area-select.js`: mode *Pilih area tabel* (kotak dan garis kolom di pratinjau, pratinjau tabel, Ambil tabel) dan *Ambil ulang tabel* (Ganti Tabel N, Tambah sebagai tabel baru, konfirmasi kalau tabel lama sudah diedit).
- `area-geometry.js`: posisi baris data tabel di halaman, garis kolom dari sel-selnya, dan tabel mana yang tertimpa kotak pilihan.
- `pdf-viewer.js`, `workspace-keys.js`, `table-maximize.js`: pratinjau PDF, zoom, tombol keyboard, dan popup ⤢ Perbesar. Sejak v2.40 pratinjau juga bisa menampilkan kotak penanda berlabel (`setMarks`) untuk isian Snip yang sudah diambil.
- `table-zoom.js` (v2.44): zoom tabel di kanan bawah panel, termasuk *Pas* yang menghitung ukuran supaya semua kolom terlihat.
- `full-screen.js` (v2.43.1): tombol *Layar penuh* di header dan di popup ⤢ Perbesar.
- `document-suggestions.js`, `suggestion-panel.js`, `correction-library.js`: fitur Saran. Kata yang dicurigai dicari dari teks yang berulang di dokumen yang sama, dan penggantian yang disetujui disimpan di IndexedDB untuk dokumen berikutnya.
- `history-store.js`: penyimpanan Riwayat di IndexedDB, dengan umur 24 jam.
- `document-input.js`: format file yang diterima dan konversi Word/gambar sebelum diproses.
- `progress.js`, `elapsed-timer.js`, `concurrency.js`: tampilan progres, penghitung waktu, dan pembatas jumlah pekerjaan yang berjalan bersamaan di browser.

## Sesi dan data

- Tidak ada login, akun, atau peran. Setiap browser mendapat token sesi acak di cookie HttpOnly. Database hanya menyimpan hash SHA-256 dari token itu, token CSRF, dan waktu kedaluwarsanya (default 24 jam).
- Setiap job terikat ke sesi pemiliknya. Sesi lain tidak bisa melihat progres atau hasilnya.
- SQLite berjalan dalam mode WAL. Lokasinya `backend/storage/data/docuflow.sqlite3`, bisa diubah lewat `DOCUFLOW_DATABASE_PATH` atau `DOCUFLOW_DATA_DIR`.
- Progres job hanya menyimpan angka dan status, bukan isi dokumen.
- Job yang masih berjalan saat server restart ditandai terhenti, dan browser langsung meminta pengguna mengunggah ulang.

Umur data di server:

| Data | Umur |
| --- | --- |
| File upload sementara | selama antre dan diproses (dibersihkan paling lambat 30 menit kalau tertinggal) |
| Cache hasil ekstraksi | 24 jam |
| Cache OCR per halaman | 24 jam |
| Hasil job | sampai diambil browser, paling lama 1 jam |
| Sesi | 24 jam |

Pembersihan berjalan saat start dan setiap 30 menit. Ukuran cache dibatasi 5% ruang disk (minimal 512 MB untuk cache hasil dan 256 MB untuk cache OCR). Menghapus dokumen dari Riwayat juga menghapus cache hasil dan cache OCR-nya di server. Kalau pembersihan gagal, kegagalannya dicatat di log tanpa menghentikan pemrosesan dokumen.

## Tes

```powershell
python -m pytest -q
node --test tests/*.mjs
npm run build
```

Tes backend dan frontend ada di `tests/`. Beberapa tes scan butuh model OCR dari `python tools/fetch_ocr_models.py`. Benchmark dan audit tambahan ada di `tools/` (lihat bagian Pengembangan di [README](../README.md)).

Dokumen lama tentang tahap pengembangan sebelumnya masih disimpan sebagai arsip: [phase4e-final-audit-review-design.md](phase4e-final-audit-review-design.md) dan [phase6-acceptance.md](phase6-acceptance.md).
