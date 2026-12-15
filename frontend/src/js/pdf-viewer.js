
import * as pdfjsLib from "pdfjs-dist";
import PdfWorker from "pdfjs-dist/build/pdf.worker.mjs?worker";

export function createPdfViewer({
  canvas,
  container,
  pageLabel,
  prevButton,
  nextButton,
  zoomInButton,
  zoomOutButton,
  onStatus = () => {},
  onPageChange = () => {},
  onZoomChange = () => {},
}) {
  let pdfDocument = null;
  let loadingTask = null;
  let renderTask = null;
  let pdfWorkerPort = null;
  let pdfWorker = null;

  let currentPage = 1;
  let zoomLevel = 1;
  let renderToken = 0;

  // null means all PDF pages; an array restricts navigation to that sequence.
  let navigationPages = null;
  let sourceHighlight = null;
  let lastViewport = null;
  let lastPageHeight = 0;
  let lastOutputScale = 1;
  const highlightCanvas = document.createElement("canvas");
  highlightCanvas.className = "pdf-source-highlight-overlay";
  highlightCanvas.setAttribute("aria-hidden", "true");
  highlightCanvas.hidden = true;
  container.append(highlightCanvas);

  function drawSourceHighlight() {
    const context = highlightCanvas.getContext("2d");
    if (!context) return;
    highlightCanvas.width = canvas.width;
    highlightCanvas.height = canvas.height;
    highlightCanvas.style.width = canvas.style.width || "0px";
    highlightCanvas.style.height = canvas.style.height || "0px";
    highlightCanvas.style.left = `${canvas.offsetLeft}px`;
    highlightCanvas.style.top = `${canvas.offsetTop}px`;
    context.clearRect(0, 0, highlightCanvas.width, highlightCanvas.height);
    if (!sourceHighlight || sourceHighlight.pageNumber !== currentPage || !lastViewport) {
      highlightCanvas.hidden = true;
      return;
    }
    const [x0, y0, x1, y1] = sourceHighlight.bbox;
    const pdfRect = [x0, lastPageHeight - y1, x1, lastPageHeight - y0];
    const viewportRect = lastViewport.convertToViewportRectangle(pdfRect);
    const left = Math.min(viewportRect[0], viewportRect[2]);
    const top = Math.min(viewportRect[1], viewportRect[3]);
    const width = Math.max(1, Math.abs(viewportRect[2] - viewportRect[0]));
    const height = Math.max(1, Math.abs(viewportRect[3] - viewportRect[1]));
    context.setTransform(lastOutputScale, 0, 0, lastOutputScale, 0, 0);
    context.fillStyle = "rgba(255, 205, 48, 0.24)";
    context.strokeStyle = "rgba(214, 139, 0, 0.95)";
    context.lineWidth = 2;
    context.fillRect(left, top, width, height);
    context.strokeRect(left, top, width, height);
    highlightCanvas.hidden = false;
  }

  function getAvailablePages() {
    if (!pdfDocument) return [];

    if (navigationPages === null) {
      return Array.from(
        { length: pdfDocument.numPages },
        (_, index) => index + 1,
      );
    }

    return navigationPages.filter(
      (page) => Number.isInteger(page) &&
        page >= 1 &&
        page <= pdfDocument.numPages,
    );
  }

  function getNavigationIndex() {
    return getAvailablePages().indexOf(currentPage);
  }

  function notifyPageChange() {
    if (!pdfDocument) return;

    const availablePages = getAvailablePages();
    const navigationIndex = getNavigationIndex();

    if (pageLabel) {
      pageLabel.textContent =
        `Page ${currentPage} of ${pdfDocument.numPages}`;
    }

    prevButton.disabled =
      navigationIndex <= 0 || availablePages.length === 0;

    nextButton.disabled =
      navigationIndex < 0 ||
      navigationIndex >= availablePages.length - 1;

    onPageChange({
      page: currentPage,
      totalPages: pdfDocument.numPages,
      navigationIndex,
      navigationCount: availablePages.length,
      sequencePage: navigationIndex >= 0 ? navigationIndex + 1 : null,
    });
  }

  function notifyZoomChange() {
    onZoomChange(Math.round(zoomLevel * 100));
  }

  async function renderPage() {
    if (!pdfDocument) return;

    const token = ++renderToken;

    if (renderTask) {
      try {
        renderTask.cancel();
      } catch {
        // The previous render may have finished already.
      }
      renderTask = null;
    }

    try {
      const page = await pdfDocument.getPage(currentPage);

      if (token !== renderToken) return;

      const baseViewport = page.getViewport({ scale: 1 });

      const availableWidth = Math.max(
        container.clientWidth - 28,
        280,
      );

      const fitScale = Math.min(
        1.6,
        availableWidth / baseViewport.width,
      );

      const scale = Math.max(
        0.35,
        Math.min(3, fitScale * zoomLevel),
      );

      const viewport = page.getViewport({ scale });
      lastViewport = viewport;
      lastPageHeight = baseViewport.height;
      const outputScale = Math.min(
        window.devicePixelRatio || 1,
        2,
      );

      lastOutputScale = outputScale;
      const context = canvas.getContext("2d", { alpha: false });

      if (!context) {
        throw new Error(
          "Browser tidak dapat membuat canvas PDF.",
        );
      }

      canvas.width = Math.floor(viewport.width * outputScale);
      canvas.height = Math.floor(viewport.height * outputScale);

      canvas.style.width = `${Math.floor(viewport.width)}px`;
      canvas.style.height = `${Math.floor(viewport.height)}px`;

      const task = page.render({
        canvasContext: context,
        viewport,
        transform: outputScale === 1
          ? null
          : [outputScale, 0, 0, outputScale, 0, 0],
        background: "#ffffff",
      });

      renderTask = task;
      await task.promise;

      if (token !== renderToken) return;
      drawSourceHighlight();

      notifyPageChange();
      notifyZoomChange();

      onStatus(
        `Pratinjau siap · halaman ${currentPage} dari ${pdfDocument.numPages}`,
      );
    } catch (error) {
      if (
        error?.name !== "RenderingCancelledException" &&
        token === renderToken
      ) {
        onStatus(
          `Gagal menampilkan halaman: ${
            error?.message ?? "kesalahan tidak diketahui"
          }`,
        );
      }
    }
  }

  async function releaseDocument() {
    if (renderTask) {
      try {
        renderTask.cancel();
      } catch {
        // No active render task.
      }
      renderTask = null;
    }

    if (pdfDocument) {
      try {
        await pdfDocument.destroy();
      } catch {
        // The document may already be closed.
      }
    } else if (loadingTask) {
      try {
        await loadingTask.destroy();
      } catch {
        // The loading task may already be closed.
      }
    }

    pdfDocument = null;
    loadingTask = null;
    pdfWorkerPort?.terminate();
    pdfWorkerPort = null;
    pdfWorker = null;
  }

  async function loadFile(file) {
    // A Word file or image converted to PDF keeps its own name ("invoice.docx")
    // and is recognised by its type (v2.20).
    const isPdf = file && (file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf"));
    if (!isPdf) {
      throw new Error("Pilih file dengan format PDF.");
    }

    onStatus(`Membuka ${file.name}...`);

    renderToken++;
    await releaseDocument();

    const bytes = new Uint8Array(await file.arrayBuffer());

    pdfWorkerPort = new PdfWorker();
    pdfWorker = new pdfjsLib.PDFWorker({ port: pdfWorkerPort });
    // isEvalSupported: false keeps PDF.js off eval/new Function, so the page
    // works under the Content-Security-Policy in nginx.conf (script-src 'self').
    loadingTask = pdfjsLib.getDocument({ data: bytes, worker: pdfWorker, isEvalSupported: false });
    pdfDocument = await loadingTask.promise;

    const availablePages = getAvailablePages();

    currentPage = availablePages[0] ?? 1;
    zoomLevel = 1;

    canvas.hidden = false;
    zoomInButton.disabled = false;
    zoomOutButton.disabled = false;

    await renderPage();

    return pdfDocument.numPages;
  }

  async function goToPage(pageNumber) {
    if (!pdfDocument) return;

    const page = Number(pageNumber);

    if (
      !Number.isInteger(page) ||
      page < 1 ||
      page > pdfDocument.numPages
    ) {
      return;
    }

    const availablePages = getAvailablePages();

    if (!availablePages.includes(page)) {
      onStatus("Halaman tersebut tidak termasuk kelompok halaman ini.");
      return;
    }

    if (currentPage === page) return;

    currentPage = page;
    await renderPage();
  }

  async function goPrevious() {
    const pages = getAvailablePages();
    const index = pages.indexOf(currentPage);

    if (index > 0) {
      await goToPage(pages[index - 1]);
    }
  }

  async function goNext() {
    const pages = getAvailablePages();
    const index = pages.indexOf(currentPage);

    if (index >= 0 && index < pages.length - 1) {
      await goToPage(pages[index + 1]);
    }
  }

  async function setNavigationPages(pages) {
    navigationPages = pages === null
      ? null
      : [...new Set(
          pages
            .map(Number)
            .filter((page) => Number.isInteger(page) && page >= 1),
        )];

    if (!pdfDocument) return;

    const availablePages = getAvailablePages();

    if (availablePages.length === 0) {
      onPageChange({
        page: null,
        totalPages: pdfDocument.numPages,
        navigationIndex: -1,
        navigationCount: 0,
        sequencePage: null,
      });

      prevButton.disabled = true;
      nextButton.disabled = true;
      return;
    }

    if (!availablePages.includes(currentPage)) {
      currentPage = availablePages[0];
      await renderPage();
    } else {
      notifyPageChange();
    }
  }

  async function setZoom(value) {
    if (!pdfDocument) return;

    zoomLevel = Math.max(0.5, Math.min(2.5, value));
    await renderPage();
  }

  async function zoomAtPoint(value, clientX, clientY) {
    if (!pdfDocument || !canvas.width || !canvas.height) return;

    const before = canvas.getBoundingClientRect();
    const anchorX = Math.max(0, Math.min(1, (clientX - before.left) / before.width));
    const anchorY = Math.max(0, Math.min(1, (clientY - before.top) / before.height));
    await setZoom(value);

    const after = canvas.getBoundingClientRect();
    container.scrollLeft += after.left + anchorX * after.width - clientX;
    container.scrollTop += after.top + anchorY * after.height - clientY;
  }

  async function clear() {
    renderToken++;
    await releaseDocument();

    const context = canvas.getContext("2d");
    context?.clearRect(0, 0, canvas.width, canvas.height);

    canvas.width = 0;
    canvas.height = 0;
    canvas.style.width = "0px";
    canvas.style.height = "0px";
    canvas.hidden = true;

    currentPage = 1;
    zoomLevel = 1;
    sourceHighlight = null;
    lastViewport = null;
    highlightCanvas.width = 0;
    highlightCanvas.height = 0;
    highlightCanvas.hidden = true;

    if (pageLabel) {
      pageLabel.textContent = "Page 1 of 1";
    }

    prevButton.disabled = true;
    nextButton.disabled = true;
    zoomInButton.disabled = true;
    zoomOutButton.disabled = true;

    notifyZoomChange();
  }

  prevButton.addEventListener("click", () => {
    void goPrevious();
  });

  nextButton.addEventListener("click", () => {
    void goNext();
  });

  zoomInButton.addEventListener("click", () => {
    void setZoom(zoomLevel * 1.2);
  });

  zoomOutButton.addEventListener("click", () => {
    void setZoom(zoomLevel / 1.2);
  });

  // Chromium-based browsers report supported touchpad pinch gestures as
  // Ctrl+wheel. Ordinary two-finger scrolling remains native on this
  // overflow container, including horizontal scrolling.
  container.addEventListener("wheel", (event) => {
    if (!event.ctrlKey || event.deltaY === 0 || !pdfDocument) return;

    const nextZoom = zoomLevel * Math.exp(-event.deltaY * 0.002);
    const boundedZoom = Math.max(0.5, Math.min(2.5, nextZoom));
    if (boundedZoom === zoomLevel) return;

    event.preventDefault();
    void zoomAtPoint(boundedZoom, event.clientX, event.clientY);
  }, { passive: false });

  async function highlightSource({ pageNumber, bbox } = {}) {
    const page = Number(pageNumber);
    if (!Array.isArray(bbox) || bbox.length !== 4) return false;
    const values = bbox.map(Number);
    if (!values.every(Number.isFinite) || values[2] <= values[0] || values[3] <= values[1]) return false;
    sourceHighlight = { pageNumber: page, bbox: values };
    await goToPage(page);
    if (currentPage !== page) return false;
    drawSourceHighlight();
    const rect = highlightCanvas.getBoundingClientRect();
    const centerX = rect.left + rect.width / 2;
    const centerY = rect.top + rect.height / 2;
    const containerRect = container.getBoundingClientRect();
    container.scrollLeft += centerX - (containerRect.left + containerRect.width / 2);
    container.scrollTop += centerY - (containerRect.top + containerRect.height / 2);
    return !highlightCanvas.hidden;
  }

  // v2.33: re-fit the page when the preview panel changes size (opened as a
  // popup beside an enlarged table, and back).
  if (typeof ResizeObserver !== "undefined") {
    let lastWidth = container.clientWidth;
    let resizeTimer = null;
    new ResizeObserver(() => {
      const width = container.clientWidth;
      if (!pdfDocument || Math.abs(width - lastWidth) < 8) return;
      lastWidth = width;
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => { void renderPage(); }, 120);
    }).observe(container);
  }

  return {
    loadFile,
    goToPage,
    highlightSource,
    goPrevious,
    goNext,
    clear,
    setZoom,
    setNavigationPages,
    getPageCount: () => pdfDocument?.numPages ?? 0,
    getCurrentPage: () => currentPage,
    getNavigationPages: () => getAvailablePages(),
    getZoom: () => Math.round(zoomLevel * 100),
  };
}
