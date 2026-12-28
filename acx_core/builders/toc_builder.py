"""Table of Contents builder: numbering, front/back-matter handling, HTML nav and fallback TOC."""

from __future__ import annotations

import html as html_lib
import re
from bs4 import BeautifulSoup

from acx_core.shared.html_utils import (
    _clean_toc_title,
    _heading_match_score,
    _normalize_text,
    _strip_existing_toc_number,
    _strip_leading_chapter_num,
)


_TOC_HEADER_RE = re.compile(
    r"\b(table of contents|contents|spis treści|spis rozdziałów|inhalt|inhaltsverzeichnis|sommaire|"
    r"table des matières|sumário|índice|indice|содержание|оглавление|obsah|cuprins|"
    r"tartalomjegyzék|içindekiler|зміст|目录|目次|목차)\b",
    flags=re.IGNORECASE,
)
_INDEX_TOC_ALIAS_RE = re.compile(
    r"^(?:indeks|index|indice|índice|indeks\s+treści|spis\s+rozdziałów)$",
    flags=re.IGNORECASE,
)
_TOC_SPECIAL_TARGETS = ("cover-page", "glossary-appendix")
_GLUED_TRAILING_TOC_HDR_RE = re.compile(
    r"(\s+(?:table of contents|contents|spis treści|spis rozdziałów|inhalt|inhaltsverzeichnis|sommaire|"
    r"table des matières|sumário|índice|indice|содержание|оглавление|obsah|cuprins|目录|目次|목차)\s*:?\s*)$",
    flags=re.IGNORECASE,
)


def _is_toc_entry_line(line: str, max_page: int = 2500, allow_single_space: bool = False) -> bool:
    """Rozpoznaje wiersz Spisu treści kończący się numerem strony (kropki, wielokrotne spacje lub pojedyncza spacja)."""
    ln = (line or "").strip()
    if len(ln) < 4 or len(ln) > 150:
        return False
    low = ln.lower()
    if low.startswith(("copyright", "prawa autorskie", "©")):
        return False
    # v1.7.9b: także „pág.15” (akcent, bez spacji), „pg. 7”, „стр. 5”
    if re.search(r"(?:[\.\s\-–—]{2,}|(?:\b|(?<=\W))(?:p[aá]gs?|pg|str|p|s|стр|с)\.\s*)(\d{1,4})\s*$", ln, flags=re.IGNORECASE):
        m_num = re.search(r"(\d{1,4})\s*$", ln)
        if m_num:
            num = int(m_num.group(1))
            if 1 <= num <= max(max_page + 50, 999) and not (1900 <= num <= 2099 and max_page < 1500):
                return True
    if allow_single_space:
        m_sp = re.match(r"^(.+?\S)\s+(\d{1,4})\s*$", ln)
        if m_sp:
            head, num_s = m_sp.group(1).strip(), m_sp.group(2)
            if len(head) >= 3 and re.search(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż\u0400-\u04FF\u4e00-\u9fff]", head):
                if not re.search(r"[.!?]\s*$", head):
                    num = int(num_s)
                    if 1 <= num <= max(max_page + 50, 999) and not (1900 <= num <= 2099 and max_page < 1500):
                        return True
    return False


_FRONT_MATTER_RE = re.compile(
    r"^(?:przedmowa|wstęp|słowo\s+wstępne|wprowadzenie|prolog|od\s+autora|od\s+wydawcy|"
    r"preface|foreword|introduction|prologue|prefácio|introdução|prólogo|"
    r"przed\s+nowymi\s+czasami|zaproszenie\s+do\s+dobra|o\s+książce|nota\s+wydawcy|(?:spis|lista|wykaz)\s+ilustracji|"
    r"publisher'?s\s+note|list\s+of\s+illustrations|"
    r"предисловие|введение|вступление|пролог|примечание\s+издател\w*|от\s+издател\w*|от\s+автора|список\s+иллюстраций|"
    r"前言|序言|引言|导言|出版说明|插图目录|まえがき|序文|머리말|서문|"
    r"vorwort|einleitung|préface|avant-propos|introducción|prefacio|prólogo|nota\s+del\s+editor)\b",
    flags=re.IGNORECASE,
)


# _strip_existing_toc_number imported from acx_core.shared.html_utils above.


def _capitalize_toc_title(title: str) -> str:
    t = (title or "").strip()
    return (t[0].upper() + t[1:]) if t else t


_ORIG_CHAPTER_LINE_RE = re.compile(
    r"^(?:(?:cap[ií]tulo|chapter|rozdzia[łl]|kapitel|chapitre|capitolo|глава)\s+)?(\d(?:\s?\d){0,2}|[IVXLC]{1,7})\.?$",
    flags=re.IGNORECASE,
)


def _roman_to_int(s: str) -> int:
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    s = s.upper()
    total = 0
    for i, ch in enumerate(s):
        v = vals.get(ch, 0)
        total += -v if i + 1 < len(s) and vals.get(s[i + 1], 0) > v else v
    return total


def _orig_line_number(ln: str) -> int | None:
    """Samodzielna liczba w linii ('14', '1 0' rozbite przez pypdf, 'CAPÍTULO 14', 'XIV') → int."""
    m = _ORIG_CHAPTER_LINE_RE.match((ln or "").strip())
    if not m:
        return None
    tok = re.sub(r"\s+", "", m.group(1))
    num = int(tok) if tok.isdigit() else _roman_to_int(tok)
    return num if 0 < num < 400 else None


def _page_top_numbers(reader, page_idx: int, max_lines: int = 4) -> list[int]:
    """Liczby z samodzielnych linii na górze strony (po żywej paginie)."""
    try:
        lines = [ln.strip() for ln in (reader.pages[page_idx].extract_text() or "").splitlines() if ln.strip()]
    except Exception:
        return []
    out: list[int] = []
    for ln in lines[:max_lines]:
        n = _orig_line_number(ln)
        if n is not None:
            out.append(n)
    return out


# ---------------------------------------------------------------------------
# v1.7.9b: ETAP 4.5 — KONTROLA SPISU TREŚCI (przed złożeniem książki)
# Jürgenson: spis treści w oryginale miał 5 stron (47 rozdziałów), program odczytał 1 stronę → zakładki
# tylko do rozdziału 11, a Bramka/Analizator raportowały „12/12 OK”. Do tego drukowany spis podawał złe strony
# (rozdz. 7: „pág.42”, naprawdę str. 32) → nagłówek wstawiony w środek rozdziału 10.
# ---------------------------------------------------------------------------
_TOC_CHAPTER_NUM_RE = re.compile(
    r"(?:cap[ií]tulo|chapter|rozdzia[łl]|kapitel|chapitre|capitolo|глава|часть)\s*(\d{1,3})\b|^\s*(\d{1,3})\s*[\.\)\-–—:]",
    flags=re.IGNORECASE,
)


def _toc_entry_chapter_num(title: str) -> int | None:
    m = _TOC_CHAPTER_NUM_RE.search((title or "").strip())
    if not m:
        return None
    try:
        return int(m.group(1) or m.group(2))
    except Exception:
        return None


_OWN_NUM_RE = re.compile(r"^\s*(\d{1,3})\s*(?:[-–—.:)]\s*|\s+)(?=[^\W\d_(])(.+)$")
_SECTION_NUM_RE = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3})+)\.?\s+(?=[^\W\d_(])(.+)$")
_INLINE_CHAP_RE = re.compile(r"^\s*(\d{1,3})\s*[-–—]\s*(\S.{1,90})$")
_SRC_HEADS_CACHE: dict[str, list[dict]] = {}


def _own_chapter_num(title: str) -> tuple[int, str] | None:
    """'48 EDUKACJA…', '11-ZACZNIJMY…', '7. Tytuł' → (numer, tytuł). Nie łapie numeracji '2.1. …'."""
    m = _OWN_NUM_RE.match((title or "").strip())
    if not m:
        return None
    try:
        n = int(m.group(1))
    except Exception:
        return None
    rest = m.group(2).strip()
    if not rest or len(rest) < 2:
        return None
    return n, rest


_ROMAN_HEAD_RE = re.compile(r"^\s*[IVXLC]{1,7}\.(?:\s+\S|\s*$)")  # v1.8.1: „I. Skandal w Bohemii”, „XII. Krzywizna”


def _titles_have_own_numbers(titles: list[str]) -> bool:
    cand = [t for t in titles if t and len(t.strip()) >= 2]
    if len(cand) < 3:
        return False
    n_own = sum(1 for t in cand if _own_chapter_num(_clean_toc_title(t))
                or _CHAPTER_WORD_NUM_RE.match(_strip_existing_toc_number(_clean_toc_title(t)) or _clean_toc_title(t))
                or _ROMAN_HEAD_RE.match(_strip_existing_toc_number(_clean_toc_title(t)) or _clean_toc_title(t)))
    return n_own >= 2 and n_own / len(cand) >= 0.4


_CHAPTER_WORD_NUM_RE = re.compile(
    # v1.7.9zo: także „Ćwiczenia VIII”, „Exercises X”, „Lekcja 3”, „Tom II” — własny numer książki (Calculus: 2.10.1. Ćwiczenia VIII)
    r"^\s*(?:rozdzia[łl]|chapter|cap[ií]tulo|kapitel|chapitre|capitolo|глава|część|part|parte|"
    r"ćwiczeni[ae]|ćwiczenie|zadani[ae]|exercises?|lekcja|lesson|sekcja|section|tom|volume|księga|book|"
    r"dodatek|appendix|aneks|упражнени[ея]|урок)\s+(?:\d{1,3}|[IVXLC]{1,7})\b",
    flags=re.IGNORECASE,
)


def _upper_ratio(txt: str) -> float:
    letters = [c for c in txt if c.isalpha()]
    return (sum(1 for c in letters if c.isupper()) / len(letters)) if letters else 0.0



def apply_toc_numbering(
    toc_translated: list[list],
    book_titles: list[str] | None = None,
    orig_numbers: dict[int, int] | None = None,
) -> list[list]:
    """Nadaje spójną hierarchiczną numerację (1., 2., 2.1.) wpisom TOC — pomija nienumerowane przedmowy i wymusza wielką literę."""
    if not toc_translated:
        return []
    norm_book_titles = [
        _strip_leading_chapter_num(_normalize_text(bt))
        for bt in (book_titles or [])
        if bt and len(_normalize_text(bt)) >= 3
    ]
    # v1.7.9c: tytuły mają już własne numery rozdziałów („48 EDUKACJA…”, „11-ZACZNIJMY…”) → ujednolić je
    # („48. Edukacja…”) zamiast doklejać numerację wielopoziomową („1.50. 48 …”, „2.1.1. …”).
    if not orig_numbers and _titles_have_own_numbers([it[1] for it in toc_translated]):
        own_lvls = [max(1, min(int(it[0]), 4)) for it in toc_translated
                    if _own_chapter_num(_clean_toc_title(it[1])) or _CHAPTER_WORD_NUM_RE.match(_clean_toc_title(it[1]))]
        own_lvl = max(set(own_lvls), key=own_lvls.count) if own_lvls else 2
        out_own: list[list] = []
        for item in toc_translated:
            raw_tr = _clean_toc_title(item[1])
            # v1.7.9zo: wpis z poprzedniej sesji mógł mieć już numerację programu („2.10.1. Ćwiczenia VIII”)
            if re.match(r"^\s*\d+(?:\.\d+)+\.\s+", raw_tr):
                raw_tr = _strip_existing_toc_number(raw_tr) or raw_tr
            orig_title = item[3] if len(item) > 3 else raw_tr
            own = _own_chapter_num(raw_tr)
            if own:
                out_own.append([own_lvl, f"{own[0]}. {_capitalize_toc_title(own[1])}", item[2], orig_title, raw_tr])
            elif _CHAPTER_WORD_NUM_RE.match(raw_tr) or _ROMAN_HEAD_RE.match(raw_tr):
                # v1.7.9zo: „Rozdział IX” / „Ćwiczenia VIII” zostają na SWOIM poziomie spisu (bez spłaszczania)
                out_own.append([max(1, min(int(item[0]), 4)), _capitalize_toc_title(raw_tr), item[2], orig_title, raw_tr])
            else:
                out_own.append([max(1, min(int(item[0]), 4)), _capitalize_toc_title(raw_tr), item[2], orig_title, raw_tr])
        return out_own
    counters = [0, 0, 0, 0]
    numbered: list[list] = []
    use_orig = bool(orig_numbers)
    parent_has_num = False
    for item_i, item in enumerate(toc_translated):
        lvl = max(1, min(int(item[0]), 4))
        raw_tr = _clean_toc_title(item[1])
        orig_page = item[2]
        orig_title = item[3] if len(item) > 3 else raw_tr
        clean_base = _capitalize_toc_title(_strip_existing_toc_number(raw_tr) or raw_tr)

        # v1.7.6: numery z oryginału (np. przedmowa bez numeru, '14 Proteção' → '14. Ochrona')
        if use_orig:
            if lvl == 1:
                n_orig = orig_numbers.get(item_i)
                if n_orig is None:
                    parent_has_num = False
                    numbered.append([lvl, clean_base, orig_page, orig_title, raw_tr])
                    continue
                parent_has_num = True
                counters = [n_orig, 0, 0, 0]
                if _ORIG_CHAPTER_LINE_RE.match(clean_base) or _ROMAN_HEAD_RE.match(clean_base) \
                        or re.match(r"^(?:rozdzia[łl]|chapter|cap[ií]tulo|kapitel)\s+(?:\d|[IVXLC]{1,7}\b)", clean_base, flags=re.IGNORECASE):
                    numbered.append([lvl, clean_base, orig_page, orig_title, raw_tr])  # 'ROZDZIAŁ 1' — numer już jest w tytule
                else:
                    numbered.append([lvl, f"{n_orig}. {clean_base}", orig_page, orig_title, raw_tr])
                continue
            if not parent_has_num:
                numbered.append([lvl, clean_base, orig_page, orig_title, raw_tr])
                continue

        if lvl == 1 and counters[0] == 0:
            is_title_preface = any(
                _heading_match_score(_normalize_text(clean_base), bt, _normalize_text(orig_title)) >= 0.78
                or _heading_match_score(_normalize_text(orig_title), bt, bt) >= 0.78
                for bt in norm_book_titles
            )
            if is_title_preface:  # a part named like the book, with chapters of its own and further parts after it
                rest = [int(it[0]) for it in toc_translated[item_i + 1:]]
                is_title_preface = not (rest and rest[0] > 1 and 1 in rest)
            if _FRONT_MATTER_RE.search(clean_base) or is_title_preface:
                numbered.append([lvl, clean_base, orig_page, orig_title, raw_tr])
                continue

        # Preserve explicit multi-level section numbers like "1.4 Pomiary" without prepending "1. 1.4 Pomiary"
        m_sec = _SECTION_NUM_RE.match(raw_tr)
        if m_sec and not use_orig:
            sec_num, sec_rest = m_sec.group(1), _capitalize_toc_title(m_sec.group(2))
            numbered.append([lvl, f"{sec_num} {sec_rest}", orig_page, orig_title, raw_tr])
            continue

        counters[lvl - 1] += 1
        for k in range(lvl, 4):
            counters[k] = 0
        for k in range(lvl - 1):
            if counters[k] == 0:
                counters[k] = 1
        prefix = ".".join(str(counters[k]) for k in range(lvl)) + "."
        final_title = f"{prefix} {clean_base}"
        numbered.append([lvl, final_title, orig_page, orig_title, raw_tr])
    return numbered


def _add_heading_class(tag, cls_name: str = "toc-synced-heading"):
    existing = tag.get("class") or []
    if isinstance(existing, str):
        existing = existing.split()
    if cls_name not in existing:
        existing.append(cls_name)
    tag["class"] = existing



def build_html_toc(
    toc_translated: list[list],
    chunk_page_ranges: dict[int, tuple[int, int]],
    start_page: int,
    matched_anchors: dict[int, str],
    toc_heading: str,
    appendix_title: str = "",
) -> tuple[str, list[tuple[int, str, str]]]:
    items_html = []
    toc_meta: list[tuple[int, str, str]] = []
    sorted_chunks = sorted(chunk_page_ranges.items())

    for toc_idx, item in enumerate(toc_translated):
        level, title, orig_page = item[0], _clean_toc_title(item[1]), item[2]
        target_id = matched_anchors.get(toc_idx)

        if not target_id:
            if orig_page <= 1 and start_page == 1:
                target_id = "cover-page"
            else:
                for idx, (p_start, p_end) in sorted_chunks:
                    if p_start <= orig_page <= p_end:
                        target_id = f"chunk-{idx}"
                        break
        if not target_id and sorted_chunks:
            target_id = f"chunk-{sorted_chunks[-1][0]}"

        if target_id:
            lvl_clamped = max(1, min(int(level), 4))
            safe_title = html_lib.escape(title)
            items_html.append(f'<li class="toc-level-{lvl_clamped}"><a href="#{target_id}">{safe_title}</a></li>')
            toc_meta.append((lvl_clamped, title, target_id))

    if appendix_title:
        safe_app = html_lib.escape(appendix_title)
        items_html.append(f'<li class="toc-level-1"><a href="#glossary-appendix">{safe_app}</a></li>')
        toc_meta.append((1, appendix_title, "glossary-appendix"))

    if not items_html:
        return "", []

    nav_html = (
        '<nav id="toc-page" class="toc-page">\n'
        f'    <h1 class="toc-main-title">{html_lib.escape(toc_heading)}</h1>\n'
        '    <ul class="toc-list">\n'
        + "\n".join(f"        {li}" for li in items_html)
        + "\n    </ul>\n</nav>\n"
    )
    return nav_html, toc_meta


def _render_toc_nav_html(toc_meta: list[tuple[int, str, str]], toc_heading: str) -> str:
    """Renderuje <nav id="toc-page"> 1:1 w formacie build_html_toc() na podstawie (już uporządkowanego) toc_meta."""
    if not toc_meta:
        return ""
    items_html = []
    for lvl, title, target_id in toc_meta:
        lvl_clamped = max(1, min(int(lvl), 4))
        items_html.append(f'<li class="toc-level-{lvl_clamped}"><a href="#{target_id}">{html_lib.escape(title)}</a></li>')
    return (
        '<nav id="toc-page" class="toc-page">\n'
        f'    <h1 class="toc-main-title">{html_lib.escape(toc_heading)}</h1>\n'
        '    <ul class="toc-list">\n'
        + "\n".join(f"        {li}" for li in items_html)
        + "\n    </ul>\n</nav>\n"
    )



_FALLBACK_TOC_JUNK_HEADING_RE = re.compile(
    r"^(?:odpowied[źz]|rozwi[ąa]zanie|przyk[łl]adowe\s+rozwi[ąa]zanie|wskaz[óo]wka|podpowied[źz]|"
    r"sprawd[źz]\s+sw[óo]j\s+post[ęe]p|answer|solution|sample\s+solution|hint|check\s+your\s+learning|"
    r"respuesta|soluci[óo]n|r[ée]ponse|l[öo]sung|antwort|ответ|решение|"
    r"ostrze[żz]enie|uwaga|przestroga|wskaz[óo]wki|warning|caution|note|important|tip|danger|"
    r"poprawki|errata|corrections|lista|list|wykaz)\s*(?:\d+[a-z]?)?\s*[.:;!]?\s*$",
    flags=re.IGNORECASE,
)
_FALLBACK_ERRATA_LINE_RE = re.compile(
    r"^(?:strona|page|pag\.?|p\.|s\.)\s*\d{1,4}\s*[,;:\s]\s*l\.",
    flags=re.IGNORECASE,
)
_FALLBACK_MAJOR_CHAPTER_RE = re.compile(
    r"^(?:rozdzia[łl]|chapter|cap[ií]tulo|kapitel|chapitre|capitolo|глава|"
    r"cz[ęe][śs][ćc]|ksi[ęe]ga|tom|part|book|volume|dodatek|appendix|aneks)\b",
    flags=re.IGNORECASE,
)
_FALLBACK_PART_HEADING_RE = re.compile(
    r"^(?:cz[ęe][śs][ćc]|ksi[ęe]ga|tom|akt|part|book|volume|section|teil|partie|parte|часть|книга)\s+"
    r"(?:[IVXLCDM]+|\d{1,3}|[a-ząćęłńóśźż]+)\b",
    flags=re.IGNORECASE,
)


def build_fallback_toc_from_html(
    body_parts: list[str],
    toc_heading: str,
    appendix_title: str = "",
    number_toc: bool = False,
    running_headers: set[str] | None = None,
) -> tuple[list[str], str, list[tuple[int, str, str]]]:
    updated_parts = []
    items_html = []
    toc_meta: list[tuple[int, str, str]] = []
    counter = 0
    num_c = [0, 0]
    own_mode = False
    _all_h_clean: list[str] = []
    for part in body_parts:
        if 'id="glossary-appendix"' in part:
            continue
        _all_h_clean += [
            html_lib.unescape(" ".join(re.sub(r"<[^>]+>", " ", m).split()))
            for m in re.findall(r"<h[12][^>]*>(.*?)</h[12]>", part, flags=re.S)
        ]
    if number_toc:
        own_mode = _titles_have_own_numbers(_all_h_clean)

    # v1.8.1: książka bez <h1> — <h2> to rozdziały (numeracja 1., 2., 3. zamiast 1.1., 1.2. bez rozdziału 1)
    _has_h1 = any(re.search(r"<h1\b", part) for part in body_parts if 'id="glossary-appendix"' not in part)
    # When there are no <h1> tags and many <h2> tags mixing ALL-CAPS/CHAPTER headings with Title-case subheadings,
    # promote only major/ALL-CAPS headings to level 1 and demote ordinary subheadings to level 2.
    _valid_h2 = [
        t for t in _all_h_clean
        if 3 <= len(t) <= 140 and not _FALLBACK_TOC_JUNK_HEADING_RE.match(t.strip())
    ]
    _use_caps_hierarchy = (
        not _has_h1
        and len(_valid_h2) >= 10
        and any(_FALLBACK_MAJOR_CHAPTER_RE.match(t) or (_upper_ratio(t) >= 0.85 and len(t) >= 5) for t in _valid_h2)
        and any(not _FALLBACK_MAJOR_CHAPTER_RE.match(t) and _upper_ratio(t) < 0.65 for t in _valid_h2)
    )
    _rh_norms = {_normalize_text(r) for r in (running_headers or ()) if r and len(_normalize_text(r)) >= 3}
    _seen_toc_norms: list[str] = []
    for part in body_parts:
        soup = BeautifulSoup(part, "html.parser")
        if soup.find("section", id="glossary-appendix"):
            updated_parts.append(part)
            continue
        # v1.8.1: tytuł rozcięty na dwa nagłówki („KIM BYŁ WIKTOR” + „SCHAUBERGER?”) → jeden
        for h_a in list(soup.find_all(["h1", "h2"])):
            if getattr(h_a, "decomposed", False) or h_a.parent is None:
                continue
            h_b = h_a.find_next_sibling()
            if h_b is None or h_b.name != h_a.name:
                continue
            ta, tb = h_a.get_text(" ", strip=True), h_b.get_text(" ", strip=True)
            if (ta and tb and len(ta) + len(tb) <= 90 and not re.search(r"[.!?:;]$", ta)
                    and _upper_ratio(ta) >= 0.8 and _upper_ratio(tb) >= 0.8 and len(tb.split()) <= 4
                    and not _CHAPTER_WORD_NUM_RE.match(tb) and not _own_chapter_num(tb)
                    and not _FALLBACK_TOC_JUNK_HEADING_RE.match(ta) and not _FALLBACK_TOC_JUNK_HEADING_RE.match(tb)):
                h_a.append(" ")
                for ch in list(h_b.contents):
                    h_a.append(ch.extract())
                h_b.decompose()
        # Jeśli rozdział jest zapisany jako zwykły <p> (np. '<p>Rozdział 2Poznawanie swojego chi</p>'), promuj go na <h2>
        if not soup.find(["h1", "h2"]):
            for p_cand in list(soup.find_all("p")):
                if p_cand.find(["img", "svg", "math"]):
                    continue
                raw_pt = p_cand.get_text(" ", strip=True)
                m_chap = re.match(
                    r"^((?:Rozdział|Chapter|Capítulo|Kapitel|Chapitre|Глава)\s+\d{1,3})(?:\s*[:\-–—.]\s*|\s+|(?=[A-ZĄĆĘŁŃÓŚŹŻ]))(.*)$",
                    raw_pt,
                    flags=re.IGNORECASE,
                )
                if not m_chap:
                    continue
                chap_lbl = m_chap.group(1).strip()
                chap_rest = m_chap.group(2).strip()
                if re.fullmatch(r"\d{1,4}", chap_rest):
                    continue
                if len(raw_pt) <= 115 and not raw_pt.endswith((".", "!", "?")):
                    new_h = soup.new_tag("h2")
                    new_h.string = f"{chap_lbl}: {chap_rest}" if chap_rest else chap_lbl
                    p_cand.replace_with(new_h)
        for tag in soup.find_all(["h1", "h2"]):
            text = _clean_toc_title(tag.get_text(" ", strip=True))
            if len(text) < 3 or len(text) > 140:
                continue
            if _TOC_HEADER_RE.fullmatch(text.strip(" .:;-–—")):
                continue
            if _FALLBACK_TOC_JUNK_HEADING_RE.match(text.strip()):
                continue
            if _FALLBACK_ERRATA_LINE_RE.match(text.strip()):
                continue
            if re.search(r"(?:str|pag|p|s)\.\s*\d{1,4}\s*$", text, flags=re.IGNORECASE):
                continue
            _norm_h = _normalize_text(text)
            if _rh_norms and _norm_h in _rh_norms:
                continue
            # Skip immediate/near duplicate fallback TOC entries (e.g. "Wodorosty" repeated as box header)
            if _norm_h and _seen_toc_norms and _norm_h in _seen_toc_norms[-5:]:
                continue
            if _norm_h:
                _seen_toc_norms.append(_norm_h)
            counter += 1
            anchor_id = f"auto-toc-{counter}"
            tag["id"] = anchor_id
            is_part = bool(_FALLBACK_PART_HEADING_RE.match(text))
            if is_part or tag.name == "h1":
                lvl = 1
            elif _use_caps_hierarchy:
                is_major = bool(_FALLBACK_MAJOR_CHAPTER_RE.match(text)) or (_upper_ratio(text) >= 0.85 and len(text) >= 5)
                lvl = 1 if is_major else 2
            else:
                lvl = 1 if not _has_h1 else 2
            display_txt = text
            if number_toc and own_mode:
                own = _own_chapter_num(text)
                display_txt = f"{own[0]}. {_capitalize_toc_title(own[1])}" if own else text
                tag.string = display_txt
            elif number_toc:
                clean_base = _strip_existing_toc_number(text) or text
                if lvl == 1 and num_c[0] == 0 and _FRONT_MATTER_RE.search(clean_base):
                    display_txt = clean_base  # v1.8.1: przedmowa / nota wydawcy / spis ilustracji bez numeru
                elif lvl == 1:
                    num_c[0] += 1
                    num_c[1] = 0
                    display_txt = f"{num_c[0]}. {clean_base}"
                else:
                    if num_c[0] == 0:
                        num_c[0] = 1
                    num_c[1] += 1
                    display_txt = f"{num_c[0]}.{num_c[1]}. {clean_base}"
                tag.string = display_txt
            _add_heading_class(tag)
            safe_title = html_lib.escape(display_txt)
            items_html.append(f'<li class="toc-level-{lvl}"><a href="#{anchor_id}">{safe_title}</a></li>')
            toc_meta.append((lvl, display_txt, anchor_id))
        updated_parts.append(str(soup))

    if appendix_title:
        safe_app = html_lib.escape(appendix_title)
        items_html.append(f'<li class="toc-level-1"><a href="#glossary-appendix">{safe_app}</a></li>')
        toc_meta.append((1, appendix_title, "glossary-appendix"))

    if not items_html:
        return body_parts, "", []

    nav_html = (
        '<nav id="toc-page" class="toc-page">\n'
        f'    <h1 class="toc-main-title">{html_lib.escape(toc_heading)}</h1>\n'
        '    <ul class="toc-list">\n'
        + "\n".join(f"        {li}" for li in items_html)
        + "\n    </ul>\n</nav>\n"
    )
    return updated_parts, nav_html, toc_meta
