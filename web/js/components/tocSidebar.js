function escapeHtml(s) {
  return String(s || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

export class TocSidebar {
  constructor({ listEl, searchEl, onSelectPage }) {
    this.listEl = listEl;
    this.searchEl = searchEl;
    this.onSelectPage = onSelectPage;
    this.toc = [];

    this.searchEl.addEventListener("input", () => this.render());
  }

  setToc(toc) {
    this.toc = toc || [];
    this.searchEl.value = "";
    this.render();
  }

  render() {
    const q = this.searchEl.value.trim().toLowerCase();
    const filtered = this.toc.filter((item) => !q || item.title.toLowerCase().includes(q));

    if (!filtered.length) {
      this.listEl.innerHTML = `<div class="muted" style="padding:14px">Зміст для цієї книги не знайдено.</div>`;
      return;
    }

    this.listEl.innerHTML = filtered
      .map(
        (item) => `
      <div class="toc-item" data-page="${item.page}" style="padding-left:${8 + Math.max(0, item.level - 1) * 14}px">
        <span>${escapeHtml(item.title)}</span>
        <span class="toc-page">${item.page}</span>
      </div>`
      )
      .join("");

    this.listEl.querySelectorAll(".toc-item").forEach((el) => {
      el.addEventListener("click", () => {
        const page = Number(el.dataset.page);
        if (page > 0) this.onSelectPage(page);
      });
    });
  }
}
