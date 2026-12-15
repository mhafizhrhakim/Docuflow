# DocuFlow — ekstraksi tabel dari PDF, Word, dan gambar untuk audit

DocuFlow adalah aplikasi web internal yang membaca tabel dari invoice, PO, packing list, laporan, dan dokumen sejenis (PDF, Word .docx, atau gambar PNG/JPG), lalu menampilkannya sebagai tabel yang bisa dicek, dikoreksi, disalin, dan diekspor ke Excel/CSV. Pemakainya tim audit (sekitar 1–3 orang sekaligus). Aplikasi ini berjalan sepenuhnya di server kantor: tanpa layanan cloud, tanpa API eksternal, dan tanpa LLM.

PDF digital dibaca dari teks aslinya. PDF hasil scan dibaca dengan OCR lokal (RapidOCR + ONNX Runtime, di CPU). Satu PDF boleh campuran digital dan scan; tiap halaman diperlakukan sesuai jenisnya. File Word dan gambar diubah dulu ke PDF di server (Word lewat LibreOffice, jadi PDF digital; gambar jadi halaman scan), lalu diproses dengan jalur yang sama.

> Hasil ekstraksi adalah alat bantu baca. Sel yang meragukan ditandai kuning dan harus dicocokkan dengan dokumen asli. Panduan untuk pengguna: [docs/PANDUAN_PENGGUNA.md](docs/PANDUAN_PENGGUNA.md), juga tersedia di aplikasi lewat tombol **? Panduan**.

## Fitur

| Fitur | Ringkasnya |
|---|---|
| **Format masuk** | PDF, Word (.docx), PNG, JPG/JPEG. Word dan gambar diubah ke PDF di server sebelum ekstraksi (v2.20). |
| **Single PDF** | Satu dokumen: pratinjau, klasifikasi per halaman (digital/scan), tabel per halaman. Hasil halaman digital langsung tampil sambil halaman scan masih dibaca OCR (v2.23). |
| **Digital / Scan** | Seperti Single PDF, tetapi hanya satu jenis halaman: "Hanya halaman digital" (tanpa OCR, paling cepat) atau "Hanya halaman scan" (v2.23). |
| **Multi-document** | Beberapa dokumen sekaligus (boleh campur PDF/Word/gambar); satu kartu per dokumen dengan progres masing-masing. |
| **Riwayat** | Dokumen yang diekstrak 24 jam terakhir bisa dibuka lagi tanpa ekstraksi ulang. Disimpan di browser pemakai (IndexedDB), termasuk koreksinya, dan terhapus otomatis setelah 24 jam. **Buka** menampilkan hasil di layar asalnya: dari Single PDF atau Digital / Scan di layar Single PDF, dari Multi-document sebagai kartu (v2.35). |
| **Pembaca teks scan** | PP-OCRv6 small (v2.23). Pada delivery note scan asli: semua baris dan Qty terbaca, nama barang persis sama dengan aslinya 97% (sebelumnya 72%). Tabel yang bersambung ke beberapa halaman diekspor sebagai satu tabel. |
| **Deteksi tabel** | Tabel bergaris, bergaris horizontal saja, zebra, tanpa garis, dan tabel yang hanya punya garis di bawah header. Mendeteksi beberapa tabel per halaman dan tabel lanjutan antarhalaman, tanpa aturan khusus per vendor atau per file. Kolom berlabel simbol saja (mis. "%" di bawah "Discount"), baris kelompok "Type: …" di antara barang, dan tabel rapat satu baris teks juga terbaca, digital maupun scan miring (v2.24). Sel yang tertutup cap tidak diisi teks cap; kalau tidak terbaca jelas, sel dibiarkan kosong dan ditandai periksa (v2.25). Batas kolom mengikuti celah kosong di badan tabel, bukan titik tengah antarlabel header, dan baris scan dibagi di celah antarbarang, sehingga kode dan deskripsi tidak lagi tercampur. Satuan yang benar seperti "PR" tidak lagi diganti menjadi "PC" (v2.26). Pemeriksaan silang otomatis menandai baris yang Qty × harga ≠ jumlah dan sel kode atau angka yang berisi kata nyasar; judul "Unit Price" di atas angka rata kanan tidak lagi terbelah (v2.27). Baris yang tertutup cap, tulisan yang melewati garis kolom, dan kode berulang yang beda satu angka ikut ditandai (v2.28). Tinta stempel berwarna dihapus sebelum OCR; nomor barang yang tertutup stempel tidak lagi hilang, teks stempel tidak masuk ke sel, dan baris yang terbelah coretan disatukan lagi (v2.29). Kolom Unit yang tercetak rapat dan menempel ke kolom sebelahnya dipisah lagi, kode dua baris tetap utuh, dan kode barang di Excel tidak diberi pemisah ribuan (v2.30). Uji OCR berat (12 kondisi scan): baris yang nomornya tidak terbaca atau menempel ke kode tidak lagi hilang, judul dua kata seperti "Nama Barang" tidak lagi terbelah jadi dua kolom di scan buram, angka tunggal yang terlewat ("0", "2") dibaca ulang atau ditandai, dan "40× 30" atau "1/2°" dari OCR ditulis kembali sebagai "40 x 30" dan 1/2" (v2.31). Item yang punya Qty/harga sendiri tidak lagi ditampilkan dua kali sebagai "judul grup" (v2.31.2). |
| **Nama tabel** | Dari judul yang tercetak di atas tabel; kalau tidak ada, dari nama kolom. Bisa diganti manual. |
| **Tanda tinjau** | Baris/sel yang meragukan ditandai kuning, termasuk angka yang terlewat OCR. Satu catatan kecil di atas tabel menyebut jumlahnya; alasan tiap tanda muncul saat kursor diarahkan ke sel kuning (rincian lengkap bisa dibuka). |
| **Koreksi** | Klik dua kali sel atau header untuk mengubah. Koreksi ikut ke ekspor dan riwayat. |
| **Saran (n)** | Kata hasil OCR yang kemungkinan salah baca, diambil dari teks yang berulang di dokumen yang sama ("Ordered trom catalog" di antara 40 baris "Ordered from catalog" → *trom → from*). Kata itu bergaris bawah ungu di sel; Ganti, Ganti semua (semua halaman), Abaikan, atau Lihat (buka sel dan sorot sumbernya di PDF). Angka tidak pernah disarankan dan tidak ada yang berubah tanpa persetujuan. Penggantian yang disetujui diingat untuk dokumen berikutnya di kolom yang sama (v2.36). |
| **Ekspor** | Per halaman (CSV, atau Excel yang mirip dokumen plus sheet data), semua halaman (Excel sheet per halaman + Daftar Isi; CSV per halaman dalam ZIP), dan gabungan Multi-document (sheet per dokumen). |
| **Antrean** | Tidak ada batas jumlah antrean. Pengguna melihat "antrean ke-N" dan halaman scan tidak gagal hanya karena antre. |
| **Baris bernomor** | Baris yang hanya berisi nomornya (hari libur berarsir di formulir lembur, baris kosong bernomor), baris yang hanya terisi sedikit ("3 \| x \| x \| Izin Sakit"), dan baris di atas footer seperti "Jumlah Lembur :" tetap menjadi baris sendiri sesuai nomornya. Nomor baris tidak pernah lagi ditumpuk menjadi satu sel ("20 / 21 / 22"); nomor di arsiran gelap yang tidak terbaca menjadi baris dengan sel nomor kosong di posisinya (v2.33). |
| **Kolom Paraf / TTD** | Kolom yang judulnya Paraf, TTD, Tanda tangan, atau Signature berisi ✓ kalau ada coretan di sel itu dan kosong kalau tidak ada, bukan huruf acak hasil OCR ("WM", "mw"). Coretan diukur di bagian tengah sel dan dibandingkan dengan sel kosong di baris yang sama, jadi arsiran abu-abu dan paraf yang melebar dari baris sebelah tidak ikut terhitung. Bacaan OCR asli tetap ada di tooltip. Kolom "Diketahui oleh" / "Disetujui oleh" tidak diubah (v2.34). |
| **Pratinjau & keyboard** | Zoom 25%–800% (Ctrl + scroll atau cubit touchpad, di titik kursor), tarik untuk menggeser, dan tombol keyboard ala Adobe Acrobat: ← → Home End untuk halaman, Ctrl+= / Ctrl+− / Ctrl+0 untuk zoom. Klik baris tabel menyorot sumbernya di PDF tanpa mengubah zoom (v2.34). |
| **Perbesar tabel** | Tombol ⤢ Perbesar membuka tabel hasil ekstraksi sebagai popup di separuh layar: digital di kiri, scan di kanan, dan di Multi-document di sisi kartunya. Pratinjau PDF halaman yang sama ikut terbuka di separuh lainnya untuk dicocokkan; tutup dengan ✕ atau Esc (v2.33). |
| **Keandalan** | Halaman scan kosong ("Halaman kosong"), scan yang terputar 90° ("Halaman terputar"), PDF rusak/terpotong (peringatan merah, bagian yang masih terbaca tetap tampil), PDF berpassword, dan gambar di atas ±180 megapiksel diberi pesan yang jelas. Satu langkah deteksi yang error dilewati tanpa menggagalkan halaman, OCR dicoba ulang sekali, halaman berukuran ekstrem tidak lagi membuat server kehabisan memori, dan job yang terputus karena server restart langsung meminta upload ulang (v2.32). |

## Cara kerja singkat

```
Browser (Vite + PDF.js)                      Backend (FastAPI, satu proses)
───────────────────────                      ─────────────────────────────────────────
Word/gambar ──────► /documents/convert ──► LibreOffice (docx) / Pillow+PyMuPDF (PNG/JPG)
 PDF hasilnya ◄─────────────────────────── (PDF deterministik: file sama = SHA sama)
pilih PDF ──upload──► simpan sementara (disk) ──► antrean (job_queue, tanpa batas)
                                               ──► scheduler adaptif (CPU/RAM live)
progress (polling ◄── status job)              ──► per halaman:
                                                     digital → teks & garis PDF (PyMuPDF)
                                                     scan    → render → luruskan/putar →
                                                               OCR RapidOCR (PP-OCRv5)
                                               ──► rekonstruksi tabel (grid bergaris,
                                                   raster, geometri tanpa garis), judul,
                                                   validasi & tanda tinjau
hasil JSON (gzip) ◄─────────────────────────── hasil job (dihapus begitu diambil)
render tabel, koreksi, ekspor, riwayat 24 jam (IndexedDB)
Excel ◄── POST tabel yang dipegang browser ──► openpyxl (book_xlsx / layout_xlsx)
```

## Teknologi dan struktur

- **Frontend** (`frontend/`): Vite, HTML/CSS/JavaScript biasa, PDF.js.
  - Entry `src/js/app.js`.
  - Tampilan tabel, koreksi dan ekspor di `extraction-table.js`.
  - Workflow di `single-pdf.js`, `multi-document.js` dan `history-view.js`.
  - Penyimpanan riwayat di `history-store.js`.
- **Backend** (`backend/`): FastAPI, PyMuPDF, RapidOCR + ONNX Runtime, OpenCV, openpyxl, Pillow; LibreOffice (headless) untuk Word.
  - `api/routes/`: endpoint dokumen, ekspor, sesi, health.
  - `engine/document_parser.py`: orkestrasi per halaman.
  - `engine/ocr_adapter.py`: OCR, cache OCR, pelurusan/rotasi halaman.
  - `engine/table_extraction/`: deteksi dan rekonstruksi tabel (`pipeline.py`, `geometry_extraction.py`, `ocr_raster_detector.py`, `table_titles.py`, dan lain-lain).
  - `engine/book_xlsx.py` dan `engine/layout_xlsx.py`: pembuatan Excel.
  - `engine/document_conversion.py`: Word (.docx) dan gambar (PNG/JPG) → PDF.
  - `runtime/`: scheduler sumber daya adaptif, antrean job, deteksi CPU/RAM/disk.
  - `cache/`: cache hasil, hasil job, pembersihan berkala.
  - `sessions/`: sesi browser anonim dan status job di SQLite.
- **Tes** (`tests/`): pytest untuk backend, `node --test` untuk frontend.
- **Alat** (`tools/`): benchmark multi-tabel, rekam/putar ulang OCR (`diagnostics/`), cek keamanan repo (`repo_safety_check.py`). Bukan bagian dari aplikasi.
- **Docker**: `Dockerfile` dan `docker-compose.yml` (frontend Nginx + backend). Model OCR, LibreOffice Writer, dan font pengganti Calibri/Arial/Times dimasukkan ke image saat build.
- **Dokumentasi**:
  - [DEPLOYMENT.md](DEPLOYMENT.md): instalasi server, konfigurasi, operasi, troubleshooting.
  - [docs/DECISIONS.md](docs/DECISIONS.md): riwayat keputusan teknis per versi; baca dulu sebelum mengubah mesin ekstraksi.
  - [docs/architecture.md](docs/architecture.md).
  - [docs/PANDUAN_PENGGUNA.md](docs/PANDUAN_PENGGUNA.md).

## Data, privasi, dan retensi

Tidak ada akun pengguna. Tiap browser mendapat sesi anonim (cookie HttpOnly, 24 jam), dan data satu sesi tidak bisa dibuka sesi lain.

| Data | Lokasi | Berapa lama |
|---|---|---|
| PDF yang diunggah | disk server (`uploads/`) | hanya selama antre dan diproses, lalu dihapus |
| Word/gambar yang diubah ke PDF | disk server (`uploads/`, folder sementara LibreOffice) | hanya selama konversi (detik), lalu dihapus; PDF hasilnya dikirim ke browser |
| Status/progress job (tanpa isi dokumen) | SQLite | sampai job selesai dan kedaluwarsa |
| Hasil job (JSON) | `job-results/` | dihapus begitu browser mengambilnya; paling lama 1 jam |
| Cache hasil ekstraksi | `result-cache/` | paling lama 24 jam; ikut terhapus saat dokumen dihapus dari Riwayat |
| Cache OCR per halaman (teks hasil OCR) | `ocr-cache/` | paling lama 24 jam; ikut terhapus saat dokumen dihapus dari Riwayat |
| Riwayat (PDF + hasil + koreksi; Word/gambar disimpan sebagai PDF hasil konversinya) | **browser pemakai** (IndexedDB) | 24 jam sejak diekstrak, atau sampai dihapus |

Server tidak pernah menyimpan PDF secara permanen. Semua data server ada di satu direktori (`DOCUFLOW_DATA_DIR`; di Docker: volume `docuflow-data`).

## Menjalankan di laptop (pengembangan)

Persyaratan: Python 3.11 dan Node.js 20. Untuk mencoba file Word di laptop, pasang juga [LibreOffice](https://www.libreoffice.org/download/download/) (gratis). Tanpa LibreOffice aplikasinya tetap jalan; hanya file .docx yang ditolak dengan pesan yang jelas, dan footer aplikasi menulis "Word (.docx) belum tersedia". DocuFlow mencari LibreOffice di PATH dan di `C:\Program Files\LibreOffice`; kalau dipasang di tempat lain, isi `DOCUFLOW_SOFFICE_PATH` di `.env`.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements-dev.txt -c backend\requirements.lock
python -m pip install --no-deps rapid-table==3.0.2
npm ci
python tools/fetch_ocr_models.py
npm run dev
```

`tools/fetch_ocr_models.py` memasang model pembaca teks PP-OCRv6 ke folder `models/` (sekali saja; folder ini tidak masuk Git). Tanpa langkah ini aplikasi tetap jalan dengan model lama dan log backend memberi peringatan.

- Aplikasi: http://127.0.0.1:5173
- API: http://127.0.0.1:8000 (dokumentasi di `/docs`, status di `/api/health`)

`npm run dev` menjalankan Vite dan Uvicorn bersamaan. Aktifkan `.venv` dulu. Pada start, log backend menampilkan sumber daya yang dipakai, misalnya `DocuFlow resources: adaptive (cpu_cores=12, document_workers=6, ocr_threads_per_page=3); no fixed caps`.

Versi dependency dikunci (`backend/requirements.txt`, `backend/requirements.lock`, `package-lock.json`). PyMuPDF sengaja dikunci di 1.27.2.3 karena 1.28.x jauh lebih lambat pada PDF dengan banyak vektor. Jangan upgrade tanpa menjalankan tes dan benchmark.

## Deployment di server kantor

Jalur produksi adalah Docker Compose di server internal. Langkah lengkap ada di [DEPLOYMENT.md](DEPLOYMENT.md); intinya:

```bash
cp .env.example .env      # isi DOCUFLOW_FRONTEND_ORIGIN dengan alamat yang dibuka pengguna
docker compose build      # model OCR ikut masuk image; build gagal kalau OCR/PDF.js tidak jalan
docker compose up -d
```

- Frontend Nginx mendengarkan di `127.0.0.1:8080` secara default (`DOCUFLOW_BIND_ADDRESS`, `DOCUFLOW_HTTP_PORT`). Pasang HTTPS dan reverse proxy kantor di depannya.
- Server tidak butuh internet setelah image dibangun.
- Jalankan **satu** instance backend. Antrean, progress dan cache dikelola dalam satu proses.
- **Spesifikasi yang disarankan:** CPU 8 core atau lebih (16 lebih lega), RAM 16 GB atau lebih, disk SSD. Tidak butuh GPU.
- Sejak v2.20 image backend memuat LibreOffice Writer, jadi sekitar 400–500 MB lebih besar dan build pertama lebih lama. Build gagal kalau konversi Word/gambar tidak jalan (`docker/smoke_convert.py`).
- Kalau mesin build tidak boleh mengakses host model OCR, isi `docker/models/` dulu (lihat README di folder itu).

### Demo sementara lewat Ngrok

Selama server kantor belum siap, aplikasi bisa dibuka sementara dari laptop developer:

```powershell
docker compose up --build -d
ngrok http 8080
```

Ngrok hanya untuk demo, bukan production. Laptop, Docker, dan tunnel harus tetap menyala selama aplikasi dipakai. Karena tidak ada login, siapa pun yang memegang URL tunnel bisa mengunggah dan melihat hasil di sesinya. Bagikan URL hanya ke pengguna yang diizinkan, dan batasi aksesnya dengan kontrol Ngrok yang tersedia. Hentikan dengan `Ctrl+C`, lalu `docker compose down`.

## Sumber daya dan kinerja

Tidak ada batas tetap (sejak v2.16). Jumlah dokumen paralel, jumlah halaman OCR paralel dan thread per halaman dihitung dari jumlah core (menghormati batas container). RAM bebas dicek terus selama berjalan. Server yang lebih besar otomatis memproses lebih banyak halaman sekaligus tanpa perlu disetel.

- Upload tidak dibatasi ukurannya; hanya ditolak kalau disk tidak cukup (HTTP 507).
- Jumlah halaman PDF tidak dibatasi.
- Kalau RAM sedang penuh oleh program lain, kerja tetap jalan satu per satu, tidak gagal.
- `/api/health` → `resources` menampilkan kapasitas saat ini dan isi antrean.
- Batas tetap tetap bisa dipasang lewat `.env` (lihat `.env.example`). Batas yang aktif tercantum di log saat start.

Koneksi internet hanya memengaruhi upload PDF dan unduh hasil (hasil JSON dikompres gzip). OCR dan ekstraksi sepenuhnya memakai CPU server.

## Keamanan

- DocuFlow **tidak punya login**, dan ini disengaja. Pasang hanya di jaringan kantor atau di balik VPN/SSO kantor. Jangan buka langsung ke internet publik.
- Cookie sesi HttpOnly; semua endpoint yang mengubah data memakai token CSRF; production mewajibkan origin frontend yang eksplisit.
- Riwayat disimpan di browser. Pada PC yang dipakai bersama (satu akun Windows), pengguna lain di PC itu bisa membuka riwayat; minta pengguna menghapus dokumen rahasia setelah selesai.
- Nginx mengirim header Content-Security-Policy: halaman hanya memuat skrip, style, worker, dan API dari server sendiri (v2.32).
- Ekspor Excel, CSV, dan salinan ke clipboard tidak pernah berisi rumus: sel yang diawali `=`, `+`, `-`, atau `@` disimpan sebagai teks. Angka lebih dari 15 digit (NIK, NPWP, nomor rekening) tetap teks supaya digit terakhirnya tidak dibulatkan Excel (v2.32).
- Repo **tidak boleh** berisi PDF asli, rekaman OCR, kunci jawaban, nomor rekening, nomor dokumen asli, atau nama vendor. `python tools/repo_safety_check.py` memeriksa ini sebelum commit (`--all` untuk memeriksa seluruh repo). Daftar nomor dokumen dan nama vendor yang dicek disimpan di `.docuflow-sensitive-terms.txt`, file lokal yang tidak ikut ke repo. Tes yang butuh PDF asli ada di `tests_local/`, juga hanya lokal (`python -m pytest tests_local -q`).

## Konfigurasi penting

Semua ada di `.env.example`, dengan default yang aman untuk kebanyakan server:

| Variabel | Default | Arti |
|---|---|---|
| `DOCUFLOW_FRONTEND_ORIGIN` | — | Alamat yang dibuka pengguna (wajib di production). |
| `DOCUFLOW_DATA_DIR` | `backend/storage/data` | Semua data server. |
| `MAX_UPLOAD_MB`, `MAX_PDF_PAGES` | `0` | 0 = tanpa batas. |
| `INSPECTION_WORKERS`, `OCR_MAX_INFERENCES`, `OCR_INTRA_OP_THREADS` | `auto` | Mengikuti CPU/RAM. |
| `OCR_MODEL` | `ppocrv6-small` | Pembaca teks scan. `ppocrv5` = model lama; keduanya ada di image, ganti cukup restart. |
| `OCR_MODEL_TIER` | `mobile` | Hanya berlaku untuk `OCR_MODEL=ppocrv5`. |
| `DOCUFLOW_SOFFICE_PATH` | kosong | Lokasi `soffice` kalau LibreOffice tidak ditemukan otomatis (hanya untuk laptop; di Docker sudah terpasang). |
| `DOCUFLOW_DOCX_TIMEOUT_SECONDS` | `180` | Batas waktu satu konversi Word ke PDF. |
| `DOCUFLOW_CACHE_IDLE_TTL_SECONDS`, `DOCUFLOW_CACHE_MAX_AGE_SECONDS` | `86400` | Umur cache server, 24 jam. |
| `DOCUFLOW_CACHE_MAX_MB`, `DOCUFLOW_OCR_CACHE_MAX_MB` | `auto` | 5% ruang disk (minimal 512 MB / 256 MB). |

## Pengembangan dan pengujian

```powershell
python -m pytest tests -q
node --test tests/*.test.mjs
npm run build
```

Jangan menjalankan pytest dari root, karena folder `tools/` berisi skrip eksperimen bernama `test_*.py`.

Aturan saat mengubah mesin ekstraksi:

1. Baca [docs/DECISIONS.md](docs/DECISIONS.md) dulu.
2. Jangan menambah aturan khusus per vendor, per nama kolom, atau per file. Semua aturan harus universal.
3. **Naikkan `_CACHE_VERSION`** di `backend/cache/document_result_cache.py` setiap kali hasil ekstraksi bisa berubah. Kalau lupa, pengguna tetap melihat hasil lama dari cache.
4. Jalankan benchmark multi-tabel sebelum dan sesudah perubahan; skor tidak boleh turun:

   ```powershell
   python tools/multitable_benchmark/gen_multitable.py
   python tools/multitable_benchmark/score_multitable.py digital scan
   ```
5. Untuk kasus dari dokumen asli, rekam OCR-nya dengan `python tools/diagnostics/ocr_dump.py "file.pdf"` dan putar ulang dengan `ocr_replay.py`. Rekaman itu berisi isi dokumen: jangan dimasukkan ke repo.
6. Catat perubahan dan alasannya di `docs/DECISIONS.md`.

## Batasan yang diketahui

- Tulisan tangan tidak dibaca.
- Angka yang tertutup stempel atau coretan bisa tidak terbaca. Biasanya sel itu ditandai untuk ditinjau.
- Tabel tanpa garis yang barisnya diawali teks biasa (bukan nomor/kode) hanya dideteksi kalau header-nya bergaris bawah atau berlatar warna. Kalau header-nya juga polos, tabel itu tidak bisa dibedakan dari teks biasa yang kebetulan sejajar.
- Scan buram atau miring parah bisa menghasilkan typo OCR. Spasi yang hilang di dalam kata ("HAMBURGERBUN") dipulihkan hanya kalau celahnya terlihat di gambar dan semua potongannya kata kamus; nama merek atau kata tak dikenal dibiarkan apa adanya.
- Tabel yang bersambung ke beberapa halaman diekspor sebagai satu tabel (header sekali). Di layar, tiap halaman tetap menampilkan bagiannya sendiri supaya bisa dicocokkan dengan halaman PDF di sebelahnya.
- PDF atau Word berpassword tidak bisa dibuka. Word lama (.doc) belum didukung; simpan ulang sebagai .docx.
- Foto HP yang miring perspektif (difoto dari samping), gelap, atau kertasnya melengkung bisa berantakan. Foto yang lurus dari atas dan terang hasilnya setara scan.
- Word dengan font khusus yang tidak ada di server bisa sedikit bergeser tata letaknya setelah diubah ke PDF; isi tabel tetap terbaca.
- Format lain (HEIC, TIFF, WEBP, Excel) belum didukung.
- Halaman scan yang terputar 90° tidak diputar otomatis; aplikasi menandainya "Halaman terputar". Putar halaman itu di PDF lalu upload ulang.
- PDF yang rusak atau terpotong hanya menampilkan bagian yang masih terbaca, dengan peringatan merah. Hasilnya jangan dipakai sebelum file aslinya didapat.
- Halaman yang lebih besar dari A0 (misalnya gambar teknik sepanjang beberapa meter) dirender dengan resolusi yang diturunkan, sehingga sebagian kata kecil bisa hilang.
- Audit v2.32 dan hasil ujinya: [docs/AUDIT_SERAH_TERIMA_v2.32.md](docs/AUDIT_SERAH_TERIMA_v2.32.md).
- Koreksi dan riwayat bersifat per browser; tidak ada kolaborasi atau sinkronisasi antarpengguna.
