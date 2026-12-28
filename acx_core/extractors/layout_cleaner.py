"""Chunk HTML/Markdown cleanup: running headers, dialogue lists, split/restarted paragraphs and image slots."""
from __future__ import annotations

import difflib
import html as html_lib
import logging
import os
import re
from bs4 import BeautifulSoup

from acx_core import runtime
from acx_core.extractors.docling_reader import (
    _assign_images_to_slots_by_page,
    _rh_fuzzy_in,
    inject_scene_breaks,
    load_docling_pics,
)
from acx_core.quality.response_guard import (
    _extract_json_outputs_robust,
    strip_aquarius_artifacts_html,
)
from acx_core.quality.text_cleaner import (
    _ENUM_PREFIX_RE,
    _MD_IMAGE_BLOCK_RE,
    _MD_NON_TEXT_START_RE,
    _is_copyright_footer_line,
    _is_footnote_block,
    _strip_trailing_page_numbers,
    _text_ends_sentence,
    _text_starts_lowercase,
    _unwrap_single_item_quote_lists,
)
from acx_core.shared.html_utils import _heading_match_score, _normalize_text
from acx_core.shared.lang_detect import _CONT_END_EXT_RE, _SENT_END_EXT_RE
from acx_core.shared.latex import repair_latex_control_chars

logger = logging.getLogger(__name__)

_COPYRIGHT_LINE_RE = re.compile(
    r"^(?:copyright|prawa\s+autorskie|©)\s*(?:©|\(c\)|[\x00\uf6d9])?\s*[^\n]{2,60}?(?:\b(?:19|20)\d{2}\b)?\s*\d{0,4}\s*$",
    flags=re.IGNORECASE,
)


def _is_running_header_element(
    text: str,
    page_range: tuple[int, int],
    header_refs: list[str],
    protected_headings: list[str],
) -> bool:
    """v1.7.8: najpierw tania detekcja paginy/stopki, a dopiero gdy element WYGLĄDA na paginę —
    sprawdzenie, czy nie jest chronionym tytułem z TOC. Wynik identyczny jak wcześniej, ale przy
    1500 tytułach TOC (Vivekananda) nie porównujemy każdej krótkiej linii z każdym tytułem."""
    if not _is_running_header_element_raw(text, page_range, header_refs):
        return False
    if protected_headings:
        t = re.sub(r"[\x00\uf6d9]+", " ", (text or ""))
        norm_t = _normalize_text(re.sub(r"\s+", " ", t).strip())
        for ph in protected_headings:
            if ph and _heading_match_score(norm_t, ph, ph) >= 0.65:
                return False
    return True


def _is_running_header_element_raw(
    text: str,
    page_range: tuple[int, int],
    header_refs: list[str],
) -> bool:
    t = re.sub(r"[\x00\uf6d9]+", " ", (text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    if not t or len(t) > 110:
        return False
    p_start, p_end = page_range
    if p_start <= 0:
        return False
    if re.search(r"(?:str|pag|p|s)\.\s*\d{1,4}\s*$", t, flags=re.IGNORECASE):
        return False
    norm_t = _normalize_text(t)

    # 1. Samodzielna żywa stopka/pagina (np. "Copyright © Scott Baker 2000", "Prawa autorskie © Scott Baker 2000 96")
    norm_no_pg = _normalize_text(re.sub(r"(?:^\s*\d{1,4}\s+|\s+\d{1,4}\s*$)", "", t))
    if _COPYRIGHT_LINE_RE.fullmatch(t) and len(t) <= 85:
        for ref in header_refs:
            if not ref:
                continue
            ref_toks = {w for w in ref.split() if len(w) >= 3 and w not in ("copyright", "prawa", "autorskie")}
            t_toks = set(norm_no_pg.split())
            if ref_toks and len(ref_toks & t_toks) >= min(2, len(ref_toks)):
                return True
    for ref in header_refs:
        if not ref or len(ref) < 6:
            continue
        if norm_t == ref or norm_no_pg == ref or difflib.SequenceMatcher(None, norm_no_pg, ref).ratio() >= 0.82:
            return True

    # 2. Pagina z numerem strony (z myślnikiem LUB ze spacją)
    m_lead = re.match(r"^(\d{1,4})\s*[-–—]\s*(.+)$", t)
    m_trail = re.match(r"^(.+?)\s*[-–—]\s*(\d{1,4})$", t) if not m_lead else None
    if not m_lead and not m_trail:
        m_trail = re.match(r"^(.+?)\s+(\d{1,4})$", t)
    if m_lead:
        num_str, tail = m_lead.group(1), m_lead.group(2).strip()
    elif m_trail:
        tail, num_str = m_trail.group(1).strip(), m_trail.group(2)
    else:
        return False

    if num_str.startswith("0"):
        return False
    pg_num = int(num_str)
    if not (max(1, p_start - 1) <= pg_num <= p_end + 1):
        return False
    if len(tail) < 3 or len(tail) > 95:
        return False

    norm_tail = _normalize_text(tail)
    tail_tokens = set(norm_tail.split())
    for ref in header_refs:
        if not ref:
            continue
        if difflib.SequenceMatcher(None, norm_tail, ref).ratio() >= 0.48:
            return True
        ref_tokens = set(ref.split())
        if tail_tokens and ref_tokens and (len(tail_tokens & ref_tokens) / max(1, min(len(tail_tokens), len(ref_tokens)))) >= 0.50:
            return True
    return False


def _strip_inline_running_headers_from_soup(soup: BeautifulSoup, header_refs: list[str]) -> None:
    """Usuwa sklejone z tekstem prefiksy/sufiksy żywych pagin typu 'Copyright © Scott Baker 200086Często...'."""
    if not soup or not header_refs:
        return
    from bs4 import NavigableString

    inline_pats: list[re.Pattern] = []
    for ref in header_refs:
        toks = [w for w in (ref or "").split() if len(w) >= 2]
        if len(toks) < 2:
            continue
        if toks[0].lower() == "copyright":
            rest = r"[\s©\(c\)\x00\uf6d9\.,-]*".join(re.escape(w) for w in toks[1:])
            pat = re.compile(
                rf"(?:copyright|prawa\s+autorskie)\s*(?:©|\(c\)|[\x00\uf6d9])?\s*{rest}(?:\s*\d{{1,4}})?\s*",
                flags=re.IGNORECASE,
            )
            inline_pats.append(pat)

    if not inline_pats:
        return

    skip_parents = {"script", "style", "pre", "code", "svg", "math"}
    for node in list(soup.find_all(string=True)):
        if not isinstance(node, NavigableString):
            continue
        if any((p.name or "").lower() in skip_parents for p in node.parents):
            continue
        raw = str(node)
        if not raw or ("copyright" not in raw.lower() and "prawa autorskie" not in raw.lower()):
            continue
        fixed = raw
        for pat in inline_pats:
            fixed = pat.sub(" ", fixed)
        fixed = re.sub(r"[\x00\uf6d9]+", "", fixed)
        if fixed != raw:
            node.replace_with(re.sub(r" {2,}", " ", fixed))
# _ACX_WM_INLINE_RE, strip_aquarius_artifacts_html imported from acx_core.quality.response_guard above.


def _normalize_dialogue_lists_html(html_str: str) -> str:
    """Zamienia dialogi zamienione przez Docling/Markdown na listy <ul><li> w czyste akapity <p>— ...</p>."""
    if not html_str or "<ul" not in html_str.lower():
        return html_str
    soup = BeautifulSoup(html_str, "html.parser")
    changed = False
    for ul in list(soup.find_all("ul")):
        lis = ul.find_all("li", recursive=False)
        if not lis or ul.find("a"):
            continue
        if sum(1 for li in lis if _ENUM_PREFIX_RE.match(li.get_text(" ", strip=True))) >= max(1, len(lis) // 2):
            continue  # v1.7.9: prawdziwe wyliczenia (a), (1), 1. zostają listą
        dialogue_like = 0
        for li in lis:
            txt_li = li.get_text(" ", strip=True)
            if not txt_li:
                continue
            ends_sent = bool(re.search(r'[.!?…"”»:]\s*$', txt_li))
            has_dash = bool(re.match(r"^[—–\-]", txt_li)) or (" — " in txt_li) or (" – " in txt_li)
            if (len(txt_li) >= 18 and ends_sent) or (len(txt_li) >= 12 and has_dash):
                dialogue_like += 1
        if dialogue_like / len(lis) >= 0.65:
            for li in lis:
                txt_li = li.get_text(" ", strip=True).lstrip("-–—• ")
                if not txt_li:
                    continue
                p_new = soup.new_tag("p")
                p_new.string = f"— {txt_li}"
                ul.insert_before(p_new)
            ul.decompose()
            changed = True
    return str(soup) if changed else html_str


def _normalize_dialogue_lists_file(html_path: str) -> bool:
    """Normalizuje listy dialogowe <ul><li> w pliku HTML paczki (np. po DocuTranslate) przed Korektą AI."""
    if not html_path or not os.path.exists(html_path):
        return False
    try:
        with open(html_path, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read()
        fixed = _normalize_dialogue_lists_html(raw)
        if fixed != raw:
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(fixed)
            return True
    except Exception as err:
        logger.warning("Nie udało się znormalizować list dialogowych w pliku HTML: %s", err)
    return False


# _JSON_LATEX_ESC_RE and _escape_latex_in_json_text imported from acx_core.shared.latex above.


# _extract_json_outputs_robust, _salvage_json_output, _unwrap_llm_json_response imported from acx_core.quality.response_guard above.


def _replace_image_placeholders_with_slots(soup: BeautifulSoup) -> None:
    """Zamienia pozostałości tekstu 'image' / 'image image' (w <p>, <div>, po <br> oraz gołe węzły) na sloty zdjęć."""
    from bs4 import NavigableString

    if not soup.body:
        return

    # 1. Samodzielne bloki <p>/<div>/<span> zawierające wyłącznie słowo 'image' (1 lub więcej razy)
    for tag in list(soup.body.find_all(["p", "div", "span"])):
        if tag.parent is None or tag.find(["img", "svg", "math"]) or str(tag.get("id") or "").startswith("toc-anchor-"):
            continue
        cls = tag.get("class") or []
        if "docling-image-slot" in cls:
            continue
        txt = tag.get_text(" ", strip=True)
        if txt and re.fullmatch(r"(?:image\s*)+", txt, flags=re.IGNORECASE):
            cnt = len(re.findall(r"\bimage\b", txt, flags=re.IGNORECASE))
            for _ in range(max(1, cnt)):
                tag.insert_before(soup.new_tag("div", attrs={"class": "docling-image-slot"}))
            tag.decompose()

    # 2. Gołe węzły tekstowe w <body> lub wewnątrz tagów z linią 'image' (np. po <br> lub obok podpisu)
    for node in list(soup.body.find_all(string=True)):
        if not isinstance(node, NavigableString) or node.parent is None:
            continue
        if (node.parent.name or "").lower() in ("script", "style", "pre", "code", "svg", "math"):
            continue
        raw = str(node)
        stripped = raw.strip()
        if not stripped:
            continue
        if re.fullmatch(r"(?:image\s*)+", stripped, flags=re.IGNORECASE):
            cnt = len(re.findall(r"\bimage\b", stripped, flags=re.IGNORECASE))
            parent = node.parent
            if parent.name in ("body", "section", "article", "main"):
                for _ in range(max(1, cnt)):
                    node.insert_before(soup.new_tag("div", attrs={"class": "docling-image-slot"}))
                node.extract()
            else:
                node.extract()
                for _ in range(max(1, cnt)):
                    parent.insert_after(soup.new_tag("div", attrs={"class": "docling-image-slot"}))
        elif re.search(r"(?:^|\n)\s*(?:image\s*)+(?:\n|$)", raw, flags=re.IGNORECASE):
            lines = raw.splitlines()
            kept = [ln for ln in lines if not re.fullmatch(r"\s*(?:image\s*)+\s*", ln, flags=re.IGNORECASE)]
            removed_slots = len(lines) - len(kept)
            if removed_slots > 0:
                new_txt = "\n".join(kept).strip()
                parent = node.parent
                if new_txt:
                    node.replace_with(new_txt)
                else:
                    node.extract()
                target_anchor = parent if parent.name not in ("body", "section", "article", "main") else None
                if target_anchor is not None:
                    for _ in range(removed_slots):
                        target_anchor.insert_after(soup.new_tag("div", attrs={"class": "docling-image-slot"}))


# ============================================================
# v1.7.5: CIĄGŁOŚĆ ZDAŃ NA GRANICY STRON (P1/P2) — źródło Markdown i HTML paczki
# ============================================================
# _SENT_END_CHARS, _SRC_COPYRIGHT_FOOTER_RE, strip_repeating_copyright_footers_md, _is_footnote_block imported from acx_core.quality.text_cleaner above.


def _is_dialog_list_item_md(b: str) -> bool:
    """v1.7.6: Docling zamienia kwestię dialogową '— Tekst…' w punkt listy '- Tekst…' — to nadal akapit tekstu."""
    return bool(re.match(r"^\s*[-*+]\s+\S", b)) and "\n" not in b.strip() and len(b.strip()) >= 60


def heal_split_paragraphs_md(md_text: str) -> tuple[str, int]:
    """
    P1: skleja akapity Markdown rozcięte granicą strony PRZED tłumaczeniem (Google/LLM dostaje całe zdania):
    akapit bez końcowej interpunkcji + następny akapit tekstowy od małej litery → jeden akapit.
    Grafiki <!-- image --> i stopki Copyright stojące pomiędzy: grafika ląduje za sklejonym akapitem, stopka znika.
    """
    if not md_text or "\n" not in md_text:
        return md_text, 0
    blocks = re.split(r"\n[ \t]*\n", md_text)
    out: list[str] = []
    last_txt: int | None = None
    joined = 0
    for blk in blocks:
        b = blk.strip("\n")
        if not b.strip():
            continue
        if _MD_IMAGE_BLOCK_RE.match(b):
            out.append(b)
            continue
        if _is_copyright_footer_line(b) or _is_footnote_block(b):
            out.append(b)  # stopka / przypis: nie przerywa zdania, zostanie ZA sklejonym akapitem
            continue
        is_text = (not _MD_NON_TEXT_START_RE.match(b)) or _is_dialog_list_item_md(b)
        if not is_text:
            out.append(b)
            last_txt = None
            continue
        if last_txt is not None:
            prev = out[last_txt].rstrip()
            if len(prev) >= 15 and not _text_ends_sentence(prev) and _text_starts_lowercase(b):
                if re.search(r"[^\W\d_]-$", prev):
                    merged = prev[:-1] + b.lstrip()
                else:
                    merged = prev + " " + b.lstrip()
                out[last_txt] = re.sub(r"[ \t]*\n[ \t]*", " ", merged)
                tail = [x for x in out[last_txt + 1:] if not _is_copyright_footer_line(x)]
                out = out[: last_txt + 1] + tail
                joined += 1
                continue
        out.append(b)
        last_txt = len(out) - 1
    return "\n\n".join(out), joined


_LETTER_SIG_RE = re.compile(r"^.{0,80}?[,\s]?[A-ZĄĆĘŁŃÓŚŹŻ]{2}[A-ZĄĆĘŁŃÓŚŹŻ .'’\-]{2,}\.?$")
_LETTER_DATELINE_RE = re.compile(r"^.{2,70},\s*(?:\d{1,2}\s+)?[^\W\d_]+\.?,?\s+\d{4}\s*(?:r\.)?\.?$")


def _is_letter_sig_or_dateline(t: str) -> bool:
    """v1.7.9: krótki podpis listu ('Zawsze Twój w Panu, VIVEKANANDA.') lub nagłówek z miejscem i datą
    ('SRINAGAR, 17 lipca 1898.'). Docling wstawia je czasem pomiędzy dwie połówki zdania z granicy strony."""
    t = (t or "").strip()
    if not t or len(t) > 100:
        return False
    return bool(_LETTER_SIG_RE.match(t) or _LETTER_DATELINE_RE.match(t))


def _heal_split_paragraphs_soup(root) -> int:
    """
    P1 (HTML): skleja <p> rozcięte granicą strony: <p> bez końcowej interpunkcji + następny <p> od małej litery.
    Pomiędzy mogą stać grafiki/sloty (zostają ZA sklejonym akapitem) i stopki Copyright (usuwane).
    """
    from bs4 import Comment, NavigableString, Tag

    def _movable(node) -> str:
        if isinstance(node, Comment):
            return "img" if re.fullmatch(r"\s*image\s*", str(node), flags=re.IGNORECASE) else ""
        if not isinstance(node, Tag):
            return ""
        cls = node.get("class") or []
        if node.name in ("figure", "img") or "docling-image-slot" in cls or "image-zone" in cls:
            return "img"
        if node.name == "p":
            t = node.get_text(" ", strip=True)
            if re.fullmatch(r"ACXIMGSLOT\d+END|ACXIMG\d+END", t):
                return "img"
            if node.find("img") is not None and len(t) <= 3:
                return "img"
            if _is_copyright_footer_line(t):
                return "footer"
            if _is_footnote_block(t):
                return "img"  # przypis zostaje, ale ZA sklejonym akapitem
            if _is_letter_sig_or_dateline(t):
                return "img"  # v1.7.9: podpis / data listu wstawiony przez Doclinga w środek zdania → ZA sklejonym akapitem
        return ""

    def _eligible_p(node) -> bool:
        if not isinstance(node, Tag) or node.name != "p":
            return False
        if node.get("id") or node.find(["img", "svg", "math", "table"]) is not None:
            return False
        cls = node.get("class") or []
        if any(c in cls for c in ("index-entry", "index-note", "toc-silent-anchor", "scene-break")):
            return False
        return True

    def _eligible_a(node) -> bool:
        if _eligible_p(node):
            return True
        # v1.7.6: ostatni punkt listy (kwestia dialogowa zamieniona przez Doclinga w <li>)
        if isinstance(node, Tag) and node.name == "li" and node.parent is not None and node.parent.name in ("ul", "ol"):
            return node.find_next_sibling("li") is None and node.find(["img", "table", "ul", "ol"]) is None
        return False

    joined = 0
    for p in list(root.find_all(["p", "li"])):
        if p.parent is None or not _eligible_a(p):
            continue
        while True:
            txt = p.get_text(" ", strip=True)
            if len(txt) < 15 or _text_ends_sentence(txt):
                break
            between: list = []
            nxt = p.parent.next_sibling if p.name == "li" else p.next_sibling
            cand = None
            while nxt is not None and len(between) <= 4:
                if isinstance(nxt, NavigableString) and not isinstance(nxt, Comment) and not str(nxt).strip():
                    nxt = nxt.next_sibling
                    continue
                kind = _movable(nxt)
                if kind:
                    between.append((kind, nxt))
                    nxt = nxt.next_sibling
                    continue
                if _eligible_p(nxt):
                    cand = nxt
                break
            if cand is None or not _text_starts_lowercase(cand.get_text(" ", strip=True)):
                break
            last_str = None
            for d in p.descendants:
                if isinstance(d, NavigableString) and not isinstance(d, Comment) and str(d).strip():
                    last_str = d
            sep = " "
            if last_str is not None:
                ls = str(last_str).rstrip()
                if re.search(r"[^\W\d_]-$", ls):
                    last_str.replace_with(ls[:-1])
                    sep = ""
            if sep:
                p.append(sep)
            for ch in list(cand.contents):
                p.append(ch.extract())
            cand.decompose()
            for kind, node in between:
                if kind == "footer":
                    node.extract()
            joined += 1
    return joined


def heal_split_paragraphs_html(html_fragment: str) -> tuple[str, int]:
    if not html_fragment or "<p" not in html_fragment:
        return html_fragment, 0
    soup = BeautifulSoup(html_fragment, "html.parser")
    n = _heal_split_paragraphs_soup(soup)
    return (str(soup), n) if n else (html_fragment, 0)


def _block_ends_sentence(node) -> bool:
    """P3: czy węzeł najwyższego poziomu kończy zdanie (bezpieczna granica pod-bloku korekty)."""
    name = getattr(node, "name", None)
    if name != "p":
        return True
    t = node.get_text(" ", strip=True)
    if re.fullmatch(r"ACXIMGSLOT\d+END", t or ""):
        return True
    return _text_ends_sentence(t)


def _trim_block_boundary_overlap(prev_html: str, next_html: str) -> tuple[str, bool]:
    """
    P4: AI dokończyło w bloku k zdanie lub powtórzyło ostatni akapit/punkt listy na początku bloku k+1
    (także po fallbacku między dwoma modelami, np. <p> vs <ul><li> w katalogach) → wycina duplikat z bloku k+1.
    """
    if not prev_html or not next_html:
        return next_html, False
    nsoup = BeautifulSoup(next_html, "html.parser")
    psoup = BeautifulSoup(prev_html, "html.parser")

    prev_blocks = [x for x in psoup.find_all(["p", "li"]) if x.get_text(" ", strip=True)]
    next_blocks = [x for x in nsoup.find_all(["p", "li"]) if x.get_text(" ", strip=True)]
    if not prev_blocks or not next_blocks:
        return next_html, False

    first_el = next_blocks[0]
    ftxt = first_el.get_text(" ", strip=True)
    ptxt = prev_blocks[-1].get_text(" ", strip=True)[-500:]

    # Case 1: whole leading <p> or <li> in block k+1 duplicates the tail of block k (even with uppercase/digits)
    if len(ftxt) >= 35 and len(ptxt) >= 35:
        fnorm = _normalize_text(ftxt)
        pnorm = _normalize_text(ptxt)
        f_nums = re.findall(r"\b\d{2,}\b", ftxt)
        p_nums = re.findall(r"\b\d{2,}\b", ptxt)
        same_or_no_num = (not f_nums or not p_nums or set(f_nums) & set(p_nums))
        if same_or_no_num:
            fstems = {w[:5] for w in fnorm.split() if len(w) >= 4}
            pstems = {w[:5] for w in pnorm.split() if len(w) >= 4}
            if len(fstems) >= 3 and len(pstems) >= 3:
                ov_full = len(fstems & pstems) / max(1, min(len(fstems), len(pstems)))
                seq_full = difflib.SequenceMatcher(None, fnorm[:300], pnorm[-max(300, len(fnorm) + 60):]).ratio()
                if (ov_full >= 0.65 and seq_full >= 0.45) or seq_full >= 0.68:
                    parent_ul = first_el.parent if first_el.name == "li" else None
                    first_el.decompose()
                    if parent_ul is not None and parent_ul.name in ("ul", "ol") and not parent_ul.find("li"):
                        parent_ul.decompose()
                    return str(nsoup), True

    # Case 2: original lowercase sentence continuation duplicated at the start of <p>
    first_p = nsoup.find("p")
    if first_p is None or first_p.find(True) is not None:
        return next_html, False
    ftxt_p = first_p.get_text(" ", strip=True)
    if not _text_starts_lowercase(ftxt_p):
        return next_html, False
    m = re.search(r"[.!?…](?:[\"”»])?(?:\s|$)", ftxt_p)
    if not m:
        return next_html, False
    frag = ftxt_p[: m.end()].strip()
    rest = ftxt_p[m.end():].strip()
    frag_words = [w[:5] for w in _normalize_text(frag).split() if len(w) >= 3]
    if len(frag_words) < 3:
        return next_html, False
    sents = re.split(r"(?<=[.!?…])\s+", ptxt)
    last_sent = sents[-1] if sents else ptxt
    prev_stems = {w[:5] for w in _normalize_text(last_sent).split() if len(w) >= 3}
    overlap = sum(1 for w in frag_words if w in prev_stems) / max(1, len(frag_words))
    if overlap < 0.6:
        return next_html, False
    if rest:
        first_p.string = rest
    else:
        first_p.decompose()
    return str(nsoup), True


# „dziewięciu” i „dziesięciu” różnią się dwiema literami, ale to nie literówka, tylko inna liczba
_NUMERAL_WORD_RE = re.compile(
    r"^(?:dziewi[ęeąa]|dziesi[ęeąa]|(?:jede|dwa|trzy|czter|pięt|szes|siedem|osiem)na[śs]|"
    r"(?:dwu|trzy|czter|pięć|sześć|siedem|osiem)dzie[śs]|(?:thir|four|fif|six|seven|eigh|nine)t(?:een|y))",
    re.IGNORECASE,
)


def fix_toc_title_term_misspellings(toc_translated: list[list], glossary: dict[str, str]) -> list[tuple[str, str]]:
    """
    v1.7.5 (P6): poprawia w tytułach TOC literówki terminów z glosariusza z zachowaniem końcówki fleksyjnej
    (np. 'Manikinem' → 'Manekinem', 'Przekraczanie Manikina' → 'Przekraczanie Manekina').
    Zmienia wyłącznie słowa ≥ 6 liter bardzo podobne (≥ 0.84) do słowa z aktywnego tłumaczenia glosariusza,
    o tej samej pierwszej literze i innym rdzeniu. Zwraca listę (stary tytuł, nowy tytuł).
    """
    if not toc_translated or not glossary:
        return []
    vocab: dict[str, str] = {}
    for active in glossary.values():
        for w in re.findall(r"[^\W\d_]+", active or ""):
            if len(w) >= 6 and not _NUMERAL_WORD_RE.match(w):
                vocab.setdefault(w.lower(), w)

    def _stem(w: str) -> str:
        return w[: max(4, len(w) - 3)] if len(w) > 4 else w

    def _fix_word(m) -> str:
        tw = m.group(0)
        low = tw.lower()
        if len(low) < 6 or low in vocab or _NUMERAL_WORD_RE.match(low):
            return tw
        for vw in vocab:
            if low[0] != vw[0] or low.startswith(_stem(vw)) or vw.startswith(_stem(low)):
                continue
            cut = low[: len(vw)]
            if len(cut) != len(vw):
                continue
            if difflib.SequenceMatcher(None, cut, vw).ratio() >= 0.84:
                new_core = vw.upper() if tw.isupper() else (vw[0].upper() + vw[1:] if tw[0].isupper() else vw)
                return new_core + tw[len(vw):]
        return tw

    changes: list[tuple[str, str]] = []
    for item in toc_translated:
        if not isinstance(item, list) or len(item) < 2 or not isinstance(item[1], str):
            continue
        old_t = item[1]
        new_t = re.sub(r"[^\W\d_]+", _fix_word, old_t)
        if new_t != old_t:
            item[1] = new_t
            changes.append((old_t, new_t))
    return changes


# =========================================================================
# v1.7.9: porządkowanie akapitów paczki (listy-cytaty, numery stron PDF, rozdzielony cudzysłów)
# =========================================================================
# _unwrap_single_item_quote_lists, _strip_trailing_page_numbers imported from acx_core.quality.text_cleaner above.


def _fix_dangling_open_quotes(root) -> int:
    """Akapit kończący się samotnym '„': po znaku końca zdania → '„' przenoszony na początek następnego akapitu
    (zamiast myślnika dialogu); bez interpunkcji przed nim → oba akapity są sklejane."""
    if root is None:
        return 0
    n = 0
    paras = [p for p in root.find_all("p") if p.parent is not None]
    for i, p in enumerate(paras[:-1]):
        if p.parent is None:
            continue
        txt = p.get_text("", strip=False).rstrip()
        if not txt.endswith("„") or len(txt) < 3:
            continue
        nxt = paras[i + 1]
        if nxt.parent is None:
            continue
        strings = [s for s in p.find_all(string=True) if s.strip()]
        if not strings or not str(strings[-1]).rstrip().endswith("„"):
            continue
        last = strings[-1]
        last.replace_with(str(last).rstrip()[:-1].rstrip())
        body_before = p.get_text("", strip=True)
        n_strings = [s for s in nxt.find_all(string=True) if s.strip()]
        if re.search(r"[.!?…]$", body_before):
            if n_strings:
                first = n_strings[0]
                first_txt = re.sub(r"^\s*[—–-]\s*", "", str(first))
                if not first_txt.lstrip().startswith(("„", "“", '"')):
                    first.replace_with("„" + first_txt.lstrip())
        else:
            if n_strings:
                first = n_strings[0]
                first.replace_with(re.sub(r"^\s*[—–-]\s*", "", str(first)).lstrip())
            p.append(" „")
            for c in list(nxt.contents):
                p.append(c.extract())
            nxt.decompose()
        n += 1
    return n


def clean_and_convert_chunk(
    raw_html_text: str,
    page_range: tuple[int, int] = (0, 0),
    header_refs: list[str] | None = None,
    protected_headings: list[str] | None = None,
) -> str:
    soup = BeautifulSoup(raw_html_text, "html.parser")
    body_text = soup.body.get_text() if soup.body else raw_html_text

    if '"output":' in body_text:
        preserved_imgs = [str(img) for img in soup.find_all("img")]

        # 1. Tryb in-place dla pojedynczych tagów z JSON (zachowuje prefix ORAZ suffix spoza JSON!)
        if soup.body:
            replaced_any = False
            for tag in list(soup.body.find_all(["p", "pre", "div", "code"])):
                if tag.parent is None:
                    continue
                t_txt = tag.get_text()
                if '"output":' not in t_txt:
                    continue
                if tag.name == "div" and any(
                    ch.name in ("p", "h1", "h2", "h3", "h4", "li") and '"output":' not in ch.get_text()
                    for ch in tag.find_all(["p", "h1", "h2", "h3", "h4", "li"])
                ):
                    continue
                parts_in = _extract_json_outputs_robust(t_txt)
                if parts_in:
                    m_first = re.search(r'\[\s*\{|\{\s*"(?:id|output|input|index|text)"', t_txt)
                    prefix_plain = t_txt[:m_first.start()].strip() if m_first else ""
                    last_arr = t_txt.rfind("}]")
                    last_obj = t_txt.rfind("}")
                    if last_arr != -1 and last_arr + 1 >= last_obj:
                        suffix_plain = t_txt[last_arr + 2:].strip()
                    elif last_obj != -1:
                        suffix_plain = t_txt[last_obj + 1:].strip()
                    else:
                        suffix_plain = ""
                    md_seg_parts = (
                        ([prefix_plain] if len(prefix_plain) >= 3 else [])
                        + parts_in
                        + ([suffix_plain] if len(suffix_plain) >= 3 and '"output":' not in suffix_plain else [])
                    )
                    md_seg = "\n\n".join(md_seg_parts).replace("```", "")
                    md_seg = re.sub(
                        r"<!--\s*image\s*-->",
                        '\n\n<div class="docling-image-slot"></div>\n\n',
                        md_seg,
                        flags=re.IGNORECASE,
                    )
                    md_seg = re.sub(r"\n{3,}", "\n\n", md_seg).strip()
                    frag = BeautifulSoup(runtime._markdown_to_html(md_seg), "html.parser")
                    tag.replace_with(frag)
                    replaced_any = True
            if replaced_any:
                body_text = soup.body.get_text()

        # 2. Bezpieczny fallback dla JSON-a rozbitego na sąsiednie tagi — NIE kasuje zwykłych akapitów!
        if '"output":' in body_text and soup.body:
            children = list(soup.body.children)
            new_body_parts: list[str] = []
            json_buf: list[str] = []
            in_json_run = False

            def _flush_json_buf():
                if not json_buf:
                    return
                joined = "\n".join(json_buf)
                extracted = _extract_json_outputs_robust(joined)
                if extracted:
                    md_j = "\n\n".join(extracted).replace("```", "")
                    md_j = re.sub(
                        r"<!--\s*image\s*-->",
                        '\n\n<div class="docling-image-slot"></div>\n\n',
                        md_j,
                        flags=re.IGNORECASE,
                    )
                    new_body_parts.append(runtime._markdown_to_html(re.sub(r"\n{3,}", "\n\n", md_j).strip()))
                else:
                    new_body_parts.append(f"<p>{html_lib.escape(joined)}</p>")
                json_buf.clear()

            for ch in children:
                ch_str = str(ch)
                ch_txt = ch.get_text(" ", strip=True) if hasattr(ch, "get_text") else str(ch).strip()
                if not ch_txt:
                    if not in_json_run:
                        new_body_parts.append(ch_str)
                    continue
                looks_json = (
                    '"output":' in ch_txt
                    or '"input":' in ch_txt
                    or bool(re.match(r'^\s*(?:\[\s*\{|\{\s*"|"\s*:\s*"|\}\s*,?\s*\]?$)', ch_txt))
                )
                if looks_json:
                    in_json_run = True
                    json_buf.append(ch_txt)
                    if ch_txt.rstrip().endswith(("}]", "}")):
                        _flush_json_buf()
                        in_json_run = False
                elif in_json_run:
                    json_buf.append(ch_txt)
                    if ch_txt.rstrip().endswith(("}]", "}")):
                        _flush_json_buf()
                        in_json_run = False
                else:
                    new_body_parts.append(ch_str)
            _flush_json_buf()

            rebuilt = "\n".join(new_body_parts)
            if preserved_imgs and "docling-image-slot" in rebuilt:
                for p_img in preserved_imgs:
                    rebuilt = rebuilt.replace('<div class="docling-image-slot"></div>', p_img, 1)
            soup = BeautifulSoup(f"<html><body>{rebuilt}</body></html>", "html.parser")

    if soup.body:
        _replace_image_placeholders_with_slots(soup)
        for p_tag in list(soup.body.find_all("p")):
            if p_tag.parent is None:
                continue
            txt_p = p_tag.get_text(strip=True)
            if (
                txt_p.isdigit()
                or re.fullmatch(r"[\[\(]?\s*strona_\d+_(?:img_\d+|schemat)\.png[^\]\)]*[\]\)]?", txt_p, flags=re.IGNORECASE)
            ):
                p_tag.decompose()
        if header_refs and page_range[0] > 0:
            prot = protected_headings or []
            for tag in list(soup.body.find_all(["p", "h1", "h2", "h3", "h4"])):
                if tag.find("img"):
                    continue
                if _is_running_header_element(tag.get_text(" ", strip=True), page_range, header_refs, prot):
                    tag.decompose()
            _strip_inline_running_headers_from_soup(soup.body, header_refs)
        # v1.7.5 (P1): sklejanie akapitów rozciętych granicą strony / stopką (także przy --rebuild)
        try:
            _heal_split_paragraphs_soup(soup.body)
            _merge_restarted_paragraphs_soup(soup.body)  # v1.7.6 (T3)
        except Exception:
            logger.debug("Healing split paragraphs failed", exc_info=True)
        try:
            _unwrap_single_item_quote_lists(soup.body)  # v1.7.9 (T1)
        except Exception:
            logger.debug("Unwrapping single-item quote lists failed", exc_info=True)
        for ul in list(soup.body.find_all("ul")):
            lis = ul.find_all("li", recursive=False)
            if not lis or ul.find("a"):
                continue
            # v1.7.9: prawdziwe wyliczenia (a), (1), 1., a) zostają listą — bez myślnika dialogu
            if sum(1 for li in lis if _ENUM_PREFIX_RE.match(li.get_text(" ", strip=True))) >= max(1, len(lis) // 2):
                continue
            dialogue_like = sum(
                1 for li in lis
                if len(li.get_text(" ", strip=True)) >= 25
                and re.search(r'[.!?…"”»]\s*$', li.get_text(" ", strip=True))
            )
            if dialogue_like / len(lis) >= 0.70:
                for li in lis:
                    p_new = soup.new_tag("p")
                    txt_li = li.get_text(" ", strip=True).lstrip("-–—• ")
                    p_new.string = f"— {txt_li}"
                    ul.insert_before(p_new)
                ul.decompose()
        try:
            _fix_dangling_open_quotes(soup.body)  # v1.7.9 (T3)
            _strip_trailing_page_numbers(soup.body, page_range)  # v1.7.9 (T2)
        except Exception:
            logger.debug("Fixing dangling quotes / trailing page numbers failed", exc_info=True)
        body_html = soup.body.decode_contents()
        body_html = re.sub(
            r"<!--\s*image\s*-->",
            '<div class="docling-image-slot"></div>',
            body_html,
            flags=re.IGNORECASE,
        )
        return runtime.clean_spurious_latex_quotes(strip_aquarius_artifacts_html(body_html))

    return runtime.clean_spurious_latex_quotes(strip_aquarius_artifacts_html(raw_html_text))



_SENT_BOUNDARY_RE = re.compile(r"[.!?…][\"”»’)]*\s+|\n\n")


def _snap_excerpt_start(src: str, pos: int, max_back: int = 400) -> int:
    """T1: początek wycinka źródła cofnięty do początku zdania/akapitu (nigdy w pół zdania)."""
    if pos <= 0:
        return 0
    lo = max(0, pos - max_back)
    best = -1
    for m in _SENT_BOUNDARY_RE.finditer(src, lo, pos):
        best = m.end()
    return best if best >= 0 else lo if lo == 0 else pos


def _snap_excerpt_end(src: str, pos: int, max_fwd: int = 500) -> int:
    """T1: koniec wycinka źródła przesunięty do końca zdania (nigdy w pół zdania)."""
    if pos >= len(src):
        return len(src)
    m = _SENT_BOUNDARY_RE.search(src, pos, min(len(src), pos + max_fwd))
    return m.end() if m else min(len(src), pos + max_fwd)


def _p_word_stems(txt: str) -> list[str]:
    return [w[:4] for w in re.findall(r"[^\W\d_]{2,}", (txt or "").lower())]


def _merge_restarted_pair(a_txt: str, b_txt: str) -> tuple[str | None, str]:
    """
    T3: rozpoznaje parę akapitów, w której B zaczyna od nowa zdanie, którym urwał się A
    (np. 'jego wątroba była głęboko zmieniona. Inna chmura… pokrywała dużą' ¶ 'Głęboko zmieniony. Kolejna chmura…').
    Zwraca (scalony_tekst, tryb) albo (None, '').
    """
    a_words = a_txt.split()
    if len(a_words) < 4 or not b_txt:
        return None, ""
    b_st = _p_word_stems(b_txt)
    if len(b_st) < 4:
        return None, ""
    a_ends = _text_ends_sentence(a_txt)
    a_st_all = _p_word_stems(a_txt)
    # 1) cały A to (prawie) początek B — A jest zbędnym, wcześniejszym duplikatem
    # v1.7.9d: ochrona kolejnych pozycji spisu treści / list (np. „Глава LVI … Часть I” vs „Часть II”):
    # nigdy nie usuwaj A, jeśli A i B różnią się numeracją arabską/rzymską albo B nie jest wyraźnie dłuższe od A.
    if len(a_st_all) >= 6:
        nums_a = re.findall(r"\b(?:\d+|[IVXLCDM]{1,6})\b", a_txt)
        nums_b = re.findall(r"\b(?:\d+|[IVXLCDM]{1,6})\b", b_txt)
        diff_series_num = bool(nums_a and nums_b and nums_a != nums_b)
        b_longer_ok = (
            (len(b_st) >= len(a_st_all) + 5 and len(b_txt) >= int(len(a_txt) * 1.25))
            if a_ends
            else (len(b_txt) >= int(len(a_txt) * 1.05))
        )
        if not diff_series_num and b_longer_ok:
            head = b_st[: len(a_st_all) + 3]
            sm = difflib.SequenceMatcher(None, a_st_all, head, autojunk=False)
            if sum(bl.size for bl in sm.get_matching_blocks()) / len(a_st_all) >= (0.80 if a_ends else 0.65):
                return b_txt, "drop_a"
    if a_ends:
        return None, ""
    # 2) ogon A pokrywa się z początkiem B — przytnij A przed powtórzeniem i dołącz B
    word_stems = [(_p_word_stems(w) or [""])[0] for w in a_words]
    best_i = None
    for i in range(max(1, len(a_words) - 60), len(a_words) - 4):
        seg = [x for x in word_stems[i:] if x]
        if len(seg) < 5:
            continue
        head = b_st[: len(seg) + 3]
        sm = difflib.SequenceMatcher(None, seg, head, autojunk=False)
        if sum(bl.size for bl in sm.get_matching_blocks()) / len(seg) >= 0.60 and seg[0] in b_st[:5]:
            best_i = i
            break
    if best_i is None:
        return None, ""
    keep = " ".join(a_words[:best_i]).rstrip()
    if keep and _text_ends_sentence(keep):
        return keep, "trim_a"  # A kończy się pełnym zdaniem przed powtórzeniem — B zostaje osobnym akapitem
    b_join = b_txt.lstrip(" –—-")
    if keep and not _text_ends_sentence(keep) and b_join[:1].isupper() and not b_join[:2].isupper():
        b_join = b_join[:1].lower() + b_join[1:]
    return (keep + " " + b_join).strip(), "merge_tail"


def _merge_restarted_paragraphs_soup(root) -> int:
    """T3: scala/usuwa akapity 'zaczęte od nowa' wewnątrz jednego dokumentu (paczki lub sekcji)."""
    n = 0
    for a in list(root.find_all("p")):
        if a.parent is None or a.get("id") or a.find(True) is not None:
            continue
        b = a.find_next_sibling()
        if b is None or b.name != "p" or b.get("id") or b.find(True) is not None:
            continue
        merged, mode = _merge_restarted_pair(a.get_text(" ", strip=True), b.get_text(" ", strip=True))
        if merged is None:
            continue
        if mode == "trim_a":
            a.string = merged
        else:
            b.string = merged
            a.decompose()
        n += 1
    return n


def merge_restarted_paragraphs_across_sections(chunk_sections: list[str]) -> tuple[list[str], int]:
    """T3: to samo na styku sąsiednich paczek (ostatni <p> sekcji N + pierwszy <p> sekcji N+1)."""
    out = list(chunk_sections)
    total = 0
    for i in range(len(out) - 1):
        if "<p" not in out[i] or "<p" not in out[i + 1]:
            continue
        sa = BeautifulSoup(out[i], "html.parser")
        sb = BeautifulSoup(out[i + 1], "html.parser")
        pa = [x for x in sa.find_all("p") if x.get_text(strip=True)]
        pb = [x for x in sb.find_all("p") if x.get_text(strip=True)]
        if not pa or not pb:
            continue
        a, b = pa[-1], pb[0]
        if a.get("id") or b.get("id") or a.find(True) is not None or b.find(True) is not None:
            continue
        a_txt, b_txt = a.get_text(" ", strip=True), b.get_text(" ", strip=True)
        merged, mode = _merge_restarted_pair(a_txt, b_txt)
        if merged is None and not _text_ends_sentence(a_txt) and _text_starts_lowercase(b_txt) and len(a_txt) >= 15:
            merged, mode = a_txt + " " + b_txt, "join_lower"
        if merged is None:
            continue
        a.string = merged
        if mode != "trim_a":
            b.decompose()
        out[i], out[i + 1] = str(sa), str(sb)
        total += 1
    return out, total


