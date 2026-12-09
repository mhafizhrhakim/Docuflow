# Bundle model OCR offline (opsional)

Kalau mesin yang menjalankan `docker compose build` tidak boleh mengakses internet ke host model
(modelscope.cn), isi folder ini dari environment yang OCR-nya sudah jalan:

```
docker/models/rapidocr/     <- isi folder  .venv/Lib/site-packages/rapidocr/models
docker/models/rapid_table/  <- isi folder  .venv/Lib/site-packages/rapid_table/models   (opsional)
```

Saat build, file disalin ke image lalu diuji (`docker/prefetch_ocr_models.py`). Kalau folder kosong,
model diunduh sekali di mesin build. Server produksi tidak butuh akses internet sama sekali.

Model berukuran puluhan MB; jangan commit ke Git kecuali tim IT memintanya.

## PP-OCRv6 (v2.23)

Model pembaca teks default (PP-OCRv6 small) diambil dari wheel `onnxocr==4.0.0` di PyPI dan dicek
SHA-256-nya (`tools/fetch_ocr_models.py`). Untuk build tanpa internet, taruh file
`onnxocr-4.0.0-py3-none-any.whl` di folder ini (unduh di mesin lain dengan
`pip download --no-deps onnxocr==4.0.0`).
