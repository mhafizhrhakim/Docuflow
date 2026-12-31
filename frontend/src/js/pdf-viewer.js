
import * as pdfjsLib from "pdfjs-dist";
import PdfWorker from "pdfjs-dist/build/pdf.worker.mjs?worker";
import { createLineReader } from "./printed-lines.js";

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
  let lastPageWidth = 0;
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

  // v2.38 "Pilih area tabel": a layer over the page that holds the box and the
  // column guides. Positions are kept in page coordinates (points, top-left
  // origin, like the backend) and drawn as percentages of the page, so they
  // follow zoom without being recomputed.
  const areaLayer = document.createElement("div");
  areaLayer.className = "pdf-area-layer";
  areaLayer.hidden = true;
  container.append(areaLayer);
  let area = null;
  // v2.40 Snip: boxes of values already taken, drawn under the area layer.
  const markLayer = document.createElement("div");
  markLayer.className = "pdf-mark-layer";
  markLayer.hidden = true;
  container.append(markLayer);
  let marks = [];
  // v2.43 "Atur garis": a layer that another module draws on.
  const overlays = new Set();

  function placeHighlightOverlay() {
    highlightCanvas.style.width = canvas.style.width || "0px";
    highlightCanvas.style.height = canvas.style.height || "0px";
    highlightCanvas.style.left = `${canvas.offsetLeft}px`;
    highlightCanvas.style.top = `${canvas.offsetTop}px`;
    areaLayer.style.width = canvas.style.width || "0px";
    areaLayer.style.height = canvas.style.height || "0px";
    areaLayer.style.left = `${canvas.offsetLeft}px`;
    areaLayer.style.top = `${canvas.offsetTop}px`;
    markLayer.style.width = areaLayer.style.width;
    markLayer.style.height = areaLayer.style.height;
    markLayer.style.left = areaLayer.style.left;
    markLayer.style.top = areaLayer.style.top;
    overlays.forEach(({ element }) => {
      ["width", "height", "left", "top"].forEach((side) => { element.style[side] = areaLayer.style[side]; });
    });
  }

  function drawOverlays() {
    overlays.forEach((overlay) => {
      overlay.element.hidden = !lastViewport || canvas.hidden || overlay.pageNumber !== currentPage;
      if (!overlay.element.hidden) overlay.draw();
    });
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
      lastPageWidth = baseViewport.width;
      lastOutputScale = outputScale;
      if (resetScroll) container.scrollTop = 0;

      drawSourceHighlight();
      drawArea();
      drawMarks();
      placeHighlightOverlay();
      drawOverlays();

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
    stopAreaSelection();
    setMarks([]);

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

  // ---- v2.38 area selection -------------------------------------------------

  const AREA_HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];
  const MIN_AREA_PX = 8;

  /** Page point (points, top-left origin) to a 0..1 position on the page. */
  function pageToFraction(x, y) {
    if (!lastViewport) return [0, 0];
    const [vx, vy] = lastViewport.convertToViewportPoint(x, lastPageHeight - y);
    return [vx / lastViewport.width, vy / lastViewport.height];
  }

  /** 0..1 position on the page to a page point (points, top-left origin). */
  function fractionToPage(fx, fy) {
    if (!lastViewport) return [0, 0];
    const [px, py] = lastViewport.convertToPdfPoint(fx * lastViewport.width, fy * lastViewport.height);
    return [px, lastPageHeight - py];
  }

  function eventToPage(event, layer = areaLayer) {
    const box = layer.getBoundingClientRect();
    const fx = Math.max(0, Math.min(1, (event.clientX - box.left) / Math.max(1, box.width)));
    const fy = Math.max(0, Math.min(1, (event.clientY - box.top) / Math.max(1, box.height)));
    return fractionToPage(fx, fy);
  }

  function pointsPerPixel() {
    const box = areaLayer.getBoundingClientRect();
    return box.width > 0 && lastPageWidth > 0 ? lastPageWidth / box.width : 1;
  }

  function normalizedBox(x0, y0, x1, y1) {
    return [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
  }

  function areaSnapshot() {
    if (!area) return null;
    return {
      pageNumber: area.pageNumber,
      bbox: area.bbox ? [...area.bbox] : null,
      columns: [...area.columns],
    };
  }

  function notifyArea(reason) {
    if (!area) return;
    area.onChange?.({ ...areaSnapshot(), reason });
  }

  function makeAreaElement(className, data = {}) {
    const element = document.createElement("div");
    element.className = className;
    Object.entries(data).forEach(([key, value]) => { element.dataset[key] = String(value); });
    return element;
  }

  function drawArea() {
    areaLayer.replaceChildren();
    if (area?.anyPage && !area.bbox) area.pageNumber = currentPage;
    const visible = Boolean(area && lastViewport && area.pageNumber === currentPage && !canvas.hidden);
    areaLayer.hidden = !visible;
    container.classList.toggle("is-area-mode", Boolean(area) || overlays.size > 0);
    if (!visible) return;
    placeHighlightOverlay();
    if (!area.bbox) {
      const hint = makeAreaElement("pdf-area-hint");
      hint.textContent = area.hint || "Tarik kotak di sekeliling tabel";
      areaLayer.append(hint);
      return;
    }
    const [x0, y0, x1, y1] = area.bbox;
    const [fa, fb] = pageToFraction(x0, y0);
    const [fc, fd] = pageToFraction(x1, y1);
    const left = Math.min(fa, fc);
    const top = Math.min(fb, fd);
    const width = Math.abs(fc - fa);
    const height = Math.abs(fd - fb);
    const box = makeAreaElement("pdf-area-box", { areaPart: "box" });
    Object.assign(box.style, {
      left: `${left * 100}%`,
      top: `${top * 100}%`,
      width: `${width * 100}%`,
      height: `${height * 100}%`,
    });
    box.title = area.guides
      ? "Geser untuk memindahkan kotak. Klik dua kali untuk menambah garis kolom."
      : "Geser untuk memindahkan kotak.";
    AREA_HANDLES.forEach((handle) => {
      const knob = makeAreaElement(`pdf-area-handle is-${handle}`, { areaPart: "handle", handle });
      knob.title = "Tarik untuk mengubah ukuran kotak";
      box.append(knob);
    });
    areaLayer.append(box);
    const middle = (y0 + y1) / 2;
    area.columns.forEach((x, index) => {
      const [fx] = pageToFraction(x, middle);
      const guide = makeAreaElement(`pdf-area-guide${area.columnsTouched ? "" : " is-suggested"}`, { areaPart: "guide", guide: index });
      Object.assign(guide.style, { left: `${fx * 100}%`, top: `${top * 100}%`, height: `${height * 100}%` });
      guide.title = "Geser untuk mengatur batas kolom. Tarik keluar kotak untuk menghapus garis.";
      const knob = makeAreaElement("pdf-area-guide-knob", { areaPart: "guide", guide: index });
      guide.append(knob);
      areaLayer.append(guide);
    });
  }

  function onAreaPointerDown(event) {
    if (!area || event.button > 0 || !lastViewport) return;
    event.preventDefault();
    event.stopPropagation();
    const point = eventToPage(event);
    const part = event.target?.dataset?.areaPart;
    let drag;
    if (part === "handle" && area.bbox) {
      drag = { kind: "resize", handle: event.target.dataset.handle, start: point, bbox: [...area.bbox] };
    } else if (part === "guide" && area.bbox) {
      drag = { kind: "guide", index: Number(event.target.dataset.guide), start: point };
    } else if (part === "box" && area.bbox) {
      drag = { kind: "move", start: point, bbox: [...area.bbox], columns: [...area.columns] };
    } else {
      drag = { kind: "draw", start: point, previous: area.bbox ? [...area.bbox] : null, previousColumns: [...area.columns] };
    }
    drag.id = event.pointerId;
    drag.clientX = event.clientX;
    drag.clientY = event.clientY;
    area.drag = drag;
    areaLayer.setPointerCapture?.(event.pointerId);
  }

  function onAreaPointerMove(event) {
    const drag = area?.drag;
    if (!drag || event.pointerId !== drag.id) return;
    event.preventDefault();
    const [x, y] = eventToPage(event);
    const [sx, sy] = drag.start;
    if (drag.kind === "draw") {
      area.bbox = normalizedBox(sx, sy, x, y);
      area.columns = [];
      area.columnsTouched = false;
    } else if (drag.kind === "move") {
      const [bx0, by0, bx1, by1] = drag.bbox;
      const dx = Math.max(-bx0, Math.min(lastPageWidth - bx1, x - sx));
      const dy = Math.max(-by0, Math.min(lastPageHeight - by1, y - sy));
      area.bbox = [bx0 + dx, by0 + dy, bx1 + dx, by1 + dy];
      area.columns = drag.columns.map((value) => value + dx);
    } else if (drag.kind === "resize") {
      let [bx0, by0, bx1, by1] = drag.bbox;
      if (drag.handle.includes("w")) bx0 = x;
      if (drag.handle.includes("e")) bx1 = x;
      if (drag.handle.includes("n")) by0 = y;
      if (drag.handle.includes("s")) by1 = y;
      area.bbox = normalizedBox(bx0, by0, bx1, by1);
    } else if (drag.kind === "guide") {
      area.columns[drag.index] = x;
      area.columnsTouched = true;
      drag.outside = area.bbox && (x < area.bbox[0] - 2 || x > area.bbox[2] + 2
        || y < area.bbox[1] - 18 * pointsPerPixel() || y > area.bbox[3] + 18 * pointsPerPixel());
    }
    drawArea();
    if (drag.kind === "guide") {
      areaLayer.querySelectorAll(".pdf-area-guide")[drag.index]?.classList.toggle("is-removing", Boolean(drag.outside));
    }
  }

  function onAreaPointerUp(event) {
    const drag = area?.drag;
    if (!drag || event.pointerId !== drag.id) return;
    area.drag = null;
    const moved = Math.hypot(event.clientX - drag.clientX, event.clientY - drag.clientY);
    if (drag.kind === "draw") {
      const box = areaLayer.getBoundingClientRect();
      const [fa, fb] = area.bbox ? pageToFraction(area.bbox[0], area.bbox[1]) : [0, 0];
      const [fc, fd] = area.bbox ? pageToFraction(area.bbox[2], area.bbox[3]) : [0, 0];
      const tooSmall = !area.bbox || Math.abs(fc - fa) * box.width < MIN_AREA_PX || Math.abs(fd - fb) * box.height < MIN_AREA_PX;
      if (tooSmall) {
        area.bbox = drag.previous;
        area.columns = drag.previousColumns;
        drawArea();
        return;
      }
    }
    if (moved < 2 && drag.kind !== "draw") return;
    if (area.bbox) {
      const [bx0, , bx1] = area.bbox;
      area.columns = area.columns
        .map((value, index) => (drag.kind === "guide" && index === drag.index && drag.outside ? null : value))
        .filter((value) => value !== null && value > bx0 + 1 && value < bx1 - 1)
        .sort((a, b) => a - b);
    }
    drawArea();
    notifyArea(drag.kind === "guide" ? "columns" : "box");
  }

  function onAreaDoubleClick(event) {
    if (!area?.bbox || !area.guides || event.target?.dataset?.areaPart === "handle") return;
    event.preventDefault();
    event.stopPropagation();
    const [x, y] = eventToPage(event);
    const [bx0, by0, bx1, by1] = area.bbox;
    if (x <= bx0 + 1 || x >= bx1 - 1 || y < by0 || y > by1) return;
    if (area.columns.some((value) => Math.abs(value - x) < 3)) return;
    area.columns = [...area.columns, x].sort((a, b) => a - b);
    area.columnsTouched = true;
    drawArea();
    notifyArea("columns");
  }

  areaLayer.addEventListener("pointerdown", onAreaPointerDown);
  areaLayer.addEventListener("pointermove", onAreaPointerMove);
  areaLayer.addEventListener("pointerup", onAreaPointerUp);
  areaLayer.addEventListener("pointercancel", onAreaPointerUp);
  areaLayer.addEventListener("dblclick", onAreaDoubleClick);

  /** Start "Pilih area tabel" on the page shown now. */
  function startAreaSelection({ onChange = null, guides = true, hint = "", anyPage = false } = {}) {
    if (!pdfDocument) return false;
    area = { pageNumber: currentPage, bbox: null, columns: [], columnsTouched: false, onChange, drag: null, guides, hint, anyPage };
    drawArea();
    return true;
  }

  /** Remove the drawn box but stay in the mode, ready for the next one (v2.40 Snip). */
  function clearAreaBox() {
    if (!area) return;
    area.bbox = null;
    area.columns = [];
    area.columnsTouched = false;
    area.pageNumber = currentPage;
    drawArea();
  }

  /**
   * v2.40 Snip: boxes of values already taken. Each mark is
   * { pageNumber, bbox, label, tone: "saved" | "focus" }.
   */
  function setMarks(next = []) {
    marks = (Array.isArray(next) ? next : []).filter((mark) => Array.isArray(mark?.bbox) && mark.bbox.length >= 4);
    drawMarks();
  }

  function drawMarks() {
    markLayer.replaceChildren();
    const visible = marks.filter((mark) => Number(mark.pageNumber) === currentPage);
    markLayer.hidden = !visible.length || !lastViewport || canvas.hidden;
    if (markLayer.hidden) return;
    placeHighlightOverlay();
    visible.forEach((mark) => {
      const [x0, y0, x1, y1] = mark.bbox.map(Number);
      const [fa, fb] = pageToFraction(x0, y0);
      const [fc, fd] = pageToFraction(x1, y1);
      const element = document.createElement("div");
      element.className = `pdf-mark is-${mark.tone === "focus" ? "focus" : "saved"}`;
      // v2.41: Hitung labels each have their own colour.
      if (/^#[0-9a-f]{6}$/i.test(String(mark.color ?? ""))) {
        element.classList.add("has-color");
        element.style.setProperty("--mark-color", mark.color);
        element.style.setProperty("--mark-fill", `${mark.color}1f`);
      }
      Object.assign(element.style, {
        left: `${Math.min(fa, fc) * 100}%`,
        top: `${Math.min(fb, fd) * 100}%`,
        width: `${Math.abs(fc - fa) * 100}%`,
        height: `${Math.abs(fd - fb) * 100}%`,
      });
      if (mark.label && String(mark.label).trim()) {
        const tag = document.createElement("span");
        tag.className = "pdf-mark-tag";
        tag.textContent = mark.label;
        element.append(tag);
      }
      markLayer.append(element);
    });
    placeMarkTags();
  }

  /**
   * Labels go above their box unless that covers another box or label (two
   * values on neighbouring lines); then right, below or left of it.
   */
  function placeMarkTags() {
    const elements = [...markLayer.querySelectorAll(".pdf-mark")];
    const boxes = elements.map((element) => element.getBoundingClientRect());
    const layer = markLayer.getBoundingClientRect();
    const placed = [];
    const overlaps = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
    // The selected box is placed first, so its label gets the best spot.
    const order = elements.map((element, index) => index)
      .sort((a, b) => Number(elements[b].classList.contains("is-focus")) - Number(elements[a].classList.contains("is-focus")));
    order.forEach((index) => {
      const tag = elements[index].querySelector(".pdf-mark-tag");
      if (!tag) return;
      const box = boxes[index];
      const width = tag.offsetWidth;
      const height = tag.offsetHeight;
      const spots = [
        ["above", box.left, box.top - height - 1],
        ["right", box.right + 3, box.top],
        ["below", box.left, box.bottom + 1],
        ["left", box.left - width - 3, box.top],
      ].map(([side, left, top]) => ({ side, rect: { left, top, right: left + width, bottom: top + height } }));
      const free = spots.find(({ rect }) => rect.top >= layer.top - 2 && rect.left >= layer.left - 2 && rect.right <= layer.right + 2
        && !boxes.some((other, otherIndex) => otherIndex !== index && overlaps(rect, other))
        && !placed.some((other) => overlaps(rect, other)));
      const chosen = free ?? spots[box.top - height < layer.top ? 2 : 0];
      elements[index].classList.add(`is-tag-${chosen.side}`);
      placed.push(chosen.rect);
    });
  }

  /** Show column guides the server suggested; they stay "suggested" until moved. */
  function setAreaColumns(columns = [], { touched = false } = {}) {
    if (!area?.bbox) return;
    const [bx0, , bx1] = area.bbox;
    area.columns = (Array.isArray(columns) ? columns : [])
      .map(Number)
      .filter((value) => Number.isFinite(value) && value > bx0 && value < bx1)
      .sort((a, b) => a - b);
    area.columnsTouched = Boolean(touched);
    drawArea();
  }

  /** Bring the box into view without changing the zoom. */
  function revealArea() {
    if (area?.bbox && area.pageNumber === currentPage) revealBox(area.bbox);
  }

  function revealBox(bbox) {
    if (!lastViewport) return;
    const [x0, y0, x1, y1] = bbox;
    const rect = lastViewport.convertToViewportRectangle([x0, lastPageHeight - y1, x1, lastPageHeight - y0]);
    const stretch = renderedZoom ? zoomLevel / renderedZoom : 1;
    const left = canvas.offsetLeft + Math.min(rect[0], rect[2]) * stretch;
    const right = canvas.offsetLeft + Math.max(rect[0], rect[2]) * stretch;
    const top = canvas.offsetTop + Math.min(rect[1], rect[3]) * stretch;
    const bottom = canvas.offsetTop + Math.max(rect[1], rect[3]) * stretch;
    const margin = 40;
    const wide = right - left > container.clientWidth - 2 * margin;
    container.scrollLeft = wide ? left - margin : (left + right) / 2 - container.clientWidth / 2;
    container.scrollTop = bottom - top > container.clientHeight - 2 * margin
      ? top - margin
      : (top + bottom) / 2 - container.clientHeight / 2;
  }

  /**
   * v2.39 "Ambil ulang": put a box and column lines on the page, as if the
   * user had drawn them (the lines count as set by the user).
   */
  function setAreaSelection({ bbox, columns = [] } = {}) {
    if (!area || !Array.isArray(bbox) || bbox.length < 4) return false;
    const values = bbox.slice(0, 4).map(Number);
    if (!values.every(Number.isFinite)) return false;
    const [x0, y0, x1, y1] = normalizedBox(...values);
    area.bbox = [Math.max(0, x0), Math.max(0, y0), Math.min(lastPageWidth || x1, x1), Math.min(lastPageHeight || y1, y1)];
    area.columns = (Array.isArray(columns) ? columns : [])
      .map(Number)
      .filter((value) => Number.isFinite(value) && value > area.bbox[0] + 1 && value < area.bbox[2] - 1)
      .sort((a, b) => a - b);
    area.columnsTouched = true;
    drawArea();
    revealArea();
    return true;
  }

  function stopAreaSelection() {
    area = null;
    areaLayer.replaceChildren();
    areaLayer.hidden = true;
    container.classList.toggle("is-area-mode", overlays.size > 0);
  }

  /**
   * v2.43: a layer over the page shown now, for a module that draws and
   * handles its own elements. ``draw`` runs again whenever the page was drawn;
   * positions are 0..1 on the page, so zooming needs nothing else.
   */
  function openOverlay(className, draw) {
    if (!pdfDocument) return null;
    const element = document.createElement("div");
    element.className = className;
    container.append(element);
    const overlay = { element, draw, pageNumber: currentPage };
    overlays.add(overlay);
    container.classList.add("is-area-mode");
    placeHighlightOverlay();
    return {
      element,
      toPage: (event) => eventToPage(event, element),
      toFraction: pageToFraction,
      pageSize: () => [lastPageWidth, lastPageHeight],
      pointsPerPixel: () => {
        const box = element.getBoundingClientRect();
        return box.width > 0 && lastPageWidth > 0 ? lastPageWidth / box.width : 1;
      },
      reveal: revealBox,
      close() {
        overlays.delete(overlay);
        element.remove();
        if (!area && !overlays.size) container.classList.remove("is-area-mode");
      },
    };
  }

  /**
   * v2.43: which straight lines are printed on a page, read from its picture,
   * so it works for scans as well. The result answers printed(kind, at, from,
   * to): is there a line near ``at`` ("v": x, "h": y) all the way between
   * ``from`` and ``to``? All in page points.
   */
  async function readPrintedLines(pageNumber = currentPage) {
    if (!pdfDocument) return null;
    const page = await pdfDocument.getPage(pageNumber);
    const base = page.getViewport({ scale: 1 });
    const scale = Math.min(2, 3000 / Math.max(base.width, base.height));
    const viewport = page.getViewport({ scale });
    const picture = document.createElement("canvas");
    picture.width = Math.ceil(viewport.width);
    picture.height = Math.ceil(viewport.height);
    const context = picture.getContext("2d", { willReadFrequently: true });
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, picture.width, picture.height);
    await page.render({ canvasContext: context, viewport }).promise;
    const { width, height, data } = context.getImageData(0, 0, picture.width, picture.height);
    const light = new Uint8Array(width * height);
    for (let index = 0; index < light.length; index += 1) {
      light[index] = (data[index * 4] * 77 + data[index * 4 + 1] * 150 + data[index * 4 + 2] * 29) >> 8;
    }
    picture.width = 0;
    picture.height = 0;
    return createLineReader({ width, height, light, scale });
  }

  /**
   * Words of the PDF text layer of a page, in page points with a top-left
   * origin (the same frame the backend uses), for digital pages.
   */
  async function getPageTextWords(pageNumber = currentPage) {
    if (!pdfDocument) return [];
    const page = await pdfDocument.getPage(pageNumber);
    const viewport = page.getViewport({ scale: 1 });
    const pageHeight = viewport.height;
    const content = await page.getTextContent();
    const words = [];
    for (const item of content.items ?? []) {
      const text = String(item?.str ?? "");
      if (!text.trim() || !Array.isArray(item.transform)) continue;
      const [a, b, c, d, e, f] = item.transform;
      // Only horizontal text has a meaningful column position.
      if (Math.abs(b) > Math.abs(a) * 0.2) continue;
      const fontHeight = Math.hypot(c, d) || Number(item.height) || 0;
      const width = Number(item.width) || 0;
      if (fontHeight <= 0 || width <= 0) continue;
      // A space is narrower than an average letter (about a quarter of the
      // font size); spreading the width evenly would make the gap inside
      // "USD 41.00" look like a column gap.
      const spaces = (text.match(/\s/g) ?? []).length;
      const spaceWidth = Math.min(fontHeight * 0.28, width / text.length);
      const charWidth = (width - spaces * spaceWidth) / Math.max(1, text.length - spaces);
      const top = pageHeight - (f + fontHeight * 0.85);
      const bottom = pageHeight - (f - fontHeight * 0.2);
      let cursor = e;
      let word = "";
      let wordStart = e;
      for (const char of text) {
        if (/\s/.test(char)) {
          if (word) words.push([word, wordStart, top, cursor, bottom]);
          word = "";
          cursor += spaceWidth;
        } else {
          if (!word) wordStart = cursor;
          word += char;
          cursor += charWidth;
        }
      }
      if (word) words.push([word, wordStart, top, cursor, bottom]);
    }
    return words;
  }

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
      if (!width) {
        lastWidth = 0; // v2.47: hidden behind the other tab; fitted when it is back
        return;
      }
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
    startAreaSelection,
    setAreaColumns,
    setAreaSelection,
    stopAreaSelection,
    clearAreaBox,
    setMarks,
    getAreaSelection: areaSnapshot,
    isAreaSelecting: () => Boolean(area),
    getPageTextWords,
    openOverlay,
    readPrintedLines,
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
