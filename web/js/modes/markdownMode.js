import { api } from "/js/api.js";

function escapeHtml(s) {
  return String(s || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function mapSentenceIndices(srcSents, tgtSents, srcIdx) {
  if (!tgtSents || !tgtSents.length) return [];
  if (!srcSents || !srcSents.length) return tgtSents.map((s) => s.index);
  if (srcSents.length === tgtSents.length) return [srcIdx];

  const srcLens = srcSents.map((s) => Math.max(1, s.text.length));
  const tgtLens = tgtSents.map((s) => Math.max(1, s.text.length));
  const srcTotal = srcLens.reduce((a, b) => a + b, 0);
  const tgtTotal = tgtLens.reduce((a, b) => a + b, 0);

  const rStart = srcLens.slice(0, srcIdx).reduce((a, b) => a + b, 0) / srcTotal;
  const rEnd = srcLens.slice(0, srcIdx + 1).reduce((a, b) => a + b, 0) / srcTotal;

  const hits = [];
  let acc = 0;
  for (let j = 0; j < tgtLens.length; j++) {
    const tStart = acc / tgtTotal;
    const tEnd = (acc + tgtLens[j]) / tgtTotal;
    acc += tgtLens[j];
    const ov = Math.min(rEnd, tEnd) - Math.max(rStart, tStart);
    if (ov > 0.25 * Math.min(tEnd - tStart, rEnd - rStart)) {
      hits.push(j);
    }
  }
  if (!hits.length) {
    const mid = 0.5 * (rStart + rEnd);
    let bestJ = 0;
    let bestDiff = 999;
    let c = 0;
    for (let j = 0; j < tgtLens.length; j++) {
      const tMid = (c + 0.5 * tgtLens[j]) / tgtTotal;
      c += tgtLens[j];
      if (Math.abs(tMid - mid) < bestDiff) {
        bestDiff = Math.abs(tMid - mid);
        bestJ = j;
      }
    }
    hits.push(bestJ);
  }
  return hits;
}

export const markdownMode = {
  id: "markdown-parallel",
  label: "Markdown (.md)",
  icon: "≡",

  mount(container, ctx) {
    this.container = container;
    this.ctx = ctx;
    this.layout = "columns"; // "columns" | "spoiler" | "raw"
    this.rawStyle = "interleaved";
    this.alignment = null;

    container.innerHTML = `
      <div class="mode-subbar">
        <div class="subbar-group">
          <button class="btn-subtle active" data-layout="columns">Дві колонки (EN | UA)</button>
          <button class="btn-subtle" data-layout="spoiler">Спойлер UA (наведи/клікни)</button>
          <button class="btn-subtle" data-layout="raw">Сирий .md</button>
        </div>
        <div class="subbar-group">
          <label class="subbar-hint" style="display:flex;align-items:center;gap:5px">
            Стор.
            <input id="md-exp-from" type="number" min="1" style="width:52px;padding:3px 5px;background:var(--bg-elev);color:var(--text);border:1px solid var(--border);border-radius:5px" />
            –
            <input id="md-exp-to" type="number" min="1" style="width:52px;padding:3px 5px;background:var(--bg-elev);color:var(--text);border:1px solid var(--border);border-radius:5px" />
          </label>
          <button id="md-btn-export" class="btn-primary" style="padding:4px 10px">Експорт .md</button>
        </div>
      </div>
      <div class="md-scroll" id="md-scroll">
        <div class="md-container" id="md-content"></div>
      </div>
    `;

    this.contentEl = container.querySelector("#md-content");
    this.expFromEl = container.querySelector("#md-exp-from");
    this.expToEl = container.querySelector("#md-exp-to");

    container.querySelectorAll("[data-layout]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.layout = btn.dataset.layout;
        container.querySelectorAll("[data-layout]").forEach((b) => b.classList.toggle("active", b === btn));
        this._renderBody();
      });
    });

    container.querySelector("#md-btn-export").addEventListener("click", async () => {
      const { book, toast } = this.ctx;
      if (!book) return;
      const fromP = Math.max(1, Number(this.expFromEl.value) || this.ctx.page);
      const toP = Math.max(fromP, Number(this.expToEl.value) || fromP);
      try {
        const res = await api.exportMarkdown(book.id, fromP, toP, this.rawStyle);
        toast(`Збережено: data/exports/${res.filename}`);
        const blob = new Blob([res.markdown], { type: "text/markdown;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = res.filename;
        a.click();
        URL.revokeObjectURL(url);
      } catch (err) {
        toast(`Помилка експорту: ${err.message}`);
      }
    });

    this.onContextMenu = (e) => this._handleTextSelection(e);
    this.contentEl.addEventListener("contextmenu", this.onContextMenu);
  },

  async render(ctx) {
    this.ctx = ctx;
    const { book, page } = ctx;
    if (!book) return;

    this.expFromEl.value = String(page);
    this.expToEl.value = String(page);
    this.contentEl.innerHTML = `<div class="muted" style="padding:20px">Витягую структуру та вирівнюю сторінку ${page}…</div>`;

    try {
      this.alignment = await api.getPageAlignment(book.id, page);
      this._renderBody();
    } catch (err) {
      this.contentEl.innerHTML = `<div class="muted" style="padding:20px">Помилка: ${escapeHtml(err.message)}</div>`;
    }
  },

  async _renderBody() {
    if (!this.alignment) return;
    const bodyBlocks = this.alignment.blocks.filter((b) => b.kind !== "header_footer");

    if (this.layout === "raw") {
      const { book, page } = this.ctx;
      const res = await api.exportMarkdown(book.id, page, page, this.rawStyle);
      this.contentEl.innerHTML = `
        <div style="max-width:980px;margin:0 auto 12px;display:flex;justify-content:space-between;align-items:center">
          <div style="display:flex;gap:6px">
            <button class="btn-subtle ${this.rawStyle === "interleaved" ? "active" : ""}" data-rawstyle="interleaved">EN + цитата UA</button>
            <button class="btn-subtle ${this.rawStyle === "table" ? "active" : ""}" data-rawstyle="table">Таблиця EN | UA</button>
          </div>
          <button id="md-copy-raw" class="btn-subtle">Скопіювати .md</button>
        </div>
        <pre class="md-raw-pre" id="md-raw-code">${escapeHtml(res.markdown)}</pre>
      `;
      this.contentEl.querySelectorAll("[data-rawstyle]").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.rawStyle = btn.dataset.rawstyle;
          this._renderBody();
        });
      });
      this.contentEl.querySelector("#md-copy-raw")?.addEventListener("click", async () => {
        await navigator.clipboard.writeText(res.markdown);
        this.ctx.toast("Markdown скопійовано");
      });
      return;
    }

    const figuresHtml = this.alignment.images.length
      ? `<div class="md-figures">${this.alignment.images
          .map((img) => `<img src="${img.url}" alt="Ілюстрація ${img.index + 1}" loading="lazy" />`)
          .join("")}</div>`
      : "";

    if (this.layout === "spoiler") {
      this.contentEl.innerHTML = `
        <div class="md-inline-wrap">
          ${bodyBlocks
            .map(
              (blk) => `
            <div class="md-inline-block" data-block-id="${blk.id}">
              <div class="md-cell" data-lang="en">${this._renderSentences(blk.en_sentences, blk.en_text, blk.id, "en")}</div>
              ${
                blk.ua_text
                  ? `<div class="md-ua-spoiler blurred" data-lang="ua" title="Клікни, щоб закріпити переклад">${this._renderSentences(
                      blk.ua_sentences,
                      blk.ua_text,
                      blk.id,
                      "ua"
                    )}</div>`
                  : `<div style="margin-top:8px"><button class="btn-subtle btn-tr-block" data-bid="${blk.id}">Перекласти абзац → UA</button></div>`
              }
            </div>`
            )
            .join("")}
          ${figuresHtml}
        </div>
      `;

      this.contentEl.querySelectorAll(".md-ua-spoiler").forEach((el) => {
        el.addEventListener("click", () => el.classList.toggle("revealed"));
      });
      this._bindBlockTranslateButtons(bodyBlocks);
      return;
    }

    // Default: Two parallel columns with sentence-level hover & click highlight!
    this.contentEl.innerHTML = `
      ${bodyBlocks
        .map(
          (blk) => `
        <div class="md-pair-row kind-${blk.kind} lvl-${blk.level}" data-block-id="${blk.id}">
          <div class="md-cell" data-lang="en">${this._renderSentences(blk.en_sentences, blk.en_text, blk.id, "en")}</div>
          <div class="md-cell" data-lang="ua">${
            blk.ua_text
              ? this._renderSentences(blk.ua_sentences, blk.ua_text, blk.id, "ua")
              : `<button class="btn-subtle btn-tr-block" data-bid="${blk.id}">Перекласти → UA</button>`
          }</div>
        </div>`
        )
        .join("")}
      ${figuresHtml}
    `;

    this._bindSentenceLinking(bodyBlocks);
    this._bindBlockTranslateButtons(bodyBlocks);
  },

  _renderSentences(sentences, fallbackText, blockId, lang) {
    if (!sentences || !sentences.length) {
      return escapeHtml(fallbackText);
    }
    return sentences
      .map(
        (s) =>
          `<span class="md-sent" data-block-id="${blockId}" data-lang="${lang}" data-sidx="${s.index}">${escapeHtml(
            s.text
          )}</span>`
      )
      .join(" ");
  },

  _bindSentenceLinking(blocks) {
    const byId = new Map(blocks.map((b) => [b.id, b]));
    const clearActive = () => {
      this.contentEl.querySelectorAll(".md-sent.active-sent").forEach((el) => el.classList.remove("active-sent"));
    };

    const highlightPair = (el) => {
      clearActive();
      const bid = el.dataset.blockId;
      const lang = el.dataset.lang;
      const sidx = Number(el.dataset.sidx);
      const blk = byId.get(bid);
      if (!blk) return;

      el.classList.add("active-sent");
      const srcSents = lang === "en" ? blk.en_sentences : blk.ua_sentences;
      const tgtSents = lang === "en" ? blk.ua_sentences : blk.en_sentences;
      const tgtLang = lang === "en" ? "ua" : "en";
      const mapped = mapSentenceIndices(srcSents, tgtSents, sidx);

      for (const j of mapped) {
        const targetEl = this.contentEl.querySelector(
          `.md-sent[data-block-id="${bid}"][data-lang="${tgtLang}"][data-sidx="${j}"]`
        );
        targetEl?.classList.add("active-sent");
      }
    };

    this.contentEl.querySelectorAll(".md-sent").forEach((el) => {
      el.addEventListener("mouseenter", () => highlightPair(el));
      el.addEventListener("click", () => highlightPair(el));
    });
  },

  _bindBlockTranslateButtons(blocks) {
    const byId = new Map(blocks.map((b) => [b.id, b]));
    this.contentEl.querySelectorAll(".btn-tr-block").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const blk = byId.get(btn.dataset.bid);
        if (!blk) return;
        btn.textContent = "Перекладаю…";
        btn.disabled = true;
        const tr = await api.translate(blk.en_text, "en", "uk");
        blk.ua_text = tr.translation || tr.error || "Не вдалося перекласти";
        this._renderBody();
      });
    });
  },

  _handleTextSelection(e) {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) return;
    const text = sel.toString().replace(/\s+/g, " ").trim();
    if (!text) return;

    e.preventDefault();
    const range = sel.getRangeAt(0);
    const node = range.commonAncestorContainer.nodeType === 1 ? range.commonAncestorContainer : range.commonAncestorContainer.parentElement;
    const cell = node?.closest?.("[data-lang]");
    const row = node?.closest?.("[data-block-id]");
    const sourceLang = cell?.dataset?.lang === "ua" ? "ua" : "en";
    const blk = this.alignment?.blocks?.find((b) => b.id === row?.dataset?.blockId);

    const { book, page, popover } = this.ctx;
    popover.show({
      word: text,
      sourceLang,
      clientRect: {
        left: e.clientX,
        top: e.clientY,
        bottom: e.clientY + 6,
        width: 0,
      },
      contextEn: blk?.en_text || (sourceLang === "en" ? text : ""),
      contextUa: blk?.ua_text || (sourceLang === "ua" ? text : ""),
      bookId: book?.id || "",
      bookTitle: book?.title || "",
      page,
    });
  },

  unmount() {
    this.contentEl?.removeEventListener("contextmenu", this.onContextMenu);
  },
};
