# Evaluasi dengan dev set dan holdout

Tujuannya memastikan perbaikan juga berlaku untuk dokumen yang belum pernah dilihat, bukan hanya untuk contoh yang dipakai saat memperbaiki (overfitting).

## Struktur folder

Folder ini tidak pernah di-commit dan sudah tercantum di `.gitignore`.

```
samples/
  dev/                 PDF yang boleh dipakai untuk analisis dan perbaikan
    ground_truth.json  kunci jawaban dev
  holdout/             PDF untuk ujian, tidak diberikan ke orang yang mengubah kode
    ground_truth.json  kunci jawaban holdout (tetap di komputer ini)
```

Pembagian yang disarankan sekitar dua pertiga dev dan sepertiga holdout. Isi holdout sebaiknya beragam: vendor lain, scan miring atau buram, tabel tanpa garis, dokumen beberapa halaman, serta PDF digital dan scan.

## Membuat kunci jawaban

```powershell
python tools\sample_benchmark\draft_truth.py samples\holdout --out samples\holdout\ground_truth.json
```

File yang dihasilkan masih berupa draf, karena isinya diambil dari hasil program saat ini. Buka file JSON-nya, cocokkan setiap tabel dengan PDF, lalu perbaiki header, baris, dan selnya. Untuk sel yang hanya penting bagian awalnya, pakai `{"prefix": "teks awal"}`. Untuk sel yang memang tidak terbaca, pakai `{"any": true}`. Halaman tanpa tabel ditulis `[]`. Setelah semuanya diperiksa, hapus baris `"_status": "DRAFT"`.

## Mengukur

```powershell
python tools\sample_benchmark\score_samples.py samples\dev     --truth samples\dev\ground_truth.json
python tools\sample_benchmark\score_samples.py samples\holdout --truth samples\holdout\ground_truth.json
```

Angka yang perlu dibaca:

- `tables found` dan `false tables`: tabel yang ditemukan, dan "tabel" yang sebenarnya bukan tabel.
- `headers correct` dan `row counts correct`: bentuk tabel.
- `cells exact` dan `cells OCR-tolerant`: isi sel.
- `line-break mismatch`: sel yang barisnya terpecah atau tergabung, berbeda dari kunci jawaban.

## Syarat menerima perubahan

1. `pytest` dan tes frontend lulus.
2. Skor dev tidak turun di ukuran mana pun.
3. Skor holdout tidak turun. Kalau skor dev naik tetapi holdout turun, itu tanda overfitting, dan perubahannya ditolak atau dikaji ulang.
4. Dokumen baru dari pengguna yang gagal dibaca dimasukkan ke holdout dulu. Setelah diperbaiki dan hasilnya dikonfirmasi, dokumen itu baru boleh dipindah ke dev.
