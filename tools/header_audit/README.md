# Audit header

Enam belas tata letak tabel fiktif untuk menguji bagian header yang paling sering salah dibaca: judul dua dan tiga baris, judul grup di atas dua kolom, header gelap bertulisan putih, kolom yang judulnya hanya "#", "Tax %" di atas angka rata kanan, surat jalan tanpa garis dengan satu garis di bawah header, tabel yang bersambung ke halaman berikutnya tanpa header ulang, dua tabel di satu halaman, timesheet dengan baris akhir pekan berarsir dan kolom Paraf, dan lainnya.

Setiap tata letak diuji sebagai PDF digital dan lima versi scan (200 DPI, 100 DPI, miring 3°, JPEG berkualitas rendah, dan tinta pudar). Hasilnya dibandingkan dengan judul kolom dan baris yang dipakai saat menggambar dokumennya.

```
python tools/header_audit/make_layouts.py     # membuat PDF uji di tools/header_audit/out (tidak masuk Git)
python tools/header_audit/audit.py --detail   # menjalankan ekstraksi dan menghitung kesalahannya
```

Jalankan dari folder repo setelah model OCR terpasang (`python tools/fetch_ocr_models.py`). Semua nama dan angka di dokumen uji dibuat-buat. Jangan menaruh dokumen asli di folder ini.
