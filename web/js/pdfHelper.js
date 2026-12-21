import * as pdfjsLib from "/vendor/pdfjs/pdf.min.mjs?v=2";

pdfjsLib.GlobalWorkerOptions.workerSrc = "/vendor/pdfjs/pdf.worker.min.mjs?v=2";

const docCache = new Map();

export async function loadPdfDocument(url) {
  if (docCache.has(url)) {
    return docCache.get(url);
  }
  const loadingTask = pdfjsLib.getDocument({
    url,
    cMapUrl: "/vendor/pdfjs/cmaps/",
    cMapPacked: true,
    standardFontDataUrl: "/vendor/pdfjs/standard_fonts/",
    disableAutoFetch: true,
    disableStream: false,
  });
  const doc = await loadingTask.promise;
  docCache.set(url, doc);
  return doc;
}

export async function renderPdfPage({ doc, pageNum, scale, stageEl, cancelToken }) {
  const safePage = Math.max(1, Math.min(doc.numPages, pageNum));
  const page = await doc.getPage(safePage);
  if (cancelToken?.cancelled) return null;

  const viewport = page.getViewport({ scale });
  const dpr = Math.min(window.devicePixelRatio || 1, 2);

  stageEl.innerHTML = "";
  stageEl.style.width = `${viewport.width}px`;
  stageEl.style.height = `${viewport.height}px`;
  stageEl.style.setProperty("--scale-factor", String(viewport.scale));

  const canvas = document.createElement("canvas");
  canvas.width = Math.floor(viewport.width * dpr);
  canvas.height = Math.floor(viewport.height * dpr);
  canvas.style.width = `${viewport.width}px`;
  canvas.style.height = `${viewport.height}px`;

  const textLayerDiv = document.createElement("div");
  textLayerDiv.className = "textLayer";

  const highlightLayer = document.createElement("div");
  highlightLayer.className = "highlight-layer";

  stageEl.appendChild(canvas);
  stageEl.appendChild(textLayerDiv);
  stageEl.appendChild(highlightLayer);

  const ctx = canvas.getContext("2d", { alpha: false });
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  const transform = dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null;
  const renderTask = page.render({ canvasContext: ctx, viewport, transform });
  await renderTask.promise;
  if (cancelToken?.cancelled) return null;

  const textContent = await page.getTextContent();
  if (cancelToken?.cancelled) return null;

  const textLayer = new pdfjsLib.TextLayer({
    textContentSource: textContent,
    container: textLayerDiv,
    viewport,
  });
  await textLayer.render();

  return { viewport, highlightLayer, textLayerDiv };
}

export function getNormalizedSelectionInStage(stageEl) {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
  const text = sel.toString().replace(/\s+/g, " ").trim();
  if (!text) return null;

  const range = sel.getRangeAt(0);
  if (!stageEl.contains(range.commonAncestorContainer)) return null;

  const stageRect = stageEl.getBoundingClientRect();
  if (stageRect.width <= 0 || stageRect.height <= 0) return null;

  const clientRects = Array.from(range.getClientRects());
  const rects = [];
  for (const r of clientRects) {
    if (r.width < 2 || r.height < 2) continue;
    const x0 = Math.max(0, Math.min(1, (r.left - stageRect.left) / stageRect.width));
    const y0 = Math.max(0, Math.min(1, (r.top - stageRect.top) / stageRect.height));
    const x1 = Math.max(0, Math.min(1, (r.right - stageRect.left) / stageRect.width));
    const y1 = Math.max(0, Math.min(1, (r.bottom - stageRect.top) / stageRect.height));
    if (x1 > x0 && y1 > y0) {
      rects.push({ x0, y0, x1, y1 });
    }
  }

  const bbox = range.getBoundingClientRect();
  return { text, rects, clientRect: bbox };
}

export function renderHighlights(highlightLayer, sentenceRects = [], blockRects = [], scrollContainer = null) {
  if (!highlightLayer) return;
  highlightLayer.innerHTML = "";

  for (const r of blockRects) {
    const el = document.createElement("div");
    el.className = "hl-para";
    el.style.left = `${Math.max(0, r.x0 * 100 - 0.5)}%`;
    el.style.top = `${Math.max(0, r.y0 * 100 - 0.3)}%`;
    el.style.width = `${Math.min(100, (r.x1 - r.x0) * 100 + 1.0)}%`;
    el.style.height = `${Math.min(100, (r.y1 - r.y0) * 100 + 0.6)}%`;
    highlightLayer.appendChild(el);
  }

  let firstSentEl = null;
  for (const r of sentenceRects) {
    const el = document.createElement("div");
    el.className = "hl-sent";
    el.style.left = `${Math.max(0, r.x0 * 100 - 0.3)}%`;
    el.style.top = `${Math.max(0, r.y0 * 100 - 0.15)}%`;
    el.style.width = `${Math.min(100, (r.x1 - r.x0) * 100 + 0.6)}%`;
    el.style.height = `${Math.min(100, (r.y1 - r.y0) * 100 + 0.3)}%`;
    highlightLayer.appendChild(el);
    if (!firstSentEl) firstSentEl = el;
  }

  if (firstSentEl && scrollContainer) {
    const contRect = scrollContainer.getBoundingClientRect();
    const elRect = firstSentEl.getBoundingClientRect();
    const outOfView = elRect.top < contRect.top + 40 || elRect.bottom > contRect.bottom - 40;
    if (outOfView) {
      firstSentEl.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }
}
