
import * as pdfjsLib from "pdfjs-dist";
import PdfWorker from "pdfjs-dist/build/pdf.worker.mjs?worker";

// v2.34 zoom range: 25%–800% of "fit width" (100%).
export const MIN_ZOOM = 0.25;
export const MAX_ZOOM = 8;
// PDF.js's own default limit (4096 x 4096). Past it the page is drawn at a
// lower pixel density and stretched by CSS, so deep zoom never exhausts the
// browser's canvas memory.
const MAX_CANVAS_PIXELS = 4096 * 4096;
const BUTTON_ZOOM_STEP = 1.25;
const RENDER_SETTLE_MS = 160;

const clampZoom = (value) => Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, value));

export function createPdfViewer({
  canvas,
  container,
  pageLabel,
  prevButton,
  nextButton,
  firstButton = null,
  lastButton = null,
  zoomInButton,
  zoomOutButton,
  fitButton = null,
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
  let renderTimer = null;

  // null means all PDF pages; an array restricts navigation to that sequence.
  let navigationPages = null;
  let sourceHighlight = null;
  let lastViewport = null;
  let lastPageHeight = 0;
  let lastOutputScale = 1;
  // Zoom and CSS size the canvas bitmap was last drawn at; a gesture stretches
  // that bitmap at once and the sharp re-render follows when it settles.
  let renderedZoom = 1;
  let renderedCssWidth = 0;
  let renderedCssHeight = 0;

  const highlightCanvas = document.createElement("canvas");
  highlightCanvas.className = "pdf-source-highlight-overlay";
  highlightCanvas.setAttribute("aria-hidden", "true");
  highlightCanvas.hidden = true;
  container.append(highlightCanvas);
  container.classList.add("pdf-pan-surface");

  function placeHighlightOverlay() {
    highlightCanvas.style.width = canvas.style.width || "0px";
    highlightCanvas.style.height = canvas.style.height || "0px";
    highlightCanvas.style.left = `${canvas.offsetLeft}px`;
    highlightCanvas.style.top = `${canvas.offsetTop}px`;
  }

  function drawSourceHighlight() {
    const context = highlightCanvas.getContext("2d");
    if (!context) return;
    highlightCanvas.width = canvas.width;
    highlightCanvas.height = canvas.height;
    placeHighlightOverlay();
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
    context.lineWidth = 2 / Math.max(0.5, lastOutputScale);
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

    if (firstButton) firstButton.disabled = prevButton.disabled;
    if (lastButton) lastButton.disabled = nextButton.disabled;

    onPageChange({
      page: currentPage,
      totalPages: pdfDocument.numPages,
      navigationIndex,
      navigationCount: availablePages.length,
      sequencePage: navigationIndex >= 0 ? navigationIndex + 1 : null,
    });
  }

  function syncZoomControls() {
    const ready = Boolean(pdfDocument);
    zoomInButton.disabled = !ready || zoomLevel >= MAX_ZOOM - 1e-6;
    zoomOutButton.disabled = !ready || zoomLevel <= MIN_ZOOM + 1e-6;
    if (fitButton) fitButton.disabled = !ready;
  }

  function notifyZoomChange() {
    onZoomChange(Math.round(zoomLevel * 100));
    syncZoomControls();
  }

  function fitScaleFor(baseViewport) {
    const availableWidth = Math.max(container.clientWidth - 28, 280);
    return Math.min(1.6, availableWidth / baseViewport.width);
  }

  async function renderPage({ resetScroll = false } = {}) {
    if (!pdfDocument) return;

    clearTimeout(renderTimer);
    renderTimer = null;
    const token = ++renderToken;

    if (renderTask) {
      try {
        renderTask.cancel();
      } catch {
        // The previous render may have finished already.
      }
      renderTask = null;
    }

    const offscreen = document.createElement("canvas");
    try {
      const page = await pdfDocument.getPage(currentPage);

      if (token !== renderToken) return;

      const baseViewport = page.getViewport({ scale: 1 });
      const zoomAtRender = zoomLevel;
      const scale = fitScaleFor(baseViewport) * zoomAtRender;
      const viewport = page.getViewport({ scale });
      const deviceScale = Math.min(window.devicePixelRatio || 1, 2);
      const outputScale = Math.min(
        deviceScale,
        Math.sqrt(MAX_CANVAS_PIXELS / Math.max(1, viewport.width * viewport.height)),
      );

      offscreen.width = Math.max(1, Math.floor(viewport.width * outputScale));
      offscreen.height = Math.max(1, Math.floor(viewport.height * outputScale));
      const offscreenContext = offscreen.getContext("2d", { alpha: false });
      if (!offscreenContext) {
        throw new Error("Browser tidak dapat membuat canvas PDF.");
      }

      const task = page.render({
        canvasContext: offscreenContext,
        viewport,
        transform: outputScale === 1
          ? null
          : [outputScale, 0, 0, outputScale, 0, 0],
        background: "#ffffff",
      });

      renderTask = task;
      await task.promise;

      if (token !== renderToken) return;

      // Swap the finished bitmap in at once: no blank frame while zooming.
      const context = canvas.getContext("2d", { alpha: false });
      if (!context) {
        throw new Error("Browser tidak dapat membuat canvas PDF.");
      }
      canvas.width = offscreen.width;
      canvas.height = offscreen.height;
      context.drawImage(offscreen, 0, 0);
      renderedCssWidth = Math.floor(viewport.width);
      renderedCssHeight = Math.floor(viewport.height);
      renderedZoom = zoomAtRender;
      canvas.style.width = `${renderedCssWidth}px`;
      canvas.style.height = `${renderedCssHeight}px`;
      lastViewport = viewport;
      lastPageHeight = baseViewport.height;
      lastOutputScale = outputScale;
      if (resetScroll) container.scrollTop = 0;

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
    } finally {
      offscreen.width = 0;
      offscreen.height = 0;
    }
  }

  function scheduleRender() {
    clearTimeout(renderTimer);
    renderTimer = setTimeout(() => {
      renderTimer = null;
      void renderPage();
    }, RENDER_SETTLE_MS);
  }

  /**
   * Zoom with the point under (clientX, clientY) held still. The current
   * bitmap is stretched immediately (smooth for pinch and Ctrl+scroll); the
   * sharp render replaces it once the gesture pauses.
   */
  function zoomTo(value, clientX, clientY) {
    if (!pdfDocument || !renderedCssWidth) return false;
    const next = clampZoom(value);
    if (Math.abs(next - zoomLevel) < 1e-4) return false;

    const box = container.getBoundingClientRect();
    const anchorX = Number.isFinite(clientX) ? clientX : box.left + container.clientWidth / 2;
    const anchorY = Number.isFinite(clientY) ? clientY : box.top + container.clientHeight / 2;
    const before = canvas.getBoundingClientRect();
    const fractionX = before.width ? (anchorX - before.left) / before.width : 0.5;
    const fractionY = before.height ? (anchorY - before.top) / before.height : 0.5;

    zoomLevel = next;
    const factor = zoomLevel / renderedZoom;
    canvas.style.width = `${Math.max(1, Math.round(renderedCssWidth * factor))}px`;
    canvas.style.height = `${Math.max(1, Math.round(renderedCssHeight * factor))}px`;
    placeHighlightOverlay();

    const after = canvas.getBoundingClientRect();
    container.scrollLeft += after.left + fractionX * after.width - anchorX;
    container.scrollTop += after.top + fractionY * after.height - anchorY;

    notifyZoomChange();
    scheduleRender();
    return true;
  }

  async function releaseDocument() {
    clearTimeout(renderTimer);
    renderTimer = null;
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
    syncZoomControls();

    await renderPage({ resetScroll: true });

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
    // A new page keeps the zoom and the horizontal position and starts at its
    // top, so a zoomed column stays in view while paging.
    await renderPage({ resetScroll: true });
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

  // v2.33: Home / End jump to the first / last page of this preview's group.
  async function goFirst() {
    const pages = getAvailablePages();
    if (pages.length) await goToPage(pages[0]);
  }

  async function goLast() {
    const pages = getAvailablePages();
    if (pages.length) await goToPage(pages[pages.length - 1]);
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
      if (firstButton) firstButton.disabled = true;
      if (lastButton) lastButton.disabled = true;
      return;
    }

    if (!availablePages.includes(currentPage)) {
      currentPage = availablePages[0];
      await renderPage({ resetScroll: true });
    } else {
      notifyPageChange();
    }
  }

  async function setZoom(value) {
    if (!pdfDocument) return;

    zoomLevel = clampZoom(value);
    await renderPage();
  }

  const zoomIn = () => zoomTo(zoomLevel * BUTTON_ZOOM_STEP);
  const zoomOut = () => zoomTo(zoomLevel / BUTTON_ZOOM_STEP);
  // "Pas" = page width fits the panel (100%).
  const fitWidth = () => {
    if (!pdfDocument) return;
    zoomLevel = 1;
    container.scrollLeft = 0;
    void renderPage();
  };

  async function zoomAtPoint(value, clientX, clientY) {
    zoomTo(value, clientX, clientY);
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
    renderedZoom = 1;
    renderedCssWidth = 0;
    renderedCssHeight = 0;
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
    if (firstButton) firstButton.disabled = true;
    if (lastButton) lastButton.disabled = true;

    notifyZoomChange();
  }

  prevButton.addEventListener("click", () => {
    void goPrevious();
  });

  nextButton.addEventListener("click", () => {
    void goNext();
  });

  firstButton?.addEventListener("click", () => {
    void goFirst();
  });

  lastButton?.addEventListener("click", () => {
    void goLast();
  });

  zoomInButton.addEventListener("click", () => {
    zoomIn();
  });

  zoomOutButton.addEventListener("click", () => {
    zoomOut();
  });

  fitButton?.addEventListener("click", () => {
    fitWidth();
  });

  // Touchpad pinch arrives as a wheel event with ctrlKey set (Chrome, Edge,
  // Firefox); a mouse wheel with Ctrl held is the same event. Both zoom at the
  // pointer. A plain wheel or two-finger swipe scrolls (pans) natively.
  container.addEventListener("wheel", (event) => {
    if (!event.ctrlKey || event.deltaY === 0 || !pdfDocument) return;
    event.preventDefault();
    const pixels = event.deltaMode === 1 ? event.deltaY * 16 : event.deltaMode === 2 ? event.deltaY * 400 : event.deltaY;
    const step = Math.max(-60, Math.min(60, pixels));
    zoomTo(zoomLevel * Math.exp(-step * 0.0035), event.clientX, event.clientY);
  }, { passive: false });

  // Safari reports trackpad pinch as gesture events.
  let gestureStartZoom = 1;
  container.addEventListener("gesturestart", (event) => {
    if (!pdfDocument) return;
    event.preventDefault();
    gestureStartZoom = zoomLevel;
  });
  container.addEventListener("gesturechange", (event) => {
    if (!pdfDocument) return;
    event.preventDefault();
    zoomTo(gestureStartZoom * (Number(event.scale) || 1), event.clientX, event.clientY);
  });

  // Drag to pan with the mouse or pen ("hand" tool); one finger on a touch
  // screen scrolls natively, two fingers pinch-zoom.
  let pan = null;
  const touches = new Map();
  let pinch = null;
  const canPan = () => container.scrollWidth > container.clientWidth + 1
    || container.scrollHeight > container.clientHeight + 1;

  container.addEventListener("pointerdown", (event) => {
    if (!pdfDocument) return;
    if (event.pointerType === "touch") {
      touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (touches.size === 2) {
        const [a, b] = [...touches.values()];
        pinch = {
          distance: Math.hypot(a.x - b.x, a.y - b.y) || 1,
          zoom: zoomLevel,
        };
      }
      return;
    }
    if (event.button !== 0 || !canPan()) return;
    // A press on the scrollbars scrolls; it is not a drag.
    const box = container.getBoundingClientRect();
    if (event.clientX - box.left >= container.clientWidth || event.clientY - box.top >= container.clientHeight) return;
    pan = {
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      left: container.scrollLeft,
      top: container.scrollTop,
    };
    container.setPointerCapture?.(event.pointerId);
    container.classList.add("is-panning");
    event.preventDefault();
  });

  container.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch") {
      if (!touches.has(event.pointerId)) return;
      touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pinch && touches.size === 2) {
        const [a, b] = [...touches.values()];
        const distance = Math.hypot(a.x - b.x, a.y - b.y) || 1;
        zoomTo(pinch.zoom * (distance / pinch.distance), (a.x + b.x) / 2, (a.y + b.y) / 2);
      }
      return;
    }
    if (!pan || event.pointerId !== pan.id) return;
    container.scrollLeft = pan.left - (event.clientX - pan.x);
    container.scrollTop = pan.top - (event.clientY - pan.y);
  });

  const endPointer = (event) => {
    if (event.pointerType === "touch") {
      touches.delete(event.pointerId);
      if (touches.size < 2) pinch = null;
      return;
    }
    if (!pan || event.pointerId !== pan.id) return;
    pan = null;
    container.classList.remove("is-panning");
  };
  container.addEventListener("pointerup", endPointer);
  container.addEventListener("pointercancel", endPointer);
  container.addEventListener("lostpointercapture", endPointer);

  /** Mark a source area and bring it into view; the zoom never changes. */
  async function highlightSource({ pageNumber, bbox } = {}) {
    const page = Number(pageNumber);
    if (!Array.isArray(bbox) || bbox.length !== 4) return false;
    const values = bbox.map(Number);
    if (!values.every(Number.isFinite) || values[2] <= values[0] || values[3] <= values[1]) return false;
    sourceHighlight = { pageNumber: page, bbox: values };
    await goToPage(page);
    if (currentPage !== page || !lastViewport) return false;
    drawSourceHighlight();
    if (highlightCanvas.hidden) return false;

    // Position of the area inside the (possibly CSS-stretched) canvas.
    const pdfRect = [values[0], lastPageHeight - values[3], values[2], lastPageHeight - values[1]];
    const rect = lastViewport.convertToViewportRectangle(pdfRect);
    const stretch = renderedZoom ? zoomLevel / renderedZoom : 1;
    const left = canvas.offsetLeft + Math.min(rect[0], rect[2]) * stretch;
    const right = canvas.offsetLeft + Math.max(rect[0], rect[2]) * stretch;
    const top = canvas.offsetTop + Math.min(rect[1], rect[3]) * stretch;
    const bottom = canvas.offsetTop + Math.max(rect[1], rect[3]) * stretch;
    const margin = 24;
    const viewLeft = container.scrollLeft;
    const viewTop = container.scrollTop;
    const fullyVisible = left >= viewLeft + margin && right <= viewLeft + container.clientWidth - margin
      && top >= viewTop + margin && bottom <= viewTop + container.clientHeight - margin;
    if (!fullyVisible) {
      const wide = right - left > container.clientWidth - 2 * margin;
      container.scrollLeft = wide ? left - margin : (left + right) / 2 - container.clientWidth / 2;
      container.scrollTop = (top + bottom) / 2 - container.clientHeight / 2;
    }
    return true;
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
    goFirst,
    goLast,
    clear,
    setZoom,
    zoomIn,
    zoomOut,
    fitWidth,
    zoomAtPoint,
    setNavigationPages,
    container,
    isReady: () => Boolean(pdfDocument) && !canvas.hidden,
    getPageCount: () => pdfDocument?.numPages ?? 0,
    getCurrentPage: () => currentPage,
    getNavigationPages: () => getAvailablePages(),
    getZoom: () => Math.round(zoomLevel * 100),
  };
}
