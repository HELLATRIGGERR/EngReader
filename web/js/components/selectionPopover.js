import { api } from "/js/api.js";

function escapeHtml(s) {
  return String(s || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

export class SelectionPopover {
  constructor(el, { onSaveVocab, onToast }) {
    this.el = el;
    this.onSaveVocab = onSaveVocab;
    this.onToast = onToast;
    this.activeRequestId = 0;

    document.addEventListener("mousedown", (e) => {
      if (!this.el.classList.contains("hidden") && !this.el.contains(e.target)) {
        this.hide();
      }
    });
  }

  hide() {
    this.el.classList.add("hidden");
  }

  async show({
    word,
    sourceLang = "en",
    clientRect,
    contextEn = "",
    contextUa = "",
    bookId = "",
    bookTitle = "",
    page = 1,
  }) {
    const cleaned = word.trim();
    if (!cleaned) return;

    const reqId = ++this.activeRequestId;
    this.el.classList.remove("hidden");

    const targetLang = sourceLang === "en" ? "uk" : "en";
    const displayWord = cleaned.length > 140 ? cleaned.slice(0, 140) + "…" : cleaned;

    this.el.innerHTML = `
      <div class="pop-header">
        <div class="pop-word">${escapeHtml(displayWord)}</div>
        <button class="icon-btn" id="pop-close" title="Закрити">✕</button>
      </div>
      <div class="pop-translation" id="pop-tr">Перекладаю…</div>
      ${contextUa ? `<div class="pop-context"><strong>UA у книзі:</strong> ${escapeHtml(contextUa)}</div>` : ""}
      <div class="pop-actions">
        <span class="muted" style="font-size:11px">Стор. ${page}</span>
        <div style="display:flex;gap:6px;align-items:center">
          <button class="btn-subtle" id="pop-copy" title="Скопіювати виділене">Копіювати</button>
          <button class="btn-primary" id="pop-save">+ У словник</button>
        </div>
      </div>
    `;

    this._position(clientRect);
    this.el.querySelector("#pop-close")?.addEventListener("click", () => this.hide());
    this.el.querySelector("#pop-copy")?.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(cleaned);
        this.onToast?.("Скопійовано");
      } catch {
        this.onToast?.("Не вдалося скопіювати");
      }
      this.hide();
    });

    let translatedText = "";
    const trEl = this.el.querySelector("#pop-tr");

    try {
      const tr = await api.translate(cleaned, sourceLang === "en" ? "en" : "uk", targetLang);
      if (reqId !== this.activeRequestId) return;
      if (tr.translation) {
        translatedText = tr.translation;
        trEl.textContent = tr.translation;
      } else {
        trEl.textContent = tr.error || "Переклад недоступний (офлайн)";
      }
    } catch {
      if (reqId !== this.activeRequestId) return;
      trEl.textContent = "Онлайн-переклад недоступний";
    }

    this.el.querySelector("#pop-save")?.addEventListener("click", async () => {
      const savePayload = {
        word: cleaned.slice(0, 180),
        translation: translatedText || contextUa.slice(0, 220),
        context_en: contextEn || (sourceLang === "en" ? cleaned : ""),
        context_ua: contextUa || (sourceLang === "ua" ? cleaned : translatedText),
        book_id: bookId,
        book_title: bookTitle,
        page,
      };
      await this.onSaveVocab(savePayload);
      this.onToast?.("Збережено у словник");
      this.hide();
    });
  }

  _position(rect) {
    const popW = 360;
    const popH = 220;
    let left = (rect?.left ?? 200) + ((rect?.width ?? 0) / 2) - popW / 2;
    let top = (rect?.bottom ?? 200) + 10;

    if (left < 12) left = 12;
    if (left + popW > window.innerWidth - 12) left = window.innerWidth - popW - 12;
    if (top + popH > window.innerHeight - 12) {
      top = Math.max(60, (rect?.top ?? 240) - popH - 10);
    }

    this.el.style.left = `${Math.round(left)}px`;
    this.el.style.top = `${Math.round(top)}px`;
  }
}
