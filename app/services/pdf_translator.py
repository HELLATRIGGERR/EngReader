from __future__ import annotations

import html
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from app.services.pdf_extractor import ExtractedBlock, extract_page
from app.services.translator import translate_text

_EMAIL_OR_URL_RE = re.compile(r"https?://|doi\.org|@|\bwww\.", re.IGNORECASE)
_PURE_LABEL_RE = re.compile(r"^[\(\[\{]?\s*[a-zA-Z0-9\.\-–—×÷±≤≥=<>Δλθμσπ\s,;/]+\s*[\)\]\}]?$")
_ALPHA_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_REFERENCES_HEADING_RE = re.compile(r"^REFERENCES\s*$", re.IGNORECASE)


def _should_translate(block: ExtractedBlock, page_num: int, in_references: bool) -> bool:
    text = block.text.strip()
    if not text:
        return False

    # Running headers / footers / page numbers
    if block.kind == "header_footer" or block.bbox.y1 < 0.095 or block.bbox.y0 > 0.925:
        return False

    # References heading itself gets translated; citation entries below stay in original English
    if _REFERENCES_HEADING_RE.match(text):
        return True
    if in_references:
        return False

    # URLs, DOIs, emails, author affiliation lines on page 1
    if _EMAIL_OR_URL_RE.search(text):
        return False
    if page_num == 1 and 0.20 <= block.bbox.y0 <= 0.34 and block.font_size <= 8.6:
        return False

    # Equations / pure math / short symbol labels like "(4)", "(a)", "iR <= NR"
    if block.kind == "formula":
        return False
    if re.fullmatch(r"\(\d+\)|\([a-z]\)|\(\d+\.\d+\)", text, re.IGNORECASE):
        return False

    alpha_words = _ALPHA_WORD_RE.findall(text)
    if not alpha_words:
        return False
    # Skip short variable/axis labels with math symbols (e.g. "λ = 900 nm", "d_r, Δλ, FOV")
    if len(alpha_words) <= 2 and any(sym in text for sym in ("=", "≤", "≥", "×", "λ", "Δ", "θ", "_")):
        return False
    # Allow single-word headings & flowchart labels like "ABSTRACT", "Start", "Results", "Yes", "No"
    if len(alpha_words) == 1 and len(alpha_words[0]) <= 2 and text.lower() not in ("no",):
        return False

    return True


def _pick_font_archive() -> tuple[pymupdf.Archive | None, str]:
    win_fonts = Path("C:/Windows/Fonts")
    if (win_fonts / "arial.ttf").exists():
        bold_rule = (
            "@font-face { font-family: UAF; src: url(arialbd.ttf); font-weight: bold; }"
            if (win_fonts / "arialbd.ttf").exists()
            else ""
        )
        css_fonts = f"@font-face {{ font-family: UAF; src: url(arial.ttf); font-weight: normal; }} {bold_rule}"
        return pymupdf.Archive(str(win_fonts)), css_fonts
    return None, ""


def translate_pdf_in_place(
    input_pdf: Path,
    output_pdf: Optional[Path] = None,
    source_lang: str = "en",
    target_lang: str = "uk",
    max_workers: int = 6,
    on_progress: Optional[Callable[[int, int, str], None]] = None,
) -> Path:
    """Translate an English PDF into a layout-preserving Ukrainian PDF (*_UA.pdf)."""
    input_pdf = input_pdf.resolve()
    if output_pdf is None:
        output_pdf = input_pdf.with_name(f"{input_pdf.stem}_UA.pdf")
    else:
        output_pdf = output_pdf.resolve()

    src_doc = pymupdf.open(str(input_pdf))
    total_pages = len(src_doc)
    src_doc.close()

    # Step 1: Extract all pages and gather translatable blocks
    page_blocks: dict[int, list[ExtractedBlock]] = {}
    to_translate: list[tuple[int, ExtractedBlock]] = []
    in_references = False

    for pno in range(1, total_pages + 1):
        ep = extract_page(str(input_pdf), pno)
        page_blocks[pno] = ep.blocks
        for blk in ep.blocks:
            if _REFERENCES_HEADING_RE.match(blk.text.strip()):
                to_translate.append((pno, blk))
                in_references = True
                continue
            if _should_translate(blk, pno, in_references):
                to_translate.append((pno, blk))

    if on_progress:
        on_progress(0, len(to_translate), f"Знайдено {len(to_translate)} текстових блоків на {total_pages} сторінках")

    # Step 2: Translate all unique block texts in parallel (with local cache in translator.py)
    unique_texts = list(dict.fromkeys(blk.text for _, blk in to_translate))
    translations: dict[str, str] = {}

    def _do_tr(txt: str) -> tuple[str, str]:
        res = translate_text(txt, source=source_lang, target=target_lang)
        return txt, (res.translation or txt)

    done = 0
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for orig, tr in pool.map(_do_tr, unique_texts):
            translations[orig] = tr
            done += 1
            if on_progress and (done % 15 == 0 or done == len(unique_texts)):
                on_progress(done, len(unique_texts), f"Перекладено {done}/{len(unique_texts)} блоків")

    # Step 3: Clone PDF, redact original text glyphs cleanly, and insert Ukrainian text in-place
    out_doc = pymupdf.open(str(input_pdf))
    archive, font_css = _pick_font_archive()

    blocks_by_page: dict[int, list[ExtractedBlock]] = {}
    for pno, blk in to_translate:
        blocks_by_page.setdefault(pno, []).append(blk)

    for pno in range(1, total_pages + 1):
        items = blocks_by_page.get(pno)
        if not items:
            continue
        page = out_doc[pno - 1]
        pw = float(page.rect.width)
        ph = float(page.rect.height)
        all_p_blocks = page_blocks[pno]

        # Compute exact pixel rects for each translatable block
        placements: list[tuple[ExtractedBlock, pymupdf.Rect, pymupdf.Rect, str]] = []
        for blk in items:
            tr_text = translations.get(blk.text, "").strip()
            if not tr_text or tr_text == blk.text:
                continue

            x0 = max(2.0, blk.bbox.x0 * pw - 1.0)
            y0 = max(2.0, blk.bbox.y0 * ph - 1.0)
            x1 = min(pw - 2.0, blk.bbox.x1 * pw + 1.5)
            y1 = min(ph - 2.0, blk.bbox.y1 * ph + 1.5)
            redact_rect = pymupdf.Rect(x0, y0, x1, y1)

            # Allow slight downward breathing room for Ukrainian text without hitting any block below
            next_y0 = ph - 18.0
            for other in all_p_blocks:
                if other.index == blk.index:
                    continue
                oy0 = other.bbox.y0 * ph
                ox0 = other.bbox.x0 * pw
                ox1 = other.bbox.x1 * pw
                # Horizontally overlapping block below current block
                if oy0 >= y1 - 1.0 and min(x1, ox1) - max(x0, ox0) > 8.0:
                    next_y0 = min(next_y0, oy0 - 1.5)

            extra_h = max(0.0, min(8.0, next_y0 - y1))
            # For narrow single-line headings, allow slightly wider right margin if nothing sits to the right
            next_x0 = pw - 36.0
            for other in all_p_blocks:
                if other.index == blk.index:
                    continue
                oy0, oy1 = other.bbox.y0 * ph, other.bbox.y1 * ph
                ox0 = other.bbox.x0 * pw
                if ox0 >= x1 - 1.0 and min(y1, oy1) - max(y0, oy0) > 4.0:
                    next_x0 = min(next_x0, ox0 - 3.0)

            insert_x1 = x1
            if blk.kind == "heading":
                insert_x1 = min(next_x0, max(x1, x1 + 45.0))

            insert_rect = pymupdf.Rect(x0, y0, insert_x1, y1 + extra_h)
            placements.append((blk, redact_rect, insert_rect, tr_text))

        # Apply non-destructive text redaction (keeps images, vector boxes, lines, shading intact!)
        for _, redact_rect, _, _ in placements:
            page.add_redact_annot(redact_rect, fill=False)
        page.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_NONE,
            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        )

        # Insert Ukrainian text inside each block's rect with auto-fit
        for blk, _, insert_rect, tr_text in placements:
            font_pt = max(6.8, min(22.0, blk.font_size * 0.96))
            weight = "bold" if (blk.is_bold or blk.kind == "heading") else "normal"
            align = "justify" if (blk.kind == "paragraph" and len(blk.line_rects) >= 3) else "left"
            line_h = "1.18" if font_pt >= 12.0 else "1.24"
            color = "#111111"
            css = (
                f"{font_css} "
                f"body {{ margin:0; padding:0; font-family: UAF, sans-serif; "
                f"font-size:{font_pt:.1f}pt; font-weight:{weight}; color:{color}; "
                f"line-height:{line_h}; text-align:{align}; }}"
            )
            safe_html = f"<div>{html.escape(tr_text)}</div>"
            page.insert_htmlbox(insert_rect, safe_html, css=css, archive=archive)

    try:
        out_doc.subset_fonts()
    except Exception:
        pass
    out_doc.save(str(output_pdf), garbage=3, deflate=True)
    out_doc.close()
    return output_pdf
