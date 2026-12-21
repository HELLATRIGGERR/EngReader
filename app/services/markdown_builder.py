from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from app.config import EXPORTS_DIR
from app.models import AlignedBlock, PageAlignment


def _format_block_md(text: str, kind: str, level: int) -> str:
    if not text:
        return ""
    if kind == "heading":
        hashes = "#" * max(1, min(4, level or 2))
        return f"{hashes} {text}"
    if kind == "list":
        cleaned = re.sub(r"^[•●▪▫◦\-–—\*]+\s*", "", text).strip()
        return f"- {cleaned}"
    if kind == "formula":
        return f"```\n{text}\n```"
    if kind == "caption":
        return f"*{text}*"
    return text


def build_markdown(
    book_title: str,
    pages: list[PageAlignment],
    style: Literal["interleaved", "table", "en_only"] = "interleaved",
) -> str:
    lines: list[str] = [f"# {book_title}", ""]
    if pages:
        lines.append(f"_Сторінки {pages[0].en_page}–{pages[-1].en_page} · Паралельний експорт (EN / UA)_")
        lines.append("")

    for page in pages:
        lines.append(f"---")
        lines.append(f"<!-- Page {page.en_page} -->")
        lines.append(f"##### Сторінка {page.en_page}")
        lines.append("")

        body_blocks = [b for b in page.blocks if b.kind != "header_footer"]

        if style == "table":
            lines.append("| English | Українська |")
            lines.append("| --- | --- |")
            for blk in body_blocks:
                en_cell = blk.en_text.replace("|", "\\|").replace("\n", " ")
                ua_cell = blk.ua_text.replace("|", "\\|").replace("\n", " ")
                lines.append(f"| {en_cell} | {ua_cell} |")
            lines.append("")
        elif style == "en_only":
            for blk in body_blocks:
                if blk.en_text:
                    lines.append(_format_block_md(blk.en_text, blk.kind, blk.level))
                    lines.append("")
        else:
            # Interleaved: EN block followed by UA blockquote
            for blk in body_blocks:
                if blk.en_text:
                    lines.append(_format_block_md(blk.en_text, blk.kind, blk.level))
                    lines.append("")
                if blk.ua_text:
                    ua_md = _format_block_md(blk.ua_text, blk.kind, blk.level)
                    quoted = "\n".join(f"> {ln}" for ln in ua_md.splitlines())
                    lines.append(quoted)
                    lines.append("")

    return "\n".join(lines).strip() + "\n"


def save_markdown_export(book_title: str, start_page: int, end_page: int, content: str) -> Path:
    safe_name = re.sub(r"[^a-zA-Z0-9а-яА-ЯіІїЇєЄ_-]+", "_", book_title).strip("_")[:60]
    filename = f"{safe_name}_p{start_page}-{end_page}.md"
    out_path = EXPORTS_DIR / filename
    out_path.write_text(content, encoding="utf-8")
    return out_path
