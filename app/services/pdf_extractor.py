from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pymupdf

from app.models import NormRect, SentenceItem

_DOC_LOCK = threading.Lock()
_OPEN_DOCS: dict[str, pymupdf.Document] = {}

# Common abbreviations that should NOT split a sentence
_ABBREV_RE = re.compile(
    r"\b(?:Fig|Figs|Eq|Eqs|Ref|Refs|Tab|Ch|Sec|No|Vol|pp|vs|etc|e\.g|i\.e|al|Dr|Mr|Mrs|Prof|St|Inc|Ltd|approx|рис|табл|див|напр|тощо|ст|розд|т\.д|т\.п|ін)\.$",
    re.IGNORECASE,
)

# Dotted leader / garbage replacement chars from PDFs
_GARBAGE_RE = re.compile(r"[\ufffd\u2024\u2025\u2026]{2,}|\.{5,}")


@dataclass
class WordBox:
    text: str
    line_id: int
    x0: float
    y0: float
    x1: float
    y1: float
    char_start: int = 0
    char_end: int = 0


@dataclass
class ExtractedBlock:
    index: int
    text: str
    kind: Literal["heading", "paragraph", "list", "formula", "caption", "header_footer"]
    level: int
    bbox: NormRect
    line_rects: list[NormRect]
    words: list[WordBox] = field(default_factory=list)
    sentences: list[SentenceItem] = field(default_factory=list)
    font_size: float = 10.0
    is_bold: bool = False


@dataclass
class ExtractedImage:
    index: int
    bbox: NormRect
    raw_rect: tuple[float, float, float, float]


@dataclass
class ExtractedPage:
    page_num: int
    width: float
    height: float
    blocks: list[ExtractedBlock]
    images: list[ExtractedImage]


def get_document(pdf_path: Path) -> pymupdf.Document:
    key = str(pdf_path.resolve())
    with _DOC_LOCK:
        doc = _OPEN_DOCS.get(key)
        if doc is None or doc.is_closed:
            doc = pymupdf.open(key)
            _OPEN_DOCS[key] = doc
        return doc


def _clean_token(tok: str) -> str:
    tok = tok.replace("\xad", "").replace("\u200b", "").replace("\ufeff", "")
    tok = _GARBAGE_RE.sub(" ", tok)
    return tok.strip()


def split_sentences_with_spans(text: str) -> list[tuple[int, int, str]]:
    """Split text into sentences returning (start_idx, end_idx, sentence_text)."""
    if not text or not text.strip():
        return []

    spans: list[tuple[int, int, str]] = []
    n = len(text)
    start = 0

    # Skip leading whitespace
    while start < n and text[start].isspace():
        start += 1

    i = start
    while i < n:
        ch = text[i]
        if ch in ".!?":
            # Consume trailing closing punctuation/quotes/brackets
            j = i + 1
            while j < n and text[j] in '"\')]}»”’':
                j += 1

            # Check if followed by whitespace + uppercase/digit/quote or end of text
            at_end = j >= n
            has_boundary = at_end
            if not at_end and text[j].isspace():
                k = j
                while k < n and text[k].isspace():
                    k += 1
                if k >= n:
                    has_boundary = True
                else:
                    next_ch = text[k]
                    if next_ch.isupper() or next_ch.isdigit() or next_ch in '«"(\'[—–•':
                        has_boundary = True

            if has_boundary:
                segment = text[start:j].strip()
                # Avoid splitting on abbreviations like "Fig." or "1.2" or single capital initials "D."
                is_abbrev = bool(_ABBREV_RE.search(segment))
                is_decimal = i > 0 and text[i - 1].isdigit() and j < n and text[j : j + 1].isdigit()
                is_initial = len(segment) >= 2 and segment[-1] == "." and segment[-2].isupper() and (
                    len(segment) == 2 or segment[-3] in " .-"
                )
                is_section_num = bool(re.match(r"^\d+(?:\.\d+)*\.?$", segment))

                if not (is_abbrev or is_decimal or is_initial or is_section_num) and len(segment) >= 2:
                    spans.append((start, j, segment))
                    start = j
                    while start < n and text[start].isspace():
                        start += 1
                    i = start
                    continue
        i += 1

    if start < n:
        tail = text[start:].strip()
        if tail:
            spans.append((start, n, tail))

    return spans


def _words_to_line_rects(words: list[WordBox], width: float, height: float) -> list[NormRect]:
    if not words:
        return []
    # Group words into visual lines by vertical overlap (handles justified PDFs where words get separate line_nos)
    sorted_words = sorted(words, key=lambda w: (round(w.y0, 1), w.x0))
    rows: list[list[WordBox]] = []
    for w in sorted_words:
        w_yc = 0.5 * (w.y0 + w.y1)
        w_h = max(4.0, w.y1 - w.y0)
        placed = False
        for row in reversed(rows):
            r_y0 = min(rw.y0 for rw in row)
            r_y1 = max(rw.y1 for rw in row)
            r_yc = 0.5 * (r_y0 + r_y1)
            if abs(w_yc - r_yc) <= 0.45 * max(w_h, r_y1 - r_y0):
                row.append(w)
                placed = True
                break
        if not placed:
            rows.append([w])

    rects: list[NormRect] = []
    for row in rows:
        x0 = min(w.x0 for w in row)
        y0 = min(w.y0 for w in row)
        x1 = max(w.x1 for w in row)
        y1 = max(w.y1 for w in row)
        rects.append(
            NormRect(
                x0=max(0.0, min(1.0, x0 / width)),
                y0=max(0.0, min(1.0, y0 / height)),
                x1=max(0.0, min(1.0, x1 / width)),
                y1=max(0.0, min(1.0, y1 / height)),
            )
        )
    return rects


def _build_sentences(text: str, words: list[WordBox], width: float, height: float, fallback_rects: list[NormRect]) -> list[SentenceItem]:
    raw_spans = split_sentences_with_spans(text)
    if not raw_spans:
        return []
    items: list[SentenceItem] = []
    for idx, (s_start, s_end, s_text) in enumerate(raw_spans):
        matched_words = [w for w in words if w.char_end > s_start and w.char_start < s_end]
        rects = _words_to_line_rects(matched_words, width, height) if matched_words else fallback_rects
        items.append(SentenceItem(index=idx, text=s_text, rects=rects))
    return items


def _classify_block(
    text: str,
    bbox: NormRect,
    font_size: float,
    median_size: float,
    is_bold: bool,
) -> tuple[Literal["heading", "paragraph", "list", "formula", "caption", "header_footer"], int]:
    stripped = text.strip()
    if not stripped:
        return "paragraph", 0

    # Header / footer / page number heuristics
    if (bbox.y1 < 0.085 or bbox.y0 > 0.895) and len(stripped) < 120:
        return "header_footer", 0
    if re.fullmatch(r"\d{1,4}", stripped) and (bbox.y1 < 0.12 or bbox.y0 > 0.86):
        return "header_footer", 0

    # Captions (Figure / Table / Рисунок / Таблиця)
    if re.match(r"^(?:Fig(?:ure)?|Table|Рис(?:унок)?|Табл(?:иця)?)\s*\.?\s*\d+", stripped, re.IGNORECASE):
        return "caption", 0

    # Bullet / list items
    if re.match(r"^[•●▪▫◦\-\*–—]+\s+", stripped):
        return "list", 0

    # Chapter / section headings
    if re.match(r"^(?:C\s*H\s*A\s*P\s*T\s*E\s*R|Р\s*О\s*З\s*Д\s*І\s*Л)\s+\d+", stripped, re.IGNORECASE):
        return "heading", 1

    if font_size >= median_size * 1.35 and len(stripped) < 180:
        return "heading", 1
    if (font_size >= median_size * 1.12 or is_bold) and len(stripped) < 130 and "\n" not in stripped:
        if re.match(r"^\d+(?:\.\d+)*\s+\S", stripped):
            depth = stripped.split()[0].count(".")
            return "heading", min(3, max(2, depth + 1))
        if not stripped.endswith("."):
            return "heading", 2

    # Formula heuristic: short line with equation number "(2.8)" or mostly math symbols
    if re.search(r"\(\d+\.\d+\)\s*$", stripped) and len(stripped) < 90:
        return "formula", 0
    letters = sum(1 for c in stripped if c.isalpha())
    if len(stripped) < 60 and letters > 0 and (letters / max(1, len(stripped))) < 0.45 and "=" in stripped:
        return "formula", 0

    return "paragraph", 0


def _merge_adjacent_line_blocks(blocks: list[ExtractedBlock], width: float, height: float) -> list[ExtractedBlock]:
    """Merge blocks that PyMuPDF split line-by-line (common in some academic PDFs)."""
    if len(blocks) <= 1:
        return blocks

    # Only run aggressive merging on PDFs where PyMuPDF splits individual lines into blocks
    para_blocks = [b for b in blocks if b.kind == "paragraph"]
    if not para_blocks:
        return blocks
    single_line_ratio = sum(1 for b in para_blocks if len(b.line_rects) <= 1) / len(para_blocks)
    if single_line_ratio < 0.45:
        return blocks

    merged: list[ExtractedBlock] = [blocks[0]]
    for cur in blocks[1:]:
        prev = merged[-1]
        can_merge = (
            prev.kind == "paragraph"
            and cur.kind == "paragraph"
            and len(cur.line_rects) <= 2
            and abs(prev.font_size - cur.font_size) <= 1.2
            and prev.is_bold == cur.is_bold
            and len(prev.line_rects) <= 16
        )
        if can_merge:
            # Check vertical gap & horizontal alignment
            v_gap = cur.bbox.y0 - prev.bbox.y1
            prev_line_h = (prev.line_rects[-1].y1 - prev.line_rects[-1].y0) if prev.line_rects else 0.018
            same_col = (
                min(prev.bbox.x1, cur.bbox.x1) - max(prev.bbox.x0, cur.bbox.x0)
                > 0.35 * min(prev.bbox.x1 - prev.bbox.x0, cur.bbox.x1 - cur.bbox.x0)
            )
            # Detect paragraph indentation on new line
            new_para_indent = (cur.bbox.x0 - prev.bbox.x0) > 0.018 and prev.text.rstrip().endswith((".", "!", "?"))
            # Detect short previous line (natural paragraph ending)
            prev_short_end = (
                prev.line_rects
                and (prev.bbox.x1 - prev.line_rects[-1].x1) > 0.12
                and prev.text.rstrip().endswith((".", "!", "?", ":"))
            )

            if -0.005 <= v_gap <= max(0.012, prev_line_h * 0.75) and same_col and not new_para_indent and not prev_short_end:
                # Merge cur into prev!
                join_hyphen = prev.text.endswith("-") and cur.text and cur.text[0].islower()
                if join_hyphen:
                    base_text = prev.text[:-1]
                    offset = len(base_text)
                    new_text = base_text + cur.text
                else:
                    offset = len(prev.text) + 1
                    new_text = prev.text + " " + cur.text

                # Shift word char offsets and line_ids
                line_shift = (max((w.line_id for w in prev.words), default=-1) + 1)
                new_words = list(prev.words)
                if join_hyphen and new_words and new_words[-1].text.endswith("-"):
                    w_last = new_words[-1]
                    new_words[-1] = WordBox(
                        text=w_last.text[:-1],
                        line_id=w_last.line_id,
                        x0=w_last.x0,
                        y0=w_last.y0,
                        x1=w_last.x1,
                        y1=w_last.y1,
                        char_start=w_last.char_start,
                        char_end=max(w_last.char_start, w_last.char_end - 1),
                    )
                for w in cur.words:
                    new_words.append(
                        WordBox(
                            text=w.text,
                            line_id=w.line_id + line_shift,
                            x0=w.x0,
                            y0=w.y0,
                            x1=w.x1,
                            y1=w.y1,
                            char_start=w.char_start + offset,
                            char_end=w.char_end + offset,
                        )
                    )

                new_bbox = NormRect(
                    x0=min(prev.bbox.x0, cur.bbox.x0),
                    y0=min(prev.bbox.y0, cur.bbox.y0),
                    x1=max(prev.bbox.x1, cur.bbox.x1),
                    y1=max(prev.bbox.y1, cur.bbox.y1),
                )
                new_line_rects = prev.line_rects + cur.line_rects
                prev.text = new_text
                prev.bbox = new_bbox
                prev.line_rects = new_line_rects
                prev.words = new_words
                prev.sentences = _build_sentences(new_text, new_words, width, height, new_line_rects)
                continue

        merged.append(cur)

    for idx, b in enumerate(merged):
        b.index = idx
    return merged


@lru_cache(maxsize=96)
def extract_page(pdf_path_str: str, page_num: int) -> ExtractedPage:
    """Extract normalized text blocks, words, sentences, and images for a 1-indexed page."""
    pdf_path = Path(pdf_path_str)
    with _DOC_LOCK:
        doc = _OPEN_DOCS.get(pdf_path_str)
        if doc is None or doc.is_closed:
            doc = pymupdf.open(pdf_path_str)
            _OPEN_DOCS[pdf_path_str] = doc

        page_idx = max(0, min(len(doc) - 1, page_num - 1))
        page = doc[page_idx]
        width = float(page.rect.width) or 1.0
        height = float(page.rect.height) or 1.0

        text_dict = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
        raw_words = page.get_text("words")  # (x0, y0, x1, y1, word, block_no, line_no, word_no)

        # Group words by (block_no, line_no)
        words_by_bl: dict[tuple[int, int], list[tuple]] = {}
        for rw in raw_words:
            words_by_bl.setdefault((rw[5], rw[6]), []).append(rw)

        # Estimate median body font size on page
        sizes: list[float] = []
        for b in text_dict.get("blocks", []):
            if b.get("type") != 0:
                continue
            for line in b.get("lines", []):
                for span in line.get("spans", []):
                    t = span.get("text", "").strip()
                    if t:
                        sizes.append(float(span.get("size", 10.0)))
        sizes.sort()
        median_size = sizes[len(sizes) // 2] if sizes else 10.0

        extracted_blocks: list[ExtractedBlock] = []
        images: list[ExtractedImage] = []

        # Extract image bounding boxes cleanly from page.get_image_info()
        try:
            img_infos = page.get_image_info(xrefs=True)
            seen_rects: list[tuple[float, float, float, float]] = []
            for info in img_infos:
                ib = info.get("bbox")
                if not ib:
                    continue
                x0, y0, x1, y1 = float(ib[0]), float(ib[1]), float(ib[2]), float(ib[3])
                # Skip tiny icons/lines (< 40pt wide or < 35pt tall)
                if (x1 - x0) < 40 or (y1 - y0) < 35:
                    continue
                # Deduplicate overlapping image rects
                dup = False
                for sr in seen_rects:
                    if abs(sr[0] - x0) < 8 and abs(sr[1] - y0) < 8 and abs(sr[2] - x1) < 8 and abs(sr[3] - y1) < 8:
                        dup = True
                        break
                if dup:
                    continue
                seen_rects.append((x0, y0, x1, y1))
                images.append(
                    ExtractedImage(
                        index=len(images),
                        bbox=NormRect(
                            x0=max(0.0, min(1.0, x0 / width)),
                            y0=max(0.0, min(1.0, y0 / height)),
                            x1=max(0.0, min(1.0, x1 / width)),
                            y1=max(0.0, min(1.0, y1 / height)),
                        ),
                        raw_rect=(x0, y0, x1, y1),
                    )
                )
        except Exception:
            pass

        for b_idx, b in enumerate(text_dict.get("blocks", [])):
            if b.get("type") != 0:
                continue

            block_no = b.get("number", b_idx)
            lines = b.get("lines", [])
            if not lines:
                continue

            span_sizes: list[float] = []
            bold_chars = 0
            total_chars = 0
            line_rects: list[NormRect] = []
            block_words: list[WordBox] = []
            text_parts: list[str] = []
            cursor = 0

            # Track whether previous line ended with a hyphen or soft-hyphen
            prev_raw_ended_hyphen = False

            for l_idx, line in enumerate(lines):
                lb = line.get("bbox", b["bbox"])
                line_words_raw = words_by_bl.get((block_no, l_idx), [])

                for span in line.get("spans", []):
                    st = span.get("text", "")
                    if st.strip():
                        sz = float(span.get("size", median_size))
                        span_sizes.append(sz)
                        total_chars += len(st)
                        flags = int(span.get("flags", 0))
                        font_name = str(span.get("font", "")).lower()
                        if (flags & 16) or "bold" in font_name or "black" in font_name or "demi" in font_name:
                            bold_chars += len(st)

                # Build line text from raw words so WordBox offsets match reconstructed text 100%
                if not line_words_raw:
                    raw_line_str = "".join(s.get("text", "") for s in line.get("spans", []))
                    cleaned_tokens = [t for t in (tok.strip() for tok in raw_line_str.split()) if t]
                    if not cleaned_tokens:
                        continue
                    line_words_raw = [
                        (lb[0], lb[1], lb[2], lb[3], tok, block_no, l_idx, wi)
                        for wi, tok in enumerate(cleaned_tokens)
                    ]

                # Handle hyphenated / soft-hyphenated line wrap from previous line
                prev_joined_hyphen = False
                if text_parts and prev_raw_ended_hyphen:
                    first_tok = _clean_token(line_words_raw[0][4])
                    if first_tok and first_tok[0].islower():
                        if text_parts[-1].endswith("-") and len(text_parts[-1]) > 1:
                            text_parts[-1] = text_parts[-1][:-1]
                            cursor -= 1
                            if block_words and block_words[-1].text.endswith("-"):
                                block_words[-1].text = block_words[-1].text[:-1]
                                block_words[-1].char_end = max(block_words[-1].char_start, block_words[-1].char_end - 1)
                        prev_joined_hyphen = True

                added_any_in_line = False
                last_raw_tok = ""
                for wi, rw in enumerate(line_words_raw):
                    raw_tok = str(rw[4]).strip()
                    tok = _clean_token(raw_tok)
                    if not tok:
                        continue
                    last_raw_tok = raw_tok
                    if text_parts and not (wi == 0 and prev_joined_hyphen):
                        text_parts.append(" ")
                        cursor += 1
                    c_start = cursor
                    text_parts.append(tok)
                    cursor += len(tok)
                    c_end = cursor
                    block_words.append(
                        WordBox(
                            text=tok,
                            line_id=l_idx,
                            x0=float(rw[0]),
                            y0=float(rw[1]),
                            x1=float(rw[2]),
                            y1=float(rw[3]),
                            char_start=c_start,
                            char_end=c_end,
                        )
                    )
                    added_any_in_line = True

                prev_raw_ended_hyphen = last_raw_tok.endswith(("-", "\xad", "\u2010"))

                if added_any_in_line:
                    line_rects.append(
                        NormRect(
                            x0=max(0.0, min(1.0, float(lb[0]) / width)),
                            y0=max(0.0, min(1.0, float(lb[1]) / height)),
                            x1=max(0.0, min(1.0, float(lb[2]) / width)),
                            y1=max(0.0, min(1.0, float(lb[3]) / height)),
                        )
                    )

            full_text = "".join(text_parts).strip()
            if not full_text:
                continue

            bb = b["bbox"]
            norm_bbox = NormRect(
                x0=max(0.0, min(1.0, float(bb[0]) / width)),
                y0=max(0.0, min(1.0, float(bb[1]) / height)),
                x1=max(0.0, min(1.0, float(bb[2]) / width)),
                y1=max(0.0, min(1.0, float(bb[3]) / height)),
            )
            avg_size = sum(span_sizes) / len(span_sizes) if span_sizes else median_size
            is_bold = total_chars > 0 and (bold_chars / total_chars) > 0.65
            kind, level = _classify_block(full_text, norm_bbox, avg_size, median_size, is_bold)
            sentences = _build_sentences(full_text, block_words, width, height, line_rects)

            extracted_blocks.append(
                ExtractedBlock(
                    index=len(extracted_blocks),
                    text=full_text,
                    kind=kind,
                    level=level,
                    bbox=norm_bbox,
                    line_rects=line_rects or [norm_bbox],
                    words=block_words,
                    sentences=sentences,
                    font_size=avg_size,
                    is_bold=is_bold,
                )
            )

        # Sort in natural reading order (top to bottom, left to right)
        extracted_blocks.sort(key=lambda blk: (round(blk.bbox.y0, 3), round(blk.bbox.x0, 3)))
        extracted_blocks = _merge_adjacent_line_blocks(extracted_blocks, width, height)

        return ExtractedPage(
            page_num=page_idx + 1,
            width=width,
            height=height,
            blocks=extracted_blocks,
            images=images,
        )


def render_image_crop_png(pdf_path_str: str, page_num: int, img_idx: int) -> bytes | None:
    ep = extract_page(pdf_path_str, page_num)
    if img_idx < 0 or img_idx >= len(ep.images):
        return None
    raw_rect = ep.images[img_idx].raw_rect
    with _DOC_LOCK:
        doc = _OPEN_DOCS.get(pdf_path_str)
        if doc is None or doc.is_closed:
            doc = pymupdf.open(pdf_path_str)
            _OPEN_DOCS[pdf_path_str] = doc
        page = doc[ep.page_num - 1]
        clip = pymupdf.Rect(*raw_rect)
        pix = page.get_pixmap(clip=clip, dpi=150)
        return pix.tobytes("png")
