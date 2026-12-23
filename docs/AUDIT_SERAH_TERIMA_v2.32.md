# Audit kesiapan serah terima v2.32

Tanggal: 10 Desember 2026.

Dokumen ini ditujukan untuk tim IT yang menerima DocuFlow dan untuk pengguna yang ingin tahu batas kemampuan aplikasinya. Langkah instalasi dan operasional ada di [DEPLOYMENT.md](../DEPLOYMENT.md), dan alasan teknis setiap perubahan ada di [DECISIONS.md](DECISIONS.md). Audit akurasi header yang lebih baru ada di [AUDIT_RILIS_v2.37.md](AUDIT_RILIS_v2.37.md).

## Ringkasan

- Tujuan audit ini: aplikasi tidak boleh gagal tanpa penjelasan, tidak boleh membuat server mati, dan harus bisa dioperasikan tim IT tanpa bantuan pembuatnya.
- Semua jalur gagal yang ditemukan sudah diperbaiki atau diberi pesan yang menjelaskan apa yang harus dilakukan. Selama semua uji di bawah, tidak ada error 500, server yang mati, atau layar yang menunggu tanpa akhir.
- OCR tetap tidak bisa benar 100% di semua dokumen. Kesalahan yang tersisa hampir semuanya berupa tanda baca atau huruf di kolom deskripsi pada scan berkualitas rendah. Angka (Qty, harga, jumlah) dan kode dicek silang otomatis dan ditandai kuning kalau janggal.
- Setelah deploy, aplikasi masih perlu diuji dengan dokumen asli tim audit, terutama dokumen yang sebelumnya bermasalah. Dokumen asli tidak boleh masuk repo, jadi uji ini dilakukan di server kantor.

## Cara pengujian

Semua dokumen uji dibuat sendiri dan isinya fiktif. Mesin uji: 2 vCPU, 8 GB RAM, Python 3.11, dengan versi library yang sama dengan image Docker.

| Jenis uji | Isi | Hasil |
| --- | --- | --- |
| Tes otomatis | pytest (backend) dan node (frontend) | pytest 781 lulus, 0 gagal, 3 dilewati karena butuh PDF contoh lokal yang memang tidak ikut repo. Ada 14 tes baru untuk v2.32. Node 106 lulus, dan `npm run build` berhasil. |
| 28 file bermasalah lewat API | file yang bukan PDF, PNG yang dinamai .pdf, PDF berpassword (user dan owner), PDF 0 halaman, PDF terpotong, halaman raksasa dan sangat kecil, halaman diputar 90/180/270°, halaman kosong, tabel yang hanya berisi header, scan terputar 90° dan terbalik, scan 1-bit, CMYK, PNG transparan, scan 72 dan 600 DPI, scan dengan lapisan teks yang salah, campuran digital dan scan, anotasi dan form, teks yang mirip rumus Excel, dan karakter khusus | Semua selesai dengan status yang benar, atau ditolak dengan pesan yang jelas (HTTP 400). |
| Ukuran halaman | A3, A2, A1, A0, 4.000 pt, 14.400 pt | A3 sampai A0 benar. Di atas A0 sebagian kata kecil hilang (di luar cakupan). Sebelum perbaikan, halaman 14.400 pt membuat server kehabisan memori (6 GB) dan mati. |
| Dokumen panjang | PDF digital 150 halaman, scan 30 halaman (14,6 MB) | Digital: 24 detik, memori puncak 0,55 GB. Scan: 59–63 detik, memori puncak 1,9 GB. File yang sama diunggah ulang: 0,1 detik dari cache. |
| Beban bersamaan | 6 upload sekaligus: 3 scan 30 halaman, 2 digital 150 halaman, dan 1 file kecil | Semua selesai lewat antrean dengan memori puncak 2,4 GB, dan server tetap hidup. |
| Server mati di tengah job | backend dimatikan paksa (seperti kehabisan memori) saat scan 30 halaman sedang diproses, lalu dinyalakan lagi | Job ditandai terhenti dan browser langsung menampilkan "Ekstraksi terhenti karena server dimulai ulang. Upload ulang dokumennya." Upload berikutnya berjalan normal. |
| Upload saat server baru menyala | upload ketika model OCR masih dimuat (3 kali) | Semua berhasil. |
| Browser sungguhan | Chrome, build production, Nginx dengan `nginx.conf` proyek, backend mode production, header CSP | Single PDF: invoice digital, fotokopi gelap, PDF terpotong, PDF berpassword, halaman kosong, scan terputar, dan scan 30 halaman. Multi-document: 4 file (PDF, scan, PNG, PDF terpotong). Ekspor XLSX dan CSV, lalu Riwayat dibuka ulang. Tidak ada error di console dan tidak ada pelanggaran CSP. |
| Akurasi (regresi) | stress test 84 scan (4.752 sel), uji terpisah 60 scan (13.164 sel), dan 414 berkas uji lama | Sama persis dengan v2.31.2. Stress test: 20 sel salah, 5 tanpa tanda kuning, 0 baris hilang. Uji terpisah: 109 sel salah, 65 tanpa tanda kuning (64 di kolom deskripsi), 0 baris hilang. 414 berkas identik (isi, tanda, judul grup, status halaman). |
| Keamanan | audit dependency, header, ekspor, upload | `pip-audit` dan `npm audit` tidak menemukan kerentanan. Header CSP aktif. Ekspor tidak bisa membawa rumus. Nama file upload tidak pernah dipakai sebagai path. Satu-satunya pemakaian `innerHTML` di frontend memakai HTML yang sudah di-escape. |

## Temuan dan perbaikan

| No. | Temuan | Sebelum | Sesudah (v2.32) |
| --- | --- | --- | --- |
| 1 | Halaman berukuran ekstrem | Server kehabisan memori dan mati, upload lain ikut gagal | Render dibatasi 36 megapiksel (12 megapiksel untuk deteksi stempel). Halaman A4 sampai A0 tidak terpengaruh. |
| 2 | Halaman scan kosong (sisi belakang kertas) | "OCR gagal" | "Halaman kosong", tidak dihitung sebagai kegagalan |
| 3 | Halaman scan yang tidak terbaca sama sekali | Pesan teknis berbahasa Inggris | Pesan yang menjelaskan langkahnya: scan ulang berwarna 200–300 DPI |
| 4 | Scan terputar 90° | Tabel kosong tanpa penjelasan | "Halaman terputar" beserta cara memutarnya |
| 5 | PDF terpotong (unduhan atau lampiran tidak lengkap) | Tampil sebagian tanpa peringatan. Di Single PDF tabelnya tidak muncul karena pratinjau gagal, dan kalau ada halaman scan, seluruh analisis dianggap gagal | Muncul peringatan merah. Tabel yang masih terbaca tetap tampil walaupun pratinjau gagal. Halaman scan yang gambarnya terpotong dilaporkan tidak terbaca karena file rusak. Di Multi-document, kartunya gagal dengan saran untuk mengunduh ulang. |
| 6 | Error di salah satu langkah deteksi tabel | Seluruh halaman gagal | Langkah itu dilewati dan dicatat di log, halaman tetap diproses. Error di satu halaman digital tidak menghentikan halaman lain. |
| 7 | Gangguan OCR sesaat | Halaman langsung gagal | Dicoba ulang sekali sebelum dinyatakan gagal |
| 8 | Teks yang diawali `=`, `+`, `-`, atau `@` di ekspor | Excel memperlakukannya sebagai rumus | Selalu disimpan sebagai teks (XLSX, CSV, dan salinan clipboard) |
| 9 | Angka lebih dari 15 digit (NIK, NPWP, rekening) | Excel membulatkan digit terakhir menjadi 0 | Tetap disimpan sebagai teks |
| 10 | Server restart di tengah ekstraksi | Browser menunggu 60 detik, lalu muncul "Hasil ekstraksi belum tersedia" | Langsung muncul "Ekstraksi terhenti karena server dimulai ulang. Upload ulang dokumennya." |
| 11 | Foto di atas sekitar 180 megapiksel | "Gambar tidak dapat dibaca… rusak" | "Gambar terlalu besar" beserta sarannya |
| 12 | Kerentanan dependency (opentelemetry-api, ReDoS) | versi 1.45.1 | versi 1.45.2 |
| 13 | Header keamanan | Belum ada Content-Security-Policy | CSP aktif, dan PDF.js berjalan tanpa `eval` |
| 14 | Panduan di aplikasi | Menyarankan scan grayscale, bertentangan dengan panduan tertulis yang menyarankan scan berwarna | Isinya disamakan dan ditambah bagian arti pesan halaman |

## Batasan yang masih ada

- OCR tidak sempurna. Pada uji terpisah, 65 dari 13.164 sel salah tanpa tanda kuning, dan 64 di antaranya ada di kolom deskripsi (koma dan titik tertukar, atau spasi hilang). Pada scan 150–300 DPI jumlahnya hanya 7 dari 9.873 sel. Hasil DocuFlow tetap alat bantu baca, dan angka penting harus dicocokkan dengan dokumen asli.
- Dokumen asli tim audit belum diuji ulang dengan v2.32. Uji di mesin pengembang memakai replika fiktif. Uji dengan dokumen asli dilakukan setelah deploy (langkah 5 di bawah).
- Halaman yang terputar 90° tidak diputar otomatis, karena pemutaran otomatis akan menggeser posisi baris dan sorotan sumber.
- Halaman di atas A0 dirender dengan resolusi lebih rendah, sehingga kata yang kecil bisa hilang.
- PDF yang rusak hanya menampilkan bagian yang masih terbaca.
- CSV yang dibuka langsung di Excel bisa kehilangan nol di depan kode (007 menjadi 7) karena Excel mengubahnya saat membuka file. Pakai ekspor Excel (XLSX), yang menyimpan kode seperti itu sebagai teks.
- Yang tidak diuji di mesin uji: `docker compose build` (registry Docker tidak bisa diakses dari mesin uji, tetapi build memeriksa dirinya sendiri, lihat DEPLOYMENT.md), serta browser Firefox dan Safari. Microsoft Edge memakai mesin yang sama dengan Chrome.
- Backend hanya boleh berjalan satu instance karena antrean dan cache ada di satu proses.

## Langkah serah terima

1. Build image di mesin yang bisa mengakses npm, PyPI, dan host model OCR (atau siapkan `docker/models/`), lalu jalankan `docker compose build`. Build berhenti sendiri kalau OCR, PDF.js, atau konversi Word/gambar tidak jalan.
2. Isi `.env` (`DOCUFLOW_FRONTEND_ORIGIN` diisi alamat HTTPS yang dibuka pengguna), lalu jalankan `docker compose up -d`.
3. Tunggu sampai `docker compose ps` menunjukkan `healthy`, lalu buka `/api/health`. `ocr.engine_state` harus `ready` dan `formats.docx` harus `true`.
4. Pastikan memori untuk Docker minimal 4 GB (DEPLOYMENT.md, bagian Kebutuhan server) dan reverse proxy kantor tidak membuang header keamanan.
5. Uji lewat alamat kantor dengan PDF digital, PDF scan, Word, PNG/JPG, ekspor Excel dan CSV, serta Riwayat. Sertakan dokumen asli yang sebelumnya bermasalah, lalu cocokkan hasilnya dengan dokumen aslinya.
6. Sepakati alur laporan masalah. Pengguna mengirim nama file dan jamnya, lalu IT melihat `docker compose logs backend --since <jam>`. Halaman yang gagal mencatat jenis error dan traceback-nya di log.
