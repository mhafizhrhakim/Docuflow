# syntax=docker/dockerfile:1
#
# DocuFlow images
#   target "backend":  FastAPI + PyMuPDF + RapidOCR (+ Node/PDF.js bridge), models baked in,
#                      LibreOffice Writer (headless) for Word (.docx) -> PDF
#   target "frontend": Nginx serving the Vite build and proxying /api to the backend
#
# Build machine needs package registries (npm, PyPI) and, unless docker/models/
# is filled, the OCR model host once. The running server needs no internet.

# Debian-based Node so its binary also runs in the Debian-based Python image.
FROM node:20-bookworm-slim AS frontend-build
WORKDIR /workspace
COPY package.json package-lock.json ./
RUN npm ci --include=dev
COPY frontend ./frontend
RUN npm run build \
    && mkdir -p /pdfjs-runtime \
    && cp -r node_modules/pdfjs-dist /pdfjs-runtime/pdfjs-dist \
    && cp -r node_modules/@napi-rs /pdfjs-runtime/@napi-rs

FROM python:3.11-slim-bookworm AS backend

ARG OCR_MODEL_TIER=mobile
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    HOME=/home/docuflow \
    TMPDIR=/tmp \
    OCR_MODEL_TIER=${OCR_MODEL_TIER} \
    OCR_PPOCRV6_DIR=/opt/docuflow/models/ppocrv6 \
    DOCUFLOW_DATA_DIR=/var/lib/docuflow

WORKDIR /app

# libreoffice-writer-nogui: headless Word -> PDF (v2.20), no Java, no X11.
# Fonts metric-compatible with Calibri/Cambria (Carlito/Caladea) and
# Arial/Times/Courier (Liberation) keep Word layouts from shifting.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libgomp1 \
        libreoffice-writer-nogui \
        fonts-crosextra-carlito fonts-crosextra-caladea fonts-liberation2 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system docuflow \
    && useradd --system --gid docuflow --create-home --home-dir /home/docuflow docuflow

# Node runtime + PDF.js for backend/engine/pdfjs_table_bridge.mjs. Without these
# the backend silently falls back to PyMuPDF-only native analysis, which differs
# from the developer laptop. Node resolves "pdfjs-dist" from /app/node_modules.
COPY --from=frontend-build /usr/local/bin/node /usr/local/bin/node
COPY --from=frontend-build /pdfjs-runtime/ /app/node_modules/

COPY backend/requirements.txt backend/requirements.lock ./backend/
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r backend/requirements.txt -c backend/requirements.lock \
    && python -m pip install --no-cache-dir --no-deps rapid-table==3.0.2

COPY backend ./backend
COPY docker/prefetch_ocr_models.py docker/smoke_convert.py ./docker/
COPY tools/fetch_ocr_models.py ./tools/
COPY docker/models /tmp/docuflow-models

# Bake and smoke-test OCR models, the PDF.js bridge and Word/image conversion.
# The build fails here, not on the server, if any of them is missing or broken.
# PP-OCRv6 small recognizer (v2.23): from the onnxocr wheel on PyPI, or from
# docker/models/onnxocr-4.0.0-py3-none-any.whl for offline builds; every file
# is checked against a pinned SHA-256.
RUN if [ -f /tmp/docuflow-models/onnxocr-4.0.0-py3-none-any.whl ]; then \
        python tools/fetch_ocr_models.py --target "$OCR_PPOCRV6_DIR" --wheel /tmp/docuflow-models/onnxocr-4.0.0-py3-none-any.whl; \
    else \
        python tools/fetch_ocr_models.py --target "$OCR_PPOCRV6_DIR"; \
    fi
RUN python docker/prefetch_ocr_models.py \
    && python docker/smoke_convert.py \
    && rm -rf /tmp/docuflow-models \
    && mkdir -p /var/lib/docuflow \
    && chown -R docuflow:docuflow /var/lib/docuflow /home/docuflow

USER docuflow:docuflow
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).read()" || exit 1
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*"]

FROM nginx:1.27-alpine AS frontend
COPY --from=frontend-build /workspace/frontend/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1
