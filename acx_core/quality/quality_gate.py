"""Level-1 Quality Gate (zero AI tokens): chunk auditor, duplicate detector, continuity & TOC checks."""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
from bs4 import BeautifulSoup

from acx_core.extractors.vision_audit import _LOST_FORMULA_RE, remove_paraphrased_repeats_html
from acx_core.llm.router import _eng_sig, _has_valid_api_key, _is_google_translate_engine
from acx_core.quality.response_guard import has_repetition_loop
from acx_core.quality.text_cleaner import deduplicate_adjacent_paragraphs
from acx_core.shared.html_utils import (
    _are_distinct_numbered_or_titled_items,
    _heading_match_score,
    _normalize_text,
    _strip_existing_toc_number,
    _strip_leading_chapter_num,
    _strip_running_header_digits,
    strip_zero_width_text as _qg_vis_text,
)
from acx_core.shared.lang_detect import (
    _CONT_END_EXT_RE,
    _LANG_STOPWORDS,
    _SENT_END_EXT_RE,
    _is_citation_text,
    detect_dominant_script,
    detect_text_script_share,
    get_length_thresholds,
    get_script_profile,
)
from acx_core.shared.latex import _escape_latex_in_json_text

logger = logging.getLogger(__name__)


_QG_PT_UNIQUE_MARKERS = {
    "não", "também", "entretanto", "porém", "você", "vocês", "senhora",
    "então", "assim", "muito", "todos", "todas", "pelos", "pelas", "ainda",
    "através", "conosco", "coração", "atenção", "emoção", "razão", "irmão",
}
_QG_ARTIFACT_HTML_RE = re.compile(
    r"(?:(?<!<)\b(?:paragraph|\.p)>|</?(?:DRAFT_HTML|SOURCE_TEXT)>)",
    flags=re.IGNORECASE,
)
_QG_UNTRANSLATED_LABELS_RE = re.compile(
    r"\b(?:Psicografada|Psicografado|Ditada\s+pel[oa]|Ditado\s+pel[oa]|"
    r"Federação\s+Espírita|Versão\s+digitalizada)\b",
    flags=re.IGNORECASE,
)
_QG_GLUED_CAMEL_RE = re.compile(
    r"(?<![A-ZĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż])[a-ząćęłńóśźż]{2,}[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]{2,}"
)
_QG_CAMEL_WHITELIST = {
    "iphone", "ipad", "ipod", "icloud", "imac", "ebay", "youtube", "paypal",
    "javascript", "typescript", "chatgpt", "openai", "github", "gitlab",
    "macbook", "playstation", "powerpoint", "onedrive", "sharepoint",
    "whatsapp", "tiktok", "linkedin", "wordpress", "latex", "mathml",
    "pypdf", "docling", "libreoffice", "bricscad", "capcut", "wechat",
    "alipay", "surfshark", "tailscale", "handbrake", "makemkv", "mcdonald",
    "mcdonalds", "macallister", "deinkarnacja",
}


_QG_ADDR_COUNTRY_RE = re.compile(
    r"\b(?:England|Scotland|Wales|Ireland|Germany|Switzerland|Austria|Sweden|Norway|Denmark|Finland|Holland|"
    r"Netherlands|Belgium|France|Italy|Spain|Portugal|Poland|Canada|Australia|Japan|India|USA|U\.S\.A\.|UK|"
    r"Deutschland|Schweiz|Österreich|Polska|Niemcy|Szwajcaria|Szwecja|Anglia|Holandia|Francja|Włochy)\b")
_QG_ADDR_CODE_RE = re.compile(r"\b(?:[A-Z]{1,3}-\d{3,5}|\d{2}-\d{3}|\d{4,6}|[A-Z]{1,2}\d{1,2}[A-Z]?\s\d[A-Z]{2})\b")
_QG_ADDR_TITLE_RE = re.compile(r"\b(?:Dr|Prof|Dipl|Ing|Inc|Ltd|GmbH|Str|Box|Tel|Fax)\b\.?")


_QG_CATALOG_MARK_RE = re.compile(r"\b(?:f|ff|fol|k|ur|zm|str|p|pp|nr|ms|mss|dr|mr|pan|vol|tom)\b\.?", re.I)


def _qg_looks_like_address_list(plain: str) -> bool:
    """v1.8.1: lista adresów / instytucji / nazw własnych („Prof. E. A. Muller, D-3400 Gottingen, West Germany”)
    oraz katalogi/rejestry nazwisk i numerów folii/stron zostają w oryginale — to nie jest błąd braku polskich znaków."""
    words = re.findall(r"[^\W\d_]{2,}", plain)
    if len(words) < 4:
        return False
    # Rejestr nazwisk i numerów folii/stron rozdzielony średnikami (np. katalog rękopisów)
    from acx_core import runtime as _rt_qg
    _is_cat_prof = getattr(_rt_qg, "STAGE_QG_PROFILE", "") == "catalog_citations"
    _min_cat = 2 if _is_cat_prof else 3
    semicolons = plain.count(";")
    nums = len(re.findall(r"\b\d{1,4}\b", plain))
    if semicolons >= _min_cat and nums >= _min_cat:
        long_w = [w for w in words if len(w) >= 3 and w.lower() not in ("pan", "sir", "von", "van", "del", "der", "den", "des", "und", "the", "and", "for")]
        en_hits = sum(1 for w in words if w.lower() in _LANG_STOPWORDS["en"])
        if long_w and sum(1 for w in long_w if w[0].isupper()) / len(long_w) >= 0.55 and en_hits <= max(2, len(words) // 15):
            if len(_QG_CATALOG_MARK_RE.findall(plain)) >= _min_cat:
                return True
    folio_refs = len(re.findall(r"\bf{1,2}\.\s*(?:\d+\s*[ab]?\b|[;,.]|$)", plain, flags=re.IGNORECASE))
    if semicolons >= _min_cat and folio_refs >= _min_cat:
        en_hits = sum(1 for w in words if w.lower() in _LANG_STOPWORDS["en"])
        if en_hits <= 1:
            return True
    stop = sum(1 for w in words if w.lower() in _LANG_STOPWORDS["en"] or w.lower() in _LANG_STOPWORDS["pl"])
    if stop > max(2, len(words) // 8):
        return False
    caps = sum(1 for w in words if w[0].isupper())
    if caps / len(words) < 0.6:
        return False
    markers = (len(_QG_ADDR_COUNTRY_RE.findall(plain)) + len(_QG_ADDR_CODE_RE.findall(plain))
               + len(_QG_ADDR_TITLE_RE.findall(plain)))
    return markers >= 2


_QG_NAME_JOIN_RE = re.compile(r"^(?:and|und|et|y|e|i|oraz|и|và|ve|en|og|och|of|the|for|de|del|der|van|von|la|le|&)$", re.I)


def _qg_is_name_cell(text: str) -> bool:
    """v1.8.1: komórka listy nazw (sponsorzy, fundacje, autorzy): krótka, bez zdań, głównie wyrazy z wielkiej litery."""
    t = re.sub(r"\s+", " ", (text or "")).strip()
    if not t or len(t) > 90 or re.search(r"[.!?;:]\s+[a-zà-ÿ]", t):
        return False
    words = [w for w in re.findall(r"[^\W\d_][^\s,()]*", t) if not _QG_NAME_JOIN_RE.match(w)]
    if not words or len(words) > 10:
        return False
    caps = sum(1 for w in words if w[0].isupper())
    return caps >= 2 and caps / len(words) >= 0.5 or (len(words) == 1 and words[0][0].isupper())


def _qg_name_list_tables(soup: BeautifulSoup) -> list:
    """v1.8.1: tabele będące listą nazw własnych (np. lista sponsorów OpenStax) — nie oceniamy w nich języka."""
    out = []
    for tb in soup.find_all("table"):
        cells = [c.get_text(" ", strip=True) for c in tb.find_all(["td", "th"])]
        cells = [c for c in cells if c]
        if len(cells) >= 4 and sum(1 for c in cells if _qg_is_name_cell(c)) / len(cells) >= 0.7:
            out.append(tb)
    return out


def _qg_check_block_lang(text: str, src_words: set[str], target_lang: str) -> str:
    plain = re.sub(r"\s+", " ", (text or "")).strip()
    if len(plain) < 75:
        return ""
    if _qg_looks_like_address_list(plain):
        return ""
    tgt_prof = get_script_profile(target_lang)
    if tgt_prof["is_non_latin"]:
        tgt_share = detect_text_script_share(plain, target_lang)
        if tgt_share >= 0.35:
            return ""
        if len(plain) >= 140 and tgt_share < 0.08:
            latin_w = [w for w in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", plain.lower()) if not re.fullmatch(r"[ivxlcdm]+", w)]
            if len(latin_w) >= 10 and (not src_words or len(src_words & set(latin_w)) / max(1, len(set(latin_w))) >= 0.45):
                return "ORIG"
        return ""
    # v1.8.1: akapit będący wzorem/tabelą LaTeX („$$\\begin{array}…”, „x^{2} & 2x \\\\”) to nie tekst do oceny języka
    if re.search(r"\\(?:frac|begin|end|rule|sqrt|cdot|times|left|right|mathrm|text)\b|\$", plain) \
            or len(re.findall(r"[=+^_{}&\\]", plain)) >= max(6, len(plain) // 25):
        return ""
    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", plain.lower())
    # v1.7.9z: liczby rzymskie (CXXXIX, CXL…) to nie słowa — lista numerów rozdziałów nie jest „bez polskich znaków”
    words = [w for w in words if not re.fullmatch(r"[ivxlcdm]+", w)]
    if len(words) < 12:
        return ""

    if target_lang == "pl":
        # v1.7.10: polskie opisy bibliograficzne z cytowanym obcojęzycznym tytułem w cudzysłowie („Libro de ... 1668”)
        _unq = re.sub(r'["„«][^"”»]{12,300}["”»]', " ", plain)
        if _unq != plain and (
            re.search(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", _unq)
            or any(w in _LANG_STOPWORDS["pl"] for w in re.findall(r"[a-ząćęłńóśźż]+", _unq.lower()))
        ):
            _w_eval = [
                w for w in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", _unq.lower())
                if not re.fullmatch(r"[ivxlcdm]+", w)
            ]
        else:
            _w_eval = words
        pl_hits = sum(1 for w in _w_eval if w in _LANG_STOPWORDS["pl"])
        en_hits = sum(1 for w in _w_eval if w in _LANG_STOPWORDS["en"])
        pt_hits = sum(1 for w in _w_eval if w in _LANG_STOPWORDS["pt"])
        pt_unique = sum(1 for w in _w_eval if w in _QG_PT_UNIQUE_MARKERS or w.endswith(("ção", "ções", "ões")))
        pl_diac = len(re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", plain))
        if en_hits >= 4 and en_hits > pl_hits * 1.4:
            return "EN"
        if (pt_hits >= 4 and pt_hits > pl_hits * 1.4) or (pt_unique >= 2 and pl_hits <= 1 and pl_diac == 0):
            return "PT"
        if len(plain) >= 280 and pl_diac == 0 and pl_hits < 3:
            return "NO_PL"

    if src_words and len(plain) >= 110:
        # v1.7.9: liczby rzymskie i nazwy własne z wielkiej litery nie są dowodem braku tłumaczenia
        lower_tokens = [
            w.lower()
            for w in re.findall(r"(?<![\w])[a-zà-öø-ÿąćęłńóśźż][A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]{3,}", plain)
            if not re.fullmatch(r"[ivxlcdm]+", w.lower())
        ]
        out_words = set(lower_tokens)
        if len(out_words) >= 10:
            overlap = len(src_words & out_words) / len(out_words)
            new_set = out_words - src_words
            if len(new_set) > max(3, int(len(out_words) * 0.2)):
                return ""
            en_h = sum(1 for w in words if w in _LANG_STOPWORDS["en"])
            pl_h = sum(1 for w in words if w in _LANG_STOPWORDS["pl"])
            if not (en_h >= 4 and en_h > pl_h * 1.4) and (
                any(re.search(r"[ąćęłńóśźż]", w) for w in new_set)
                or re.search(r"[âîûāīūṛṣṇṭḍ]|\bŚri\b|\bSri\b", plain)
            ):
                return ""
            if target_lang == "pl":
                pl_hits = sum(1 for w in words if w in _LANG_STOPWORDS["pl"])
                if overlap >= 0.55 and pl_hits <= 1:
                    return "ORIG"
            elif overlap >= 0.65:
                return "ORIG"
    return ""


def _qg_check_language_by_paragraphs(
    soup: BeautifulSoup,
    html_plain: str,
    src_plain: str,
    target_lang: str,
) -> list[str]:
    issues: list[str] = []
    # v1.8.1: tabele-listy nazw (sponsorzy, fundacje) wyłączone z oceny języka — nazw się nie tłumaczy
    _name_tbls = _qg_name_list_tables(soup)
    if _name_tbls:
        _ids = {id(t) for t in _name_tbls}
        _eval = BeautifulSoup(str(soup), "html.parser")
        for _tb in _qg_name_list_tables(_eval):
            _tb.decompose()
        _np = _eval.get_text(" ", strip=True)
        if len(_np) < len(html_plain):
            html_plain = _np
    else:
        _ids = set()
    all_p_qg = [
        p.get_text(" ", strip=True) for p in soup.find_all(["p", "li"])
        if p.get_text(" ", strip=True) and not any(id(par) in _ids for par in p.parents)
    ]
    eval_p_qg = [
        t for idx_t, t in enumerate(all_p_qg)
        if not _is_citation_text(t)
        and not _qg_looks_like_address_list(t)
        and not (
            len(t) <= 260
            and t.lstrip()[:1] in ('„', '"', '«', '“')
            and idx_t + 1 < len(all_p_qg)
            and len(re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", all_p_qg[idx_t + 1])) >= 2
        )
    ]
    eval_plain = " ".join(eval_p_qg).strip() if eval_p_qg else ""
    # v1.8.1: do zbieżności z oryginałem nie liczymy adresów www/e-mail, bloków katalogowych/cytatów ani wyrazów z wielkiej litery
    _ov_plain = re.sub(r"\S+@\S+|(?:https?://|www\.)\S+|\b[\w.-]+\.(?:org|com|net|edu|gov)(?:/\S*)?", " ", eval_plain)
    _ov_words = {w.lower() for w in re.findall(r"(?<![\w])[a-zà-öø-ÿąćęłńóśźż][A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]{3,}", _ov_plain)}
    cit_share = ((len(all_p_qg) - len(eval_p_qg)) / len(all_p_qg)) if all_p_qg else 0.0
    tgt_prof = get_script_profile(target_lang)
    if len(html_plain) >= 90 and cit_share < 0.5:  # v1.7.6 (T5): paczka-bibliografia pomija miarę całościową
        if tgt_prof["is_non_latin"]:
            tgt_share = detect_text_script_share(html_plain, target_lang)
            src_dom = detect_dominant_script(src_plain) if src_plain else ""
            if tgt_share >= 0.35:
                pass  # poprawny skrypt docelowy (np. CJK/cyrylica/RTL) — nazwy własne łacińskie nie są wyciekiem
            elif len(html_plain) >= 120 and tgt_share < 0.08 and src_dom != tgt_prof["script"]:
                issues.append(f"BRAK ZNAKÓW SKRYPTU DOCELOWEGO ({tgt_prof['script']}: {tgt_share:.0%})")
            elif src_plain and len(src_plain) >= 90 and tgt_share < 0.20:
                words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", html_plain.lower())
                src_w = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", src_plain.lower()))
                out_w = _ov_words
                if len(out_w) >= 15 and src_w:
                    ov = len(src_w & out_w) / max(1, len(out_w))
                    if ov >= 0.42:
                        issues.append(f"NIEPRZETŁUMACZONY ORYGINAŁ ({ov:.0%} zbieżności)")
        else:
            words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", html_plain.lower())
            if len(words) >= 15:
                if target_lang == "pl":
                    pl_hits = sum(1 for w in words if w in _LANG_STOPWORDS["pl"])
                    en_hits = sum(1 for w in words if w in _LANG_STOPWORDS["en"])
                    pt_hits = sum(1 for w in words if w in _LANG_STOPWORDS["pt"])
                    pl_diac = len(re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", html_plain))
                    if en_hits >= 4 and en_hits > pl_hits * 1.4:
                        issues.append(f"WYCIEK EN (PL={pl_hits}, EN={en_hits})")
                    if pt_hits >= 4 and pt_hits > pl_hits * 1.4:
                        issues.append(f"WYCIEK PT (PL={pl_hits}, PT={pt_hits})")
                    if len(html_plain) >= 300 and pl_diac == 0 and pl_hits < 3:
                        issues.append("BRAK POLSKICH ZNAKÓW")
                if src_plain and len(src_plain) >= 90:
                    src_w = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", src_plain.lower()))
                    out_w = _ov_words
                    if src_w and len(out_w) >= 10:
                        ov = len(src_w & out_w) / max(1, len(out_w))
                        if ov >= 0.42:
                            issues.append(f"NIEPRZETŁUMACZONY ORYGINAŁ ({ov:.0%} zbieżności)")

    src_words = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", (src_plain or "").lower()))
    p_texts = [t for t in all_p_qg if not _is_citation_text(t)]
    if not p_texts:
        return issues

    counts = {"EN": 0, "PT": 0, "ORIG": 0, "NO_PL": 0}
    flagged: set[int] = set()
    for idx_p, txt in enumerate(p_texts):
        hit = _qg_check_block_lang(txt, src_words, target_lang)
        if (
            hit == "ORIG"
            and len(txt) <= 260
            and txt.lstrip()[:1] in ('„', '"', '«', '“')
            and idx_p + 1 < len(p_texts)
            and not _qg_check_block_lang(p_texts[idx_p + 1], src_words, target_lang)
        ):
            # Quoted original title directly followed by its translation in the next block
            hit = ""
        if hit:
            counts[hit] += 1
            flagged.add(idx_p)

    for idx_p in range(len(p_texts) - 1):
        if idx_p in flagged or (idx_p + 1) in flagged:
            continue
        if len(p_texts[idx_p]) < 140 or len(p_texts[idx_p + 1]) < 140:
            hit = _qg_check_block_lang(p_texts[idx_p] + " " + p_texts[idx_p + 1], src_words, target_lang)
            if hit in ("EN", "PT", "ORIG"):
                counts[hit] += 1
                flagged.add(idx_p)
                flagged.add(idx_p + 1)

    if counts["EN"] > 0 and not any("WYCIEK EN" in s for s in issues):
        issues.append(f"WYCIEK EN ({counts['EN']} akap.)")
    if counts["PT"] > 0 and not any("WYCIEK PT" in s for s in issues):
        issues.append(f"WYCIEK PT ({counts['PT']} akap.)")
    if counts["ORIG"] > 0 and not any("NIEPRZETŁUMACZONY" in s for s in issues):
        issues.append(f"NIEPRZETŁUMACZONY FRAGMENT ({counts['ORIG']} akap.)")
    if counts["NO_PL"] > 0 and not any("BRAK POLSKICH ZNAKÓW" in s for s in issues) and not counts["EN"] and not counts["PT"]:
        issues.append(f"BRAK POLSKICH ZNAKÓW ({counts['NO_PL']} akap.)")
    return issues


def _qg_detect_duplicate_blocks(soup: BeautifulSoup) -> tuple[int, int, int]:
    blocks: list[tuple[str, set[str], bool, str]] = []
    heading_norms: list[str] = []

    for tag in soup.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
        raw = tag.get_text(" ", strip=True)
        # v1.8.1: wzory LaTeX ($…$, $$…$$) nie liczą się do podobieństwa — różne wzory mają te same \text, \frac, 10^{n}
        norm = _normalize_text(re.sub(r"\$\$.*?\$\$|\$[^$]*\$", " ", raw, flags=re.S))
        if not norm:
            continue
        has_num = bool(re.match(r"^\d{1,3}[\.\s\-–—]+[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]", raw))
        is_hdr = tag.name in ("h1", "h2", "h3", "h4") or (len(raw) <= 85 and has_num)
        if is_hdr:
            h_clean = _strip_leading_chapter_num(norm)
            if len(h_clean) >= 4 and (has_num or len(h_clean.split()) >= 2):
                heading_norms.append(h_clean)
        if len(norm) >= 45:
            stems = {w[:5] for w in norm.split() if len(w) >= 4}
            blocks.append((norm, stems, is_hdr, raw))

    dup_headings = 0
    for i in range(len(heading_norms)):
        for j in range(i + 1, min(len(heading_norms), i + 6)):
            if _heading_match_score(heading_norms[i], heading_norms[j], heading_norms[j]) >= 0.80:
                dup_headings += 1
                break

    n = len(blocks)
    if n < 2:
        return 0, 0, dup_headings

    def _sim(a: int, b: int, strict: bool = False) -> bool:
        ta, sa, _, ra = blocks[a]
        tb, sb, _, rb = blocks[b]
        if _are_distinct_numbered_or_titled_items(ra, rb):
            return False
        if min(len(ta), len(tb)) / max(1, max(len(ta), len(tb))) < (0.50 if strict else 0.42):
            return False
        jacc = (len(sa & sb) / max(1, len(sa | sb))) if (sa and sb) else 0.0
        if jacc < (0.30 if strict else 0.24):
            return False
        ratio = difflib.SequenceMatcher(None, ta[:500], tb[:500]).ratio()
        return (ratio >= 0.54 or jacc >= 0.44) if strict else (ratio >= 0.46 or jacc >= 0.38)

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
            if _sim(i, j, strict=(j - i <= 2)):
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
            and _sim(i + k, found_j + k, strict=False)
        ):
            k += 1
        if k >= 2:
            dup_paras += k
            max_block = max(max_block, k)
            for off in range(k):
                skip.add(found_j + off)
            i += k
            continue
        if found_j - i <= 4 and len(blocks[i][0]) >= 75 and _sim(i, found_j, strict=True):
            dup_paras += 1
            max_block = max(max_block, 1)
            skip.add(found_j)
        i += 1
    return dup_paras, max_block, dup_headings


_QG_FIG_CAPTION_RE = re.compile(
    r"^(?:RYSUNEK|Rys\.|Ryc\.|FIGURE|Fig\.|TABELA|Table|SCHEMAT|DIAGRAM)\s+\d+(?:\.\d+)*\b",
    flags=re.IGNORECASE,
)
_QG_CHEM_LABEL_ITEM_RE = re.compile(
    r"^(?:[A-Z][A-Za-z0-9₀-₉⁰-⁹()+\-]{0,14}:\s+|\d+\.\s+(?:Krok|Step)\s+\d+)",
)
_QG_EMBEDDED_CHEM_LABEL_RE = re.compile(r"\b[A-Z][A-Za-z0-9₀-₉⁰-⁹()+\-]{1,12}:\s+")


def _qg_continues_into_formula(prev_tag, cur_tag, prev_txt: str) -> bool:
    t = (prev_txt or "").rstrip()
    if re.search(r"(?:\$|\*|\}|=|\\\]|\\\))$", t):
        return True
    raw_prev = (prev_tag.get_text(" ", strip=True) if hasattr(prev_tag, "get_text") else "") or ""
    if raw_prev.startswith(("$$", "\\[")) or raw_prev.endswith(("$$", "\\]")):
        return True
    if hasattr(prev_tag, "get") and "math-block" in (prev_tag.get("class") or []):
        return True
    # v1.7.9zn / v2.0: akapit kończy się wzorem w zapisie liniowym lub wynikiem równania z jednostką
    if re.search(r"[=+−×·/^]\s*[\w²³⁰-⁹]{1,6}\s*$", t) and re.search(r"[=+−]", t[-40:]):
        return True
    if re.search(r"=\s*[-+−]?\d[\d.,\s]*[^\n.!?]{0,35}$", t[-70:]):
        return True
    try:
        # v1.7.9zn: wzór blokowy jako „goły” tekst między akapitami („</p> $$\\frac{dy}{dx} = ax^{12},$$ <p>gdzie…”)
        for _sb in list(prev_tag.next_siblings)[:6]:
            if _sb is cur_tag:
                break
            if isinstance(_sb, str) and _sb.strip() and ("$$" in _sb or "\\[" in _sb or "=" in _sb):
                return True
        sib = prev_tag.find_next_sibling()
        hops = 0
        while sib is not None and sib is not cur_tag and hops < 4:
            hops += 1
            if getattr(sib, "name", None) in ("svg", "math", "img", "figure", "table") or (
                hasattr(sib, "find") and sib.find(["svg", "math", "img"]) is not None
            ):
                return True
            st = sib.get_text(" ", strip=True) if hasattr(sib, "get_text") else ""
            if st.startswith(("$$", "\\[", "\\begin")):
                return True
            sib = sib.find_next_sibling()
        if (cur_tag.get_text(" ", strip=True) or "").startswith(("$$", "\\[")):
            return True
    except Exception:
        return False
    return False


# _QG_ZW_RE and _qg_vis_text imported from acx_core.shared.html_utils above.


def _qg_check_sentence_continuity(soup: BeautifulSoup) -> tuple[int, int]:
    # v1.7.9zm: znaki zerowej szerokości (podpis) nie są treścią — wcześniej dawały fałszywe „urwane akapity”
    elems = [t for t in soup.find_all(["h1", "h2", "h3", "h4", "p", "li"]) if _qg_vis_text(t)]
    if len(elems) < 2:
        return 0, 0
    orph_lower = 0
    mid_trunc = 0
    for idx in range(1, len(elems)):
        prev_tag, cur_tag = elems[idx - 1], elems[idx]
        if cur_tag.name != "p":
            continue
        cur_txt = _qg_vis_text(cur_tag)
        prev_txt = _qg_vis_text(prev_tag)
        if len(cur_txt) < 25:
            continue
        # v1.7.9zn: wiersz wzoru („dy/dx = …”, „log 0,5 = …”) zaczyna się małą literą i nie jest urwanym akapitem
        _is_formula = bool(re.match(r"^(?:[^\s=]{1,18}\s*=|(?:log|ln|lg|sin|cos|tan|cot|lim|exp|d[a-z]?/d|∫|√))", cur_txt)) or (
            "=" in cur_txt[:30] and len(re.findall(r"[^\W\d_]{4,}", cur_txt[:40])) <= 2)
        if re.match(r"^[a-ząćęłńóśźż]{2,}", cur_txt) and not _is_formula and not _qg_continues_into_formula(prev_tag, cur_tag, prev_txt):
            if prev_tag.name in ("h1", "h2", "h3", "h4") or (
                bool(_SENT_END_EXT_RE.search(prev_txt)) and len(prev_txt) >= 40
            ):
                orph_lower += 1
        if prev_tag.name == "p" and len(prev_txt) >= 60:
            # v2.0: podpis rysunku/tabeli na początku kolejnego akapitu lub lista etykiet chemicznych („HCN: …”)
            if _QG_FIG_CAPTION_RE.match(cur_txt):
                continue
            if _QG_CHEM_LABEL_ITEM_RE.match(prev_txt) and len(prev_txt) <= 240:
                continue
            if _QG_CHEM_LABEL_ITEM_RE.match(cur_txt) and _QG_EMBEDDED_CHEM_LABEL_RE.search(prev_txt):
                continue
            # v1.7.9b: wpis spisu treści / odsyłacz / wzór kończący się liczbą lub równaniem (= 0, ≠ 0) to nie urwane zdanie
            if re.search(r"(?:\d{1,4}|\([a-f]\)|(?:=|≠|≤|≥|<|>|±)\s*[-+]?\d[\d.,]*|\bTabela\s+\d+(?:\.\d+)*[^.!?]{0,65})\s*$", prev_txt):
                continue
            # v1.7.9za: zdanie przechodzi we wzór („…a zatem” + wzór, „…$$”, „…małości.*”) — to nie urwanie
            if _qg_continues_into_formula(prev_tag, cur_tag, prev_txt):
                continue
            if detect_dominant_script(prev_txt) == "thai":
                continue
            if not _CONT_END_EXT_RE.search(prev_txt):
                if re.match(r'^[A-ZĄĆĘŁŃÓŚŹŻ„"«—–\-]', cur_txt):
                    mid_trunc += 1
    return orph_lower, mid_trunc


def _qg_extract_chapter_num(title: str) -> str:
    m = re.match(r"^\s*(\d{1,3})(?:[\.\)\-–—:]|\s+|$)", (title or "").strip())
    return m.group(1) if m else ""


_QG_TECH_BOOKMARK_RE = re.compile(
    r"^\s*(?:front\s*matter|back\s*matter|main\s*matter|boilerplate|title\s*page|licen[cs]e|copyright|"
    r"pg\s*boilerplate|project\s+gutenberg.*|materiały\s+wstępne|materiały\s+końcowe|treść\s+główna|szablon|"
    r"strona\s+tytułowa|licencja|前置内容|样板内容|正文|版权(?:页)?|许可证?)\s*$", re.I)


_QG_MISSING_ORIG: dict[str, str] = {}  # „tytuł (str. N)” → tytuł w oryginale (dla Bramki Jakości)


def _qg_title_in_source(orig_title: str, src_plain: str) -> bool:
    """Czy tytuł rozdziału z oryginalnego spisu występuje w tekście oryginału paczki (dopasowanie po słowach)."""
    ws = [w for w in _strip_leading_chapter_num(_normalize_text(orig_title or "")).split() if len(w) >= 3]
    if not ws:
        return True
    src_n = " " + _normalize_text(src_plain or "") + " "
    if f" {' '.join(ws)} " in src_n:
        return True  # tytuł w całości (także rozcięty przez OCR na słowa)
    if len(ws) < 4:
        return False
    hit = sum(1 for w in ws if f" {w} " in src_n)
    return hit >= int(len(ws) * 0.75 + 0.5)


def _qg_check_toc_missing(
    chunk_soups: dict[int, BeautifulSoup],
    chunk_page_ranges: dict[int, tuple[int, int]],
    toc_translated: list[list],
    skipped_toc_pages: set[int] | None = None,
    running_headers: set[str] | None = None,
) -> dict[int, list[str]]:
    """Sprawdza z dokładnością do rzeczywistych zakresów stron, czy rozdziały z TOC występują w odpowiadających paczkach."""
    missing_by_chunk: dict[int, list[str]] = {}
    if not toc_translated or not chunk_soups:
        return missing_by_chunk
    skip_p = skipped_toc_pages or set()
    rh_set = running_headers or set()
    sorted_chunks = sorted(chunk_soups.keys())

    chunk_headings: dict[int, list[str]] = {}
    chunk_paras: dict[int, list[str]] = {}
    chunk_chap_nums: dict[int, set[str]] = {}
    for c_idx, sp in chunk_soups.items():
        hs = []
        ps = []
        cnums: set[str] = set()
        for h in sp.find_all(["h1", "h2", "h3", "h4"]):
            raw_h = h.get_text(" ", strip=True)
            if raw_h:
                hs.append(_normalize_text(raw_h))
                cn = _qg_extract_chapter_num(raw_h)
                if cn:
                    cnums.add(cn)
        for p in sp.find_all("p"):
            raw_p = p.get_text(" ", strip=True)
            if raw_p:
                ps.append(_normalize_text(raw_p))
                if len(raw_p) <= 110 and not raw_p.endswith((".", "!", "?", ";", ",")):
                    cn = _qg_extract_chapter_num(raw_p)
                    if cn:
                        cnums.add(cn)
        chunk_headings[c_idx] = hs
        chunk_paras[c_idx] = ps
        chunk_chap_nums[c_idx] = cnums

    for item in toc_translated:
        if not isinstance(item, list) or len(item) < 3:
            continue
        tr_title = str(item[1] or "").strip()
        try:
            orig_page = int(item[2])
        except Exception:
            continue
        if orig_page in skip_p:
            continue
        orig_title = str(item[3] if len(item) > 3 else tr_title).strip()
        match_tr = str(item[4] if len(item) > 4 else tr_title).strip()
        if _QG_TECH_BOOKMARK_RE.match(orig_title) or _QG_TECH_BOOKMARK_RE.match(_strip_existing_toc_number(tr_title) or tr_title):
            continue  # v1.8.1: zakładki techniczne PDF (Gutenberg/LaTeX), nie rozdziały

        # Ignoruj fałszywe wpisy TOC pochodzące z żywej paginy (np. 'Francisco Cândido Xavier...')
        if rh_set:
            t_rh_o = _normalize_text(_strip_running_header_digits(orig_title))
            t_rh_t = _normalize_text(_strip_running_header_digits(tr_title))
            if any(
                (cand and (cand == rh or difflib.SequenceMatcher(None, cand, rh).ratio() >= 0.85))
                for cand in (t_rh_o, t_rh_t)
                for rh in rh_set
            ):
                continue

        norm_tr = _strip_leading_chapter_num(_normalize_text(match_tr))
        norm_orig = _strip_leading_chapter_num(_normalize_text(orig_title))
        if len(norm_tr) < 4:
            continue

        owner_chunk = -1
        for c_idx in sorted_chunks:
            ps_r, pe_r = chunk_page_ranges.get(c_idx, (0, 0))
            if ps_r > 0 and ps_r <= orig_page <= pe_r:
                owner_chunk = c_idx
                break
        if owner_chunk == -1 or owner_chunk not in chunk_soups:
            continue

        search_chunks = [c for c in sorted_chunks if abs(c - owner_chunk) <= 2]
        found = False
        for c_idx in search_chunks:
            if any(_heading_match_score(h, norm_tr, norm_orig) >= 0.60 for h in chunk_headings[c_idx]):
                found = True
                break
            def _qg_glued_start(p_n: str, ref: str) -> bool:
                if not ref or len(ref) < 4:
                    return False
                p_nn = _strip_leading_chapter_num(p_n)
                if p_n.startswith(ref + " ") or p_nn.startswith(ref + " ") or p_n == ref or p_nn == ref:
                    if len(ref.split()) == 1:
                        return len(p_n) <= 85 or p_nn != p_n
                    return True
                return False

            for p_norm in chunk_paras[c_idx]:
                if (
                    (len(p_norm) <= 110 and _heading_match_score(p_norm, norm_tr, norm_orig) >= 0.72)
                    or _qg_glued_start(p_norm, norm_tr)
                    or _qg_glued_start(p_norm, norm_orig)
                ):
                    found = True
                    break
            if found:
                break

        # Jeśli numer rozdziału zgadza się z nagłówkiem w docelowej paczce (±1), uznaj tłumaczenie za synonim
        if not found:
            chap_num = _qg_extract_chapter_num(orig_title) or _qg_extract_chapter_num(match_tr) or _qg_extract_chapter_num(tr_title)
            if chap_num:
                near_chunks = [c for c in sorted_chunks if abs(c - owner_chunk) <= 1]
                if any(chap_num in chunk_chap_nums[c] for c in near_chunks):
                    found = True

        if not found:
            for c_idx in sorted_chunks:
                if any(_heading_match_score(h, norm_tr, norm_orig) >= 0.74 for h in chunk_headings[c_idx]) or any(
                    (len(p) <= 110 and _heading_match_score(p, norm_tr, norm_orig) >= 0.76)
                    for p in chunk_paras[c_idx]
                ):
                    found = True
                    break
            if not found:
                _miss_lbl = f"{tr_title} (str. {orig_page})"
                _QG_MISSING_ORIG[_miss_lbl] = orig_title
                missing_by_chunk.setdefault(owner_chunk, []).append(_miss_lbl)

    return missing_by_chunk


def _qg_audit_single_chunk(
    html_path: str,
    src_plain: str,
    target_lang: str,
    missing_toc_titles: list[str] | None = None,
    proofread_only: bool = False,
) -> dict:
    """Audyt pojedynczej paczki HTML przed złożeniem książki. Zwraca słownik z flagami krytycznymi i ostrzeżeniami."""
    if not html_path or not os.path.exists(html_path):
        return {
            "crit": ["BRAK PLIKU HTML"],
            "warn": [],
            "ratio": 0.0,
            "html_len": 0,
            "src_len": len(src_plain or ""),
            "dup_cnt": 0,
            "max_dup_blk": 0,
        }
    if html_path.lower().endswith("_toc_skipped.html"):
        return {
            "crit": [],
            "warn": [],
            "ratio": None,
            "html_len": 0,
            "src_len": 0,
            "dup_cnt": 0,
            "max_dup_blk": 0,
        }

    try:
        with open(html_path, "r", encoding="utf-8", errors="replace") as f:
            raw_html = f.read()
    except Exception as e:
        return {
            "crit": [f"BŁĄD ODCZYTU HTML: {e}"],
            "warn": [],
            "ratio": None,
            "html_len": 0,
            "src_len": len(src_plain or ""),
            "dup_cnt": 0,
            "max_dup_blk": 0,
        }

    soup_full = BeautifulSoup(raw_html, "html.parser")
    for _bad in soup_full.find_all(["head", "style", "script", "noscript", "title", "meta", "link"]):
        _bad.decompose()
    soup = BeautifulSoup(soup_full.body.decode_contents(), "html.parser") if soup_full.body else soup_full
    html_plain = soup.get_text(" ", strip=True)
    # v1.7.9zi: zapamiętaj surowy stan przed rozpakowaniem JSON — ucięty JSON (finish_reason=length) albo
    # gigantyczny nadmiar to śmieci, których składanie nie wyczyści (Calculus #53: 884%, „"output":” w książce).
    _raw_plain_len = len(html_plain)
    _json_leak = '"output":' in html_plain
    _j_parts = []
    if '"output":' in html_plain:
        _j_parts = []
        for _jm in re.finditer(r'"output"\s*:\s*"((?:[^"\\]|\\.)*)"', html_plain, flags=re.DOTALL):
            try:
                _j_parts.append(json.loads(f'"{_escape_latex_in_json_text(_jm.group(1))}"'))
            except Exception:
                _j_parts.append(_jm.group(1))
        if _j_parts:
            _non_j = re.sub(r"\[\s*\{.*?\}\s*\]", " ", html_plain, flags=re.DOTALL).strip()
            html_plain = re.sub(r"\s+", " ", (_non_j + " " + " ".join(_j_parts))).strip()
    h_len = len(html_plain)
    s_len = len((src_plain or "").strip())
    ratio = (h_len / s_len) if s_len >= 150 else None

    crit: list[str] = []
    warn: list[str] = []

    if _json_leak:
        if not _j_parts:
            crit.append('WYCIEK SUROWEGO JSON ("output": — ucięty, nie da się rozpakować)')
        else:
            warn.append('wyciek JSON ("output":) — rozpakowany przy składaniu')
    # v1.7.9zo: wzory zgubione przez Doclinga (znacznik widoczny w tekście, także przetłumaczony)
    _n_lost_f = len(re.findall(r"formula-not-decoded|wz[oó]r[\s-]+nie[\s-]*odkodowany|\[formula\]|\[wzór\]", html_plain, flags=re.I))
    if not _n_lost_f:
        _n_lost_f = len(_LOST_FORMULA_RE.findall(html_plain))  # v1.8.1: znacznik przetłumaczony („formuła-nie-dekodowana”)
    if _n_lost_f >= 3:
        crit.append(f"ZGUBIONE WZORY ({_n_lost_f} × formula-not-decoded)")
    _len_thr = get_length_thresholds(src_plain or "", target_lang, s_len)
    if s_len >= 150 and _raw_plain_len / s_len > _len_thr["crit_max"]:
        crit.append(f"NADMIAR TEKSTU / ŚMIECI ({_raw_plain_len / s_len:.0%} oryginału)")

    if ratio is not None:
        crit_thr = _len_thr["crit_min"]
        warn_thr = _len_thr["warn_min"]
        if ratio < crit_thr:
            crit.append(f"UCIĘTY TEKST ({ratio:.0%} oryginału)")
        elif ratio < warn_thr:
            warn.append(f"krótka paczka ({ratio:.0%})")
        elif ratio > _len_thr["warn_max"]:
            warn.append(f"nadmiar tekstu ({ratio:.0%})")
    elif h_len < (50 if get_script_profile(target_lang)["is_cjk"] else 150) and s_len >= 250:
        crit.append("PUSTA/UCIĘTA PACZKA")

    src_stripped = (src_plain or "").strip()
    src_ended_sentence = bool(_SENT_END_EXT_RE.search(src_stripped))
    # v1.7.9b: wielokropek obecny w końcówce ORYGINAŁU (także „...”” z cudzysłowem, „. . .”, z numerem strony
    # na końcu) to nie urwanie — wcześniej fałszywy alarm uruchamiał bezużyteczną auto-naprawę (~1,5 min).
    src_tail = re.sub(r'[\s\d"”»’)\]\-–—」』》】）]+$', "", src_stripped[-400:])
    src_tail_has_ellipsis = bool(re.search(r"(?:\.\s?\.\s?\.|…)", src_stripped[-250:])) or src_tail.endswith(("...", "…"))
    if (
        html_plain.endswith(("...", "…"))
        and src_stripped
        and not src_stripped.endswith(("...", "…"))
        and not src_tail_has_ellipsis
        and (src_ended_sentence or (ratio is not None and ratio < _len_thr["low_vol"]))
    ):
        crit.append("URWANY KONIEC (...)")

    is_loop, loop_reason = has_repetition_loop(html_path, source_text=src_plain or "")
    if is_loop:
        crit.append(f"ZAPĘTLENIE ({loop_reason})")

    # W trybie PROOFREAD_ONLY źródło jest już w języku docelowym — nie porównuj zbieżności ze źródłem
    lang_src = "" if proofread_only else (src_plain or "")
    crit.extend(_qg_check_language_by_paragraphs(soup, html_plain, lang_src, target_lang))

    is_low_vol = (ratio is not None and ratio < _len_thr["low_vol"])
    # v1.8.1: tytuł, którego nie ma też w tekście ORYGINAŁU tej paczki (spis wskazuje inną stronę, np. wycięta próbka)
    # — ponowne tłumaczenie nic nie da, więc to tylko ostrzeżenie, bez kosztownej auto-naprawy
    if missing_toc_titles and src_plain and src_plain.strip():
        _not_in_src = [t for t in missing_toc_titles
                       if t in _QG_MISSING_ORIG and not _qg_title_in_source(_QG_MISSING_ORIG[t], src_plain)]
        if _not_in_src:
            warn.append("spis treści wskazuje rozdział, którego nie ma w oryginale tej paczki: " + ", ".join(_not_in_src[:6]))
            missing_toc_titles = [t for t in missing_toc_titles if t not in _not_in_src]
    if missing_toc_titles:
        if is_low_vol or len(missing_toc_titles) >= 2:
            crit.append("BRAK ROZDZIAŁU Z TOC: " + ", ".join(missing_toc_titles))
        else:
            warn.append("niezgodny tytuł z TOC (możliwy synonim): " + ", ".join(missing_toc_titles))

    dup_cnt, max_dup_blk, dup_hdrs = _qg_detect_duplicate_blocks(soup)
    if max_dup_blk >= 3 or dup_cnt >= 4:
        crit.append(f"DUBLE WIELOAKAPITOWE ({dup_cnt} akap., blok {max_dup_blk})")
    elif dup_cnt > 0:
        warn.append(f"zdublowane akapity: {dup_cnt}")
    if dup_hdrs > 0:
        warn.append(f"zdublowany nagłówek: {dup_hdrs}")

    orph_lower, mid_trunc = _qg_check_sentence_continuity(soup)
    total_cont = orph_lower + mid_trunc
    if (total_cont >= 2 and is_low_vol) or total_cont >= 5:
        crit.append(f"URWANY TEKST / BRAK CIĄGŁOŚCI (mała lit.: {orph_lower}, urwane: {mid_trunc})")
    elif total_cont >= 1:
        warn.append(f"drobne przerwania akapitów / OCR (mała lit.: {orph_lower}, urwane: {mid_trunc})")

    if _QG_ARTIFACT_HTML_RE.findall(raw_html):
        warn.append("wyciek tagów HTML")
    # Detect proofreading sub-blocks that fell back to raw draft after all engines were rejected
    _m_rej = re.search(r"<!--\s*ACX_PROOFREAD_REJECTED_BLOCKS:(\d+)\s*-->", raw_html)
    if _m_rej:
        _n_rej = int(_m_rej.group(1))
        if _n_rej >= 2:
            crit.append(f"ODRZUCONE POD-BLOKI KOREKTY AI ({_n_rej} szt. — surowy szkic)")
        elif _n_rej == 1:
            warn.append("odrzucony pod-blok korekty AI (1 szt. — surowy szkic)")
    # Detect unmatched display-math delimiters ($$) left in chunk HTML
    _odd_dd = sum(1 for _p in soup.find_all("p") if _p.get_text().count("$$") % 2 == 1)
    if _odd_dd > 0:
        warn.append(f"niedomknięte wzory blokowe $$: {_odd_dd}")
    if target_lang == "pl" and _QG_UNTRANSLATED_LABELS_RE.findall(html_plain):
        warn.append("nieprzetłumaczone etykiety")
    for p in soup.find_all("p"):
        ptxt = p.get_text(" ", strip=True)
        if len(ptxt) >= 40:
            hits = [m.group(0) for m in _QG_GLUED_CAMEL_RE.finditer(ptxt) if m.group(0).lower() not in _QG_CAMEL_WHITELIST]
            if len(hits) >= 2:
                warn.append("zbita poezja")
                break

    return {
        "crit": crit,
        "warn": warn,
        "ratio": ratio,
        "html_len": h_len,
        "src_len": s_len,
        "dup_cnt": dup_cnt,
        "max_dup_blk": max_dup_blk,
    }


def _qg_severity_score(audit_res: dict) -> int:
    """Ważona punktacja krytyczności paczki dla Auto-Naprawy (im niższa, tym lepiej)."""
    score = 0
    ratio = audit_res.get("ratio")
    for c in audit_res.get("crit", []):
        if "UCIĘTY TEKST" in c or "PUSTA/UCIĘTA" in c:
            r_val = ratio
            if r_val is None:
                m_pct = re.search(r"\((\d+)%", c)
                r_val = (int(m_pct.group(1)) / 100.0) if m_pct else 0.0
            if r_val < 0.20:
                score += 20
            elif r_val < 0.60:
                score += 12
            else:
                score += 8
        elif "ZAPĘTLENIE" in c or "NADMIAR TEKSTU" in c or "WYCIEK SUROWEGO JSON" in c:
            score += 15
        elif "NIEPRZETŁUMACZONY ORYGINAŁ" in c:
            score += 10
        elif "DUBLE WIELOAKAPITOWE" in c or "ZGUBIONE WZORY" in c or "WYCIEK MYŚLENIA" in c:
            score += 8
        elif "BRAK ROZDZIAŁU Z TOC" in c:
            score += 4
        elif (
            "WYCIEK " in c
            or "NIEPRZETŁUMACZONY FRAGMENT" in c
            or "BRAK POLSKICH ZNAKÓW" in c
            or "BRAK ZNAKÓW SKRYPTU" in c
        ):
            score += 3
        elif "URWANY TEKST" in c or "URWANY KONIEC" in c:
            score += 2
        else:
            score += 5
    return score


def _should_skip_same_local_proofread(draft_eng_sig: tuple[str, str] | None, pr_chain: list[dict]) -> bool:
    """True, gdy Draft zrobił lokalny LLM, a jedynym aktywnym silnikiem korekty jest dokładnie ten sam model lokalny."""
    if not draft_eng_sig or not draft_eng_sig[0] or not draft_eng_sig[0].startswith("http://"):
        return False
    active_pr = [
        e for e in (pr_chain or [])
        if not _is_google_translate_engine(e)
        and _has_valid_api_key(e.get("api_url", ""), e.get("api_key", ""), e.get("model_id", ""))
    ]
    if not active_pr:
        return False
    return all(_eng_sig(e.get("api_url", ""), e.get("model_id", "")) == draft_eng_sig for e in active_pr)


def _qg_try_instant_dedupe_file(html_path: str) -> int:
    """Poziom 1 (0 tokenów AI): usuwa zdublowane bloki w pojedynczej paczce HTML i zapisuje plik."""
    if not html_path or not os.path.exists(html_path):
        return 0
    try:
        with open(html_path, "r", encoding="utf-8", errors="replace") as f:
            raw_html = f.read()
        soup = BeautifulSoup(raw_html, "html.parser")
        body_html = soup.body.decode_contents() if soup.body else raw_html
        deduped_list, removed = deduplicate_adjacent_paragraphs([body_html])
        # v1.8.1: seria akapitów przetłumaczona drugi raz innymi słowami
        try:
            _para_html, _para_n = remove_paraphrased_repeats_html(deduped_list[0])
            if _para_n:
                deduped_list = [_para_html]
                removed += _para_n
        except Exception:
            logger.debug("Failed to remove paraphrased repeats", exc_info=True)
        if removed > 0:
            out_full = f"<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body>\n{deduped_list[0]}\n</body></html>"
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(out_full)
        return removed
    except Exception:
        return 0
