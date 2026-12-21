import { api } from "/js/api.js";
import { SelectionPopover } from "/js/components/selectionPopover.js";
import { TocSidebar } from "/js/components/tocSidebar.js";
import { VocabDrawer } from "/js/components/vocabDrawer.js";
import { modeRegistry } from "/js/modes/modeRegistry.js";
import { pdfParallelMode } from "/js/modes/pdfParallelMode.js";
import { markdownMode } from "/js/modes/markdownMode.js";
import { focusSingleMode } from "/js/modes/focusSingleMode.js";

// Register built-in reading modes (easy to plug in more modes later!)
modeRegistry
  .register(pdfParallelMode)
  .register(markdownMode)
  .register(focusSingleMode);

const state = {
  books: [],
  allPdfs: [],
  progressMap: {},
  currentBook: null,
  currentPage: 1,
  currentModeId: "pdf-parallel",
  activeMode: null,
  scale: 1.0,
};

const els = {
  bookSelect: document.getElementById("book-select"),
  bookBadge: document.getElementById("book-badge"),
  modeTabs: document.getElementById("mode-tabs"),
  modeRoot: document.getElementById("mode-root"),
  pageInput: document.getElementById("page-input"),
  pageTotal: document.getElementById("page-total"),
  btnPrev: document.getElementById("btn-prev"),
  btnNext: document.getElementById("btn-next"),
  btnZoomOut: document.getElementById("btn-zoom-out"),
  btnZoomIn: document.getElementById("btn-zoom-in"),
  zoomLabel: document.getElementById("zoom-label"),
  btnToc: document.getElementById("btn-toc"),
  btnTocClose: document.getElementById("btn-toc-close"),
  tocSidebar: document.getElementById("toc-sidebar"),
  btnVocab: document.getElementById("btn-vocab"),
  btnVocabClose: document.getElementById("btn-vocab-close"),
  vocabDrawer: document.getElementById("vocab-drawer"),
  btnTheme: document.getElementById("btn-theme"),
  btnPair: document.getElementById("btn-pair"),
  pairModal: document.getElementById("pair-modal"),
  btnPairClose: document.getElementById("btn-pair-close"),
  pairEnSelect: document.getElementById("pair-en-select"),
  pairUaSelect: document.getElementById("pair-ua-select"),
  btnRefreshBooks: document.getElementById("btn-refresh-books"),
  btnSavePair: document.getElementById("btn-save-pair"),
  btnImportProfile: document.getElementById("btn-import-profile"),
  inputImportProfile: document.getElementById("input-import-profile"),
  toast: document.getElementById("toast"),
};

let toastTimer = null;
function showToast(msg) {
  els.toast.textContent = msg;
  els.toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => els.toast.classList.add("hidden"), 2800);
}

const vocabDrawer = new VocabDrawer({
  drawerEl: els.vocabDrawer,
  listEl: document.getElementById("vocab-list"),
  searchEl: document.getElementById("vocab-search"),
  countEl: document.getElementById("vocab-count"),
  onJumpToPage: (bookId, page) => {
    if (bookId && state.currentBook?.id !== bookId) {
      selectBook(bookId, page);
    } else {
      goToPage(page);
    }
  },
});

function saveVocabWithBook(payload) {
  return vocabDrawer.add({
    ...payload,
    book_filename: payload.book_filename || state.currentBook?.en_filename || "",
  });
}

const popover = new SelectionPopover(document.getElementById("selection-popover"), {
  onSaveVocab: saveVocabWithBook,
  onToast: showToast,
});

const tocSidebar = new TocSidebar({
  listEl: document.getElementById("toc-list"),
  searchEl: document.getElementById("toc-search"),
  onSelectPage: (page) => {
    goToPage(page);
  },
});

function buildModeContext() {
  return {
    book: state.currentBook,
    page: state.currentPage,
    scale: state.scale,
    popover,
    toast: showToast,
    saveVocab: saveVocabWithBook,
    goToPage,
  };
}

function renderModeTabs() {
  els.modeTabs.innerHTML = modeRegistry
    .list()
    .map(
      (m) => `
    <button class="mode-tab ${m.id === state.currentModeId ? "active" : ""}" data-mode="${m.id}">
      <span>${m.icon}</span>
      <span>${m.label}</span>
    </button>`
    )
    .join("");

  els.modeTabs.querySelectorAll(".mode-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchMode(btn.dataset.mode));
  });
}

async function switchMode(modeId) {
  const nextMode = modeRegistry.get(modeId);
  if (!nextMode) return;

  popover.hide();
  if (state.activeMode) {
    state.activeMode.unmount?.();
  }
  state.currentModeId = modeId;
  state.activeMode = nextMode;
  renderModeTabs();

  els.modeRoot.innerHTML = "";
  const ctx = buildModeContext();
  nextMode.mount(els.modeRoot, ctx);
  await nextMode.render(ctx);
  persistProgress();
}

async function renderCurrentView() {
  popover.hide();
  updateHeaderMeta();
  if (state.activeMode) {
    await state.activeMode.render(buildModeContext());
  }
  persistProgress();
}

function updateHeaderMeta() {
  const b = state.currentBook;
  if (!b) return;
  els.pageInput.value = String(state.currentPage);
  els.pageInput.max = String(b.en_pages);
  els.pageTotal.textContent = String(b.en_pages);
  els.zoomLabel.textContent = `${Math.round(state.scale * 100)}%`;

  if (b.has_ua) {
    els.bookBadge.textContent = b.alignment_mode === "layout" ? "EN + UA (1:1)" : "EN + UA";
    els.bookBadge.className = "badge";
  } else {
    els.bookBadge.textContent = "Тільки EN";
    els.bookBadge.className = "badge single";
  }
}

let progressTimer = null;
function persistProgress() {
  if (!state.currentBook) return;
  clearTimeout(progressTimer);
  progressTimer = setTimeout(() => {
    api
      .saveProgress(
        state.currentBook.id,
        state.currentPage,
        state.currentModeId,
        state.currentBook.en_filename,
        state.currentBook.title
      )
      .catch(() => {});
  }, 350);
}

function goToPage(page) {
  if (!state.currentBook) return;
  const clamped = Math.max(1, Math.min(state.currentBook.en_pages, Number(page) || 1));
  if (clamped === state.currentPage) {
    els.pageInput.value = String(clamped);
    return;
  }
  state.currentPage = clamped;
  renderCurrentView();
}

function selectBook(bookId, explicitPage = null) {
  const found = state.books.find((b) => b.id === bookId) || state.books[0];
  if (!found) return;
  state.currentBook = found;
  els.bookSelect.value = found.id;
  tocSidebar.setToc(found.toc);

  const saved = state.progressMap[found.id];
  const defaultPage = explicitPage ?? saved?.page ?? (found.toc?.[0]?.page || 1);
  state.currentPage = Math.max(1, Math.min(found.en_pages, defaultPage));

  renderCurrentView();
}

function populateBookSelect() {
  els.bookSelect.innerHTML = state.books
    .map((b) => `<option value="${b.id}">${b.has_ua ? "📘 " : "📄 "}${b.title}</option>`)
    .join("");
}

function openPairModal() {
  els.pairEnSelect.innerHTML = state.allPdfs.map((f) => `<option value="${f}">${f}</option>`).join("");
  els.pairUaSelect.innerHTML =
    `<option value="">— Без перекладу (тільки EN) —</option>` +
    state.allPdfs.map((f) => `<option value="${f}">${f}</option>`).join("");

  if (state.currentBook) {
    els.pairEnSelect.value = state.currentBook.en_filename;
    els.pairUaSelect.value = state.currentBook.ua_filename || "";
  }
  els.pairModal.classList.remove("hidden");
}

function bindEvents() {
  els.bookSelect.addEventListener("change", () => selectBook(els.bookSelect.value));
  els.btnPrev.addEventListener("click", () => goToPage(state.currentPage - 1));
  els.btnNext.addEventListener("click", () => goToPage(state.currentPage + 1));

  els.pageInput.addEventListener("change", () => goToPage(els.pageInput.value));
  els.pageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      goToPage(els.pageInput.value);
      els.pageInput.blur();
    }
  });

  els.btnZoomOut.addEventListener("click", () => {
    state.scale = Math.max(0.6, Math.round((state.scale - 0.15) * 100) / 100);
    renderCurrentView();
  });
  els.btnZoomIn.addEventListener("click", () => {
    state.scale = Math.min(2.5, Math.round((state.scale + 0.15) * 100) / 100);
    renderCurrentView();
  });

  els.btnToc.addEventListener("click", () => els.tocSidebar.classList.toggle("hidden"));
  els.btnTocClose.addEventListener("click", () => els.tocSidebar.classList.add("hidden"));
  els.btnVocab.addEventListener("click", () => els.vocabDrawer.classList.toggle("hidden"));
  els.btnVocabClose.addEventListener("click", () => els.vocabDrawer.classList.add("hidden"));

  // Theme toggle
  const savedTheme = localStorage.getItem("reader-theme") || "dark";
  document.documentElement.setAttribute("data-theme", savedTheme);
  els.btnTheme.addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("reader-theme", next);
  });

  // Pair modal
  els.btnPair.addEventListener("click", openPairModal);
  els.btnPairClose.addEventListener("click", () => els.pairModal.classList.add("hidden"));
  els.pairModal.addEventListener("click", (e) => {
    if (e.target === els.pairModal) els.pairModal.classList.add("hidden");
  });

  els.btnRefreshBooks.addEventListener("click", async () => {
    const data = await api.listBooks(true);
    state.books = data.books;
    state.allPdfs = data.all_pdfs;
    populateBookSelect();
    openPairModal();
    showToast("Папку перескановано");
  });

  els.btnSavePair.addEventListener("click", async () => {
    const enF = els.pairEnSelect.value;
    const uaF = els.pairUaSelect.value || null;
    if (enF === uaF) {
      showToast("EN і UA не можуть бути однаковим файлом");
      return;
    }
    const data = await api.pairBooks(enF, uaF);
    state.books = data.books;
    state.allPdfs = data.all_pdfs;
    populateBookSelect();
    const matched = state.books.find((b) => b.en_filename === enF);
    els.pairModal.classList.add("hidden");
    if (matched) selectBook(matched.id);
    showToast("Пару PDF збережено");
  });

  // Profile import (.json)
  els.btnImportProfile.addEventListener("click", () => els.inputImportProfile.click());
  els.inputImportProfile.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      const res = await api.importProfile(parsed, true);
      const data = await api.listBooks(true);
      state.books = data.books;
      state.allPdfs = data.all_pdfs;
      state.progressMap = data.state?.progress || {};
      populateBookSelect();
      await vocabDrawer.refresh();
      const targetBook = data.state?.last_book_id || state.currentBook?.id;
      if (targetBook) selectBook(targetBook);
      showToast(`Імпортовано: +${res.added_vocab ?? 0} слів, прогрес оновлено`);
    } catch (err) {
      showToast(`Помилка імпорту: ${err.message}`);
    }
  });

  // Suppress default browser context menu outside text inputs so desktop app feels native
  document.addEventListener("contextmenu", (e) => {
    const tag = e.target?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA") return;
    if (!e.defaultPrevented) {
      e.preventDefault();
    }
  });

  // Global shortcuts
  document.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    if (e.key === "ArrowLeft") {
      goToPage(state.currentPage - 1);
    } else if (e.key === "ArrowRight") {
      goToPage(state.currentPage + 1);
    } else if (e.key === "Escape") {
      popover.hide();
      els.pairModal.classList.add("hidden");
    } else if (e.key.toLowerCase() === "t") {
      els.tocSidebar.classList.toggle("hidden");
    } else if (e.key.toLowerCase() === "v") {
      els.vocabDrawer.classList.toggle("hidden");
    } else if (e.key === "1") {
      switchMode("pdf-parallel");
    } else if (e.key === "2") {
      switchMode("markdown-parallel");
    } else if (e.key === "3") {
      switchMode("en-focus");
    }
  });
}

async function init() {
  bindEvents();
  try {
    const data = await api.listBooks();
    state.books = data.books;
    state.allPdfs = data.all_pdfs;
    state.progressMap = data.state?.progress || {};
    populateBookSelect();

    await vocabDrawer.refresh();

    if (!state.books.length) {
      els.modeRoot.innerHTML = `<div class="empty-ua-pane"><h3>PDF-файлів не знайдено</h3><p>Поклади PDF-книги у папку проекту та натисни «Пари PDF → Пересканувати».</p></div>`;
      return;
    }

    const initialBookId = data.state?.last_book_id || state.books[0].id;
    const initialMode = modeRegistry.get(data.state?.last_mode) ? data.state.last_mode : "pdf-parallel";

    const found = state.books.find((b) => b.id === initialBookId) || state.books[0];
    state.currentBook = found;
    els.bookSelect.value = found.id;
    tocSidebar.setToc(found.toc);
    const saved = state.progressMap[found.id];
    // Start on Chapter 1 if no prior saved progress
    const chapterStart = found.toc?.find((t) => /chapter\s*1|1\.1|introduction/i.test(t.title))?.page || 1;
    state.currentPage = saved?.page || chapterStart;

    updateHeaderMeta();
    await switchMode(initialMode);
  } catch (err) {
    els.modeRoot.innerHTML = `<div class="empty-ua-pane"><h3>Помилка запуску</h3><p>${err.message}</p></div>`;
  }
}

init();
