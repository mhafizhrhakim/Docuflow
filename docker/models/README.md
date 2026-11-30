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
