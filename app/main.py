from __future__ import annotations

import mimetypes
from typing import Literal, Optional

mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/javascript", ".js")

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.config import WEB_DIR
from app.models import (
    BookInfo,
    LocateRequest,
    LocateResponse,
    MarkdownExportRequest,
    PageAlignment,
    PairBooksRequest,
    ProfileImportRequest,
    ProgressUpdate,
    TranslateRequest,
    TranslateResponse,
    VocabCreate,
    VocabItem,
    VocabPatch,
)
from app.services.aligner import get_page_alignment, locate_selection
from app.services.library import (
    discover_books,
    get_book,
    list_all_pdf_filenames,
    set_custom_pair,
)
from app.services.markdown_builder import build_markdown, save_markdown_export
from app.services.pdf_extractor import render_image_crop_png
from app.services.translator import translate_text
from app.services.vocab import (
    add_vocab,
    delete_vocab,
    export_profile,
    export_vocab_tsv,
    get_progress,
    import_profile,
    list_vocab,
    resolve_state_for_books,
    save_progress,
    update_vocab,
)

app = FastAPI(title="Parallel PDF & Markdown Reader", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_dev_cache_headers(request, call_next):
    response = await call_next(request)
    path = request.url.path.lower()
    if path.endswith((".js", ".mjs", ".css", ".html")) or path == "/":
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/books")
def api_list_books(refresh: bool = False):
    records = discover_books(force_refresh=refresh)
    return {
        "books": [r.info.model_dump() for r in records],
        "all_pdfs": list_all_pdf_filenames(),
        "state": resolve_state_for_books(records),
    }


@app.post("/api/books/pair")
def api_pair_books(req: PairBooksRequest):
    records = set_custom_pair(req.en_filename, req.ua_filename)
    return {
        "books": [r.info.model_dump() for r in records],
        "all_pdfs": list_all_pdf_filenames(),
    }


@app.get("/api/books/{book_id}/pdf/{lang}")
def api_serve_pdf(book_id: str, lang: Literal["en", "ua"]):
    record = get_book(book_id)
    if not record:
        raise HTTPException(status_code=404, detail="Book not found")
    path = record.en_path if lang == "en" else record.ua_path
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail=f"{lang.upper()} PDF not available for this book")
    return FileResponse(
        path=str(path),
        media_type="application/pdf",
        filename=path.name,
    )


@app.get("/api/books/{book_id}/page/{page}/align", response_model=PageAlignment)
def api_page_align(book_id: str, page: int):
    record = get_book(book_id)
    if not record:
        raise HTTPException(status_code=404, detail="Book not found")
    if page < 1 or page > record.info.en_pages:
        raise HTTPException(status_code=400, detail="Page out of range")

    return get_page_alignment(
        book_id=record.info.id,
        en_path_str=str(record.en_path.resolve()),
        ua_path_str=str(record.ua_path.resolve()) if record.ua_path else None,
        en_pages=record.info.en_pages,
        ua_pages=record.info.ua_pages,
        alignment_mode=record.info.alignment_mode,
        page_num=page,
    )


@app.post("/api/books/{book_id}/locate", response_model=LocateResponse)
def api_locate(book_id: str, req: LocateRequest):
    record = get_book(book_id)
    if not record:
        raise HTTPException(status_code=404, detail="Book not found")

    # Map UA page back to EN page if user selected on UA side
    en_page = req.page
    if req.source_lang == "ua" and record.info.alignment_mode == "text_order" and record.info.ua_pages > 1:
        ratio = (req.page - 1) / max(1, record.info.ua_pages - 1)
        en_page = max(1, min(record.info.en_pages, round(ratio * (record.info.en_pages - 1)) + 1))

    en_page = max(1, min(record.info.en_pages, en_page))
    alignment = get_page_alignment(
        book_id=record.info.id,
        en_path_str=str(record.en_path.resolve()),
        ua_path_str=str(record.ua_path.resolve()) if record.ua_path else None,
        en_pages=record.info.en_pages,
        ua_pages=record.info.ua_pages,
        alignment_mode=record.info.alignment_mode,
        page_num=en_page,
    )
    return locate_selection(alignment, req)


@app.get("/api/books/{book_id}/page/{page}/image/{img_idx}")
def api_page_image(book_id: str, page: int, img_idx: int):
    record = get_book(book_id)
    if not record:
        raise HTTPException(status_code=404, detail="Book not found")
    png = render_image_crop_png(str(record.en_path.resolve()), page, img_idx)
    if png is None:
        raise HTTPException(status_code=404, detail="Image not found")
    return Response(content=png, media_type="image/png")


@app.post("/api/books/{book_id}/export-md")
def api_export_md(book_id: str, req: MarkdownExportRequest):
    record = get_book(book_id)
    if not record:
        raise HTTPException(status_code=404, detail="Book not found")

    start_p = max(1, min(record.info.en_pages, req.start_page))
    end_p = max(start_p, min(record.info.en_pages, req.end_page))
    # Cap single export to 60 pages to stay instant
    end_p = min(end_p, start_p + 59)

    pages: list[PageAlignment] = []
    for p in range(start_p, end_p + 1):
        pages.append(
            get_page_alignment(
                book_id=record.info.id,
                en_path_str=str(record.en_path.resolve()),
                ua_path_str=str(record.ua_path.resolve()) if record.ua_path else None,
                en_pages=record.info.en_pages,
                ua_pages=record.info.ua_pages,
                alignment_mode=record.info.alignment_mode,
                page_num=p,
            )
        )

    md_text = build_markdown(record.info.title, pages, style=req.style)
    out_path = save_markdown_export(record.info.title, start_p, end_p, md_text)
    return {
        "filename": out_path.name,
        "path": str(out_path),
        "pages": f"{start_p}-{end_p}",
        "markdown": md_text,
    }


@app.post("/api/translate", response_model=TranslateResponse)
def api_translate(req: TranslateRequest):
    return translate_text(req.text, source=req.source, target=req.target)


@app.get("/api/vocab", response_model=list[VocabItem])
def api_list_vocab(book_id: Optional[str] = Query(default=None)):
    return list_vocab(book_id)


@app.post("/api/vocab", response_model=VocabItem)
def api_add_vocab(payload: VocabCreate):
    return add_vocab(payload)


@app.patch("/api/vocab/{item_id}", response_model=VocabItem)
def api_update_vocab(item_id: str, patch: VocabPatch):
    updated = update_vocab(item_id, patch)
    if not updated:
        raise HTTPException(status_code=404, detail="Vocab item not found")
    return updated


@app.delete("/api/vocab/{item_id}")
def api_delete_vocab(item_id: str):
    if not delete_vocab(item_id):
        raise HTTPException(status_code=404, detail="Vocab item not found")
    return {"deleted": True}


@app.get("/api/vocab/export.tsv")
def api_export_vocab(book_id: Optional[str] = Query(default=None)):
    tsv = export_vocab_tsv(book_id)
    return PlainTextResponse(
        content=tsv,
        media_type="text/tab-separated-values; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="anki_vocab.tsv"'},
    )


@app.post("/api/progress")
def api_save_progress(payload: ProgressUpdate):
    return save_progress(
        payload.book_id,
        payload.page,
        payload.mode,
        filename=payload.filename,
        title=payload.title,
    )


@app.get("/api/profile/export")
def api_export_profile():
    import json

    data = export_profile()
    return PlainTextResponse(
        content=json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="engreader_profile.json"'},
    )


@app.post("/api/profile/import")
def api_import_profile(req: ProfileImportRequest):
    try:
        return import_profile(req.profile, merge=req.merge)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# Mount frontend static assets
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
