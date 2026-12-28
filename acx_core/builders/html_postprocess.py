"""Post-assembly HTML typography & structure passes: wall splits, footnotes, captions, LOI and fallback TOC."""
from __future__ import annotations

from collections import Counter
import difflib
import html as html_lib
import re
from bs4 import BeautifulSoup, NavigableString

from acx_core import runtime
from acx_core.builders import toc_builder
from acx_core.builders.toc_repair import _heading_chapter_num
from acx_core.extractors.docling_reader import _cached_pdf_reader
from acx_core.quality.text_cleaner import _ZW_ANY_RE
from acx_core.shared.html_utils import _heading_match_score, _normalize_text, _strip_leading_chapter_num
from acx_core.shared.lang_detect import _CONT_END_EXT_RE, _SENT_END_EXT_RE

_WALL_INLINE_TAGS = ("em", "strong", "b", "i", "span", "a", "sup", "sub", "u", "small", "code")
_WALL_SUBHEAD_RE = re.compile(
    r"^(?:Przypadek|Przykład(?:y)?|Przykład numeryczny|Uwaga|Dowód|Rozwiązanie|Twierdzenie|Lemat|Wniosek|Definicja|"
    r"Case|Examples?|Numerical example|Note|Proof|Solution|Theorem|Lemma|Corollary|Definition)\b[^.!?]{0,40}[.:]?$",
    flags=re.IGNORECASE,
)
_WALL_MATH_SPAN_RE = re.compile(r"\${1,2}[^$]+\${1,2}")


def _wall_balanced(fragment: str) -> bool:
    low = fragment.lower()
    for t in _WALL_INLINE_TAGS:
        if len(re.findall(rf"<{t}\b", low)) != len(re.findall(rf"</{t}\s*>", low)):
            return False
    return True


def _wall_text(fragment: str) -> str:
    """Tekst linii; wyrenderowane wzory (SVG/MathML) liczą się jako „$M$”, żeby nie zniknęły."""
    if "<svg" not in fragment and "<math" not in fragment:
        return BeautifulSoup(fragment, "html.parser").get_text()
    sp = BeautifulSoup(fragment, "html.parser")
    for el in sp.find_all(["svg", "math"]):
        el.replace_with("$M$")
    return sp.get_text()


def _wall_kind(text: str) -> str:
    t = text.strip()
    if not t:
        return "empty"
    if re.fullmatch(r"\|?[\s:|\-–—]{3,}\|?", t) and "-" in t:
        return "tsep"
    if "|" in t and len(t) <= 300 and re.search(r"\S\s*\|\s*\S", t) and len(re.findall(r"[^\W\d_]{4,}", _WALL_MATH_SPAN_RE.sub(" ", t))) <= 6:
        return "trow"
    prose = _WALL_MATH_SPAN_RE.sub(" ", t)
    prose_words = re.findall(r"[^\W\d_]{2,}", prose)
    if _WALL_MATH_SPAN_RE.search(t) and len(prose_words) <= 2 and len(prose.strip(" .,;:")) <= 18:
        return "math"
    if not _WALL_MATH_SPAN_RE.search(t) and "=" in t and len(re.findall(r"[^\W\d_]{4,}", t)) <= 1 and len(t) <= 140:
        return "math"
    if len(t) <= 45 and _WALL_SUBHEAD_RE.match(t):
        return "sub"
    letters = [ch for ch in t if ch.isalpha()]
    if 6 <= len(t) <= 70 and letters and all(ch.isupper() for ch in letters) and len(t.split()) <= 9 and not re.search(r"\d{2,}", t):
        return "sub"
    return "text"


def split_wall_paragraphs(html_str: str) -> tuple[str, int]:
    """Dzieli akapity zawierające wiele linii (\\n) na osobne akapity; wzory blokowe → <p class="math-block">,
    „Przypadek 2.” → <p class="acx-subhead">, tabela Markdown (a | b / ---|---) → <table>.
    Gołe „$$…$$” między akapitami → <p class="math-block">. Zwraca (html, liczba poprawionych miejsc)."""
    if not html_str or ("\n" not in html_str and "$$" not in html_str):
        return html_str, 0
    from bs4 import NavigableString
    soup = BeautifulSoup(html_str, "html.parser")
    root = soup.body or soup
    n = 0
    # 1) goły tekst między blokami (wzór blokowy lub zgubiony akapit)
    for node in list(root.children):
        if type(node) is NavigableString:
            txt = str(node).strip()
            if len(txt) < 3:
                continue
            new_p = soup.new_tag("p")
            if "$$" in txt or "\\[" in txt or _wall_kind(txt) == "math":
                new_p["class"] = ["math-block"]
            new_p.string = txt
            node.replace_with(new_p)
            n += 1
    # 2) akapity z wieloma liniami
    for p in list(root.find_all("p")):
        if p.find_parent(["li", "table", "figure", "aside", "nav", "pre"]):
            continue
        inner = p.decode_contents()
        if "\n" not in inner.strip():
            continue
        raw_lines = [ln for ln in inner.split("\n")]
        if any(not _wall_balanced(ln) for ln in raw_lines):
            continue
        items: list[list] = []  # [kind, html]
        for ln in raw_lines:
            txt = _wall_text(ln).strip()
            k = _wall_kind(txt)
            if k == "empty":
                continue
            if (k == "text" and items and items[-1][0] == "text"
                    and not re.search(r'[.!?:;…"”»)\]]\s*$', _wall_text(items[-1][1]).strip())
                    and re.match(r"^[a-ząćęłńóśźżа-яё(]", txt)):
                items[-1][1] += " " + ln.strip()
                continue
            items.append([k, ln.strip()])
        if len(items) < 2:
            continue
        new_nodes = []
        i = 0
        while i < len(items):
            k, h = items[i]
            if k in ("trow",) and i + 1 < len(items) and items[i + 1][0] == "tsep":
                rows = [h]
                j = i + 2
                while j < len(items) and items[j][0] == "trow":
                    rows.append(items[j][1])
                    j += 1
                tbl = soup.new_tag("table")
                tbl["class"] = ["acx-md-table"]
                for r_i, r in enumerate(rows):
                    tr = soup.new_tag("tr")
                    for cell in [c.strip() for c in r.strip().strip("|").split("|")]:
                        td = soup.new_tag("th" if r_i == 0 else "td")
                        td.append(BeautifulSoup(cell, "html.parser"))
                        tr.append(td)
                    tbl.append(tr)
                new_nodes.append(tbl)
                i = j
                continue
            np_ = soup.new_tag("p")
            if k == "math":
                np_["class"] = ["math-block"]
            elif k == "sub":
                np_["class"] = ["acx-subhead"]
            elif k in ("tsep",):
                i += 1
                continue
            np_.append(BeautifulSoup(h, "html.parser"))
            new_nodes.append(np_)
            i += 1
        if len(new_nodes) < 2 and not any(getattr(nd, "name", "") == "table" for nd in new_nodes):
            continue
        for attr in ("id",):
            if p.get(attr):
                new_nodes[0][attr] = p[attr]
        for nd in new_nodes:
            p.insert_before(nd)
        p.decompose()
        n += 1
    return (str(soup), n) if n else (html_str, 0)


# v1.7.9zo: odwołania do stron oryginału („zobacz str. 27”, „Odpowiedzi na stronie 263”) — w e-booku numer strony
# nic nie znaczy (PDF tłumaczenia ma inne strony), więc zamieniamy je na klikalny link do miejsca w książce.
_PAGEREF_RE = re.compile(
    r"(?<![\w/])((?:str\.|strona|stronie|stronę|stron|s\.|p\.|pp\.|page|pages|pág\.|págs\.|стр\.|с\.)\s*)(\d{1,4})(?![\d,.]\d)",
    flags=re.IGNORECASE,
)


def _printed_page_offsets(pdf_path: str) -> dict[int, int]:
    """Mapa: numer strony DRUKOWANEJ → numer strony PDF (1-bazowy), z żywych pagin („SIMPLEST CASES 19”)."""
    try:
        reader = _cached_pdf_reader(pdf_path)
    except Exception:
        return {}
    samples: list[tuple[int, int]] = []
    for i, pg in enumerate(reader.pages):
        try:
            lines = [ln.strip() for ln in (pg.extract_text() or "").splitlines() if ln.strip()]
        except Exception:
            continue
        if not lines:
            continue
        cand = None
        for ln in (lines[0], lines[-1]):
            m = re.match(r"^(\d{1,4})(?:\s+\D.*)?$", ln) or re.match(r"^.*\D\s(\d{1,4})$", ln)
            if m and len(ln) <= 90:
                cand = int(m.group(1))
                break
        if cand is not None and 0 < cand <= len(reader.pages) + 50:
            samples.append((i + 1, cand))
    if len(samples) < 5:
        return {}
    offs = Counter(pdf_p - printed for pdf_p, printed in samples)
    best_off, cnt = offs.most_common(1)[0]
    if cnt < max(5, len(samples) * 0.3):
        return {}
    good = sorted((printed, pdf_p) for pdf_p, printed in samples if pdf_p - printed in {o for o, c in offs.items() if c >= 3})
    out: dict[int, int] = {}
    max_printed = max(p for p, _ in good) if good else 0
    for n in range(1, max_printed + 3):
        near = min(good, key=lambda t: abs(t[0] - n)) if good else None
        off = (near[1] - near[0]) if near else best_off
        out[n] = n + off
    return out


def link_page_references(sections: list[str], section_meta: list[tuple], pdf_path: str) -> tuple[list[str], int]:
    """Zamienia „str. 27” na <a href="#chunk-N">str. 27</a> (paczka zawierająca tę stronę oryginału)."""
    pmap = _printed_page_offsets(pdf_path)
    if not pmap or not section_meta:
        return sections, 0
    ranges = [(idx, ps, pe) for idx, ps, pe, *_ in section_meta if ps and pe]
    present = set(re.findall(r'id="(chunk-\d+)"', "\n".join(sections)))
    n = 0

    def _target(printed: int) -> str | None:
        pdf_p = pmap.get(printed)
        if not pdf_p:
            return None
        for idx, ps, pe in ranges:
            if ps <= pdf_p <= pe:
                tid = f"chunk-{idx}"
                return tid if tid in present else None
        return None

    out: list[str] = []
    for sec in sections:
        parts = re.split(r"(<[^>]+>)", sec)
        skip = 0
        for i, seg in enumerate(parts):
            if seg.startswith("<"):
                low = seg.lower()
                if re.match(r"<(a|h[1-6]|nav|script|style|svg|math|code|pre)\b", low):
                    skip += 1
                elif re.match(r"</(a|h[1-6]|nav|script|style|svg|math|code|pre)\s*>", low):
                    skip = max(0, skip - 1)
                continue
            if skip or not seg or not re.search(r"\d", seg):
                continue

            def _rep(m):
                nonlocal n
                lab = m.group(1).strip().lower()
                if lab in ("s.", "p.", "pp.", "с."):
                    # krótkie „s. 20” bywa cytatem innej książki („On Poetry: a Rhapsody (s. 20)”) — tylko przy
                    # wyraźnym odsyłaczu („zobacz s. 24”, „Ćwiczenia I. (s. 24.)”, „Odpowiedzi s. 263”)
                    before = seg[max(0, m.start() - 45):m.start()].lower()
                    if not re.search(r"(zob|patrz|por\.|see|cf\.|ćwiczeni|zadani|exercis|odpowied|answer|przykład|example|rozdz|chapter|str)", before):
                        return m.group(0)
                tid = _target(int(m.group(2)))
                if not tid:
                    return m.group(0)
                n += 1
                return f'<a class="acx-pageref" href="#{tid}">{m.group(1)}{m.group(2)}</a>'
            parts[i] = _PAGEREF_RE.sub(_rep, seg)
        out.append("".join(parts))
    return out, n


# v1.7.9zr: spójność etykiet strukturalnych („Zadania IV” obok „Ćwiczenia IV”, „Ryc. 3” obok „Rys. 3”)
_LABEL_SYNONYM_GROUPS = [
    ("Ćwiczenia", "Zadania"),
    ("Ćwiczenie", "Zadanie"),
    ("Rys.", "Ryc."),
    ("Exercises", "Problems"),
]
_LABEL_NUM = r"(?:[IVXLC]{1,7}|\d{1,3}[a-z]?)\b"


def unify_structural_labels(sections: list[str]) -> tuple[list[str], int]:
    """W obrębie grupy synonimów wybiera formę używaną najczęściej (przed numerem) i ujednolica pozostałe."""
    joined = "\n".join(sections)
    plain = re.sub(r"<[^>]+>", " ", joined)
    n_total = 0
    for group in _LABEL_SYNONYM_GROUPS:
        counts = {w: len(re.findall(rf"(?<![\w]){re.escape(w)}\s+{_LABEL_NUM}", plain)) for w in group}
        used = {w: c for w, c in counts.items() if c}
        if len(used) < 2:
            continue
        best = max(used, key=used.get)
        if used[best] < 3 * sum(c for w, c in used.items() if w != best):
            continue  # brak wyraźnej większości — nie zgadujemy
        for w in used:
            if w == best:
                continue
            rx = re.compile(rf"(?<![\w]){re.escape(w)}(?=\s+{_LABEL_NUM})")
            new_secs = []
            for sec in sections:
                parts = re.split(r"(<[^>]+>)", sec)
                for i, seg in enumerate(parts):
                    if seg and not seg.startswith("<"):
                        parts[i], k = rx.subn(best, seg)
                        n_total += k
                new_secs.append("".join(parts))
            sections = new_secs
    return sections, n_total


# v1.7.9zr: przypisy („*Matematycy mówią…”) wstawione w środek zdania na granicy strony oryginału
_FOOTNOTE_START_RE = re.compile(r"^\s*(?:\*{1,3}|†|‡|§|[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3}\s)\s*\S")


def relocate_inline_footnotes(sections: list[str]) -> tuple[list[str], int]:
    """1) „…dla takiego celu ¶ *Przypis ¶ uznajemy…” → zdanie sklejone, przypis za nim.
    2) Przypis dostaje klasę acx-footnote (mniejsza czcionka, bez wcięcia)."""
    out: list[str] = []
    n = 0
    for sec in sections:
        if "*" not in sec and "†" not in sec and not re.search(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]", sec):
            out.append(sec)
            continue
        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for fn in list(soup.find_all("p")):
            if fn.parent is None or fn.find_parent(["nav", "table", "figure"]):
                continue
            ft = fn.get_text(" ", strip=True)
            if not _FOOTNOTE_START_RE.match(ft) or len(ft) > 900:
                continue
            cls = fn.get("class") or []
            if "acx-footnote" not in cls:
                fn["class"] = cls + ["acx-footnote"]
                changed = True
            prev = fn.find_previous_sibling()
            nxt = fn.find_next_sibling()
            if (prev is None or nxt is None or getattr(prev, "name", None) != "p" or getattr(nxt, "name", None) != "p"):
                continue
            pt = prev.get_text(" ", strip=True)
            nt = nxt.get_text(" ", strip=True)
            if (pt and nt and not re.search(r'[.!?:;…"”»)\]]\s*$', pt) and re.match(r"^[a-ząćęłńóśźżа-яё]", nt)
                    and not _FOOTNOTE_START_RE.match(nt)):
                prev.append(" ")
                for ch in list(nxt.contents):
                    prev.append(ch.extract())
                nxt.decompose()
                prev.insert_after(fn.extract())
                n += 1
                changed = True
        out.append(str(soup) if changed else sec)
    return out, n



def merge_chapter_heading_fragments(chunk_sections: list[str], toc_translated: list[list]) -> tuple[list[str], int]:
    """Po przypięciu kotwic TOC: usuwa samotny numer rozdziału przed nagłówkiem („20”) i kawałki podtytułu
    rozbite na osobne nagłówki pod nim („W jaskiniach podziemi.” / „Przebudzenie umarłych.” …)."""
    removed = 0
    out = []
    for sec in chunk_sections:
        if "toc-anchor-" not in sec:
            out.append(sec)
            continue
        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for anc in soup.find_all(id=re.compile(r"^toc-anchor-\d+$")):
            title_n = _normalize_text(anc.get_text(" ", strip=True))
            prev_el = anc.find_previous_sibling()
            if prev_el is not None and not prev_el.get("id") and re.fullmatch(r"\s*\d{1,3}\.?\s*", prev_el.get_text(" ", strip=True) or "x"):
                prev_el.decompose()
                removed += 1
                changed = True
            for _ in range(6):
                nxt = anc.find_next_sibling()
                if nxt is None or nxt.get("id") or nxt.name not in ("h1", "h2", "h3", "h4", "p"):
                    break
                t_raw = nxt.get_text(" ", strip=True)
                t_n = _normalize_text(t_raw)
                if not t_n or len(t_raw) > 90:
                    break
                is_num = bool(re.fullmatch(r"\d{1,3}\.?", t_raw))
                if is_num or (nxt.name != "p" and t_n in title_n) or (nxt.name == "p" and len(t_n) >= 8 and t_n == title_n):
                    nxt.decompose()
                    removed += 1
                    changed = True
                    continue
                break
        out.append(str(soup) if changed else sec)
    return out, removed


def _chapter_head_key(text: str) -> str:
    """v1.8.1: klucz porównania tytułu rozdziału — bez znaków niewidocznych, numeracji („5.”, „XIV”) i interpunkcji."""
    t = re.sub("[​‌‍⁠﻿]", "", text or "")
    t = re.sub(r"^\s*(?:rozdział|chapter|глава)?\s*(?:\d{1,3}|[IVXLC]{1,6})\s*[.):\-–—]?\s+", "", t, flags=re.I)
    return _normalize_text(t)


def strip_repeated_chapter_headings(chunk_sections: list[str]) -> tuple[list[str], int, int]:
    """v1.8.1: żywa pagina z tytułem rozdziału (góra strony) sformatowana przez model jako nagłówek →
    powtórzony nagłówek w środku rozdziału („6. Życie i śmierć lasu” ×3). Usuwa nagłówek TYLKO gdy ma ten sam
    tekst co nagłówek rozdziału zsynchronizowany ze spisem treści, który już wystąpił wcześniej (zsynchronizowanych
    nigdy nie rusza), razem z numerem strony doklejonym na początku następnego akapitu („69 Las jako…”) i
    powtórzonym podtytułem tuż za nim. Usuwa też samodzielne bloki „TYTUŁ ROZDZIAŁU 137”.
    Zwraca (sekcje, usunięte nagłówki, usunięte żywe paginy z numerem)."""
    head_tags = ("h1", "h2", "h3", "h4")
    all_keys: set[str] = set()
    for sec in chunk_sections:
        if "toc-anchor-" not in sec and "toc-synced-heading" not in sec:
            continue
        for el in BeautifulSoup(sec, "html.parser").find_all(head_tags):
            if str(el.get("id") or "").startswith("toc-anchor-") or "toc-synced-heading" in (el.get("class") or []):
                k = _chapter_head_key(el.get_text(" ", strip=True))
                if len(k) >= 6:
                    all_keys.add(k)
    if not all_keys:
        return chunk_sections, 0, 0

    def _is_chapter_key(k: str) -> bool:
        # v1.8.1: pagina bywa przetłumaczona inaczej niż nagłówek („Rozpowszechniające się…” vs „Rozprzestrzeniające się…”)
        if len(k) < 6:
            return False
        if k in all_keys:
            return True
        return any(abs(len(k) - len(ak)) <= max(6, len(ak) // 4)
                   and difflib.SequenceMatcher(None, k, ak, autojunk=False).ratio() >= 0.80 for ak in all_keys)

    seen: set[str] = set()
    n_heads = 0
    n_rh = 0
    out: list[str] = []
    for sec in chunk_sections:
        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for el in list(soup.find_all(head_tags + ("p",))):
            if getattr(el, "decomposed", False) or el.parent is None:
                continue
            raw = re.sub("[​‌‍⁠﻿]", "", el.get_text(" ", strip=True)).strip()
            if not raw:
                continue
            # a2) żywa pagina WIELKIMI LITERAMI na początku akapitu („ROZPRZESTRZENIAJĄCE SIĘ … 137 dwutlenku…”)
            if el.name == "p":
                first = el.find(string=True)
                if first is not None:
                    m_lead = re.match(r"\s*((?:\d{1,3}\.\s*)?[^\W\d_][^\d\n]{4,118}?)\s+\d{1,4}(?:\s+|$)", str(first))
                    rest_lead = str(first)[m_lead.end():].lstrip() if m_lead else ""
                    if (m_lead and (m_lead.group(1) == m_lead.group(1).upper()
                                    or (rest_lead[:1].isalpha() and rest_lead[:1].islower()))
                            and _is_chapter_key(_chapter_head_key(m_lead.group(1)))):
                        first.replace_with(str(first)[m_lead.end():])
                        n_rh += 1
                        changed = True
                        continue
            if len(raw) > 160:
                continue
            synced = str(el.get("id") or "").startswith("toc-anchor-") or "toc-synced-heading" in (el.get("class") or [])
            key = _chapter_head_key(raw)
            if synced:
                if len(key) >= 6:
                    seen.add(key)
                continue
            # a) samodzielna żywa pagina „TYTUŁ ROZDZIAŁU 137” / „137 TYTUŁ ROZDZIAŁU”
            m_rh = re.fullmatch(r"\d{1,4}\s+(.+)|(.+?)\s+\d{1,4}", raw)
            if m_rh:
                k_rh = _chapter_head_key(m_rh.group(1) or m_rh.group(2))
                if _is_chapter_key(k_rh):
                    el.decompose()
                    n_rh += 1
                    changed = True
                    continue
            # b) powtórzony nagłówek rozdziału, który już się zaczął
            if el.name not in head_tags or len(key) < 6 or key not in seen:
                continue
            prev_el = el.find_previous_sibling()
            nxt = el.find_next_sibling()
            el.decompose()
            n_heads += 1
            changed = True
            # ten sam podtytuł przed i za usuniętym nagłówkiem („Zrozumienie…” / „Rozumienie…”) → zostaje pierwszy
            if (prev_el is not None and nxt is not None and prev_el.name in head_tags and nxt.name == prev_el.name):
                a = _normalize_text(prev_el.get_text(" ", strip=True))
                b = _normalize_text(nxt.get_text(" ", strip=True))
                if a and b and difflib.SequenceMatcher(None, a, b).ratio() >= 0.75:
                    nxt2 = nxt.find_next_sibling()
                    nxt.decompose()
                    n_heads += 1
                    nxt = nxt2
            # numer strony po usuniętym nagłówku: osobny blok („<p>69</p>”) albo doklejony („119 prostej rurze…”)
            if nxt is not None and nxt.name in ("p",) + head_tags:
                if re.fullmatch(r"\d{1,4}", re.sub("[\u200b\u200c\u200d\u2060\ufeff\\s]", "", nxt.get_text())):
                    nxt2 = nxt.find_next_sibling()
                    nxt.decompose()
                    nxt = nxt2
                elif True:
                    first = nxt.find(string=True)
                    if first is not None:
                        new_t = re.sub(r"^\s*\d{1,4}\s+(?=[^\W\d_])", "", str(first), count=1)
                        if new_t != str(first):
                            first.replace_with(new_t)
            # zdanie rozcięte przez żywą paginę („…tarcie było minimalne. W” | „prostej rurze opór…”) → jeden akapit
            if (prev_el is not None and nxt is not None and prev_el.name == "p" and nxt.name == "p"
                    and not getattr(prev_el, "decomposed", False)):
                t_prev = re.sub("[\u200b\u200c\u200d\u2060\ufeff]", "", prev_el.get_text()).rstrip()
                t_next = re.sub("[\u200b\u200c\u200d\u2060\ufeff]", "", nxt.get_text()).lstrip()
                if (t_prev and t_next and not re.search(r"[.!?…:;\"”»)\]]$", t_prev)
                        and t_next[0].isalpha() and t_next[0].islower()):
                    prev_el.append(" ")
                    for ch in list(nxt.contents):
                        prev_el.append(ch.extract())
                    nxt.decompose()
        out.append(str(soup) if changed else sec)
    return out, n_heads, n_rh


_P_END_RE = re.compile(r"[.!?…:;\"”»’)\]]\s*$")


def _vis(el) -> str:
    return re.sub("[​‌‍⁠﻿]", "", el.get_text()).replace("\xa0", " ").strip()


def rejoin_sentences_split_by_figures(chunk_sections: list[str]) -> tuple[list[str], int]:
    """v1.8.1: zdanie przerwane przez rysunek / podpis / pusty „scene-break” na granicy strony
    („…Wtedy powstaje” ¶ „Schemat ochrony przeciwpowodziowej…” ¶ „zrównoważony ciek wodny…”).
    Ciąg dalszy (akapit od małej litery) jest doklejany do przerwanego zdania, a rysunki i podpisy
    przenoszone za scalony akapit — kolejność ilustracji się nie zmienia."""
    fixed = 0
    out: list[str] = []
    for sec in chunk_sections:
        if sec.count("<p") < 2:
            out.append(sec)
            continue
        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for a in list(soup.find_all("p")):
            if getattr(a, "decomposed", False) or a.parent is None or a.get("id"):
                continue
            a_txt = _vis(a)
            if len(a_txt) < 40 or _P_END_RE.search(a_txt) or not a_txt[-1:].isalnum() and a_txt[-1:] not in ",–—-":
                continue
            moved = []
            empties = []
            c = a.find_next_sibling()
            for _ in range(6):
                if c is None:
                    break
                if c.name in ("div", "hr", "br") and not c.find("img") and not _vis(c):
                    empties.append(c)
                elif c.name == "figure" or (c.name in ("div", "p") and c.find("img") is not None and len(_vis(c)) <= 600):
                    moved.append(c)
                elif c.name == "p" and not c.get("id"):
                    c_txt = _vis(c)
                    if c_txt[:1].isalpha() and c_txt[:1].islower():
                        break  # ciąg dalszy zdania
                    if len(c_txt) <= 600 and _P_END_RE.search(c_txt) and (c_txt[:1].isupper() or c_txt[:1] in "(„\""):
                        moved.append(c)  # podpis ilustracji
                    else:
                        c = None
                        break
                else:
                    c = None
                    break
                c = c.find_next_sibling()
            if c is None or c.name != "p" or c.get("id"):
                continue
            c_txt = _vis(c)
            if not (c_txt[:1].isalpha() and c_txt[:1].islower()):
                continue
            # Never reorder plain prose/formula paragraphs unless an actual <figure>/<img> separates them
            has_real_fig = any(m.name == "figure" or m.find("img") is not None for m in moved)
            if moved and not has_real_fig:
                continue
            if not moved and not empties and len(a_txt) < 40:
                continue
            a.append(" ")
            for ch in list(c.contents):
                a.append(ch.extract())
            c.decompose()
            for e in empties:
                e.decompose()
            anchor = a
            for m in moved:
                anchor.insert_after(m.extract())
                anchor = m
            fixed += 1
            changed = True
        out.append(str(soup) if changed else sec)
    return out, fixed


# split_prose_walls imported from acx_core.quality.text_cleaner above.


_LOI_HEAD_RE = re.compile(
    r"(?i)(?:spis|lista)\s+(?:ilustracji|rycin|rysunków|fotografii|zdjęć)|wykaz\s+(?:ilustracji|rycin|rysunków)|"
    r"list\s+of\s+(?:illustrations|figures|plates|photographs)|^\W*\d*\.?\s*illustrations\s*$|"
    r"список\s+(?:иллюстраций|рисунков)|перечень\s+иллюстраций|插图(?:目录|列表)|图表?目录|"
    r"lista\s+de\s+(?:ilustra|figuras)|índice\s+de\s+(?:ilustra|figuras)|abbildungsverzeichnis|"
    r"table\s+des\s+(?:illustrations|figures)|elenco\s+delle\s+illustrazioni")
_LOI_ITEM_RE = re.compile(r"^(.*?\S)[\s.·…_\-–—]*?\s(\d{1,4})\s*$", re.S)
_IMG_PAGE_RE = re.compile(r"strona_(\d+)_img_(\d+)")


_CAPTION_START_RE = re.compile(
    r"^\s*(?:rys(?:unek|\.)?|ryc(?:ina|\.)?|fig(?:ure|\.)?|tab(?:ela|le|\.)|fot(?:o|ografia|\.)?|zdj[ęe]cie|ilustracja|"
    r"abb(?:ildung|\.)?|рис(?:унок|\.)?|图|表)\s*[\dIVXLC]", re.I)


def drop_repeated_captions(chunk_sections: list[str]) -> tuple[list[str], int]:
    """v1.8.1: ten sam podpis rysunku dwa razy pod rząd („Rysunek 9-3. Ułożenie liści.” ×2) → jeden."""
    n = 0
    out = []
    for sec in chunk_sections:
        if sec.count("<p") < 2:
            out.append(sec)
            continue
        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for p in list(soup.find_all("p")):
            if getattr(p, "decomposed", False) or p.parent is None:
                continue
            t = " ".join(p.get_text(" ").split())
            if not t or len(t) > 220 or not _CAPTION_START_RE.match(t):
                continue
            nxt = p.find_next_sibling()
            while nxt is not None and nxt.name in ("div", "hr", "br") and not nxt.find("img") \
                    and not nxt.get_text().replace("\xa0", "").strip():
                nxt = nxt.find_next_sibling()
            if nxt is not None and nxt.name == "p" and " ".join(nxt.get_text(" ").split()) == t:
                zw = "".join(_ZW_ANY_RE.findall(nxt.get_text()))
                if zw:
                    p.append(zw)
                nxt.decompose()
                n += 1
                changed = True
        out.append(str(soup) if changed else sec)
    return out, n


def link_list_of_illustrations(chunk_sections: list[str]) -> tuple[list[str], int, int]:
    """v1.8.1: „Spis ilustracji” z numerami stron druku — numery nie pasują do stron tłumaczenia (a EPUB nie ma stron).
    Numery są usuwane, a każda pozycja staje się linkiem do swojej ilustracji. Strona druku → strona PDF:
    przesunięcie dobierane tak, by jak najwięcej pozycji trafiło na stronę z grafiką (strona_NNN_img_K).
    Zwraca (sekcje, pozycje z linkiem, pozycje bez numeru strony)."""
    if not any(_LOI_HEAD_RE.search(re.sub("<[^>]+>", " ", sec)) for sec in chunk_sections[:6]):
        return chunk_sections, 0, 0
    soups = [BeautifulSoup(sec, "html.parser") for sec in chunk_sections]
    # 1) nagłówek spisu ilustracji + pozycje (li / p kończące się numerem) do następnego nagłówka
    head = None
    head_si = -1
    for si, sp in enumerate(soups[:6]):
        for h in sp.find_all(["h1", "h2", "h3", "h4", "p"]):
            t = re.sub("[​‌‍⁠﻿]", "", h.get_text(" ", strip=True))
            if len(t) <= 60 and _LOI_HEAD_RE.search(t):
                head, head_si = h, si
                break
        if head is not None:
            break
    if head is None:
        return chunk_sections, 0, 0
    items = []
    for el in head.find_all_next(["li", "p", "h1", "h2", "h3", "h4", "figure"]):
        if el.name in ("h1", "h2", "h3", "h4") or el.name == "figure":
            break
        if el.name == "p" and el.find_parent("li") is not None:
            continue
        txt = re.sub("[​‌‍⁠﻿]", "", el.get_text(" ", strip=True))
        m = _LOI_ITEM_RE.match(txt)
        if not m:
            if items and len(txt) > 160:
                break
            continue
        items.append((el, int(m.group(2))))
    if len(items) < 3:
        return chunk_sections, 0, 0
    # 2) grafiki w książce wg strony PDF
    imgs: dict[int, list] = {}
    for si, sp in enumerate(soups):
        for im in sp.find_all("img"):
            mm = _IMG_PAGE_RE.search(im.get("src") or "")
            if mm and int(mm.group(1)) > 1:
                imgs.setdefault(int(mm.group(1)), []).append((int(mm.group(2)), im))
    for k in imgs:
        imgs[k].sort(key=lambda x: x[0])
    best_d, best_hit = 0, 0
    for d in range(-40, 41):
        hit = sum(1 for _el, pg in items if (pg + d) in imgs)
        if hit > best_hit:
            best_d, best_hit = d, hit
    use_links = best_hit >= max(3, int(len(items) * 0.4))
    used: set[int] = set()
    n_link = n_strip = 0
    fig_no = 0
    for el, pg in items:
        # usuń numer strony z końca ostatniego tekstu pozycji
        last = None
        for s_node in el.find_all(string=True):
            if re.sub("[\u200b\u200c\u200d\u2060\ufeff]", "", s_node).strip():
                last = s_node
        if last is None:
            continue
        new_last = re.sub(r"[\s.·…_\-–—]*?\s*\d{1,4}(\s*[​‌‍⁠﻿]*\s*)$", r"\1", str(last))
        if new_last == str(last):
            continue
        last.replace_with(new_last)
        n_strip += 1
        if not use_links:
            continue
        target = None
        for cand_pg in (pg + best_d, pg + best_d + 1, pg + best_d - 1):
            for _k, im in imgs.get(cand_pg, []):
                if id(im) not in used:
                    target = im
                    break
            if target is not None:
                break
        if target is None:
            continue
        used.add(id(target))
        holder = target.find_parent("figure") or target
        fig_no += 1
        if not holder.get("id"):
            holder["id"] = f"acx-fig-{fig_no}"
        a = soups[head_si].new_tag("a", href=f"#{holder['id']}")
        a["class"] = ["acx-pageref", "acx-figref"]
        for ch in list(el.contents):
            a.append(ch.extract())
        el.append(a)
        n_link += 1
    if not n_strip:
        return chunk_sections, 0, 0
    return [str(sp) for sp in soups], n_link, n_strip



def build_fallback_toc_from_html(
    body_parts: list[str],
    toc_heading: str,
    appendix_title: str = "",
) -> tuple[list[str], str, list[tuple[int, str, str]]]:
    return toc_builder.build_fallback_toc_from_html(
        body_parts, toc_heading, appendix_title=appendix_title, number_toc=runtime.NUMBER_TOC
    )


