"""Lightweight PDF chunk slicing (fixes 60-108 MB bloat) and per-page SHA-256 JSON cache."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject

from acx_core.paths import page_cache_path

logger = logging.getLogger(__name__)

_PDF_SLICE_STRIP_KEYS = ("/Annots", "/StructParents", "/B", "/Beads")


def _compress_pdf_writer_objects(writer: PdfWriter) -> None:
    """Deduplicates identical objects safely across pypdf 4.x-7.x (keeps ICC color profiles intact)."""
    if not hasattr(writer, "compress_identical_objects"):
        return
    try:
        writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=False)
    except TypeError:
        try:
            writer.compress_identical_objects(remove_identicals=True, remove_orphans=False)
        except Exception:
            logger.debug("compress_identical_objects (legacy signature) failed", exc_info=True)
    except Exception:
        logger.debug("compress_identical_objects failed", exc_info=True)


def write_clean_pdf_slice(reader: PdfReader, page_indices: list[int], out_path: str) -> None:
    """Writes selected PDF pages without cross-book link/structure graphs that bloat chunks to 60-100 MB."""
    writer = PdfWriter()
    for idx in page_indices:
        pg = reader.pages[idx]
        saved = {}
        for key in _PDF_SLICE_STRIP_KEYS:
            if key in pg:
                saved[key] = pg.pop(key)
        try:
            writer.add_page(pg)
        finally:
            for key, val in saved.items():
                pg[NameObject(key)] = val
    _compress_pdf_writer_objects(writer)
    with open(out_path, "wb") as f_out:
        writer.write(f_out)


def compute_pdf_page_hash(page) -> str:
    """Computes a deterministic 24-char SHA-256 hash of a pypdf page's content stream & mediabox."""
    h = hashlib.sha256()
    try:
        mb = tuple(float(v) for v in page.mediabox)
        h.update(repr(mb).encode("ascii"))
    except Exception:
        logger.debug("Hashing page mediabox failed", exc_info=True)
    try:
        contents = page.get_contents()
        if contents is not None:
            data = contents.get_data()
            if data:
                h.update(data)
    except Exception:
        logger.debug("Hashing page content stream failed", exc_info=True)
    try:
        txt = (page.extract_text() or "").encode("utf-8", errors="ignore")
        h.update(txt)
    except Exception:
        logger.debug("Hashing page text failed", exc_info=True)
    return h.hexdigest()[:24]


def load_page_cache(page_hash: str, kind: str = "docling", base_dir: str | None = None) -> dict[str, Any] | None:
    """Loads cached extraction JSON for a single PDF page hash, or None on miss."""
    if not page_hash:
        return None
    path = page_cache_path(page_hash, kind=kind, base_dir=base_dir)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_page_cache(page_hash: str, payload: dict[str, Any], kind: str = "docling", base_dir: str | None = None) -> str:
    """Atomically saves per-page extraction payload under _cache/pages/<hash>_<kind>.json."""
    if not page_hash:
        return ""
    path = page_cache_path(page_hash, kind=kind, base_dir=base_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path
