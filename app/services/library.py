from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pymupdf

from app.config import IGNORED_DIRS, ROOT_DIR, UA_SUFFIXES
from app.models import BookInfo, TocItem
from app.services.vocab import load_state, save_state


@dataclass
class BookRecord:
    info: BookInfo
    en_path: Path
    ua_path: Optional[Path] = None


_BOOK_CACHE: dict[str, BookRecord] = {}


def _clean_title(stem: str) -> str:
    title = re.sub(r"[_]+", " ", stem)
    title = re.sub(r"\s+", " ", title).strip()
    return title


def _book_id_for_path(path: Path) -> str:
    rel = str(path.relative_to(ROOT_DIR)).replace("\\", "/")
    return hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]


def _scan_pdf_files() -> list[Path]:
    pdfs: list[Path] = []
    # Scan workspace root
    for item in sorted(ROOT_DIR.iterdir()):
        if item.is_file() and item.suffix.lower() == ".pdf":
            pdfs.append(item)
        elif item.is_dir() and item.name not in IGNORED_DIRS and not item.name.startswith("."):
            for sub in sorted(item.rglob("*.pdf")):
                pdfs.append(sub)
    return pdfs


def _is_ua_variant(stem: str) -> tuple[bool, str]:
    for suf in UA_SUFFIXES:
        if stem.endswith(suf):
            return True, stem[: -len(suf)]
    return False, stem


def _inspect_pdf_meta(path: Path) -> tuple[int, list[TocItem], tuple[float, float]]:
    doc = pymupdf.open(str(path))
    try:
        pages = len(doc)
        rect = doc[0].rect if pages > 0 else pymupdf.Rect(0, 0, 595, 842)
        toc_raw = doc.get_toc(simple=True)
        toc = [
            TocItem(level=int(lvl), title=str(title).strip(), page=max(1, int(pno)))
            for lvl, title, pno in toc_raw
            if str(title).strip()
        ]
        return pages, toc, (float(rect.width), float(rect.height))
    finally:
        doc.close()


def discover_books(force_refresh: bool = False) -> list[BookRecord]:
    global _BOOK_CACHE
    if _BOOK_CACHE and not force_refresh:
        return list(_BOOK_CACHE.values())

    state = load_state()
    custom_pairs: dict[str, Optional[str]] = state.get("custom_pairs", {})

    all_pdfs = _scan_pdf_files()
    by_name: dict[str, Path] = {p.name: p for p in all_pdfs}

    # First identify automatic UA pairs by filename stem
    ua_claimed: set[Path] = set()
    auto_pairs: dict[Path, Path] = {}

    by_dir_stem: dict[tuple[Path, str], Path] = {(p.parent, p.stem.lower()): p for p in all_pdfs}

    for pdf in all_pdfs:
        is_ua, base_stem = _is_ua_variant(pdf.stem)
        if is_ua:
            en_match = by_dir_stem.get((pdf.parent, base_stem.lower()))
            if en_match and en_match != pdf:
                auto_pairs[en_match] = pdf
                ua_claimed.add(pdf)

    # Apply manual custom_pairs overrides
    for en_name, ua_name in custom_pairs.items():
        en_p = by_name.get(en_name)
        if not en_p:
            continue
        if ua_name is None:
            old_ua = auto_pairs.pop(en_p, None)
            if old_ua:
                ua_claimed.discard(old_ua)
        else:
            ua_p = by_name.get(ua_name)
            if ua_p and ua_p != en_p:
                auto_pairs[en_p] = ua_p
                ua_claimed.add(ua_p)

    records: dict[str, BookRecord] = {}
    for pdf in all_pdfs:
        if pdf in ua_claimed:
            continue

        ua_path = auto_pairs.get(pdf)
        en_pages, toc, en_dim = _inspect_pdf_meta(pdf)
        ua_pages = 0
        alignment_mode = "single"

        if ua_path and ua_path.exists():
            ua_pages, _, ua_dim = _inspect_pdf_meta(ua_path)
            aspect_en = en_dim[0] / max(1.0, en_dim[1])
            aspect_ua = ua_dim[0] / max(1.0, ua_dim[1])
            if en_pages == ua_pages and abs(aspect_en - aspect_ua) < 0.08:
                alignment_mode = "layout"
            else:
                alignment_mode = "text_order"

        bid = _book_id_for_path(pdf)
        info = BookInfo(
            id=bid,
            title=_clean_title(pdf.stem),
            en_filename=pdf.name,
            ua_filename=ua_path.name if ua_path else None,
            has_ua=ua_path is not None,
            en_pages=en_pages,
            ua_pages=ua_pages,
            alignment_mode=alignment_mode,  # type: ignore[arg-type]
            toc=toc,
        )
        records[bid] = BookRecord(info=info, en_path=pdf, ua_path=ua_path)

    _BOOK_CACHE = records
    # Sort paired books first, then alphabetically
    ordered = sorted(records.values(), key=lambda r: (not r.info.has_ua, r.info.title.lower()))
    return ordered


def get_book(book_id: str) -> BookRecord | None:
    if not _BOOK_CACHE:
        discover_books()
    return _BOOK_CACHE.get(book_id)


def list_all_pdf_filenames() -> list[str]:
    return [p.name for p in _scan_pdf_files()]


def set_custom_pair(en_filename: str, ua_filename: Optional[str]) -> list[BookRecord]:
    state = load_state()
    pairs = state.setdefault("custom_pairs", {})
    pairs[en_filename] = ua_filename
    save_state(state)
    return discover_books(force_refresh=True)
