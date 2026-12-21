import { api } from "/js/api.js";
import {
  getNormalizedSelectionInStage,
  loadPdfDocument,
  renderHighlights,
  renderPdfPage,
} from "/js/pdfHelper.js";

function escapeHtml(s) {
  return String(s || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

export const pdfParallelMode = {
  id: "pdf-parallel",
  label: "PDF Бік-о-бік",
  icon: "◫",

  mount(container, ctx) {
    this.container = container;
    this.ctx = ctx;
    this.syncScroll = true;
    this.blurUa = false;
    this.cancelToken = null;
    this.isSyncingScroll = false;
    this.enHighlightLayer = null;
    this.uaHighlightLayer = null;
    this.lastSelectionContext = null;

    container.innerHTML = `
      <div class="mode-subbar">
        <div class="subbar-group">
          <button id="pdf-toggle-sync" class="btn-subtle active">Синхронний скрол</button>
          <button id="pdf-toggle-blur" class="btn-subtle">Замилити UA (тренування)</button>
          <button id="pdf-clear-hl" class="btn-subtle">Очистити підсвітку</button>
        </div>
        <span class="subbar-hint">Виділи текст для підсвітки відповідника · ПКМ по виділеному — переклад і словник</span>
      </div>
      <div class="pdf-split">
        <section class="pdf-pane" id="pane-en">
          <div class="pane-header">
            <strong>EN — Оригінал</strong>
            <span id="en-page-meta"></span>
          </div>
          <div class="pane-scroll" id="scroll-en">
            <div class="pdf-stage" id="stage-en"></div>
          </div>
        </section>
        <section class="pdf-pane" id="pane-ua">
          <div class="pane-header">
            <strong>UA — Переклад</strong>
            <span id="ua-page-meta"></span>
          </div>
          <div class="pane-scroll" id="scroll-ua">
            <div class="pdf-stage" id="stage-ua"></div>
          </div>
        </section>
      </div>
      <div class="match-bar" id="pdf-match-bar">
        <div class="match-bar-cols">
          <div>
            <div class="match-col-label">Виділене / EN</div>
            <div id="match-en" class="muted">Виділи будь-який фрагмент тексту на сторінці…</div>
          </div>
          <div>
            <div class="match-col-label">Відповідник / UA</div>
            <div id="match-ua" class="muted">—</div>
          </div>
        </div>
      </div>
    `;

    this.scrollEn = container.querySelector("#scroll-en");
    this.scrollUa = container.querySelector("#scroll-ua");
    this.stageEn = container.querySelector("#stage-en");
    this.stageUa = container.querySelector("#stage-ua");
    this.paneUa = container.querySelector("#pane-ua");
    this.matchEnEl = container.querySelector("#match-en");
    this.matchUaEl = container.querySelector("#match-ua");

    const btnSync = container.querySelector("#pdf-toggle-sync");
    btnSync.addEventListener("click", () => {
      this.syncScroll = !this.syncScroll;
      btnSync.classList.toggle("active", this.syncScroll);
    });

    const btnBlur = container.querySelector("#pdf-toggle-blur");
    btnBlur.addEventListener("click", () => {
      this.blurUa = !this.blurUa;
      btnBlur.classList.toggle("active", this.blurUa);
      this.paneUa.classList.toggle("ua-blurred", this.blurUa);
    });

    container.querySelector("#pdf-clear-hl").addEventListener("click", () => {
      if (this.enHighlightLayer) this.enHighlightLayer.innerHTML = "";
      if (this.uaHighlightLayer) this.uaHighlightLayer.innerHTML = "";
    });

    const bindScrollSync = (src, dst) => {
      src.addEventListener("scroll", () => {
        if (!this.syncScroll || this.isSyncingScroll) return;
        const maxSrc = src.scrollHeight - src.clientHeight;
        const maxDst = dst.scrollHeight - dst.clientHeight;
        if (maxSrc <= 0 || maxDst <= 0) return;
        this.isSyncingScroll = true;
        dst.scrollTop = (src.scrollTop / maxSrc) * maxDst;
        requestAnimationFrame(() => {
          this.isSyncingScroll = false;
        });
      });
    };
    bindScrollSync(this.scrollEn, this.scrollUa);
    bindScrollSync(this.scrollUa, this.scrollEn);

    this.onEnMouseUp = (e) => {
      if (e.button === 0) this._handleSelection("en", this.stageEn);
    };
    this.onUaMouseUp = (e) => {
      if (e.button === 0) this._handleSelection("ua", this.stageUa);
    };
    this.onEnContextMenu = (e) => this._handleContextMenu(e, "en", this.stageEn);
    this.onUaContextMenu = (e) => this._handleContextMenu(e, "ua", this.stageUa);
    this.stageEn.addEventListener("mouseup", this.onEnMouseUp);
    this.stageUa.addEventListener("mouseup", this.onUaMouseUp);
    this.stageEn.addEventListener("contextmenu", this.onEnContextMenu);
    this.stageUa.addEventListener("contextmenu", this.onUaContextMenu);
  },

  async render(ctx) {
    this.ctx = ctx;
    if (this.cancelToken) this.cancelToken.cancelled = true;
    const token = { cancelled: false };
    this.cancelToken = token;

    const { book, page, scale } = ctx;
    if (!book) return;

    this.container.querySelector("#en-page-meta").textContent = `${book.en_filename} · стор. ${page}/${book.en_pages}`;

    try {
      const enDoc = await loadPdfDocument(api.pdfUrl(book.id, "en"));
      if (token.cancelled) return;
      const enRes = await renderPdfPage({
        doc: enDoc,
        pageNum: page,
        scale,
        stageEl: this.stageEn,
        cancelToken: token,
      });
      if (token.cancelled) return;
      this.enHighlightLayer = enRes?.highlightLayer || null;
    } catch (err) {
      this.stageEn.innerHTML = `<div class="empty-ua-pane">Помилка завантаження EN PDF: ${escapeHtml(err.message)}</div>`;
    }

    if (book.has_ua) {
      const uaPage =
        book.alignment_mode === "layout"
          ? Math.min(book.ua_pages, page)
          : Math.max(1, Math.min(book.ua_pages, Math.round(((page - 1) / Math.max(1, book.en_pages - 1)) * (book.ua_pages - 1)) + 1));

      this.container.querySelector("#ua-page-meta").textContent = `${book.ua_filename} · стор. ${uaPage}/${book.ua_pages}`;
      try {
        const uaDoc = await loadPdfDocument(api.pdfUrl(book.id, "ua"));
        if (token.cancelled) return;
        const uaRes = await renderPdfPage({
          doc: uaDoc,
          pageNum: uaPage,
          scale,
          stageEl: this.stageUa,
          cancelToken: token,
        });
        if (token.cancelled) return;
        this.uaHighlightLayer = uaRes?.highlightLayer || null;
      } catch (err) {
        this.stageUa.innerHTML = `<div class="empty-ua-pane">Помилка завантаження UA PDF: ${escapeHtml(err.message)}</div>`;
      }
    } else {
      this.container.querySelector("#ua-page-meta").textContent = "UA-файл відсутній — працює миттєвий переклад";
      this.uaHighlightLayer = null;
      this.stageUa.style.width = "100%";
      this.stageUa.style.height = "auto";
      this.stageUa.style.background = "transparent";
      this.stageUa.style.boxShadow = "none";
      this.stageUa.innerHTML = `
        <div class="empty-ua-pane">
          <h3>Для цієї книги немає UA PDF</h3>
          <p>Виділи будь-який текст ліворуч — тут і у спливаючому вікні з'явиться переклад, який можна зберегти в словник.</p>
          <p>Або натисни <strong>«Пари PDF»</strong> зверху, якщо перекладений файл лежить у папці під іншою назвою.</p>
          <div id="live-ua-card" class="inspector-card hidden" style="text-align:left;margin-top:16px">
            <h4>Переклад виділеного</h4>
            <div id="live-ua-text" class="inspector-text"></div>
          </div>
        </div>
      `;
    }
  },

  async _handleSelection(sourceLang, stageEl) {
    const selData = getNormalizedSelectionInStage(stageEl);
    if (!selData || selData.text.length < 1) return;

    const { book, page } = this.ctx;
    if (!book) return;

    this.lastSelectionContext = {
      word: selData.text,
      sourceLang,
      contextEn: sourceLang === "en" ? selData.text : "",
      contextUa: sourceLang === "ua" ? selData.text : "",
      bookId: book.id,
      bookTitle: book.title,
      page,
    };

    if (book.has_ua) {
      try {
        const located = await api.locate(book.id, {
          page,
          source_lang: sourceLang,
          text: selData.text,
          rects: selData.rects,
        });

        if (located.found) {
          if (sourceLang === "en") {
            renderHighlights(this.uaHighlightLayer, located.target_rects, located.target_block_rects, this.scrollUa);
            renderHighlights(this.enHighlightLayer, located.source_rects, [], null);
            this.matchEnEl.textContent = located.source_sentence || selData.text;
            this.matchUaEl.textContent = located.target_sentence || located.target_paragraph || "—";
          } else {
            renderHighlights(this.enHighlightLayer, located.target_rects, located.target_block_rects, this.scrollEn);
            renderHighlights(this.uaHighlightLayer, located.source_rects, [], null);
            this.matchEnEl.textContent = located.target_sentence || located.target_paragraph || "—";
            this.matchUaEl.textContent = located.source_sentence || selData.text;
          }

          this.lastSelectionContext = {
            word: selData.text,
            sourceLang,
            contextEn: sourceLang === "en" ? located.source_sentence : located.target_sentence,
            contextUa: sourceLang === "en" ? located.target_sentence : located.source_sentence,
            bookId: book.id,
            bookTitle: book.title,
            page,
          };
          return;
        }
      } catch (err) {
        console.error("Locate error:", err);
      }
    }

    // Fallback (no UA PDF or no block match): update bottom bar quietly without opening dictionary popover
    this.matchEnEl.textContent = selData.text;
    this.matchUaEl.textContent = "Натисни ПКМ по виділеному для перекладу і словника";
  },

  async _handleContextMenu(e, sourceLang, stageEl) {
    const selData = getNormalizedSelectionInStage(stageEl);
    const fallbackText = window.getSelection()?.toString()?.replace(/\s+/g, " ").trim() || "";
    const text = selData?.text || fallbackText;
    if (!text) return;

    e.preventDefault();
    const { book, page, popover } = this.ctx;
    if (!book) return;

    const cached =
      this.lastSelectionContext &&
      this.lastSelectionContext.word === text &&
      this.lastSelectionContext.sourceLang === sourceLang &&
      this.lastSelectionContext.page === page
        ? this.lastSelectionContext
        : null;

    const clickRect = {
      left: e.clientX,
      top: e.clientY,
      bottom: e.clientY + 6,
      width: 0,
    };

    popover.show({
      word: text,
      sourceLang,
      clientRect: clickRect,
      contextEn: cached?.contextEn || (sourceLang === "en" ? text : ""),
      contextUa: cached?.contextUa || (sourceLang === "ua" ? text : ""),
      bookId: book.id,
      bookTitle: book.title,
      page,
    });

    if (!book.has_ua) {
      try {
        const tr = await api.translate(text, sourceLang === "en" ? "en" : "uk", sourceLang === "en" ? "uk" : "en");
        const out = tr.translation || tr.error || "—";
        this.matchUaEl.textContent = out;
        const liveCard = this.stageUa.querySelector("#live-ua-card");
        const liveText = this.stageUa.querySelector("#live-ua-text");
        if (liveCard && liveText) {
          liveCard.classList.remove("hidden");
          liveText.textContent = out;
        }
      } catch {
        this.matchUaEl.textContent = "Переклад недоступний";
      }
    }
  },

  unmount() {
    if (this.cancelToken) this.cancelToken.cancelled = true;
    this.stageEn?.removeEventListener("mouseup", this.onEnMouseUp);
    this.stageUa?.removeEventListener("mouseup", this.onUaMouseUp);
    this.stageEn?.removeEventListener("contextmenu", this.onEnContextMenu);
    this.stageUa?.removeEventListener("contextmenu", this.onUaContextMenu);
  },
};
