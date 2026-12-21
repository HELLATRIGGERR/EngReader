import { api } from "/js/api.js";

function escapeHtml(s) {
  return String(s || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

export class VocabDrawer {
  constructor({ drawerEl, listEl, searchEl, countEl, onJumpToPage }) {
    this.drawerEl = drawerEl;
    this.listEl = listEl;
    this.searchEl = searchEl;
    this.countEl = countEl;
    this.onJumpToPage = onJumpToPage;
    this.items = [];

    this.searchEl.addEventListener("input", () => this.render());
  }

  async refresh() {
    this.items = await api.listVocab();
    this.countEl.textContent = String(this.items.length);
    this.render();
  }

  async add(payload) {
    await api.addVocab(payload);
    await this.refresh();
  }

  render() {
    const q = this.searchEl.value.trim().toLowerCase();
    const filtered = this.items.filter(
      (i) =>
        !q ||
        i.word.toLowerCase().includes(q) ||
        i.translation.toLowerCase().includes(q) ||
        i.context_en.toLowerCase().includes(q)
    );

    if (!filtered.length) {
      this.listEl.innerHTML = `<div class="muted" style="padding:14px">Поки порожньо. Виділи будь-яке слово чи фразу в тексті й натисни «+ У словник».</div>`;
      return;
    }

    this.listEl.innerHTML = filtered
      .map(
        (item) => `
      <div class="vocab-card ${item.mastered ? "mastered" : ""}" data-id="${item.id}">
        <div class="vocab-top">
          <span class="vocab-word">${escapeHtml(item.word)}</span>
          <div style="display:flex;gap:4px">
            <button class="icon-btn btn-toggle-master" title="Вивчено">${item.mastered ? "✓" : "○"}</button>
            <button class="icon-btn btn-del" title="Видалити">✕</button>
          </div>
        </div>
        <div class="vocab-tr">${escapeHtml(item.translation || "—")}</div>
        ${item.context_en ? `<div class="vocab-ctx">${escapeHtml(item.context_en.slice(0, 160))}</div>` : ""}
        <div class="vocab-meta">
          <button class="btn-subtle btn-jump" style="padding:2px 6px;font-size:11px">Стор. ${item.page}</button>
          <span>${escapeHtml((item.book_title || "").slice(0, 26))}</span>
        </div>
      </div>`
      )
      .join("");

    this.listEl.querySelectorAll(".vocab-card").forEach((card) => {
      const id = card.dataset.id;
      const item = this.items.find((x) => x.id === id);
      if (!item) return;

      card.querySelector(".btn-toggle-master")?.addEventListener("click", async () => {
        await api.patchVocab(id, { mastered: !item.mastered });
        await this.refresh();
      });

      card.querySelector(".btn-del")?.addEventListener("click", async () => {
        await api.deleteVocab(id);
        await this.refresh();
      });

      card.querySelector(".btn-jump")?.addEventListener("click", () => {
        this.onJumpToPage(item.book_id, item.page);
      });
    });
  }
}
