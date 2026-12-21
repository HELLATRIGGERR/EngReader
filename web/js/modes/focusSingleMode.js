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

export const focusSingleMode = {
  id: "en-focus",
  label: "Фокус EN",
  icon: "◧",

  mount(container, ctx) {
    this.container = container;
    this.ctx = ctx;
    this.cancelToken = null;
    this.enHighlightLayer = null;
    this.lastPayload = null;

    container.innerHTML = `
      <div class="mode-subbar">
        <div class="subbar-group">
          <span class="subbar-hint">Режим чистого читання EN без підглядання. Виділи текст для інспектора праворуч · ПКМ — швидкий переклад і словник.</span>
        </div>
      </div>
      <div class="focus-layout">
        <section class="pdf-pane">
          <div class="pane-scroll" id="focus-scroll">
            <div class="pdf-stage" id="focus-stage"></div>
          </div>
        </section>
        <aside class="inspector-pane" id="focus-inspector">
          <div class="inspector-card">
            <h4>Виділений фрагмент</h4>
            <div id="ins-selected" class="inspector-text muted">Виділи будь-який текст ліворуч…</div>
          </div>
          <div class="inspector-card">
            <h4>Швидкий переклад фрази</h4>
            <div id="ins-translate" class="inspector-text muted">—</div>
          </div>
          <div class="inspector-card" id="ins-book-ua-card">
            <h4>Відповідник у UA-версії книги</h4>
            <div id="ins-book-ua" class="inspector-text muted">—</div>
          </div>
          <div class="inspector-card hidden" id="ins-para-card">
            <h4>Контекст абзацу (UA)</h4>
            <div id="ins-book-para" class="inspector-text muted" style="font-size:13px"></div>
          </div>
          <button id="ins-save-vocab" class="btn-primary hidden">+ Зберегти у словник</button>
        </aside>
      </div>
    `;

    this.stageEl = container.querySelector("#focus-stage");
    this.insSelected = container.querySelector("#ins-selected");
    this.insTranslate = container.querySelector("#ins-translate");
    this.insBookUa = container.querySelector("#ins-book-ua");
    this.insParaCard = container.querySelector("#ins-para-card");
    this.insBookPara = container.querySelector("#ins-book-para");
    this.btnSave = container.querySelector("#ins-save-vocab");

    this.btnSave.addEventListener("click", async () => {
      if (!this.lastPayload) return;
      await this.ctx.saveVocab(this.lastPayload);
      this.ctx.toast("Збережено у словник");
    });

    this.onMouseUp = (e) => {
      if (e.button === 0) this._handleSelection();
    };
    this.onContextMenu = (e) => this._handleContextMenu(e);
    this.stageEl.addEventListener("mouseup", this.onMouseUp);
    this.stageEl.addEventListener("contextmenu", this.onContextMenu);
  },

  async render(ctx) {
    this.ctx = ctx;
    if (this.cancelToken) this.cancelToken.cancelled = true;
    const token = { cancelled: false };
    this.cancelToken = token;

    const { book, page, scale } = ctx;
    if (!book) return;

    this.container.querySelector("#ins-book-ua-card").classList.toggle("hidden", !book.has_ua);

    try {
      const enDoc = await loadPdfDocument(api.pdfUrl(book.id, "en"));
      if (token.cancelled) return;
      const res = await renderPdfPage({
        doc: enDoc,
        pageNum: page,
        scale: scale * 1.12,
        stageEl: this.stageEl,
        cancelToken: token,
      });
      if (token.cancelled) return;
      this.enHighlightLayer = res?.highlightLayer || null;
    } catch (err) {
      this.stageEl.innerHTML = `<div class="empty-ua-pane">Помилка завантаження PDF: ${escapeHtml(err.message)}</div>`;
    }
  },

  async _handleSelection() {
    const selData = getNormalizedSelectionInStage(this.stageEl);
    if (!selData || !selData.text) return;

    const { book, page } = this.ctx;
    if (!book) return;

    this.insSelected.textContent = selData.text;
    this.insSelected.classList.remove("muted");
    this.insTranslate.textContent = "Перекладаю…";
    this.btnSave.classList.remove("hidden");

    let contextEn = selData.text;
    let contextUa = "";

    if (book.has_ua) {
      this.insBookUa.textContent = "Шукаю відповідне речення…";
      try {
        const loc = await api.locate(book.id, {
          page,
          source_lang: "en",
          text: selData.text,
          rects: selData.rects,
        });
        if (loc.found) {
          renderHighlights(this.enHighlightLayer, loc.source_rects, [], null);
          contextEn = loc.source_sentence || selData.text;
          contextUa = loc.target_sentence || loc.target_paragraph || "";
          this.insBookUa.textContent = contextUa || "—";
          this.insBookUa.classList.remove("muted");
          if (loc.target_paragraph && loc.target_paragraph !== contextUa) {
            this.insParaCard.classList.remove("hidden");
            this.insBookPara.textContent = loc.target_paragraph;
          } else {
            this.insParaCard.classList.add("hidden");
          }
        } else {
          this.insBookUa.textContent = "Фрагмент не знайдено в UA-файлі";
          this.insParaCard.classList.add("hidden");
        }
      } catch {
        this.insBookUa.textContent = "Помилка пошуку відповідника";
      }
    }

    let translated = "";
    try {
      const tr = await api.translate(selData.text, "en", "uk");
      translated = tr.translation || "";
      this.insTranslate.textContent = translated || tr.error || "Недоступно офлайн";
      this.insTranslate.classList.remove("muted");
    } catch {
      this.insTranslate.textContent = "Онлайн-переклад недоступний";
    }

    this.lastPayload = {
      word: selData.text.slice(0, 180),
      translation: translated || contextUa.slice(0, 220),
      context_en: contextEn,
      context_ua: contextUa || translated,
      book_id: book.id,
      book_title: book.title,
      page,
    };
  },

  _handleContextMenu(e) {
    const selData = getNormalizedSelectionInStage(this.stageEl);
    const fallbackText = window.getSelection()?.toString()?.replace(/\s+/g, " ").trim() || "";
    const text = selData?.text || fallbackText;
    if (!text) return;

    e.preventDefault();
    const { book, page, popover } = this.ctx;
    if (!book) return;

    popover.show({
      word: text,
      sourceLang: "en",
      clientRect: {
        left: e.clientX,
        top: e.clientY,
        bottom: e.clientY + 6,
        width: 0,
      },
      contextEn: this.lastPayload?.context_en || text,
      contextUa: this.lastPayload?.context_ua || "",
      bookId: book.id,
      bookTitle: book.title,
      page,
    });
  },

  unmount() {
    if (this.cancelToken) this.cancelToken.cancelled = true;
    this.stageEl?.removeEventListener("mouseup", this.onMouseUp);
    this.stageEl?.removeEventListener("contextmenu", this.onContextMenu);
  },
};
