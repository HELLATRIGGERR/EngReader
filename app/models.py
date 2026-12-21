from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class NormRect(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float


class TocItem(BaseModel):
    level: int
    title: str
    page: int


class BookInfo(BaseModel):
    id: str
    title: str
    en_filename: str
    ua_filename: Optional[str] = None
    has_ua: bool = False
    en_pages: int
    ua_pages: int = 0
    alignment_mode: Literal["layout", "text_order", "single"] = "single"
    toc: list[TocItem] = Field(default_factory=list)


class SentenceItem(BaseModel):
    index: int
    text: str
    rects: list[NormRect] = Field(default_factory=list)


class AlignedBlock(BaseModel):
    id: str
    kind: Literal["heading", "paragraph", "list", "formula", "caption", "header_footer"] = "paragraph"
    level: int = 0
    en_text: str = ""
    ua_text: str = ""
    en_bbox: Optional[NormRect] = None
    ua_bbox: Optional[NormRect] = None
    en_rects: list[NormRect] = Field(default_factory=list)
    ua_rects: list[NormRect] = Field(default_factory=list)
    en_sentences: list[SentenceItem] = Field(default_factory=list)
    ua_sentences: list[SentenceItem] = Field(default_factory=list)
    confidence: float = 0.0


class PageImageItem(BaseModel):
    index: int
    bbox: NormRect
    url: str


class PageAlignment(BaseModel):
    book_id: str
    en_page: int
    ua_page: Optional[int] = None
    en_width: float
    en_height: float
    ua_width: Optional[float] = None
    ua_height: Optional[float] = None
    alignment_mode: Literal["layout", "text_order", "single"] = "single"
    blocks: list[AlignedBlock] = Field(default_factory=list)
    images: list[PageImageItem] = Field(default_factory=list)


class LocateRequest(BaseModel):
    page: int
    source_lang: Literal["en", "ua"] = "en"
    text: str = ""
    rects: list[NormRect] = Field(default_factory=list)


class LocateResponse(BaseModel):
    found: bool
    target_lang: Literal["en", "ua"]
    target_page: Optional[int] = None
    target_rects: list[NormRect] = Field(default_factory=list)
    target_block_rects: list[NormRect] = Field(default_factory=list)
    source_rects: list[NormRect] = Field(default_factory=list)
    source_sentence: str = ""
    target_sentence: str = ""
    source_paragraph: str = ""
    target_paragraph: str = ""
    block_id: Optional[str] = None
    confidence: float = 0.0
    strategy: str = ""


class TranslateRequest(BaseModel):
    text: str
    source: str = "en"
    target: str = "uk"


class TranslateResponse(BaseModel):
    text: str
    translation: str
    source: str
    target: str
    cached: bool = False
    error: Optional[str] = None


class VocabCreate(BaseModel):
    word: str
    translation: str = ""
    context_en: str = ""
    context_ua: str = ""
    book_id: str = ""
    book_filename: str = ""
    book_title: str = ""
    page: int = 1


class VocabItem(VocabCreate):
    id: str
    created_at: str
    mastered: bool = False


class VocabPatch(BaseModel):
    translation: Optional[str] = None
    mastered: Optional[bool] = None


class ProgressUpdate(BaseModel):
    book_id: str
    page: int
    mode: str = "pdf-parallel"
    filename: str = ""
    title: str = ""


class ProfileImportRequest(BaseModel):
    profile: dict
    merge: bool = True


class MarkdownExportRequest(BaseModel):
    start_page: int
    end_page: int
    style: Literal["interleaved", "table", "en_only"] = "interleaved"


class PairBooksRequest(BaseModel):
    en_filename: str
    ua_filename: Optional[str] = None
