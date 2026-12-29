# Audit barang

47 tata letak invoice, surat jalan, dan packing list fiktif untuk menguji tabel barang yang tidak punya garis pemisah antar barang: tabel yang hanya bergaris kolom, hanya punya garis di bawah header, tanpa garis sama sekali, dan sebagai pembanding tabel bergaris penuh. Yang divariasikan antara lain jumlah baris deskripsi (1 sampai 19), jarak antar barang, ukuran dan jenis huruf, susunan kolom, bahasa header, judul kelompok di antara barang, deskripsi yang bersambung ke halaman berikutnya, catatan di bawah tabel, dan total di halaman tersendiri.

Setiap tata letak diuji sebagai PDF digital, scan, dan scan pudar. Hasilnya dibandingkan dengan daftar barang yang dipakai saat menggambar dokumennya.

```
python tools/item_audit/make_items.py             # membuat PDF uji di tools/item_audit/out (tidak masuk Git)
python tools/item_audit/audit.py                  # menjalankan ekstraksi dan menghitung hasilnya
python tools/item_audit/audit.py --detail A01_basic   # menampilkan barang yang berbeda di satu tata letak
```

Setelah mengubah mesin ekstraksi, buat juga satu set baru dengan angka acak lain, supaya yang diukur bukan hanya dokumen yang sudah pernah dilihat. `--root` mengukur salinan repo lain (misalnya versi sebelumnya) dengan berkas yang sama:

```
python tools/item_audit/make_items.py out_baru --seed 7301
python tools/item_audit/audit.py out_baru
python tools/item_audit/audit.py out_baru --root ../docuflow-lama
```

Angka yang dihitung: `items` (nomor, kode, jumlah, satuan, dan harga benar semua), `text` (seluruh deskripsi benar; pada scan cukup 93% hurufnya, supaya salah baca satu huruf tidak dihitung sebagai baris yang salah), `rows` (baris yang keluar), dan `double` (tabel yang areanya sudah dimuat tabel lain).

Jalankan dari folder repo setelah model OCR terpasang (`python tools/fetch_ocr_models.py`). Semua nama dan angka di dokumen uji dibuat-buat. Jangan menaruh dokumen asli di folder ini.
