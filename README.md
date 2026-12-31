# DocuFlow

**Versi saat ini: v2.47.0** (30 Desember 2026)

Aplikasi web internal untuk mengambil tabel dari invoice, PO, packing list, surat jalan, timesheet, dan dokumen sejenis. File yang bisa dibaca: PDF, Word (.docx), PNG, dan JPG. Tabel hasilnya bisa dicek, dikoreksi, disalin ke Excel, atau diekspor ke Excel/CSV.

Awalnya dibuat untuk tim audit, tapi tidak terbatas di sana. Departemen lain yang sering memindahkan tabel dari dokumen ke Excel, misalnya finance, purchasing, HR, atau logistik, juga bisa memakainya. Tidak ada batas jumlah pemakai. Dokumen yang masuk bersamaan diantre dan dikerjakan sesuai kemampuan server, jadi makin banyak yang memakai, makin terasa pengaruh CPU dan RAM server pada lama proses. Pengaturannya ada di [DEPLOYMENT.md](DEPLOYMENT.md). Semua proses berjalan di server kantor. Aplikasi ini tidak memakai layanan cloud, API dari luar, atau model bahasa (LLM).

Halaman PDF digital dibaca langsung dari teks di dalam file. Halaman hasil scan dibaca dengan OCR yang berjalan di CPU server (RapidOCR dan ONNX Runtime). Satu PDF boleh berisi halaman digital dan scan sekaligus; setiap halaman diproses sesuai jenisnya. File Word diubah dulu menjadi PDF lewat LibreOffice, dan gambar diubah menjadi halaman scan. Setelah itu prosesnya sama dengan PDF biasa.

> Hasil DocuFlow membantu membaca dokumen, tetapi tidak menggantikan pemeriksaan. Sel yang meragukan diberi tanda kuning dan harus dicocokkan dengan dokumen aslinya. Panduan untuk pengguna ada di [docs/PANDUAN_PENGGUNA.md](docs/PANDUAN_PENGGUNA.md) dan bisa dibuka di aplikasi lewat tombol **? Panduan**.

## Yang baru

| Versi | Perubahan |
|---|---|
| v2.47.0 | Tabel scan yang garisnya tipis, putus-putus, atau miring sekarang mengikuti bentuk di kertas. Baris formulir yang sebagian selnya kosong tidak hilang lagi, dan tulisan pulpen biru tidak lagi terhapus karena dikira stempel. Tampilan *Atas–bawah* di Single PDF, dan Digital / Scan menyebut halaman yang tidak ditampilkan. |
| v2.46.0 | Di Hitung, isi yang bukan angka langsung didaftar di bawah rumus dengan pilihan *Betulkan* atau *Jangan dihitung*. Titik yang tertinggal dari OCR (`5.`) dibaca otomatis dan diberi keterangan. Angka yang ikut dihitung bisa dipilih sebelum cek disimpan. |
| v2.45.1 | Label di Hitung tetap menempel ke kolomnya walaupun tabelnya diedit sesudahnya. Kalau kolomnya dihapus, ceknya bilang begitu dan bisa dipilih ulang. Daftar cek lebih ringkas: klik cek untuk melihat letaknya, *Rincian* untuk angkanya. |
| v2.45.0 | Di Hitung: klik judul kolom lalu *Σ Jumlahkan* untuk total satu kolom, dan Ctrl+Z / Ctrl+Y untuk membatalkan atau mengulangi label, rumus, dan cek. Atur garis juga punya Ulangi. |
| v2.44.0 | Zoom tabel di kanan bawah panel. Tombol *Pas* menampilkan semua kolom sekaligus, dan popup ⤢ Perbesar langsung memakainya. |
| v2.43.1 | Tombol *Layar penuh* di kanan atas dan di popup ⤢ Perbesar. |
| v2.43.0 | *▦ Atur garis*: garis kolom, baris, dan header digeser langsung di atas PDF, termasuk header bertingkat. |
| v2.42.0 | Tabel tanpa garis antar barang dipisah per barang, sel yang dipilih bisa digabungkan, jumlah rentang di Hitung, dan file bisa ditarik ke halaman. |

Versi yang sedang berjalan bisa dilihat di `/api/health` (bagian `version`). Riwayat lengkap per versi dan alasan teknisnya ada di [docs/DECISIONS.md](docs/DECISIONS.md).

## Fitur

| Fitur | Keterangan |
|---|---|
| Format file | PDF, Word (.docx), PNG, JPG/JPEG. Word dan gambar diubah ke PDF di server sebelum diekstrak. |
| Single PDF | Satu dokumen dengan pratinjau. Halaman digital dan scan ditampilkan terpisah, berdampingan (*Kiri–kanan*) atau satu kolom dengan tabel tepat di bawah pratinjaunya (*Atas–bawah*). Hasil halaman digital langsung muncul selagi halaman scan masih dibaca. |
| Digital / Scan | Sama seperti Single PDF, tetapi hanya memproses satu jenis halaman. Pilihan "Hanya halaman digital" paling cepat karena tidak memakai OCR. Pada dokumen campuran, jumlah halaman yang tidak ditampilkan disebutkan dan bisa langsung dibuka. |
| Multi-document | Beberapa dokumen sekaligus, boleh campuran PDF, Word, dan gambar. Setiap dokumen punya kartu dan progresnya sendiri. |
| Snip | Mengambil isian tertentu dari banyak dokumen dengan menarik kotak di PDF. *Text snip* mengisi tabel satu baris per dokumen (misalnya nomor invoice, tanggal, total); *Table snip* menyimpan tabel dari kotak pilihan. Kolom bertipe Angka dan Tanggal masuk Excel sebagai angka dan tanggal asli, dan setiap sel diberi catatan asal file dan halamannya. Dokumen bisa diambil dari Single PDF tanpa OCR ulang. |
| Hitung | Beri label A, B, C pada kolom atau sel, lalu cek perhitungan dokumen: kolom dengan kolom per baris (Qty × Harga = Jumlah), total satu kolom (klik judulnya lalu *Σ Jumlahkan*, = Subtotal), jumlah dari satu sel sampai sel lain (tarik, atau klik lalu Shift + klik), persen (Subtotal × 11% = PPN), dan rumus yang lebih panjang. Salah klik bisa diurungkan (Ctrl+Z) dan diulangi (Ctrl+Y). Selisih yang bukan pembulatan ditandai, sel yang bukan angka tidak pernah dianggap 0, dan teks atau tanggal bisa dicocokkan (✓ sama, ≈ mirip, ✗ beda). Tabel yang bersambung ke halaman berikutnya dihitung sebagai satu kolom. Cek tersimpan bersama dokumen dan diekspor ke sheet Pengecekan dengan rumus Excel asli; cek per baris juga mendapat kolom rumus (A × B, Cek, Selisih) di samping tabelnya. Ada di Single PDF, Digital / Scan, dokumen Single PDF yang dibuka dari Riwayat, dan Snip; belum ada di Multi-document. |
| Riwayat | Hasil 24 jam terakhir bisa dibuka lagi tanpa ekstraksi ulang, termasuk koreksinya. Data riwayat disimpan di browser pengguna. |
| Buka file | Lewat tombol **＋ Pilih dokumen**, atau tarik file dari folder lalu lepas di mana saja di halaman DocuFlow, di semua tab. |
| Deteksi tabel | Tabel bergaris penuh, hanya garis horizontal, zebra, tanpa garis, dan tabel yang hanya punya garis di bawah header. Tabel yang hanya bergaris kolom, tanpa garis antar barang, dipisah per barang, dan deskripsi yang bersambung ke halaman berikutnya dikenali sebagai lanjutan barangnya. Garis yang tipis atau putus-putus di hasil scan tetap dikenali. Satu halaman bisa berisi beberapa tabel, dan tabel yang bersambung ke halaman berikutnya dikenali. Tidak ada aturan khusus per vendor atau per file. |
| Header | Header dua atau tiga baris, judul bertingkat ("Quantity" di atas "Order" dan "Deliv."), kolom berjudul simbol seperti "#" atau "%", dan judul di atas angka rata kanan. |
| Scan | Stempel berwarna dihapus sebelum OCR, halaman miring diluruskan, dan sel kosong yang mencurigakan dibaca ulang dari potongan gambar yang lebih tajam. |
| Tanda kuning | Baris dan sel yang meragukan ditandai. Ada juga pemeriksaan silang otomatis, misalnya Qty × harga yang tidak sama dengan jumlah, atau kata yang nyasar ke kolom angka. Alasan tiap tanda muncul saat kursor diarahkan ke sel. |
| Koreksi | Klik dua kali sel atau header untuk mengubahnya. Koreksi ikut ke ekspor dan riwayat. Nama tabel juga bisa diganti. |
| Ubah struktur tabel | Klik kanan sel (atau tombol ⋯ di pojok sel) untuk menyisipkan dan menghapus baris atau kolom, menjadikan baris sebagai header, memisah isi satu kolom menjadi dua, menggabung kolom, menggeser sel yang meleset, serta memisah atau menggabung baris. Beberapa sel yang dipilih dengan menarik mouse bisa digabungkan jadi satu (tombol *Gabungkan N sel*) tanpa ada isi yang hilang. *▦ Atur garis* menampilkan garis tabel di atas PDF untuk digeser, ditambah, atau dihapus, termasuk batas header dan header bertingkat. Sel yang diubah diberi segitiga biru, dan setiap perubahan bisa diurungkan (Ctrl+Z) atau dikembalikan ke hasil asli. |
| Pilih area tabel | Untuk tabel yang tidak terdeteksi atau terbaca berantakan: tarik kotak di sekeliling tabel pada pratinjau, atur garis kolom, lalu klik Ambil tabel. Tabel disusun dari teks yang sudah dibaca (OCR atau teks PDF), jadi tidak ada OCR ulang. Sel yang dibaca OCR dengan yakin rendah tetap ditandai kuning. |
| Ambil ulang tabel | Untuk tabel yang terdeteksi tapi kolomnya salah: klik kanan → *Ambil ulang tabel ini dari PDF*. Kotak dan garis kolom langsung terpasang dari tabel lama, dan hasilnya mengganti tabel itu di tempat yang sama (bukan menambah), jadi tidak ada data dobel. Kotak dari toolbar yang menimpa tabel lama juga menawarkan Ganti atau Tambah. Penggantian bisa diurungkan. |
| Saran | Kata yang kemungkinan salah baca OCR, dicari dari teks yang berulang di dokumen yang sama. Contoh: satu baris "Ordered trom catalog" di antara puluhan baris "Ordered from catalog". Angka tidak pernah disarankan, dan tidak ada yang berubah sebelum pengguna memilih Ganti. |
| Kolom Paraf / TTD | Sel berisi ✓ kalau ada coretan paraf atau tanda tangan, kosong kalau tidak ada. Pada scan yang sedikit miring, posisi baris mengikuti garis tabel. |
| Baris bernomor | Baris yang hanya berisi nomor (misalnya hari libur berarsir di formulir lembur) tetap menjadi baris sendiri, dan nomor baris tidak pernah ditumpuk dalam satu sel. |
| Ekspor | Per halaman (CSV, atau Excel yang mirip dokumen ditambah sheet data), semua halaman (Excel satu sheet per halaman dengan Daftar Isi, atau CSV per halaman dalam ZIP), gabungan Multi-document (satu sheet per dokumen), dan hasil Snip (sheet Text snip ditambah satu sheet per Table snip). Kalau ada cek Hitung, Excel-nya mendapat sheet Pengecekan dan kolom rumus di samping tabel (bisa dimatikan dengan centang *Sertakan hasil Hitung*). |
| Pratinjau | Zoom 25–800% dengan Ctrl + scroll atau cubit touchpad, geser dengan menarik, dan tombol keyboard seperti di Adobe Acrobat. Klik baris tabel untuk melihat asalnya di PDF. Tombol ⤢ Perbesar membuka tabel dan halaman PDF-nya berdampingan. |
| Ukuran tampilan | Tabel punya zoom sendiri (50–200%) di kanan bawah panel, dengan tombol *Pas* supaya semua kolom terlihat. *Layar penuh* memakai seluruh layar tanpa bar browser; digabung dengan ⤢ Perbesar, PDF dan tabel masing-masing mendapat setengah layar. Ukuran di layar tidak memengaruhi salinan dan ekspor. |
| Pesan halaman | Halaman scan kosong, halaman yang terputar 90°, PDF rusak atau terpotong, PDF berpassword, dan gambar yang terlalu besar diberi pesan yang menjelaskan apa yang harus dilakukan. |

## Cara kerja

```
Browser (Vite + PDF.js)                     Backend (FastAPI, satu proses)
-----------------------                     ------------------------------------------
Word / gambar --> POST /documents/convert   LibreOffice (docx), Pillow + PyMuPDF (gambar)
PDF hasil konversi <------------------------
PDF --> POST /documents/inspect ----------> disimpan sementara, masuk antrean job
                                            scheduler membagi CPU dan RAM yang tersedia
progres (polling) <------------------------ per halaman:
                                              digital: teks dan garis PDF (PyMuPDF, PDF.js)
                                              scan:    render, luruskan, hapus stempel,
                                                       OCR (RapidOCR, PP-OCRv6)
                                            susun tabel, judul, tanda kuning
hasil JSON (gzip) <------------------------ hasil job, dihapus dari server setelah diambil
tabel, koreksi, Atur garis, Hitung,
Saran, riwayat (IndexedDB)
Excel <-- POST tabel dari browser --------> openpyxl
```

Penjelasan lebih lengkap ada di [docs/architecture.md](docs/architecture.md).

## Struktur repo

- `frontend/`: Vite, HTML/CSS/JavaScript tanpa framework, PDF.js. Titik masuknya `src/js/app.js`.
  - `single-pdf.js`, `multi-document.js`, `snip-workflow.js`, `history-view.js`: alur kerja tiap tab.
  - `extraction-table.js`: tampilan tabel, koreksi, salin, dan ekspor.
  - `table-edit.js`, `cell-merge.js`, `table-lines.js`, `line-arrange.js`: ubah struktur tabel, gabungkan sel, dan Atur garis.
  - `area-select.js`: Pilih area tabel dan Ambil ulang tabel.
  - `hitung-*.js`: rumus, sumber nilai, dan panel Hitung.
  - `pdf-viewer.js`, `table-maximize.js`, `table-zoom.js`, `full-screen.js`: pratinjau PDF, popup Perbesar, zoom tabel, dan layar penuh.
- `backend/`: FastAPI, PyMuPDF, RapidOCR + ONNX Runtime, OpenCV, openpyxl, Pillow, dan LibreOffice untuk Word.
  - `api/routes/`: endpoint dokumen, ekspor, sesi, dan health.
  - `engine/document_parser.py`: mengatur proses per halaman.
  - `engine/ocr_adapter.py`: OCR, cache OCR, pelurusan dan rotasi halaman.
  - `engine/table_extraction/`: deteksi dan penyusunan tabel.
  - `engine/area_table.py`: menyusun tabel dari kotak yang ditarik pengguna.
  - `engine/book_xlsx.py`, `engine/layout_xlsx.py`, `engine/hitung_xlsx.py`, `engine/snip_xlsx.py`: pembuatan file Excel.
  - `engine/document_conversion.py`: konversi Word dan gambar ke PDF.
  - `runtime/`: antrean job dan pembagian CPU/RAM.
  - `cache/`, `sessions/`: cache hasil, sesi browser, dan status job (SQLite).
- `tests/`: pytest untuk backend dan `node --test` untuk frontend.
- `tools/`: alat pendukung yang tidak ikut berjalan di aplikasi, antara lain pemasang model OCR, benchmark, audit header, audit barang, rekam ulang OCR, dan cek keamanan repo.
- `Dockerfile`, `docker-compose.yml`, `nginx.conf`: deployment.
- `docs/`: panduan pengguna, arsitektur, catatan keputusan, dan laporan audit.

## Data dan retensi

Aplikasi ini tidak punya akun pengguna. Setiap browser mendapat sesi anonim (cookie HttpOnly, berlaku 24 jam), dan satu sesi tidak bisa membuka data sesi lain.

| Data | Lokasi | Disimpan berapa lama |
|---|---|---|
| PDF yang diunggah | disk server (`uploads/`) | selama antre dan diproses, lalu dihapus |
| Word atau gambar yang dikonversi | disk server, folder sementara | beberapa detik selama konversi |
| Status dan progres job (tanpa isi dokumen) | SQLite | sampai job selesai dan kedaluwarsa |
| Hasil job (JSON) | `job-results/` | dihapus setelah diambil browser, paling lama 1 jam |
| Cache hasil ekstraksi | `result-cache/` | paling lama 24 jam |
| Cache OCR per halaman | `ocr-cache/` | paling lama 24 jam |
| Riwayat (PDF, hasil, koreksi, dan cek Hitung) | browser pengguna (IndexedDB) | 24 jam sejak diekstrak, atau sampai dihapus |
| Sesi Snip (nama kolom, isi yang diambil, Table snip, cek Hitung) | browser pengguna (localStorage) | 24 jam sejak terakhir diubah, atau sampai *Sesi baru* |

Menghapus dokumen dari Riwayat juga menghapus cache-nya di server. Server tidak menyimpan PDF secara permanen. Semua data server ada di satu folder (`DOCUFLOW_DATA_DIR`), yang di Docker berupa volume `docuflow-data`.

## Menjalankan di laptop

Butuh Python 3.11 dan Node.js 20. Supaya file Word bisa dicoba, pasang juga [LibreOffice](https://www.libreoffice.org/download/download/). Tanpa LibreOffice aplikasi tetap jalan, hanya file .docx yang ditolak dan footer aplikasi menampilkan "Word (.docx) belum tersedia". DocuFlow mencari LibreOffice di PATH dan di `C:\Program Files\LibreOffice`. Kalau terpasang di tempat lain, isi `DOCUFLOW_SOFFICE_PATH` di `.env`.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements-dev.txt -c backend\requirements.lock
python -m pip install --no-deps rapid-table==3.0.2
npm ci
python tools/fetch_ocr_models.py
npm run dev
```

`tools/fetch_ocr_models.py` memasang model OCR PP-OCRv6 ke folder `models/`. Cukup dijalankan sekali; folder itu tidak masuk Git. Kalau langkah ini dilewati, aplikasi memakai model lama dan log backend menampilkan peringatan.

`npm run dev` menjalankan frontend dan backend bersamaan (aktifkan `.venv` dulu):

- Aplikasi: http://127.0.0.1:5173
- API: http://127.0.0.1:8000 (dokumentasi API di `/docs`, status di `/api/health`)

Saat start, log backend menulis sumber daya yang dipakai, misalnya `DocuFlow resources: adaptive (cpu_cores=12, document_workers=6, ocr_threads_per_page=3); no fixed caps`.

Untuk memperbarui ke versi terbaru:

```powershell
git pull
npm ci
python -m pip install -r backend\requirements-dev.txt -c backend\requirements.lock
```

Kalau memakai Docker, cukup `git pull` lalu `docker compose up --build -d`. Data di volume `docuflow-data` tetap ada.

Versi semua dependency dikunci di `backend/requirements.txt`, `backend/requirements.lock`, dan `package-lock.json`. PyMuPDF sengaja ditahan di 1.27.2.3 karena versi 1.28 jauh lebih lambat untuk PDF yang berisi banyak garis vektor. Jangan menaikkan versi tanpa menjalankan tes dan benchmark.

## Deployment di server kantor

Server kantor memakai Docker Compose. Langkah lengkapnya ada di [DEPLOYMENT.md](DEPLOYMENT.md). Ringkasnya:

```bash
cp .env.example .env      # isi DOCUFLOW_FRONTEND_ORIGIN dengan alamat yang dibuka pengguna
docker compose build      # model OCR ikut masuk image; build berhenti kalau OCR atau PDF.js tidak jalan
docker compose up -d
```

- Nginx mendengarkan di `127.0.0.1:8080` (bisa diubah lewat `DOCUFLOW_BIND_ADDRESS` dan `DOCUFLOW_HTTP_PORT`). HTTPS dan reverse proxy kantor dipasang di depannya.
- Setelah image selesai dibangun, server tidak butuh akses internet.
- Jalankan satu instance backend saja, karena antrean, progres, dan cache dikelola di dalam satu proses.
- Spesifikasi yang disarankan: CPU minimal 8 core (16 lebih lega), RAM minimal 16 GB, disk SSD. GPU tidak diperlukan.
- Image backend berisi LibreOffice, jadi ukurannya sekitar 400–500 MB lebih besar dan build pertama lebih lama.
- Kalau mesin build tidak boleh mengakses host model OCR, isi `docker/models/` lebih dulu (lihat README di folder itu).

### Demo sementara lewat Ngrok

Selama server kantor belum siap, aplikasi bisa dibuka dari laptop developer:

```powershell
docker compose up --build -d
ngrok http 8080
```

Cara ini hanya untuk demo. Laptop, Docker, dan Ngrok harus tetap menyala selama aplikasi dipakai. Karena tidak ada login, siapa pun yang tahu URL Ngrok bisa mengunggah dokumen, jadi bagikan URL hanya ke orang yang berwenang dan pakai pembatasan akses dari Ngrok. Hentikan dengan `Ctrl+C`, lalu `docker compose down`.

## Sumber daya

Tidak ada batas tetap yang perlu disetel. Jumlah dokumen yang diproses bersamaan, jumlah halaman OCR paralel, dan jumlah thread per halaman dihitung dari jumlah core (mengikuti batas container). RAM yang tersisa dicek terus selama berjalan. Server yang lebih besar otomatis memproses lebih banyak halaman sekaligus.

- Ukuran upload tidak dibatasi. Upload hanya ditolak kalau disk server tidak cukup (HTTP 507).
- Jumlah halaman PDF tidak dibatasi.
- Kalau RAM sedang dipakai program lain, pekerjaan tetap jalan satu per satu dan tidak gagal.
- `/api/health` bagian `resources` menampilkan kapasitas saat ini dan isi antrean.
- Batas tetap tetap bisa dipasang lewat `.env` (lihat `.env.example`). Batas yang aktif ditulis di log saat start.

Kecepatan internet hanya berpengaruh ke upload dan unduhan hasil. OCR dan ekstraksi berjalan di CPU server.

## Keamanan

- DocuFlow sengaja tidak punya login. Pasang hanya di jaringan kantor atau di balik VPN/SSO kantor, jangan dibuka ke internet.
- Cookie sesi bersifat HttpOnly, semua endpoint yang mengubah data memakai token CSRF, dan mode production mewajibkan alamat frontend yang ditulis jelas.
- Riwayat disimpan di browser. Kalau satu akun Windows dipakai bergantian, pengguna lain di PC itu bisa membuka riwayatnya. Minta pengguna menghapus dokumen rahasia setelah selesai.
- Nginx mengirim Content-Security-Policy, sehingga halaman hanya memuat skrip, style, worker, dan API dari server sendiri.
- Isi dokumen tidak pernah menjadi rumus di file ekspor: sel yang diawali `=`, `+`, `-`, atau `@` disimpan sebagai teks. Satu-satunya rumus di Excel adalah rumus pengecekan yang dibuat DocuFlow sendiri dari cek Hitung, dan bisa dimatikan saat ekspor. Angka lebih dari 15 digit (NIK, NPWP, nomor rekening) juga disimpan sebagai teks supaya digit terakhirnya tidak dibulatkan Excel.
- Repo ini publik dan tidak boleh berisi PDF asli, rekaman OCR, kunci jawaban, nomor rekening, nomor dokumen asli, atau nama vendor. Jalankan `python tools/repo_safety_check.py` sebelum commit (`--all` untuk memeriksa seluruh repo). Daftar nomor dokumen dan nama vendor yang dicek disimpan di `.docuflow-sensitive-terms.txt`, yang hanya ada di laptop. Tes yang memakai PDF asli juga hanya lokal, di folder `tests_local/` (`python -m pytest tests_local -q`).

## Konfigurasi

Semua variabel ada di `.env.example`. Nilai default-nya sudah cocok untuk sebagian besar server.

| Variabel | Default | Keterangan |
|---|---|---|
| `DOCUFLOW_FRONTEND_ORIGIN` | `http://localhost:8080` | Alamat yang dibuka pengguna. Di server kantor wajib diisi dengan alamat HTTPS-nya. |
| `DOCUFLOW_DATA_DIR` | `backend/storage/data` | Folder semua data server. |
| `MAX_UPLOAD_MB`, `MAX_PDF_PAGES` | `0` | 0 berarti tanpa batas. |
| `INSPECTION_WORKERS`, `OCR_MAX_INFERENCES`, `OCR_INTRA_OP_THREADS` | `auto` | Mengikuti CPU dan RAM. |
| `OCR_MODEL` | `ppocrv6-small` | Model OCR. `ppocrv5` adalah model lama. Keduanya ada di image, jadi mengganti cukup dengan restart. |
| `OCR_MODEL_TIER` | `mobile` | Hanya berlaku untuk `OCR_MODEL=ppocrv5`. |
| `DOCUFLOW_SOFFICE_PATH` | (kosong) | Lokasi `soffice` kalau LibreOffice tidak ketemu otomatis. Hanya perlu di laptop. |
| `DOCUFLOW_DOCX_TIMEOUT_SECONDS` | `180` | Batas waktu satu konversi Word ke PDF. |
| `DOCUFLOW_CACHE_IDLE_TTL_SECONDS`, `DOCUFLOW_CACHE_MAX_AGE_SECONDS` | `86400` | Umur cache di server (24 jam). |
| `DOCUFLOW_CACHE_MAX_MB`, `DOCUFLOW_OCR_CACHE_MAX_MB` | `auto` | 5% ruang disk, minimal 512 MB dan 256 MB. |

## Pengembangan dan pengujian

```powershell
python -m pytest -q
node --test tests/*.mjs
npm run build
```

Beberapa tes scan butuh model OCR dari `python tools/fetch_ocr_models.py`. Hasil di v2.47.0: 1014 tes backend dan 254 tes frontend lulus, 3 dilewati karena berkas ujinya hanya ada di laptop pengembang.

Aturan saat mengubah mesin ekstraksi:

1. Baca [docs/DECISIONS.md](docs/DECISIONS.md) dulu.
2. Jangan membuat aturan khusus untuk vendor, nama kolom, atau file tertentu. Aturan harus berlaku umum.
3. Naikkan `_CACHE_VERSION` di `backend/cache/document_result_cache.py` setiap kali hasil ekstraksi bisa berubah. Kalau lupa, pengguna tetap melihat hasil lama dari cache.
4. Jalankan benchmark multi-tabel sebelum dan sesudah perubahan. Skornya tidak boleh turun.

   ```powershell
   python tools/multitable_benchmark/gen_multitable.py
   python tools/multitable_benchmark/score_multitable.py digital scan
   ```

5. Jalankan audit header (16 tata letak fiktif, digital dan scan, dengan kunci jawaban). Jumlah sel salah tanpa tanda kuning tidak boleh bertambah.

   ```powershell
   python tools/header_audit/make_layouts.py
   python tools/header_audit/audit.py --detail
   ```

   Jalankan juga audit barang (47 tata letak fiktif tanpa garis antar barang). Pakai juga satu set baru dengan `--seed` lain, supaya yang diukur bukan hanya dokumen yang sudah pernah dilihat.

   ```powershell
   python tools/item_audit/make_items.py
   python tools/item_audit/audit.py
   ```

6. Untuk kasus dari dokumen asli, rekam hasil OCR-nya dengan `python tools/diagnostics/ocr_dump.py "file.pdf"`, lalu putar ulang dengan `ocr_replay.py`. Rekaman berisi isi dokumen, jadi jangan dimasukkan ke repo.
7. Tulis perubahan dan alasannya di `docs/DECISIONS.md`.

## Batasan

- Tulisan tangan tidak dibaca. Di kolom Paraf/TTD, aplikasi hanya menandai ada atau tidaknya coretan.
- Angka yang tertutup stempel atau coretan bisa tidak terbaca. Biasanya sel seperti itu ditandai kuning.
- Tabel tanpa garis yang barisnya diawali teks biasa (bukan nomor atau kode) hanya terdeteksi kalau header-nya bergaris bawah atau berwarna latar. Kalau header-nya juga polos, tabel itu tidak bisa dibedakan dari teks biasa yang kebetulan sejajar.
- Tabel tanpa garis kolom yang di-scan miring 2–3° masih bisa salah di sebagian selnya, dan tidak semuanya bertanda kuning. Kertas sebaiknya diletakkan lurus (miring paling banyak 1°). Tabel bergaris hampir tidak terpengaruh.
- Angka pendek seperti "1" di scan kadang tidak terbaca atau menempel ke angka lain. Biasanya sel itu ditandai kuning.
- Judul kelompok (misalnya "DECK STORES") yang tercetak di baris paling bawah halaman bisa terbaca sebagai baris terakhir deskripsi barang di atasnya, dan sisa deskripsi yang hanya satu baris di awal halaman bisa menjadi baris sendiri.
- Scan yang buram atau miring parah bisa menghasilkan salah ketik OCR. Spasi yang hilang di dalam kata ("HAMBURGERBUN") hanya dipulihkan kalau celahnya terlihat di gambar dan semua potongannya ada di kamus. Nama merek dan kata yang tidak dikenal dibiarkan apa adanya.
- Tabel yang bersambung ke beberapa halaman diekspor sebagai satu tabel dengan satu header. Di layar, setiap halaman tetap menampilkan bagiannya sendiri supaya mudah dicocokkan dengan PDF.
- Halaman scan yang terputar 90° tidak diputar otomatis. Aplikasi menandainya "Halaman terputar"; putar halaman itu di PDF lalu unggah ulang.
- PDF yang rusak atau terpotong hanya menampilkan bagian yang masih terbaca, disertai peringatan merah. Jangan pakai hasilnya sebelum file aslinya didapat.
- PDF atau Word berpassword tidak bisa dibuka. Word lama (.doc) belum didukung; simpan ulang sebagai .docx. HEIC, TIFF, WEBP, dan Excel juga belum didukung.
- Foto HP yang diambil dari samping, gelap, atau kertasnya melengkung bisa berantakan. Foto yang lurus dari atas dan terang hasilnya setara scan.
- Word dengan font yang tidak ada di server bisa sedikit bergeser tata letaknya setelah diubah ke PDF, tetapi isi tabelnya tetap terbaca.
- Halaman yang lebih besar dari A0 (misalnya gambar teknik sepanjang beberapa meter) dirender dengan resolusi lebih rendah, sehingga kata yang kecil bisa hilang.
- *Atur garis* memisahkan kata, tidak memotong kata. Garisnya lurus, jadi pada scan yang miring sebuah garis bisa mengenai sebagian teks baris sebelahnya. Mode ini belum ada di Table snip.
- Koreksi dan riwayat tersimpan per browser. Tidak ada sinkronisasi antarpengguna.

Hasil uji lengkapnya ada di [docs/AUDIT_SERAH_TERIMA_v2.32.md](docs/AUDIT_SERAH_TERIMA_v2.32.md) (keandalan dan operasional) dan [docs/AUDIT_RILIS_v2.37.md](docs/AUDIT_RILIS_v2.37.md) (akurasi header dan kolom).
