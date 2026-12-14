# Audit kesiapan serah terima: DocuFlow v2.32

Tanggal: 10 Desember 2026. Dokumen ini untuk tim IT yang menerima DocuFlow dan untuk pengguna yang ingin tahu batas aplikasinya. Langkah instalasi dan operasional ada di [DEPLOYMENT.md](../DEPLOYMENT.md); alasan teknis tiap perubahan ada di [DECISIONS.md](DECISIONS.md).

## Ringkasan

- **Tujuan audit:** aplikasi tidak boleh gagal tanpa penjelasan, tidak boleh mematikan server, dan harus bisa dioperasikan tim IT tanpa pembuatnya.
- **Hasil:** semua jalur gagal yang ditemukan sudah diperbaiki atau diberi pesan yang menjelaskan apa yang harus dilakukan. Dalam semua uji di bawah, tidak ada error 500, server yang mati, atau layar yang macet menunggu.
- **Yang tidak bisa dijamin:** OCR tidak 100% benar di semua dokumen. Kesalahan yang tersisa hampir semuanya tanda baca atau huruf di kolom deskripsi pada scan berkualitas rendah. Angka (Qty, harga, jumlah) dan kode dicek silang otomatis dan ditandai kuning kalau janggal.
- **Yang masih harus dilakukan setelah deploy:** uji dengan dokumen asli tim audit, terutama dokumen yang sebelumnya dilaporkan bermasalah. Dokumen asli tidak boleh masuk repo, jadi uji ini dilakukan di server kantor.

## Cara pengujian

Semua dokumen uji fiktif (dibuat sendiri). Mesin uji: 2 vCPU, 8 GB RAM, Python 3.11 dan versi library yang sama dengan image Docker.

| Lapisan | Isi | Hasil |
| --- | --- | --- |
| Tes otomatis | pytest (backend, Python 3.11) dan node (frontend) | pytest 781 lulus, 0 gagal, 3 dilewati karena butuh PDF contoh lokal yang memang tidak ikut repo (14 tes baru untuk v2.32). Node 106 lulus. `npm run build` berhasil. |
| 28 berkas aneh lewat API HTTP | bukan PDF, PNG yang diberi nama .pdf, PDF berpassword (user dan owner), PDF 0 halaman, PDF terpotong, halaman raksasa dan mini, halaman diputar 90/180/270°, halaman kosong, hanya header tabel, scan terputar 90° dan terbalik, scan 1-bit, CMYK, PNG transparan, 72 dan 600 DPI, scan dengan lapisan teks yang salah, campuran digital dan scan, anotasi/form, teks mirip rumus Excel, glyph khusus | Semua selesai dengan status yang benar atau ditolak dengan pesan jelas (HTTP 400). |
| Ukuran halaman | A3, A2, A1, A0, 4000 pt, 14.400 pt | A3–A0 benar. Di atas A0 sebagian kata kecil hilang (di luar cakupan). Sebelum perbaikan, halaman 14.400 pt membuat server kehabisan memori (6 GB) dan mati. |
| Dokumen panjang | PDF digital 150 halaman; scan 30 halaman (14,6 MB) | 24 detik, puncak 0,55 GB; 59–63 detik, puncak 1,9 GB. Upload ulang file yang sama: 0,1 detik (cache). |
| Beban bersamaan | 6 upload sekaligus: 3 scan 30 halaman, 2 digital 150 halaman, 1 kecil | Semua selesai lewat antrean, puncak 2,4 GB, server tetap hidup. |
| Server mati di tengah job | backend dimatikan paksa (seperti kehabisan memori) saat scan 30 halaman diproses, lalu dinyalakan lagi | Job ditandai terhenti, browser langsung mendapat pesan "Ekstraksi terhenti karena server dimulai ulang. Upload ulang dokumennya." Upload berikutnya normal. |
| Upload saat server baru menyala | upload ketika model OCR masih dimuat (3 kali) | Semua berhasil. |
| Browser sungguhan | Chrome, build produksi, Nginx dengan `nginx.conf` proyek, backend mode production, header CSP | Single PDF: invoice digital, fotokopi gelap, PDF terpotong, PDF berpassword, halaman kosong, scan terputar, scan 30 halaman. Multi-document: 4 berkas (PDF, scan, PNG, PDF terpotong). Ekspor XLSX dan CSV, Riwayat dibuka ulang. 0 error di konsol, 0 pelanggaran CSP. |
| Akurasi (regresi) | stress test 84 scan (4.752 sel); uji terpisah 60 scan (13.164 sel); 414 berkas uji lama | Sama persis dengan v2.31.2: stress 20 sel salah, 5 tanpa tanda kuning, 0 baris hilang; uji terpisah 109 salah, 65 tanpa tanda (64 di kolom deskripsi), 0 baris hilang; 414 berkas identik (isi, tanda, judul grup, status halaman). |
| Keamanan | audit dependensi, header, ekspor, upload | `pip-audit` dan `npm audit`: 0 kerentanan. Header CSP aktif. Ekspor tidak bisa membawa rumus. Nama file upload tidak pernah dipakai sebagai path. Satu-satunya `innerHTML` di frontend memakai HTML yang sudah di-escape. |

## Temuan dan perbaikan

| # | Temuan | Sebelum | Sesudah (v2.32) |
| --- | --- | --- | --- |
| 1 | Halaman berukuran ekstrem | Server kehabisan memori dan mati; semua upload lain ikut gagal | Render dibatasi 36 megapiksel (12 untuk deteksi stempel). Halaman A4–A0 tidak berubah. |
| 2 | Halaman scan kosong (sisi belakang kertas) | "OCR gagal" | "Halaman kosong", tidak dihitung gagal |
| 3 | Halaman scan yang tidak terbaca sama sekali | Pesan teknis berbahasa Inggris | Pesan apa yang harus dilakukan: scan ulang berwarna 200–300 DPI |
| 4 | Scan terputar 90° | Tabel kosong tanpa penjelasan | "Halaman terputar" dan cara memutarnya |
| 5 | PDF terpotong (unduhan atau lampiran tidak lengkap) | Tampil sebagian tanpa peringatan. Di Single PDF tabelnya tidak tampil karena pratinjau gagal; kalau ada halaman scan, seluruh analisis dianggap gagal | Peringatan merah. Tabel yang masih terbaca tetap tampil walau pratinjau gagal. Halaman scan yang gambarnya terpotong dilaporkan "tidak terbaca karena file rusak". Di Multi-document kartunya gagal dengan saran mengunduh ulang. |
| 6 | Error di satu langkah deteksi tabel | Seluruh halaman gagal | Langkah itu dilewati dan dicatat di log; halaman tetap diproses. Error di satu halaman digital tidak menghentikan halaman lain. |
| 7 | Gangguan OCR sesaat | Halaman langsung gagal | Dicoba ulang sekali sebelum dinyatakan gagal |
| 8 | Teks yang diawali `=`, `+`, `-`, `@` di ekspor | Excel menyimpannya sebagai rumus | Selalu teks (XLSX, CSV, salin ke clipboard) |
| 9 | Angka lebih dari 15 digit (NIK, NPWP, rekening) | Excel membulatkan digit terakhir menjadi 0 | Tetap teks |
| 10 | Server restart di tengah ekstraksi | Browser menunggu 60 detik lalu "Hasil ekstraksi belum tersedia" | Langsung "Ekstraksi terhenti karena server dimulai ulang. Upload ulang dokumennya." |
| 11 | Foto di atas ±180 megapiksel | "Gambar tidak dapat dibaca… rusak" | "Gambar terlalu besar" dan sarannya |
| 12 | Kerentanan dependensi (opentelemetry-api, ReDoS) | 1.45.1 | 1.45.2 |
| 13 | Header keamanan | Tanpa Content-Security-Policy | CSP aktif; PDF.js berjalan tanpa `eval` |
| 14 | Panduan di aplikasi | Menyarankan scan grayscale, bertentangan dengan panduan tertulis (scan berwarna) | Diseragamkan, ditambah bagian "Arti pesan halaman" |

## Batasan yang tetap ada

- **OCR tidak sempurna.** Pada uji terpisah, 65 dari 13.164 sel salah tanpa tanda kuning; 64 di antaranya di kolom deskripsi (koma/titik tertukar, spasi hilang). Pada scan 150–300 DPI hanya 7 dari 9.873 sel. Hasil DocuFlow adalah bantuan baca; angka penting tetap dicocokkan dengan dokumen asli.
- **Dokumen asli tim audit belum diuji ulang dengan v2.32.** Uji di mesin pengembang memakai replika fiktif. Lakukan uji asli setelah deploy (lihat langkah 5 di bawah).
- **Halaman terputar 90° tidak diputar otomatis.** Pemutaran otomatis menggeser posisi baris dan sorotan sumber, jadi sengaja tidak dilakukan.
- **Halaman di atas A0** dirender dengan resolusi yang diturunkan; kata kecil bisa hilang.
- **PDF rusak** hanya menampilkan bagian yang masih terbaca.
- **CSV yang dibuka langsung di Excel** bisa menghilangkan nol di depan kode (007 menjadi 7) karena Excel mengubahnya saat membuka. Pakai ekspor Excel (XLSX), yang menyimpan kode seperti itu sebagai teks.
- **Tidak diuji di mesin uji:** `docker compose build` (registry Docker tidak bisa diakses dari mesin uji; build memeriksa dirinya sendiri, lihat DEPLOYMENT.md), serta browser Firefox dan Safari. Microsoft Edge memakai mesin yang sama dengan Chrome.
- **Satu instance backend.** Antrean dan cache ada di satu proses; jangan menjalankan beberapa replika.

## Langkah serah terima

1. Build image di mesin yang bisa mengakses npm, PyPI, dan host model OCR (atau siapkan `docker/models/`): `docker compose build`. Build gagal sendiri kalau OCR, PDF.js, atau konversi Word/gambar tidak jalan.
2. Isi `.env` (`DOCUFLOW_FRONTEND_ORIGIN` = alamat HTTPS yang dibuka pengguna), lalu `docker compose up -d`.
3. Tunggu `docker compose ps` menampilkan `healthy`, lalu cek `/api/health`: `ocr.engine_state` harus `ready` dan `formats.docx` harus `true`.
4. Pastikan memori untuk Docker minimal 4 GB (DEPLOYMENT.md, bagian Sizing) dan reverse proxy kantor tidak membuang header keamanan.
5. Uji lewat alamat kantor: PDF digital, PDF scan, Word, PNG/JPG, ekspor Excel dan CSV, Riwayat. Sertakan dokumen asli yang sebelumnya dilaporkan bermasalah, lalu cocokkan hasilnya dengan dokumen aslinya.
6. Sepakati alur laporan masalah: pengguna mengirim nama file dan jamnya; IT melihat `docker compose logs backend --since <jam>`. Halaman yang gagal mencatat jenis error dan traceback-nya di log.
