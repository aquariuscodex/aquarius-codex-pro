"""Shared HTML extraction, visible-text helpers and text normalization."""

from __future__ import annotations

import json
import re
from bs4 import BeautifulSoup

from acx_core.shared.latex import _escape_latex_in_json_text, _reader_text

_ZW_CHARS_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


def extract_visible_body_soup(raw_html: str) -> BeautifulSoup:
    """Returns BeautifulSoup of visible <body> content without <head>, <style>, <script>, reader bar, etc."""
    soup = BeautifulSoup(raw_html or "", "html.parser")
    for bad in soup.find_all(["head", "style", "script", "noscript", "title", "meta", "link"]):
        bad.decompose()
    for bar in soup.find_all("div", class_="acx-reader-bar"):
        bar.decompose()
    if soup.body is not None:
        return BeautifulSoup(soup.body.decode_contents(), "html.parser")
    return soup


def extract_visible_body_text(soup: BeautifulSoup) -> str:
    """Extracts plain book text (if raw DocuTranslate JSON leaked, counts only 'output' fields)."""
    plain = soup.get_text(" ", strip=True)
    if '"output":' in plain:
        parts: list[str] = []
        for m in re.finditer(r'"output"\s*:\s*"((?:[^"\\]|\\.)*)"', plain, flags=re.DOTALL):
            raw_v = _escape_latex_in_json_text(m.group(1))
            try:
                parts.append(json.loads(f'"{raw_v}"'))
            except Exception:
                parts.append(raw_v.replace("\\n", " ").replace('\\"', '"'))
        if parts:
            non_json = re.sub(r"\[\s*\{.*?\}\s*\]", " ", plain, flags=re.DOTALL).strip()
            combined = (non_json + " " + " ".join(parts)).strip()
            return re.sub(r"\s+", " ", combined).strip()
    return re.sub(r"\s+", " ", plain).strip()


def strip_zero_width_text(tag) -> str:
    """Plain text of an HTML tag stripped of zero-width fingerprint characters."""
    return _ZW_CHARS_RE.sub("", tag.get_text(" ", strip=True)).strip()


def _vis_text(tag) -> str:
    """Reader-visible text of an HTML tag (without zero-width chars, LaTeX converted to Unicode)."""
    return _reader_text(strip_zero_width_text(tag))


def normalize_text(text: str) -> str:
    """Lowercases and collapses punctuation/whitespace to single spaces."""
    s = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def strip_leading_num(norm_text: str) -> str:
    """Removes leading Arabic or Roman chapter numbers from normalized text."""
    return re.sub(r"^(?:\d+(?:\s+\d+)*|[ivxlcdm]{1,5})\s+", "", (norm_text or "").strip()).strip()


def _clean_toc_title(title: str) -> str:
    """Strips dot-leaders, trailing page digits and leading bullets from TOC entries."""
    t = re.sub(r"[\.\s·•…_]{3,}\d{0,4}\s*$", "", str(title).strip())
    t = re.sub(r"^\s*[-–—•·]\s+", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    t = re.sub(r"^(\d+(?:\.\d+)*)([A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])", r"\1 \2", t)
    return t or str(title).strip()
