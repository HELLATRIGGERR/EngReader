from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from app.models import (
    AlignedBlock,
    LocateRequest,
    LocateResponse,
    NormRect,
    PageAlignment,
    PageImageItem,
    SentenceItem,
)
from app.services.pdf_extractor import ExtractedBlock, ExtractedPage, extract_page

_NUM_ANCHOR_RE = re.compile(r"\b\d+(?:\.\d+)*\b")


def _extract_anchors(text: str) -> set[str]:
    return set(_NUM_ANCHOR_RE.findall(text))


def _interval_iou(a0: float, a1: float, b0: float, b1: float) -> float:
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    union = max(a1, b1) - min(a0, b0)
    if union <= 1e-6:
        return 0.0
    return inter / union


def _rect_overlap_area(a: NormRect, b: NormRect) -> float:
    dx = max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))
    dy = max(0.0, min(a.y1, b.y1) - max(a.y0, b.y0))
    return dx * dy


def _rect_area(r: NormRect) -> float:
    return max(0.0, r.x1 - r.x0) * max(0.0, r.y1 - r.y0)


def _block_pair_score(eb: ExtractedBlock, ub: ExtractedBlock, e_rank: float, u_rank: float) -> float:
    """Compute geometric + structural affinity score between an EN block and UA block on same page."""
    y_iou = _interval_iou(eb.bbox.y0, eb.bbox.y1, ub.bbox.y0, ub.bbox.y1)
    x_iou = _interval_iou(eb.bbox.x0, eb.bbox.x1, ub.bbox.x0, ub.bbox.x1)

    e_yc = 0.5 * (eb.bbox.y0 + eb.bbox.y1)
    u_yc = 0.5 * (ub.bbox.y0 + ub.bbox.y1)
    dy = abs(e_yc - u_yc)
    y_prox = math.exp(-dy / 0.075)

    # Top-edge alignment is especially stable for translated PDFs
    dy_top = abs(eb.bbox.y0 - ub.bbox.y0)
    top_prox = math.exp(-dy_top / 0.055)

    # Horizontal column compatibility
    x_min_span = min(max(1e-4, eb.bbox.x1 - eb.bbox.x0), max(1e-4, ub.bbox.x1 - ub.bbox.x0))
    x_overlap_ratio = max(0.0, min(eb.bbox.x1, ub.bbox.x1) - max(eb.bbox.x0, ub.bbox.x0)) / x_min_span
    if x_overlap_ratio < 0.08:
        return 0.0

    # Numeric anchor bonus (section numbers, years, equation numbers, table numbers)
    e_nums = _extract_anchors(eb.text)
    u_nums = _extract_anchors(ub.text)
    anchor_bonus = 0.0
    if e_nums and u_nums:
        shared = len(e_nums & u_nums)
        anchor_bonus = 0.25 * (shared / max(len(e_nums), len(u_nums)))

    # Relative reading order consistency
    order_sim = math.exp(-abs(e_rank - u_rank) / 0.35)

    # Length ratio sanity (UA translations are usually ~0.7x to 1.6x EN char length)
    len_ratio = (len(ub.text) + 10) / (len(eb.text) + 10)
    len_sim = math.exp(-abs(math.log(max(0.15, min(6.0, len_ratio)))) / 1.1)

    kind_bonus = 0.12 if eb.kind == ub.kind else (-0.15 if (eb.kind == "header_footer") != (ub.kind == "header_footer") else 0.0)

    score = (
        0.34 * y_iou
        + 0.22 * top_prox
        + 0.14 * y_prox
        + 0.10 * max(x_iou, x_overlap_ratio * 0.8)
        + 0.10 * order_sim
        + 0.10 * len_sim
        + anchor_bonus
        + kind_bonus
    )
    return max(0.0, min(1.0, score))


def _align_layout_pages(book_id: str, en_page: ExtractedPage, ua_page: ExtractedPage) -> PageAlignment:
    en_blocks = en_page.blocks
    ua_blocks = ua_page.blocks

    n_en = max(1, len(en_blocks))
    n_ua = max(1, len(ua_blocks))

    # Build candidate pairs sorted by score descending
    candidates: list[tuple[float, int, int]] = []
    for i, eb in enumerate(en_blocks):
        e_rank = i / n_en
        for j, ub in enumerate(ua_blocks):
            u_rank = j / n_ua
            s = _block_pair_score(eb, ub, e_rank, u_rank)
            if s >= 0.28:
                candidates.append((s, i, j))

    candidates.sort(key=lambda item: item[0], reverse=True)

    matched_en: dict[int, tuple[int, float]] = {}
    used_ua: set[int] = set()

    for score, i, j in candidates:
        if i in matched_en or j in used_ua:
            continue
        matched_en[i] = (j, score)
        used_ua.add(j)

    aligned: list[AlignedBlock] = []
    for i, eb in enumerate(en_blocks):
        if i in matched_en:
            j, score = matched_en[i]
            ub = ua_blocks[j]
            aligned.append(
                AlignedBlock(
                    id=f"p{en_page.page_num}_b{i}",
                    kind=eb.kind,
                    level=eb.level,
                    en_text=eb.text,
                    ua_text=ub.text,
                    en_bbox=eb.bbox,
                    ua_bbox=ub.bbox,
                    en_rects=eb.line_rects,
                    ua_rects=ub.line_rects,
                    en_sentences=eb.sentences,
                    ua_sentences=ub.sentences,
                    confidence=round(score, 3),
                )
            )
        else:
            aligned.append(
                AlignedBlock(
                    id=f"p{en_page.page_num}_b{i}",
                    kind=eb.kind,
                    level=eb.level,
                    en_text=eb.text,
                    ua_text="",
                    en_bbox=eb.bbox,
                    ua_bbox=None,
                    en_rects=eb.line_rects,
                    ua_rects=[],
                    en_sentences=eb.sentences,
                    ua_sentences=[],
                    confidence=0.0,
                )
            )

    # Append any unmatched UA-only blocks (sorted into reading order by y0)
    for j, ub in enumerate(ua_blocks):
        if j not in used_ua and ub.kind != "header_footer":
            aligned.append(
                AlignedBlock(
                    id=f"p{en_page.page_num}_ua{j}",
                    kind=ub.kind,
                    level=ub.level,
                    en_text="",
                    ua_text=ub.text,
                    en_bbox=None,
                    ua_bbox=ub.bbox,
                    en_rects=[],
                    ua_rects=ub.line_rects,
                    en_sentences=[],
                    ua_sentences=ub.sentences,
                    confidence=0.0,
                )
            )

    aligned.sort(
        key=lambda b: (
            round((b.en_bbox.y0 if b.en_bbox else (b.ua_bbox.y0 if b.ua_bbox else 1.0)), 3),
            round((b.en_bbox.x0 if b.en_bbox else (b.ua_bbox.x0 if b.ua_bbox else 0.0)), 3),
        )
    )

    images = [
        PageImageItem(
            index=img.index,
            bbox=img.bbox,
            url=f"/api/books/{book_id}/page/{en_page.page_num}/image/{img.index}",
        )
        for img in en_page.images
    ]

    return PageAlignment(
        book_id=book_id,
        en_page=en_page.page_num,
        ua_page=ua_page.page_num,
        en_width=en_page.width,
        en_height=en_page.height,
        ua_width=ua_page.width,
        ua_height=ua_page.height,
        alignment_mode="layout",
        blocks=aligned,
        images=images,
    )


def _align_text_order_pages(book_id: str, en_page: ExtractedPage, ua_page: ExtractedPage) -> PageAlignment:
    """Fallback alignment when EN and UA have different page counts/editions."""
    en_body = [b for b in en_page.blocks if b.kind != "header_footer"]
    ua_body = [b for b in ua_page.blocks if b.kind != "header_footer"]

    aligned: list[AlignedBlock] = []
    n_en = max(1, len(en_body))
    n_ua = len(ua_body)

    for i, eb in enumerate(en_body):
        ub = None
        conf = 0.0
        if n_ua > 0:
            # First check numeric anchor match across UA blocks
            e_nums = _extract_anchors(eb.text)
            best_j = min(n_ua - 1, round(i * (n_ua - 1) / max(1, n_en - 1))) if n_en > 1 else 0
            best_score = 0.4
            if e_nums:
                for j, cand in enumerate(ua_body):
                    u_nums = _extract_anchors(cand.text)
                    if u_nums:
                        shared = len(e_nums & u_nums) / max(len(e_nums), len(u_nums))
                        pos_sim = 1.0 - abs((i / n_en) - (j / n_ua))
                        sc = 0.65 * shared + 0.35 * pos_sim
                        if sc > best_score:
                            best_score = sc
                            best_j = j
            ub = ua_body[best_j]
            conf = round(best_score, 3)

        aligned.append(
            AlignedBlock(
                id=f"p{en_page.page_num}_b{i}",
                kind=eb.kind,
                level=eb.level,
                en_text=eb.text,
                ua_text=ub.text if ub else "",
                en_bbox=eb.bbox,
                ua_bbox=ub.bbox if ub else None,
                en_rects=eb.line_rects,
                ua_rects=ub.line_rects if ub else [],
                en_sentences=eb.sentences,
                ua_sentences=ub.sentences if ub else [],
                confidence=conf,
            )
        )

    images = [
        PageImageItem(
            index=img.index,
            bbox=img.bbox,
            url=f"/api/books/{book_id}/page/{en_page.page_num}/image/{img.index}",
        )
        for img in en_page.images
    ]

    return PageAlignment(
        book_id=book_id,
        en_page=en_page.page_num,
        ua_page=ua_page.page_num,
        en_width=en_page.width,
        en_height=en_page.height,
        ua_width=ua_page.width,
        ua_height=ua_page.height,
        alignment_mode="text_order",
        blocks=aligned,
        images=images,
    )


def _single_page_alignment(book_id: str, en_page: ExtractedPage) -> PageAlignment:
    aligned = [
        AlignedBlock(
            id=f"p{en_page.page_num}_b{i}",
            kind=eb.kind,
            level=eb.level,
            en_text=eb.text,
            ua_text="",
            en_bbox=eb.bbox,
            ua_bbox=None,
            en_rects=eb.line_rects,
            ua_rects=[],
            en_sentences=eb.sentences,
            ua_sentences=[],
            confidence=0.0,
        )
        for i, eb in enumerate(en_page.blocks)
    ]
    images = [
        PageImageItem(
            index=img.index,
            bbox=img.bbox,
            url=f"/api/books/{book_id}/page/{en_page.page_num}/image/{img.index}",
        )
        for img in en_page.images
    ]
    return PageAlignment(
        book_id=book_id,
        en_page=en_page.page_num,
        ua_page=None,
        en_width=en_page.width,
        en_height=en_page.height,
        alignment_mode="single",
        blocks=aligned,
        images=images,
    )


@lru_cache(maxsize=64)
def get_page_alignment(
    book_id: str,
    en_path_str: str,
    ua_path_str: str | None,
    en_pages: int,
    ua_pages: int,
    alignment_mode: str,
    page_num: int,
) -> PageAlignment:
    en_ep = extract_page(en_path_str, page_num)
    if not ua_path_str or alignment_mode == "single":
        return _single_page_alignment(book_id, en_ep)

    if alignment_mode == "layout":
        ua_page_num = max(1, min(ua_pages, page_num))
        ua_ep = extract_page(ua_path_str, ua_page_num)
        return _align_layout_pages(book_id, en_ep, ua_ep)

    # Fallback text_order proportional page mapping
    ratio = (page_num - 1) / max(1, en_pages - 1)
    ua_page_num = max(1, min(ua_pages, round(ratio * (ua_pages - 1)) + 1))
    ua_ep = extract_page(ua_path_str, ua_page_num)
    return _align_text_order_pages(book_id, en_ep, ua_ep)


def _normalize_search(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _map_sentence_indices(
    src_sents: list[SentenceItem],
    tgt_sents: list[SentenceItem],
    hit_indices: list[int],
) -> list[int]:
    """Map selected source sentence indices to corresponding target sentence indices."""
    if not tgt_sents:
        return []
    if not src_sents or not hit_indices:
        return list(range(len(tgt_sents)))

    # Fast exact path when paragraph has identical sentence count in EN and UA
    if len(src_sents) == len(tgt_sents):
        return sorted(set(i for i in hit_indices if 0 <= i < len(tgt_sents)))

    # Proportional character-offset mapping (Gale-Church-style)
    src_lens = [max(1, len(s.text)) for s in src_sents]
    tgt_lens = [max(1, len(s.text)) for s in tgt_sents]
    src_total = sum(src_lens)
    tgt_total = sum(tgt_lens)

    first_idx = min(hit_indices)
    last_idx = max(hit_indices)
    r_start = sum(src_lens[:first_idx]) / src_total
    r_end = sum(src_lens[: last_idx + 1]) / src_total

    mapped: list[int] = []
    acc = 0.0
    for j, tlen in enumerate(tgt_lens):
        t_start = acc / tgt_total
        t_end = (acc + tlen) / tgt_total
        acc += tlen
        # Check overlap with [r_start, r_end]
        overlap = min(r_end, t_end) - max(r_start, t_start)
        if overlap > 0.25 * min(t_end - t_start, r_end - r_start):
            mapped.append(j)

    if not mapped:
        mid = 0.5 * (r_start + r_end)
        best_j = min(
            range(len(tgt_sents)),
            key=lambda j: abs(((sum(tgt_lens[:j]) + 0.5 * tgt_lens[j]) / tgt_total) - mid),
        )
        mapped = [best_j]

    return mapped


def locate_selection(alignment: PageAlignment, req: LocateRequest) -> LocateResponse:
    target_lang = "ua" if req.source_lang == "en" else "en"
    target_page = alignment.ua_page if target_lang == "ua" else alignment.en_page

    query_norm = _normalize_search(req.text)
    query_words = set(re.findall(r"[\w']{3,}", query_norm))

    scored_blocks: list[tuple[float, AlignedBlock]] = []
    for blk in alignment.blocks:
        src_bbox = blk.en_bbox if req.source_lang == "en" else blk.ua_bbox
        src_text = blk.en_text if req.source_lang == "en" else blk.ua_text
        if not src_text and not src_bbox:
            continue

        geo_score = 0.0
        if req.rects and src_bbox:
            total_sel_area = sum(_rect_area(r) for r in req.rects)
            if total_sel_area > 1e-7:
                overlap = sum(_rect_overlap_area(r, src_bbox) for r in req.rects)
                geo_score = min(1.0, overlap / total_sel_area)
            else:
                # Fallback: check vertical center proximity
                sel_yc = sum(0.5 * (r.y0 + r.y1) for r in req.rects) / len(req.rects)
                if src_bbox.y0 - 0.015 <= sel_yc <= src_bbox.y1 + 0.015:
                    geo_score = 0.8

        text_score = 0.0
        src_norm = _normalize_search(src_text)
        if query_norm and src_norm:
            if query_norm in src_norm:
                text_score = 1.0
            elif len(query_norm) >= 12 and src_norm in query_norm:
                text_score = 0.9
            elif query_words:
                bw = set(re.findall(r"[\w']{3,}", src_norm))
                if bw:
                    text_score = len(query_words & bw) / len(query_words)

        combined = (0.65 * geo_score + 0.35 * text_score) if req.rects else text_score
        if combined >= 0.18:
            scored_blocks.append((combined, blk))

    if not scored_blocks:
        return LocateResponse(
            found=False,
            target_lang=target_lang,
            target_page=target_page,
            strategy=alignment.alignment_mode,
        )

    scored_blocks.sort(key=lambda item: item[0], reverse=True)
    # Include the top block, plus any additional blocks with high geometric overlap (multi-paragraph selection)
    top_score, primary = scored_blocks[0]
    selected_blocks = [primary]
    for sc, blk in scored_blocks[1:]:
        if sc >= 0.45 and blk.id != primary.id:
            selected_blocks.append(blk)

    # Sort selected blocks in reading order
    selected_blocks.sort(
        key=lambda b: (b.en_bbox.y0 if (req.source_lang == "en" and b.en_bbox) else (b.ua_bbox.y0 if b.ua_bbox else 0.0))
    )

    all_target_rects: list[NormRect] = []
    all_target_block_rects: list[NormRect] = []
    all_source_rects: list[NormRect] = []
    src_sent_texts: list[str] = []
    tgt_sent_texts: list[str] = []
    src_paras: list[str] = []
    tgt_paras: list[str] = []

    for blk in selected_blocks:
        src_sents = blk.en_sentences if req.source_lang == "en" else blk.ua_sentences
        tgt_sents = blk.ua_sentences if req.source_lang == "en" else blk.en_sentences
        src_text = blk.en_text if req.source_lang == "en" else blk.ua_text
        tgt_text = blk.ua_text if req.source_lang == "en" else blk.en_text
        tgt_bbox = blk.ua_bbox if req.source_lang == "en" else blk.en_bbox
        tgt_rects_full = blk.ua_rects if req.source_lang == "en" else blk.en_rects

        if src_text:
            src_paras.append(src_text)
        if tgt_text:
            tgt_paras.append(tgt_text)
        if tgt_bbox:
            all_target_block_rects.append(tgt_bbox)

        # Find which source sentence(s) were hit
        hit_src_indices: list[int] = []
        if src_sents:
            for s in src_sents:
                s_hit = False
                # Check geometric overlap against sentence line rects
                if req.rects and s.rects:
                    for sr in req.rects:
                        sr_area = max(1e-7, _rect_area(sr))
                        for lr in s.rects:
                            if _rect_overlap_area(sr, lr) / sr_area > 0.15:
                                s_hit = True
                                break
                        if s_hit:
                            break
                # Also check direct substring match when single short phrase selected
                if not s_hit and query_norm and len(query_norm) >= 4:
                    sn = _normalize_search(s.text)
                    if query_norm in sn or (len(sn) >= 12 and sn in query_norm):
                        s_hit = True
                if s_hit:
                    hit_src_indices.append(s.index)

        if not hit_src_indices and src_sents:
            hit_src_indices = [s.index for s in src_sents]

        for idx in hit_src_indices:
            if 0 <= idx < len(src_sents):
                src_sent_texts.append(src_sents[idx].text)
                all_source_rects.extend(src_sents[idx].rects)

        mapped_tgt_indices = _map_sentence_indices(src_sents, tgt_sents, hit_src_indices)
        if mapped_tgt_indices and tgt_sents:
            for idx in mapped_tgt_indices:
                tgt_sent_texts.append(tgt_sents[idx].text)
                all_target_rects.extend(tgt_sents[idx].rects)
        elif tgt_rects_full:
            all_target_rects.extend(tgt_rects_full)
            if tgt_text:
                tgt_sent_texts.append(tgt_text)

    found_target = bool(all_target_rects or tgt_paras)
    return LocateResponse(
        found=found_target,
        target_lang=target_lang,
        target_page=target_page,
        target_rects=all_target_rects,
        target_block_rects=all_target_block_rects,
        source_rects=all_source_rects,
        source_sentence=" ".join(src_sent_texts).strip(),
        target_sentence=" ".join(tgt_sent_texts).strip(),
        source_paragraph="\n\n".join(src_paras).strip(),
        target_paragraph="\n\n".join(tgt_paras).strip(),
        block_id=primary.id,
        confidence=round(min(1.0, primary.confidence if primary.confidence > 0 else top_score), 3),
        strategy=alignment.alignment_mode,
    )
