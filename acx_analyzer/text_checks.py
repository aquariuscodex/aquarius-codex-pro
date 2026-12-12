"""Language, duplicate, continuity, OCR-noise and glossary checks for Backup Analyzer."""
from __future__ import annotations

from collections import Counter
import difflib
import logging
import re
from bs4 import BeautifulSoup, Tag
from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)

from acx_core.shared.latex import (
    _BR,
    _FORMULA_START_RE,
    _LTX_BARE_RE,
    _LTX_BARE_SYM_RE,
    _LTX_DROP,
    _LTX_FUNCS,
    _LTX_SKIP_TAGS_RE,
    _LTX_SPAN_RE,
    _LTX_SYMBOLS,
    _SUB,
    _SUP,
    _is_formula_para,
    _ltx_script,
    _ltx_wrap,
    _reader_text,
    latex_to_readable_html,
    latex_to_unicode,
)
from acx_core.shared.html_utils import (
    _ZW_CHARS_RE,
    _vis_text,
    extract_visible_body_soup,
    extract_visible_body_text,
    normalize_text,
    strip_leading_num,
)
from acx_core.shared.lang_detect import (
    _CONT_END_EXT_RE,
    _LANG_TO_SCRIPT_CODE,
    _LETTER_ANY_RE,
    _SCRIPT_CHAR_RES,
    _SENT_END_EXT_RE,
    detect_dominant_script,
    detect_target_lang_from_folder,
    detect_text_script_share,
    get_length_thresholds,
    get_script_profile,
)
from acx_core.shared.glossary import (
    _parse_json_glossary_file as _parse_glossary_json_file,
    load_book_glossary_entries,
)
from acx_core.shared.sqlite_store import audit_sqlite_versions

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

# v1.7.10: zjedzone ukosniki LaTeX (\t->tab, \f->ff, \r->cr, \b->bs) w re.sub/JSON:
# np. \text -> ext{ / extH2O, \times -> imes, \frac -> rac{, \rightarrow -> ightarrow, \bullet -> ullet
CORRUPTED_LATEX_ESC_RE = re.compile(
    r"(?:(?<![A-Za-z])ext\s*\{[^}]{1,25}\}|(?<![A-Za-z])ext[A-Z][a-z]?(?:[₀-₉0-9]|\b)|"
    r"\b\d+(?:[.,]\d+)?\s+imes\s+10|\bimes\s+10[⁻⁰¹²³⁴⁵⁶⁷⁸⁹^-]|"
    r"(?<![A-Za-z])rac\s*\{[^}]{1,25}\}|\bightarrow\b|\bulle?t\b)"
)

LOST_FORMULA_RE = re.compile(
    r"formula[\s-]+not[\s-]+de[ck]oded|(?:wz[oó]r|formu[łl]a)[\s-]+nie[\s-]*(?:z?de|od)kodowan[yae]|\[formula\]|\[wz[oó]r\]",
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


_AZ_SENT_END_RE = re.compile("[.!?…。！？]+[”\"»’)\\]​‌‍⁠﻿]*(?=\\s|$)")
_AZ_ZW_RE = re.compile("[​‌‍⁠﻿]")


def _az_sentences(txt: str) -> list[str]:
    out, start = [], 0
    for m in _AZ_SENT_END_RE.finditer(txt):
        if txt[start:m.end()].strip():
            out.append(txt[start:m.end()])
        start = m.end()
    if txt[start:].strip():
        out.append(txt[start:])
    return out


def _az_sent_similar(a: str, b: str) -> bool:
    ra = _AZ_ZW_RE.sub("", a or "").strip()
    rb = _AZ_ZW_RE.sub("", b or "").strip()
    # v2.0: różne etykiety/wzory chemiczne przed dwukropkiem („HCN: ...” vs „H₃CCH₃: ...” / „HCCH: ...”) to różne przypadki, nie dubel
    ma = re.match(r"^([^:\n]{1,32}):\s+", ra)
    mb = re.match(r"^([^:\n]{1,32}):\s+", rb)
    if ma and mb:
        la = re.sub(r"\s+", " ", ma.group(1)).strip().lower()
        lb = re.sub(r"\s+", " ", mb.group(1)).strip().lower()
        if la != lb:
            return False

    na = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", ra.lower())).strip()
    nb = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", rb.lower())).strip()
    if len(na) < 30 or len(nb) < 30 or not (0.6 <= len(na) / len(nb) <= 1.65):
        return False
    # kolejne wiersze obliczeń / ćwiczeń (inne liczby, w tym indeksy górne/dolne ₀-₉⁰-⁹) i wiersze wzorów to nie duble
    if sorted(re.findall(r"[\d₀-₉⁰-⁹]+", ra)) != sorted(re.findall(r"[\d₀-₉⁰-⁹]+", rb)):
        return False
    for t in (na, nb):
        if len(re.findall(r"[^\W\d_]{3,}", t)) < 5:
            return False
        compact = t.replace(" ", "")
        if not compact or sum(ch.isalpha() for ch in compact) / len(compact) < 0.6:
            return False
    return difflib.SequenceMatcher(None, na, nb, autojunk=False).ratio() >= 0.72


def _az_boundary_dup_sentences(paragraphs) -> tuple[int, list[str]]:
    """v1.8.1: ostatnie zdanie akapitu powtórzone (także innymi słowami) na początku następnego akapitu."""
    n, ex = 0, []
    for a in paragraphs:
        b = a.find_next_sibling()
        while b is not None and b.name in ("div", "hr", "br") and not b.find("img") \
                and not b.get_text().replace("\xa0", "").strip():
            b = b.find_next_sibling()
        if b is None or b.name != "p":
            continue
        sa, sb = _az_sentences(a.get_text()), _az_sentences(b.get_text())
        if sa and sb and _az_sent_similar(sa[-1], sb[0]):
            n += 1
            if len(ex) < 4:
                ex.append(f"{_AZ_ZW_RE.sub('', sa[-1]).strip()[:110]} ⇄ {_AZ_ZW_RE.sub('', sb[0]).strip()[:110]}")
    return n, ex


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


# Shared HTML/LaTeX helpers (extract_visible_body_soup, latex_to_unicode,
# latex_to_readable_html, _reader_text, _is_formula_para, extract_visible_body_text,
# normalize_text, strip_leading_num) imported from acx_core.shared above.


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


# Shared script/language detection helpers imported from acx_core.shared.lang_detect above.


# ============================================================
# KONTROLA JĘZYKA, DUBLI, CIĄGŁOŚCI I ARTEFAKTÓW (Z WYCINKAMI)
# ============================================================
def _check_single_text_block_lang(text: str, pdf_src_words: set[str], target_lang: str = "pl") -> str:
    plain = re.sub(r"\s+", " ", (text or "")).strip()
    if len(plain) < 75:
        return ""

    tgt_prof = get_script_profile(target_lang)
    if tgt_prof["is_non_latin"]:
        tgt_share = detect_text_script_share(plain, target_lang)
        if tgt_share >= 0.35:
            return ""
        if len(plain) >= 140 and tgt_share < 0.08:
            latin_w = [w for w in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", plain.lower()) if not re.fullmatch(r"[ivxlcdm]+", w)]
            if len(latin_w) >= 10 and (not pdf_src_words or len(pdf_src_words & set(latin_w)) / max(1, len(set(latin_w))) >= 0.45):
                return "ORIG"
        return ""

    # v1.7.10: bloki bedace tabelami danych naukowych / rownaniami chemicznymi (geste cyfry, symbole SI, wzory)
    # nie powinny dawac falszywego alarmu BRAK POLSKICH ZNAKOW ani NIEPRZETLUMACZONY ORYGINAL.
    _sci_sym = len(re.findall(r"[0-9°±×·→−⁻⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉=<>^$\\]", plain))
    if len(plain) >= 80 and (_sci_sym / len(plain)) >= 0.24:
        return ""

    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", plain.lower())
    # v1.7.9z: liczby rzymskie (CXXXIX, CXL…) to nie słowa — lista numerów rozdziałów nie jest „bez polskich znaków”
    _SCI_UNITS = {"mol", "atm", "bar", "kpa", "mpa", "ml", "kg", "mg", "cm", "mm", "nm", "pm", "kj", "cal", "kcal", "ph", "poh", "aq", "amu", "ext", "imes", "rac", "ln", "log", "sin", "cos"}
    words = [w for w in words if not re.fullmatch(r"[ivxlcdm]+", w) and len(w) > 1 and w not in _SCI_UNITS]
    if len(words) < 12:
        return ""

    if target_lang == "pl":
        # v1.7.10: polskie opisy bibliograficzne z cytowanym obcojęzycznym tytułem w cudzysłowie („Libro de ... 1668”)
        _unq = re.sub(r'["„«][^"”»]{12,300}["”»]', " ", plain)
        if _unq != plain and (
            re.search(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", _unq)
            or any(w in LANG_STOPWORDS["pl"] for w in re.findall(r"[a-ząćęłńóśźż]+", _unq.lower()))
        ):
            _w_eval = [
                w for w in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", _unq.lower())
                if not re.fullmatch(r"[ivxlcdm]+", w) and len(w) > 1 and w not in _SCI_UNITS
            ]
        else:
            _w_eval = words
        pl_hits = sum(1 for w in _w_eval if w in LANG_STOPWORDS["pl"])
        en_hits = sum(1 for w in _w_eval if w in LANG_STOPWORDS["en"])
        pt_hits = sum(1 for w in _w_eval if w in LANG_STOPWORDS["pt"])
        pt_unique = sum(1 for w in _w_eval if w in PT_UNIQUE_MARKERS or w.endswith(("ção", "ções", "ões")))
        pl_diac = len(re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", plain))

        if en_hits >= 4 and en_hits > pl_hits * 1.4:
            return "EN"
        if (pt_hits >= 4 and pt_hits > pl_hits * 1.4) or (pt_unique >= 2 and pl_hits <= 1 and pl_diac == 0):
            return "PT"
        if len(plain) >= 280 and pl_diac == 0 and pl_hits < 3:
            return "NO_PL"

    if pdf_src_words and len(plain) >= 110:
        # v1.7.9: liczby rzymskie ('xcii', 'cxiv') to nie słowa — lista numerów rozdziałów nie jest „nieprzetłumaczona”
        out_words = {w for w in words if len(w) >= 4 and not re.fullmatch(r"[ivxlcdm]+", w)}
        if len(out_words) >= 10:
            overlap = len(pdf_src_words & out_words) / len(out_words)
            # v1.7.9: akapit z nazwami własnymi / tytułami / bibliografią ma obok nich PRZETŁUMACZONE słowa
            # (np. „Streszczenie wykładu … przed Ethical Society na Brooklynie”) — prawdziwy nieprzetłumaczony
            # akapit prawie nie ma słów spoza oryginału.
            new_set = out_words - pdf_src_words
            new_words = len(new_set)
            if new_words > max(3, int(len(out_words) * 0.2)):
                return ""
            # v1.7.9: brak przewagi angielskich słów funkcyjnych + nowe słowa z polskimi znakami lub transliteracja
            # sanskrytu (â, î, ū, Śri…) → to przetłumaczony akapit z nazwami własnymi, nie oryginał
            en_hits2 = sum(1 for w in words if w in LANG_STOPWORDS["en"])
            pl_hits2 = sum(1 for w in words if w in LANG_STOPWORDS["pl"])
            en_dominant = en_hits2 >= 4 and en_hits2 > pl_hits2 * 1.4
            if not en_dominant and (
                any(re.search(r"[ąćęłńóśźż]", w) for w in new_set)
                or re.search(r"[âîûāīūṛṣṇṭḍ]|\bŚri\b|\bSri\b", plain)
            ):
                return ""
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

    tgt_prof = get_script_profile(target_lang)
    if tgt_prof["is_non_latin"]:
        tgt_share = detect_text_script_share(html_plain, target_lang)
        src_dom = detect_dominant_script(pdf_plain) if pdf_plain else ""
        if tgt_share >= 0.35:
            return issues
        if len(html_plain) >= 120 and tgt_share < 0.08 and src_dom != tgt_prof["script"]:
            issues.append(f"BRAK ZNAKÓW SKRYPTU DOCELOWEGO ({tgt_prof['script']}: {tgt_share:.0%})")
            return issues
        if pdf_plain and len(pdf_plain) >= 90 and tgt_share < 0.20:
            words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", html_plain.lower())
            src_words = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", pdf_plain.lower()))
            out_words = set(w for w in words if len(w) >= 4)
            if len(out_words) >= 15 and src_words:
                overlap = len(src_words & out_words) / max(1, len(out_words))
                if overlap >= 0.42:
                    issues.append(f"NIEPRZETŁUMACZONY ORYGINAŁ ({overlap:.0%} zbieżności z PDF)")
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
    re.compile(r"\b(?:op\.?\s?cit|Ibid|ibidem|Tamże|tamże|loc\.?\s?cit|vol\.|tom\.|s\.\s?\d|pp?\.\s?\d|k\.\s?\d|fol\.?\s?\d|rkps\.?\s?\d)", re.IGNORECASE),
    re.compile(r"^\s*(?:\[\d{1,4}\]|\d{1,4}[.)]\s)"),
    re.compile(r"(?:^|[\s,;(])(?:[A-Z]\.\s?){1,3}[A-Z][a-zà-ÿ'’-]+,"),
    re.compile(r"https?://|www\.", re.IGNORECASE),
    # v1.7.9: 'red.', 'wyd.', 'ed.', 'Co.,', zakresy lat '1893-1902', '1983-87'
    re.compile(r"(?:^|[\s,(])(?:red|wyd|ed|eds|tłum|trans|oprac)\.(?=[\s,;)]|$)", re.IGNORECASE),
    re.compile(r"\bCo\.(?=[\s,;)]|$)"),
    re.compile(r"\b1[5-9]\d{2}\s*[-–]\s*(?:1[5-9]|20)?\d{2}\b"),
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
    heading_pos: list[int] = []  # v1.7.9: pozycja (w znakach tekstu) — dubel to nagłówek TUŻ obok, nie powtarzający się nagłówek listów
    text_pos = 0

    for tag in soup.find_all(["h1", "h2", "h3", "h4", "p"]):
        raw = tag.get_text(" ", strip=True)
        norm = normalize_text(raw)
        text_pos += len(raw) + 1
        if not norm:
            continue
        has_chap_num = bool(re.match(r"^\d{1,3}[\.\s\-–—]+[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]", raw))
        is_hdr = tag.name in ("h1", "h2", "h3", "h4") or (len(raw) <= 85 and has_chap_num)
        if is_hdr:
            h_clean = strip_leading_num(norm)
            if len(h_clean) >= 4 and (has_chap_num or len(h_clean.split()) >= 2):
                heading_norms.append((h_clean, raw))
                heading_pos.append(text_pos - len(raw) - 1)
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

    def _numbers_differ(a_raw: str, b_raw: str) -> bool:
        """v1.7.9: '20 grudnia 1896' vs '13 grudnia 1896', 'Część II' vs 'Część III' — inne daty/numery = inne nagłówki."""
        na = re.findall(r"\d+", a_raw)
        nb = re.findall(r"\d+", b_raw)
        if (na or nb) and na != nb:
            return True
        ra = re.findall(r"\b[IVXLCDM]{1,7}\b", a_raw)
        rb = re.findall(r"\b[IVXLCDM]{1,7}\b", b_raw)
        return bool((ra or rb) and ra != rb)

    dup_headings = 0
    for i in range(len(heading_norms)):
        for j in range(i + 1, min(len(heading_norms), i + 6)):
            if _series_variant(heading_norms[i][0], heading_norms[j][0]):
                continue
            if _numbers_differ(heading_norms[i][1], heading_norms[j][1]):
                continue
            # v1.7.9: ten sam nagłówek oddzielony treścią (listy: 'Do siostry Christine', '(NAGRANE PRZEZ…)') to nie dubel
            gap = heading_pos[j] - heading_pos[i] - len(heading_norms[i][1])
            if gap > 260:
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

    _LIST_PREFIX_RE = re.compile(r"^\s*(?:\(?\d{1,3}[\.\)]|\(?[a-zA-Z][\.\)]|[•\-–—▪◦*])\s+")
    _SI_VALUE_RE = re.compile(
        r"\b\d+(?:[.,]\d+)?\s*(?:kg|mg|μg|ug|g|km|cm|mm|μm|nm|m|ms|μs|ns|s|min|h|K|°C|°F|mol|mmol|mL|L|Pa|kPa|MPa|atm|Hz|kHz|MHz|GHz|V|mV|A|mA|W|kW|J|kJ|N|Ω|ohm|%)\b"
    )

    def _is_distinct_list_or_si_pair(raw_a: str, raw_b: str) -> bool:
        """v2.0: chroni punkty list oraz wiersze danych/tabel SI z różnymi numerami lub wartościami przed fałszywym alarmem dubla."""
        la = _LIST_PREFIX_RE.match(raw_a or "")
        lb = _LIST_PREFIX_RE.match(raw_b or "")
        if la and lb and la.group(0).strip() != lb.group(0).strip():
            # różne numery/litery punktów listy (np. '1. ...' vs '2. ...', 'a) ...' vs 'b) ...')
            return True
        si_a = _SI_VALUE_RE.findall(raw_a or "")
        si_b = _SI_VALUE_RE.findall(raw_b or "")
        if (si_a or si_b) and si_a != si_b:
            return True
        return False

    def _pair_similar(a: int, b: int, strict: bool = False) -> bool:
        ta, sa, _, raw_a = blocks[a]
        tb, sb, _, raw_b = blocks[b]
        if _is_distinct_list_or_si_pair(raw_a, raw_b):
            return False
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
    r"^(?:Si-?Fu|Sifu|Mistrz|Master|Arcymistrz|Grandmaster|Rysunek\s+\d+|Rys\.|Ryc\.|Figure\s+\d+|Fig\.|Tabela\s+\d+|Table\s+\d+|Diagram|Schemat|Meridian|Punkty|Trening|[1-9]\))",
    flags=re.IGNORECASE,
)
_EXPLICIT_FIG_CAPTION_RE = re.compile(
    r"^(?:RYSUNEK|Rys\.|Ryc\.|FIGURE|Fig\.|TABELA|Table|SCHEMAT|DIAGRAM)\s+\d+(?:\.\d+)*\b",
    flags=re.IGNORECASE,
)
_CHEM_LABEL_ITEM_RE = re.compile(
    r"^(?:[A-Z][A-Za-z0-9₀-₉⁰-⁹()+\-]{0,14}:\s+|\d+\.\s+(?:Krok|Step)\s+\d+)",
)
_EMBEDDED_CHEM_LABEL_RE = re.compile(r"\b[A-Z][A-Za-z0-9₀-₉⁰-⁹()+\-]{1,12}:\s+")


def _is_photo_caption_el(tag, txt: str) -> bool:
    """v1.7.5+: podpis pod ilustracją/tabelą — rozpoznaje też długie podpisy akademickie (RYSUNEK 21.26 …)."""
    if not txt:
        return False
    if _EXPLICIT_FIG_CAPTION_RE.match(txt):
        return True
    if len(txt) >= 120:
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


def _continues_into_formula(prev_tag, cur_tag, prev_txt: str) -> bool:
    """v1.7.9y+: zdanie przechodzi we wzór („…a zatem” + wzór blokowy, „…$$”, „… = 0.378 mol glycine”)."""
    t = (prev_txt or "").rstrip()
    if re.search(r"(?:\$|\*|\}|=|\\\]|\\\))$", t):
        return True
    # v2.0: akapit będący w surowym HTML blokiem matematycznym ($$…$$ / \[…\] / .math-block)
    raw_prev = (prev_tag.get_text(" ", strip=True) if hasattr(prev_tag, "get_text") else "") or ""
    if raw_prev.startswith(("$$", "\\[")) or raw_prev.endswith(("$$", "\\]")):
        return True
    if hasattr(prev_tag, "get") and "math-block" in (prev_tag.get("class") or []):
        return True
    # v1.7.9zn / v2.0: akapit kończy się wzorem w zapisie liniowym lub wynikiem równania z jednostką („… = 0.378 mol glycine”)
    if re.search(r"[=+−×·/^]\s*[\w²³⁰-⁹]{1,6}\s*$", t) and re.search(r"[=+−]", t[-40:]):
        return True
    if re.search(r"=\s*[-+−]?\d[\d.,\s]*[^\n.!?]{0,35}$", t[-70:]):
        return True
    try:
        last = None
        for d in prev_tag.descendants:
            if getattr(d, "name", None) or (isinstance(d, str) and d.strip()):
                last = d
        if last is not None and any((getattr(par, "name", "") or "") in ("svg", "math") for par in ([last] + list(getattr(last, "parents", []) or []))):
            return True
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


# _ZW_CHARS_RE and _vis_text imported from acx_core.shared.html_utils above.


def check_sentence_continuity(
    soup: BeautifulSoup,
    pairs_out: list | None = None,
    snippets_out: list[dict] | None = None,
) -> tuple[int, int]:
    elems = [t for t in soup.find_all(["h1", "h2", "h3", "h4", "p", "li"]) if _vis_text(t)]
    # v1.7.5: stopka strony („Copyright / Prawa autorskie … 2000”) przerywa zdanie w surowej paczce —
    # pomijamy ją i sprawdzamy ciągłość z następnym prawdziwym akapitem.
    elems = [
        t for t in elems
        if not (len(_vis_text(t)) <= 105 and COPYRIGHT_LINE_RE.search(_vis_text(t)))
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
        cur_txt = _vis_text(cur_tag)
        prev_txt = _vis_text(prev_tag)
        if len(cur_txt) < 25 and not _DATELINE_RE.match(cur_txt):
            continue
        # v1.7.6: przypis stojący między połówkami zdania, podpis z miejscem i datą, adres www / numer przypisu
        if _is_footnote_para(cur_txt) or _is_footnote_para(prev_txt):
            continue
        if _DATELINE_RE.match(cur_txt):
            continue
        if re.search(r"(?:https?://\S+|www\.\S+|\b[\w-]+\.(?:org|com|net|pl|br|pt)(?:\.[a-z]{2})?)\s*$", prev_txt):
            continue
        prev_txt = re.sub(r'([.!?…"”»:,])\s*\d{1,4}\s*$', r"\1", prev_txt)  # v1.7.9: numer strony PDF na końcu
        # v1.7.9: streszczenia rozdziałów pisane WIELKIMI LITERAMI w oryginale nie mają kropek
        _letters_prev = [ch for ch in prev_txt if ch.isalpha()]
        if _letters_prev and sum(1 for ch in _letters_prev if ch.isupper()) / len(_letters_prev) >= 0.7:
            continue
        # v1.7.5: krótkie podpisy pod zdjęciami nie są urwanymi zdaniami ani przerwaniami OCR
        if _is_photo_caption_el(cur_tag, cur_txt) or _is_photo_caption_el(prev_tag, prev_txt):
            continue

        starts_lower = (bool(re.match(r"^[a-ząćęłńóśźż]{2,}", cur_txt)) and not _is_formula_para(cur_txt)
                        and not _continues_into_formula(prev_tag, cur_tag, prev_txt))
        if starts_lower:
            prev_is_heading = prev_tag.name in ("h1", "h2", "h3", "h4")
            prev_ended_sentence = bool(_SENT_END_EXT_RE.search(prev_txt))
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

        # v1.7.9y: akapit kończący się wzorem / przed wzorem blokowym (książki naukowe) nie jest urwany
        if _continues_into_formula(prev_tag, cur_tag, prev_txt):
            continue
        # v2.0: wiersze przykładów z etykietami chemicznymi/listowymi („HCN: …”, „NH₃: …”) oraz podpunkty zadań („(a) (b)”)
        if _CHEM_LABEL_ITEM_RE.match(prev_txt) and len(prev_txt) <= 240:
            continue
        if _CHEM_LABEL_ITEM_RE.match(cur_txt) and _EMBEDDED_CHEM_LABEL_RE.search(prev_txt):
            continue
        _is_textbook_ending = bool(re.search(
            r"(?:Odpowiedź:|Rozwiązanie|Sprawdź swoją wiedzę|Klucz odpowiedzi|Zarys rozdziału|"
            r"\bTABELA\s+[A-Z0-9.]+|\bTabela\s+\d+(?:\.\d+)*[^.!?]{0,65}|\bRY[SC]\.\s*\d+|\bRYSUNEK\s+\d+|"
            r"\([a-f]\)\s*$|"
            r"(?:=|≠|≤|≥|<|>|±)\s*[-+]?\d[\d.,]*|"
            r"\d\s*(?:°C|°F|K|mL|L|g|kg|mg|mol|M|m|cm|mm|nm|pm|kJ/mol|J/mol|J/K|kJ|J|kPa|Pa|atm|bar|mm\s*Hg|m/s|g/cm³|g/mL|lat|dni|godz\.|min|s|amu|eV)\s*)$",
            prev_txt,
        ))
        if prev_tag.name == "p" and len(prev_txt) >= 95 and not _is_textbook_ending and detect_dominant_script(prev_txt) != "thai" and not re.match(r"^(?:Si-?Fu|Sifu|Mistrz|Master|Arcymistrz|Grandmaster|Rys\.|Ryc\.|Fig\.|Diagram|Meridian|Punkty|Trening|CELE NAUCZANIA|\d+\))", prev_txt, flags=re.IGNORECASE):
            ends_punct = bool(_CONT_END_EXT_RE.search(prev_txt))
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
# (_parse_glossary_json_file, load_book_glossary_entries, audit_sqlite_versions
#  imported from acx_core.shared.glossary / acx_core.shared.sqlite_store above.)
# ============================================================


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
    if len(w) == 4 and w[-1] in "aeiouyąęó":
        return w[:3]  # v1.7.9: 'Wedy' → 'wed' (Wedach, Wed)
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

        # v1.7.9: literówkę sprawdzamy TYLKO względem pojęć, które występują w oryginalnym tytule tej linii TOC
        # (eliminuje 'Karma ≈ Karta Wiary…', 'Niedokończony ≈ Nieskończony'; zostaje prawdziwe 'Suami ≈ Swami').
        line_vocab = {
            vw: (act, org) for vw, (act, org) in vocab.items()
            if orig_title and re.search(rf"(?<!\w){re.escape(org)}(?!\w)", orig_title, flags=re.IGNORECASE)
        }
        for tw_raw in _TOC_WORD_RE.findall(tr_title):
            tw = tw_raw.lower()
            if len(tw) < 5 or tw in vocab or not line_vocab:
                continue
            for vw, (active, orig) in line_vocab.items():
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


def _term_in_proper_name(text: str, m: re.Match) -> bool:
    """v1.7.9: termin wewnątrz nazwy własnej ('Christian Science', 'Madras Christian College'), w tytule w cudzysłowie
    ("Paper on Hinduism") albo w nawiasie redakcyjnym [...] zostaje w oryginale — to nie błąd glosariusza."""
    before = text[: m.start()]
    after = text[m.end():]
    # w cudzysłowie / nawiasie kwadratowym (otwarty przed, niezamknięty do miejsca terminu)
    for o, c in (("„", "”"), ("“", "”"), ('"', '"'), ("[", "]"), ("«", "»")):
        if o == c:
            if before.count(o) % 2 == 1:
                return True
        elif before.rfind(o) > before.rfind(c):
            return True
    prev_w = re.findall(r"[^\W\d_][\w'’\-]*", before[-40:])
    next_w = re.findall(r"[^\W\d_][\w'’\-]*", after[:40])
    cap = lambda w: bool(w) and w[0].isupper()
    prev_cap = bool(prev_w) and cap(prev_w[-1]) and not re.search(r"[.!?…]\s*$", before.rstrip()[:-len(prev_w[-1])] if before.rstrip().endswith(prev_w[-1]) else "")
    next_cap = bool(next_w) and cap(next_w[0]) and not re.match(r"^\s*[.!?…,;:]", after)
    return prev_cap or next_cap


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
            hits_o = [mo for mo in pat_o.finditer(t) if not _term_in_proper_name(t, mo)]
            if hits_o:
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


