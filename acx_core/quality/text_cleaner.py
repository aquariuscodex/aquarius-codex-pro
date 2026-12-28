"""HTML/Markdown text cleaners: running headers, copyright footers, dedupe, prose-wall split and literal newlines."""

from __future__ import annotations

import difflib
import re
from bs4 import BeautifulSoup, Comment, NavigableString

from acx_core.shared.html_utils import (
    _are_distinct_numbered_or_titled_items,
    _heading_match_score,
    _normalize_text,
    _strip_running_header_digits,
)


def _vis(tag) -> str:
    return re.sub(r"\s+", " ", tag.get_text(" ", strip=True)).strip()


def deduplicate_adjacent_paragraphs(chunk_sections: list[str]) -> tuple[list[str], int]:
    """Usuwa zdublowane bloki (1–12 sąsiednich akapitów i powtórzone nagłówki), zachowując pełniejszą i lepiej zakotwiczoną wersję."""
    soups: list[BeautifulSoup | None] = []
    # (sec_idx, tag, norm, stems, raw_len, ends_clean, starts_clean, has_anchor, is_heading, raw_txt)
    items: list[tuple[int, object, str, set[str], int, bool, bool, bool, bool, str]] = []

    for sec_idx, sec in enumerate(chunk_sections):
        if 'class="colophon-box' in sec or 'id="glossary-appendix"' in sec:
            soups.append(None)
            continue
        sp = BeautifulSoup(sec, "html.parser")
        soups.append(sp)
        for tag in sp.find_all(["h1", "h2", "h3", "h4", "p"]):
            if "index-entry" in (tag.get("class") or []) or tag.find(["img", "svg", "math"]):
                continue
            raw_txt = tag.get_text(" ", strip=True)
            norm = _normalize_text(raw_txt)
            is_h = tag.name in ("h1", "h2", "h3", "h4") or (
                len(raw_txt) <= 85 and bool(re.match(r"^\d{1,3}[\.\s\-–—]+[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]", raw_txt))
            )
            if len(norm) < (4 if is_h else 32):
                continue
            stems = {w[:5] for w in norm.split() if len(w) >= 4}
            ends_clean = bool(re.search(r'[.!?…"”»\)\]]\s*$', raw_txt)) and not raw_txt.endswith(("...", "…"))
            starts_clean = not bool(re.match(r"^[a-ząćęłńóśźż]{2,}", raw_txt))
            has_anchor = str(tag.get("id") or "").startswith("toc-anchor-")
            items.append((sec_idx, tag, norm, stems, len(raw_txt), ends_clean, starts_clean, has_anchor, is_h, raw_txt))

    n = len(items)
    if n < 2:
        return chunk_sections, 0

    def _has_substantive_between(a_idx: int, b_idx: int) -> bool:
        """True when non-empty structural content (list, table, figure, blockquote, math) separates two tags in DOM."""
        if items[a_idx][0] != items[b_idx][0]:
            return False
        tag_a, tag_b = items[a_idx][1], items[b_idx][1]
        cur = tag_a.next_element
        steps = 0
        while cur is not None and cur is not tag_b and steps < 400:
            steps += 1
            cname = getattr(cur, "name", None)
            if cname in ("ul", "ol", "li", "table", "figure", "img", "blockquote", "pre"):
                if cname in ("img", "figure") or cur.get_text(" ", strip=True):
                    return True
            cur = cur.next_element
        return False

    def _headings_differ_by_key_word(na: str, nb: str) -> bool:
        """Protect distinct section titles sharing a common template (e.g. 'strefy umiarkowanej' vs 'strefy tropikalnej')."""
        wa = [w for w in na.split() if len(w) >= 4]
        wb = [w for w in nb.split() if len(w) >= 4]
        if not wa or not wb or len(wa) != len(wb) or len(wa) < 2:
            return False
        diffs = [(x, y) for x, y in zip(wa, wb) if x[:4] != y[:4]]
        return len(diffs) >= 1 and len(diffs) < len(wa)

    def _sim_single(a_idx: int, b_idx: int) -> tuple[float, float]:
        na, sa = items[a_idx][2], items[a_idx][3]
        nb, sb = items[b_idx][2], items[b_idx][3]
        if items[a_idx][8] or items[b_idx][8]:
            if items[a_idx][8] and items[b_idx][8] and _headings_differ_by_key_word(na, nb):
                return 0.0, 0.0
            sc = _heading_match_score(na, nb, nb)
            return sc, sc
        if _are_distinct_numbered_or_titled_items(items[a_idx][9], items[b_idx][9]):
            return 0.0, 0.0
        if min(len(na), len(nb)) / max(1, max(len(na), len(nb))) < 0.45:
            return 0.0, 0.0
        jacc = (len(sa & sb) / max(1, len(sa | sb))) if (sa and sb) else 0.0
        if jacc < 0.24:
            return jacc, 0.0
        ratio = difflib.SequenceMatcher(None, na[:600], nb[:600]).ratio()
        return jacc, ratio

    def _block_score(indices: list[int]) -> tuple[int, int, int, int]:
        anchors = sum(1 for x in indices if items[x][7])
        clean_starts = sum(1 for x in indices if items[x][6])
        clean_ends = sum(1 for x in indices if items[x][5])
        total_len = sum(items[x][4] for x in indices)
        return (anchors, clean_starts, clean_ends, total_len)

    to_remove: set[int] = set()
    dirty_secs: set[int] = set()

    def _mark_drop(indices: list[int]):
        for idx_d in indices:
            to_remove.add(idx_d)
            dirty_secs.add(items[idx_d][0])

    i = 0
    while i < n - 1:
        if i in to_remove:
            i += 1
            continue

        # 1. Szukanie powtórzonych bloków wieloakapitowych (rozmiar 2..12)
        matched_multi = False
        for k in range(2, min(13, (n - i) // 2 + 1)):
            j = i + k
            if j >= n or j in to_remove:
                continue
            jacc_first, ratio_first = _sim_single(i, j)
            if jacc_first < 0.28 and ratio_first < 0.48:
                continue

            idxs_a = [x for x in range(i, j) if x not in to_remove]
            norm_a = " ".join(items[x][2] for x in idxs_a)
            if len(norm_a) < 150:
                continue
            stems_a = set().union(*(items[x][3] for x in idxs_a))

            best_b: list[int] | None = None
            best_m_score = 0.0
            for m_len in (k, max(2, k - 1), min(n - j, k + 1)):
                if j + m_len > n:
                    continue
                idxs_b = [x for x in range(j, j + m_len) if x not in to_remove]
                if len(idxs_b) < 2:
                    continue
                norm_b = " ".join(items[x][2] for x in idxs_b)
                if len(norm_b) < 150:
                    continue
                if min(len(norm_a), len(norm_b)) / max(1, max(len(norm_a), len(norm_b))) < 0.58:
                    continue
                stems_b = set().union(*(items[x][3] for x in idxs_b))
                jacc_blk = len(stems_a & stems_b) / max(1, len(stems_a | stems_b))
                if jacc_blk < 0.36:
                    continue
                seq_blk = difflib.SequenceMatcher(None, norm_a[:1200], norm_b[:1200]).ratio()
                if (jacc_blk >= 0.42 and seq_blk >= 0.46) or seq_blk >= 0.60:
                    comb = 0.5 * jacc_blk + 0.5 * seq_blk
                    if comb > best_m_score:
                        best_m_score = comb
                        best_b = idxs_b

            if best_b is not None:
                drop_blk = idxs_a if _block_score(best_b) >= _block_score(idxs_a) else best_b
                _mark_drop(drop_blk)
                i = best_b[-1] + 1
                matched_multi = True
                break

        if matched_multi:
            continue

        # 2. Pojedynczy sąsiadujący dubel (akapit >= 80 zn. lub zdublowany nagłówek)
        if (i + 1) not in to_remove and not _has_substantive_between(i, i + 1):
            jacc_1, ratio_1 = _sim_single(i, i + 1)
            both_short_hdr = (items[i][8] or items[i + 1][8]) and max(items[i][4], items[i + 1][4]) <= 120
            is_single_dup = (
                (both_short_hdr and ratio_1 >= 0.80)
                or (min(len(items[i][2]), len(items[i + 1][2])) >= 80 and (ratio_1 >= 0.64 or (jacc_1 >= 0.48 and ratio_1 >= 0.52)))
            )
            if is_single_dup:
                drop_one = [i] if _block_score([i + 1]) >= _block_score([i]) else [i + 1]
                _mark_drop(drop_one)
                i += 2
                continue

        i += 1

    if not to_remove:
        return chunk_sections, 0

    for idx_d in to_remove:
        items[idx_d][1].decompose()

    out_sections = [
        (str(soups[s_i]) if (s_i in dirty_secs and soups[s_i] is not None) else sec)
        for s_i, sec in enumerate(chunk_sections)
    ]
    return out_sections, len(to_remove)


_SENT_END_CHARS = (
    '.', '!', '?', '…', ':', ';', '"', '”', '»', ')', ']', "'", '’', '“',
    '。', '！', '？', '．', '」', '』', '》', '】', '）', '״', '।', '॥', '؟', '؛', '۔', 'ฯ', 'ๆ',
)
_SRC_COPYRIGHT_FOOTER_RE = re.compile(
    r"^\W*(?:copyright|prawa\s+autorskie|©|\(c\)).{0,90}?\b(?:1[89]|20)\d{2}\b[\W\d]{0,8}$",
    flags=re.IGNORECASE,
)
_MD_IMAGE_BLOCK_RE = re.compile(r"^\s*(?:<!--\s*image\s*-->|\[\[IMG:[^\]]+\]\]|ACXIMG\d+END)\s*$", flags=re.IGNORECASE)
_MD_NON_TEXT_START_RE = re.compile(r"^\s*(?:#{1,6}\s|[-*+]\s|\d{1,3}[\.\)]\s|\||>|```|\$\$|<)")


def _text_ends_sentence(txt: str) -> bool:
    t = (txt or "").rstrip()
    return (not t) or t.endswith(_SENT_END_CHARS)


def _text_starts_lowercase(txt: str) -> bool:
    t = (txt or "").lstrip(" \t​ „\"'«(—–-")
    return bool(t) and t[0].isalpha() and t[0].islower()


def _is_copyright_footer_line(line: str) -> bool:
    t = (line or "").strip()
    return 0 < len(t) <= 120 and bool(_SRC_COPYRIGHT_FOOTER_RE.match(t))


def strip_repeating_copyright_footers_md(md_text: str, running_headers: set[str] | None = None) -> tuple[str, int]:
    """
    P2: usuwa ze źródła stopki stron typu 'Copyright Scott Baker 2000' (żywa pagina BEZ myślnika i numeru strony).
    Bezpiecznik: linia znika tylko, gdy powtarza się w paczce ≥ 2 razy albo jest znaną żywą paginą —
    jednorazowa nota copyright na stronie redakcyjnej zostaje.
    """
    if not md_text:
        return md_text, 0
    rh = running_headers or set()
    lines = md_text.splitlines()
    counts: dict[str, int] = {}
    for ln in lines:
        st = re.sub(r"^#+\s*", "", ln).strip()
        if _is_copyright_footer_line(st):
            key = _normalize_text(_strip_running_header_digits(st))
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return md_text, 0
    removed = 0
    kept: list[str] = []
    for ln in lines:
        st = re.sub(r"^#+\s*", "", ln).strip()
        if _is_copyright_footer_line(st):
            key = _normalize_text(_strip_running_header_digits(st))
            if counts.get(key, 0) >= 2 or key in rh:
                removed += 1
                continue
        kept.append(ln)
    return "\n".join(kept), removed


_FOOTNOTE_HINT_RE = re.compile(
    r"\b(?:Vide|Veja|Ver|See|Cf\.?|Patrz|Zob\.?|Nota|Note|Notatka|N\.\s?[TAEd]\.?|autor\w*|author|Ibid\.?|ibidem|op\.\s?cit)\b",
    flags=re.IGNORECASE,
)


def _is_footnote_block(txt: str) -> bool:
    """v1.7.6: przypis z dołu strony (np. '1 Vide „MISSIONÁRIOS DA LUZ” — Nota do Autor espiritual.') lub sam numer przypisu."""
    t = re.sub(r"</?sup>", "", (txt or "")).strip()
    if not t:
        return False
    if re.fullmatch(r"\[?\d{1,3}\]?", t):
        return True
    if len(t) > 320:
        return False
    starts_num = bool(re.match(r"^\s*(?:\[\d{1,3}\]|\d{1,3})\s*\S", t))
    starts_hint = bool(re.match(r"^\s*(?:Vide|Veja|See|Cf\.?|Patrz|Zob\.?)\b", t, flags=re.IGNORECASE))
    return (starts_num or starts_hint) and bool(_FOOTNOTE_HINT_RE.search(t))


_ENUM_PREFIX_RE = re.compile(r"^\s*(?:\(\s*[0-9a-zA-Z]{1,4}\s*\)|[0-9a-zA-Z]{1,3}[.)])\s")
_MONTH_YEAR_WORDS = {
    "stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "wrzesnia",
    "października", "pazdziernika", "listopada", "grudnia", "styczeń", "luty", "marzec", "kwiecień", "maj",
    "czerwiec", "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
    "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "rok", "roku", "r", "year", "anno", "ad", "a.d", "n.e", "p.n.e", "str", "s", "p", "pp", "page", "strona", "nr", "no",
}


def _unwrap_single_item_quote_lists(root) -> int:
    """Jednoelementowa lista <ul><li> z długim tekstem bez wyliczenia (a), (1), 1., a) → zwykły akapit.
    Docling robi tak z wciętych cytatów (Gita, Upaniszady); prawdziwe listy zostają bez zmian."""
    if root is None:
        return 0
    n = 0
    for ul in list(root.find_all("ul")):
        if ul.parent is None:
            continue
        lis = ul.find_all("li", recursive=False)
        if len(lis) != 1 or ul.find(["a", "img", "table", "ul", "ol", "h1", "h2", "h3", "h4"]):
            continue
        txt_li = lis[0].get_text(" ", strip=True)
        if len(txt_li) < 60 or _ENUM_PREFIX_RE.match(txt_li):
            continue
        p_new = BeautifulSoup("", "html.parser").new_tag("p")
        for c in list(lis[0].contents):
            p_new.append(c.extract())
        ul.replace_with(p_new)
        n += 1
    return n


def _strip_trailing_page_numbers(root, page_range: tuple[int, int]) -> int:
    """Numer strony PDF doklejony na końcu akapitu ('…cicha. 2099', '…dzieci, 1445', '…Pumpkin 2039').
    Usuwa liczbę TYLKO, gdy mieści się w zakresie stron tej paczki (±5) i nie stoi po miesiącu / 'rok(u)'."""
    if root is None or not page_range or page_range[0] <= 0:
        return 0
    lo, hi = page_range[0] - 5, page_range[1] + 5
    n = 0
    for tag in root.find_all(["p", "li", "blockquote"]):
        if tag.find(["p", "li"]):
            continue
        strings = [s for s in tag.find_all(string=True) if s.strip()]
        if not strings:
            continue
        last = strings[-1]
        m = re.search(r"(^|[\s,.;:!?)\]”\"»])(\d{1,4})\s*$", str(last))
        if not m:
            continue
        num = int(m.group(2))
        if not (lo <= num <= hi):
            continue
        before = tag.get_text(" ", strip=True)[: -len(m.group(2))].rstrip()
        if len(before) < 15:
            continue  # sam numer / krótka etykieta — nie ruszamy
        prev_word = re.sub(r"[^\wąćęłńóśźż.]", "", (before.split() or [""])[-1].lower()).rstrip(".")
        if prev_word in _MONTH_YEAR_WORDS or prev_word.isdigit():
            continue
        new_txt = str(last)[: m.start(2)].rstrip()
        last.replace_with(new_txt)
        n += 1
    return n


# v1.7.9zl: żywe paginy z numerem strony w środku akapitu („…kosztowi KRZYWIZNA KRZYWYCH 117 1 tony węgla”)
_RH_UP = "A-ZĄĆĘŁŃÓŚŹŻÀ-ÖØ-ÞА-ЯЁ"
_RH_PHRASE = rf"[{_RH_UP}][{_RH_UP}0-9 ,.:;'’\-–]{{3,70}}[{_RH_UP}]"
_RH_AFTER_RE = re.compile(rf"(?<![\w{_RH_UP}])({_RH_PHRASE})\s+(\d{{1,4}})(?![\d.,]\d)")
_RH_BEFORE_RE = re.compile(rf"(?<![\w.,])(\d{{1,4}})\s+({_RH_PHRASE})(?![\w])")
_RH_STOP = re.compile(r"^(?:ROZDZIA|CHAPTER|CZĘŚ|PART|TOM\b|VOLUME|ĆWICZEN|EXERCIS|ZADANI|STR|RYS|FIG|TABEL|TABLE|ODPOWIEDZ|ANSWER|SEKCJ|SECTION|LEKCJ|LESSON|KSIĘG|BOOK|ARTYKU|PARAGRAF|§)", re.I)


def _rh_ok_phrase(ph: str) -> bool:
    ph = re.sub(r"\s+", " ", ph).strip(" ,.:;-–")
    words = [w for w in ph.split() if re.search(r"[^\W\d_]", w)]
    if len(words) < 2 or len(ph) < 8 or _RH_STOP.match(ph):
        return False
    return not re.search(r"[a-ząćęłńóśźżа-яё]", ph)


def strip_inline_running_headers(sections: list[str]) -> tuple[list[str], int]:
    """v1.7.9zl: usuwa żywe paginy („TYTUŁ ROZDZIAŁU 117” / „118 TYTUŁ KSIĄŻKI”), które trafiły w środek akapitów.
    Paginą jest fraza WIELKIMI LITERAMI występująca w treści z ≥2 różnymi numerami stron. Nagłówki h1–h6 bez zmian."""
    seen: dict[str, set[str]] = {}
    for sec in sections:
        txt = re.sub(r"(?is)<h[1-6]\b.*?</h[1-6]>", " ", sec)
        txt = re.sub(r"<[^>]+>", " ", txt)
        for m in _RH_AFTER_RE.finditer(txt):
            ph = re.sub(r"\s+", " ", m.group(1)).strip(" ,.:;-–")
            if _rh_ok_phrase(ph):
                seen.setdefault(ph, set()).add(m.group(2))
        for m in _RH_BEFORE_RE.finditer(txt):
            ph = re.sub(r"\s+", " ", m.group(2)).strip(" ,.:;-–")
            if _rh_ok_phrase(ph):
                seen.setdefault(ph, set()).add(m.group(1))
    # v1.7.9zn: pagina przetłumaczona małymi literami na początku akapitu („znajdowanie pól przez całkowanie 207 Czasami…”)
    _rx_lead = re.compile(r"<p\b[^>]*>\s*([a-ząćęłńóśźż][a-ząćęłńóśźż ,\-–]{5,70}?)\s+(\d{1,4})\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ])")
    for sec in sections:
        for m in _rx_lead.finditer(sec):
            ph = re.sub(r"\s+", " ", m.group(1)).strip(" ,-–")
            if len(ph.split()) >= 2:
                seen.setdefault(ph.upper(), set()).add(m.group(2))
    heads = sorted((ph for ph, nums in seen.items() if len(nums) >= 2), key=len, reverse=True)
    if not heads:
        return sections, 0
    alt = "|".join(re.escape(h).replace(r"\ ", r"\s+") for h in heads)
    rx_after = re.compile(rf"(?<![\w])(?:{alt})\s+\d{{1,4}}(?![\d.,]\d)(?=\s|$|[^\w])", flags=re.IGNORECASE)
    rx_before = re.compile(rf"(?<![\w.,])\d{{1,4}}\s+(?:{alt})(?![\w])")
    n = 0
    out: list[str] = []
    for sec in sections:
        parts = re.split(r"(<[^>]+>)", sec)
        in_head = 0
        for i, seg in enumerate(parts):
            if seg.startswith("<"):
                if re.match(r"<h[1-6]\b", seg, flags=re.I):
                    in_head += 1
                elif re.match(r"</h[1-6]\s*>", seg, flags=re.I):
                    in_head = max(0, in_head - 1)
                continue
            if in_head or not seg.strip():
                continue
            new, k1 = rx_after.subn(" ", seg)
            new, k2 = rx_before.subn(" ", new)
            if k1 or k2:
                n += k1 + k2
                new = re.sub(r"[ \t]{2,}", " ", new)
                parts[i] = new
        out.append("".join(parts))
    return out, n


_WALL_SPLIT_RE = re.compile(r"([.!?…:][\"”»’)\]​‌‍⁠﻿]*)(\s+)(?=[„\"«(]?[A-ZĄĆĘŁŃÓŚŹŻÀ-ÖØ-ÞА-ЯЁ0-9])")
_NOTE_NUM_RE = re.compile(r"(?:^|(?<=[.!?)\]”\"»​‌‍⁠﻿]))\s*(\d{1,3})\s+(?=\S)")


def split_prose_walls(chunk_sections: list[str], max_len: int = 2200) -> tuple[list[str], int]:
    """v1.8.1: akapit-kolos (> max_len znaków) dzielony na akapity:
    • lista przypisów sklejona w jeden akapit („153 6 Die Wasserwirtschaft… 7 Schauberger nie wierzył…”) — po
      kolejnych numerach przypisów (≥ 4 z rzędu), numer strony przed pierwszym przypisem znika;
    • zwykła proza — na granicach zdań co ~600–1100 znaków, najchętniej przed cytatem („…”) i po dwukropku.
    Dzielony jest wyłącznie tekst bezpośrednio w akapicie — znaczniki (kursywa, linki, przypisy) zostają w całości."""
    from bs4 import NavigableString, Comment
    n_new = 0
    out: list[str] = []
    for sec in chunk_sections:
        if len(sec) < max_len:
            out.append(sec)
            continue
        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for p in list(soup.find_all("p")):
            if p.find_parent(("li", "blockquote", "table", "nav", "pre")) is not None:
                continue
            if len(_vis(p)) <= max_len:
                continue
            # pozycje w bezpośrednich tekstach akapitu: (indeks dziecka, offset, pozycja globalna)
            kids = list(p.contents)
            g = 0
            notes: list[tuple[int, int, int, int]] = []   # (num, kid, off, gpos)
            sents: list[tuple[int, int, int, bool]] = []  # (kid, off, gpos, preferowany)
            for k_i, ch in enumerate(kids):
                if isinstance(ch, NavigableString) and not isinstance(ch, Comment):
                    t = str(ch)
                    for m in _NOTE_NUM_RE.finditer(t):
                        notes.append((int(m.group(1)), k_i, m.start(1), g + m.start(1)))
                    for m in _WALL_SPLIT_RE.finditer(t):
                        nxt_c = t[m.end():m.end() + 1]
                        pref = m.group(1).startswith(":") or nxt_c in "„\"«" or m.group(1)[-1:] in "”\"»"
                        sents.append((k_i, m.end(), g + m.end(), pref))
                    g += len(t)
                else:
                    g += len(ch.get_text()) if hasattr(ch, "get_text") else 0
            total = g
            cuts: list[tuple[int, int]] = []
            drop_first = False
            # 1) przypisy: najdłuższy ciąg kolejnych numerów
            best: list = []
            for i0 in range(len(notes)):
                chain = [notes[i0]]
                for nt in notes[i0 + 1:]:
                    if nt[0] == chain[-1][0] + 1:
                        chain.append(nt)
                if len(chain) > len(best):
                    best = chain
            if len(best) >= 4 and kids and isinstance(kids[0], NavigableString):
                # „153 6 Die Wasserwirtschaft…” — numer strony tuż przed pierwszym przypisem
                m0 = re.match(r"\s*\d{1,4}\s+(\d{1,3})\s+(?=\S)", str(kids[0]))
                if m0 and int(m0.group(1)) == best[0][0] - 1 and best[0][1] != 0 or (m0 and int(m0.group(1)) == best[0][0] - 1 and best[0][2] > m0.start(1)):
                    best.insert(0, (int(m0.group(1)), 0, m0.start(1), m0.start(1)))
            if len(best) >= 4:
                cuts = [(nt[1], nt[2]) for nt in best]
                first_kid = kids[best[0][1]]
                prefix = (str(first_kid)[:best[0][2]] if best[0][1] == 0 else None)
                if prefix is not None and re.fullmatch(r"\s*\d{1,4}\s*", prefix or " "):
                    drop_first = True
            else:
                last = 0
                for k_i, off, gp, pref in sents:
                    span = gp - last
                    if total - gp < 350:
                        break
                    if (pref and span >= 600) or span >= 1100:
                        cuts.append((k_i, off))
                        last = gp
            if not cuts:
                continue
            cut_set: dict[int, list[int]] = {}
            for k_i, off in cuts:
                cut_set.setdefault(k_i, []).append(off)
            groups: list[list] = [[]]
            for k_i, ch in enumerate(kids):
                if k_i in cut_set:
                    t = str(ch)
                    prev = 0
                    for off in sorted(set(cut_set[k_i])):
                        piece = t[prev:off]
                        if piece:
                            groups[-1].append(NavigableString(piece.rstrip() if piece.strip() else piece))
                        groups.append([])
                        prev = off
                    rest = t[prev:].lstrip()
                    if rest:
                        groups[-1].append(NavigableString(rest))
                    ch.extract()
                else:
                    groups[-1].append(ch.extract())
            if drop_first and groups and all(isinstance(x, NavigableString) for x in groups[0]):
                zw = "".join(re.findall("[​‌‍⁠﻿]", "".join(str(x) for x in groups[0])))
                groups = groups[1:]
                if zw and groups:
                    groups[0].insert(0, NavigableString(zw))
            groups = [gr for gr in groups if "".join(str(x) if isinstance(x, NavigableString) else x.get_text() for x in gr).strip()
                      or any(not isinstance(x, NavigableString) for x in gr)]
            if len(groups) < 2:
                for gr in groups:
                    for x in gr:
                        p.append(x)
                continue
            for x in groups[0]:
                p.append(x)
            anchor = p
            for gr in groups[1:]:
                np_ = soup.new_tag("p")
                for k_a, v_a in p.attrs.items():
                    if k_a != "id":
                        np_[k_a] = v_a
                for x in gr:
                    np_.append(x)
                anchor.insert_after(np_)
                anchor = np_
            n_new += len(groups) - 1
            changed = True
        out.append(str(soup) if changed else sec)
    return out, n_new


_SENT_END_RE = re.compile("[.!?…。！？]+[”\"»’)\\]​‌‍⁠﻿]*(?=\\s|$)")
_ZW_ANY_RE = re.compile("[​‌‍⁠﻿]")


def _sentence_spans(txt: str) -> list[tuple[int, int]]:
    spans = []
    start = 0
    for m in _SENT_END_RE.finditer(txt):
        if txt[start:m.end()].strip():
            spans.append((start, m.end()))
        start = m.end()
    if txt[start:].strip():
        spans.append((start, len(txt)))
    return spans


_LIST_MARK_RE = re.compile(r"^[\s\u200b-\u200d\u2060\ufeff]*(?:[•·▪◦●○■□–—\-*]|\d{1,3}[.)]|[a-z][.)])\s")


def _word_swaps(na: str, nb: str) -> int:
    """Liczba słów zamienionych na INNE słowo przy tej samej długości zdania (odmiana tego samego słowa się nie liczy);
    -1 gdy zdania mają różną liczbę słów."""
    ta, tb = na.split(), nb.split()
    if len(ta) != len(tb):
        return -1
    return sum(1 for x, y in zip(ta, tb) if x != y and difflib.SequenceMatcher(None, x, y).ratio() < 0.75)


def _sent_similar(a: str, b: str, list_items: bool = False) -> bool:
    na = _normalize_text(_ZW_ANY_RE.sub("", a))
    nb = _normalize_text(_ZW_ANY_RE.sub("", b))
    if len(na) < 30 or len(nb) < 30:
        return False
    # v1.8.1: kolejne wiersze obliczeń/tabel („Trzecie różniczkowanie… 60x²” / „Czwarte… 120x”) to nie duble:
    # inne liczby = inne zdania; zdanie złożone głównie z cyfr i symboli nie jest porównywane
    if sorted(re.findall(r"\d+", na)) != sorted(re.findall(r"\d+", nb)):
        return False
    for t in (na, nb):
        if len(re.findall(r"[^\W\d_]{3,}", t)) < 5:
            return False  # wiersz wzoru („a dy/dx = … log …”), nie zdanie
        compact = t.replace(" ", "")
        if not compact or sum(ch.isalpha() for ch in compact) / len(compact) < 0.6:
            return False
    if not (0.6 <= len(na) / len(nb) <= 1.65):
        return False
    # v1.8.1: wyliczenie („— Lokalizacji jednostek wroga…” / „— Lokalizacji jednostek własnych…”) to nie dubel
    if list_items and 1 <= _word_swaps(na, nb) <= 2:
        return False
    return difflib.SequenceMatcher(None, na, nb, autojunk=False).ratio() >= 0.72


def _drop_leading_chars(el, cut: int) -> bool:
    """Usuwa pierwsze `cut` znaków tekstu elementu (jak w el.get_text()), o ile granica wypada w tekście
    bezpośrednio w elemencie. Znaki niewidoczne z usuniętej części zostają. Zwraca False, gdy się nie da."""
    from bs4 import NavigableString, Comment
    plan = []
    pos = 0
    for ch in el.contents:
        if isinstance(ch, Comment):
            continue
        ln = len(str(ch)) if isinstance(ch, NavigableString) else len(ch.get_text())
        if pos + ln <= cut:
            plan.append((ch, None))
            pos += ln
            if pos == cut:
                break
            continue
        if not isinstance(ch, NavigableString):
            return False
        plan.append((ch, cut - pos))
        break
    else:
        if pos < cut:
            return False
    zw = ""
    for ch, off in plan:
        if off is None:
            zw += "".join(_ZW_ANY_RE.findall(ch.get_text() if not isinstance(ch, NavigableString) else str(ch)))
            ch.extract()
        else:
            t = str(ch)
            zw += "".join(_ZW_ANY_RE.findall(t[:off]))
            ch.replace_with(zw + t[off:].lstrip())
            zw = ""
    if zw:
        el.insert(0, zw)
    return True


def dedupe_boundary_sentences(chunk_sections: list[str]) -> tuple[list[str], int]:
    """v1.8.1: koniec akapitu powtórzony innymi słowami na początku następnego
    („…brodził z powrotem na brzeg i znów założył buty.” ¶ „Gdy rozmyślał nad tą sprawą, brodził z powrotem do brzegu…”).
    Zostaje pierwsza wersja; z następnego akapitu znikają powtórzone zdania (1–3), a akapit złożony wyłącznie z powtórzeń
    jest usuwany. Akapity z wewnętrznymi znacznikami są tylko usuwane w całości (nigdy cięte)."""
    removed = 0
    out: list[str] = []
    for sec in chunk_sections:
        if sec.count("<p") < 2:
            out.append(sec)
            continue
        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for a in list(soup.find_all("p")):
            if getattr(a, "decomposed", False) or a.parent is None:
                continue
            between = []
            b = a.find_next_sibling()
            while b is not None and b.name in ("div", "hr", "br") and not b.find("img") \
                    and not b.get_text().replace("\xa0", "").strip():
                between.append(b)  # pusty „scene-break” między akapitami
                b = b.find_next_sibling()
            if b is None or b.name != "p" or b.get("id"):
                continue
            a_txt = a.get_text()
            b_txt = b.get_text()
            sa = [a_txt[x:y] for x, y in _sentence_spans(a_txt)]
            sb_sp = _sentence_spans(b_txt)
            sb = [b_txt[x:y] for x, y in sb_sp]
            if not sa or not sb:
                continue
            best_k = 0
            _lists = bool(_LIST_MARK_RE.match(a_txt) and _LIST_MARK_RE.match(b_txt))
            for k in range(1, min(3, len(sa), len(sb)) + 1):
                if all(_sent_similar(sa[len(sa) - k + j], sb[j], _lists) for j in range(k)):
                    best_k = k
            if not best_k:
                continue
            if best_k == len(sb):
                zw_keep = "".join(_ZW_ANY_RE.findall(b_txt))
                if zw_keep and a.find(string=True) is not None:
                    a.append(zw_keep)
                b.decompose()
                for x in between:
                    x.decompose()
            else:
                # v1.8.1: wytnij powtórzone zdania z początku akapitu także przy wzorach/kursywie w środku —
                # tylko gdy cięcie wypada w zwykłym tekście (nigdy wewnątrz znacznika)
                if not _drop_leading_chars(b, sb_sp[best_k - 1][1]):
                    continue
            removed += best_k
            changed = True
        out.append(str(soup) if changed else sec)
    return out, removed


_LIT_NL_RE = re.compile(r"\\n(?![a-z])")  # „\n” wpisane przez model jako tekst; „\nu”, „\neq” (LaTeX) zostają


def fix_literal_newlines(chunk_sections: list[str]) -> tuple[list[str], int]:
    """v1.8.1: dosłowne „\\n” w tekście akapitu (model zwrócił znak nowej linii jako tekst) → podział akapitu.
    Poza akapitami (nagłówki, listy, wyróżnienia) → spacja. Nie rusza pre/code/script/style/math."""
    from bs4 import NavigableString, Comment
    fixed = 0
    out: list[str] = []
    skip = ("pre", "code", "script", "style", "math", "textarea")
    for sec in chunk_sections:
        if "\\n" not in sec:
            out.append(sec)
            continue
        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for s_node in list(soup.find_all(string=_LIT_NL_RE)):
            if isinstance(s_node, Comment) or s_node.find_parent(skip) is not None or s_node.parent is None:
                continue
            par = s_node.parent
            if par.name == "p":
                continue  # akapity niżej — dzielone w całości
            fixed += len(_LIT_NL_RE.findall(str(s_node)))
            s_node.replace_with(re.sub(r"\s{2,}", " ", _LIT_NL_RE.sub(" ", str(s_node))))
            changed = True
        for p in list(soup.find_all("p")):
            if p.find_parent(skip) is not None:
                continue
            if not any(isinstance(c, NavigableString) and not isinstance(c, Comment) and _LIT_NL_RE.search(c) for c in p.contents):
                continue
            groups: list[list] = [[]]
            for ch in list(p.contents):
                if isinstance(ch, NavigableString) and not isinstance(ch, Comment) and _LIT_NL_RE.search(ch):
                    pieces = _LIT_NL_RE.split(str(ch))
                    fixed += len(pieces) - 1
                    for i_pc, pc in enumerate(pieces):
                        if i_pc > 0:
                            groups.append([])
                            pc = pc.lstrip()
                        if i_pc < len(pieces) - 1:
                            pc = pc.rstrip()
                        if pc:
                            groups[-1].append(NavigableString(pc))
                    ch.extract()
                else:
                    groups[-1].append(ch.extract())
            # grupa bez widocznego tekstu (np. same znaki niewidoczne) → doklej do poprzedniej
            merged: list[list] = []
            for g in groups:
                vis = re.sub("[​‌‍⁠﻿\\s]", "", "".join(str(x) if isinstance(x, NavigableString) else x.get_text() for x in g))
                has_tag = any(not isinstance(x, NavigableString) and x.name in ("img", "br", "sup", "a") for x in g)
                if merged and not vis and not has_tag:
                    merged[-1].extend(g)
                else:
                    merged.append(g)
            for x in merged[0]:
                p.append(x)
            anchor = p
            for g in merged[1:]:
                new_p = soup.new_tag("p")
                for k_a, v_a in p.attrs.items():
                    if k_a != "id":
                        new_p[k_a] = v_a
                for x in g:
                    new_p.append(x)
                anchor.insert_after(new_p)
                anchor = new_p
            changed = True
        out.append(str(soup) if changed else sec)
    return out, fixed


_CJK_TABLE_UNIT_MAP = (
    ("千米", "km"),
    ("厘米", "cm"),
    ("毫米", "mm"),
    ("微米", "μm"),
    ("纳米", "nm"),
    ("千克", "kg"),
    ("毫克", "mg"),
    ("毫升", "mL"),
    ("米", "m"),
    ("克", "g"),
    ("升", "L"),
    ("秒", "s"),
    ("焦耳", "J"),
    ("瓦特", "W"),
    ("伏特", "V"),
    ("安培", "A"),
    ("欧姆", "Ω"),
    ("牛顿", "N"),
    ("帕斯卡", "Pa"),
    ("℃", "°C"),
    ("℉", "°F"),
)
_STRAY_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+")


def sanitize_tables_html(html_str: str, target_lang: str = "pl") -> tuple[str, int]:
    """Czyści tabele HTML: blokuje zabłąkane znaki CJK (np. 米→m) w językach nie-CJK, naprawia colspan/rowspan i puste wiersze."""
    if not html_str or "<table" not in html_str.lower():
        return html_str, 0

    soup = BeautifulSoup(html_str, "html.parser")
    is_cjk_target = str(target_lang or "").strip().lower()[:2] in ("zh", "ja", "ko")
    fixes = 0

    for tbl in soup.find_all("table"):
        rows = tbl.find_all("tr")
        if not rows:
            continue

        live_rows = []
        for tr in list(rows):
            cells = tr.find_all(["td", "th"], recursive=False)
            if not cells:
                tr.decompose()
                fixes += 1
                continue
            has_content = any(
                c.get_text(" ", strip=True) or c.find(["img", "svg", "math"])
                for c in cells
            )
            if not has_content:
                tr.decompose()
                fixes += 1
                continue
            live_rows.append((tr, cells))

        if not live_rows:
            continue

        unspanned_widths = [len(cells) for _, cells in live_rows if len(cells) > 1]
        if unspanned_widths:
            max_cols = max(unspanned_widths)
        else:
            max_cols = max(len(cells) for _, cells in live_rows)
        max_rows = len(live_rows)
        for r_idx, (_, cells) in enumerate(live_rows):
            for c in cells:
                if c.has_attr("colspan"):
                    raw_cs = str(c["colspan"]).strip()
                    try:
                        cs = int(raw_cs)
                    except ValueError:
                        cs = 1
                    clamped = max(1, min(cs, max_cols))
                    if clamped != cs or not raw_cs.isdigit():
                        fixes += 1
                        if clamped == 1:
                            del c["colspan"]
                        else:
                            c["colspan"] = str(clamped)
                if c.has_attr("rowspan"):
                    raw_rs = str(c["rowspan"]).strip()
                    try:
                        rs = int(raw_rs)
                    except ValueError:
                        rs = 1
                    clamped_r = max(1, min(rs, max_rows - r_idx))
                    if clamped_r != rs or not raw_rs.isdigit():
                        fixes += 1
                        if clamped_r == 1:
                            del c["rowspan"]
                        else:
                            c["rowspan"] = str(clamped_r)

        if not is_cjk_target:
            for c in tbl.find_all(["td", "th"]):
                # Docling OCR często odczytuje znak równości „=” w tabeli obliczeniowej jako chińskie „二”
                if c.get_text(" ", strip=True) == "二" and not c.find(["img", "svg", "math"]):
                    c.string = "="
                    fixes += 1
                    continue
                for node in list(c.find_all(string=True)):
                    if not isinstance(node, NavigableString) or isinstance(node, Comment):
                        continue
                    if any((p.name or "").lower() in ("svg", "math", "code", "pre") for p in node.parents):
                        continue
                    txt = str(node)
                    if not (_STRAY_CJK_RE.search(txt) or "℃" in txt or "℉" in txt):
                        continue
                    new_txt = txt
                    for src_u, dst_u in _CJK_TABLE_UNIT_MAP:
                        if src_u in new_txt:
                            new_txt = new_txt.replace(src_u, dst_u)
                    new_txt = _STRAY_CJK_RE.sub("", new_txt)
                    new_txt = re.sub(r"[ \t]{2,}", " ", new_txt)
                    if new_txt != txt:
                        node.replace_with(new_txt)
                        fixes += 1

        # Scalanie powielonych sąsiednich komórek z Doclinga (rozbite colspan="N" na N identycznych <td>)
        for _, cells in live_rows:
            cur_cells = [c for c in cells if c.parent is not None]
            idx_c = 0
            while idx_c < len(cur_cells):
                base_c = cur_cells[idx_c]
                base_txt = re.sub(r"\s+", " ", base_c.get_text(" ", strip=True)).strip()
                if (
                    len(base_txt) < 6
                    or not re.search(r"[^\W\d_]{3,}", base_txt)
                    or base_c.find(["img", "svg", "math"])
                    or base_c.has_attr("rowspan")
                ):
                    idx_c += 1
                    continue
                try:
                    span_total = int(str(base_c.get("colspan") or "1").strip())
                except ValueError:
                    span_total = 1
                j_c = idx_c + 1
                merged_dups = []
                while j_c < len(cur_cells):
                    nxt = cur_cells[j_c]
                    if (
                        nxt.name != base_c.name
                        or nxt.has_attr("rowspan")
                        or nxt.find(["img", "svg", "math"])
                    ):
                        break
                    nxt_txt = re.sub(r"\s+", " ", nxt.get_text(" ", strip=True)).strip()
                    if nxt_txt != base_txt:
                        break
                    try:
                        span_total += int(str(nxt.get("colspan") or "1").strip())
                    except ValueError:
                        span_total += 1
                    merged_dups.append(nxt)
                    j_c += 1
                if merged_dups:
                    base_c["colspan"] = str(min(max_cols, span_total))
                    for dup_c in merged_dups:
                        dup_c.decompose()
                    fixes += len(merged_dups)
                idx_c = j_c

    return (str(soup) if fixes else html_str), fixes


_STRAY_CJK_ONLY_P_RE = re.compile(r"^[\s\u4e00-\u9fff\u3400-\u4dbf.,;:!?·•\-–—]{1,4}$")
_OPENSTAX_INLINE_HEADER_RE = re.compile(
    r"(?:^|\s+)\d{2,4}\s+\d{1,2}\s*[•·]\s*"
    r"(?:Ćwiczenia|Exercises|Rozdział|Chapter|Podsumowanie|Summary|Key Terms|Kluczowe pojęcia|Kluczowe terminy|Zadania|Problems)\s*$",
    flags=re.IGNORECASE,
)


def clean_docling_ocr_artifacts(html_str: str, target_lang: str = "pl") -> tuple[str, int]:
    """Usuwa samotne śmieci OCR CJK (np. <p>米</p> w językach nie-CJK) oraz doklejone paginy podręcznikowe (np. '1000 20 • Ćwiczenia')."""
    if not html_str:
        return html_str, 0
    is_cjk_target = str(target_lang or "").strip().lower()[:2] in ("zh", "ja", "ko")
    soup = BeautifulSoup(html_str, "html.parser")
    fixes = 0

    for p in list(soup.find_all("p")):
        if p.find(["img", "svg", "math", "table"]):
            continue
        txt = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
        if not txt:
            continue
        if not is_cjk_target and _STRAY_CJK_RE.search(txt) and _STRAY_CJK_ONLY_P_RE.match(txt):
            p.decompose()
            fixes += 1
            continue
        if _OPENSTAX_INLINE_HEADER_RE.search(txt):
            if _OPENSTAX_INLINE_HEADER_RE.fullmatch(txt):
                p.decompose()
                fixes += 1
            else:
                # Usuń końcówkę z ostatniego węzła tekstowego akapitu
                text_nodes = [n for n in p.find_all(string=True) if isinstance(n, NavigableString) and not isinstance(n, Comment)]
                if text_nodes:
                    last_n = text_nodes[-1]
                    cleaned_tail = _OPENSTAX_INLINE_HEADER_RE.sub("", str(last_n)).rstrip()
                    if cleaned_tail != str(last_n):
                        last_n.replace_with(cleaned_tail)
                        fixes += 1

    return (str(soup) if fixes else html_str), fixes
