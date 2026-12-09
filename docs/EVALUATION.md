# Evaluasi: dev set dan holdout

Tujuannya memastikan perbaikan berlaku untuk **dokumen yang belum pernah dilihat**, bukan cuma untuk sampel yang dipakai saat memperbaiki (overfitting).

## Struktur folder (tidak pernah di-commit, sudah di `.gitignore`)

```
samples/
  dev/                 PDF yang boleh dipakai untuk analisa & perbaikan
    ground_truth.json  kunci jawaban dev
  holdout/             PDF ujian. Tidak dibagikan ke siapa pun yang mengubah kode
    ground_truth.json  kunci jawaban holdout (tetap di mesin ini)
```

Usul pembagian: sekitar 2/3 dev, 1/3 holdout. Isi holdout harus **beragam**: vendor lain, scan miring/buram, tabel tanpa garis, multi-halaman, digital dan scan.

## Membuat kunci jawaban

```powershell
python tools\sample_benchmark\draft_truth.py samples\holdout --out samples\holdout\ground_truth.json
```

Hasilnya **DRAFT**, isinya hasil program saat ini. Buka JSON-nya, cocokkan setiap tabel dengan PDF, lalu betulkan header, baris, dan sel. Untuk sel yang cuma awalnya penting, pakai `{"prefix": "teks awal"}`. Untuk sel yang tidak terbaca, pakai `{"any": true}`. Halaman tanpa tabel ditulis `[]`. Setelah selesai diperiksa, **hapus baris `"_status": "DRAFT"`**.

## Mengukur

```powershell
python tools\sample_benchmark\score_samples.py samples\dev     --truth samples\dev\ground_truth.json
python tools\sample_benchmark\score_samples.py samples\holdout --truth samples\holdout\ground_truth.json
```

Angka yang dibaca:
- `tables found`, `false tables`: tabel yang ditemukan, dan "tabel" yang sebenarnya bukan tabel.
- `headers correct`, `row counts correct`: bentuk tabel.
- `cells exact` / `cells OCR-tolerant`: isi sel.
- `line-break mismatch`: sel yang terpecah atau tergabung barisnya, beda dari kunci jawaban.

## Aturan menerima perubahan

1. `pytest` dan tes frontend lulus.
2. Skor **dev** tidak turun di ukuran mana pun.
3. Skor **holdout** tidak turun. Kalau dev naik tapi holdout turun, itu tanda overfitting, dan perubahannya ditolak atau dikaji ulang.
4. Dokumen baru dari user yang gagal masuk ke **holdout** dulu. Setelah diperbaiki dan dikonfirmasi, baru boleh dipindah ke dev.
