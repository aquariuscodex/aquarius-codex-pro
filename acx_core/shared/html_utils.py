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


import difflib

_NORM_KEEP_RE = re.compile(
    "[^\\w\\s\u0300-\u036f\u0483-\u0489\u0591-\u05c7\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed"
    "\u0900-\u0963\u0966-\u0dff\u0e00-\u0eff\u0f00-\u0fff\u1000-\u109f\u3099\u309a]"
)


def _normalize_text(text: str) -> str:
    cleaned = _NORM_KEEP_RE.sub(" ", (text or "").lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(
        r"(?<!\w)(?:[a-zA-ZąćęłńóśźżĄĆĘŁŃÓŚŹŻ]\s+){2,}[a-zA-ZąćęłńóśźżĄĆĘŁŃÓŚŹŻ](?!\w)",
        lambda m: m.group(0).replace(" ", ""),
        cleaned,
    )
    return cleaned


_ORDINAL_MAP = {
    "pierwsza": 1, "pierwszy": 1, "pierwsze": 1, "first": 1, "1st": 1,
    "druga": 2, "drugi": 2, "drugie": 2, "second": 2, "2nd": 2,
    "trzecia": 3, "trzeci": 3, "trzecie": 3, "third": 3, "3rd": 3,
    "czwarta": 4, "czwarty": 4, "czwarte": 4, "fourth": 4, "4th": 4,
    "piąta": 5, "piąty": 5, "piąte": 5, "fifth": 5, "5th": 5,
    "szósta": 6, "szósty": 6, "szóste": 6, "sixth": 6, "6th": 6,
    "siódma": 7, "siódmy": 7, "siódme": 7, "seventh": 7, "7th": 7,
    "ósma": 8, "ósmy": 8, "ósme": 8, "eighth": 8, "8th": 8,
    "dziewiąta": 9, "dziewiąty": 9, "dziewiąte": 9, "ninth": 9, "9th": 9,
    "dziesiąta": 10, "dziesiąty": 10, "dziesiąte": 10, "tenth": 10, "10th": 10,
}


def _extract_ordinal_num(norm_text: str) -> int | None:
    for w in (norm_text or "").split():
        if w in _ORDINAL_MAP:
            return _ORDINAL_MAP[w]
    return None


def _strip_leading_chapter_num(norm_text: str) -> str:
    return re.sub(r"^(?:\d+|[ivxlcdm]{1,5})\s+", "", (norm_text or "")).strip()


def _strip_existing_toc_number(title: str) -> str:
    s = (title or "").strip()
    s = re.sub(r"^\s*(?:\d+(?:\.\d+)+\.?|\d+\s*[\.\)\-–—:])\s+", "", s)
    return s.strip()


def _heading_match_score(cand_norm: str, norm_tr: str, norm_orig: str) -> float:
    cand_ord = _extract_ordinal_num(cand_norm)
    ref_ords = {o for o in (_extract_ordinal_num(norm_tr), _extract_ordinal_num(norm_orig)) if o is not None}
    if cand_ord is not None and ref_ords and cand_ord not in ref_ords:
        return 0.0

    cand_stripped = _strip_leading_chapter_num(cand_norm)
    tr_stripped = _strip_leading_chapter_num(norm_tr)
    orig_stripped = _strip_leading_chapter_num(norm_orig)
    best = 0.0
    for c in (cand_norm, cand_stripped):
        if not c:
            continue
        c_words = set(c.split())
        for ref in (norm_tr, tr_stripped, norm_orig, orig_stripped):
            if not ref:
                continue
            ratio = difflib.SequenceMatcher(None, ref, c).ratio()
            if (
                (ref in c or c in ref)
                and min(len(ref), len(c)) >= 4
                and (min(len(ref), len(c)) / max(1, max(len(ref), len(c)))) >= 0.65
            ):
                ratio = max(ratio, 0.85)
            ref_kw = [w for w in ref.split() if len(w) >= 3]
            if len(ref_kw) >= 2 and all(w in c_words for w in ref_kw) and len(c) <= max(65, len(ref) * 4):
                ratio = max(ratio, 0.80)
            if ratio > best:
                best = ratio
    return best


def _strip_running_header_digits(line: str) -> str:
    s = re.sub(r"^\s*\d{1,4}\s*[-–—|]?\s*", "", (line or "").strip())
    s = re.sub(r"\s*[-–—|]?\s*\d{1,4}\s*$", "", s).strip()
    return s


def _are_distinct_numbered_or_titled_items(raw_a: str, raw_b: str) -> bool:
    """Protects consecutive numbered exercises/items from being misclassified as duplicates."""
    ra = (raw_a or "").strip()
    rb = (raw_b or "").strip()
    if not ra or not rb:
        return False
    ma = re.match(r"^\s*(\d{1,3})\s*[\.\)\-–—:]\s+", ra)
    mb = re.match(r"^\s*(\d{1,3})\s*[\.\)\-–—:]\s+", rb)
    if ma and mb and ma.group(1) != mb.group(1):
        return True
    ra_no_num = re.sub(r"^\s*\d{1,3}\s*[\.\)\-–—:]\s*", "", ra)
    rb_no_num = re.sub(r"^\s*\d{1,3}\s*[\.\)\-–—:]\s*", "", rb)
    ha_m = re.match(r"^([^.!?。！？:\n]{6,70})[.!?。！？:]\s+", ra_no_num)
    hb_m = re.match(r"^([^.!?。！？:\n]{6,70})[.!?。！？:]\s+", rb_no_num)
    if ha_m and hb_m:
        ha = _normalize_text(ha_m.group(1))
        hb = _normalize_text(hb_m.group(1))
        if len(ha) >= 6 and len(hb) >= 6 and ha != hb and difflib.SequenceMatcher(None, ha, hb).ratio() < 0.88:
            return True
    return False
