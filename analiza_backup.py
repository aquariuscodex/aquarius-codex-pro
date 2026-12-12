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
    na = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", _AZ_ZW_RE.sub("", a).lower())).strip()
    nb = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", _AZ_ZW_RE.sub("", b).lower())).strip()
    if len(na) < 30 or len(nb) < 30 or not (0.6 <= len(na) / len(nb) <= 1.65):
        return False
    # kolejne wiersze obliczeń / ćwiczeń (inne liczby) i wiersze wzorów to nie duble
    if sorted(re.findall(r"\d+", na)) != sorted(re.findall(r"\d+", nb)):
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


# v1.7.9zn (kopia z tłumacza): LaTeX → tekst czytelnika — Analizator ocenia to, co zobaczy czytelnik (PDF/EPUB nie renderują LaTeX-a; czytelnik widział „$\frac{1}{60}$”)
_LTX_SYMBOLS = {
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "neq": "≠", "ne": "≠", "approx": "≈", "infty": "∞", "to": "→", "rightarrow": "→", "leftarrow": "←",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔", "iff": "⇔", "implies": "⇒", "int": "∫", "iint": "∬",
    "oint": "∮", "sum": "Σ", "prod": "Π", "partial": "∂", "nabla": "∇", "Delta": "Δ", "delta": "δ", "alpha": "α",
    "beta": "β", "gamma": "γ", "Gamma": "Γ", "theta": "θ", "Theta": "Θ", "pi": "π", "Pi": "Π", "epsilon": "ε",
    "varepsilon": "ε", "mu": "μ", "sigma": "σ", "Sigma": "Σ", "omega": "ω", "Omega": "Ω", "phi": "φ", "varphi": "φ",
    "Phi": "Φ", "lambda": "λ", "Lambda": "Λ", "rho": "ρ", "tau": "τ", "eta": "η", "zeta": "ζ", "xi": "ξ", "kappa": "κ",
    "nu": "ν", "chi": "χ", "psi": "ψ", "Psi": "Ψ", "ldots": "…", "dots": "…", "cdots": "⋯", "vdots": "⋮",
    "propto": "∝", "equiv": "≡", "sim": "∼", "simeq": "≃", "angle": "∠", "circ": "°", "degree": "°", "prime": "′",
    "in": "∈", "notin": "∉", "subset": "⊂", "cup": "∪", "cap": "∩", "forall": "∀", "exists": "∃", "neg": "¬",
    "parallel": "∥", "perp": "⊥", "therefore": "∴", "because": "∵", "cdotp": "·", "ast": "∗", "star": "⋆",
    "langle": "⟨", "rangle": "⟩", "lbrace": "{", "rbrace": "}", "{": "{", "}": "}", "%": "%", "$": "$", "&": "&",
    "_": "_", "#": "#", "quad": " ", "qquad": "  ", ",": " ", ";": " ", ":": " ", "!": "", " ": " ",
}
_LTX_FUNCS = ("sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "lim", "exp", "max", "min", "sinh", "cosh",
              "tanh", "arcsin", "arccos", "arctan", "det", "deg", "sup", "inf", "lg")
_LTX_DROP = ("left", "right", "displaystyle", "textstyle", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl",
             "Bigr", "limits", "nolimits", "mathrm", "mathbf", "mathit", "mathsf", "mathcal", "boldsymbol", "rm", "bf", "it")
_SUP = dict(zip("0123456789+-−=()nixyabcdeklmoprstuvw", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿⁱˣʸᵃᵇᶜᵈᵉᵏˡᵐᵒᵖʳˢᵗᵘᵛʷ"))
_SUB = dict(zip("0123456789+-−=()aeioxhklmnpstj", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑᵢₒₓₕₖₗₘₙₚₛₜⱼ"))
_BR = r"\{((?:[^{}]|\{[^{}]*\})*)\}"


def _ltx_wrap(s: str) -> str:
    s = s.strip()
    if len(s) <= 1 or re.fullmatch(r"[\w.,′!]+|\([^()]*\)|√\S+|[\w.]+[⁰¹²³⁴⁵⁶⁷⁸⁹ⁿˣʸ]+", s):
        return s
    return "(" + s + ")"


def _ltx_script(s: str, table: dict, mark: str) -> str:
    s = s.strip()
    if s and all(ch in table for ch in s):
        return "".join(table[ch] for ch in s)
    return mark + (s if len(s) == 1 else "(" + s + ")")


def latex_to_unicode(expr: str) -> str:
    s = expr
    s = re.sub(r"\\(?:text|textrm|textit|textbf|operatorname|mbox|mathrm|mathbf|mathit)\s*" + _BR, r"\1", s)
    for _ in range(6):
        prev = s
        s = re.sub(r"\\[dt]?frac\s*" + _BR + r"\s*" + _BR,
                   lambda m: _ltx_wrap(latex_to_unicode(m.group(1))) + "/" + _ltx_wrap(latex_to_unicode(m.group(2))), s)
        s = re.sub(r"\\sqrt\s*\[([^\]]+)\]\s*" + _BR,
                   lambda m: _ltx_script(m.group(1), _SUP, "") + "√" + _ltx_wrap(latex_to_unicode(m.group(2))), s)
        s = re.sub(r"\\sqrt\s*" + _BR, lambda m: "√" + _ltx_wrap(latex_to_unicode(m.group(1))), s)
        s = re.sub(r"\\sqrt\s*(\w)", r"√\1", s)
        if s == prev:
            break
    s = re.sub(r"\^\s*\{?\s*\\(?:circ|degree)\s*\}?", "°", s)
    s = re.sub(r"\^\s*" + _BR, lambda m: _ltx_script(latex_to_unicode(m.group(1)), _SUP, "^"), s)
    s = re.sub(r"_\s*" + _BR, lambda m: _ltx_script(latex_to_unicode(m.group(1)), _SUB, "_"), s)
    s = re.sub(r"\^\s*([\w+\-−])", lambda m: _ltx_script(m.group(1), _SUP, "^"), s)
    s = re.sub(r"_\s*([\w])", lambda m: _ltx_script(m.group(1), _SUB, "_"), s)

    def _cmd(m):
        name = m.group(1)
        if name in _LTX_SYMBOLS:
            return _LTX_SYMBOLS[name]
        if name in _LTX_FUNCS:
            return name + " "
        if name in _LTX_DROP:
            return ""
        return name
    s = re.sub(r"\\([A-Za-z]+|[{}%$&_#,;:! ])", _cmd, s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\b(" + "|".join(_LTX_FUNCS) + r") +([⁰¹²³⁴⁵⁶⁷⁸⁹⁻ⁿ]+)", r"\1\2", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\s+([,.;)])", r"\1", s)
    return s.strip()


_LTX_SPAN_RE = re.compile(r"(?<![\\$])(\${1,2})(?!\s*\d+(?:[.,]\d+)?\s*\$)([^$<>]{1,800}?)(?<!\\)\1(?!\d)", flags=re.DOTALL)
_LTX_BARE_RE = re.compile(r"\\(?:[dt]?frac|sqrt)\s*(?:\[[^\]]+\]\s*)?" + _BR + r"(?:\s*" + _BR + r")?")
_LTX_BARE_SYM_RE = re.compile(r"\\(" + "|".join(sorted(
    [k for k in list(_LTX_SYMBOLS) + list(_LTX_DROP) if re.fullmatch(r"[A-Za-z]{2,}", k)], key=len, reverse=True)) + r")(?![A-Za-z])")
_LTX_SKIP_TAGS_RE = re.compile(r"(?is)<(svg|math|script|style|code|pre)\b.*?</\1>")


def latex_to_readable_html(html_str: str) -> tuple[str, int]:
    """v1.7.9zm: zamienia surowy LaTeX w tekście („$\\frac{1}{60}$”, „x^{2}”, „\\sqrt{a+b}”) na czytelny zapis Unicode
    („1/60”, „x²”, „√(a+b)”). Wyrenderowane wzory (SVG/MathML), kod i skrypty zostają bez zmian."""
    if not html_str or ("\\" not in html_str and "$" not in html_str):
        return html_str, 0
    n = 0
    keep: list[str] = []

    def _stash(m):
        keep.append(m.group(0))
        return f"\x00K{len(keep) - 1}\x00"
    work = _LTX_SKIP_TAGS_RE.sub(_stash, html_str)
    parts = re.split(r"(<[^>]+>)", work)
    for i, seg in enumerate(parts):
        if not seg or seg.startswith("<") or ("\\" not in seg and "$" not in seg):
            continue

        def _span(m):
            nonlocal n
            body = m.group(2)
            if "\\" not in body and not re.search(r"[\^_{}]", body):
                if not re.search(r"[=+\-−×·/]|^\s*[A-Za-z]\s*$|^\s*[A-Za-z][\w]{0,3}\s*$|^\s*[A-Za-z]['′]*\([^()$]{0,20}\)\s*$", body):
                    # krótkie symbole („$2x$”, „$4t$”, „$u, v$”, „$0, 1, 2, 3$”) — ale nie kwoty („$5 a $10”: spacja przy $)
                    if not (body == body.strip() and len(body) <= 40 and re.fullmatch(r"[\w\s,.;'′()\[\]]+", body)
                            and all(len(w) <= 4 for w in re.findall(r"[^\W\d_]+", body))
                            and re.search(r"[A-Za-z]", body)):
                        return m.group(0)
            n += 1
            return latex_to_unicode(body)
        seg2 = _LTX_SPAN_RE.sub(_span, seg)

        def _bare(m):
            nonlocal n
            n += 1
            return latex_to_unicode(m.group(0))
        seg2 = _LTX_BARE_RE.sub(_bare, seg2)

        def _bare_sym(m):
            nonlocal n
            n += 1
            k = m.group(1)
            return _LTX_SYMBOLS.get(k, "")
        seg2 = _LTX_BARE_SYM_RE.sub(_bare_sym, seg2)
        seg2 = re.sub(r"(?<=[\w)\]])\^(\d{1,2}|[nxy])(?![\w{])", lambda m: "".join(_SUP[ch] for ch in m.group(1)), seg2)
        parts[i] = seg2
    out = "".join(parts)
    out = re.sub(r"\x00K(\d+)\x00", lambda m: keep[int(m.group(1))], out)
    return out, n


def _reader_text(txt: str) -> str:
    """Tekst tak, jak zobaczy go czytelnik po złożeniu (LaTeX zamieniony na zapis Unicode)."""
    if not txt or ("\\" not in txt and "$" not in txt):
        return txt
    try:
        return latex_to_readable_html(txt.replace("<", "‹").replace(">", "›"))[0]
    except Exception:
        return txt


_FORMULA_START_RE = re.compile(
    r"^(?:[^\s=]{1,18}\s*=|(?:log|ln|lg|sin|cos|tan|cot|lim|exp|max|min|d[a-zα-ω]?/d|d[²³]|∫|√|[a-zα-ω]\s*[(/=+\-−×·]))",
)


def _is_formula_para(txt: str) -> bool:
    t = (txt or "").strip()
    return bool(_FORMULA_START_RE.match(t)) or ("=" in t[:30] and len(re.findall(r"[^\W\d_]{4,}", t[:40])) <= 2)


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
# PROFIL SKRYPTU I JĘZYKA DOCELOWEGO (SYNCHRONIZACJA Z AQUARIUS_TRANSLATOR)
# ============================================================
_SCRIPT_CHAR_RES = {
    "cjk_zh": re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]"),
    "cjk_ja": re.compile(r"[\u3040-\u30ff\u31f0-\u31ff\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]"),
    "cjk_ko": re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f\u4e00-\u9fff]"),
    "cjk": re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]"),
    "cyrillic": re.compile(r"[\u0400-\u052f]"),
    "arabic": re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]"),
    "hebrew": re.compile(r"[\u0590-\u05ff]"),
    "greek": re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]"),
    "thai": re.compile(r"[\u0e00-\u0e7f]"),
    "devanagari": re.compile(r"[\u0900-\u097f]"),
    "latin": re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż\u0100-\u024f\u1e00-\u1eff]"),
}
_LETTER_ANY_RE = re.compile(r"[^\W\d_]")
_SENT_END_EXT_RE = re.compile(r'[.!?…"”»。！？．」』》】）״।॥؟۔ฯๆ]\s*$')
_CONT_END_EXT_RE = re.compile(r'[.!?…:;,"”»\)\]\-–—。！？．、：；」』》】）״।॥؟؛۔ฯๆ]\s*$')

_LANG_TO_SCRIPT_CODE = {
    "zh": ("zh", "cjk", "cjk_zh", False),
    "zh-cn": ("zh", "cjk", "cjk_zh", False),
    "zh-tw": ("zh", "cjk", "cjk_zh", False),
    "zh-hans": ("zh", "cjk", "cjk_zh", False),
    "zh-hant": ("zh", "cjk", "cjk_zh", False),
    "chinese": ("zh", "cjk", "cjk_zh", False),
    "ja": ("ja", "cjk", "cjk_ja", False),
    "jp": ("ja", "cjk", "cjk_ja", False),
    "japanese": ("ja", "cjk", "cjk_ja", False),
    "ko": ("ko", "cjk", "cjk_ko", False),
    "kr": ("ko", "cjk", "cjk_ko", False),
    "korean": ("ko", "cjk", "cjk_ko", False),
    "ru": ("ru", "cyrillic", "cyrillic", False),
    "russian": ("ru", "cyrillic", "cyrillic", False),
    "uk": ("uk", "cyrillic", "cyrillic", False),
    "ukrainian": ("uk", "cyrillic", "cyrillic", False),
    "bg": ("bg", "cyrillic", "cyrillic", False),
    "sr": ("sr", "cyrillic", "cyrillic", False),
    "mk": ("mk", "cyrillic", "cyrillic", False),
    "be": ("be", "cyrillic", "cyrillic", False),
    "kk": ("kk", "cyrillic", "cyrillic", False),
    "mn": ("mn", "cyrillic", "cyrillic", False),
    "ar": ("ar", "arabic", "arabic", True),
    "arabic": ("ar", "arabic", "arabic", True),
    "fa": ("fa", "arabic", "arabic", True),
    "ur": ("ur", "arabic", "arabic", True),
    "he": ("he", "hebrew", "hebrew", True),
    "iw": ("he", "hebrew", "hebrew", True),
    "hebrew": ("he", "hebrew", "hebrew", True),
    "el": ("el", "greek", "greek", False),
    "greek": ("el", "greek", "greek", False),
    "th": ("th", "thai", "thai", False),
    "thai": ("th", "thai", "thai", False),
    "hi": ("hi", "devanagari", "devanagari", False),
    "hindi": ("hi", "devanagari", "devanagari", False),
}


def get_script_profile(target_lang: str) -> dict:
    raw = (target_lang or "").strip().lower().replace("_", "-")
    hit = _LANG_TO_SCRIPT_CODE.get(raw)
    if hit is None:
        for key, val in _LANG_TO_SCRIPT_CODE.items():
            if len(key) >= 4 and key in raw:
                hit = val
                break
    if hit is None and "-" in raw:
        hit = _LANG_TO_SCRIPT_CODE.get(raw.split("-", 1)[0])
    if hit is None:
        code = "pl" if (raw == "pl" or "polish" in raw) else (raw.split("-", 1)[0] if raw else "latin")
        return {
            "code": code,
            "script": "latin",
            "char_re": _SCRIPT_CHAR_RES["latin"],
            "is_cjk": False,
            "is_non_latin": False,
            "is_rtl": False,
        }
    code, script, re_key, is_rtl = hit
    return {
        "code": code,
        "script": script,
        "char_re": _SCRIPT_CHAR_RES[re_key],
        "is_cjk": script == "cjk",
        "is_non_latin": script != "latin",
        "is_rtl": is_rtl,
    }


def detect_text_script_share(text: str, target_lang: str) -> float:
    if not text:
        return 0.0
    total_letters = len(_LETTER_ANY_RE.findall(text))
    if total_letters == 0:
        return 0.0
    prof = get_script_profile(target_lang)
    return len(prof["char_re"].findall(text)) / total_letters


def detect_dominant_script(text: str) -> str:
    if not text:
        return "latin"
    sample = text[:6000]
    total_letters = len(_LETTER_ANY_RE.findall(sample))
    if total_letters < 10:
        return "latin"
    for name in ("cjk", "cyrillic", "arabic", "hebrew", "greek", "thai", "devanagari"):
        if len(_SCRIPT_CHAR_RES[name].findall(sample)) / total_letters >= 0.30:
            return name
    return "latin"


def get_length_thresholds(src_text: str, target_lang: str, src_len: int) -> dict:
    src_script = detect_dominant_script(src_text)
    tgt_prof = get_script_profile(target_lang)
    if tgt_prof["is_cjk"] and src_script != "cjk":
        return {
            "crit_min": 0.14 if src_len < 600 else 0.16,
            "warn_min": 0.20 if src_len < 600 else 0.22,
            "low_vol": 0.24,
            "full_vol": 0.25,
            "warn_max": 1.40,
            "crit_max": 3.0,
        }
    if src_script == "cjk" and not tgt_prof["is_cjk"]:
        return {
            "crit_min": 0.55 if src_len < 600 else 0.72,
            "warn_min": 0.68 if src_len < 600 else 0.80,
            "low_vol": 0.88,
            "full_vol": 0.90,
            "warn_max": 5.50,
            "crit_max": 7.5,
        }
    if src_script == "cjk" and tgt_prof["is_cjk"]:
        return {
            "crit_min": 0.45 if src_len < 600 else 0.55,
            "warn_min": 0.58 if src_len < 600 else 0.65,
            "low_vol": 0.72,
            "full_vol": 0.75,
            "warn_max": 1.65,
            "crit_max": 3.2,
        }
    if tgt_prof["is_rtl"] and src_script != "cjk":
        return {
            "crit_min": 0.45 if src_len < 600 else 0.52,
            "warn_min": 0.56 if src_len < 600 else 0.62,
            "low_vol": 0.68,
            "full_vol": 0.72,
            "warn_max": 1.40,
            "crit_max": 3.0,
        }
    if tgt_prof["script"] == "thai" and src_script != "cjk":
        return {
            "crit_min": 0.45 if src_len < 600 else 0.52,
            "warn_min": 0.56 if src_len < 600 else 0.62,
            "low_vol": 0.68,
            "full_vol": 0.72,
            "warn_max": 1.50,
            "crit_max": 3.2,
        }
    return {
        "crit_min": 0.55 if src_len < 600 else 0.72,
        "warn_min": 0.68 if src_len < 600 else 0.80,
        "low_vol": 0.88,
        "full_vol": 0.90,
        "warn_max": 1.40,
        "crit_max": 3.0,
    }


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


def _continues_into_formula(prev_tag, cur_tag, prev_txt: str) -> bool:
    """v1.7.9y: zdanie przechodzi we wzór („…a zatem” + wzór blokowy, „…$$”, „…małości.*”)."""
    t = (prev_txt or "").rstrip()
    if re.search(r"(?:\$|\*|\}|=|\\\]|\\\))$", t):
        return True
    # v1.7.9zn: akapit kończy się wzorem w zapisie liniowym („… sin 2ax / 4a + C”, „… = 0”)
    if re.search(r"[=+−×·/^]\s*[\w²³⁰-⁹]{1,6}\s*$", t) and re.search(r"[=+−]", t[-40:]):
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


_ZW_CHARS_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


def _vis_text(tag) -> str:
    """Tekst widoczny dla czytelnika (bez znaków zerowej szerokości)."""
    return _reader_text(_ZW_CHARS_RE.sub("", tag.get_text(" ", strip=True)).strip())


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
        _is_textbook_ending = bool(re.search(
            r"(?:Odpowiedź:|Rozwiązanie|Sprawdź swoją wiedzę|Klucz odpowiedzi|Zarys rozdziału|"
            r"\bTABELA\s+[A-Z0-9.]+|\bTabela\s+\d+(?:\.\d+)*[^.!?]{0,65}|\bRY[SC]\.\s*\d+|\bRYSUNEK\s+\d+|"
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

    db_hashes = {rec.get("glossary_hash") for rec in latest.values() if rec.get("glossary_hash")}
    if cur_g_hash and cur_g_hash not in db_hashes and db_hashes:
        # v1.7.9b: tłumacz liczy skrót z glosariusza książki POŁĄCZONEGO ze wspólnym glosariuszem (glossary/),
        # a Analizator widzi tylko pliki z folderu książki — skróty się nie zgadzają mimo braku zmian
        # (świeża książka: „nieaktualnych=39/39”). Odniesieniem jest wtedy najnowsza wersja zapisana w bazie.
        newest = max(latest.values(), key=lambda rc: (rc.get("created_at") or "", rc.get("chunk_idx", 0)))
        cur_g_hash = newest.get("glossary_hash") or cur_g_hash
        out["current_glossary_hash"] = cur_g_hash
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
    expects_cover: bool | None = None,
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
    need_cover = cover_present if expects_cover is None else (cover_present and expects_cover)
    p1_txt = _txt(0)
    p1_imgs = _pdf_page_image_count(pages[0])
    aud["page1_images"] = p1_imgs
    aud["page1_reader_bar"] = bool(PDF_READER_BAR_RE.search(p1_txt))
    if aud["page1_reader_bar"] or (need_cover and p1_imgs == 0):
        aud["cover_issue"] = True
        why = []
        if aud["page1_reader_bar"]:
            why.append("tekst paska czytnika A-/A+")
        if need_cover and p1_imgs == 0:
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


# ---------------------------------------------------------------------------
# v1.7.9b: struktura oryginału z paczek PDF — kompletność spisu treści i resztki drukowanego spisu
# ---------------------------------------------------------------------------
_AZ_TOC_ENTRY_RE = re.compile(
    r"(?:[\.\s\-–—]{2,}|(?:\b|(?<=\W))(?:p[aá]gs?|pg|str|p|s|стр|с)\.\s*)(\d{1,4})\s*$", re.IGNORECASE
)
_AZ_CHAP_LINE_RE = re.compile(
    r"^(?:(?:cap[ií]tulo|chapter|rozdzia[łl]|kapitel|chapitre|capitolo|глава)\s*)?(\d{1,3})\.?$", re.IGNORECASE
)


_AZ_INLINE_CHAP_RE = re.compile(r"^\s*(\d{1,3})\s*[-–—]\s*(\S.{1,90})$")
_AZ_OWN_NUM_RE = re.compile(r"^\s*(\d{1,3})\s*(?:[-–—.:)]\s*|\s+)(?=[^\W\d_(])")


def _az_upper_ratio(t: str) -> float:
    letters = [c for c in t if c.isalpha()]
    return (sum(1 for c in letters if c.isupper()) / len(letters)) if letters else 0.0


def _az_heading_num(txt: str) -> int | None:
    t = re.sub(r"^\s*\d+(?:\.\d+)+\.\s+", "", (txt or "").strip())
    m = _AZ_OWN_NUM_RE.match(t) or re.match(r"^\s*(\d{1,3})\.?\s*$", t)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:cap[ií]tulo|chapter|rozdzia[łl]|kapitel|chapitre|глава)\s*(\d{1,3})\b", t, flags=re.IGNORECASE)
    return int(m.group(1)) if m else None


_AZ_RAW_LATEX_RE = re.compile(r"\$[^$\n]{0,160}\\[A-Za-z]{2,}[^$\n]{0,160}\$|\\(?:frac|sqrt|cdot|alpha|beta|theta|pi|sum|int|left|right)\b|(?<![\\$])\$\s?[-−]?\d+(?:[.,]\d+)*\s?\$(?![$\d])")


def _az_stacked_headings(soup) -> tuple[int, list[str]]:
    """v1.7.9v: ≥4 nagłówki rozdziałów jeden pod drugim bez treści (błędne strony spisu przy wstawianiu)."""
    heads = [h for h in soup.find_all(["h1", "h2", "h3", "h4"]) if not h.find_parent("nav")]
    ids = {id(h) for h in heads}
    n, ex, run = 0, [], []

    def _flush():
        nonlocal n
        if len(run) >= 4:
            n += len(run)
            ex.append(" / ".join(x.get_text(" ", strip=True)[:40] for x in run[:4]) + (" …" if len(run) > 4 else ""))

    def _front(h) -> bool:
        sec = h.find_parent("section")
        m = re.search(r"chunk-(\d+)", " ".join(sec.get("class") or []) + " " + (sec.get("id") or "")) if sec else None
        return bool(m and int(m.group(1)) <= 2)

    # v1.7.9zn: strona tytułowa / redakcyjna (wydawca, miasta) to nie „stos rozdziałów”
    heads = [h for h in heads if not _front(h)]
    ids = {id(h) for h in heads}
    for h in heads:
        gap = 0
        for el in h.next_elements:
            if getattr(el, "name", None) in ("h1", "h2", "h3", "h4") and id(el) in ids:
                break
            if isinstance(el, str) and not any(par is h for par in el.parents):
                gap += len(el.strip())
                if gap >= 40:
                    break
        run.append(h)
        if gap >= 40:
            _flush()
            run = []
    _flush()
    return n, ex


def _az_raw_latex(soup) -> tuple[int, list[str]]:
    """v1.7.9v: surowy LaTeX / „$2.11$” widoczny w tekście (poza wyrenderowanymi wzorami)."""
    n, ex = 0, []
    for t in soup.find_all(string=True):
        if any((par.name or "") in ("svg", "math", "script", "style", "code", "pre") for par in t.parents):
            continue
        for m in _AZ_RAW_LATEX_RE.finditer(str(t)):
            n += 1
            if len(ex) < 8:
                ex.append(m.group(0)[:60])
    return n, ex


def _az_pages_clustered(pages: list[int], total_pages: int) -> bool:
    pg = sorted(pages)
    if len(pg) < 8 or total_pages < 60:
        return False
    win = max(6, int(total_pages * 0.05))
    best, j = 0, 0
    for i in range(len(pg)):
        while pg[i] - pg[j] > win:
            j += 1
        best = max(best, i - j + 1)
    return best >= 0.75 * len(pg)


def scan_source_structure(book_dir: str) -> dict:
    """Wpisy drukowanego spisu treści i początki rozdziałów w paczkach PDF (oryginał).
    Rozdział: numer w osobnej linii z krótkim tytułem pod spodem albo „N-TYTUŁ” wielkimi literami."""
    out = {"toc_entries": 0, "toc_pages": 0, "chapters": 0, "chapter_nums": []}
    try:
        _, chunk_pdfs, _, _ = _scan_dir_files(book_dir)
    except Exception:
        return out
    cands: list[tuple[int, str, str]] = []  # (n, kind, title_norm)
    prev_toc = False
    for idx in sorted(chunk_pdfs):
        try:
            reader = PdfReader(chunk_pdfs[idx])
        except Exception:
            continue
        for pg in reader.pages:
            try:
                raw = (pg.extract_text() or "").splitlines()
            except Exception:
                continue
            lines = [ln.strip() for ln in raw if ln.strip()]
            if not lines:
                prev_toc = False
                continue
            n_ent = sum(1 for ln in lines if _AZ_TOC_ENTRY_RE.search(ln) and len(ln) >= 6)
            if n_ent / len(lines) >= 0.35 and (n_ent >= 5 or (prev_toc and n_ent >= 2)):
                out["toc_entries"] += n_ent
                out["toc_pages"] += 1
                prev_toc = True
                continue
            prev_toc = False
            for k, ln in enumerate(lines[:5]):
                m = _AZ_CHAP_LINE_RE.match(ln)
                if m:
                    nxt = lines[k + 1] if k + 1 < len(lines) else ""
                    if nxt and len(nxt) <= 60:
                        cands.append((int(m.group(1)), "a", ""))
                    break
            for ln in lines:
                m = _AZ_INLINE_CHAP_RE.match(ln)
                if m and _az_upper_ratio(m.group(2)) >= 0.6:
                    cands.append((int(m.group(1)), "b", re.sub(r"\W+", "", m.group(2).lower())))
    cnt: dict[str, int] = {}
    for _, kind, tn in cands:
        if kind == "b":
            cnt[tn] = cnt.get(tn, 0) + 1
    found = [n for n, kind, tn in cands if not (kind == "b" and cnt.get(tn, 0) >= 3)]
    best: list[int] = []
    seqs: list[list[int]] = []
    for n in found:
        base = max((sq for sq in seqs if sq[-1] < n), key=len, default=[])
        sq = base + [n]
        seqs.append(sq)
        if len(sq) > len(best):
            best = sq
    if len(best) >= 3:
        out["chapters"] = len(best)
        out["chapter_nums"] = best
    return out


def _stage_safe(stage_cb, frac: float, key: str) -> None:
    """v1.7.9x: etap analizy książki (0–1) do paska postępu — użytkownik widzi, co się dzieje po wczytaniu paczek."""
    if stage_cb:
        try:
            stage_cb(frac, key)
        except AnalysisCancelled:
            raise
        except Exception:
            pass


def audit_final_book_files(
    book_dir: str,
    running_headers: set[str],
    sum_pdf_chars: int,
    sum_html_chars: int,
    prog_data: dict | None,
    stage_cb=None,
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
        "toc_incomplete": None,
        "lost_chapter_headings": [],
        "double_numbered_headings": 0,
        "lone_number_headings": 0,
        "printed_toc_leftover": 0,
        "lonely_heading_pages": 0,
        "stacked_headings": 0,
        "raw_latex": 0,
        "wall_text": 0, "dup_sentences": 0, "fig_refs": 0, "fig_images": 0, "garbled_math": 0, "dead_page_refs": 0,
        "bookmarks_clustered": None,
        "running_header_leaks": 0,
        "json_leak_final": False,
        "think_leak_final": 0,
        "lost_formulas_final": 0,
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
        _stage_safe(stage_cb, 0.72, "st_final_html")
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
                # v1.8.1: chiński/japoński/koreański ma 2–3× mniej znaków niż oryginał — dla nich liczy się tylko
                # spadek względem paczek, nie próg 78% (fałszywy „krytyczny” przy Calculus ZH: paczki 41%, plik 54%)
                _ns = re.sub(r"\s+", "", fin_plain)
                _cjk_share = (len(_SCRIPT_CHAR_RES["cjk"].findall(_ns)) / len(_ns)) if _ns else 0.0
                _abs_low = fin_pct < 78.0 and _cjk_share < 0.2
                if _abs_low or drop_pp > 8.0:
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
            lf_hits = list(LOST_FORMULA_RE.finditer(raw_body_txt))
            if lf_hits:
                res["lost_formulas_final"] = len(lf_hits)
                _lf_ex = raw_body_txt[max(0, lf_hits[0].start() - 45): lf_hits[0].end() + 65]
                _add_snippet(
                    issues, "critical" if len(lf_hits) >= 3 else "warning", "lost_formulas_final",
                    f"Nieodkodowane wzory w finalnym HTML: {len(lf_hits)} (formula-not-decoded / wzór-nie-zdekodowany)",
                    _lf_ex,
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

            # 4b. v1.7.9b: kompletność spisu treści względem oryginału + resztki drukowanego spisu
            _stage_safe(stage_cb, 0.78, "st_source")
            try:
                src_struct = scan_source_structure(book_dir)
                expected = max(src_struct["toc_entries"], src_struct["chapters"])
                n_links = int(res.get("toc_total_links") or 0)
                if expected >= 5 and n_links < int(expected * 0.85):
                    res["toc_incomplete"] = {"links": n_links, "expected": expected,
                                             "printed": src_struct["toc_entries"], "chapters": src_struct["chapters"]}
                    _add_snippet(
                        issues, "critical", "toc_incomplete",
                        f"Spis treści NIEKOMPLETNY: {n_links} zakładek, a oryginał ma ~{expected} pozycji",
                        f"drukowany spis oryginału: {src_struct['toc_entries']} poz. ({src_struct['toc_pages']} str.) | "
                        f"rozdziały w tekście: {src_struct['chapters']} — napraw szybką przebudową (Etap 4.5 uzupełni spis)",
                    )
                # v1.7.9c: zgubione nagłówki rozdziałów / podwójna numeracja / samotne numery
                fin_heads = [h for h in soup_fin.find_all(["h1", "h2", "h3", "h4"]) if not h.find_parent("nav", id="toc-page")]
                fin_nums = set()
                n_double = 0
                n_lone = 0
                lone_ex = []
                for h in fin_heads:
                    ht = h.get_text(" ", strip=True)
                    hn = _az_heading_num(ht)
                    if hn is not None:
                        fin_nums.add(hn)
                    if re.match(r"^\s*\d+(?:\.\d+)*\.\s+\d{1,3}\s*[-–—.]?\s*[^\W\d_]", ht):
                        n_double += 1
                    elif src_struct.get("chapter_nums") and re.match(r"^\s*\d+(?:\.\d+)+\.\s+[^\W\d_]", ht):
                        n_double += 1  # „2.1.1. TYTUŁ” zamiast numeru rozdziału z książki („1- TYTUŁ”)
                    if re.fullmatch(r"\s*\d{1,3}\.?\s*", ht):
                        n_lone += 1
                        lone_ex.append(ht)
                src_nums = src_struct.get("chapter_nums") or []
                lost = [n for n in src_nums if n not in fin_nums]
                if src_nums and len(src_nums) >= 5 and lost and len(lost) <= 0.5 * len(src_nums):
                    res["lost_chapter_headings"] = lost
                    _add_snippet(
                        issues, "critical", "lost_headings",
                        f"Zgubione nagłówki rozdziałów: {len(lost)} z {len(src_nums)} (tekst jest, tytułu brak)",
                        "rozdziały: " + ", ".join(str(x) for x in lost[:30]) + " — szybka przebudowa przywróci je (Etap 4.5)",
                    )
                if n_double:
                    res["double_numbered_headings"] = n_double
                    _add_snippet(issues, "warning", "double_numbering",
                                 f"Numeracja spisu niezgodna z numerami rozdziałów książki („1.50. 48 …”, „2.1.1. …”): {n_double} nagłówków",
                                 "numeracja „TOC No.” doklejona do/zamiast własnych numerów książki — szybka przebudowa ujednolici")
                if n_lone:
                    res["lone_number_headings"] = n_lone
                    _add_snippet(issues, "warning", "lone_number",
                                 f"Samotne numery rozdziałów jako osobne nagłówki: {n_lone}",
                                 ", ".join(lone_ex[:10]))
                try:
                    n_stk, stk_ex = _az_stacked_headings(soup_fin)
                    if n_stk:
                        res["stacked_headings"] = n_stk
                        _add_snippet(issues, "critical" if n_stk >= 6 else "warning", "stacked_headings",
                                     f"Nagłówki rozdziałów ułożone jeden pod drugim bez treści: {n_stk}",
                                     " | ".join(stk_ex[:4]) + " — szybka przebudowa przeniesie je na właściwe miejsca (Etap 4.5)")
                except Exception:
                    pass
                try:
                    n_ltx, ltx_ex = _az_raw_latex(soup_fin)
                    if n_ltx:
                        res["raw_latex"] = n_ltx
                        _add_snippet(issues, "warning", "raw_latex",
                                     f"Surowy zapis LaTeX w tekście: {n_ltx} miejsc",
                                     " | ".join(ltx_ex[:6]))
                except Exception:
                    pass

                # v1.7.9zo: to, co widzi czytelnik — ściana tekstu, brakujące rysunki, rozbite wzory, martwe odwołania
                try:
                    _body_ps = [p_el for p_el in soup_fin.find_all("p") if not p_el.find_parent("nav")]
                    _walls = [p_el.get_text(" ", strip=True) for p_el in _body_ps
                              if len(p_el.get_text(" ", strip=True)) > 2200
                              or len([ln for ln in p_el.get_text().split("\n") if ln.strip()]) >= 4]
                    if _walls:
                        res["wall_text"] = len(_walls)
                        _add_snippet(issues, "critical" if len(_walls) >= 10 else "warning", "wall_text",
                                     f"Ściana tekstu: {len(_walls)} akapitów-kolosów (wzory i podtytuły wklejone w jeden akapit)",
                                     _walls[0][:160] + " …")
                    # v1.8.1: koniec akapitu powtórzony innymi słowami na początku następnego
                    _n_ds, _ds_ex = _az_boundary_dup_sentences(_body_ps)
                    if _n_ds:
                        res["dup_sentences"] = _n_ds
                        _add_snippet(issues, "warning", "dup_sentence",
                                     f"Zdublowane zdanie na styku akapitów: {_n_ds} miejsc", " | ".join(_ds_ex[:2]))
                    _fin_txt = soup_fin.get_text(" ", strip=True)
                    _fig_nums = set(re.findall(r"\b(?:Rys\.|Rysun\w*|Fig\.|Figure|Figura|Рис\.)\s*(\d{1,3})\b", _fin_txt))
                    _imgs = [im for im in soup_fin.find_all("img")
                             if not re.search(r"(?i)cover|okladka|okładka|logo|watermark", (im.get("src") or "") + " " + " ".join(im.get("class") or []))]
                    res["fig_refs"], res["fig_images"] = len(_fig_nums), len(_imgs)
                    if len(_fig_nums) >= 5 and len(_imgs) < 0.5 * len(_fig_nums):
                        _add_snippet(issues, "critical" if len(_imgs) < 0.2 * len(_fig_nums) else "warning", "missing_figures",
                                     f"Brak rysunków: tekst odwołuje się do {len(_fig_nums)} rysunków, w książce jest {len(_imgs)}",
                                     "Rys. " + ", ".join(sorted(_fig_nums, key=int)[:15]) + " — rysunki wektorowe z oryginału nie zostały przeniesione")
                    _garb = re.findall(r"\bd[a-zα-ω]\s+d[a-zα-ω]\s*=|\b\d+x\d{1,2}\b(?=[\s.,;])|\b[a-z]\s?−\s?\d\s\d\b", _fin_txt)
                    if len(_garb) >= 8:
                        res["garbled_math"] = len(_garb)
                        _add_snippet(issues, "warning", "garbled_math",
                                     f"Rozbite wzory (ułamki/potęgi spłaszczone): {len(_garb)} miejsc",
                                     " | ".join(_garb[:8]))
                    # v1.7.9zr: ta sama etykieta raz tak, raz inaczej („Zadania IV” i „Ćwiczenia IV”)
                    _incons = []
                    for _grp in (("Ćwiczenia", "Zadania"), ("Ćwiczenie", "Zadanie"), ("Rys.", "Ryc."), ("Exercises", "Problems")):
                        _cnt = {w: len(re.findall(rf"(?<![\w]){re.escape(w)}\s+(?:[IVXLC]{{1,7}}|\d{{1,3}})\b", _fin_txt)) for w in _grp}
                        _used = {w: c for w, c in _cnt.items() if c}
                        if len(_used) >= 2:
                            _incons.append(" / ".join(f"{w} ({c})" for w, c in _used.items()))
                    if _incons:
                        res["label_inconsistency"] = len(_incons)
                        _add_snippet(issues, "warning", "label_inconsistency",
                                     "Niespójne etykiety: " + "; ".join(_incons),
                                     "szybka przebudowa ujednolici je do formy najczęstszej")
                    _dead = 0
                    for t_node in soup_fin.find_all(string=re.compile(r"(?:str\.|stronie|stronę|page)\s*\d{1,4}", re.I)):
                        if t_node.find_parent(["a", "nav", "h1", "h2", "h3", "h4"]):
                            continue
                        _dead += len(re.findall(r"(?:str\.|stronie|stronę|page)\s*\d{1,4}", str(t_node), flags=re.I))
                    if _dead >= 10:
                        res["dead_page_refs"] = _dead
                        _add_snippet(issues, "warning", "dead_page_refs",
                                     f"Odwołania do stron oryginału bez linku: {_dead}",
                                     "„str. N” nie pasuje do stron tłumaczenia — szybka przebudowa zamieni je na linki")
                except Exception:
                    pass

                leftover = []
                for p_el in soup_fin.find_all(["p", "li"]):
                    if p_el.find_parent("nav", id="toc-page"):
                        continue
                    t = p_el.get_text(" ", strip=True)
                    if 8 <= len(t) <= 400 and _AZ_TOC_ENTRY_RE.search(t) and re.search(r"(?i)\b(?:rozdzia[łl]|chapter|cap[ií]tulo|глава|\d{1,3}\s*[–\-.])", t):
                        leftover.append(t)
                if len(leftover) >= 4:
                    res["printed_toc_leftover"] = len(leftover)
                    _add_snippet(
                        issues, "critical", "toc_leftover",
                        f"Resztki drukowanego spisu treści w książce ({len(leftover)} wpisów z numerami stron oryginału)",
                        " | ".join(_clip(x, 80) for x in leftover[:3]),
                    )
            except Exception:
                pass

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
            _stage_safe(stage_cb, 0.84, "st_images")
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
    _stage_safe(stage_cb, 0.88, "st_final_pdf")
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
        _html_has_cover: bool | None = None
        if soup_fin is not None:
            _html_has_cover = bool(
                soup_fin.find(class_=re.compile(r"cover", re.I))
                or soup_fin.find("img", src=re.compile(r"_cover\.|cover\.", re.I))
            )
        res["pdf_audit"] = audit_rendered_pdf(
            fpdf_path, book_dir, outline, expects_toc, issues, expects_cover=_html_has_cover
        )
        # v1.7.9b: nagłówek rozdziału sam na stronie (reszta rozdziału dopiero na następnej)
        try:
            rd_l = PdfReader(fpdf_path)
            lonely = []
            for pi in range(1, len(rd_l.pages) - 1):
                txt = (rd_l.pages[pi].extract_text() or "").strip()
                nxt = (rd_l.pages[pi + 1].extract_text() or "").strip()
                if 3 <= len(txt) <= 160 and len(nxt) > 400 and not re.search(r"(?i)spis treści|contents|glosariusz|glossary", txt):
                    if re.match(r"(?i)^(?:rozdzia[łl]|chapter|cap[ií]tulo|глава|część|part)\b|^\d{1,3}\b", txt):
                        lonely.append((pi + 1, txt))
            if lonely:
                res["lonely_heading_pages"] = len(lonely)
                for pg_no, txt in lonely[:5]:
                    _add_snippet(issues, "warning", "lonely_heading", f"Nagłówek sam na stronie {pg_no} (tekst rozdziału zaczyna się na następnej)", _clip(txt, 100))
        except Exception:
            pass
        res["pdf_audit"]["source"] = fpdf_src
        res["pdf_bookmarks_total"] = len(outline)
        # v1.7.9v: zakładki skupione na kilku stronach długiej książki
        try:
            _bk_pages = [int(pg) for _, pg in outline if isinstance(pg, int) and pg > 0]
            _bk_total = len(PdfReader(fpdf_path).pages)
            if _az_pages_clustered(_bk_pages, _bk_total):
                res["bookmarks_clustered"] = {"first": min(_bk_pages), "last": max(_bk_pages), "count": len(_bk_pages), "pages": _bk_total}
                _add_snippet(issues, "critical", "bookmarks_clustered",
                             f"Zakładki PDF skupione na kilku stronach: {len(_bk_pages)} zakładek na str. {min(_bk_pages)}–{max(_bk_pages)} z {_bk_total}",
                             "błędne strony spisu treści — szybka przebudowa ustali je z tekstu oryginału (Etap 4.5)")
        except Exception:
            pass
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
    missing_count: int = 0,
) -> tuple[int, str, dict]:
    """Oblicza czytelną ocenę jakości 0–100 z podziałem na 4 filary."""
    if total_chunks <= 0:
        return 0, "—", {"chunks": 0, "final_file": 0, "images": 0, "glossary": 0}

    # 1. Paczki (krytyczne + brakujące + ostrzeżenia) — max kara 55 pkt
    eff_total = max(1, total_chunks + max(0, int(missing_count or 0)))
    crit_pen = min(42.0, (critical_count + max(0, int(missing_count or 0))) * max(3.5, 42.0 / eff_total))
    # v1.7.9: ostrzeżenia karane PROPORCJONALNIE do udziału paczek z ostrzeżeniami (5% paczek ≈ −2,25 pkt,
    # limit −13 przy ~29%) — duża książka nie traci punktów tylko dlatego, że ma więcej paczek.
    warn_pen = min(13.0, (warning_count / eff_total) * 45.0)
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
        # v1.7.9b: niekompletny spis treści / resztki drukowanego spisu / nagłówki same na stronie
        if final_audit.get("toc_incomplete"):
            ti = final_audit["toc_incomplete"]
            miss_ratio = 1.0 - (ti.get("links", 0) / max(1, ti.get("expected", 1)))
            pen_final += round(min(10.0, 4.0 + miss_ratio * 8.0), 1)
        if final_audit.get("printed_toc_leftover", 0) >= 4:
            pen_final += 4.0
        if final_audit.get("lonely_heading_pages", 0) > 0:
            pen_final += min(3.0, final_audit["lonely_heading_pages"] * 1.0)
        if final_audit.get("lost_chapter_headings"):
            pen_final += min(8.0, 2.0 + len(final_audit["lost_chapter_headings"]) * 0.5)
        if final_audit.get("double_numbered_headings", 0) > 0:
            pen_final += 2.0
        if final_audit.get("lone_number_headings", 0) > 0:
            pen_final += min(2.0, final_audit["lone_number_headings"] * 0.5)
        if final_audit.get("stacked_headings", 0) > 0:
            pen_final += min(6.0, 1.0 + final_audit["stacked_headings"] * 0.3)
        if final_audit.get("raw_latex", 0) > 0:
            pen_final += min(3.0, final_audit["raw_latex"] * 0.2)
        if final_audit.get("wall_text", 0) > 0:
            pen_final += min(8.0, 1.0 + final_audit["wall_text"] * 0.25)
        if final_audit.get("dup_sentences", 0) > 0:
            pen_final += min(3.0, final_audit["dup_sentences"] * 0.3)
        if final_audit.get("fig_refs", 0) >= 5 and final_audit.get("fig_images", 0) < 0.5 * final_audit["fig_refs"]:
            pen_final += round(min(10.0, 10.0 * (1.0 - final_audit["fig_images"] / max(1, final_audit["fig_refs"]))), 1)
        if final_audit.get("garbled_math", 0) > 0:
            pen_final += min(4.0, 1.0 + final_audit["garbled_math"] * 0.05)
        if final_audit.get("dead_page_refs", 0) > 0:
            pen_final += min(2.0, final_audit["dead_page_refs"] * 0.02)
        if final_audit.get("label_inconsistency", 0) > 0:
            pen_final += 1.0
        if final_audit.get("bookmarks_clustered"):
            pen_final += 6.0
        if final_audit.get("toc_dead_links", 0) > 0:
            pen_final += min(6.0, final_audit["toc_dead_links"] * 2.0)
        if final_audit.get("toc_out_of_order", 0) > 0:
            pen_final += min(8.0, final_audit["toc_out_of_order"] * 3.0)
        if final_audit.get("json_leak_final"):
            pen_final += 8.0
        if final_audit.get("think_leak_final", 0) > 0:
            pen_final += 5.0
        if final_audit.get("lost_formulas_final", 0) > 0:
            pen_final += round(min(14.0, 2.0 + final_audit["lost_formulas_final"] * 0.6), 1)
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


def _ensure_dir(d: str) -> str:
    os.makedirs(d, exist_ok=True)
    return d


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
    # v1.7.9y: paczki nie są kasowane — trafiają do _ACX_analizy/reset_<data>/ (można je przywrócić)
    keep_dir = os.path.join(book_dir, SNAPSHOT_DIR_NAME, "reset_" + datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
    try:
        shutil.copy2(progress_path, os.path.join(_ensure_dir(keep_dir), os.path.basename(progress_path)))
    except Exception:
        pass
    for idx in to_reset:
        comp.pop(str(idx), None)
        pr_map.pop(str(idx), None)
        h_path = chunk_htmls.get(idx)
        if h_path and os.path.exists(h_path):
            try:
                shutil.move(h_path, os.path.join(_ensure_dir(keep_dir), os.path.basename(h_path)))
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
        f"(przeniesiono {removed_files} plików HTML do {SNAPSHOT_DIR_NAME}/{os.path.basename(keep_dir)} — można je przywrócić).{restored_msg}"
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
            if fname == SNAPSHOT_DIR_NAME:
                continue  # v1.7.9b: zapisane analizy zostają w backupie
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


class AnalysisCancelled(Exception):
    """v1.7.9: analiza przerwana przyciskiem STOP (GUI)."""


def _check_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise AnalysisCancelled()


def analyze_book_dir(
    book_dir: str,
    reset_bad: bool = False,
    progress_cb=None,
    reset_truncated: bool = False,
    cancel_event=None,
    reset_warnings: bool = False,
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

    def _stage(frac: float, key: str) -> None:
        _check_cancel(cancel_event)
        if progress_cb:
            try:
                progress_cb(folder_name, frac, -1, key)
            except Exception:
                pass

    _stage(0.0, "st_files")
    chunk_htmls, chunk_pdfs, progress_path, prog_data = _scan_dir_files(book_dir)
    glossary_entries, glossary_files = load_book_glossary_entries(book_dir)
    human_rules, untr_rules = _compile_glossary_rules(glossary_entries)
    _stage(0.02, "st_sqlite")
    sqlite_audit = audit_sqlite_versions(book_dir, glossary_entries)

    empty_final = {
        "has_final_html": False, "final_html_file": "", "final_html_chars": 0,
        "final_pct": None, "volume_drop_pp": None, "has_final_pdf": False,
        "final_pdf_file": "", "toc_total_links": 0, "toc_dead_links": 0,
        "toc_heading_targets": 0, "toc_p_targets": 0, "toc_fallback_targets": 0,
        "toc_out_of_order": 0, "pdf_bookmarks_total": 0, "pdf_bookmarks_out_of_order": 0,
        "pdf_audit": _empty_pdf_audit(),
        "duplicate_toc_blocks": 0, "running_header_leaks": 0, "json_leak_final": False,
        "think_leak_final": 0, "lost_formulas_final": 0,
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
            "missing_chunks": sorted(chunk_pdfs.keys()),
            "missing_count": len(chunk_pdfs),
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

    _stage(0.04, "st_read_chunks")
    for _ri, idx in enumerate(sorted_indices, start=1):
        if _ri % 10 == 0 and progress_cb:
            try:
                progress_cb(folder_name, 0.04 + 0.06 * _ri / max(1, len(sorted_indices)), -1, f"st_read_chunks|{_ri}|{len(sorted_indices)}")
            except Exception:
                pass
        try:
            with open(chunk_htmls[idx], "r", encoding="utf-8", errors="replace") as f:
                raw_h = f.read()
            chunk_raws[idx] = raw_h
            chunk_soups[idx] = extract_visible_body_soup(raw_h)
        except Exception as e:
            read_errors[idx] = str(e)

    _stage(0.10, "st_headers")
    running_headers = detect_running_headers_from_chunk_pdfs(chunk_pdfs)
    _stage(0.13, "st_toc_heads")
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
    json_msgs_by_chunk: dict[int, list[str]] = {}
    line_idx_by_chunk: dict[int, int] = {}

    lines.append(f"{'Paczka':<8} | {'HTML zn.':>8} | {'PDF zn.':>8} | {'Stosunek':>8} | {'Status / Wykryte problemy'}")
    lines.append("-" * 88)

    for pos, idx in enumerate(sorted_indices, start=1):
        h_path = chunk_htmls[idx]
        p_path = chunk_pdfs.get(idx, "")
        if p_path:
            chunks_with_pdf += 1

        _check_cancel(cancel_event)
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

        h_len = len(_reader_text(html_plain))  # v1.7.9zn: „$\frac{1}{2}$” (13 zn.) to dla czytelnika „1/2”
        p_len = len(pdf_plain)
        ratio = (h_len / p_len) if p_len >= 150 else None

        crit_flags: list[str] = []
        warn_flags: list[str] = []
        snippets: list[dict] = []

        _len_thr = get_length_thresholds(pdf_plain or "", target_lang, p_len)
        if ratio is not None:
            crit_thr = _len_thr["crit_min"]
            warn_thr = _len_thr["warn_min"]
            if ratio < crit_thr:
                msg_c = f"UCIĘTY TEKST ({ratio:.0%} oryginału!)"
                crit_flags.append(msg_c)
                _add_snippet(snippets, "critical", "volume", msg_c, f"Koniec paczki: …{html_plain[-180:]}")
            elif ratio < warn_thr:
                msg_w = f"podejrzanie krótki ({ratio:.0%})"
                warn_flags.append(msg_w)
                _add_snippet(snippets, "warning", "volume", msg_w, f"Koniec paczki: …{html_plain[-160:]}")
            elif ratio > _len_thr["crit_max"]:
                # v1.7.9zi: >crit_max oryginału to nie duble, tylko śmieci (np. ucięty JSON z pustymi liniami) — do resetu
                msg_c = f"NADMIAR TEKSTU / ŚMIECI ({ratio:.0%} oryginału!)"
                crit_flags.append(msg_c)
                _add_snippet(snippets, "critical", "volume", msg_c, f"Objętość {h_len} zn. vs {p_len} zn. PDF")
            elif ratio > _len_thr["warn_max"]:
                msg_w = f"nadmiar tekstu / duble ({ratio:.0%})"
                warn_flags.append(msg_w)
                _add_snippet(snippets, "warning", "volume", msg_w, f"Objętość {h_len} zn. vs {p_len} zn. PDF")
        elif h_len < (50 if get_script_profile(target_lang)["is_cjk"] else 150) and p_len >= 250:
            warn_flags.append("bardzo krótka paczka (<150 zn.)")
            _add_snippet(snippets, "warning", "volume", "Bardzo krótka paczka (<150 zn.)", html_plain)

        pdf_stripped = (pdf_plain or "").strip()
        pdf_ended_sentence = bool(_SENT_END_EXT_RE.search(pdf_stripped))
        if (
            html_plain.endswith(("...", "…"))
            and pdf_stripped
            and not pdf_stripped.endswith(("...", "…"))
            and (pdf_ended_sentence or (ratio is not None and ratio < _len_thr["low_vol"]))
        ):
            crit_flags.append("URWANY KONIEC (...)")
            _add_snippet(snippets, "critical", "trunc_end", "Urwany koniec paczki wielokropkiem", f"…{html_plain[-180:]}")

        # 1. Detekcja języka (cała paczka + akapit po akapicie)
        lang_issues = check_language_by_paragraphs(
            soup, html_plain, pdf_plain, target_lang=target_lang, snippets_out=snippets
        )
        crit_flags.extend(lang_issues)

        # 2. Brakujące i nieformatowane nagłówki rozdziałów z TOC
        is_low_vol = (ratio is not None and ratio < _len_thr["low_vol"])
        # v1.7.5: paczka o pełnej objętości — brakujące/synonimiczne tytuły TOC to nie ucięty rozdział
        is_full_vol = (ratio is not None and ratio >= _len_thr["full_vol"])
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
        # v1.7.9zo: znacznik Doclinga „formula-not-decoded” (też przetłumaczony: „wzór-nie-odkodowany”, „[formula]”)
        # widoczny w tekście = wzór zgubiony. Od 3 w paczce → krytyczna (reset + ponowne tłumaczenie z tekstem PDF).
        _lf_matches = list(LOST_FORMULA_RE.finditer(raw_text_in_soup))
        _n_lost_f = len(_lf_matches)
        if _n_lost_f >= 3:
            _lf_s0 = _lf_matches[0]
            crit_flags.append(f"ZGUBIONE WZORY ({_n_lost_f} × „formula-not-decoded”)")
            _add_snippet(snippets, "critical", "lost_formulas", f"Zgubione wzory: {_n_lost_f} (znacznik Doclinga w tekście)",
                         raw_text_in_soup[max(0, _lf_s0.start() - 55): _lf_s0.end() + 45])
        elif _n_lost_f:
            _lf_s0 = _lf_matches[0]
            warn_flags.append(f"zgubione wzory: {_n_lost_f}")
            _add_snippet(snippets, "warning", "lost_formulas", f"Zgubione wzory: {_n_lost_f} (znacznik Doclinga w tekście)",
                         raw_text_in_soup[max(0, _lf_s0.start() - 55): _lf_s0.end() + 45])
        if '"output":' in raw_text_in_soup and not re.search(r'"output"\s*:\s*"(?:[^"\\]|\\.)*"', raw_text_in_soup, flags=re.DOTALL):
            # v1.7.9zi: ucięty JSON (bez zamykającego cudzysłowu) — składanie go nie rozpakuje, trafia do książki
            msg_c = 'WYCIEK SUROWEGO JSON (ucięty — nie do rozpakowania)'
            crit_flags.append(msg_c)
            m_j = re.search(r'.{0,35}"output"\s*:\s*.{0,120}', raw_text_in_soup)
            _add_snippet(snippets, "critical", "json_leak", msg_c, m_j.group(0) if m_j else '"output":')
        elif '"output":' in raw_text_in_soup:
            warn_flags.append('wyciek surowego JSON ("output":)')
            json_msgs_by_chunk.setdefault(idx, []).append('wyciek surowego JSON ("output":)')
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
        corr_latex_hits = list(CORRUPTED_LATEX_ESC_RE.finditer(html_plain))
        if len(corr_latex_hits) >= 2:
            warn_flags.append(f"uszkodzone komendy LaTeX (zjedzony \\): {len(corr_latex_hits)}")
            _add_snippet(
                snippets, "warning", "latex_corrupted",
                f"Uszkodzone komendy LaTeX (zjedzony \\: {len(corr_latex_hits)}×, np. ext/imes/rac)",
                html_plain[max(0, corr_latex_hits[0].start() - 35): corr_latex_hits[0].end() + 95],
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
        ul_texts_flagged: list[str] = []
        for ul in soup.find_all("ul"):
            lis = ul.find_all("li", recursive=False)
            # v1.7.9: prawdziwe wyliczenia (a), (1), 1., a) to lista, nie dialog
            if lis and sum(
                1 for li in lis
                if re.match(r"^\s*(?:\(\s*[0-9a-zA-Z]{1,4}\s*\)|[0-9a-zA-Z]{1,3}[.)])\s", li.get_text(" ", strip=True))
            ) >= max(1, len(lis) // 2):
                continue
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
                ul_texts_flagged.extend(li.get_text(" ", strip=True) for li in lis)
                _add_snippet(snippets, "warning", "ul_dialogue", "Dialog sformatowany jako lista (•)", lis[0].get_text(" ", strip=True))
        if ul_dialogues:
            ul_msg = f"dialogi jako lista (•): {ul_dialogues}"
            warn_flags.append(ul_msg)
            final_fix_data.setdefault(idx, {})
            final_fix_data[idx]["ul_msg"] = ul_msg
            final_fix_data[idx]["ul_texts"] = ul_texts_flagged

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
            gl_msg = "glosariusz (nieprzetłumaczone): " + ", ".join(g_untr_hits[:3])
            warn_flags.append(gl_msg)
            # v1.7.9b: do sprawdzenia w pliku końcowym (np. stary spis treści usunięty przy składaniu)
            final_fix_data.setdefault(idx, {})
            final_fix_data[idx]["gl_msg"] = gl_msg
            final_fix_data[idx]["gl_terms"] = [
                m.group(1) for m in (re.match(r"„(.+?)”", h) for h in g_untr_hits) if m
            ]
            final_fix_data[idx]["gl_count"] = len(g_untr_hits)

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
    _stage(0.70, "st_final_html")
    final_audit = audit_final_book_files(
        book_dir=book_dir,
        running_headers=running_headers,
        sum_pdf_chars=sum_pdf_chars,
        sum_html_chars=sum_html_chars,
        prog_data=prog_data,
        stage_cb=lambda fr, k: _stage(fr, k),
    )
    _stage(0.96, "st_score")

    # v1.7.5: problemy TOC w SUROWYCH paczkach, które finalny HTML już naprawił, są tylko informacją (ℹ️), bez kary:
    #   - synonimy / brakujące tytuły TOC   → gdy finalny HTML ma 0 martwych linków TOC,
    #   - tytuł w <p> zamiast <h2>          → gdy finalny HTML ma 0 zakładek prowadzących do <p>.
    fin_toc_ok = bool(final_audit.get("has_final_html")) and final_audit.get("toc_total_links", 0) > 0
    info_rules: list[tuple[dict[int, list[str]], str, bool]] = [
        (toc_syn_msgs_by_chunk, "toc_missing", fin_toc_ok and final_audit.get("toc_dead_links", 0) == 0),
        (toc_unf_msgs_by_chunk, "toc_unformatted", fin_toc_ok and final_audit.get("toc_p_targets", 0) == 0),
        # v1.7.9: wyciek JSON z surowej paczki, którego NIE ma w finalnym HTML (składanie go usuwa) — informacja, bez kary
        (json_msgs_by_chunk, "json_leak", bool(final_audit.get("has_final_html")) and not final_audit.get("json_leak_final")),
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
            if cat == "json_leak":
                moved.append("wyciek JSON usunięty w pliku końcowym")
                continue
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

            fin_li_set = {_nf(x.get_text(" ", strip=True))[:80] for x in fin_soup_fix.find_all("li")}
            # bez tabeli glosariusza na końcu książki (tam termin oryginalny występuje celowo)
            fin_full_low = "\n".join(
                _nf(x.get_text(" ", strip=True)) for x in fin_soup_fix.find_all(["p", "li", "h1", "h2", "h3", "h4"])
            )

            def _pair_still_broken(pr: dict) -> bool:
                head = _nf(pr["cur"])[:35]
                # v1.7.9b: poprzedni „akapit” to żywa pagina z numerem strony (np. „48 – Friedrich Jüergenson”),
                # którą składanie usuwa — naprawa = akapit z `cur` w pliku końcowym NIE zaczyna się od jego początku
                prev_raw = _nf(pr["prev"])
                if len(prev_raw) <= 70 and re.match(r"^\d{1,4}\s*[-–—|]\s*\S|^\S.{2,60}\s[-–—|]\s*\d{1,4}$", prev_raw):
                    if head and head in fin_all:
                        hits = [ptxt for ptxt in fin_ps if head in ptxt]
                        if hits and all(not ptxt.startswith(head) for ptxt in hits):
                            return False
                    return True
                # v1.7.9: numer strony / samotny '„' na końcu surowego akapitu znikają przy składaniu
                prev_clean = re.sub(r"[\s„“\"]+$", "", re.sub(r"\s*\d{1,4}\s*$", "", _nf(pr["prev"])))
                tail = prev_clean[-45:]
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
                if fd.get("gl_msg") and fd.get("gl_terms"):
                    # v1.7.9b: termin nieprzetłumaczony tylko w surowej paczce (np. stary spis treści usunięty przy składaniu)
                    if all(_nf(t) not in fin_full_low for t in fd["gl_terms"] if _nf(t)):
                        row["warn_flags"] = [m for m in row["warn_flags"] if m != fd["gl_msg"]]
                        row["snippets"] = [
                            sn for sn in row["snippets"]
                            if not (sn.get("category") == "glossary" and "Nieprzetłumaczony" in str(sn.get("message", sn.get("msg", ""))))
                        ]
                        total_gloss_untr_viol = max(0, total_gloss_untr_viol - int(fd.get("gl_count") or 0))
                        notes.append("nieprzetłumaczony termin nie występuje w pliku końcowym")
                if fd.get("ul_msg") and fd.get("ul_texts"):
                    # v1.7.9: cytaty/dialogi z jednoelementowych list są w finalnym HTML zwykłymi akapitami
                    if all(_nf(t)[:80] not in fin_li_set for t in fd["ul_texts"] if _nf(t)):
                        row["warn_flags"] = [m for m in row["warn_flags"] if m != fd["ul_msg"]]
                        row["snippets"] = [sn for sn in row["snippets"] if sn.get("category") != "ul_dialogue"]
                        notes.append("listy-cytaty zamienione na akapity w pliku końcowym")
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
        missing_count=len(pending_pdf_chunks),
    )

    # Podsumowanie tekstowe do raportu
    lines.append("-" * 88)
    lines.append(f"⭐ OCENA JAKOŚCI KSIĄŻKI: {score}/100 ({grade})  [kary: paczki -{score_breakdown['chunks_penalty']} | plik końcowy -{score_breakdown['final_penalty']} | grafiki -{score_breakdown['images_penalty']} | glosariusz -{score_breakdown['glossary_penalty']}]")
    # v1.7.9: czytelne wyjaśnienie, skąd bierze się kara za paczki
    _n_crit = len(critical_chunks)
    _n_miss = len(pending_pdf_chunks)
    _n_warn = len(warning_chunks)
    _eff_tot = max(1, total_chunks + _n_miss)
    _crit_pen_v = round(min(42.0, (_n_crit + _n_miss) * max(3.5, 42.0 / _eff_tot)), 1)
    _warn_pen_v = round(min(13.0, (_n_warn / _eff_tot) * 45.0), 1)
    _miss_note = f" + brakujące {_n_miss}" if _n_miss else ""
    lines.append(
        f"   ℹ️ Jak liczona jest kara za paczki: ❌ krytyczne{_miss_note} −3,5 pkt za KAŻDĄ paczkę (max −42) → {_n_crit + _n_miss} × 3,5 = −{_crit_pen_v}; "
        f"⚠️ ostrzeżenia proporcjonalnie do udziału paczek: {_n_warn}/{_eff_tot} = "
        f"{(_n_warn / _eff_tot) * 100:.1f}% × 0,45 = −{_warn_pen_v} (max −13 przy ~29% paczek). "
        f"Błędy krytyczne i brakujące paczki ważą najwięcej; ostrzeżenia to drobne usterki."
    )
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
        if final_audit.get("toc_incomplete"):
            ti = final_audit["toc_incomplete"]
            lines.append(
                f"❌ Spis treści NIEKOMPLETNY: {ti['links']} zakładek, oryginał ~{ti['expected']} "
                f"(drukowany spis: {ti['printed']} poz., rozdziały w tekście: {ti['chapters']}) — szybka przebudowa uzupełni spis (Etap 4.5)."
            )
        if final_audit.get("printed_toc_leftover", 0) >= 4:
            lines.append(f"❌ Resztki drukowanego spisu treści w książce: {final_audit['printed_toc_leftover']} wpisów (stare numery stron).")
        if final_audit.get("lost_chapter_headings"):
            lc = final_audit["lost_chapter_headings"]
            lines.append(f"❌ Zgubione nagłówki rozdziałów: {len(lc)} (rozdz. {', '.join(str(x) for x in lc[:20])}) — szybka przebudowa przywróci je.")
        if final_audit.get("double_numbered_headings", 0) > 0:
            lines.append(f"⚠️ Numeracja spisu niezgodna z numerami rozdziałów książki („1.50. 48 …”, „2.1.1. …”): {final_audit['double_numbered_headings']} nagłówków.")
        if final_audit.get("lone_number_headings", 0) > 0:
            lines.append(f"⚠️ Samotne numery rozdziałów jako osobne nagłówki: {final_audit['lone_number_headings']}.")
        if final_audit.get("lonely_heading_pages", 0) > 0:
            lines.append(f"⚠️ Nagłówki rozdziałów same na stronie (PDF): {final_audit['lonely_heading_pages']}")
        if final_audit.get("stacked_headings", 0) > 0:
            lines.append(f"❌ Nagłówki rozdziałów ułożone jeden pod drugim bez treści: {final_audit['stacked_headings']} — szybka przebudowa przeniesie je na właściwe miejsca.")
        if final_audit.get("bookmarks_clustered"):
            bc = final_audit["bookmarks_clustered"]
            lines.append(f"❌ Zakładki PDF skupione na str. {bc['first']}–{bc['last']} ({bc['count']} zakładek, książka ma {bc['pages']} str.) — szybka przebudowa poprawi strony spisu.")
        if final_audit.get("raw_latex", 0) > 0:
            lines.append(f"⚠️ Surowy zapis LaTeX w tekście: {final_audit['raw_latex']} miejsc (np. „$2.11$”, „\\frac”).")
        if final_audit.get("wall_text", 0) > 0:
            lines.append(f"{'❌' if final_audit['wall_text'] >= 10 else '⚠️'} Ściana tekstu (wzory/podtytuły w jednym akapicie): {final_audit['wall_text']} akapitów — szybka przebudowa je rozbije.")
        if final_audit.get("dup_sentences", 0) > 0:
            lines.append(f"⚠️ Zdublowane zdania na styku akapitów (koniec akapitu powtórzony na początku następnego): {final_audit['dup_sentences']} miejsc — szybka przebudowa je usunie.")
        if final_audit.get("fig_refs", 0) >= 5 and final_audit.get("fig_images", 0) < 0.5 * final_audit["fig_refs"]:
            lines.append(f"❌ Brak rysunków: odwołań do rysunków {final_audit['fig_refs']}, rysunków w książce {final_audit['fig_images']}.")
        if final_audit.get("garbled_math", 0) > 0:
            lines.append(f"⚠️ Rozbite wzory (np. „dy dx = 13x12”): {final_audit['garbled_math']} miejsc — paczki do ponownego tłumaczenia.")
        if final_audit.get("label_inconsistency", 0) > 0:
            lines.append("⚠️ Niespójne etykiety strukturalne (np. „Zadania IV” i „Ćwiczenia IV”) — szybka przebudowa ujednolici.")
        if final_audit.get("dead_page_refs", 0) > 0:
            lines.append(f"⚠️ Odwołania „str. N” bez linku: {final_audit['dead_page_refs']} — szybka przebudowa zamieni je na linki.")
        if final_audit["duplicate_toc_blocks"] > 0:
            lines.append(f"❌ Wykryto zdublowany stary Spis treści w treści książki: {final_audit['duplicate_toc_blocks']} blok(i)!")
        if final_audit["running_header_leaks"] > 0:
            lines.append(f"⚠️ Pozostałe żywe paginy / Copyright w finalnym HTML: {final_audit['running_header_leaks']}")
        if final_audit["json_leak_final"] or final_audit["think_leak_final"]:
            lines.append(f"❌ Wycieki techniczne w finalnym HTML: JSON={'TAK' if final_audit['json_leak_final'] else 'NIE'}, <think>/chatter={final_audit['think_leak_final']}")
        if final_audit.get("lost_formulas_final", 0) > 0:
            _lf_ic = "❌" if final_audit["lost_formulas_final"] >= 3 else "⚠️"
            lines.append(f"{_lf_ic} Nieodkodowane wzory w finalnym HTML (formula-not-decoded / wzór-nie-zdekodowany): {final_audit['lost_formulas_final']} miejsc.")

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
    # v1.7.9y: tylko poważne urwania (URWANY TEKST). „Drobne przerwania akapitów” (1–2 akapity, często przed wzorem
    # lub przypisem) to ostrzeżenie — Calculus: reset 17 dobrych paczek z powodu akapitów kończących się przed wzorem.
    truncated_chunks = sorted(
        r["idx"] for r in rows
        if any(m.startswith("URWANY TEKST") for m in r["warn_flags"] + r["crit_flags"])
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
    if reset_warnings and warning_chunks:
        to_reset.extend(warning_chunks)
        reset_lbl.append("--reset-warnings")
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
    book_status = "critical" if (critical_chunks or pending_pdf_chunks or has_final_crit) else ("warning" if (warning_chunks or final_audit.get("issues")) else "ok")

    return {
        "folder_name": folder_name,
        "path": book_dir,
        "target_lang": target_lang,
        "progress_path": progress_path,
        "has_progress": bool(progress_path),
        "total_chunks": total_chunks,
        "chunks_with_pdf": chunks_with_pdf,
        "critical_count": len(critical_chunks),
        "missing_count": len(pending_pdf_chunks),
        "warning_count": len(warning_chunks),
        "ok_count": ok_count,
        "critical_chunks": critical_chunks,
        "missing_chunks": pending_pdf_chunks,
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
           "cont_lower": 0, "cont_trunc": 0, "dup_paras": 0, "dup_block": 0, "lost_formulas": 0}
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
    joined_txt = " ".join(paras)
    lost_f = len(LOST_FORMULA_RE.findall(joined_txt))
    out.update({
        "exists": True,
        "chars": len(joined_txt),
        "paras": paras,
        "p_count": len(paras),
        "cont_lower": lo,
        "cont_trunc": tr,
        "dup_paras": dup_p,
        "dup_block": dup_blk,
        "lost_formulas": lost_f,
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
    issues_a = fa["cont_lower"] + fa["cont_trunc"] + fa["dup_paras"] + (fa.get("lost_formulas", 0) * 3)
    issues_b = fb["cont_lower"] + fb["cont_trunc"] + fb["dup_paras"] + (fb.get("lost_formulas", 0) * 3)
    res["issues_a"], res["issues_b"] = issues_a, issues_b
    res["winner"] = "A" if issues_a < issues_b else ("B" if issues_b < issues_a else "tie")
    return res


# ---------------------------------------------------------------------------
# v1.7.9b: ZAPISANE ANALIZY (w folderze książki) — wczytanie bez ponownego skanowania
# i porównanie „przed / po” ponownym tłumaczeniu, gdy nie powstaje nowy folder (np. reset paczek).
# ---------------------------------------------------------------------------
SNAPSHOT_DIR_NAME = "_ACX_analizy"
SNAPSHOT_KEEP = 15


def _read_chunk_plain(path: str) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return extract_visible_body_text(extract_visible_body_soup(f.read()))
    except Exception:
        return ""


def save_analysis_snapshot(book_res: dict, app_version: str = "") -> str:
    """Zapisuje wynik analizy książki (+ teksty paczek i pliku końcowego do porównań) w <książka>/_ACX_analizy/."""
    bdir = book_res.get("path") or ""
    if not bdir or not os.path.isdir(bdir) or not book_res.get("total_chunks"):
        return ""
    snap_dir = os.path.join(bdir, SNAPSHOT_DIR_NAME)
    os.makedirs(snap_dir, exist_ok=True)
    htmls, _, _, _ = _scan_dir_files(bdir)
    chunk_plain = {str(i): _read_chunk_plain(p)[:3500] for i, p in htmls.items()}
    fin = _final_html_metrics(bdir, (book_res.get("final_audit") or {}).get("final_html_file", ""))
    ts = datetime.now()
    data = {
        "acx_snapshot": 1,
        "saved_at": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "app_version": app_version,
        "book_dir": bdir,
        "result": book_res,
        "chunk_plain": chunk_plain,
        "final_metrics": fin,
    }
    path = os.path.join(snap_dir, f"analiza_{ts.strftime('%Y-%m-%d_%H-%M-%S')}.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, default=str)
    os.replace(tmp, path)
    try:
        olds = sorted(fn for fn in os.listdir(snap_dir) if fn.startswith("analiza_") and fn.endswith(".json"))
        for fn in olds[:-SNAPSHOT_KEEP]:
            os.remove(os.path.join(snap_dir, fn))
    except Exception:
        pass
    return path


def list_analysis_snapshots(book_dirs: list[str]) -> list[dict]:
    """Lista zapisanych analiz (najnowsze najpierw) dla podanych folderów książek."""
    out: list[dict] = []
    for bdir in book_dirs or []:
        snap_dir = os.path.join(bdir, SNAPSHOT_DIR_NAME)
        if not os.path.isdir(snap_dir):
            continue
        for fn in os.listdir(snap_dir):
            if not (fn.startswith("analiza_") and fn.endswith(".json")):
                continue
            fp = os.path.join(snap_dir, fn)
            item = {"path": fp, "book_dir": bdir, "book": os.path.basename(bdir), "saved_at": "", "score": None,
                    "grade": "", "critical": None, "warnings": None}
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    d = json.load(f)
                r = d.get("result") or {}
                item.update(saved_at=d.get("saved_at", ""), score=r.get("score"), grade=r.get("grade", ""),
                            critical=r.get("critical_count"), warnings=r.get("warning_count"))
            except Exception:
                continue
            out.append(item)
    out.sort(key=lambda x: x["saved_at"], reverse=True)
    return out


def load_analysis_snapshot(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or d.get("acx_snapshot") != 1 or not isinstance(d.get("result"), dict):
        raise ValueError("To nie jest zapisana analiza Aquarius Codex Pro.")
    return d


def _build_whole_backup_overview_lines(books: list[dict]) -> list[str]:
    # Buduje zwiezla zbiorcza tabele wszystkich ksiazek na gorze raportu calego backupu
    if not books:
        return []
    scored = [b["score"] for b in books if b.get("total_chunks", 0) > 0]
    avg_sc = int(round(sum(scored) / len(scored))) if scored else 0
    tot_ch = sum(b.get("total_chunks", 0) for b in books)
    tot_cr = sum(b.get("critical_count", 0) for b in books)
    tot_wn = sum(b.get("warning_count", 0) for b in books)
    ok_b = sum(1 for b in books if b.get("status") == "ok")
    out = [
        "=" * 96,
        f"📊 PODSUMOWANIE CAŁEGO BACKUPU ({len(books)} książek | średnia ocena: {avg_sc}/100 | czyste: {ok_b}/{len(books)} | paczki: {tot_ch} | ❌ {tot_cr} | ⚠️ {tot_wn})",
        "=" * 96,
        f"{'Książka':46s} | {'Ocena':8s} | {'Paczki':6s} | {'Kryt.':5s} | {'Ostrz.':6s} | {'Obj.':6s} | Status",
        "-" * 96,
    ]
    for b in books:
        nm = str(b.get("folder_name") or "—")
        if len(nm) > 46:
            nm = nm[:43] + "..."
        sc = f"{b.get('score', 0):3d} ({b.get('grade', '—')})" if b.get("total_chunks", 0) > 0 else "—"
        ratio = b.get("overall_ratio")
        r_str = f"{ratio:5.1f}%" if ratio is not None else "  n/d "
        st_ico = "✅ OK" if b.get("status") == "ok" else ("⚠️ WARN" if b.get("status") == "warning" else "❌ CRIT")
        out.append(
            f"{nm:46s} | {sc:8s} | {b.get('total_chunks', 0):6d} | {b.get('critical_count', 0):5d} | {b.get('warning_count', 0):6d} | {r_str:6s} | {st_ico}"
        )
    out.append("=" * 96)
    out.append("")
    return out


def summarize_books(books: list[dict], target: str, source_note: str = "") -> dict:
    """Składa wynik w formacie analyze_target (do wyświetlenia wczytanych analiz)."""
    scored = [b["score"] for b in books if b.get("total_chunks", 0) > 0]
    lines: list[str] = [
        f"AQUARIUS CODEX PRO - BACKUP ANALYZER ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        f"Cel skanowania: {target}",
    ]
    if source_note:
        lines.append(source_note)
    lines.append(f"Znaleziono folderów: {len(books)}")
    lines.append("")
    if len(books) >= 2:
        lines.extend(_build_whole_backup_overview_lines(books))
    for b in books:
        lines.extend(b.get("text_lines") or [])
    return {
        "target": target,
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "books_count": len(books),
        "books_ok": sum(1 for b in books if b.get("status") == "ok"),
        "books_warning": sum(1 for b in books if b.get("status") == "warning"),
        "books_critical": sum(1 for b in books if b.get("status") == "critical"),
        "total_chunks": sum(b.get("total_chunks", 0) for b in books),
        "chunks_with_pdf": sum(b.get("chunks_with_pdf", 0) for b in books),
        "total_critical": sum(b.get("critical_count", 0) for b in books),
        "total_truncated": sum(len(b.get("truncated_chunks") or []) for b in books),
        "total_warnings": sum(b.get("warning_count", 0) for b in books),
        "avg_score": int(round(sum(scored) / len(scored))) if scored else 0,
        "books": books,
        "report_text": "\n".join(lines),
    }


def _compare_side(src: str) -> dict:
    """Strona porównania: folder książki (analiza na żywo) albo zapisany plik analizy (.json)."""
    src = os.path.abspath(src)
    if os.path.isfile(src) and src.lower().endswith(".json"):
        d = load_analysis_snapshot(src)
        res = dict(d["result"])
        res["folder_name"] = f"{res.get('folder_name', '')} [zapis {d.get('saved_at', '')}]"
        fin = d.get("final_metrics") or {"exists": False}
        return {"res": res, "plain": {int(k): v for k, v in (d.get("chunk_plain") or {}).items()},
                "fin": fin, "dir": d.get("book_dir") or os.path.dirname(os.path.dirname(src))}
    res = analyze_book_dir(src, reset_bad=False)
    htmls, _, _, _ = _scan_dir_files(src)
    fin = _final_html_metrics(src, (res.get("final_audit") or {}).get("final_html_file", ""))
    return {"res": res, "plain": {i: _read_chunk_plain(p) for i, p in htmls.items()}, "fin": fin, "dir": src}


def compare_book_dirs(dir_a: str, dir_b: str) -> dict:
    """Porównuje dwie wersje tej samej książki: folder backupu albo zapisaną analizę (.json) — Score, metryki,
    paczka po paczce + podglądy tekstu. v1.7.9b: obie strony mogą być zapisem (porównanie przed/po)."""
    side_a = _compare_side(dir_a)
    side_b = _compare_side(dir_b)
    res_a, res_b = side_a["res"], side_b["res"]

    rows_a = {r["idx"]: r for r in res_a["rows"]}
    rows_b = {r["idx"]: r for r in res_b["rows"]}
    all_idxs = sorted(set(rows_a.keys()) | set(rows_b.keys()))

    chunk_diffs: list[dict] = []
    for idx in all_idxs:
        ra = rows_a.get(idx)
        rb = rows_b.get(idx)
        pa = side_a["plain"].get(idx, "")
        pb = side_b["plain"].get(idx, "")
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
    fin_a = side_a["fin"]
    fin_b = side_b["fin"]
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
        f"A: {res_a['folder_name']}  →  ⭐ {res_a['score']}/100 ({res_a['grade']}) | paczki: {res_a['total_chunks']}" + (f" (brak: {res_a.get('missing_count', 0)})" if res_a.get("missing_count") else "") + f" | ❌ {res_a['critical_count']} | ⚠️ {res_a['warning_count']} | objętość: {res_a['overall_ratio'] or 'n/d'}%",
        f"B: {res_b['folder_name']}  →  ⭐ {res_b['score']}/100 ({res_b['grade']}) | paczki: {res_b['total_chunks']}" + (f" (brak: {res_b.get('missing_count', 0)})" if res_b.get("missing_count") else "") + f" | ❌ {res_b['critical_count']} | ⚠️ {res_b['warning_count']} | objętość: {res_b['overall_ratio'] or 'n/d'}%",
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
                f"zdublowane akapity: {fm['dup_paras']}" + (f" (blok {fm['dup_block']})" if fm["dup_block"] >= 2 else "") + (f" | nieodkodowane wzory: {fm['lost_formulas']}" if fm.get("lost_formulas") else "")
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


def diagnose_book_dir(book_dir: str, reset_bad: bool = False, reset_truncated: bool = False, reset_warnings: bool = False) -> list[str]:
    return analyze_book_dir(book_dir, reset_bad=reset_bad, reset_truncated=reset_truncated, reset_warnings=reset_warnings)["text_lines"]


def analyze_target(target_path: str, reset_bad: bool = False, progress_cb=None, reset_truncated: bool = False, cancel_event=None, only_dirs: list | None = None, reset_warnings: bool = False) -> dict:
    target = os.path.abspath(target_path)
    # v1.7.9: GUI „☑️ Wybrane książki” — tylko zaznaczone foldery, w kolejności z listy
    book_dirs = [d for d in (only_dirs or []) if os.path.isdir(d)] or discover_book_dirs(target)
    books: list[dict] = []
    all_lines: list[str] = [
        f"AQUARIUS CODEX PRO - BACKUP ANALYZER ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        f"Cel skanowania: {target}",
        f"Znaleziono folderów: {len(book_dirs)}",
        "",
    ]

    total_books = len(book_dirs)
    for b_idx, bdir in enumerate(book_dirs, start=1):
        def _inner_cb(fname, cur_c, tot_c, key=None, _bi=b_idx, _tb=total_books):
            # v1.7.9x: paczki to 15–70% pracy nad książką; reszta to etapy (plik końcowy, oryginał, grafiki, PDF, ocena)
            if progress_cb:
                if tot_c is not None and tot_c < 0:
                    frac = max(0.0, min(1.0, float(cur_c)))
                    label = f"§{key}"
                else:
                    frac = 0.15 + 0.55 * (cur_c / max(1, tot_c))
                    label = f"§st_chunks|{cur_c}|{tot_c}"
                pct = int((((_bi - 1) + frac) / max(1, _tb)) * 100)
                progress_cb(min(99, pct), f"[{_bi}/{_tb}] {fname} · {label}")

        _check_cancel(cancel_event)
        res = analyze_book_dir(bdir, reset_bad=reset_bad, progress_cb=_inner_cb, reset_truncated=reset_truncated, cancel_event=cancel_event, reset_warnings=reset_warnings)
        books.append(res)
        all_lines.extend(res["text_lines"])

    if len(books) >= 2:
        all_lines[4:4] = _build_whole_backup_overview_lines(books)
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
        "--reset-warnings",
        action="store_true",
        help="Przenosi wszystkie paczki z ostrzeżeniami (⚠️) do _ACX_analizy/reset_* i odpina je w progress.json do ponownego tłumaczenia.",
    )
    parser.add_argument(
        "--reset-chunks",
        default="",
        metavar="NR,NR,...",
        help="v1.7.9: resetuje WSKAZANE paczki jednej książki (np. 271,274,333,434) — usuwa ich HTML i odpina w progress.json; "
             "target musi wskazywać folder książki w backup/.",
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

    if args.reset_chunks:
        try:
            nums = sorted({int(x) for x in re.split(r"[,;\s]+", args.reset_chunks.strip()) if x.strip()})
        except ValueError:
            print("[!] --reset-chunks: podaj numery paczek oddzielone przecinkami, np. 271,274,333")
            sys.exit(1)
        if not is_book_backup_dir(target):
            print(f"[!] --reset-chunks wymaga folderu JEDNEJ książki (z *_progress.json): {target}")
            sys.exit(1)
        res_rc = reset_chunks_in_book_dir(target, nums)
        print(("✅ " if res_rc.get("ok") else "[!] ") + str(res_rc.get("message", "")))
        print(f"   Paczki: {', '.join(str(n) for n in nums)} — uruchom teraz zwykłe tłumaczenie tej książki (NIE rebuild), "
              "aby przetłumaczyć tylko te paczki i złożyć książkę od nowa.")
        sys.exit(0 if res_rc.get("ok") else 1)

    result = analyze_target(target, reset_bad=args.reset_bad, reset_truncated=args.reset_truncated, reset_warnings=args.reset_warnings)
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
