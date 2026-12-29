# Panduan deployment DocuFlow

DocuFlow tidak punya login. Akses jaringan, TLS, DNS, aturan reverse proxy, dan SSO (kalau ada) diatur oleh tim IT di depan aplikasi.

Ada dua cara menjalankan DocuFlow: deployment resmi di server kantor dengan Docker Compose, dan demo sementara dari laptop lewat Ngrok.

## Arsitektur

- Container `frontend` (Nginx) menyajikan aplikasi web di port `8080` dan meneruskan `/api/*` ke backend.
- Container `backend` (FastAPI, satu worker Uvicorn) menjalankan PyMuPDF, PDF.js versi server (Node dan `pdfjs-dist` di dalam image), dan RapidOCR di atas ONNX Runtime.
- File Word (.docx) dan gambar (PNG/JPG) diubah ke PDF oleh backend sebelum diekstrak. Word dikonversi dengan LibreOffice Writer tanpa tampilan (`libreoffice-writer-nogui`, tanpa Java dan X11). Setiap konversi memakai profil sementara dan batas waktu. Gambar dikonversi dengan Pillow dan PyMuPDF. PDF hasilnya dikirim ke browser, lalu diekstrak seperti PDF biasa.
- Model OCR dimasukkan ke image saat build dan langsung diuji di sana. Server yang sudah berjalan tidak butuh internet.
- Ekstraksi berjalan sebagai job di latar belakang. Upload langsung dijawab HTTP 202, browser memantau progres, lalu mengambil hasilnya. Tidak ada request yang menunggu lama selama scan dibaca, jadi reverse proxy kantor dengan timeout 60–120 detik tidak masalah.
- Semua data yang perlu disimpan ada di satu volume, `docuflow-data` (`/var/lib/docuflow`): SQLite untuk sesi anonim dan progres job, file upload sementara, cache OCR, cache hasil, dan hasil job.
- Jalankan satu replika backend dengan satu worker. Antrean job dan pembagian OCR hanya berlaku di dalam satu proses.

## Kebutuhan build

- Docker Engine dengan plugin Compose.
- Saat `docker compose build`: akses ke registry npm dan PyPI, ditambah akses ke host model RapidOCR (modelscope.cn) atau bundle model offline di `docker/models/` (lihat `docker/models/README.md`).
- Model OCR utama (PP-OCRv6 small) diambil dari wheel `onnxocr==4.0.0` di PyPI (lisensi Apache-2.0). `tools/fetch_ocr_models.py` mencocokkan wheel dan kedua file modelnya dengan SHA-256 yang sudah ditetapkan. Untuk build tanpa internet, taruh `onnxocr-4.0.0-py3-none-any.whl` di `docker/models/`.
- Paket Debian untuk LibreOffice Writer dan font pengganti Calibri, Cambria, Arial, dan Times (Carlito, Caladea, Liberation) ikut dipasang. Image backend jadi sekitar 400–500 MB lebih besar.
- Build berhenti dengan error kalau model OCR tidak bisa dimuat, OCR uji tidak bisa membaca gambar contohnya, PDF.js tidak bisa membaca PDF, atau `docker/smoke_convert.py` gagal mengubah file Word dan gambar contoh ke PDF. Dengan begitu image yang rusak tidak sampai ke server.

Image boleh dibangun di komputer lain lalu dipindahkan ke server (`docker save` atau registry). Server sendiri tidak perlu akses keluar.

## Kebutuhan server

Hasil ukur pada mesin uji 2 vCPU dan 8 GB RAM dengan setelan production (memori proses backend):

| Beban | Waktu | Memori puncak |
| --- | --- | --- |
| PDF digital 150 halaman | 24 detik | sekitar 0,55 GB |
| PDF scan 30 halaman (14,6 MB, lewat Nginx) | 59–63 detik | sekitar 1,9 GB |
| 6 upload bersamaan (3 scan 30 halaman, 2 digital 150 halaman, 1 kecil) | semua selesai lewat antrean | sekitar 2,4 GB |
| Halaman lebih besar dari A0 (misalnya panjang 5 m) | render dibatasi 36 megapiksel | di bawah 1 GB |
| File yang sama diunggah lagi (cache) | 0,1 detik | - |

- Minimum: 2 vCPU dan 4 GB RAM untuk Docker. Dengan spesifikasi ini upload akan mengantre dan scan butuh sekitar 2 detik per halaman.
- Disarankan untuk tim audit: 8 core dan 16 GB RAM, supaya scan dari beberapa auditor bisa jalan berdampingan. Makin banyak core, makin banyak halaman scan yang diproses bersamaan. Tidak ada yang perlu disetel.
- Disk: kedua image sekitar 2–3 GB (perkiraan; sebagian besar LibreOffice dan runtime OCR). Cache membatasi dirinya sendiri di 5% ruang disk yang kosong. Ruang kosong 20 GB sudah cukup lega.
- Docker Desktop di Windows (WSL 2): VM hanya mendapat sebagian RAM komputer. Beri minimal 4 GB lewat `%UserProfile%\.wslconfig` (bagian `[wsl2]`, isi `memory=6GB`), lalu jalankan `wsl --shutdown`. Kalau backend dimatikan karena kehabisan memori, `docker compose ps` menunjukkan restart dan upload yang sedang berjalan gagal. Mengunggah ulang akan berhasil.

## Konfigurasi

```sh
cp .env.example .env
```

Minimal isi:

```dotenv
DOCUFLOW_FRONTEND_ORIGIN=https://docuflow.kantor.local   # alamat persis yang dibuka pengguna, tanpa path
DOCUFLOW_BIND_ADDRESS=127.0.0.1                          # interface yang dijangkau reverse proxy
DOCUFLOW_HTTP_PORT=8080
```

| Variabel | Default | Keterangan |
| --- | --- | --- |
| `DOCUFLOW_FRONTEND_ORIGIN` | `http://localhost:8080` | Origin browser yang diizinkan. Wajib HTTPS, kecuali untuk uji di localhost. |
| `DOCUFLOW_SESSION_COOKIE_SECURE` | `auto` | `auto` memakai cookie Secure di production. Browser membuang cookie Secure di HTTP biasa, jadi uji lewat `http://<ip-server>:8080` perlu `false` untuk sementara. Pemakaian sebenarnya harus lewat HTTPS. |
| `MAX_UPLOAD_MB` | `0` | `0` berarti tanpa batas ukuran. Upload hanya ditolak kalau disk server tidak cukup (ruang kosong dikurangi `UPLOAD_MIN_FREE_DISK_MB`). Nginx juga tidak membatasi (`client_max_body_size 0`). Di server bersama, batas seperti `200` masuk akal; scan 30 halaman 300 DPI sekitar 15 MB. |
| `MAX_PDF_PAGES` | `0` | `0` berarti tanpa batas halaman. |
| `INSPECTION_WORKERS` | `auto` | Batas atas dokumen yang diproses bersamaan, dihitung dari jumlah core (`(core+1)//2`). RAM kosong dicek setiap kali dokumen baru akan mulai, bukan hanya saat start. |
| `OCR_MAX_INFERENCES` | `auto` | Batas keras jumlah OCR yang berjalan bersamaan (opsional). |
| `OCR_INTRA_OP_THREADS` | `auto` | Thread ONNX per halaman OCR: 1 untuk 1–3 core, 2 untuk 4–11, 3 untuk 12–15, 4 untuk 16 ke atas. Halaman lain berjalan di core yang tersisa. |
| `OCR_MODEL` | `ppocrv6-small` | Model pembaca teks scan. Pada delivery note asli, nama barang yang terbaca persis naik dari 72% (model lama) menjadi 97%. `ppocrv5` mengembalikan model lama. Keduanya ada di image, jadi cukup `docker compose up -d --force-recreate backend`. Model yang aktif terlihat di `/api/health`, bagian `ocr.model`. |
| `OCR_MODEL_TIER` | `mobile` | Biarkan `mobile`. Model ini paling baik membaca teks Indonesia dan Inggris dan tidak menghilangkan spasi. `server` memakai model Mandarin/Inggris yang sering menempelkan kata. Mengubahnya butuh `docker compose build`. |
| `OCR_DPI_DEFAULT` / `OCR_DPI_MAX` | `150` / `210` | Batas resolusi render halaman scan. |
| `OCR_SLOT_WAIT_TIMEOUT_SECONDS` | `0` | `0` berarti halaman scan yang mengantre menunggu selama perlu dan tidak pernah digagalkan karena antre. |
| `DOCUFLOW_CACHE_MAX_MB` / `DOCUFLOW_OCR_CACHE_MAX_MB` | `auto` | Batas ukuran cache, 5% ruang disk yang tersedia (minimal 512 MB dan 256 MB). Isi angka untuk batas tetap. |

Aplikasi tidak memasang batas tetap. Scheduler menghitung jumlah dokumen, slot OCR, dan thread ONNX dari jumlah core, lalu mengecek beban CPU dan RAM kosong setiap beberapa detik. OCR miliknya sendiri tidak dihitung sebagai beban luar, jadi server yang sibuk tidak memperlambat dirinya sendiri. Scheduler hanya mengalah kalau ada beban dari proses lain atau RAM menipis, dan saat RAM sangat sempit pekerjaan tetap jalan satu per satu. Antrean upload tidak dibatasi jumlahnya; setiap pengguna melihat posisinya ("antrean ke-N") dan job-nya tetap hidup selama apa pun antreannya. Setelan yang sama dipakai di laptop maupun server besar.

Saat start, log backend menulis nilai yang dipakai, misalnya `DocuFlow resources: adaptive (cpu_cores=8, document_workers=4, ocr_threads_per_page=2); no fixed caps`. Kalau di situ muncul batas tetap yang tidak disengaja, hapus barisnya dari `.env`. Kapasitas dan antrean saat ini bisa dilihat di `/api/health`, bagian `resources`.

Kecepatan jaringan tidak mempercepat ekstraksi karena OCR dan penyusunan tabel berjalan di CPU server. Jaringan yang cepat hanya mempersingkat upload dan unduhan hasil. Hasil JSON dikompres gzip oleh backend, biasanya menjadi seperlima ukuran aslinya atau lebih kecil.

## Menjalankan dan merawat

```sh
docker compose config
docker compose build
docker compose up -d
docker compose ps
docker compose logs -f backend
curl -fsS http://localhost:8080/api/health
```

Di `/api/health`, `ocr.engine_state` menjadi `ready` dalam beberapa detik karena model sudah ada di image. `formats.docx` harus `true` (LibreOffice ada di image), dan `version` menunjukkan versi yang sedang berjalan.

Untuk berhenti tanpa menghapus data: `docker compose down`. Jangan memakai `docker compose down -v` untuk keperluan biasa, karena perintah itu menghapus volume `docuflow-data`.

Untuk update: ganti source code, lalu `docker compose build` dan `docker compose up -d`. Data di `docuflow-data` tetap ada. Cache punya nomor versi dan otomatis tidak dipakai lagi kalau mesin ekstraksinya berubah.

Log setiap container diputar di 5 file × 10 MB (`logging` di `docker-compose.yml`), supaya server yang jalan berbulan-bulan tidak kehabisan disk. Kalau butuh log yang lebih panjang, naikkan batas itu.

## Penyimpanan dan retensi

Volume `docuflow-data` berisi data turunan dokumen (teks hasil OCR, tabel hasil ekstraksi, hasil job). Perlakukan sebagai data sensitif.

- PDF yang diunggah hanya disimpan selama mengantre dan diproses, lalu dihapus.
- Cache hasil dan cache OCR disimpan paling lama 24 jam, sama dengan umur Riwayat di browser. Menghapus dokumen dari Riwayat langsung menghapus cache-nya di server. Ukuran kedua cache dibatasi 5% ruang disk (minimal 512 MB dan 256 MB).
- Hasil job dihapus begitu browser mengambilnya, atau 1 jam setelah selesai.
- Sesi dan data job yang kedaluwarsa dibersihkan secara berkala.
- Backup atau penghapusan volume mengikuti kebijakan retensi kantor.

## Jaringan dan keamanan

- Hanya port Nginx yang dibuka, dan default-nya terikat ke `127.0.0.1`. Backend hanya bisa dijangkau dari dalam jaringan Compose.
- Pasang TLS di reverse proxy atau gateway kantor, dan batasi akses ke jaringan kantor atau VPN. Aplikasi ini memang dirancang tanpa login.
- Mode production mematikan halaman `/docs` FastAPI. CORS hanya mengizinkan origin yang dikonfigurasi, dan endpoint yang mengubah data membutuhkan token CSRF per sesi.
- Jangan membuka layanan ini di interface publik tanpa kontrol akses dari kantor.
- Nginx mengirim header Content-Security-Policy: halaman hanya memuat skrip, style, worker, dan request API dari origin-nya sendiri, tanpa skrip inline dan tanpa `eval` (PDF.js dijalankan dengan `isEvalSupported: false`). Kebijakan yang sama ditulis di tiga blok header di `nginx.conf`. Kalau proxy kantor menyisipkan skrip sendiri, atau perubahan nanti butuh sumber lain, tambahkan di ketiga tempat itu. Untuk mencoba tanpa memblokir, ganti nama header-nya menjadi `Content-Security-Policy-Report-Only`. Reverse proxy kantor sebaiknya meneruskan header ini apa adanya.
- Nginx tidak menampilkan versinya di halaman error dan header (`server_tokens off`).
- Ekspor spreadsheet tidak bisa membawa rumus. Sel yang diawali `=`, `+`, `-`, atau `@` ditulis sebagai teks di XLSX, CSV, dan salinan clipboard. Angka lebih dari 15 digit (NIK, NPWP, nomor rekening) juga tetap teks supaya Excel tidak membulatkan digit terakhirnya.
- File upload disimpan dengan nama acak (`docuflow-upload-<uuid>`). Nama file dari pengguna tidak pernah dipakai sebagai path.
- Audit dependency terakhir (16 Desember 2026): `pip-audit -r backend/requirements.lock` dan `npm audit` tidak menemukan kerentanan. Sebelumnya opentelemetry-api sudah dinaikkan ke 1.45.2 karena kerentanan ReDoS. Ulangi kedua perintah ini sebelum setiap upgrade.

## Verifikasi

Dari folder repo:

```sh
python -m pip install -r backend/requirements-dev.txt -c backend/requirements.lock
python tools/fetch_ocr_models.py   # model OCR untuk tes scan (sekali saja; folder models/ tidak masuk Git)
python -m pytest -q
node --test tests/*.mjs
npm run build
docker compose build
```

Setelah itu, buka aplikasi lewat alamat kantor yang sebenarnya. Unggah PDF digital, PDF scan, file Word (.docx), dan gambar PNG/JPG, perhatikan progresnya, bandingkan tabel dengan halaman aslinya, lalu ekspor ke Excel (sheet "Tampilan" dan "Data") dan CSV. Tabel yang terisi belum tentu benar. Cek beberapa dokumen kantor yang mewakili sebelum aplikasi dipakai auditor.

## Masalah yang umum

| Gejala | Yang perlu dicek |
| --- | --- |
| Build berhenti di `[prefetch] ERROR: OCR engine not ready` | Mesin build tidak bisa mengakses host model. Isi `docker/models/rapidocr/` dari environment yang OCR-nya sudah jalan, lalu build ulang. |
| Build berhenti di `PDF.js bridge returned no pages` | `npm ci` gagal memasang `pdfjs-dist` atau `@napi-rs/canvas` di tahap build. Lihat log build. |
| Backend langsung berhenti saat start | Penulisan atau skema `DOCUFLOW_FRONTEND_ORIGIN`. Production butuh origin HTTPS yang jelas (HTTP hanya untuk localhost). |
| Halaman terbuka tapi setiap aksi gagal dengan error sesi | Situs dibuka lewat HTTP biasa dengan cookie Secure. Pakai HTTPS, atau untuk uji singkat di jaringan internal isi `DOCUFLOW_SESSION_COOKIE_SECURE=false`. |
| HTTP 413 saat upload | Ada batas ukuran: `MAX_UPLOAD_MB` di `.env`, atau `client_max_body_size` di reverse proxy kantor. |
| HTTP 507 saat upload | Disk server hampir penuh (`df -h` di volume Docker). |
| "melebihi batas … halaman" | `MAX_PDF_PAGES` diisi di `.env`. Isi `0` untuk menghapus batasnya. |
| Footer menampilkan "Word (.docx) belum tersedia", atau HTTP 503 untuk file .docx | LibreOffice tidak ada. Di Docker ini tidak mungkin terjadi karena build mengeceknya. Di laptop, pasang LibreOffice atau isi `DOCUFLOW_SOFFICE_PATH`. |
| HTTP 422 "gagal diubah ke PDF" | File Word atau gambarnya rusak, berpassword, atau format `.doc` lama. Buka dan simpan ulang sebagai `.docx`, PNG, atau JPG. |
| Scan lambat saat ramai | Lihat `docker stats` dan `/api/health` bagian `resources`. Tambahan core dan RAM otomatis menambah halaman yang diproses bersamaan. Pastikan Docker tidak membatasi CPU atau memori container. |
| "OCR gagal" di scan tepat setelah start | Model dimuat di menit pertama (`ocr.engine_state` masih `loading`). Tunggu sampai `ready` dan `docker compose ps` menunjukkan `healthy`, lalu unggah lagi. Setiap halaman dicoba ulang sekali sebelum dinyatakan gagal. Kalau masih terjadi, `docker compose logs backend \| grep "OCR halaman"` menampilkan jenis error dan traceback-nya. |
| Halaman ditandai "Halaman kosong" | Halaman scan tanpa tulisan, misalnya sisi belakang kertas. Ini bukan kegagalan. |
| Halaman ditandai "Halaman terputar" | Halaman scan dalam posisi tidur (90°). Putar halaman itu di PDF lalu unggah ulang. Aplikasi sengaja tidak memutarnya otomatis karena posisi baris dan sorotan sumber akan bergeser. |
| Peringatan merah "PERHATIAN: file PDF ini rusak/terpotong" | PDF tidak lengkap, biasanya karena unduhan atau lampiran email terputus. Yang tampil hanya bagian yang masih terbaca; minta file aslinya. Di Multi-document, file seperti ini gagal dengan saran yang sama. |
| HTTP 422 "Gambar terlalu besar" | Gambar di atas sekitar 179 megapiksel (batas keamanan Pillow), misalnya foto mode 200 MP. Foto ulang dengan resolusi biasa. |
| Backend restart atau job gagal saat ramai | Kekurangan memori. Cek `docker stats` dan tambah memori Docker atau VM (lihat Kebutuhan server). |
| Console browser: "Refused to … Content Security Policy" | Ada yang dimuat dari origin lain, sering kali skrip yang disisipkan proxy. Lihat bagian Jaringan dan keamanan. |

## Demo sementara lewat Ngrok

Hanya untuk masa sebelum server kantor tersedia:

```sh
docker compose up --build -d
ngrok http 8080
```

Bagikan URL HTTPS dari Ngrok hanya ke penguji yang disetujui, pakai hanya dokumen yang boleh dipakai untuk demo, dan matikan Ngrok serta `docker compose down` setelah selesai. Siapa pun yang tahu URL-nya bisa mengunggah dokumen, jadi aktifkan pembatasan akses di Ngrok.

## Daftar serah terima untuk IT

- Ukuran server (CPU, RAM, disk), nama DNS, tempat TLS dipasang, serta cakupan firewall atau VPN.
- Tempat image dibangun (dengan akses ke host model atau bundle offline) dan cara memindahkan image ke server.
- Nilai `DOCUFLOW_FRONTEND_ORIGIN`, alamat bind, dan port.
- Kebijakan retensi, backup, dan penghapusan volume `docuflow-data`.
- Uji lewat alamat kantor: upload PDF digital dan scan (lewat tombol dan dengan menarik file ke halaman), progres, ekspor Excel dan CSV, upload Word dan PNG/JPG, Riwayat, menu klik kanan di tabel (sisip kolom lalu Urungkan), gabungkan dua sel dengan menarik mouse lalu Urungkan, *Pilih area tabel* pada satu halaman scan, *Ambil ulang tabel ini dari PDF* lalu Ganti dan Urungkan, *▦ Atur garis* pada satu tabel (geser satu garis kolom, tarik batas header, Selesai, lalu Urungkan), tab *Snip*: dua dokumen, Text snip satu baris per dokumen, satu Table snip, lalu Ekspor Excel, serta *🧮 Hitung*: label kolom Qty, Harga, Jumlah, cek per baris, Σ kolom = subtotal, jumlah rentang dengan menarik beberapa sel, total kolom lewat klik judul lalu Σ Jumlahkan, Ctrl+Z dan Ctrl+Y, matikan Hitung lalu sisipkan satu kolom di depan kolom berlabel (hasil ceknya harus tetap sama), lalu Ekspor dokumen dan pastikan ada sheet Pengecekan serta kolom A × B, Cek, dan Selisih di samping tabel; untuk tabel yang bersambung ke halaman 2, pastikan label kolomnya tertulis *hal. 1–2*. Buka juga ⤢ Perbesar: semua kolom harus terlihat (zoom *Pas* di kanan bawah tabel), dan tombol *Layar penuh* harus masuk dan keluar. `/api/health` harus menunjukkan `version: "2.45.1"`, `ocr.engine_state: ready`, dan `formats.docx: true`.
- Memori yang tersedia untuk Docker (minimal 4 GB, lihat Kebutuhan server), batas ukuran request di reverse proxy, dan penanganan header-nya.
- Alur laporan masalah: pengguna mengirim nama file dan jamnya, lalu IT melihat `docker compose logs backend --since <jam>`. Karena log diputar di 5 × 10 MB per container, cek log tidak lama setelah laporan masuk.
- Laporan audit dan batasan yang diketahui: `docs/AUDIT_SERAH_TERIMA_v2.32.md` (keandalan dan operasional) dan `docs/AUDIT_RILIS_v2.37.md` (akurasi header dan kolom, kolom Paraf pada scan miring). Setelah mesin ekstraksi diubah, ulangi audit header dengan `python tools/header_audit/make_layouts.py` lalu `python tools/header_audit/audit.py --detail`, dan audit barang dengan `python tools/item_audit/make_items.py` lalu `python tools/item_audit/audit.py`.
- Versi rilis: kode yang diserahkan adalah tag Git `v2.45.1`, sama dengan angka di `/api/health`. Perubahan berikutnya mendapat tag baru dan `APP_VERSION` baru di `backend/api/routes/health.py`.
- Uji penerimaan sebelum rilis dinyatakan final: tim audit mencoba dokumennya sendiri (invoice digital, invoice scan, timesheet dengan kolom Paraf, file Word; di v2.42 mesin ekstraksi dan pelurusan baris scan berubah, jadi dokumen yang sudah lolos di versi sebelumnya juga perlu dicek ulang) dan mencocokkan setiap tabel dengan halaman aslinya. Catat nama file, halaman, dan hasilnya di luar repo karena dokumennya rahasia. Batasan yang perlu disepakati: tabel tanpa garis kolom yang di-scan miring 2–3° masih bisa salah di sebagian selnya, jadi kertas harus di-scan lurus; judul bertingkat pada scan pudar bisa menambah satu kolom kosong; OCR kadang salah membaca satu huruf. Rinciannya ada di `docs/AUDIT_RILIS_v2.37.md`.
