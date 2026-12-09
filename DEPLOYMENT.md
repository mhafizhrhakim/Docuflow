# DocuFlow Deployment Guide

DocuFlow is a browser workspace with no application login. The company IT team owns network access, TLS, DNS, reverse-proxy policy and any identity integration in front of it.

Two scenarios are supported: the official internal deployment with Docker Compose, and a temporary laptop demo through Ngrok.

## Architecture

- `frontend` (Nginx) serves the built Vite app on port `8080` and proxies `/api/*` to the backend.
- `backend` (FastAPI, one Uvicorn worker) runs PyMuPDF, the PDF.js bridge (Node + `pdfjs-dist` inside the image) and RapidOCR on ONNX Runtime.
- Word (.docx) and images (PNG/JPG) are converted to PDF by the backend before extraction (v2.20): Word through headless LibreOffice Writer (`libreoffice-writer-nogui`, no Java, no X11; each conversion uses a throwaway profile and a time limit), images through Pillow + PyMuPDF. The converted PDF goes back to the browser and is then extracted like any uploaded PDF.
- OCR models are **baked into the backend image at build time** and smoke-tested there. The running server needs no internet access.
- Extraction runs as a **background job**: the upload returns HTTP 202 immediately, the browser polls progress and then fetches the result. No request is held open for the duration of a scan, so company reverse proxies with 60–120 s timeouts are fine.
- One named volume, `docuflow-data` → `/var/lib/docuflow`, holds everything persistent: SQLite (anonymous sessions + job progress), upload staging, OCR cache, result cache and finished job results.
- Keep **one backend replica and one worker**. Job queue and OCR coordination are process-local.

## Build requirements

- Docker Engine with the Compose plugin.
- During `docker compose build`: access to npm and PyPI registries, and either access to the RapidOCR model host (modelscope.cn) **or** an offline model bundle in `docker/models/` (see `docker/models/README.md`).
- The PP-OCRv6 small text recognizer (default since v2.23) comes from the `onnxocr==4.0.0` wheel on **PyPI** (Apache-2.0); `tools/fetch_ocr_models.py` checks the wheel and both model files against pinned SHA-256 values. For an offline build, put `onnxocr-4.0.0-py3-none-any.whl` in `docker/models/`.
- During the build, Debian packages for LibreOffice Writer and fonts metric-compatible with Calibri/Cambria/Arial/Times (Carlito, Caladea, Liberation). The backend image grows by roughly 400–500 MB.
- The build fails if OCR models cannot be loaded, the smoke OCR cannot read its test image, the PDF.js bridge cannot read a PDF, or `docker/smoke_convert.py` cannot turn a test Word file and image into PDF. A broken image never reaches the server.

Building on a developer machine and transferring the image (`docker save` / registry) is fine; the server itself then needs no outbound access.

## Configure

```sh
cp .env.example .env
```

Set at least:

```dotenv
DOCUFLOW_FRONTEND_ORIGIN=https://docuflow.kantor.local   # exact URL users open, no path
DOCUFLOW_BIND_ADDRESS=127.0.0.1                          # interface the reverse proxy reaches
DOCUFLOW_HTTP_PORT=8080
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `DOCUFLOW_FRONTEND_ORIGIN` | `http://localhost:8080` | Allowed browser origin. HTTPS required except for localhost testing. |
| `DOCUFLOW_SESSION_COOKIE_SECURE` | `auto` | `auto` = Secure cookie in production. Browsers drop Secure cookies on plain HTTP, so a test via `http://<server-ip>:8080` needs `false` **temporarily**; use HTTPS for real use. |
| `MAX_UPLOAD_MB` | `0` | `0` = no fixed size; an upload is refused only when the server's disk cannot hold it (free space minus `UPLOAD_MIN_FREE_DISK_MB`). A number is an optional cap; Nginx has no body limit (`client_max_body_size 0`). |
| `MAX_PDF_PAGES` | `0` | `0` = no page limit. A number is an optional cap. |
| `INSPECTION_WORKERS` | `auto` | Ceiling of concurrent documents, from the CPU count (`(cores+1)//2`). Free RAM is checked live before every document starts, not frozen at startup. |
| `OCR_MAX_INFERENCES` | `auto` | Optional hard cap on concurrent OCR inferences. |
| `OCR_INTRA_OP_THREADS` | `auto` | ONNX threads per OCR page: 1 on 1-3 cores, 2 on 4-11, 3 on 12-15, 4 on 16+. Pages run side by side on the remaining cores. |
| `OCR_MODEL` | `ppocrv6-small` | Text recognizer for scans (v2.23). `ppocrv6-small` reads the audit scans far more accurately (item text exactly right 97% vs 72% on real delivery notes). `ppocrv5` restores the earlier recognizer; both are in the image, so switching needs only `docker compose up -d --force-recreate backend`. `/api/health` shows the active one in `ocr.model`. |
| `OCR_MODEL_TIER` | `mobile` | Keep `mobile`: its Latin recognizer reads Indonesian/English best and keeps word spacing. `server` uses the Chinese/English recognizer, which glues Latin words; a stronger server gets faster through parallel pages, not through this setting. Changing it requires `docker compose build`. |
| `OCR_DPI_DEFAULT` / `OCR_DPI_MAX` | `150` / `210` | Scan render resolution bounds. |
| `OCR_SLOT_WAIT_TIMEOUT_SECONDS` | `0` | `0` = a queued scan page waits as long as needed and is never failed for being queued. A number restores a hard timeout. |
| `DOCUFLOW_CACHE_MAX_MB` / `DOCUFLOW_OCR_CACHE_MAX_MB` | `auto` | Cache size backstop = 5 % of the disk space available to the cache (at least 512 MB / 256 MB). A number is a fixed cap. |

Nothing is fixed by the product (v2.16). The scheduler sizes document workers, OCR slots and ONNX threads from the CPU count, re-checks CPU load and free RAM every couple of seconds, counts its own running OCR as its own (so a busy server does not throttle itself), and only backs off for load from other processes or low memory. Under heavy memory pressure it still runs one item at a time rather than failing. Waiting uploads have no count limit; each sees its place in line (`antrean ke-N`) and is kept alive however long the queue takes. The same configuration works on a laptop and on a large server: more cores and RAM mean more pages in parallel.

The backend log prints the resolved values at startup, for example `DocuFlow resources: adaptive (cpu_cores=8, document_workers=4, ocr_threads_per_page=2); no fixed caps`. If it lists fixed caps you did not intend, remove those lines from `.env`. `/api/health` → `resources` shows live capacity and the document queue.

Network speed: OCR and table extraction run on the server CPU, so a faster connection does not make extraction itself faster. It shortens the upload and the download of the result (JSON results are gzip-compressed by the backend, typically to a fifth or less), and the browser polls progress more often on a fast link and less often on a slow or data-saving one.

## Start and operate

```sh
docker compose config
docker compose build
docker compose up -d
docker compose ps
docker compose logs -f backend
curl -fsS http://localhost:8080/api/health
```

`/api/health` reports `ocr.engine_state`; it becomes `ready` within seconds because models are already in the image. `formats.docx` must be `true` in Docker (LibreOffice is in the image).

Stop without deleting data: `docker compose down`. Do **not** use `docker compose down -v` routinely: it deletes `docuflow-data`.

Upgrading: replace the source, `docker compose build`, `docker compose up -d`. Data in `docuflow-data` is kept; caches are versioned and invalidate themselves when the pipeline changes.

## Storage, privacy, retention

`docuflow-data` contains document-derived data (OCR text, extracted tables, job results). Treat it as sensitive.

- Uploaded PDFs are staged only while queued/processing and removed afterwards.
- Result cache and OCR cache: at most 24 h (v2.19, matches the browser history). Deleting a document from Riwayat removes its server cache entries immediately. Size backstop for both follows free disk (5 %, at least 512 MB / 256 MB). Job results: removed as soon as the browser has fetched them, otherwise 1 h after completion.
- Expired sessions and job metadata are removed by a periodic cleanup.
- Back up or delete the volume only under the company retention policy.

## Network and security

- Only the Nginx port is published, bound to `127.0.0.1` by default; the backend is reachable only inside the Compose network.
- Terminate TLS at the company reverse proxy/gateway and restrict access to company networks/VPN. The app has no login by design.
- Production mode disables FastAPI's `/docs`. CORS allows only the configured origin. Write endpoints require the per-session CSRF token.
- Do not expose the service on a public interface without company access control.

## Verification

From the repository root:

```sh
python -m pip install -r backend/requirements-dev.txt -c backend/requirements.lock
python -m pytest tests -q
node --test tests/*.mjs
npm run build
docker compose build
```

Then in the browser, through the real company URL: upload a digital PDF, a scanned PDF, a Word (.docx) file and a PNG/JPG image, watch progress, compare tables with the source pages, export Excel (sheet "Tampilan" + "Data") and CSV. A non-empty table is not proof of accuracy; check representative company documents before handing the tool to auditors.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Build stops at `[prefetch] ERROR: OCR engine not ready` | The build machine cannot reach the model host. Fill `docker/models/rapidocr/` from a working environment and rebuild. |
| Build stops at `PDF.js bridge returned no pages` | `npm ci` failed to install `pdfjs-dist`/`@napi-rs/canvas` in the build stage; check the build log. |
| Backend exits on startup | `DOCUFLOW_FRONTEND_ORIGIN` spelling/scheme. Production needs an explicit HTTPS origin (HTTP only for localhost). |
| Page loads but every action fails with session errors | Site opened over plain HTTP with a Secure cookie. Use HTTPS, or for a short internal test set `DOCUFLOW_SESSION_COOKIE_SECURE=false`. |
| HTTP 413 on upload | A cap was set: `MAX_UPLOAD_MB` in `.env`, or a `client_max_body_size` on the company reverse proxy in front of Nginx. |
| HTTP 507 on upload | The server disk is nearly full (`df -h` on the Docker volume). |
| "melebihi batas … halaman" | `MAX_PDF_PAGES` was set in `.env`; set `0` to remove the cap. |
| "Word (.docx) belum tersedia" in the footer / HTTP 503 on a .docx | LibreOffice is missing. In Docker this cannot happen (the build checks it); on a laptop install LibreOffice or set `DOCUFLOW_SOFFICE_PATH`. |
| HTTP 422 "gagal diubah ke PDF" | The Word file or image is damaged, password-protected, or an old `.doc`; open and save it again as `.docx`/PNG/JPG. |
| Scans slow under load | `docker stats` and `/api/health` → `resources`. More CPU cores (and RAM) give more parallel pages automatically; check that Docker does not limit the container's CPUs/memory. |

## Temporary demo through Ngrok

Only while no company server exists:

```sh
docker compose up --build -d
ngrok http 8080
```

Share the HTTPS URL only with approved testers, use only documents approved for the demo, and stop both Ngrok and `docker compose down` afterwards. Anyone with the URL can upload; apply Ngrok access restrictions.

## Handover checklist for IT

- Server size (CPU/RAM/disk), DNS name, TLS termination, firewall/VPN scope.
- Build location (with model access or offline bundle) and image transfer method.
- Exact `DOCUFLOW_FRONTEND_ORIGIN`, bind address and port.
- Retention, backup and deletion policy for the `docuflow-data` volume.
- Smoke test through the real company URL: digital + scan upload, progress, Excel/CSV export.
