# Audit rilis v2.37: akurasi header dan kolom

Tanggal: 16 Desember 2026.

Audit ini menjawab satu pertanyaan: apakah kolom header masih bisa tiba-tiba hilang, terbelah, atau tercampur. Alasan teknis setiap perbaikan ada di [DECISIONS.md](DECISIONS.md). Audit kesiapan serah terima sebelumnya ada di [AUDIT_SERAH_TERIMA_v2.32.md](AUDIT_SERAH_TERIMA_v2.32.md).

## Ringkasan

Tidak ada pembaca tabel yang bisa dijamin benar 100% untuk tata letak yang belum pernah ditemuinya. Yang bisa dipastikan adalah tiga hal:

1. Setiap kasus yang sudah ditemukan dikunci dengan tes otomatis, jadi kalau muncul lagi akan langsung ketahuan.
2. Dokumen yang sama selalu menghasilkan tabel yang sama.
3. Sebanyak mungkin kesalahan yang tersisa diberi tanda kuning, tidak lolos diam-diam.

Uji sebelumnya belum cukup untuk menjawab pertanyaan di atas. Uji itu memakai tata letak yang sudah dikenal, dan untuk scan, kunci jawabannya adalah hasil ekstraksi versi digital dari dokumen yang sama. Akibatnya, kesalahan pada PDF digital sendiri tidak pernah terlihat.

Karena itu audit ini memakai 16 tata letak fiktif baru dengan kunci jawaban dari data yang digambar. Di v2.36, PDF digital yang bersih pun menghasilkan 269 sel salah tanpa tanda kuning dan 16 baris hilang, dan kolom Paraf pada scan yang sedikit miring terisi ✓ yang salah.

Setelah perbaikan di v2.37:

- PDF digital: 0 sel salah, 0 baris hilang, semua header benar.
- Scan lurus 200 DPI: 0 sel salah.
- Semua uji lama memberi hasil yang sama persis dengan sebelumnya.

Yang masih tersisa adalah tabel tanpa garis kolom (garis tegak) yang di-scan miring 2–3°. Pada kondisi itu kolom masih bisa tergabung tanpa tanda kuning, jadi kertas sebaiknya di-scan selurus mungkin, paling banyak miring 1°.

## Cara pengujian

Semua dokumen uji fiktif. Mesin uji: 2 vCPU, Python 3.11, dan model OCR yang sama dengan image Docker.

| Jenis uji | Isi | Hasil v2.37 |
| --- | --- | --- |
| Tes otomatis | pytest backend, node frontend | pytest 806 lulus, 3 dilewati. Dari 9 tes baru, 8 gagal kalau dijalankan pada kode v2.36. Node 122 lulus. |
| Regresi | stress test 84 scan (4.752 sel), uji terpisah 60 scan (13.164 sel), 414 berkas A/B (korpus, replika, matriks, benchmark, dan 5 dokumen asli) | Sama persis dengan v2.36: isi sel, tanda kuning, judul grup, konteks, dan status halaman. |
| Konsistensi | scan yang sama diproses dua kali tanpa cache | Hash hasilnya sama. |
| Tata letak baru (`tools/header_audit/`) | 16 tata letak, masing-masing sebagai PDF digital dan 5 versi scan, ditambah miring 1°, 1,5°, dan 2° untuk 5 tata letak yang paling peka. Total 111 dokumen, 117 tabel, dan 13.269 sel dengan kunci jawaban. | Lihat tabel berikutnya. |
| Kolom Paraf pada formulir lembur bertanda tangan | 10 replika lurus (314 sel) dan 12 replika yang dimiringkan lagi 1°, 2,5°, dan −2° (374 sel) | Replika lurus: 312 benar, sama dengan v2.36. Replika miring: 367 benar, sebelumnya 242. |

### Tata letak baru, sebelum dan sesudah

| Kondisi | Sel salah (v2.36 / v2.37) | Salah tanpa tanda kuning | Baris hilang atau berlebih | Tabel dengan header salah |
| --- | --- | --- | --- | --- |
| PDF digital | 269 / 0 | 269 / 0 | 25 / 0 | 4 / 0 |
| Scan 200 DPI | 39 / 0 | 39 / 0 | 0 / 0 | 1 / 0 |
| Scan 100 DPI | 31 / 2 | 31 / 2 | 0 / 0 | 2 / 1 |
| JPEG berat | 33 / 5 | 29 / 0 | 0 / 0 | 2 / 1 |
| Tinta pudar | 69 / 36 | 25 / 6 | 0 / 0 | 2 / 1 |
| Miring 1° | 77 / 0 | 25 / 0 | 0 / 0 | 2 / 0 |
| Miring 1,5° | 31 / 4 | 27 / 0 | 0 / 0 | 1 / 0 |
| Miring 2° | 31 / 31 | 13 / 13 | 0 / 0 | 1 / 1 |
| Miring 3° | 219 / 201 | 183 / 131 | 11 / 0 | 3 / 3 |
| Total | 799 / 279 | 641 / 152 | 36 / 0 | 18 / 7 |

Di 7 tabel scan muncul satu kolom kosong tanpa judul, sama seperti sebelumnya. Nilai di kolom sebelahnya tetap berada di bawah judul yang benar, jadi kolom ini tidak dihitung sebagai sel salah.

## Temuan dan perbaikan

| No. | Masalah di v2.36 | Contoh | Hasil di v2.37 |
| --- | --- | --- | --- |
| 1 | Kolom berjudul "#" hilang. Nomor baris menempel ke kolom sebelahnya sehingga semua kolom bergeser satu. Di tabel zebra dengan header gelap, baris 9 dan 10 tergabung dan baris 11–16 hilang. | "1 PN-2951" di kolom Part No. | "#" tetap menjadi kolom sendiri dan semua baris ada. |
| 2 | Judul "Tax %" terbelah menjadi "Tax" dan "%" karena berada di atas angka rata kanan. Nilai Tax, Net, dan Amount bergeser satu kolom. | Kolom "Tax" kosong | "Tax %" utuh dan nilainya di kolom yang benar. |
| 3 | Pada surat jalan tanpa garis, baris barang pertama ikut masuk ke judul kolom, dan kolom Banyaknya tergabung dengan Satuan. | "Nama Barang (Tali tambang nylon 12 mm)", "10 Rol" | Judul bersih, "10" dan "Rol" terpisah. |
| 4 | Pada judul bertingkat tanpa garis, sub-judul tidak dipakai sebagai judul kolom. | "Quantity" di atas "Order" dan "Deliv." | Menjadi "Quantity Order" dan "Quantity Deliv." |
| 5 | Pada scan miring 1–3°, garis baris di kolom Paraf terbaca sebagai paraf, dan paraf bisa terhitung untuk baris sebelahnya. Penyebabnya, kotak sel dari OCR datar, sedangkan garis tabelnya ikut miring. | 10–14 dari 21 sel kosong berisi ✓ | Posisi baris sekarang diambil dari garis tabel yang miring. Formulir uji: 0 salah. Replika bertanda tangan yang miring: 98% benar. |

## Yang belum bisa dijamin

- Tabel tanpa garis kolom yang di-scan miring 2–3°. Kolom yang rapat bisa tergabung dan barisnya bergeser. Pada kemiringan 3° ada 131 sel salah tanpa tanda kuning, dan 128 di antaranya berasal dari tiga tabel tanpa garis tegak (tabel zebra, surat jalan, dan tabel angka yang rapat). Tabel bergaris hampir tidak terpengaruh. Untuk pemakaian, kertas perlu diletakkan lurus di pemindai. Perbaikan yang diusulkan berikutnya adalah peringatan "scan miring" di halaman, supaya kasus seperti ini selalu ditandai.
- Judul bertingkat pada scan pudar atau miring 3°. Label grup ("Quantity") bisa muncul sebagai kolom kosong tersendiri. Nilai Order dan Deliv. tetap berada di bawah judul yang benar, dan barisnya ditandai kuning.
- Kolom kosong tanpa judul kadang muncul pada scan beresolusi rendah. Kolom itu kosong, dan nilai di sebelahnya tetap benar.
- Salah baca OCR pada satu huruf atau tanda baca, misalnya "Shackie" untuk "Shackle", atau "224.684.00" untuk "224.684,00". Fitur Saran menangkap kesalahan yang berulang di dokumen, tetapi tidak bisa menangkap kesalahan yang hanya muncul sekali.

## Mengulang audit

```
python tools/header_audit/make_layouts.py
python tools/header_audit/audit.py --detail
```

Jalankan dari folder proyek (model OCR dari `python tools/fetch_ocr_models.py` harus sudah terpasang). Jangan menaruh dokumen asli di folder audit ini.
