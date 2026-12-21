export const api = {
  async listBooks(refresh = false) {
    const res = await fetch(`/api/books${refresh ? "?refresh=true" : ""}`);
    if (!res.ok) throw new Error("Не вдалося завантажити список книг");
    return res.json();
  },

  async pairBooks(en_filename, ua_filename) {
    const res = await fetch("/api/books/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ en_filename, ua_filename: ua_filename || null }),
    });
    if (!res.ok) throw new Error("Помилка збереження пари");
    return res.json();
  },

  pdfUrl(bookId, lang) {
    return `/api/books/${encodeURIComponent(bookId)}/pdf/${lang}`;
  },

  async getPageAlignment(bookId, page) {
    const res = await fetch(`/api/books/${encodeURIComponent(bookId)}/page/${page}/align`);
    if (!res.ok) throw new Error("Помилка завантаження вирівнювання сторінки");
    return res.json();
  },

  async locate(bookId, payload) {
    const res = await fetch(`/api/books/${encodeURIComponent(bookId)}/locate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error("Помилка пошуку відповідника");
    return res.json();
  },

  async translate(text, source = "en", target = "uk") {
    const res = await fetch("/api/translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, source, target }),
    });
    if (!res.ok) throw new Error("Помилка перекладу");
    return res.json();
  },

  async exportMarkdown(bookId, start_page, end_page, style = "interleaved") {
    const res = await fetch(`/api/books/${encodeURIComponent(bookId)}/export-md`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ start_page, end_page, style }),
    });
    if (!res.ok) throw new Error("Помилка експорту Markdown");
    return res.json();
  },

  async listVocab(bookId = null) {
    const qs = bookId ? `?book_id=${encodeURIComponent(bookId)}` : "";
    const res = await fetch(`/api/vocab${qs}`);
    return res.json();
  },

  async addVocab(payload) {
    const res = await fetch("/api/vocab", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return res.json();
  },

  async patchVocab(id, patch) {
    const res = await fetch(`/api/vocab/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    return res.json();
  },

  async deleteVocab(id) {
    const res = await fetch(`/api/vocab/${encodeURIComponent(id)}`, { method: "DELETE" });
    return res.json();
  },

  async saveProgress(book_id, page, mode, filename = "", title = "") {
    await fetch("/api/progress", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ book_id, page, mode, filename, title }),
    });
  },

  async importProfile(profile, merge = true) {
    const res = await fetch("/api/profile/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile, merge }),
    });
    if (!res.ok) throw new Error("Невірний формат файлу профілю");
    return res.json();
  },
};
