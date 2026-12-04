import argparse
import difflib
import hashlib
import json
import logging
import math
import os
import re
import shutil
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from bs4 import BeautifulSoup, Tag
from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)

LANG_STOPWORDS = {
    "pl": {
        "nie", "się", "jest", "że", "jak", "ale", "tylko", "przez", "jego",
        "jej", "tym", "tego", "który", "która", "będzie", "może", "już",
        "gdy", "oraz", "dla", "jestem", "był", "była", "było", "mnie",
    },
    "en": {
        "the", "and", "that", "with", "for", "this", "from", "have", "were",
        "their", "which", "would", "there", "about", "into", "they", "been",
    },
    "pt": {
        "que", "não", "para", "com", "uma", "por", "mais", "como", "mas",
        "dos", "das", "pelo", "pela", "seu", "sua", "entre", "ainda", "também",
        "entretanto", "porém", "você", "senhora", "nosso", "nossa", "estava",
    },
}

PT_UNIQUE_MARKERS = {
    "não", "também", "entretanto", "porém", "você", "vocês", "senhora",
    "então", "assim", "muito", "todos", "todas", "pelos", "pelas", "ainda",
    "através", "conosco", "coração", "atenção", "emoção", "razão", "irmão",
}

ARTIFACT_HTML_RE = re.compile(
    r"(?:(?<!<)\b(?:paragraph|\.p)>|</?(?:DRAFT_HTML|SOURCE_TEXT|GLOSSARY_UPDATES)>)",
    flags=re.IGNORECASE,
)

THINK_LEAK_RE = re.compile(
    r"(?:</?(?:think|thought)>|<\|thought\|>|\b(?:Here is the corrected HTML|Here is the translated|Certainly! Here is|Oto poprawiony|Oto przetłumaczony)\b)",
    flags=re.IGNORECASE,
)

ARTIFACT_LATEX_RE = re.compile(
    r"\$\s*\\(?:hat|acute|tilde|prime)\s*\{|\^\{\s*(?:\\prime\s*){1,2}\s*\}",
    flags=re.IGNORECASE,
)

UNTRANSLATED_LABELS_RE = re.compile(
    r"\b(?:Psicografada|Psicografado|Ditada\s+pel[oa]|Ditado\s+pel[oa]|"
    r"Federação\s+Espírita|Versão\s+digitalizada)\b",
    flags=re.IGNORECASE,
)

GLUED_CAMEL_RE = re.compile(
    r"(?<![A-ZĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż])[a-ząćęłńóśźż]{2,}[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]{2,}"
)

CAMEL_WHITELIST = {
    "iphone", "ipad", "ipod", "icloud", "imac", "ebay", "youtube", "paypal",
    "javascript", "typescript", "chatgpt", "openai", "github", "gitlab",
    "macbook", "playstation", "powerpoint", "onedrive", "sharepoint",
    "whatsapp", "tiktok", "linkedin", "wordpress", "latex", "mathml",
    "pypdf", "docling", "libreoffice", "bricscad", "capcut", "wechat",
    "alipay", "surfshark", "tailscale", "handbrake", "makemkv", "mcdonald",
    "mcdonalds", "macallister", "deinkarnacja",
}

TOC_HEADER_RE = re.compile(
    r"\b(table of contents|contents|spis treści|spis rozdziałów|inhalt|inhaltsverzeichnis|sommaire|"
    r"table des matières|sumário|índice|indice|содержание|оглавление|obsah|cuprins|"
    r"tartalomjegyzék|içindekiler|зміст|目录|目次|목차)\b",
    flags=re.IGNORECASE,
)

GLUED_TRAILING_TOC_HDR_RE = re.compile(
    r"(\s+(?:table of contents|contents|spis treści|spis rozdziałów|inhalt|inhaltsverzeichnis|sommaire|"
    r"table des matières|sumário|índice|indice|содержание|оглавление|obsah|cuprins|目录|目次|목차)\s*:?\s*)$",
    flags=re.IGNORECASE,
)

COPYRIGHT_LINE_RE = re.compile(
    r"(?:copyright|prawa\s+autorskie)\s*(?:©|\(c\))?\s*[^\n]{2,55}?\b(?:19|20)\d{2}\b(?:\s*\d{1,4})?",
    flags=re.IGNORECASE,
)

DEBUG_IMG_CAP_RE = re.compile(
    r"[\[\(]\s*strona_\d+_(?:img_\d+|schemat)\.png[^\]\)]*[\]\)]",
    flags=re.IGNORECASE,
)

OCR_BANNER_JUNK_RE = re.compile(
    r"^(?:[A-Z0-9]{1,6}(?:\s+[A-Z0-9]{1,6}){0,3})$"
)

OCR_KEEP_SHORT_UPPER = {"I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "KU", "CHI", "YIN", "YANG"}

CAPTION_PREFIX_RE = re.compile(
    r"^(?:si-?fu|sifu|mistrz|master|grandmaster|rys\.?|ryc\.?|fig\.?|figure|fot\.?|foto|"
    r"zdj[ęe]cie|ilustracja|obraz|diagram|schemat|tabela|table|meridian|punkty|mapa|"
    r"abb\.?|bild|photo|image|pic\.?|\d+\s*[\.\)]\s+)",
    flags=re.IGNORECASE,
)


def _clip(text: str, max_len: int = 220) -> str:
    s = re.sub(r"\s+", " ", (text or "")).strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rstrip() + "…"


def _add_snippet(
    snippets: list[dict],
    severity: str,
    category: str,
    message: str,
    excerpt: str,
    limit_per_cat: int = 4,
):
    if sum(1 for s in snippets if s.get("category") == category) >= limit_per_cat:
        return
    snippets.append({
        "severity": severity,
        "category": category,
        "message": message,
        "excerpt": _clip(excerpt, 240),
    })


def extract_visible_body_soup(raw_html: str) -> BeautifulSoup:
    """Zwraca drzewo wyłącznie widocznej treści <body> bez <head>, <style>, <script>, <noscript>, <title>, paska czytnika."""
    soup = BeautifulSoup(raw_html or "", "html.parser")
    for bad in soup.find_all(["head", "style", "script", "noscript", "title", "meta", "link"]):
        bad.decompose()
    for bar in soup.find_all("div", class_="acx-reader-bar"):
        bar.decompose()
    if soup.body is not None:
        return BeautifulSoup(soup.body.decode_contents(), "html.parser")
    return soup


def extract_visible_body_text(soup: BeautifulSoup) -> str:
    """Wyciąga wyłącznie czysty tekst książki (bez CSS/JS; jeśli wyciekł surowy JSON DocuTranslate, liczy tylko pola 'output')."""
    plain = soup.get_text(" ", strip=True)
    if '"output":' in plain:
        parts: list[str] = []
        for m in re.finditer(r'"output"\s*:\s*"((?:[^"\\]|\\.)*)"', plain, flags=re.DOTALL):
            raw_v = m.group(1)
            try:
                parts.append(json.loads(f'"{raw_v}"'))
            except Exception:
                parts.append(raw_v.replace("\\n", " ").replace('\\"', '"'))
        if parts:
            non_json = re.sub(r"\[\s*\{.*?\}\s*\]", " ", plain, flags=re.DOTALL).strip()
            combined = (non_json + " " + " ".join(parts)).strip()
            return re.sub(r"\s+", " ", combined).strip()
    return re.sub(r"\s+", " ", plain).strip()


def normalize_text(text: str) -> str:
    s = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def strip_leading_num(norm_text: str) -> str:
    return re.sub(r"^(?:\d+(?:\s+\d+)*|[ivxlcdm]{1,5})\s+", "", (norm_text or "").strip()).strip()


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


def heading_match_score(cand_norm: str, ref_tr_norm: str, ref_orig_norm: str = "") -> float:
    cand_ord = _extract_ordinal_num(cand_norm)
    ref_ords = {o for o in (_extract_ordinal_num(ref_tr_norm), _extract_ordinal_num(ref_orig_norm)) if o is not None}
    if cand_ord is not None and ref_ords and cand_ord not in ref_ords:
        return 0.0

    c_strip = strip_leading_num(cand_norm)
    best = 0.0
    refs = []
    for r in (ref_tr_norm, ref_orig_norm):
        if r:
            refs.append(r)
            rs = strip_leading_num(r)
            if rs and rs != r:
                refs.append(rs)
    for c in (cand_norm, c_strip):
        if not c:
            continue
        c_words = set(c.split())
        for ref in refs:
            ratio = difflib.SequenceMatcher(None, ref, c).ratio()
            if (
                (ref in c or c in ref)
                and min(len(ref), len(c)) >= 4
                and (min(len(ref), len(c)) / max(1, max(len(ref), len(c)))) >= 0.65
            ):
                ratio = max(ratio, 0.86)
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


def detect_running_headers_from_chunk_pdfs(chunk_pdfs: dict[int, str], max_pages: int = 45) -> set[str]:
    """Wykrywa powtarzające się żywe paginy (np. '172 – Autor', '173 – TYTUŁ') na podstawie paczek PDF."""
    if not chunk_pdfs:
        return set()
    counts: Counter = Counter()
    scanned = 0
    for idx in sorted(chunk_pdfs.keys()):
        if scanned >= max_pages:
            break
        try:
            reader = PdfReader(chunk_pdfs[idx])
        except Exception:
            continue
        for page in reader.pages:
            if scanned >= max_pages:
                break
            scanned += 1
            lines = [ln.strip() for ln in (page.extract_text() or "").splitlines() if ln.strip()]
            if not lines:
                continue
            edges = [lines[0]] if len(lines) == 1 else [lines[0], lines[-1]]
            seen_p: set[str] = set()
            for ln in edges:
                if len(ln) > 120:
                    continue
                norm = normalize_text(_strip_running_header_digits(ln))
                if 4 <= len(norm) <= 90 and norm not in seen_p:
                    seen_p.add(norm)
                    counts[norm] += 1
    min_occ = 2 if scanned <= 15 else 3
    return {norm for norm, c in counts.items() if c >= min_occ}


def extract_pdf_text(pdf_path: str, running_headers: set[str] | None = None) -> str:
    try:
        reader = PdfReader(pdf_path)
        rh = running_headers or set()
        pages_out = []
        for p in reader.pages:
            raw_p = p.extract_text() or ""
            if rh and raw_p:
                p_lines = raw_p.splitlines()
                while p_lines and not p_lines[0].strip():
                    p_lines.pop(0)
                while p_lines and not p_lines[-1].strip():
                    p_lines.pop()
                if p_lines and normalize_text(_strip_running_header_digits(p_lines[0])) in rh:
                    p_lines.pop(0)
                if p_lines and normalize_text(_strip_running_header_digits(p_lines[-1])) in rh:
                    p_lines.pop()
                raw_p = "\n".join(p_lines)
            pages_out.append(raw_p)
        return "\n".join(pages_out).strip()
    except Exception:
        return ""


def detect_target_lang_from_folder(folder_name: str) -> str:
    m = re.search(r"_([A-Za-z]{2})$", (folder_name or "").strip())
    return m.group(1).lower() if m else "pl"


# ============================================================
# KONTROLA JĘZYKA, DUBLI, CIĄGŁOŚCI I ARTEFAKTÓW (Z WYCINKAMI)
# ============================================================
def _check_single_text_block_lang(text: str, pdf_src_words: set[str], target_lang: str = "pl") -> str:
    plain = re.sub(r"\s+", " ", (text or "")).strip()
    if len(plain) < 75:
        return ""

    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", plain.lower())
    if len(words) < 12:
        return ""

    if target_lang == "pl":
        pl_hits = sum(1 for w in words if w in LANG_STOPWORDS["pl"])
        en_hits = sum(1 for w in words if w in LANG_STOPWORDS["en"])
        pt_hits = sum(1 for w in words if w in LANG_STOPWORDS["pt"])
        pt_unique = sum(1 for w in words if w in PT_UNIQUE_MARKERS or w.endswith(("ção", "ções", "ões")))
        pl_diac = len(re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", plain))

        if en_hits >= 4 and en_hits > pl_hits * 1.4:
            return "EN"
        if (pt_hits >= 4 and pt_hits > pl_hits * 1.4) or (pt_unique >= 2 and pl_hits <= 1 and pl_diac == 0):
            return "PT"
        if len(plain) >= 280 and pl_diac == 0 and pl_hits < 3:
            return "NO_PL"

    if pdf_src_words and len(plain) >= 110:
        out_words = {w for w in words if len(w) >= 4}
        if len(out_words) >= 10:
            overlap = len(pdf_src_words & out_words) / len(out_words)
            if target_lang == "pl":
                pl_hits = sum(1 for w in words if w in LANG_STOPWORDS["pl"])
                if overlap >= 0.55 and pl_hits <= 1:
                    return "ORIG"
            elif overlap >= 0.65:
                return "ORIG"

    return ""


def check_language(html_plain: str, pdf_plain: str, target_lang: str = "pl") -> list[str]:
    issues: list[str] = []
    if len(html_plain) < 90:
        return issues

    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", html_plain.lower())
    if len(words) < 15:
        return issues

    if target_lang == "pl":
        pl_hits = sum(1 for w in words if w in LANG_STOPWORDS["pl"])
        en_hits = sum(1 for w in words if w in LANG_STOPWORDS["en"])
        pt_hits = sum(1 for w in words if w in LANG_STOPWORDS["pt"])
        pl_diac = len(re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", html_plain))

        if en_hits >= 4 and en_hits > pl_hits * 1.4:
            issues.append(f"WYCIEK EN (PL={pl_hits}, EN={en_hits})")
        if pt_hits >= 4 and pt_hits > pl_hits * 1.4:
            issues.append(f"WYCIEK PT (PL={pl_hits}, PT={pt_hits})")
        if len(html_plain) >= 300 and pl_diac == 0 and pl_hits < 3:
            issues.append("BRAK POLSKICH ZNAKÓW")

    if pdf_plain and len(pdf_plain) >= 90:
        src_words = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", pdf_plain.lower()))
        out_words = set(w for w in words if len(w) >= 4)
        if src_words and out_words:
            overlap = len(src_words & out_words) / max(1, len(out_words))
            if overlap >= 0.42:
                issues.append(f"NIEPRZETŁUMACZONY ORYGINAŁ ({overlap:.0%} zbieżności z PDF)")

    return issues


_CITATION_SIGNAL_RES = [
    re.compile(r"\b(?:1[5-9]|20)\d{2}\b"),
    re.compile(r"\b(?:Press|Publishing|Publications?|Publishers?|Ltd|Inc|Co\.|Company|University|Verlag|Uitgewers|Books|Editora|Edições|Review|Journal|Magazine)\b"),
    re.compile(r"\b(?:op\.?\s?cit|Ibid|ibidem|Tamże|tamże|loc\.?\s?cit|vol\.|tom\.|s\.\s?\d|pp?\.\s?\d)", re.IGNORECASE),
    re.compile(r"^\s*(?:\[\d{1,4}\]|\d{1,4}[.)]\s)"),
    re.compile(r"(?:^|[\s,;(])(?:[A-Z]\.\s?){1,3}[A-Z][a-zà-ÿ'’-]+,"),
    re.compile(r"https?://|www\.", re.IGNORECASE),
]


def _is_citation_text(txt: str) -> bool:
    """v1.7.6: akapit bibliograficzny / przypis źródłowy — tytuły dzieł zostają w oryginale (to nie wyciek języka)."""
    t = (txt or "").strip()
    if len(t) < 12:
        return False
    hits = sum(1 for r in _CITATION_SIGNAL_RES if r.search(t))
    return hits >= 2


_FOOTNOTE_PARA_RE = re.compile(
    r"^\s*(?:\[\d{1,3}\]|\d{1,3}\s+\S)[^\n]{0,400}$",
)
_FOOTNOTE_HINT_RE = re.compile(r"\b(?:not[aey]|przyp|autor|author|N\.\s?[TA]\.|Ibid|Tamże|patrz|zob\.|cf\.)", re.IGNORECASE)
_DATELINE_RE = re.compile(
    r"^[A-ZĄĆĘŁŃÓŚŹŻ][\wÀ-ÿąćęłńóśźż .\-]{2,45},\s*\d{1,2}\s+[\wąćęłńóśźż]+\s+\d{4}\s*(?:r\.)?\.?$"
)


def _is_footnote_para(txt: str) -> bool:
    t = (txt or "").strip()
    return bool(_FOOTNOTE_PARA_RE.match(t)) and len(t) <= 400 and bool(_FOOTNOTE_HINT_RE.search(t))


def check_language_by_paragraphs(
    soup: BeautifulSoup,
    html_plain: str,
    pdf_plain: str,
    target_lang: str = "pl",
    snippets_out: list[dict] | None = None,
) -> list[str]:
    issues = check_language(html_plain, pdf_plain, target_lang=target_lang)
    pdf_src_words = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", (pdf_plain or "").lower()))

    all_p = [p.get_text(" ", strip=True) for p in soup.find_all(["p", "li"]) if p.get_text(" ", strip=True)]
    # v1.7.6: akapity bibliograficzne / przypisy źródłowe nie są wyciekiem języka (tytuły dzieł zostają w oryginale)
    p_texts = [t for t in all_p if not _is_citation_text(t)]
    if all_p and len(p_texts) <= len(all_p) * 0.5:
        issues = []  # paczka to głównie bibliografia/przypisy — ogólna miara zbieżności z PDF nie ma tu sensu
    if not p_texts:
        return issues

    counts = {"EN": 0, "PT": 0, "ORIG": 0, "NO_PL": 0}
    flagged_indices: set[int] = set()

    for idx, txt in enumerate(p_texts):
        hit = _check_single_text_block_lang(txt, pdf_src_words, target_lang=target_lang)
        if hit:
            counts[hit] += 1
            flagged_indices.add(idx)
            if snippets_out is not None:
                _add_snippet(snippets_out, "critical", "lang", f"Wyciek języka ({hit})", txt)

    for idx in range(len(p_texts) - 1):
        if idx in flagged_indices or (idx + 1) in flagged_indices:
            continue
        if len(p_texts[idx]) < 140 or len(p_texts[idx + 1]) < 140:
            combo = p_texts[idx] + " " + p_texts[idx + 1]
            hit = _check_single_text_block_lang(combo, pdf_src_words, target_lang=target_lang)
            if hit in ("EN", "PT", "ORIG"):
                counts[hit] += 1
                flagged_indices.add(idx)
                flagged_indices.add(idx + 1)
                if snippets_out is not None:
                    _add_snippet(snippets_out, "critical", "lang", f"Wyciek języka ({hit}, okno 2 akap.)", combo)

    has_en = any("WYCIEK EN" in s for s in issues)
    has_pt = any("WYCIEK PT" in s for s in issues)
    has_orig = any("NIEPRZETŁUMACZONY" in s for s in issues)
    has_no_pl = any("BRAK POLSKICH ZNAKÓW" in s for s in issues)

    if counts["EN"] > 0 and not has_en:
        issues.append(f"WYCIEK EN ({counts['EN']} akap.)")
    if counts["PT"] > 0 and not has_pt:
        issues.append(f"WYCIEK PT ({counts['PT']} akap.)")
    if counts["ORIG"] > 0 and not has_orig:
        issues.append(f"NIEPRZETŁUMACZONY FRAGMENT ({counts['ORIG']} akap. z PDF)")
    if counts["NO_PL"] > 0 and not has_no_pl and not counts["EN"] and not counts["PT"]:
        issues.append(f"BRAK POLSKICH ZNAKÓW ({counts['NO_PL']} akap.)")

    if issues and snippets_out is not None and not any(s["category"] == "lang" for s in snippets_out):
        _add_snippet(snippets_out, "critical", "lang", issues[0], html_plain[:240])

    return issues


def detect_duplicate_blocks(
    soup: BeautifulSoup,
    snippets_out: list[dict] | None = None,
) -> tuple[int, int, int]:
    blocks: list[tuple[str, set[str], bool, str]] = []
    heading_norms: list[tuple[str, str]] = []

    for tag in soup.find_all(["h1", "h2", "h3", "h4", "p"]):
        raw = tag.get_text(" ", strip=True)
        norm = normalize_text(raw)
        if not norm:
            continue
        has_chap_num = bool(re.match(r"^\d{1,3}[\.\s\-–—]+[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]", raw))
        is_hdr = tag.name in ("h1", "h2", "h3", "h4") or (len(raw) <= 85 and has_chap_num)
        if is_hdr:
            h_clean = strip_leading_num(norm)
            if len(h_clean) >= 4 and (has_chap_num or len(h_clean.split()) >= 2):
                heading_norms.append((h_clean, raw))
        if len(norm) >= 45:
            stems = {w[:5] for w in norm.split() if len(w) >= 4}
            blocks.append((norm, stems, is_hdr, raw))

    def _series_variant(a: str, b: str) -> bool:
        """v1.7.5: nagłówki z tej samej serii różnią się słowem-wyróżnikiem (numer, liczebnik, inna nazwa) — to nie dubel."""
        wa, wb = a.split(), b.split()
        da = [w for w in wa if w not in wb]
        db = [w for w in wb if w not in wa]
        if not da or not db:
            return False
        for x in da:
            for y in db:
                if difflib.SequenceMatcher(None, x, y).ratio() >= 0.75:
                    return False
        return True

    dup_headings = 0
    for i in range(len(heading_norms)):
        for j in range(i + 1, min(len(heading_norms), i + 6)):
            if _series_variant(heading_norms[i][0], heading_norms[j][0]):
                continue
            if heading_match_score(heading_norms[i][0], heading_norms[j][0]) >= 0.80:
                dup_headings += 1
                if snippets_out is not None:
                    _add_snippet(
                        snippets_out, "warning", "dup_heading",
                        "Zdublowany nagłówek rozdziału",
                        f"{heading_norms[i][1]}  ⇄  {heading_norms[j][1]}",
                    )
                break

    n = len(blocks)
    if n < 2:
        return 0, 0, dup_headings

    def _pair_similar(a: int, b: int, strict: bool = False) -> bool:
        ta, sa, _, _ = blocks[a]
        tb, sb, _, _ = blocks[b]
        if min(len(ta), len(tb)) / max(1, max(len(ta), len(tb))) < (0.50 if strict else 0.42):
            return False
        jacc = (len(sa & sb) / max(1, len(sa | sb))) if (sa and sb) else 0.0
        if jacc < (0.30 if strict else 0.24):
            return False
        ratio = difflib.SequenceMatcher(None, ta[:500], tb[:500]).ratio()
        if strict:
            return ratio >= 0.54 or jacc >= 0.44
        return ratio >= 0.46 or jacc >= 0.38

    dup_paras = 0
    max_block = 0
    skip: set[int] = set()

    i = 0
    while i < n - 1:
        if i in skip:
            i += 1
            continue
        found_j = -1
        for j in range(i + 1, min(n, i + 15)):
            if j in skip:
                continue
            if _pair_similar(i, j, strict=(j - i <= 2)):
                found_j = j
                break
        if found_j == -1:
            i += 1
            continue

        k = 1
        while (
            i + k < found_j
            and found_j + k < n
            and (found_j + k) not in skip
            and _pair_similar(i + k, found_j + k, strict=False)
        ):
            k += 1

        if k >= 2:
            dup_paras += k
            max_block = max(max_block, k)
            if snippets_out is not None:
                sev = "critical" if k >= 3 else "warning"
                _add_snippet(
                    snippets_out, sev, "duplicate",
                    f"Powtórzony blok {k} akapitów",
                    blocks[found_j][3],
                )
            for off in range(k):
                skip.add(found_j + off)
            i += k
            continue

        if found_j - i <= 4 and len(blocks[i][0]) >= 75 and _pair_similar(i, found_j, strict=True):
            dup_paras += 1
            max_block = max(max_block, 1)
            if snippets_out is not None:
                _add_snippet(snippets_out, "warning", "duplicate", "Zdublowany akapit", blocks[found_j][3])
            skip.add(found_j)
        i += 1

    return dup_paras, max_block, dup_headings


def count_duplicate_paragraphs(soup: BeautifulSoup) -> int:
    dup_paras, _, _ = detect_duplicate_blocks(soup)
    return dup_paras


PHOTO_CAPTION_START_RE = re.compile(
    r"^(?:Si-?Fu|Sifu|Mistrz|Master|Arcymistrz|Grandmaster|Rys\.|Fig\.|Diagram|Meridian|Punkty|Trening|[1-9]\))",
    flags=re.IGNORECASE,
)


def _is_photo_caption_el(tag, txt: str) -> bool:
    """v1.7.5: krótki podpis pod zdjęciem (< 120 zn.) — przy <figure>/<img> albo z typowym prefiksem podpisu."""
    if not txt or len(txt) >= 120:
        return False
    if PHOTO_CAPTION_START_RE.match(txt):
        return True
    try:
        if tag.find_parent(["figure", "figcaption"]) is not None:
            return True
        for sib in (tag.find_previous_sibling(), tag.find_next_sibling()):
            if sib is None or not hasattr(sib, "name"):
                continue
            if sib.name in ("figure", "img") or (hasattr(sib, "find") and sib.find("img") is not None):
                return True
    except Exception:
        return False
    return False


def check_sentence_continuity(
    soup: BeautifulSoup,
    pairs_out: list | None = None,
    snippets_out: list[dict] | None = None,
) -> tuple[int, int]:
    elems = [t for t in soup.find_all(["h1", "h2", "h3", "h4", "p", "li"]) if t.get_text(" ", strip=True)]
    # v1.7.5: stopka strony („Copyright / Prawa autorskie … 2000”) przerywa zdanie w surowej paczce —
    # pomijamy ją i sprawdzamy ciągłość z następnym prawdziwym akapitem.
    elems = [
        t for t in elems
        if not (len(t.get_text(" ", strip=True)) <= 105 and COPYRIGHT_LINE_RE.search(t.get_text(" ", strip=True)))
    ]
    if len(elems) < 2:
        return 0, 0

    orphaned_lower = 0
    mid_truncated = 0

    for idx in range(1, len(elems)):
        prev_tag = elems[idx - 1]
        cur_tag = elems[idx]
        if cur_tag.name != "p":
            continue
        cur_txt = cur_tag.get_text(" ", strip=True)
        prev_txt = prev_tag.get_text(" ", strip=True)
        if len(cur_txt) < 25 and not _DATELINE_RE.match(cur_txt):
            continue
        # v1.7.6: przypis stojący między połówkami zdania, podpis z miejscem i datą, adres www / numer przypisu
        if _is_footnote_para(cur_txt) or _is_footnote_para(prev_txt):
            continue
        if _DATELINE_RE.match(cur_txt):
            continue
        if re.search(r"(?:https?://\S+|www\.\S+|\b[\w-]+\.(?:org|com|net|pl|br|pt)(?:\.[a-z]{2})?)\s*$", prev_txt):
            continue
        prev_txt = re.sub(r'([.!?…"”»])\s*\d{1,3}\s*$', r"\1", prev_txt)
        # v1.7.5: krótkie podpisy pod zdjęciami nie są urwanymi zdaniami ani przerwaniami OCR
        if _is_photo_caption_el(cur_tag, cur_txt) or _is_photo_caption_el(prev_tag, prev_txt):
            continue

        starts_lower = bool(re.match(r"^[a-ząćęłńóśźż]{2,}", cur_txt))
        if starts_lower:
            prev_is_heading = prev_tag.name in ("h1", "h2", "h3", "h4")
            prev_ended_sentence = bool(re.search(r'[.!?…"”»]\s*$', prev_txt))
            if prev_is_heading or (prev_ended_sentence and len(prev_txt) >= 40):
                orphaned_lower += 1
                if pairs_out is not None:
                    pairs_out.append({"kind": "lower", "prev": prev_txt[-120:], "cur": cur_txt[:120]})
                if snippets_out is not None:
                    _add_snippet(
                        snippets_out, "warning", "continuity",
                        "Akapit zaczyna się od małej litery",
                        f"…{prev_txt[-70:]}  ¶  {cur_txt[:130]}",
                    )

        if prev_tag.name == "p" and len(prev_txt) >= 95 and not re.match(r"^(?:Si-?Fu|Sifu|Mistrz|Master|Arcymistrz|Grandmaster|Rys\.|Fig\.|Diagram|Meridian|Punkty|Trening|\d+\))", prev_txt, flags=re.IGNORECASE):
            ends_punct = bool(re.search(r'[.!?…:;,"”»\)\]\-–—]\s*$', prev_txt))
            if not ends_punct:
                if re.match(r'^[A-ZĄĆĘŁŃÓŚŹŻ„"«—–\-]', cur_txt):
                    mid_truncated += 1
                    if pairs_out is not None:
                        pairs_out.append({"kind": "trunc", "prev": prev_txt[-120:], "cur": cur_txt[:120]})
                    if snippets_out is not None:
                        _add_snippet(
                            snippets_out, "warning", "continuity",
                            "Akapit urwany bez interpunkcji na końcu",
                            f"…{prev_txt[-100:]}  ¶  {cur_txt[:90]}",
                        )

    return orphaned_lower, mid_truncated


def count_glued_poetry_words(
    soup: BeautifulSoup,
    snippets_out: list[dict] | None = None,
) -> int:
    bad_paras = 0
    for p in soup.find_all("p"):
        txt = p.get_text(" ", strip=True)
        if len(txt) < 40:
            continue
        hits = [m.group(0) for m in GLUED_CAMEL_RE.finditer(txt) if m.group(0).lower() not in CAMEL_WHITELIST]
        if len(hits) >= 2:
            bad_paras += 1
            if snippets_out is not None:
                _add_snippet(
                    snippets_out, "warning", "glued_poetry",
                    f"Sklejone słowa / zbita poezja ({', '.join(hits[:4])})",
                    txt,
                )
    return bad_paras


def detect_photo_ocr_noise(
    soup: BeautifulSoup,
    snippets_out: list[dict] | None = None,
) -> int:
    """Wykrywa krótkie śmieci OCR wyczytane z napisów na ścianach wewnątrz zdjęć (np. 'NGHU', 'AWFU', 'WII')."""
    hits = 0
    for tag in soup.find_all("p"):
        if tag.find(["img", "svg", "math"]) or str(tag.get("id") or "").startswith("toc-anchor-"):
            continue
        txt = re.sub(r"\s+", " ", tag.get_text(" ", strip=True)).strip()
        if not txt or len(txt) > 22 or txt.upper() in OCR_KEEP_SHORT_UPPER:
            continue
        if OCR_BANNER_JUNK_RE.fullmatch(txt):
            prev_el = tag.find_previous_sibling()
            next_el = tag.find_next_sibling()
            near_img = any(
                el is not None and (el.name in ("figure", "img") or (hasattr(el, "find") and el.find("img")))
                for el in (prev_el, next_el)
            )
            if near_img or txt.upper() in ("NGHU", "NGCHU", "AWFU", "GFU", "VING CHUNG", "WING CEN", "WING CIN", "WII", "HU"):
                hits += 1
                if snippets_out is not None:
                    _add_snippet(snippets_out, "warning", "ocr_noise", "Śmieć OCR ze zdjęcia / tła", txt)
    return hits


# ============================================================
# MODUŁ 3: GLOSARIUSZ 4-KOLUMNOWY + BAZA WERSJI SQLITE
# ============================================================
def _parse_glossary_json_file(path: str) -> list[dict]:
    if not path or not os.path.isfile(path):
        return []
    out: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            raw = json.load(f)
    except Exception:
        return []
    if isinstance(raw, dict):
        if isinstance(raw.get("entries"), list):
            items = raw["entries"]
        else:
            for k, v in raw.items():
                if str(k).startswith("_") or str(k).lower() in ("version", "updated_at", "profile"):
                    continue
                orig = str(k).strip()
                if isinstance(v, dict):
                    tr = str(v.get("translation") or "").strip()
                    he = str(v.get("human_edit") or "").strip()
                    ae = str(v.get("ai_edit") or "").strip()
                else:
                    tr, he, ae = str(v or "").strip(), "", ""
                if len(orig) >= 2 and (tr or he or ae):
                    out.append({"original": orig, "translation": tr or ae or he, "human_edit": he, "ai_edit": ae})
            return out
    elif isinstance(raw, list):
        items = raw
    else:
        return []

    for it in items:
        if not isinstance(it, dict):
            continue
        orig = str(it.get("original") or "").strip()
        tr = str(it.get("translation") or "").strip()
        he = str(it.get("human_edit") or "").strip()
        ae = str(it.get("ai_edit") or "").strip()
        if (len(orig) >= 2 and (tr or he or ae)) or (tr and (he or ae)):
            out.append({"original": orig, "translation": tr, "human_edit": he, "ai_edit": ae})
    return out


def load_book_glossary_entries(book_dir: str) -> tuple[list[dict], list[str]]:
    """Wczytuje 4-kolumnowy glosariusz z folderu książki (*_glossary.json, *_editor.json, *_glossary.txt)."""
    if not os.path.isdir(book_dir):
        return [], []
    sources: list[tuple[float, str, list[dict]]] = []
    for fn in os.listdir(book_dir):
        full_p = os.path.join(book_dir, fn)
        if not os.path.isfile(full_p):
            continue
        low = fn.lower()
        if low.endswith(("_glossary.json", "_editor.json")):
            sources.append((os.path.getmtime(full_p), fn, _parse_glossary_json_file(full_p)))
        elif low.endswith("_glossary.txt"):
            txt_rows: list[dict] = []
            try:
                with open(full_p, "r", encoding="utf-8", errors="replace") as f:
                    for raw_ln in f:
                        ln = raw_ln.strip()
                        if not ln or ln.startswith("#") or "=" not in ln:
                            continue
                        ae = ""
                        if "| AI:" in ln:
                            ln, ae_p = ln.split("| AI:", 1)
                            ae = ae_p.strip()
                            ln = ln.strip()
                        orig, rest = ln.split("=", 1)
                        orig, rest = orig.strip(), rest.strip()
                        if "=>" in rest:
                            tr, he = rest.split("=>", 1)
                            tr, he = tr.strip(), he.strip()
                        else:
                            tr, he = rest, ""
                        if (len(orig) >= 2 and (tr or he or ae)) or (tr and (he or ae)):
                            txt_rows.append({"original": orig, "translation": tr, "human_edit": he, "ai_edit": ae})
            except Exception:
                pass
            sources.append((os.path.getmtime(full_p), fn, txt_rows))

    sources.sort(key=lambda x: x[0])
    merged: list[dict] = []
    seen: dict[tuple[str, str], int] = {}
    used_files: list[str] = []

    for _, fn, lst in sources:
        used_files.append(fn)
        for it in lst:
            orig = it["original"].strip()
            tr = it["translation"].strip()
            he = it["human_edit"].strip()
            ae = it["ai_edit"].strip()
            key = ("o", orig.lower()) if len(orig) >= 2 else ("t", tr.lower())
            if key in seen:
                cur = merged[seen[key]]
                if he:
                    cur["human_edit"] = he
                if ae:
                    cur["ai_edit"] = ae
                if tr and not cur["translation"]:
                    cur["translation"] = tr
            else:
                seen[key] = len(merged)
                merged.append({"original": orig, "translation": tr, "human_edit": he, "ai_edit": ae})

    return merged, used_files


def _compile_glossary_rules(entries: list[dict]) -> tuple[list[tuple[re.Pattern, str, str, str]], list[tuple[re.Pattern, str, str]]]:
    """
    Zwraca:
      1) human_override_rules: (pat_old_tr, old_tr, human_edit, orig) — wykrywa stare tłumaczenie z kol. 2 mimo poprawki w kol. 3!
      2) untranslated_orig_rules: (pat_orig, orig, active_tr) — wykrywa nieprzetłumaczone pojęcia wielowyrazowe/specjalistyczne.
    """
    human_rules: list[tuple[re.Pattern, str, str, str]] = []
    untr_rules: list[tuple[re.Pattern, str, str]] = []
    for e in entries or []:
        orig = (e.get("original") or "").strip()
        tr = (e.get("translation") or "").strip()
        he = (e.get("human_edit") or "").strip()
        ae = (e.get("ai_edit") or "").strip()
        active = he or ae or tr

        if he and tr and len(tr) >= 3 and tr.lower() != he.lower() and tr.lower() not in he.lower():
            pat = re.compile(rf"(?<!\w){re.escape(tr)}(?!\w)", flags=re.IGNORECASE)
            human_rules.append((pat, tr, he, orig))

        if (
            len(orig) >= 5
            and active
            and orig.lower() != active.lower()
            and orig.lower() not in active.lower()
            and active.lower() not in orig.lower()
            and (" " in orig or len(orig) >= 7)
        ):
            pat_o = re.compile(rf"(?<![\w(]){re.escape(orig)}(?![\w)])", flags=re.IGNORECASE)
            untr_rules.append((pat_o, orig, active))

    return human_rules, untr_rules


def _term_stem(word: str) -> str:
    w = (word or "").lower()
    return w[: max(4, len(w) - 3)] if len(w) > 4 else w


_TOC_WORD_RE = re.compile(r"[^\W\d_]+(?:[-‑][^\W\d_]+)*", flags=re.UNICODE)


def check_toc_titles_vs_glossary(prog_data: dict | None, glossary_entries: list[dict]) -> list[dict]:
    """
    v1.7.5 (etap 2): kontrola tytułów spisu treści (toc_translated) względem 4-kolumnowego glosariusza.
      a) 'missing_term'  — oryginalny tytuł zawiera pojęcie z glosariusza, a polski tytuł nie zawiera aktywnego
                           tłumaczenia (kol. 3 > kol. 4 AI > kol. 2), z tolerancją na odmianę (rdzeń słowa);
      b) 'old_term'      — polski tytuł zawiera stare tłumaczenie z kol. 2 mimo poprawki człowieka w kol. 3;
      c) 'misspelling'   — słowo tytułu jest literówką słowa z glosariusza (np. „Manikina” zamiast „Manekina”).
    """
    out: list[dict] = []
    if not prog_data or not isinstance(prog_data.get("toc_translated"), list) or not glossary_entries:
        return out

    terms: list[tuple[str, str, str, str]] = []  # (orig, active, old_tr, source)
    for e in glossary_entries:
        orig = (e.get("original") or "").strip()
        tr = (e.get("translation") or "").strip()
        he = (e.get("human_edit") or "").strip()
        ae = (e.get("ai_edit") or "").strip()
        active = he or ae or tr
        if len(orig) < 3 or not active:
            continue
        src = "kol. 3" if he else ("kol. 4 AI" if ae else "kol. 2")
        old_tr = tr if (he and tr and tr.lower() != he.lower()) else ""
        terms.append((orig, active, old_tr, src))

    vocab: dict[str, tuple[str, str]] = {}
    for orig, active, _old, _src in terms:
        for w in _TOC_WORD_RE.findall(active):
            if len(w) >= 5:
                vocab.setdefault(w.lower(), (active, orig))

    seen: set[tuple[int, str, str]] = set()
    for toc_idx, item in enumerate(prog_data["toc_translated"]):
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        tr_title = str(item[1] or "").strip()
        orig_title = str(item[3] if len(item) > 3 else "").strip()
        page = item[2] if len(item) > 2 else ""
        if not tr_title:
            continue
        title_words = [w.lower() for w in _TOC_WORD_RE.findall(tr_title)]

        def _has_word(word: str) -> bool:
            st = _term_stem(word)
            return any(tw.startswith(st) for tw in title_words)

        for orig, active, old_tr, src in terms:
            if orig_title and re.search(rf"(?<!\w){re.escape(orig)}(?!\w)", orig_title, flags=re.IGNORECASE):
                sig_words = [w for w in _TOC_WORD_RE.findall(active) if len(w) >= 4] or _TOC_WORD_RE.findall(active)
                if active.lower() not in tr_title.lower() and not all(_has_word(w) for w in sig_words):
                    key = (toc_idx, "missing_term", orig.lower())
                    if key not in seen:
                        seen.add(key)
                        out.append({
                            "toc_idx": toc_idx, "page": page, "title": tr_title, "orig_title": orig_title,
                            "kind": "missing_term", "term_orig": orig, "expected": active, "source": src, "found": "",
                        })
            if old_tr and len(old_tr) >= 3 and re.search(rf"(?<!\w){re.escape(old_tr)}(?!\w)", tr_title, flags=re.IGNORECASE):
                key = (toc_idx, "old_term", old_tr.lower())
                if key not in seen:
                    seen.add(key)
                    out.append({
                        "toc_idx": toc_idx, "page": page, "title": tr_title, "orig_title": orig_title,
                        "kind": "old_term", "term_orig": orig, "expected": active, "source": "kol. 3", "found": old_tr,
                    })

        for tw_raw in _TOC_WORD_RE.findall(tr_title):
            tw = tw_raw.lower()
            if len(tw) < 5 or tw in vocab:
                continue
            for vw, (active, orig) in vocab.items():
                if tw[0] != vw[0] or tw.startswith(_term_stem(vw)) or vw.startswith(_term_stem(tw)):
                    continue
                cut = tw[: len(vw)]
                if abs(len(cut) - len(vw)) > 1:
                    continue
                if difflib.SequenceMatcher(None, cut, vw).ratio() >= 0.80:
                    key = (toc_idx, "misspelling", tw)
                    if key not in seen:
                        seen.add(key)
                        out.append({
                            "toc_idx": toc_idx, "page": page, "title": tr_title, "orig_title": orig_title,
                            "kind": "misspelling", "term_orig": orig, "expected": active, "source": "", "found": tw_raw,
                        })
                    break
    misspelled = {(h["toc_idx"], h["term_orig"].lower()) for h in out if h["kind"] == "misspelling"}
    out = [
        h for h in out
        if not (h["kind"] == "missing_term" and (h["toc_idx"], h["term_orig"].lower()) in misspelled)
    ]
    return out


def check_chunk_glossary_compliance(
    soup: BeautifulSoup,
    human_rules: list[tuple[re.Pattern, str, str, str]],
    untr_rules: list[tuple[re.Pattern, str, str]],
    snippets_out: list[dict] | None = None,
) -> tuple[list[str], list[str]]:
    """Sprawdza zgodność paczki z kolumną 3 (Korekta człowieka) i wykrywa nieprzetłumaczone terminy glosariusza."""
    if not human_rules and not untr_rules:
        return [], []
    # Pomiń załącznik glosariusza, gdzie oryginały występują celowo
    texts = []
    for tag in soup.find_all(["p", "h1", "h2", "h3", "h4", "li"]):
        if tag.find_parent(id="glossary-appendix"):
            continue
        t = tag.get_text(" ", strip=True)
        if t and not _is_citation_text(t):  # v1.7.6: tytuły dzieł w bibliografii zostają w oryginale
            texts.append(t)
    if not texts:
        return [], []

    human_hits: list[str] = []
    seen_h: set[str] = set()
    untr_hits: list[str] = []
    seen_u: set[str] = set()

    for t in texts:
        for pat, old_tr, new_he, orig in human_rules:
            if old_tr.lower() in seen_h:
                continue
            if pat.search(t):
                seen_h.add(old_tr.lower())
                lbl = f"„{old_tr}” → „{new_he}”"
                human_hits.append(lbl)
                if snippets_out is not None:
                    _add_snippet(
                        snippets_out, "warning", "glossary",
                        f"Stary termin z kol. 2 (oczekiwano kol. 3: {lbl})",
                        t,
                    )
        for pat_o, orig, active in untr_rules:
            if orig.lower() in seen_u:
                continue
            if pat_o.search(t):
                seen_u.add(orig.lower())
                lbl = f"„{orig}” (powinno: „{active}”)"
                untr_hits.append(lbl)
                if snippets_out is not None:
                    _add_snippet(
                        snippets_out, "warning", "glossary",
                        f"Nieprzetłumaczony termin z glosariusza: {lbl}",
                        t,
                    )
    return human_hits, untr_hits


def audit_sqlite_versions(book_dir: str, glossary_entries: list[dict]) -> dict:
    """Czyta *_terminology_history.sqlite z folderu książki i sprawdza aktualność paczek oraz użyte modele."""
    out = {
        "has_db": False,
        "db_file": "",
        "tracked_chunks": 0,
        "outdated_chunks": [],
        "models_used": {},
        "versions_seen": [],
        "current_glossary_hash": "",
    }
    if not os.path.isdir(book_dir):
        return out

    db_path = ""
    for fn in os.listdir(book_dir):
        if fn.lower().endswith("_terminology_history.sqlite") and os.path.isfile(os.path.join(book_dir, fn)):
            db_path = os.path.join(book_dir, fn)
            out["db_file"] = fn
            break
    if not db_path:
        return out

    active_dict: dict[str, str] = {}
    for e in glossary_entries or []:
        orig = (e.get("original") or "").strip()
        val = (e.get("human_edit") or e.get("ai_edit") or e.get("translation") or "").strip()
        if len(orig) >= 2 and val:
            active_dict[orig] = val
    g_canon = json.dumps(active_dict, ensure_ascii=False, sort_keys=True)
    cur_g_hash = hashlib.sha1(g_canon.encode("utf-8")).hexdigest()[:8] if active_dict else ""
    out["current_glossary_hash"] = cur_g_hash

    try:
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT chunk_idx, stage, engine_model, bundle_version, glossary_hash, rules_hash, created_at "
                "FROM chunk_versions ORDER BY id ASC"
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        return out

    out["has_db"] = True
    latest: dict[int, dict] = {}
    models_cnt: Counter = Counter()
    versions_set: set[str] = set()

    for r in rows:
        c_idx = int(r[0])
        latest[c_idx] = {
            "chunk_idx": c_idx,
            "stage": r[1],
            "engine_model": r[2] or "",
            "bundle_version": r[3] or "",
            "glossary_hash": r[4] or "",
            "rules_hash": r[5] or "",
            "created_at": r[6] or "",
        }
        if r[2]:
            models_cnt[f"{r[1]}:{r[2]}"] += 1
        if r[3]:
            versions_set.add(r[3])

    out["tracked_chunks"] = len(latest)
    out["models_used"] = dict(models_cnt.most_common(12))
    out["versions_seen"] = sorted(versions_set)

    if cur_g_hash:
        outdated = [
            c_idx for c_idx, rec in sorted(latest.items())
            if rec.get("glossary_hash") and rec["glossary_hash"] != cur_g_hash
        ]
        out["outdated_chunks"] = outdated
    else:
        # Jeśli nie ma glosariusza w folderze, wykryj niespójność między różnymi hashami w samej bazie
        g_hashes = [rec["glossary_hash"] for rec in latest.values() if rec.get("glossary_hash")]
        if len(set(g_hashes)) > 1:
            newest_hash = g_hashes[-1]
            out["outdated_chunks"] = [
                c_idx for c_idx, rec in sorted(latest.items())
                if rec.get("glossary_hash") != newest_hash
            ]

    return out


# ============================================================
# MODUŁ 1 i 2: AUDYT PLIKU KOŃCOWEGO (HTML + PDF) ORAZ GRAFIK I PODPISÓW AI
# ============================================================
def _compute_image_sig(img_path: str):
    if not img_path or not os.path.isfile(img_path):
        return None
    try:
        from PIL import Image

        def _dh(pil_g):
            px = pil_g.resize((9, 8), Image.Resampling.BILINEAR).tobytes()
            bits = 0
            for row in range(8):
                off = row * 9
                for col in range(8):
                    bits = (bits << 1) | (1 if px[off + col] > px[off + col + 1] else 0)
            return bits

        with Image.open(img_path) as im:
            w, h = im.size
            aspect = w / max(1.0, float(h))
            gray = im.convert("L")
            full_h = _dh(gray)
            mx, my = int(w * 0.10), int(h * 0.10)
            cropped = gray.crop((mx, my, max(mx + 4, w - mx), max(my + 4, h - my)))
            center_h = _dh(cropped)
            vec_raw = list(cropped.resize((12, 12), Image.Resampling.BILINEAR).tobytes())
            mean_v = sum(vec_raw) / len(vec_raw)
            norm_v = [v - mean_v for v in vec_raw]
            denom = math.sqrt(sum(v * v for v in norm_v)) or 1.0
            unit_v = tuple(v / denom for v in norm_v)
            return (full_h, center_h, unit_v, aspect)
    except Exception:
        return None


def _is_duplicate_visual_sig(sig, seen_sigs: list, max_dist: int = 10) -> tuple[bool, str]:
    if sig is None:
        return False, ""
    fh, ch, uv, asp = sig
    for prev_name, pfh, pch, puv, pasp in seen_sigs:
        if (fh ^ pfh).bit_count() <= max_dist:
            return True, prev_name
        if (ch ^ pch).bit_count() <= 8 and min(asp, pasp) / max(asp, pasp, 0.01) >= 0.78:
            return True, prev_name
        if min(asp, pasp) / max(asp, pasp, 0.01) >= 0.80:
            corr = sum(a * b for a, b in zip(uv, puv))
            if corr >= 0.945 and (ch ^ pch).bit_count() <= 14:
                return True, prev_name
    return False, ""


def _figure_has_adjacent_original_caption(fig_tag) -> str:
    """Zwraca tekst sąsiedniego oryginalnego podpisu autora obok <figure>, lub '' jeśli brak."""
    for fc in fig_tag.find_all("figcaption"):
        cls = fc.get("class") or []
        if "ai-caption" not in cls:
            txt = fc.get_text(" ", strip=True)
            if txt and not DEBUG_IMG_CAP_RE.search(txt):
                return txt

    def _next_meaningful(node, backward: bool = False):
        cur = node.previous_sibling if backward else node.next_sibling
        steps = 0
        while cur is not None and steps < 5:
            steps += 1
            if isinstance(cur, Tag):
                if cur.name in ("figure", "img", "h1", "h2", "h3", "h4"):
                    return None
                txt = cur.get_text(" ", strip=True)
                if txt:
                    return cur
            cur = cur.previous_sibling if backward else cur.next_sibling
        return None

    for is_after, neigh in ((True, _next_meaningful(fig_tag, backward=False)), (False, _next_meaningful(fig_tag, backward=True))):
        if neigh is None or neigh.name != "p":
            continue
        txt = re.sub(r"\s+", " ", neigh.get_text(" ", strip=True)).strip()
        if not txt or len(txt) < 6 or len(txt) > 145:
            continue
        if CAPTION_PREFIX_RE.match(txt):
            return txt
        words = txt.split()
        # Bez wyraźnego prefiksu (Rys./Si-Fu/1)): podpis zazwyczaj NIE kończy się kropką i stoi po obrazku (lub jest krótki <= 72 zn.)
        if is_after and len(txt) <= 72 and 2 <= len(words) <= 11 and not txt.startswith(("—", "–", "-", "„", '"')) and not txt.endswith((".", "!", "?")):
            return txt
    return ""


def _is_toc_like_line(txt: str) -> bool:
    t = (txt or "").strip()
    if len(t) < 4 or len(t) > 155:
        return False
    if re.search(r"(?:[\.\s\-–—]{2,}|(?:pag|str|p|s)\.\s*|\s+)(\d{1,4})\s*$", t, flags=re.IGNORECASE):
        if not re.search(r"[.!?]\s+\d{1,4}\s*$", t):
            return True
    return False


def _detect_duplicate_toc_in_final_soup(soup: BeautifulSoup, toc_titles: list[str]) -> list[str]:
    """Wykrywa zdublowany stary spis treści w treści finalnego HTML (poza <nav id='toc-page'>)."""
    hits: list[str] = []
    norm_titles = [strip_leading_num(normalize_text(t)) for t in (toc_titles or []) if len(normalize_text(t)) >= 4]

    for nav_el in soup.find_all("nav"):
        if nav_el.get("id") == "toc-page":
            continue
        if len(nav_el.find_all(["li", "a"])) >= 3:
            hits.append(_clip(nav_el.get_text(" ", strip=True), 180))

    for hdr in soup.find_all(["h1", "h2", "h3", "h4", "p"]):
        if hdr.find_parent("nav", id="toc-page") or hdr.find_parent(id="glossary-appendix"):
            continue
        raw = hdr.get_text(" ", strip=True)
        clean_h = raw.strip(" .:;-–—")
        is_hdr = bool(TOC_HEADER_RE.fullmatch(clean_h))
        is_glued = (not is_hdr and hdr.name == "p") and bool(GLUED_TRAILING_TOC_HDR_RE.search(raw))
        if not is_hdr and not is_glued:
            continue
        cnt = 0
        sib = hdr.next_sibling
        steps = 0
        while sib is not None and steps < 25:
            steps += 1
            if isinstance(sib, Tag):
                tname = (sib.name or "").lower()
                if tname in ("figure", "img"):
                    sib = sib.next_sibling
                    continue
                if tname in ("ul", "ol"):
                    cnt += len(sib.find_all("li"))
                elif tname in ("p", "h1", "h2", "h3", "h4"):
                    st = sib.get_text(" ", strip=True)
                    if _is_toc_like_line(st) or (
                        norm_titles and len(st) <= 120
                        and any(heading_match_score(strip_leading_num(normalize_text(st)), nt) >= 0.72 for nt in norm_titles)
                    ):
                        cnt += 1
                    elif len(st) >= 160:
                        break
            sib = sib.next_sibling
        if cnt >= 3:
            hits.append(f"{_clip(raw, 80)} (+{cnt} pozycji TOC)")

    return hits


def _extract_pdf_outline_flat(pdf_path: str) -> list[tuple[str, int]]:
    """Odczytuje płaską listę zakładek PDF (tytuł, strona 1-bazowa)."""
    out: list[tuple[str, int]] = []
    try:
        reader = PdfReader(pdf_path)

        def _walk(items):
            for it in items:
                if isinstance(it, list):
                    _walk(it)
                else:
                    try:
                        title = str(getattr(it, "title", "") or "").strip()
                        pg = reader.get_destination_page_number(it)
                        if title and pg is not None and pg >= 0:
                            out.append((title, int(pg) + 1))
                    except Exception:
                        continue

        if reader.outline:
            _walk(reader.outline)
    except Exception:
        pass
    return out


# ============================================================
# v1.7.5: RZECZYWISTY AUDYT WYRENDEROWANEGO PLIKU .PDF (pypdf)
# ============================================================
PDF_READER_BAR_RE = re.compile(r"(?:^|\s)A\s?[-+−](?=\s|$)")
PDF_IMAGE_WORD_LINE_RE = re.compile(r"^\s*image(?:\s+image)*\s*$", flags=re.IGNORECASE)
PDF_SINGLE_LETTER_RE = re.compile(r"^[^\W\d_]$")


def _empty_pdf_audit() -> dict:
    return {
        "checked": False,
        "pdf_path": "",
        "source": "",
        "pages": 0,
        "cover_file_present": False,
        "page1_images": None,
        "page1_reader_bar": False,
        "cover_issue": False,
        "glossary_vertical_runs": 0,
        "image_word_leaks": 0,
        "bookmarks_total": 0,
        "bookmarks_missing": False,
        "bookmarks_blank_targets": 0,
        "bookmarks_out_of_order": 0,
        "error": "",
    }


def _find_backup_root_sibling_pdf_out(book_dir: str) -> str:
    """Zwraca ścieżkę katalogu pdf_out/ leżącego obok najbliższego nadrzędnego backup/ (lub '' jeśli brak)."""
    cur = os.path.abspath(book_dir)
    for _ in range(6):
        parent = os.path.dirname(cur)
        if os.path.basename(cur).lower() == "backup":
            cand = os.path.join(parent, "pdf_out")
            return cand if os.path.isdir(cand) else ""
        if not parent or parent == cur:
            break
        cur = parent
    return ""


def locate_final_book_pdf(book_dir: str, final_html_file: str = "") -> tuple[str, str]:
    """
    Szuka gotowego PDF książki: najpierw w skanowanym folderze backupu, potem po tej samej nazwie w pdf_out/ obok backup/.
    Zwraca (ścieżka, źródło: 'backup' | 'pdf_out' | '').
    """
    try:
        local = [
            os.path.join(book_dir, fn) for fn in os.listdir(book_dir)
            if fn.lower().endswith(".pdf") and "_chunk_" not in fn.lower() and os.path.isfile(os.path.join(book_dir, fn))
        ]
    except OSError:
        local = []
    if local:
        local.sort(key=lambda p: os.path.getsize(p), reverse=True)
        return local[0], "backup"

    out_dir = _find_backup_root_sibling_pdf_out(book_dir)
    if not out_dir:
        return "", ""
    folder_name = os.path.basename(os.path.normpath(book_dir))
    stems: list[str] = []
    if final_html_file:
        stems.append(os.path.splitext(os.path.basename(final_html_file))[0])
    stems.append(folder_name)
    for stem in stems:
        for cand in (os.path.join(out_dir, f"{stem}.pdf"), os.path.join(out_dir, stem, f"{stem}.pdf")):
            if os.path.isfile(cand):
                return cand, "pdf_out"
    sub = os.path.join(out_dir, folder_name)
    if os.path.isdir(sub):
        try:
            subs = [
                os.path.join(sub, fn) for fn in os.listdir(sub)
                if fn.lower().endswith(".pdf") and "_chunk_" not in fn.lower()
            ]
        except OSError:
            subs = []
        if subs:
            subs.sort(key=lambda p: os.path.getsize(p), reverse=True)
            return subs[0], "pdf_out"
    return "", ""


def _pdf_page_image_count(page) -> int:
    """Liczy obrazy (XObject /Image, także zagnieżdżone w /Form) na stronie PDF bez dekodowania pikseli."""
    def _count(res, depth: int) -> int:
        if res is None or depth > 3:
            return 0
        try:
            res = res.get_object()
            xobjs = res.get("/XObject")
            if xobjs is None:
                return 0
            xobjs = xobjs.get_object()
        except Exception:
            return 0
        cnt = 0
        for key in list(xobjs.keys()):
            try:
                xo = xobjs[key].get_object()
                sub = xo.get("/Subtype")
                if sub == "/Image":
                    cnt += 1
                elif sub == "/Form":
                    cnt += _count(xo.get("/Resources"), depth + 1)
            except Exception:
                continue
        return cnt
    try:
        return _count(page.get("/Resources"), 0)
    except Exception:
        return 0


def _pdf_page_text(page) -> str:
    try:
        return page.extract_text() or ""
    except Exception:
        return ""


def audit_rendered_pdf(
    pdf_path: str,
    book_dir: str,
    outline: list[tuple[str, int]],
    expects_toc: bool,
    issues: list[dict],
) -> dict:
    """
    Audyt gotowego .pdf: 1) okładka / wyciek paska czytnika na str. 1, 2) pionowe łamanie liter w tabeli Glosariusza
    (ostatnie 5 stron), 3) pozostałości napisu 'image', 4) zakładki Outline (obecność, puste strony docelowe, kolejność).
    """
    aud = _empty_pdf_audit()
    aud["pdf_path"] = pdf_path
    try:
        reader = PdfReader(pdf_path)
        pages = reader.pages
        n_pages = len(pages)
    except Exception as e:
        aud["error"] = str(e)
        _add_snippet(issues, "warning", "pdf_io", f"Nie można odczytać finalnego PDF: {e}", os.path.basename(pdf_path))
        return aud
    aud["checked"] = True
    aud["pages"] = n_pages
    if n_pages == 0:
        return aud

    texts: dict[int, str] = {}

    def _txt(i: int) -> str:
        if i not in texts:
            texts[i] = _pdf_page_text(pages[i])
        return texts[i]

    # 1. Strona 1: okładka i wyciek paska UI czytnika (A- / A+)
    try:
        cover_present = any(
            re.search(r"_cover\.[a-z0-9]{2,5}$", fn, flags=re.IGNORECASE)
            for fn in os.listdir(book_dir)
            if os.path.isfile(os.path.join(book_dir, fn))
        )
    except OSError:
        cover_present = False
    aud["cover_file_present"] = cover_present
    p1_txt = _txt(0)
    p1_imgs = _pdf_page_image_count(pages[0])
    aud["page1_images"] = p1_imgs
    aud["page1_reader_bar"] = bool(PDF_READER_BAR_RE.search(p1_txt))
    if cover_present and (aud["page1_reader_bar"] or p1_imgs == 0):
        aud["cover_issue"] = True
        why = []
        if aud["page1_reader_bar"]:
            why.append("tekst paska czytnika A-/A+")
        if p1_imgs == 0:
            why.append("0 grafik na str. 1")
        _add_snippet(
            issues, "critical", "pdf_cover",
            "PDF str. 1: wyciek paska czytnika / brak okładki na 1. stronie",
            f"{', '.join(why)} | {_clip(p1_txt, 120)}",
        )

    # 2. Tabela Glosariusza: pionowe łamanie liter (≥ 5 kolejnych jednoliterowych wierszy) na ostatnich 5 stronach
    for pi in range(max(0, n_pages - 5), n_pages):
        lines_p = [ln.strip() for ln in _txt(pi).splitlines()]
        lines_p = [ln for ln in lines_p if ln]
        run: list[str] = []
        for ln in lines_p + [""]:
            if PDF_SINGLE_LETTER_RE.match(ln):
                run.append(ln)
                continue
            if len(run) >= 5:
                aud["glossary_vertical_runs"] += 1
                _add_snippet(
                    issues, "critical", "pdf_gloss_layout",
                    f"PDF str. {pi + 1}: błąd układu tabeli Glosariusza (pionowe łamanie liter, {len(run)} wierszy)",
                    "\\n".join(run[:14]),
                )
            run = []

    # 3. Pozostałości napisu 'image' / 'image image' w tekście stron
    first_img_hit = ""
    for pi in range(n_pages):
        for ln in _txt(pi).splitlines():
            if PDF_IMAGE_WORD_LINE_RE.match(ln):
                aud["image_word_leaks"] += 1
                if not first_img_hit:
                    first_img_hit = f"str. {pi + 1}: „{ln.strip()}”"
    if aud["image_word_leaks"]:
        _add_snippet(
            issues, "warning", "pdf_image_word",
            f"Pozostałe napisy 'image' w wyrenderowanym PDF ({aud['image_word_leaks']}x)",
            first_img_hit,
        )

    # 4. Zakładki PDF (Outline): obecność, puste strony docelowe, kolejność stron
    aud["bookmarks_total"] = len(outline)
    if expects_toc and not outline:
        aud["bookmarks_missing"] = True
        _add_snippet(
            issues, "critical", "pdf_toc_missing",
            "Finalny PDF nie ma wbudowanych zakładek (Outline), choć książka ma spis treści",
            os.path.basename(pdf_path),
        )
    prev_pg = 0
    blank_seen: set[int] = set()
    for b_title, b_pg in outline:
        if prev_pg > 0 and b_pg < prev_pg:
            aud["bookmarks_out_of_order"] += 1
        else:
            prev_pg = b_pg
        pi = b_pg - 1
        if 0 <= pi < n_pages and pi not in blank_seen:
            body = re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", _txt(pi))
            if len(body) < 3 and _pdf_page_image_count(pages[pi]) == 0:
                blank_seen.add(pi)
                aud["bookmarks_blank_targets"] += 1
                _add_snippet(
                    issues, "warning", "pdf_toc_blank",
                    "Zakładka PDF prowadzi na pustą stronę",
                    f"„{b_title}” → str. {b_pg}",
                )
    return aud


def audit_final_book_files(
    book_dir: str,
    running_headers: set[str],
    sum_pdf_chars: int,
    sum_html_chars: int,
    prog_data: dict | None,
) -> dict:
    """
    Przeprowadza pełny audyt wynikowego pliku .html oraz .pdf w folderze książki:
    1) objętość vs oryginał,
    2) zdublowany stary Spis treści,
    3) klikalność, formatowanie (<h1>–<h4> vs <p>/<span>) i kolejność (monotoniczność) zakładek HTML i PDF,
    4) pozostałe żywe paginy / Copyright, wycieki JSON i tagów myślenia (<think>),
    5) grafiki: brakujące pliki, puste sloty, żółte podpisy debugowe, duplikaty wizualne (dHash),
       śmieci OCR przy zdjęciach oraz kontrola AI Image Captioning vs oryginał 1:1.
    """
    res: dict = {
        "has_final_html": False,
        "final_html_file": "",
        "final_html_chars": 0,
        "final_pct": None,
        "volume_drop_pp": None,
        "has_final_pdf": False,
        "final_pdf_file": "",
        "toc_total_links": 0,
        "toc_dead_links": 0,
        "toc_heading_targets": 0,
        "toc_p_targets": 0,
        "toc_fallback_targets": 0,
        "toc_out_of_order": 0,
        "pdf_bookmarks_total": 0,
        "pdf_bookmarks_out_of_order": 0,
        "pdf_audit": _empty_pdf_audit(),
        "duplicate_toc_blocks": 0,
        "running_header_leaks": 0,
        "json_leak_final": False,
        "think_leak_final": 0,
        "images": {
            "total": 0,
            "missing_files": 0,
            "empty_slots": 0,
            "debug_captions": 0,
            "visual_duplicates": 0,
            "ocr_noise_near_img": 0,
            "orig_captions": 0,
            "ai_captions": 0,
            "caption_collisions": 0,
            "uncaptioned": 0,
        },
        "issues": [],
    }

    if not os.path.isdir(book_dir):
        return res

    # Znajdź finalny HTML (nie _chunk_) i finalny PDF (nie _chunk_)
    final_htmls = [
        os.path.join(book_dir, fn) for fn in os.listdir(book_dir)
        if fn.lower().endswith(".html") and "_chunk_" not in fn.lower() and os.path.isfile(os.path.join(book_dir, fn))
    ]
    final_pdfs = [
        os.path.join(book_dir, fn) for fn in os.listdir(book_dir)
        if fn.lower().endswith(".pdf") and "_chunk_" not in fn.lower() and os.path.isfile(os.path.join(book_dir, fn))
    ]
    final_htmls.sort(key=lambda p: os.path.getsize(p), reverse=True)
    final_pdfs.sort(key=lambda p: os.path.getsize(p), reverse=True)

    issues = res["issues"]

    if final_htmls:
        fhtml_path = final_htmls[0]
        res["has_final_html"] = True
        res["final_html_file"] = os.path.basename(fhtml_path)
        try:
            with open(fhtml_path, "r", encoding="utf-8", errors="replace") as fh:
                raw_fin = fh.read()
        except Exception as e:
            _add_snippet(issues, "critical", "final_io", f"Błąd odczytu finalnego HTML: {e}", "")
            raw_fin = ""

        if raw_fin:
            soup_fin = extract_visible_body_soup(raw_fin)
            fin_plain = extract_visible_body_text(soup_fin)
            res["final_html_chars"] = len(fin_plain)

            # 1. Objętość końcowa vs suma PDF i suma paczek
            if sum_pdf_chars >= 1000:
                fin_pct = (len(fin_plain) / sum_pdf_chars) * 100.0
                tot_pct = (sum_html_chars / sum_pdf_chars) * 100.0 if sum_html_chars else 0.0
                drop_pp = tot_pct - fin_pct
                res["final_pct"] = round(fin_pct, 1)
                res["volume_drop_pp"] = round(drop_pp, 1)
                if fin_pct < 78.0 or drop_pp > 8.0:
                    _add_snippet(
                        issues, "critical", "final_volume",
                        f"Finalny HTML stracił tekst: {fin_pct:.1f}% oryginału (spadek o {drop_pp:.1f} p.p. względem paczek)",
                        f"{res['final_html_file']}: {len(fin_plain):,} zn. / {sum_pdf_chars:,} zn. PDF",
                    )

            # 2. Wycieki JSON / <think> / chatter w pliku końcowym
            raw_body_txt = soup_fin.get_text(" ", strip=True)
            if '"output":' in raw_body_txt:
                res["json_leak_final"] = True
                m_j = re.search(r'.{0,40}"output"\s*:\s*.{0,120}', raw_body_txt)
                _add_snippet(
                    issues, "critical", "final_json",
                    'Wyciek surowego JSON ("output":) w finalnym pliku HTML',
                    m_j.group(0) if m_j else '"output":',
                )
            th_hits = list(THINK_LEAK_RE.finditer(raw_fin))
            if th_hits:
                res["think_leak_final"] = len(th_hits)
                _add_snippet(
                    issues, "critical", "final_think",
                    f"Wyciek tagów myślenia / komentarza AI w finalnym HTML ({len(th_hits)}x)",
                    raw_fin[max(0, th_hits[0].start() - 20): th_hits[0].end() + 120],
                )

            # 3. Analiza zakładek HTML (<nav id="toc-page">) — klikalność, formatowanie, monotoniczność
            toc_nav = soup_fin.find("nav", id="toc-page")
            toc_titles_found: list[str] = []
            if toc_nav:
                all_tags = list(soup_fin.find_all(True))
                id_to_pos: dict[str, tuple[int, Tag]] = {}
                for pos_i, tg in enumerate(all_tags):
                    tid = tg.get("id")
                    if tid and tid not in id_to_pos:
                        id_to_pos[str(tid)] = (pos_i, tg)

                links = toc_nav.find_all("a", href=True)
                res["toc_total_links"] = len(links)
                prev_pos = -1
                prev_title = ""
                for a_el in links:
                    href = str(a_el.get("href") or "").strip()
                    l_title = a_el.get_text(" ", strip=True)
                    toc_titles_found.append(l_title)
                    if not href.startswith("#"):
                        continue
                    tid = href[1:]
                    if tid not in id_to_pos:
                        res["toc_dead_links"] += 1
                        _add_snippet(
                            issues, "critical", "toc_dead",
                            f"Martwa zakładka TOC (#{tid} nie istnieje w dokumencie)",
                            l_title,
                        )
                        continue
                    pos_i, target_el = id_to_pos[tid]
                    tname = (target_el.name or "").lower()
                    if tid in ("cover-page", "glossary-appendix"):
                        res["toc_heading_targets"] += 1
                    elif tname in ("h1", "h2", "h3", "h4"):
                        res["toc_heading_targets"] += 1
                    elif tname == "p":
                        res["toc_p_targets"] += 1
                        _add_snippet(
                            issues, "warning", "toc_unformatted",
                            "Zakładka TOC prowadzi do zwykłego <p> zamiast <h2>",
                            f"{l_title} → {_clip(target_el.get_text(' ', strip=True), 100)}",
                        )
                    else:
                        res["toc_fallback_targets"] += 1
                        _add_snippet(
                            issues, "warning", "toc_fallback",
                            f"Zakładka TOC na zapasowej kotwicy <{tname}>",
                            l_title,
                        )

                    if tid not in ("cover-page", "glossary-appendix"):
                        if prev_pos != -1 and pos_i < prev_pos:
                            res["toc_out_of_order"] += 1
                            _add_snippet(
                                issues, "critical", "toc_order",
                                "Pomieszana kolejność zakładek w HTML (skok wstecz)",
                                f"„{prev_title}” (poz. {prev_pos}) → „{l_title}” (poz. {pos_i})",
                            )
                        else:
                            prev_pos = pos_i
                            prev_title = l_title

            # 4. Zdublowany spis treści w treści książki
            if prog_data and isinstance(prog_data.get("toc_translated"), list):
                for it in prog_data["toc_translated"]:
                    if isinstance(it, list) and len(it) > 1:
                        toc_titles_found.append(str(it[1]))
            dup_tocs = _detect_duplicate_toc_in_final_soup(soup_fin, toc_titles_found)
            res["duplicate_toc_blocks"] = len(dup_tocs)
            for dt in dup_tocs:
                _add_snippet(issues, "critical", "dup_toc", "Zdublowany stary Spis treści wewnątrz książki", dt)

            # 5. Pozostałe żywe paginy i stopki Copyright (samodzielne i sklejone w tekście)
            rh_leaks = 0
            for p_el in soup_fin.find_all(["p", "h1", "h2", "h3", "h4"]):
                if p_el.find_parent("nav", id="toc-page") or p_el.find_parent("aside", class_="colophon-box"):
                    continue
                pt = p_el.get_text(" ", strip=True)
                if not pt:
                    continue
                m_cp = COPYRIGHT_LINE_RE.search(pt)
                if m_cp and not pt.lower().startswith(("wszelkie prawa", "all rights reserved")):
                    # Ignoruj prawdziwą stronę redakcyjną (pierwsze 15 akapitów książki)
                    rh_leaks += 1
                    _add_snippet(issues, "warning", "running_hdr", "Pozostała stopka/pagina Copyright", pt)
                elif running_headers and len(pt) <= 105:
                    n_pt = normalize_text(_strip_running_header_digits(pt))
                    if n_pt in running_headers:
                        rh_leaks += 1
                        _add_snippet(issues, "warning", "running_hdr", "Nieusunięta żywa pagina", pt)
            res["running_header_leaks"] = rh_leaks

            # 6. Audyt grafik, duplikatów wizualnych (dHash), OCR tła i AI Image Captioning
            img_stats = res["images"]
            img_stats["empty_slots"] = len(soup_fin.find_all("div", class_="docling-image-slot"))
            if img_stats["empty_slots"] > 0:
                _add_snippet(
                    issues, "warning", "img_slot",
                    f"Puste sloty po grafikach Doclinga ({img_stats['empty_slots']} szt.)",
                    '<div class="docling-image-slot"></div>',
                )

            seen_visual_sigs: list = []
            seen_srcs: set[str] = set()
            for img in soup_fin.find_all("img"):
                cls_im = img.get("class") or []
                if "html-print-wm" in cls_im or img.find_parent(id="cover-page"):
                    continue
                src = (img.get("src") or "").strip()
                if not src or src.startswith(("http://", "https://", "data:")):
                    continue
                img_stats["total"] += 1
                abs_img = os.path.normpath(os.path.join(book_dir, src))
                if not os.path.isfile(abs_img):
                    img_stats["missing_files"] += 1
                    _add_snippet(issues, "critical", "img_missing", "Brakujący plik grafiki z <img>", src)
                else:
                    if src in seen_srcs:
                        img_stats["visual_duplicates"] += 1
                        _add_snippet(issues, "warning", "img_dup", "Zdublowana grafika (identyczny plik)", src)
                    else:
                        seen_srcs.add(src)
                        sig = _compute_image_sig(abs_img)
                        is_dup, prev_n = _is_duplicate_visual_sig(sig, seen_visual_sigs)
                        if is_dup:
                            img_stats["visual_duplicates"] += 1
                            _add_snippet(
                                issues, "warning", "img_dup",
                                "Wizualny duplikat grafiki (dHash — np. Docling vs pypdf)",
                                f"{os.path.basename(src)}  ≈  {prev_n}",
                            )
                        elif sig is not None:
                            seen_visual_sigs.append((os.path.basename(src), *sig))

            for fig in soup_fin.find_all("figure", class_="image-zone"):
                ai_fc = fig.find("figcaption", class_="ai-caption")
                any_fc = fig.find("figcaption")
                if any_fc and DEBUG_IMG_CAP_RE.search(any_fc.get_text(" ", strip=True)):
                    img_stats["debug_captions"] += 1
                    _add_snippet(
                        issues, "warning", "img_debug_cap",
                        "Pozostały żółty podpis debugowy pod grafiką",
                        any_fc.get_text(" ", strip=True),
                    )
                orig_cap_txt = _figure_has_adjacent_original_caption(fig)
                if ai_fc and ai_fc.get_text(" ", strip=True):
                    img_stats["ai_captions"] += 1
                    if orig_cap_txt:
                        img_stats["caption_collisions"] += 1
                        _add_snippet(
                            issues, "warning", "img_cap_collision",
                            "Kolizja: AI dopisało podpis pod zdjęciem, które ma oryginalny podpis 1:1",
                            f"AI: „{ai_fc.get_text(' ', strip=True)}” | Oryginał: „{orig_cap_txt}”",
                        )
                elif orig_cap_txt:
                    img_stats["orig_captions"] += 1
                else:
                    img_stats["uncaptioned"] += 1

            img_stats["ocr_noise_near_img"] = detect_photo_ocr_noise(soup_fin, snippets_out=issues)

    # 7. Audyt finalnego pliku PDF (backup/ → fallback pdf_out/ obok backup/): okładka, Glosariusz, 'image', zakładki
    fpdf_src = "backup" if final_pdfs else ""
    if not final_pdfs:
        alt_pdf, alt_src = locate_final_book_pdf(book_dir, res.get("final_html_file") or "")
        if alt_pdf:
            final_pdfs = [alt_pdf]
            fpdf_src = alt_src
    if final_pdfs:
        fpdf_path = final_pdfs[0]
        res["has_final_pdf"] = True
        res["final_pdf_file"] = os.path.basename(fpdf_path)
        outline = _extract_pdf_outline_flat(fpdf_path)
        expects_toc = bool(res.get("toc_total_links")) or bool(
            prog_data and isinstance(prog_data.get("toc_translated"), list) and prog_data["toc_translated"]
        )
        res["pdf_audit"] = audit_rendered_pdf(fpdf_path, book_dir, outline, expects_toc, issues)
        res["pdf_audit"]["source"] = fpdf_src
        res["pdf_bookmarks_total"] = len(outline)
        prev_pg = 0
        prev_t = ""
        for b_title, b_pg in outline:
            if prev_pg > 0 and b_pg < prev_pg:
                res["pdf_bookmarks_out_of_order"] += 1
                _add_snippet(
                    issues, "critical", "pdf_toc_order",
                    "Pomieszana kolejność zakładek w finalnym PDF (cofnięcie strony)",
                    f"„{prev_t}” (str. {prev_pg}) → „{b_title}” (str. {b_pg})",
                )
            else:
                prev_pg = b_pg
                prev_t = b_title

    return res


# ============================================================
# TOC CHECK DLA PACZEK ROBOCZYCH (Z WYCINKAMI)
# ============================================================
def _extract_chapter_num(title: str) -> str:
    m = re.match(r"^\s*(\d{1,3})(?:[\.\)\-–—:]|\s+|$)", (title or "").strip())
    return m.group(1) if m else ""


def _check_toc_headings_for_book(
    chunk_soups: dict[int, BeautifulSoup],
    prog_data: dict | None,
    chunk_pdfs: dict[int, str],
    running_headers: set[str] | None = None,
) -> tuple[dict[int, list[str]], dict[int, list[tuple[str, str]]], int]:
    missing_by_chunk: dict[int, list[str]] = {}
    unformatted_by_chunk: dict[int, list[tuple[str, str]]] = {}
    skipped_absent_toc = 0

    if not prog_data or not isinstance(prog_data.get("toc_translated"), list) or not prog_data["toc_translated"]:
        return missing_by_chunk, unformatted_by_chunk, 0

    toc = prog_data["toc_translated"]
    chunk_size = int(prog_data.get("chunk_size") or 5)
    sorted_chunks = sorted(chunk_soups.keys())
    if not sorted_chunks:
        return missing_by_chunk, unformatted_by_chunk, 0

    start_page_offset = 2
    if 1 in chunk_pdfs:
        try:
            p1_cnt = len(PdfReader(chunk_pdfs[1]).pages)
            if p1_cnt > chunk_size:
                start_page_offset = 1
        except Exception:
            pass

    rh_set = running_headers or set()

    chunk_headings: dict[int, list[str]] = {}
    chunk_paras: dict[int, list[tuple[str, str]]] = {}
    chunk_chap_nums: dict[int, set[str]] = {}
    for c_idx, sp in chunk_soups.items():
        hs = []
        ps = []
        cnums: set[str] = set()
        for h in sp.find_all(["h1", "h2", "h3", "h4"]):
            raw_h = h.get_text(" ", strip=True)
            if raw_h:
                hs.append(normalize_text(raw_h))
                cn = _extract_chapter_num(raw_h)
                if cn:
                    cnums.add(cn)
        for p in sp.find_all("p"):
            raw_p = p.get_text(" ", strip=True)
            if raw_p:
                ps.append((normalize_text(raw_p), raw_p))
                if len(raw_p) <= 110 and not raw_p.endswith((".", "!", "?", ";", ",")):
                    cn = _extract_chapter_num(raw_p)
                    if cn:
                        cnums.add(cn)
        chunk_headings[c_idx] = hs
        chunk_paras[c_idx] = ps
        chunk_chap_nums[c_idx] = cnums

    for item in toc:
        if not isinstance(item, list) or len(item) < 3:
            continue
        tr_title = str(item[1] or "").strip()
        try:
            orig_page = int(item[2])
        except Exception:
            continue
        orig_title = str(item[3] if len(item) > 3 else tr_title).strip()

        if rh_set:
            t_rh_o = normalize_text(_strip_running_header_digits(orig_title))
            t_rh_t = normalize_text(_strip_running_header_digits(tr_title))
            if any(
                (cand and (cand == rh or difflib.SequenceMatcher(None, cand, rh).ratio() >= 0.85))
                for cand in (t_rh_o, t_rh_t)
                for rh in rh_set
            ):
                continue

        norm_tr = strip_leading_num(normalize_text(tr_title))
        norm_orig = strip_leading_num(normalize_text(orig_title))
        if len(norm_tr) < 4:
            continue

        est_chunk = max(1, ((max(0, orig_page - start_page_offset)) // max(1, chunk_size)) + 1)
        if est_chunk not in chunk_soups:
            skipped_absent_toc += 1
            continue

        search_chunks = [c for c in sorted_chunks if abs(c - est_chunk) <= 2]

        found_as_heading = False
        found_as_plain_p_chunk = -1
        found_raw_p = ""

        for c_idx in search_chunks:
            if any(heading_match_score(h, norm_tr, norm_orig) >= 0.62 for h in chunk_headings[c_idx]):
                found_as_heading = True
                break

        if found_as_heading:
            continue

        def _is_glued_at_start(p_norm: str, ref: str) -> bool:
            if not ref or len(ref) < 4:
                return False
            p_no_num = strip_leading_num(p_norm)
            if p_norm.startswith(ref + " ") or p_no_num.startswith(ref + " ") or p_norm == ref or p_no_num == ref:
                if len(ref.split()) == 1:
                    return len(p_norm) <= 85 or p_no_num != p_norm
                return True
            return False

        for c_idx in search_chunks:
            for p_norm, raw_p in chunk_paras[c_idx]:
                if (
                    (len(p_norm) <= 110 and heading_match_score(p_norm, norm_tr, norm_orig) >= 0.72)
                    or _is_glued_at_start(p_norm, norm_tr)
                    or _is_glued_at_start(p_norm, norm_orig)
                ):
                    found_as_plain_p_chunk = c_idx
                    found_raw_p = raw_p
                    break
            if found_as_plain_p_chunk != -1:
                break

        if found_as_plain_p_chunk != -1:
            unformatted_by_chunk.setdefault(found_as_plain_p_chunk, []).append((tr_title, found_raw_p))
        else:
            chap_num = _extract_chapter_num(orig_title) or _extract_chapter_num(tr_title)
            if chap_num:
                near_chunks = [c for c in sorted_chunks if abs(c - est_chunk) <= 1]
                if any(chap_num in chunk_chap_nums[c] for c in near_chunks):
                    continue

            found_anywhere = False
            for c_idx in sorted_chunks:
                if any(heading_match_score(h, norm_tr, norm_orig) >= 0.74 for h in chunk_headings[c_idx]):
                    found_anywhere = True
                    break
                for p_norm, raw_p in chunk_paras[c_idx]:
                    if (
                        (len(p_norm) <= 110 and heading_match_score(p_norm, norm_tr, norm_orig) >= 0.76)
                        or _is_glued_at_start(p_norm, norm_tr)
                    ):
                        found_anywhere = True
                        unformatted_by_chunk.setdefault(c_idx, []).append((tr_title, raw_p))
                        break
                if found_anywhere:
                    break
            if not found_anywhere:
                missing_by_chunk.setdefault(est_chunk, []).append(f"{tr_title} (str. {orig_page})")

    return missing_by_chunk, unformatted_by_chunk, skipped_absent_toc


# ============================================================
# MODUŁ 4: OCENA PUNKTOWA (SCORE 0–100) I PORÓWNYWARKA A vs B
# ============================================================
def compute_book_quality_score(
    total_chunks: int,
    critical_count: int,
    warning_count: int,
    final_audit: dict,
    glossary_human_violations: int,
    sqlite_outdated_count: int,
    glossary_untranslated_violations: int = 0,
    toc_glossary_mismatches: int = 0,
) -> tuple[int, str, dict]:
    """Oblicza czytelną ocenę jakości 0–100 z podziałem na 4 filary."""
    if total_chunks <= 0:
        return 0, "—", {"chunks": 0, "final_file": 0, "images": 0, "glossary": 0}

    # 1. Paczki (krytyczne + ostrzeżenia) — max kara 55 pkt
    crit_pen = min(42.0, critical_count * max(3.5, 42.0 / max(1, total_chunks)))
    warn_pen = min(13.0, warning_count * max(0.7, 13.0 / max(1, total_chunks)))
    pen_chunks = round(crit_pen + warn_pen, 1)

    # 2. Plik końcowy (HTML/PDF: objętość, TOC, kolejność zakładek, wycieki) — max kara 25 pkt
    pen_final = 0.0
    if final_audit.get("has_final_html"):
        if final_audit.get("volume_drop_pp") is not None and (
            final_audit["volume_drop_pp"] > 8.0 or (final_audit.get("final_pct") or 100.0) < 78.0
        ):
            pen_final += 12.0
        if final_audit.get("duplicate_toc_blocks", 0) > 0:
            pen_final += min(6.0, final_audit["duplicate_toc_blocks"] * 4.0)
        if final_audit.get("toc_dead_links", 0) > 0:
            pen_final += min(6.0, final_audit["toc_dead_links"] * 2.0)
        if final_audit.get("toc_out_of_order", 0) > 0:
            pen_final += min(8.0, final_audit["toc_out_of_order"] * 3.0)
        if final_audit.get("json_leak_final"):
            pen_final += 8.0
        if final_audit.get("think_leak_final", 0) > 0:
            pen_final += 5.0
        if final_audit.get("running_header_leaks", 0) > 0:
            pen_final += min(4.0, final_audit["running_header_leaks"] * 0.5)
    if final_audit.get("pdf_bookmarks_out_of_order", 0) > 0:
        pen_final += min(8.0, final_audit["pdf_bookmarks_out_of_order"] * 3.0)
    # v1.7.5: rzeczywisty audyt wyrenderowanego PDF
    pdf_aud = final_audit.get("pdf_audit") or {}
    if pdf_aud.get("checked"):
        if pdf_aud.get("cover_issue"):
            pen_final += 6.0
        if pdf_aud.get("glossary_vertical_runs", 0) > 0:
            pen_final += 4.0
        if pdf_aud.get("bookmarks_missing"):
            pen_final += 4.0
        if pdf_aud.get("bookmarks_blank_targets", 0) > 0:
            pen_final += min(4.0, pdf_aud["bookmarks_blank_targets"] * 1.0)
    pen_final = round(min(25.0, pen_final), 1)

    # 3. Grafiki i podpisy AI — max kara 10 pkt
    imgs = final_audit.get("images") or {}
    pen_img = 0.0
    pen_img += imgs.get("missing_files", 0) * 3.0
    pen_img += imgs.get("visual_duplicates", 0) * 1.5
    pen_img += imgs.get("debug_captions", 0) * 1.0
    pen_img += imgs.get("caption_collisions", 0) * 2.0
    pen_img += imgs.get("ocr_noise_near_img", 0) * 0.6
    pen_img += min(3.0, ((final_audit.get("pdf_audit") or {}).get("image_word_leaks", 0) or 0) * 0.5)
    pen_img = round(min(10.0, pen_img), 1)

    # 4. Glosariusz i SQLite — max kara 10 pkt
    # v1.7.5: dynamiczny glosariusz AI dopisuje pojęcia w locie i naturalnie zmienia hash SQLite —
    # gdy faktycznych błędów terminologii (stare terminy kol. 2 + nieprzetłumaczone) jest 0,
    # licznik nieaktualnych paczek SQLite jest wyłącznie informacją w raporcie (bez kary).
    real_term_errors = int(glossary_human_violations or 0) + int(glossary_untranslated_violations or 0)
    # v1.7.6: historia SQLite karze najwyżej -2 (sam hash zmienia się w locie); błędy terminów karane osobno
    sqlite_pen = min(2.0, sqlite_outdated_count * 0.5) if real_term_errors > 0 else 0.0
    untr_pen = min(4.0, max(0, int(glossary_untranslated_violations or 0)) * 0.3)
    toc_gl_pen = min(3.0, max(0, int(toc_glossary_mismatches or 0)) * 0.5)
    pen_gloss = round(min(10.0, glossary_human_violations * 1.5 + untr_pen + sqlite_pen + toc_gl_pen), 1)

    score = int(round(max(0.0, min(100.0, 100.0 - pen_chunks - pen_final - pen_img - pen_gloss))))
    if score >= 95:
        grade = "A+"
    elif score >= 88:
        grade = "A"
    elif score >= 75:
        grade = "B"
    elif score >= 60:
        grade = "C"
    else:
        grade = "D"

    breakdown = {
        "chunks_penalty": pen_chunks,
        "final_penalty": pen_final,
        "images_penalty": pen_img,
        "glossary_penalty": pen_gloss,
    }
    return score, grade, breakdown


def is_book_backup_dir(folder_path: str) -> bool:
    if not folder_path or not os.path.isdir(folder_path):
        return False
    try:
        for fn in os.listdir(folder_path):
            if fn.lower().endswith(".html") and "_chunk_" in fn.lower():
                if os.path.isfile(os.path.join(folder_path, fn)):
                    return True
    except OSError:
        return False
    return False


def discover_book_dirs(target_path: str) -> list[str]:
    target = os.path.abspath(target_path)
    if not os.path.isdir(target):
        return []
    if is_book_backup_dir(target):
        return [target]
    dirs: list[str] = []
    for d in sorted(os.listdir(target), key=lambda s: s.lower()):
        full_d = os.path.join(target, d)
        if os.path.isdir(full_d) and is_book_backup_dir(full_d):
            dirs.append(full_d)
    if not dirs:
        dirs = sorted(
            (os.path.join(target, d) for d in os.listdir(target) if os.path.isdir(os.path.join(target, d))),
            key=lambda s: s.lower(),
        )
    return dirs


def _scan_dir_files(book_dir: str) -> tuple[dict[int, str], dict[int, str], str, dict | None]:
    chunk_htmls: dict[int, str] = {}
    chunk_pdfs: dict[int, str] = {}
    progress_path = ""

    for fname in os.listdir(book_dir):
        full_p = os.path.join(book_dir, fname)
        if not os.path.isfile(full_p):
            continue
        low = fname.lower()
        if low.endswith("_progress.json"):
            progress_path = full_p
            continue
        m_chk = re.search(r"_chunk_(\d+)(?:[._]|$)", fname, flags=re.IGNORECASE)
        if not m_chk:
            continue
        idx = int(m_chk.group(1))
        if low.endswith(".html") and "_toc_skipped" not in low and ".pr_tmp" not in low:
            chunk_htmls.setdefault(idx, full_p)
        elif low.endswith(".pdf"):
            chunk_pdfs[idx] = full_p

    prog_data = None
    if progress_path and os.path.exists(progress_path):
        try:
            with open(progress_path, "r", encoding="utf-8") as f:
                prog_data = json.load(f)
            for k, old_p in (prog_data.get("completed") or {}).items():
                if str(k).isdigit():
                    cand = os.path.join(book_dir, os.path.basename(old_p))
                    if os.path.isfile(cand) and "_toc_skipped" not in cand.lower():
                        chunk_htmls[int(k)] = cand
        except Exception:
            prog_data = None

    return chunk_htmls, chunk_pdfs, progress_path, prog_data


def reset_chunks_in_book_dir(
    book_dir: str,
    chunk_indices: list[int],
    restore_to_out_dir: str = "",
) -> dict:
    book_dir = os.path.abspath(book_dir)
    chunk_htmls, _, progress_path, prog_data = _scan_dir_files(book_dir)
    to_reset = sorted(set(int(x) for x in (chunk_indices or [])))

    if not to_reset:
        return {"ok": True, "reset_count": 0, "removed_files": 0, "message": "Brak paczek do zresetowania."}

    if not progress_path or prog_data is None:
        return {
            "ok": False,
            "reset_count": 0,
            "removed_files": 0,
            "message": "Pominięto reset: brak pliku *_progress.json w tym folderze.",
        }

    bak_path = progress_path + ".bak"
    if not os.path.exists(bak_path):
        shutil.copy2(progress_path, bak_path)

    comp = prog_data.get("completed") or {}
    pr_map = prog_data.get("proofread") or {}
    removed_files = 0
    for idx in to_reset:
        comp.pop(str(idx), None)
        pr_map.pop(str(idx), None)
        h_path = chunk_htmls.get(idx)
        if h_path and os.path.exists(h_path):
            try:
                os.remove(h_path)
                removed_files += 1
            except OSError:
                pass

    prog_data["completed"] = comp
    prog_data["proofread"] = pr_map
    with open(progress_path, "w", encoding="utf-8") as f:
        json.dump(prog_data, f, indent=2, ensure_ascii=False)

    restored_msg = ""
    if restore_to_out_dir:
        res_cp = restore_backup_to_pdf_out(book_dir, restore_to_out_dir)
        if res_cp.get("ok"):
            restored_msg = f" Skopiowano {res_cp['copied_files']} plików do {restore_to_out_dir}."

    msg = (
        f"Wyczyszczono {len(to_reset)} paczek z progress.json "
        f"(usunięto {removed_files} uszkodzonych HTML, kopia w {os.path.basename(bak_path)}).{restored_msg}"
    )
    return {
        "ok": True,
        "reset_count": len(to_reset),
        "removed_files": removed_files,
        "bak_file": os.path.basename(bak_path),
        "message": msg,
    }


def restore_backup_to_pdf_out(book_dir: str, pdf_out_dir: str) -> dict:
    """Kopiuje paczki robocze, progress.json, okładkę, 4-kol. glosariusz, SQLite i folder grafik z backup/ do pdf_out/."""
    book_dir = os.path.abspath(book_dir)
    pdf_out_dir = os.path.abspath(pdf_out_dir)
    if not os.path.isdir(book_dir):
        return {"ok": False, "copied_files": 0, "message": "Nie znaleziono folderu backupu."}

    os.makedirs(pdf_out_dir, exist_ok=True)
    copied_files = 0
    copied_dirs = 0
    prog_files_copied: list[str] = []

    for fname in os.listdir(book_dir):
        src_p = os.path.join(book_dir, fname)
        dst_p = os.path.join(pdf_out_dir, fname)
        if os.path.isfile(src_p):
            low = fname.lower()
            if (
                "_chunk_" in low
                or low.endswith((
                    "_progress.json",
                    "_cover.png",
                    "_glossary.txt",
                    "_glossary.json",
                    "_editor.json",
                    "_terminology_history.sqlite",
                ))
            ) and not low.endswith(".bak"):
                shutil.copy2(src_p, dst_p)
                copied_files += 1
                if low.endswith("_progress.json"):
                    prog_files_copied.append(dst_p)
        elif os.path.isdir(src_p):
            if os.path.exists(dst_p):
                shutil.copytree(src_p, dst_p, dirs_exist_ok=True)
            else:
                shutil.copytree(src_p, dst_p)
            copied_dirs += 1

    for pf in prog_files_copied:
        try:
            with open(pf, "r", encoding="utf-8") as f:
                pdata = json.load(f)
            remapped = {}
            for k, old_p in (pdata.get("completed") or {}).items():
                new_p = os.path.join(pdf_out_dir, os.path.basename(old_p))
                if os.path.isfile(new_p):
                    remapped[str(k)] = new_p
            pdata["completed"] = remapped
            with open(pf, "w", encoding="utf-8") as f:
                json.dump(pdata, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    return {
        "ok": True,
        "copied_files": copied_files,
        "copied_dirs": copied_dirs,
        "message": f"Przywrócono {copied_files} plików (w tym glosariusz/SQLite) i {copied_dirs} folder(ów) grafik do {pdf_out_dir}.",
    }


def analyze_book_dir(
    book_dir: str,
    reset_bad: bool = False,
    progress_cb=None,
    reset_truncated: bool = False,
) -> dict:
    """Przeprowadza pełną diagnostykę jednego folderu książki (paczki + plik końcowy + grafiki + glosariusz + SQLite + Score 0–100)."""
    book_dir = os.path.abspath(book_dir)
    folder_name = os.path.basename(os.path.normpath(book_dir))
    target_lang = detect_target_lang_from_folder(folder_name)

    lines: list[str] = [
        "=" * 88,
        f"KSIĄŻKA: {folder_name}",
        f"Ścieżka: {book_dir}",
        "=" * 88,
    ]

    chunk_htmls, chunk_pdfs, progress_path, prog_data = _scan_dir_files(book_dir)
    glossary_entries, glossary_files = load_book_glossary_entries(book_dir)
    human_rules, untr_rules = _compile_glossary_rules(glossary_entries)
    sqlite_audit = audit_sqlite_versions(book_dir, glossary_entries)

    empty_final = {
        "has_final_html": False, "final_html_file": "", "final_html_chars": 0,
        "final_pct": None, "volume_drop_pp": None, "has_final_pdf": False,
        "final_pdf_file": "", "toc_total_links": 0, "toc_dead_links": 0,
        "toc_heading_targets": 0, "toc_p_targets": 0, "toc_fallback_targets": 0,
        "toc_out_of_order": 0, "pdf_bookmarks_total": 0, "pdf_bookmarks_out_of_order": 0,
        "pdf_audit": _empty_pdf_audit(),
        "duplicate_toc_blocks": 0, "running_header_leaks": 0, "json_leak_final": False,
        "think_leak_final": 0,
        "images": {
            "total": 0, "missing_files": 0, "empty_slots": 0, "debug_captions": 0,
            "visual_duplicates": 0, "ocr_noise_near_img": 0, "orig_captions": 0,
            "ai_captions": 0, "caption_collisions": 0, "uncaptioned": 0,
        },
        "issues": [],
    }

    if not chunk_htmls:
        lines.append("⚠️ Brak plików *_chunk_*.html w tym folderze.")
        lines.append("")
        return {
            "folder_name": folder_name,
            "path": book_dir,
            "target_lang": target_lang,
            "progress_path": progress_path,
            "has_progress": bool(progress_path),
            "total_chunks": 0,
            "chunks_with_pdf": 0,
            "critical_count": 0,
            "warning_count": 0,
            "ok_count": 0,
            "critical_chunks": [],
            "truncated_chunks": [],
            "warning_chunks": [],
            "status": "empty",
            "score": 0,
            "grade": "—",
            "score_breakdown": {"chunks_penalty": 0, "final_penalty": 0, "images_penalty": 0, "glossary_penalty": 0},
            "sum_html_chars": 0,
            "sum_pdf_chars": 0,
            "overall_ratio": None,
            "final_audit": empty_final,
            "glossary_audit": {
                "files": glossary_files,
                "total_entries": len(glossary_entries),
                "human_entries": sum(1 for e in glossary_entries if e.get("human_edit")),
                "ai_entries": sum(1 for e in glossary_entries if e.get("ai_edit")),
                "human_violations_count": 0,
                "untranslated_terms_count": 0,
                "violated_chunks": [],
            },
            "sqlite_audit": sqlite_audit,
            "rows": [],
            "reset_info": None,
            "text_lines": lines,
        }

    sorted_indices = sorted(chunk_htmls.keys())
    total_chunks = len(sorted_indices)
    chunk_raws: dict[int, str] = {}
    chunk_soups: dict[int, BeautifulSoup] = {}
    read_errors: dict[int, str] = {}

    for idx in sorted_indices:
        try:
            with open(chunk_htmls[idx], "r", encoding="utf-8", errors="replace") as f:
                raw_h = f.read()
            chunk_raws[idx] = raw_h
            chunk_soups[idx] = extract_visible_body_soup(raw_h)
        except Exception as e:
            read_errors[idx] = str(e)

    running_headers = detect_running_headers_from_chunk_pdfs(chunk_pdfs)
    missing_toc_map, unformatted_toc_map, skipped_absent_toc = _check_toc_headings_for_book(
        chunk_soups, prog_data, chunk_pdfs, running_headers=running_headers
    )
    pending_pdf_chunks = sorted(idx for idx in chunk_pdfs.keys() if idx not in chunk_htmls)

    critical_chunks: list[int] = []
    warning_chunks: list[int] = []
    ok_count = 0
    chunks_with_pdf = 0
    rows: list[dict] = []
    total_gloss_human_viol = 0
    total_gloss_untr_viol = 0
    gloss_violated_chunks: list[int] = []
    toc_syn_msgs_by_chunk: dict[int, list[str]] = {}
    final_fix_data: dict[int, dict] = {}
    toc_unf_msgs_by_chunk: dict[int, list[str]] = {}
    line_idx_by_chunk: dict[int, int] = {}

    lines.append(f"{'Paczka':<8} | {'HTML zn.':>8} | {'PDF zn.':>8} | {'Stosunek':>8} | {'Status / Wykryte problemy'}")
    lines.append("-" * 88)

    for pos, idx in enumerate(sorted_indices, start=1):
        h_path = chunk_htmls[idx]
        p_path = chunk_pdfs.get(idx, "")
        if p_path:
            chunks_with_pdf += 1

        if progress_cb:
            try:
                progress_cb(folder_name, pos, total_chunks)
            except Exception:
                pass

        if idx in read_errors:
            msg = f"Błąd odczytu HTML: {read_errors[idx]}"
            lines.append(f"#{idx:<7} | {'ERR':>8} | {'-':>8} | {'-':>8} | ❌ {msg}")
            critical_chunks.append(idx)
            rows.append({
                "idx": idx,
                "html_file": os.path.basename(h_path),
                "pdf_file": os.path.basename(p_path) if p_path else "",
                "html_len": 0,
                "pdf_len": 0,
                "ratio": None,
                "status": "critical",
                "crit_flags": [msg],
                "warn_flags": [],
                "snippets": [{"severity": "critical", "category": "io", "message": msg, "excerpt": ""}],
                "preview": "",
            })
            continue

        raw_html = chunk_raws[idx]
        soup = chunk_soups[idx]
        html_plain = extract_visible_body_text(soup)
        pdf_plain = extract_pdf_text(p_path, running_headers=running_headers) if p_path else ""

        h_len = len(html_plain)
        p_len = len(pdf_plain)
        ratio = (h_len / p_len) if p_len >= 150 else None

        crit_flags: list[str] = []
        warn_flags: list[str] = []
        snippets: list[dict] = []

        if ratio is not None:
            crit_thr = 0.55 if p_len < 600 else 0.72
            warn_thr = 0.68 if p_len < 600 else 0.80
            if ratio < crit_thr:
                msg_c = f"UCIĘTY TEKST ({ratio:.0%} oryginału!)"
                crit_flags.append(msg_c)
                _add_snippet(snippets, "critical", "volume", msg_c, f"Koniec paczki: …{html_plain[-180:]}")
            elif ratio < warn_thr:
                msg_w = f"podejrzanie krótki ({ratio:.0%})"
                warn_flags.append(msg_w)
                _add_snippet(snippets, "warning", "volume", msg_w, f"Koniec paczki: …{html_plain[-160:]}")
            elif ratio > 1.40:
                msg_w = f"nadmiar tekstu / duble ({ratio:.0%})"
                warn_flags.append(msg_w)
                _add_snippet(snippets, "warning", "volume", msg_w, f"Objętość {h_len} zn. vs {p_len} zn. PDF")
        elif h_len < 150 and p_len >= 250:
            warn_flags.append("bardzo krótka paczka (<150 zn.)")
            _add_snippet(snippets, "warning", "volume", "Bardzo krótka paczka (<150 zn.)", html_plain)

        pdf_stripped = (pdf_plain or "").strip()
        pdf_ended_sentence = bool(re.search(r'[.!?…"”»]\s*$', pdf_stripped))
        if (
            html_plain.endswith(("...", "…"))
            and pdf_stripped
            and not pdf_stripped.endswith(("...", "…"))
            and (pdf_ended_sentence or (ratio is not None and ratio < 0.88))
        ):
            crit_flags.append("URWANY KONIEC (...)")
            _add_snippet(snippets, "critical", "trunc_end", "Urwany koniec paczki wielokropkiem", f"…{html_plain[-180:]}")

        # 1. Detekcja języka (cała paczka + akapit po akapicie)
        lang_issues = check_language_by_paragraphs(
            soup, html_plain, pdf_plain, target_lang=target_lang, snippets_out=snippets
        )
        crit_flags.extend(lang_issues)

        # 2. Brakujące i nieformatowane nagłówki rozdziałów z TOC
        is_low_vol = (ratio is not None and ratio < 0.88)
        # v1.7.5: paczka o pełnej objętości (≥ 90%) — brakujące/synonimiczne tytuły TOC to nie ucięty rozdział
        is_full_vol = (ratio is not None and ratio >= 0.90)
        if idx in missing_toc_map:
            if (is_low_vol or len(missing_toc_map[idx]) >= 2) and not is_full_vol:
                msg_m = "BRAK ROZDZIAŁU Z TOC: " + ", ".join(missing_toc_map[idx])
                crit_flags.append(msg_m)
                _add_snippet(snippets, "critical", "toc_missing", msg_m, html_plain[:200])
            else:
                msg_w = "niezgodny tytuł z TOC (możliwy synonim): " + ", ".join(missing_toc_map[idx])
                warn_flags.append(msg_w)
                toc_syn_msgs_by_chunk.setdefault(idx, []).append(msg_w)
                _add_snippet(snippets, "warning", "toc_missing", msg_w, html_plain[:180])
        if idx in unformatted_toc_map:
            titles_only = [t for t, _ in unformatted_toc_map[idx]]
            msg_unf = "nieformatowany tytuł (<p> zamiast <h2>): " + ", ".join(titles_only)
            warn_flags.append(msg_unf)
            toc_unf_msgs_by_chunk.setdefault(idx, []).append(msg_unf)
            for t_lbl, raw_p_ex in unformatted_toc_map[idx]:
                _add_snippet(snippets, "warning", "toc_unformatted", f"Tytuł w <p> zamiast <h2>: {t_lbl}", raw_p_ex)

        # 3. Wyciek surowego JSON i tagów myślenia / chattera AI
        raw_text_in_soup = soup.get_text(" ", strip=True)
        if '"output":' in raw_text_in_soup:
            warn_flags.append('wyciek surowego JSON ("output":)')
            m_j = re.search(r'.{0,35}"output"\s*:\s*.{0,120}', raw_text_in_soup)
            _add_snippet(snippets, "warning", "json_leak", 'Wyciek surowego JSON ("output":)', m_j.group(0) if m_j else '"output":')

        th_chunk_hits = list(THINK_LEAK_RE.finditer(raw_html))
        if th_chunk_hits:
            crit_flags.append(f"WYCIEK MYŚLENIA AI (<think>/chatter: {len(th_chunk_hits)})")
            _add_snippet(
                snippets, "critical", "think_leak",
                "Wyciek tagów myślenia lub komentarza AI",
                raw_html[max(0, th_chunk_hits[0].start() - 20): th_chunk_hits[0].end() + 120],
            )

        # 4. Duble jedno- i wieloakapitowe + zdublowane nagłówki
        dup_cnt, max_dup_blk, dup_hdrs = detect_duplicate_blocks(soup, snippets_out=snippets)
        if max_dup_blk >= 3 or dup_cnt >= 4:
            crit_flags.append(f"DUBLE WIELOAKAPITOWE ({dup_cnt} akap., blok {max_dup_blk})")
        elif dup_cnt > 0:
            warn_flags.append(f"zdublowane akapity: {dup_cnt}" + (f" (blok {max_dup_blk})" if max_dup_blk >= 2 else ""))
        if dup_hdrs > 0 and idx == 1:
            # v1.7.6: tytuł książki / serii powtarza się na stronach tytułowych — informacja, nie błąd
            snippets[:] = [sn for sn in snippets if sn.get("category") != "dup_heading"]
        elif dup_hdrs > 0:
            warn_flags.append(f"zdublowany nagłówek rozdziału: {dup_hdrs}")

        # 5. Ciągłość zdań wewnątrz paczki
        cont_pairs: list[dict] = []
        orph_lower, mid_trunc = check_sentence_continuity(soup, pairs_out=cont_pairs, snippets_out=snippets)
        total_cont = orph_lower + mid_trunc
        if (total_cont >= 2 and is_low_vol) or total_cont >= 5:
            cont_msg = f"URWANY TEKST / BRAK CIĄGŁOŚCI (mała litera: {orph_lower}, urwane: {mid_trunc})"
            crit_flags.append(cont_msg)
        elif total_cont >= 1:
            cont_msg = f"drobne przerwania akapitów / OCR (mała lit.: {orph_lower}, urwane: {mid_trunc})"
            warn_flags.append(cont_msg)
        else:
            cont_msg = ""
        if cont_msg:
            final_fix_data[idx] = {"cont_msg": cont_msg, "pairs": cont_pairs}
        dup_msg_now = next((m for m in warn_flags + crit_flags if m.startswith("zdublowane akapity") or m.startswith("DUBLE WIELOAKAPITOWE")), "")
        if dup_msg_now:
            final_fix_data.setdefault(idx, {})
            final_fix_data[idx]["dup_msg"] = dup_msg_now
            final_fix_data[idx]["dup_texts"] = [
                sn.get("excerpt", "") for sn in snippets if sn.get("category") == "duplicate"
            ]

        # 6. Artefakty HTML, OCR LaTeX, zbita poezja, śmieci OCR ze zdjęć, etykiety i dialogi-listy
        art_html_hits = list(ARTIFACT_HTML_RE.finditer(raw_html))
        if art_html_hits:
            warn_flags.append(f"wyciek tagów HTML: {len(art_html_hits)}")
            _add_snippet(
                snippets, "warning", "html_artifact", "Wyciek tagów HTML",
                raw_html[max(0, art_html_hits[0].start() - 30): art_html_hits[0].end() + 90],
            )
        art_latex_hits = list(ARTIFACT_LATEX_RE.finditer(raw_html))
        if art_latex_hits:
            warn_flags.append(f"artefakty OCR LaTeX: {len(art_latex_hits)}")
            _add_snippet(
                snippets, "warning", "latex_artifact", "Artefakt OCR LaTeX",
                raw_html[max(0, art_latex_hits[0].start() - 30): art_latex_hits[0].end() + 90],
            )

        glued_poetry = count_glued_poetry_words(soup, snippets_out=snippets)
        if glued_poetry > 0:
            warn_flags.append(f"zbita poezja / sklejone słowa: {glued_poetry} akap.")

        ocr_noise = detect_photo_ocr_noise(soup, snippets_out=snippets)
        if ocr_noise > 0:
            warn_flags.append(f"śmieci OCR ze zdjęć: {ocr_noise}")

        if target_lang == "pl":
            untr_lbl = list(UNTRANSLATED_LABELS_RE.finditer(html_plain))
            if untr_lbl:
                warn_flags.append(f"nieprzetłumaczone etykiety: {len(untr_lbl)}")
                _add_snippet(
                    snippets, "warning", "untr_label", "Nieprzetłumaczona etykieta",
                    html_plain[max(0, untr_lbl[0].start() - 30): untr_lbl[0].end() + 90],
                )

        ul_dialogues = 0
        for ul in soup.find_all("ul"):
            lis = ul.find_all("li", recursive=False)
            if (
                lis
                and sum(
                    1
                    for li in lis
                    if len(li.get_text(strip=True)) >= 25
                    and re.search(r'[.!?…"”»]\s*$', li.get_text(strip=True))
                )
                / len(lis)
                >= 0.7
            ):
                ul_dialogues += 1
                _add_snippet(snippets, "warning", "ul_dialogue", "Dialog sformatowany jako lista (•)", lis[0].get_text(" ", strip=True))
        if ul_dialogues:
            warn_flags.append(f"dialogi jako lista (•): {ul_dialogues}")

        # 7. Zgodność z 4-kolumnowym glosariuszem
        g_human_hits, g_untr_hits = check_chunk_glossary_compliance(
            soup, human_rules, untr_rules, snippets_out=snippets
        )
        if g_human_hits:
            total_gloss_human_viol += len(g_human_hits)
            gloss_violated_chunks.append(idx)
            warn_flags.append("glosariusz (stary termin zamiast kol. 3): " + ", ".join(g_human_hits[:3]))
        if g_untr_hits:
            total_gloss_untr_viol += len(g_untr_hits)
            warn_flags.append("glosariusz (nieprzetłumaczone): " + ", ".join(g_untr_hits[:3]))

        if crit_flags:
            row_status = "critical"
            critical_chunks.append(idx)
        elif warn_flags:
            row_status = "warning"
            warning_chunks.append(idx)
        else:
            row_status = "ok"
            ok_count += 1

        if crit_flags or warn_flags:
            ratio_str = f"{ratio * 100:6.1f}%" if ratio is not None else "    n/d"
            p_str = str(p_len) if p_len else "n/d"
            all_msgs = [f"❌ {m}" for m in crit_flags] + [f"⚠️ {m}" for m in warn_flags]
            line_idx_by_chunk[idx] = len(lines)
            lines.append(f"#{idx:<7} | {h_len:>8} | {p_str:>8} | {ratio_str:>8} | " + " ; ".join(all_msgs))

        rows.append({
            "idx": idx,
            "html_file": os.path.basename(h_path),
            "pdf_file": os.path.basename(p_path) if p_path else "",
            "html_len": h_len,
            "pdf_len": p_len,
            "ratio": round(ratio * 100, 1) if ratio is not None else None,
            "status": row_status,
            "crit_flags": crit_flags,
            "warn_flags": warn_flags,
            "snippets": snippets,
            "preview": _clip(html_plain, 260),
        })

    sum_html_chars = sum(r["html_len"] for r in rows)
    sum_pdf_chars = sum(r["pdf_len"] for r in rows if r["pdf_len"])
    overall_ratio = round((sum_html_chars / sum_pdf_chars) * 100.0, 1) if sum_pdf_chars >= 500 else None

    # Audyt pliku końcowego (HTML + PDF + grafiki + podpisy AI)
    final_audit = audit_final_book_files(
        book_dir=book_dir,
        running_headers=running_headers,
        sum_pdf_chars=sum_pdf_chars,
        sum_html_chars=sum_html_chars,
        prog_data=prog_data,
    )

    # v1.7.5: problemy TOC w SUROWYCH paczkach, które finalny HTML już naprawił, są tylko informacją (ℹ️), bez kary:
    #   - synonimy / brakujące tytuły TOC   → gdy finalny HTML ma 0 martwych linków TOC,
    #   - tytuł w <p> zamiast <h2>          → gdy finalny HTML ma 0 zakładek prowadzących do <p>.
    fin_toc_ok = bool(final_audit.get("has_final_html")) and final_audit.get("toc_total_links", 0) > 0
    info_rules: list[tuple[dict[int, list[str]], str, bool]] = [
        (toc_syn_msgs_by_chunk, "toc_missing", fin_toc_ok and final_audit.get("toc_dead_links", 0) == 0),
        (toc_unf_msgs_by_chunk, "toc_unformatted", fin_toc_ok and final_audit.get("toc_p_targets", 0) == 0),
    ]
    toc_syn_info_chunks: list[int] = []
    toc_unf_info_chunks: list[int] = []
    for row in rows:
        r_idx = row["idx"]
        moved: list[str] = []
        for msg_map, cat, active in info_rules:
            if not active:
                continue
            msgs_r = msg_map.get(r_idx) or []
            if not msgs_r:
                continue
            row["warn_flags"] = [m for m in row["warn_flags"] if m not in msgs_r]
            row["snippets"] = [
                sn for sn in row["snippets"]
                if not (sn.get("category") == cat and sn.get("severity") == "warning")
            ]
            moved.extend(msgs_r)
            (toc_syn_info_chunks if cat == "toc_missing" else toc_unf_info_chunks).append(r_idx)
        if not moved:
            continue
        row["info_flags"] = list(row.get("info_flags") or []) + moved
        if row["status"] == "warning" and not row["warn_flags"]:
            row["status"] = "ok"
            if r_idx in warning_chunks:
                warning_chunks.remove(r_idx)
            ok_count += 1
        if r_idx in line_idx_by_chunk:
            ratio_v = row.get("ratio")
            ratio_str = f"{ratio_v:6.1f}%" if ratio_v is not None else "    n/d"
            p_str = str(row["pdf_len"]) if row["pdf_len"] else "n/d"
            msgs = (
                [f"❌ {m}" for m in row["crit_flags"]]
                + [f"⚠️ {m}" for m in row["warn_flags"]]
                + [f"ℹ️ {m}" for m in row["info_flags"]]
            )
            lines[line_idx_by_chunk[r_idx]] = (
                f"#{r_idx:<7} | {row['html_len']:>8} | {p_str:>8} | {ratio_str:>8} | " + " ; ".join(msgs)
            )

    # v1.7.6: przerwania zdań i duble z surowych paczek, które składanie (--rebuild) naprawiło w finalnym HTML,
    # są tylko informacją (ℹ️) — paczki w backup/ się nie zmieniają, ale gotowa książka jest poprawna.
    fixed_in_final: dict[int, list[str]] = {}
    fin_name = final_audit.get("final_html_file") or ""
    fin_path = os.path.join(book_dir, fin_name) if fin_name else ""
    if final_fix_data and fin_path and os.path.isfile(fin_path):
        try:
            with open(fin_path, "r", encoding="utf-8", errors="replace") as fh_fix:
                fin_soup_fix = BeautifulSoup(fh_fix.read(), "html.parser")

            def _nf(t: str) -> str:
                t = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", t or "")
                return re.sub(r"\s+", " ", t).strip().lower().rstrip("…").strip()

            fin_ps = [_nf(x.get_text(" ", strip=True)) for x in fin_soup_fix.find_all(["p", "li"])]
            fin_ps = [x for x in fin_ps if x]
            fin_all = "\n".join(fin_ps)

            def _pair_still_broken(pr: dict) -> bool:
                tail = _nf(pr["prev"])[-45:]
                head = _nf(pr["cur"])[:35]
                if not tail or tail not in fin_all:
                    return True  # nie da się potwierdzić naprawy — zostaje ostrzeżenie
                for i_f, ptxt in enumerate(fin_ps[:-1]):
                    if ptxt.endswith(tail) and fin_ps[i_f + 1].startswith(head):
                        return True
                return False

            for row in rows:
                r_idx = row["idx"]
                fd = final_fix_data.get(r_idx)
                if not fd:
                    continue
                notes: list[str] = []
                if fd.get("cont_msg") and fd.get("pairs"):
                    left = [pr for pr in fd["pairs"] if _pair_still_broken(pr)]
                    n_fixed = len(fd["pairs"]) - len(left)
                    if n_fixed > 0:
                        old_m = fd["cont_msg"]
                        row["warn_flags"] = [m for m in row["warn_flags"] if m != old_m]
                        row["crit_flags"] = [m for m in row["crit_flags"] if m != old_m]
                        fixed_tails = [_nf(pr["prev"])[-40:] for pr in fd["pairs"] if pr not in left]
                        row["snippets"] = [
                            sn for sn in row["snippets"]
                            if not (sn.get("category") == "continuity" and any(ft and ft in _nf(sn.get("excerpt", "")) for ft in fixed_tails))
                        ]
                        if left:
                            lo = sum(1 for pr in left if pr["kind"] == "lower")
                            tr = len(left) - lo
                            row["warn_flags"].append(f"drobne przerwania akapitów / OCR (mała lit.: {lo}, urwane: {tr})")
                        notes.append(f"przerwania zdań naprawione w pliku końcowym: {n_fixed}")
                if fd.get("dup_msg") and fd.get("dup_texts"):
                    dup_ok = all(fin_all.count(_nf(t)[:110]) <= 1 for t in fd["dup_texts"] if _nf(t)[:110])
                    if dup_ok:
                        row["warn_flags"] = [m for m in row["warn_flags"] if m != fd["dup_msg"]]
                        row["crit_flags"] = [m for m in row["crit_flags"] if m != fd["dup_msg"]]
                        row["snippets"] = [sn for sn in row["snippets"] if sn.get("category") != "duplicate"]
                        notes.append("duble usunięte w pliku końcowym")
                if not notes:
                    continue
                fixed_in_final[r_idx] = notes
                row["info_flags"] = list(row.get("info_flags") or []) + notes
                if row["status"] == "critical" and not row["crit_flags"]:
                    row["status"] = "warning" if row["warn_flags"] else "ok"
                    if r_idx in critical_chunks:
                        critical_chunks.remove(r_idx)
                    if row["status"] == "warning":
                        warning_chunks.append(r_idx)
                    else:
                        ok_count += 1
                elif row["status"] == "warning" and not row["warn_flags"]:
                    row["status"] = "ok"
                    if r_idx in warning_chunks:
                        warning_chunks.remove(r_idx)
                    ok_count += 1
                if r_idx in line_idx_by_chunk:
                    ratio_v = row.get("ratio")
                    ratio_str = f"{ratio_v:6.1f}%" if ratio_v is not None else "    n/d"
                    p_str = str(row["pdf_len"]) if row["pdf_len"] else "n/d"
                    msgs = (
                        [f"❌ {m}" for m in row["crit_flags"]]
                        + [f"⚠️ {m}" for m in row["warn_flags"]]
                        + [f"ℹ️ {m}" for m in row["info_flags"]]
                    )
                    lines[line_idx_by_chunk[r_idx]] = (
                        f"#{r_idx:<7} | {row['html_len']:>8} | {p_str:>8} | {ratio_str:>8} | " + " ; ".join(msgs)
                    )
            warning_chunks.sort()
        except Exception as e_fix:
            lines.append(f"⚠️ Weryfikacja napraw w pliku końcowym nieudana: {e_fix}")

    # v1.7.5 (etap 2): tytuły spisu treści vs glosariusz
    toc_gloss_hits = check_toc_titles_vs_glossary(prog_data, glossary_entries)

    score, grade, score_breakdown = compute_book_quality_score(
        total_chunks=total_chunks,
        critical_count=len(critical_chunks),
        warning_count=len(warning_chunks),
        final_audit=final_audit,
        glossary_human_violations=total_gloss_human_viol,
        sqlite_outdated_count=len(sqlite_audit.get("outdated_chunks") or []),
        glossary_untranslated_violations=total_gloss_untr_viol,
        toc_glossary_mismatches=len(toc_gloss_hits),
    )

    # Podsumowanie tekstowe do raportu
    lines.append("-" * 88)
    lines.append(f"⭐ OCENA JAKOŚCI KSIĄŻKI: {score}/100 ({grade})  [kary: paczki -{score_breakdown['chunks_penalty']} | plik końcowy -{score_breakdown['final_penalty']} | grafiki -{score_breakdown['images_penalty']} | glosariusz -{score_breakdown['glossary_penalty']}]")
    lines.append(f"Sprawdzono paczek: {total_chunks} (porównanych 1:1 z PDF: {chunks_with_pdf})")
    if overall_ratio is not None:
        lines.append(f"📊 Łączna objętość treści <body> (bez CSS/JS): {sum_html_chars:,} / {sum_pdf_chars:,} zn. ({overall_ratio:.1f}% oryginału)")

    if final_audit["has_final_html"]:
        fpct_str = f" ({final_audit['final_pct']:.1f}% oryginału)" if final_audit["final_pct"] is not None else ""
        lines.append(
            f"📘 Plik końcowy HTML ({final_audit['final_html_file']}): {final_audit['final_html_chars']:,} zn.{fpct_str}"
        )
        if final_audit["toc_total_links"] > 0:
            lines.append(
                f"📑 Zakładki HTML: {final_audit['toc_total_links']} linków | "
                f"nagłówki H1-H4={final_audit['toc_heading_targets']}, <p>={final_audit['toc_p_targets']}, "
                f"fallback={final_audit['toc_fallback_targets']} | martwe={final_audit['toc_dead_links']} | "
                f"poza kolejnością={final_audit['toc_out_of_order']}"
            )
        if final_audit["duplicate_toc_blocks"] > 0:
            lines.append(f"❌ Wykryto zdublowany stary Spis treści w treści książki: {final_audit['duplicate_toc_blocks']} blok(i)!")
        if final_audit["running_header_leaks"] > 0:
            lines.append(f"⚠️ Pozostałe żywe paginy / Copyright w finalnym HTML: {final_audit['running_header_leaks']}")
        if final_audit["json_leak_final"] or final_audit["think_leak_final"]:
            lines.append(f"❌ Wycieki techniczne w finalnym HTML: JSON={'TAK' if final_audit['json_leak_final'] else 'NIE'}, <think>/chatter={final_audit['think_leak_final']}")

        imgs = final_audit["images"]
        if imgs["total"] > 0 or imgs["empty_slots"] > 0:
            lines.append(
                f"🖼️ Grafiki ({imgs['total']} szt.): brakujące={imgs['missing_files']}, "
                f"duplikaty wizualne={imgs['visual_duplicates']}, puste sloty={imgs['empty_slots']}, "
                f"podpisy debug={imgs['debug_captions']}, śmieci OCR={imgs['ocr_noise_near_img']} | "
                f"podpisy: oryg. 1:1={imgs['orig_captions']}, AI Vision={imgs['ai_captions']}, "
                f"bez podpisu={imgs['uncaptioned']}, kolizje AI/oryg.={imgs['caption_collisions']}"
            )

    if final_audit["has_final_pdf"]:
        lines.append(
            f"📕 Finalny PDF ({final_audit['final_pdf_file']}): zakładki Outline={final_audit['pdf_bookmarks_total']}, "
            f"poza kolejnością={final_audit['pdf_bookmarks_out_of_order']}"
        )
        pa = final_audit.get("pdf_audit") or {}
        if pa.get("checked"):
            src_lbl = " [z pdf_out/]" if pa.get("source") == "pdf_out" else ""
            p1_lbl = (
                "❌ wyciek paska / brak okładki" if pa.get("cover_issue")
                else ("OK" if pa.get("cover_file_present") else "n/d (brak pliku *_cover.*)")
            )
            lines.append(
                f"🔎 Audyt PDF{src_lbl}: stron={pa['pages']} | str. 1: {p1_lbl} (grafik={pa.get('page1_images')}, "
                f"pasek A-/A+={'TAK' if pa.get('page1_reader_bar') else 'NIE'}) | "
                f"Glosariusz pionowe litery={pa['glossary_vertical_runs']} | napisy 'image'={pa['image_word_leaks']} | "
                f"zakładki: {pa['bookmarks_total']}"
                + (" (❌ BRAK)" if pa.get("bookmarks_missing") else "")
                + f", na puste strony={pa['bookmarks_blank_targets']}, cofnięte={pa['bookmarks_out_of_order']}"
            )
        elif pa.get("error"):
            lines.append(f"⚠️ Audyt PDF nieudany: {pa['error']}")

    if glossary_entries:
        h_cnt = sum(1 for e in glossary_entries if e.get("human_edit"))
        a_cnt = sum(1 for e in glossary_entries if e.get("ai_edit"))
        lines.append(
            f"📖 Glosariusz 4-kol. ({len(glossary_entries)} pojęć · ✍️ {h_cnt} ludzkich · 🎓 {a_cnt} AI): "
            f"stare terminy kol. 2={total_gloss_human_viol}, nieprzetłumaczone={total_gloss_untr_viol}"
        )
    if sqlite_audit["has_db"]:
        m_str = ", ".join(f"{k} ({v})" for k, v in list(sqlite_audit["models_used"].items())[:4]) or "brak"
        lines.append(
            f"🗄️ Historia SQLite ({sqlite_audit['tracked_chunks']} paczek): nieaktualnych={len(sqlite_audit['outdated_chunks'])} | modele: {m_str}"
            + (
                " | ℹ️ tylko informacyjnie (0 błędów terminologii — glosariusz AI zmienia hash w locie)"
                if sqlite_audit["outdated_chunks"] and (total_gloss_human_viol + total_gloss_untr_viol) == 0
                else ""
            )
        )

    if pending_pdf_chunks:
        lines.append(f"🔧 Paczki czekające na dogranie (zresetowane / brak HTML): {len(pending_pdf_chunks)} -> {pending_pdf_chunks}")
    if toc_gloss_hits:
        kind_lbl = {"missing_term": "brak terminu", "old_term": "stary termin kol. 2", "misspelling": "literówka terminu"}
        lines.append(f"🔤 Spis treści vs glosariusz: {len(toc_gloss_hits)} niezgodności")
        for h in toc_gloss_hits:
            if h["kind"] == "misspelling":
                detail = f"„{h['found']}” ≈ „{h['expected']}” ({h['term_orig']})"
            elif h["kind"] == "old_term":
                detail = f"„{h['found']}” → oczekiwano „{h['expected']}” ({h['term_orig']}, kol. 3)"
            else:
                detail = f"„{h['term_orig']}” → oczekiwano „{h['expected']}” ({h['source']})"
            lines.append(f"   ⚠️ str. {h['page']}: „{h['title']}” — {kind_lbl.get(h['kind'], h['kind'])}: {detail}")
    elif glossary_entries and prog_data and prog_data.get("toc_translated"):
        lines.append("🔤 Spis treści vs glosariusz: 0 niezgodności")
    if fixed_in_final:
        lines.append(
            f"ℹ️ Naprawione przy składaniu (finalny HTML) — bez kary: {len(fixed_in_final)} paczek -> {sorted(fixed_in_final)}"
        )
    if toc_syn_info_chunks:
        lines.append(
            f"ℹ️ Synonimy tytułów TOC w surowych paczkach bez kary (finalny HTML: 0 martwych linków): "
            f"{len(toc_syn_info_chunks)} -> {toc_syn_info_chunks}"
        )
    if toc_unf_info_chunks:
        lines.append(
            f"ℹ️ Tytuły <p> zamiast <h2> w surowych paczkach bez kary (finalny HTML: <p>=0): "
            f"{len(toc_unf_info_chunks)} -> {toc_unf_info_chunks}"
        )
    if skipped_absent_toc:
        lines.append(f"ℹ️ Pominięto kontrolę {skipped_absent_toc} rozdziałów TOC należących do brakujących/zresetowanych paczek.")
    lines.append(f"❌ Krytyczne (ucięte / język / brak TOC / duże duble): {len(critical_chunks)} -> {critical_chunks}")
    lines.append(f"⚠️ Ostrzeżenia (drobne duble / nagłówki <p> / artefakty / glosariusz): {len(warning_chunks)} -> {warning_chunks}")

    # v1.7.6: paczki z urwanym tekstem, którego składanie NIE naprawiło (do ponownego tłumaczenia)
    truncated_chunks = sorted(
        r["idx"] for r in rows
        if any(m.startswith("drobne przerwania akapitów") or m.startswith("URWANY TEKST") for m in r["warn_flags"] + r["crit_flags"])
    )
    if truncated_chunks:
        lines.append(
            f"✂️ Urwany tekst (do ponownego tłumaczenia, --reset-truncated): {len(truncated_chunks)} -> {truncated_chunks}"
        )

    reset_info = None
    to_reset: list[int] = []
    reset_lbl: list[str] = []
    if reset_bad and critical_chunks:
        to_reset.extend(critical_chunks)
        reset_lbl.append("--reset-bad")
    if reset_truncated and truncated_chunks:
        to_reset.extend(truncated_chunks)
        reset_lbl.append("--reset-truncated")
    to_reset = sorted(set(to_reset))
    if to_reset:
        reset_info = reset_chunks_in_book_dir(book_dir, to_reset)
        lbl = " + ".join(reset_lbl)
        if reset_info.get("ok"):
            lines.append(f"🔧 {lbl}: {reset_info['message']}")
            lines.append("💡 Skopiuj zawartość tego folderu do pdf_out/ i uruchom ponownie książkę — dogra TYLKO te brakujące paczki.")
        else:
            lines.append(f"⚠️ {lbl}: {reset_info['message']}")

    # v1.7.5: pełne cytaty wykrytych problemów (to samo, co okno podglądu paczki w GUI) — do skopiowania z raportu
    sev_icon = {"critical": "❌", "warning": "⚠️", "info": "ℹ️"}
    detail_rows = [r for r in rows if r.get("snippets") or r.get("info_flags")]
    fin_issues = final_audit.get("issues") or []
    if detail_rows or fin_issues:
        lines.append("")
        lines.append("-" * 88)
        lines.append("📝 SZCZEGÓŁY — CYTATY Z PACZEK (jak w podglądzie paczki)")
        lines.append("-" * 88)
        for r in detail_rows:
            st_lbl = {"critical": "❌ KRYTYCZNA", "warning": "⚠️ OSTRZEŻENIE", "ok": "✅ OK"}.get(r["status"], r["status"])
            ratio_v = r.get("ratio")
            lines.append(
                f"▶ Paczka #{r['idx']} [{st_lbl}] — {r.get('html_file', '')} | "
                f"{r['html_len']} / {r['pdf_len'] or 'n/d'} zn. ({f'{ratio_v:.1f}%' if ratio_v is not None else 'n/d'})"
            )
            for sn in r.get("snippets") or []:
                lines.append(f"   {sev_icon.get(sn.get('severity'), '•')} [{sn.get('category', '')}] {sn.get('message', '')}")
                if sn.get("excerpt"):
                    lines.append(f"      » {sn['excerpt']}")
            for im in r.get("info_flags") or []:
                lines.append(f"   ℹ️ {im}")
        if fin_issues:
            lines.append("▶ Plik końcowy (HTML / PDF)")
            for sn in fin_issues:
                lines.append(f"   {sev_icon.get(sn.get('severity'), '•')} [{sn.get('category', '')}] {sn.get('message', '')}")
                if sn.get("excerpt"):
                    lines.append(f"      » {sn['excerpt']}")

    lines.append("")

    has_final_crit = any(it["severity"] == "critical" for it in final_audit.get("issues") or [])
    book_status = "critical" if (critical_chunks or has_final_crit) else ("warning" if (warning_chunks or final_audit.get("issues")) else "ok")

    return {
        "folder_name": folder_name,
        "path": book_dir,
        "target_lang": target_lang,
        "progress_path": progress_path,
        "has_progress": bool(progress_path),
        "total_chunks": total_chunks,
        "chunks_with_pdf": chunks_with_pdf,
        "critical_count": len(critical_chunks),
        "warning_count": len(warning_chunks),
        "ok_count": ok_count,
        "critical_chunks": critical_chunks,
        "truncated_chunks": truncated_chunks,
        "warning_chunks": warning_chunks,
        "status": book_status,
        "score": score,
        "grade": grade,
        "score_breakdown": score_breakdown,
        "sum_html_chars": sum_html_chars,
        "sum_pdf_chars": sum_pdf_chars,
        "overall_ratio": overall_ratio,
        "final_audit": final_audit,
        "glossary_audit": {
            "files": glossary_files,
            "total_entries": len(glossary_entries),
            "human_entries": sum(1 for e in glossary_entries if e.get("human_edit")),
            "ai_entries": sum(1 for e in glossary_entries if e.get("ai_edit")),
            "human_violations_count": total_gloss_human_viol,
            "untranslated_terms_count": total_gloss_untr_viol,
            "violated_chunks": sorted(set(gloss_violated_chunks)),
        },
        "sqlite_audit": sqlite_audit,
        "toc_glossary_audit": toc_gloss_hits,
        "rows": rows,
        "reset_info": reset_info,
        "text_lines": lines,
    }


def _final_html_metrics(book_dir: str, final_html_file: str) -> dict:
    """v1.7.6: metryki finalnego pliku .html (gotowej książki) — do porównywarki A vs B."""
    out = {"file": final_html_file or "", "exists": False, "chars": 0, "paras": [], "p_count": 0,
           "cont_lower": 0, "cont_trunc": 0, "dup_paras": 0, "dup_block": 0}
    path = os.path.join(book_dir, final_html_file) if final_html_file else ""
    if not path or not os.path.isfile(path):
        return out
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            soup = extract_visible_body_soup(fh.read())
    except Exception:
        return out
    for tag in soup.find_all(["nav"]):
        tag.decompose()
    for tag in soup.select("#cover-page, #glossary-appendix, #toc-page"):
        tag.decompose()

    def _nz(t: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", t or "")).strip()

    paras = [_nz(x.get_text(" ", strip=True)) for x in soup.find_all(["p", "li", "h1", "h2", "h3", "h4"])]
    paras = [x for x in paras if x]
    lo, tr = check_sentence_continuity(soup)
    dup_p, dup_blk, _ = detect_duplicate_blocks(soup)
    out.update({
        "exists": True,
        "chars": len(" ".join(paras)),
        "paras": paras,
        "p_count": len(paras),
        "cont_lower": lo,
        "cont_trunc": tr,
        "dup_paras": dup_p,
        "dup_block": dup_blk,
    })
    return out


def _compare_final_htmls(fa: dict, fb: dict, max_examples: int = 8) -> dict:
    """v1.7.6: różnice akapit po akapicie między finalnymi HTML A i B."""
    res = {"available": fa.get("exists") and fb.get("exists"), "similarity_pct": None,
           "changed": 0, "only_a": 0, "only_b": 0, "examples": [], "winner": "tie"}
    if not res["available"]:
        return res
    pa, pb = fa["paras"], fb["paras"]
    sm = difflib.SequenceMatcher(None, [x.lower() for x in pa], [x.lower() for x in pb], autojunk=False)
    res["similarity_pct"] = round(sm.ratio() * 100.0, 2)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        if op == "replace":
            res["changed"] += max(i2 - i1, j2 - j1)
        elif op == "delete":
            res["only_a"] += i2 - i1
        elif op == "insert":
            res["only_b"] += j2 - j1
        if len(res["examples"]) < max_examples:
            res["examples"].append({
                "op": op,
                "a": [_clip(x, 220) for x in pa[i1:i2][:2]],
                "b": [_clip(x, 220) for x in pb[j1:j2][:2]],
            })
    issues_a = fa["cont_lower"] + fa["cont_trunc"] + fa["dup_paras"]
    issues_b = fb["cont_lower"] + fb["cont_trunc"] + fb["dup_paras"]
    res["issues_a"], res["issues_b"] = issues_a, issues_b
    res["winner"] = "A" if issues_a < issues_b else ("B" if issues_b < issues_a else "tie")
    return res


def compare_book_dirs(dir_a: str, dir_b: str) -> dict:
    """Porównuje dwa foldery backupu (np. model A vs model B) tej samej książki: Score, metryki, paczka po paczce + podglądy tekstu."""
    dir_a = os.path.abspath(dir_a)
    dir_b = os.path.abspath(dir_b)
    res_a = analyze_book_dir(dir_a, reset_bad=False)
    res_b = analyze_book_dir(dir_b, reset_bad=False)

    rows_a = {r["idx"]: r for r in res_a["rows"]}
    rows_b = {r["idx"]: r for r in res_b["rows"]}
    all_idxs = sorted(set(rows_a.keys()) | set(rows_b.keys()))

    htmls_a, _, _, _ = _scan_dir_files(dir_a)
    htmls_b, _, _, _ = _scan_dir_files(dir_b)

    def _read_plain(path: str) -> str:
        if not path or not os.path.isfile(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                return extract_visible_body_text(extract_visible_body_soup(f.read()))
        except Exception:
            return ""

    chunk_diffs: list[dict] = []
    for idx in all_idxs:
        ra = rows_a.get(idx)
        rb = rows_b.get(idx)
        pa = _read_plain(htmls_a.get(idx, ""))
        pb = _read_plain(htmls_b.get(idx, ""))
        sim = round(difflib.SequenceMatcher(None, pa[:3500], pb[:3500]).ratio() * 100.0, 1) if (pa and pb) else None

        # Kto wygrywa w tej paczce?
        def _rank(r):
            if r is None:
                return (99, 99, 99.0)
            pen_r = abs(100.0 - r["ratio"]) if r["ratio"] is not None else 25.0
            return (len(r["crit_flags"]), len(r["warn_flags"]), round(pen_r, 1))

        rk_a, rk_b = _rank(ra), _rank(rb)
        winner = "A" if rk_a < rk_b else ("B" if rk_b < rk_a else "tie")

        chunk_diffs.append({
            "idx": idx,
            "status_a": ra["status"] if ra else "missing",
            "status_b": rb["status"] if rb else "missing",
            "len_a": ra["html_len"] if ra else 0,
            "len_b": rb["html_len"] if rb else 0,
            "ratio_a": ra["ratio"] if ra else None,
            "ratio_b": rb["ratio"] if rb else None,
            "crit_a": len(ra["crit_flags"]) if ra else 0,
            "crit_b": len(rb["crit_flags"]) if rb else 0,
            "warn_a": len(ra["warn_flags"]) if ra else 0,
            "warn_b": len(rb["warn_flags"]) if rb else 0,
            "flags_a": (ra["crit_flags"] + ra["warn_flags"]) if ra else ["BRAK PACZKI"],
            "flags_b": (rb["crit_flags"] + rb["warn_flags"]) if rb else ["BRAK PACZKI"],
            "similarity_pct": sim,
            "winner": winner,
            "excerpt_a": _clip(pa, 900),
            "excerpt_b": _clip(pb, 900),
        })

    overall_winner = "A" if res_a["score"] > res_b["score"] else ("B" if res_b["score"] > res_a["score"] else "tie")

    # v1.7.6: porównanie GOTOWYCH plików .html (po --rebuild paczki są identyczne, zmienia się tylko książka)
    fin_a = _final_html_metrics(dir_a, (res_a.get("final_audit") or {}).get("final_html_file", ""))
    fin_b = _final_html_metrics(dir_b, (res_b.get("final_audit") or {}).get("final_html_file", ""))
    fin_cmp = _compare_final_htmls(fin_a, fin_b)
    if overall_winner == "tie" and fin_cmp.get("winner") in ("A", "B"):
        overall_winner = fin_cmp["winner"]

    def _compact_side(r: dict) -> dict:
        return {
            "folder_name": r["folder_name"],
            "path": r["path"],
            "score": r["score"],
            "grade": r["grade"],
            "score_breakdown": r["score_breakdown"],
            "total_chunks": r["total_chunks"],
            "critical_count": r["critical_count"],
            "warning_count": r["warning_count"],
            "ok_count": r["ok_count"],
            "sum_html_chars": r["sum_html_chars"],
            "sum_pdf_chars": r["sum_pdf_chars"],
            "overall_ratio": r["overall_ratio"],
            "final_audit": r["final_audit"],
            "glossary_audit": r["glossary_audit"],
            "sqlite_audit": r["sqlite_audit"],
        }

    report_lines = [
        "=" * 88,
        f"AQUARIUS CODEX PRO — PORÓWNANIE JAKOŚCI A vs B ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        "=" * 88,
        f"A: {res_a['folder_name']}  →  ⭐ {res_a['score']}/100 ({res_a['grade']}) | paczki: {res_a['total_chunks']} | ❌ {res_a['critical_count']} | ⚠️ {res_a['warning_count']} | objętość: {res_a['overall_ratio'] or 'n/d'}%",
        f"B: {res_b['folder_name']}  →  ⭐ {res_b['score']}/100 ({res_b['grade']}) | paczki: {res_b['total_chunks']} | ❌ {res_b['critical_count']} | ⚠️ {res_b['warning_count']} | objętość: {res_b['overall_ratio'] or 'n/d'}%",
        f"🏆 Zwycięzca ogólny: {'REMIS' if overall_winner == 'tie' else overall_winner}"
        + (" (rozstrzygnięty plikiem końcowym .html)" if res_a["score"] == res_b["score"] and overall_winner != "tie" else ""),
        "-" * 88,
        f"{'Paczka':<7} | {'A (zn. / % / st.)':<22} | {'B (zn. / % / st.)':<22} | {'Zbieżn.':>7} | {'Lepszy'}",
        "-" * 88,
    ]
    for d in chunk_diffs:
        sa = f"{d['len_a']} / {d['ratio_a'] if d['ratio_a'] is not None else 'n/d'}% / {d['status_a']}"
        sb = f"{d['len_b']} / {d['ratio_b'] if d['ratio_b'] is not None else 'n/d'}% / {d['status_b']}"
        sim_s = f"{d['similarity_pct']:.1f}%" if d["similarity_pct"] is not None else "n/d"
        report_lines.append(f"#{d['idx']:<6} | {sa:<22} | {sb:<22} | {sim_s:>7} | {d['winner']}")
    report_lines.append("")

    report_lines.append("-" * 88)
    report_lines.append("📘 PLIK KOŃCOWY .HTML — A vs B (gotowa książka, także po --rebuild)")
    report_lines.append("-" * 88)
    if not fin_cmp.get("available"):
        report_lines.append(
            f"ℹ️ Brak finalnego .html w {'A' if not fin_a.get('exists') else 'B'} — porównanie pliku końcowego pominięte."
        )
    else:
        for lbl, fm in (("A", fin_a), ("B", fin_b)):
            report_lines.append(
                f"{lbl}: {fm['file']} | {fm['chars']:,} zn. | akapitów: {fm['p_count']} | "
                f"urwane zdania: {fm['cont_trunc']} | mała litera: {fm['cont_lower']} | "
                f"zdublowane akapity: {fm['dup_paras']}" + (f" (blok {fm['dup_block']})" if fm["dup_block"] >= 2 else "")
            )
        report_lines.append(
            f"Zbieżność akapitów: {fin_cmp['similarity_pct']}% | zmienione: {fin_cmp['changed']} | "
            f"tylko w A: {fin_cmp['only_a']} | tylko w B: {fin_cmp['only_b']} | "
            f"🏆 lepszy plik końcowy: {'REMIS' if fin_cmp['winner'] == 'tie' else fin_cmp['winner']}"
        )
        if fin_cmp["examples"]:
            report_lines.append("Przykłady różnic (A → B):")
            for ex in fin_cmp["examples"]:
                op_lbl = {"replace": "zmiana", "delete": "tylko w A", "insert": "tylko w B"}.get(ex["op"], ex["op"])
                report_lines.append(f"  • [{op_lbl}]")
                for t in ex["a"]:
                    report_lines.append(f"      A: {t}")
                for t in ex["b"]:
                    report_lines.append(f"      B: {t}")
    report_lines.append("")

    return {
        "compared_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "overall_winner": overall_winner,
        "a": _compact_side(res_a),
        "b": _compact_side(res_b),
        "chunk_diffs": chunk_diffs,
        "final_compare": {
            "a": {k: v for k, v in fin_a.items() if k != "paras"},
            "b": {k: v for k, v in fin_b.items() if k != "paras"},
            **fin_cmp,
        },
        "wins_a": sum(1 for d in chunk_diffs if d["winner"] == "A"),
        "wins_b": sum(1 for d in chunk_diffs if d["winner"] == "B"),
        "ties": sum(1 for d in chunk_diffs if d["winner"] == "tie"),
        "report_text": "\n".join(report_lines),
    }


def diagnose_book_dir(book_dir: str, reset_bad: bool = False, reset_truncated: bool = False) -> list[str]:
    return analyze_book_dir(book_dir, reset_bad=reset_bad, reset_truncated=reset_truncated)["text_lines"]


def analyze_target(target_path: str, reset_bad: bool = False, progress_cb=None, reset_truncated: bool = False) -> dict:
    target = os.path.abspath(target_path)
    book_dirs = discover_book_dirs(target)
    books: list[dict] = []
    all_lines: list[str] = [
        f"AQUARIUS CODEX PRO — RAPORT DIAGNOSTYKI BACKUPU ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        f"Cel skanowania: {target}",
        f"Znaleziono folderów: {len(book_dirs)}",
        "",
    ]

    total_books = len(book_dirs)
    for b_idx, bdir in enumerate(book_dirs, start=1):
        def _inner_cb(fname, cur_c, tot_c, _bi=b_idx, _tb=total_books):
            if progress_cb:
                pct = int((((_bi - 1) + (cur_c / max(1, tot_c))) / max(1, _tb)) * 100)
                progress_cb(pct, f"[{_bi}/{_tb}] {fname} · paczka {cur_c}/{tot_c}")

        res = analyze_book_dir(bdir, reset_bad=reset_bad, progress_cb=_inner_cb, reset_truncated=reset_truncated)
        books.append(res)
        all_lines.extend(res["text_lines"])

    scored_books = [b["score"] for b in books if b["total_chunks"] > 0]
    avg_score = int(round(sum(scored_books) / len(scored_books))) if scored_books else 0

    summary = {
        "target": target,
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "books_count": len(books),
        "books_ok": sum(1 for b in books if b["status"] == "ok"),
        "books_warning": sum(1 for b in books if b["status"] == "warning"),
        "books_critical": sum(1 for b in books if b["status"] == "critical"),
        "total_chunks": sum(b["total_chunks"] for b in books),
        "chunks_with_pdf": sum(b["chunks_with_pdf"] for b in books),
        "total_critical": sum(b["critical_count"] for b in books),
        "total_truncated": sum(len(b.get("truncated_chunks") or []) for b in books),
        "total_warnings": sum(b["warning_count"] for b in books),
        "avg_score": avg_score,
        "books": books,
        "report_text": "\n".join(all_lines),
    }
    return summary


REPORTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Raports")


def _report_out_path(user_path: str, name_hint: str) -> str:
    """v1.7.6: raporty trafiają do Aquarius Codex PRO\\Raports (sama nazwa pliku → do Raports; brak nazwy → automatyczna)."""
    os.makedirs(REPORTS_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if not user_path:
        safe = re.sub(r'[\\/*?:"<>|\s]+', "_", name_hint or "raport").strip("._") or "raport"
        return os.path.join(REPORTS_DIR, f"{safe[:90]}_raport_{ts}.txt")
    if not os.path.isabs(user_path) and not os.path.dirname(user_path):
        return os.path.join(REPORTS_DIR, user_path)
    return os.path.abspath(user_path)


def main():
    parser = argparse.ArgumentParser(
        description="Analiza i diagnostyka paczek HTML, plików końcowych, grafik, glosariusza i SQLite w backup/ Aquarius Codex Pro."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "backup"),
        help="Ścieżka do folderu backup/ lub konkretnego podfolderu książki (domyślnie ./backup).",
    )
    parser.add_argument(
        "--report",
        default="",
        help="Plik .txt raportu (sama nazwa → zapis do Raports\\; domyślnie raport zapisuje się automatycznie w Raports\\).",
    )
    parser.add_argument(
        "--reset-bad",
        action="store_true",
        help="Usuwa krytycznie uszkodzone paczki HTML i odpina je w progress.json do ponownego wygenerowania.",
    )
    parser.add_argument(
        "--reset-truncated",
        action="store_true",
        help="Usuwa paczki z urwanym tekstem (którego składanie nie naprawiło) i odpina je w progress.json do ponownego tłumaczenia.",
    )
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("DIR_A", "DIR_B"),
        help="Porównaj jakość tłumaczenia dwóch folderów backupu (np. Model A vs Model B).",
    )
    args = parser.parse_args()

    if args.compare:
        comp = compare_book_dirs(args.compare[0], args.compare[1])
        print(comp["report_text"])
        hint = "compare_" + os.path.basename(os.path.normpath(args.compare[0])) + "_VS_" + os.path.basename(os.path.normpath(args.compare[1]))
        out_p = _report_out_path(args.report, hint)
        with open(out_p, "w", encoding="utf-8") as f:
            f.write(comp["report_text"])
        print(f"\n💾 Raport porównawczy zapisany do: {out_p}")
        sys.exit(0)

    target = os.path.abspath(args.target)
    if not os.path.isdir(target):
        print(f"[!] Nie znaleziono folderu: {target}")
        sys.exit(1)

    result = analyze_target(target, reset_bad=args.reset_bad, reset_truncated=args.reset_truncated)
    if not result["books"]:
        print(f"[!] Brak podfolderów z paczkami w: {target}")
        sys.exit(0)

    print(result["report_text"])

    hint = os.path.basename(os.path.normpath(target)) if len(result["books"]) == 1 else f"{os.path.basename(os.path.normpath(target))}_{len(result['books'])}_ksiazki"
    out_p = _report_out_path(args.report, hint)
    with open(out_p, "w", encoding="utf-8") as f:
        f.write(result["report_text"])
    print(f"\n💾 Raport zapisany do: {out_p}")


if __name__ == "__main__":
    main()
