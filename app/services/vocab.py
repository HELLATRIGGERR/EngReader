from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import LEGACY_STATE_PATH, PROFILE_PATH
from app.models import VocabCreate, VocabItem, VocabPatch


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_state() -> dict[str, Any]:
    return {
        "version": 1,
        "updated_at": _now_iso(),
        "last_book_id": None,
        "last_book_filename": None,
        "last_mode": "pdf-parallel",
        "progress": {},
        "custom_pairs": {},
        "vocab": [],
    }


def _migrate_legacy_if_needed() -> None:
    if not PROFILE_PATH.exists() and LEGACY_STATE_PATH.exists():
        try:
            raw = json.loads(LEGACY_STATE_PATH.read_text(encoding="utf-8"))
            merged = _default_state()
            merged.update(raw)
            merged["version"] = 1
            merged["updated_at"] = _now_iso()
            save_state(merged)
        except Exception:
            pass


def load_state() -> dict[str, Any]:
    _migrate_legacy_if_needed()
    if not PROFILE_PATH.exists():
        state = _default_state()
        save_state(state)
        return state
    try:
        data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        base = _default_state()
        base.update(data)
        return base
    except Exception:
        return _default_state()


def save_state(state: dict[str, Any]) -> None:
    state["version"] = 1
    state["updated_at"] = _now_iso()
    tmp = PROFILE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(PROFILE_PATH)


def list_vocab(book_id: str | None = None) -> list[VocabItem]:
    state = load_state()
    items = [VocabItem(**item) for item in state.get("vocab", [])]
    if book_id:
        items = [i for i in items if i.book_id == book_id]
    return list(reversed(items))


def add_vocab(payload: VocabCreate) -> VocabItem:
    state = load_state()
    vocab_list: list[dict[str, Any]] = state.setdefault("vocab", [])

    norm_word = payload.word.strip().lower()
    for existing in vocab_list:
        same_book = (
            (payload.book_filename and existing.get("book_filename") == payload.book_filename)
            or existing.get("book_id") == payload.book_id
        )
        if existing.get("word", "").strip().lower() == norm_word and same_book:
            if payload.translation:
                existing["translation"] = payload.translation
            if payload.context_en:
                existing["context_en"] = payload.context_en
            if payload.context_ua:
                existing["context_ua"] = payload.context_ua
            if payload.book_filename:
                existing["book_filename"] = payload.book_filename
            save_state(state)
            return VocabItem(**existing)

    item = VocabItem(
        id=uuid.uuid4().hex[:10],
        word=payload.word.strip(),
        translation=payload.translation.strip(),
        context_en=payload.context_en.strip(),
        context_ua=payload.context_ua.strip(),
        book_id=payload.book_id,
        book_filename=payload.book_filename,
        book_title=payload.book_title,
        page=payload.page,
        created_at=_now_iso(),
        mastered=False,
    )
    vocab_list.append(item.model_dump())
    save_state(state)
    return item


def update_vocab(item_id: str, patch: VocabPatch) -> VocabItem | None:
    state = load_state()
    for item in state.get("vocab", []):
        if item["id"] == item_id:
            if patch.translation is not None:
                item["translation"] = patch.translation
            if patch.mastered is not None:
                item["mastered"] = patch.mastered
            save_state(state)
            return VocabItem(**item)
    return None


def delete_vocab(item_id: str) -> bool:
    state = load_state()
    before = len(state.get("vocab", []))
    state["vocab"] = [i for i in state.get("vocab", []) if i["id"] != item_id]
    if len(state["vocab"]) != before:
        save_state(state)
        return True
    return False


def export_vocab_tsv(book_id: str | None = None) -> str:
    items = list_vocab(book_id)
    lines: list[str] = []
    for item in items:
        front = item.word.replace("\t", " ").replace("\n", " ")
        back = item.translation.replace("\t", " ").replace("\n", " ")
        ctx_parts = []
        if item.context_en:
            ctx_parts.append(item.context_en)
        if item.context_ua:
            ctx_parts.append(item.context_ua)
        ctx = " — ".join(ctx_parts).replace("\t", " ").replace("\n", " ")
        tag = f"parallel-reader page-{item.page}"
        lines.append(f"{front}\t{back}\t{ctx}\t{tag}")
    return "\n".join(lines)


def save_progress(
    book_id: str,
    page: int,
    mode: str,
    filename: str = "",
    title: str = "",
) -> dict[str, Any]:
    state = load_state()
    state["last_book_id"] = book_id
    if filename:
        state["last_book_filename"] = filename
    state["last_mode"] = mode

    entry: dict[str, Any] = {
        "page": page,
        "mode": mode,
        "updated_at": _now_iso(),
    }
    if filename:
        entry["filename"] = filename
    if title:
        entry["title"] = title

    state.setdefault("progress", {})[book_id] = entry
    save_state(state)
    return entry


def get_progress() -> dict[str, Any]:
    state = load_state()
    return {
        "last_book_id": state.get("last_book_id"),
        "last_book_filename": state.get("last_book_filename"),
        "last_mode": state.get("last_mode", "pdf-parallel"),
        "progress": state.get("progress", {}),
        "profile_file": PROFILE_PATH.name,
    }


def resolve_state_for_books(books: list[Any]) -> dict[str, Any]:
    """Resolve saved progress & last_book_id by both book_id AND filename (cross-PC safe!)."""
    raw = get_progress()
    progress: dict[str, Any] = dict(raw.get("progress", {}))

    # Index saved progress by filename for cross-PC path resilience
    by_filename: dict[str, dict[str, Any]] = {}
    for entry in progress.values():
        fn = entry.get("filename")
        if fn:
            by_filename[fn] = entry

    resolved_progress: dict[str, Any] = dict(progress)
    id_by_filename: dict[str, str] = {}
    for rec in books:
        info = rec.info
        id_by_filename[info.en_filename] = info.id
        if info.id not in resolved_progress and info.en_filename in by_filename:
            resolved_progress[info.id] = by_filename[info.en_filename]

    last_book_id = raw.get("last_book_id")
    last_book_fn = raw.get("last_book_filename")
    known_ids = {rec.info.id for rec in books}
    if last_book_id not in known_ids and last_book_fn in id_by_filename:
        last_book_id = id_by_filename[last_book_fn]

    return {
        "last_book_id": last_book_id,
        "last_book_filename": last_book_fn,
        "last_mode": raw.get("last_mode", "pdf-parallel"),
        "progress": resolved_progress,
        "profile_file": PROFILE_PATH.name,
    }


def export_profile() -> dict[str, Any]:
    return load_state()


def import_profile(incoming: dict[str, Any], merge: bool = True) -> dict[str, Any]:
    if not isinstance(incoming, dict):
        raise ValueError("Invalid profile JSON")

    if not merge:
        fresh = _default_state()
        for key in ("last_book_id", "last_book_filename", "last_mode", "progress", "custom_pairs", "vocab"):
            if key in incoming:
                fresh[key] = incoming[key]
        save_state(fresh)
        return {
            "imported_vocab": len(fresh.get("vocab", [])),
            "imported_books": len(fresh.get("progress", {})),
        }

    current = load_state()

    # Merge vocab deduplicating by (word.lower(), book_filename or book_id)
    cur_vocab: list[dict[str, Any]] = current.setdefault("vocab", [])
    index_map: dict[tuple[str, str], dict[str, Any]] = {}
    for item in cur_vocab:
        k = (item.get("word", "").strip().lower(), item.get("book_filename") or item.get("book_id") or "")
        index_map[k] = item

    added_vocab = 0
    for inc in incoming.get("vocab", []) or []:
        word = str(inc.get("word", "")).strip()
        if not word:
            continue
        k = (word.lower(), inc.get("book_filename") or inc.get("book_id") or "")
        if k in index_map:
            existing = index_map[k]
            if inc.get("mastered"):
                existing["mastered"] = True
            if not existing.get("translation") and inc.get("translation"):
                existing["translation"] = inc["translation"]
            if not existing.get("book_filename") and inc.get("book_filename"):
                existing["book_filename"] = inc["book_filename"]
        else:
            item = {
                "id": inc.get("id") or uuid.uuid4().hex[:10],
                "word": word,
                "translation": str(inc.get("translation", "")).strip(),
                "context_en": str(inc.get("context_en", "")).strip(),
                "context_ua": str(inc.get("context_ua", "")).strip(),
                "book_id": str(inc.get("book_id", "")),
                "book_filename": str(inc.get("book_filename", "")),
                "book_title": str(inc.get("book_title", "")),
                "page": int(inc.get("page", 1) or 1),
                "created_at": str(inc.get("created_at") or _now_iso()),
                "mastered": bool(inc.get("mastered", False)),
            }
            cur_vocab.append(item)
            index_map[k] = item
            added_vocab += 1

    # Merge progress (imported entry wins if newer or if book had no progress yet)
    cur_prog: dict[str, Any] = current.setdefault("progress", {})
    updated_books = 0
    for bid, entry in (incoming.get("progress") or {}).items():
        if not isinstance(entry, dict) or "page" not in entry:
            continue
        existing = cur_prog.get(bid)
        if not existing or str(entry.get("updated_at", "")) >= str(existing.get("updated_at", "")):
            cur_prog[bid] = entry
            updated_books += 1

    # Merge custom pairs
    cur_pairs = current.setdefault("custom_pairs", {})
    for en_fn, ua_fn in (incoming.get("custom_pairs") or {}).items():
        cur_pairs[en_fn] = ua_fn

    if incoming.get("last_book_id"):
        current["last_book_id"] = incoming["last_book_id"]
    if incoming.get("last_book_filename"):
        current["last_book_filename"] = incoming["last_book_filename"]
    if incoming.get("last_mode"):
        current["last_mode"] = incoming["last_mode"]

    save_state(current)
    return {
        "added_vocab": added_vocab,
        "total_vocab": len(cur_vocab),
        "updated_books": updated_books,
    }
