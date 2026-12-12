"""Docling book-level state and picture-map cache helpers."""

from __future__ import annotations

import json
import os
import re
import threading

_DOCLING_STATE = {"timeouts": 0, "formula_off": False, "off": False}
_DOCLING_LOCK = threading.Lock()


def _docling_state_path(chunk_pdf_path: str) -> str:
    base = re.sub(r"_chunk_\d+\.pdf$", "", chunk_pdf_path or "", flags=re.IGNORECASE)
    return base + "_docling_state.json"


def _docling_state_load(chunk_pdf_path: str) -> None:
    if _DOCLING_STATE.get("_loaded"):
        return
    _DOCLING_STATE["_loaded"] = True
    try:
        with open(_docling_state_path(chunk_pdf_path), "r", encoding="utf-8") as fh:
            d = json.load(fh) or {}
        if d.get("formula_off"):
            _DOCLING_STATE["formula_off"] = True
        if d.get("off"):
            _DOCLING_STATE["off"] = True
        if _DOCLING_STATE["off"]:
            print("  ⏭️ Docling wyłączony dla tej książki (zapamiętane z poprzedniej sesji) — układ czyta pypdf.", flush=True)
        elif _DOCLING_STATE["formula_off"]:
            print("  🧪 Docling bez rozpoznawania wzorów dla tej książki (zapamiętane z poprzedniej sesji).", flush=True)
    except Exception:
        pass


def _docling_state_save(chunk_pdf_path: str) -> None:
    try:
        with open(_docling_state_path(chunk_pdf_path), "w", encoding="utf-8") as fh:
            json.dump({"formula_off": _DOCLING_STATE["formula_off"], "off": _DOCLING_STATE["off"]}, fh)
    except Exception:
        pass


def _docling_pics_cache_path(chunk_pdf_path: str, scientific_mode: bool = False) -> str:
    """Path to Docling picture map beside Markdown cache (separate file in scientific mode)."""
    return chunk_pdf_path + (".docling_sci_pics.json" if scientific_mode else ".docling_pics.json")


def load_docling_pics(chunk_pdf_path: str, scientific_mode: bool = False) -> list[dict] | None:
    """List of Docling pictures in Markdown <!-- image --> order: {'page': page_no, 'bbox': [l,t,r,b]}."""
    if not chunk_pdf_path:
        return None
    pth = _docling_pics_cache_path(chunk_pdf_path, scientific_mode=scientific_mode)
    if not os.path.exists(pth):
        return None
    try:
        with open(pth, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list) and all(isinstance(d, dict) for d in data):
            return data
    except Exception:
        pass
    return None
