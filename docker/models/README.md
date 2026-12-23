# Model OCR untuk build offline (opsional)

Kalau mesin yang menjalankan `docker compose build` tidak boleh mengakses host model (modelscope.cn), isi folder ini dari environment yang OCR-nya sudah jalan:

```
docker/models/rapidocr/     <- isi folder .venv/Lib/site-packages/rapidocr/models
docker/models/rapid_table/  <- isi folder .venv/Lib/site-packages/rapid_table/models   (opsional)
```

Saat build, file-file ini disalin ke image lalu diuji (`docker/prefetch_ocr_models.py`). Kalau folder ini kosong, model diunduh sekali di mesin build. Server production tidak butuh akses internet sama sekali.

Ukuran model puluhan MB, jadi jangan di-commit ke Git kecuali diminta tim IT.

## PP-OCRv6

Model pembaca teks default (PP-OCRv6 small) diambil dari wheel `onnxocr==4.0.0` di PyPI, lalu dicek SHA-256-nya oleh `tools/fetch_ocr_models.py`. Untuk build tanpa internet, taruh file `onnxocr-4.0.0-py3-none-any.whl` di folder ini. File itu bisa diunduh dari komputer lain dengan `pip download --no-deps onnxocr==4.0.0`.
