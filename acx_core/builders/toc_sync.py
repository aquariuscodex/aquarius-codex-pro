"""Heading synchronization with TOC, monotonic heading order enforcement and duplicate TOC stripping."""

from __future__ import annotations

import bisect
import html as html_lib
import re
from bs4 import BeautifulSoup, Tag

from acx_core.builders.toc_builder import (
    _GLUED_TRAILING_TOC_HDR_RE,
    _INDEX_TOC_ALIAS_RE,
    _TOC_HEADER_RE,
    _TOC_SPECIAL_TARGETS,
    _add_heading_class,
    _is_toc_entry_line,
    _render_toc_nav_html,
    _upper_ratio,
)
from acx_core.quality.text_cleaner import _text_ends_sentence
from acx_core.shared.html_utils import (
    _clean_toc_title,
    _heading_match_score,
    _normalize_text,
    _strip_existing_toc_number,
    _strip_leading_chapter_num,
)


def _try_split_glued_heading_p(
    soup: BeautifulSoup,
    p_tag,
    tr_title: str,
    norm_tr: str,
    norm_orig: str,
    anchor_id: str,
    min_score: float = 0.74,
    heading_tag: str = "h2",
) -> bool:
    """Rozcina tytuł rozdziału sklejony na POCZĄTKU lub KOŃCU akapitu <p> na wyraźny pogrubiony <h1>/<h2> + <p>."""
    if p_tag is None or p_tag.get("id") or p_tag.find(["img", "svg", "math"]):
        return False
    raw_txt = p_tag.get_text(" ", strip=True)
    if len(raw_txt) < 22:
        return False

    tokens = list(re.finditer(r"\S+", raw_txt))
    if len(tokens) < 3:
        return False

    ref_word_counts = [
        len(_strip_leading_chapter_num(r).split())
        for r in (norm_tr, norm_orig)
        if r and len(_strip_leading_chapter_num(r)) >= 4
    ]
    if not ref_word_counts:
        return False

    # 1. Tytuł sklejony na POCZĄTKU akapitu (np. '<p>Podsumowanie Moim celem nie było...</p>')
    has_lead_num = bool(re.fullmatch(r"\d{1,3}(?:\.\d+)*[\.\)\-–—:]?", tokens[0].group(0)))
    start_tok = 1 if has_lead_num else 0
    if start_tok < len(tokens):
        min_k = max(1, min(ref_word_counts) - 1)
        max_k = min(len(tokens) - start_tok - 1, max(ref_word_counts) + 2)
        best_split_end = -1
        best_score = 0.0

        for k in range(min_k, max_k + 1):
            end_tok = start_tok + k - 1
            if end_tok + 1 >= len(tokens):
                continue
            prefix_raw = raw_txt[tokens[start_tok].start():tokens[end_tok].end()]
            rest_raw = raw_txt[tokens[end_tok + 1].start():].strip()
            if len(rest_raw) < 15:
                continue
            if not re.match(r'^[A-ZĄĆĘŁŃÓŚŹŻ„"«—–\-]', rest_raw):
                continue
            prefix_norm = _normalize_text(prefix_raw)
            if len(prefix_norm) < 4:
                continue
            score = _heading_match_score(prefix_norm, norm_tr, norm_orig)
            if score > best_score:
                best_score = score
                best_split_end = tokens[end_tok + 1].start()

        if best_split_end != -1 and best_score >= min_score:
            rest_txt = raw_txt[best_split_end:].strip()
            new_h = soup.new_tag(heading_tag, id=anchor_id)
            _add_heading_class(new_h)
            new_h.string = tr_title
            p_tag.insert_before(new_h)
            p_tag.string = rest_txt
            return True

    # 2. Tytuł sklejony na KOŃCU akapitu po kropce (np. '<p>...stary mistrz Tai Chi. Obracanie się</p>')
    min_tk = max(1, min(ref_word_counts) - 1)
    max_tk = min(len(tokens) - 2, max(ref_word_counts) + 1)
    best_tail_start = -1
    best_tail_score = 0.0
    for k in range(min_tk, max_tk + 1):
        st_tok = len(tokens) - k
        if st_tok <= 1:
            continue
        before_raw = raw_txt[:tokens[st_tok].start()].strip()
        tail_raw = raw_txt[tokens[st_tok].start():].strip()
        if len(before_raw) < 25 or not before_raw.endswith((".", "!", "?", "”", '"')):
            continue
        if tail_raw.endswith((".", "!", "?")):
            continue
        if not re.match(r"^[A-ZĄĆĘŁŃÓŚŹŻ0-9]", tail_raw):
            continue
        tail_norm = _normalize_text(tail_raw)
        if len(tail_norm) < 4:
            continue
        sc = _heading_match_score(tail_norm, norm_tr, norm_orig)
        if sc > best_tail_score:
            best_tail_score = sc
            best_tail_start = tokens[st_tok].start()

    if best_tail_start != -1 and best_tail_score >= max(0.76, min_score):
        p_tag.string = raw_txt[:best_tail_start].strip()
        new_h = soup.new_tag(heading_tag, id=anchor_id)
        _add_heading_class(new_h)
        new_h.string = tr_title
        p_tag.insert_after(new_h)
        return True

    return False


_TOC_NUMBERS_FROM_ORIGINAL = False  # v1.7.7: True, gdy numery spisu treści pochodzą z oryginału (tylko wtedy porównujemy numery)


def _toc_expected_chapter_num(tr_title: str) -> int | None:
    """'6. W twoim interesie' → 6 (numer z oryginału); bez numeru lub numeracja kolejna programu → None."""
    if not _TOC_NUMBERS_FROM_ORIGINAL:
        return None
    m = re.match(r"^(\d{1,3})\.\s+\S", (tr_title or "").strip())
    return int(m.group(1)) if m else None


def _foreign_chapter_number(text: str, tr_title: str) -> bool:
    """
    v1.7.7: element zaczyna się INNYM numerem rozdziału niż oczekiwany ('5' / '6 Na Twoją korzyść' dla '7. …') —
    nie wolno go dopasować ani podmienić (inaczej zakładka trafia do sąsiedniego rozdziału).
    """
    exp = _toc_expected_chapter_num(tr_title)
    if exp is None:
        return False
    m = re.match(r"^(\d{1,3})(?:\.|\s|$)", (text or "").strip())
    if not m:
        return False
    lead = int(m.group(1))
    if lead == exp:
        return False
    base = re.sub(r"^\d{1,3}\.\s+", "", tr_title.strip())
    return not base.startswith(m.group(1))  # tytuł sam zaczyna się liczbą ('100 lat …') — to nie numer rozdziału


def _drop_chapter_number_remnant(heading_el, tr_title: str) -> bool:
    """v1.7.7: osobna linia z samym numerem rozdziału tuż przed nagłówkiem ('1' nad '1. Chrześcijańskie imperatywy') — dubel numeru."""
    exp = _toc_expected_chapter_num(tr_title)
    if exp is None or heading_el is None:
        return False
    prev = heading_el.find_previous_sibling()
    if prev is None or prev.name not in ("h1", "h2", "h3", "h4", "p") or prev.get("id"):
        return False
    m = re.fullmatch(r"(\d{1,3})\.?", prev.get_text(" ", strip=True))
    if not m or int(m.group(1)) != exp:
        return False
    prev.decompose()
    return True


def sync_headings_with_toc(
    html_str: str,
    chunk_toc_entries: list[tuple],
    page_range: tuple[int, int] = (0, 0),
    has_real_images: bool = False,
    allow_fallback_anchor: bool = True,
    strict_mode: bool = False,
) -> tuple[str, dict[int, str]]:
    if not chunk_toc_entries:
        return html_str, {}

    soup = BeautifulSoup(html_str, "html.parser")
    dom_pos: dict[int, int] = {id(el): idx for idx, el in enumerate(soup.find_all(True))}
    headings = [h for h in soup.find_all(["h1", "h2", "h3", "h4"]) if not str(h.get("id") or "").startswith("toc-anchor-")]
    used_nodes: set[int] = set()
    matched_anchors: dict[int, str] = {}
    matched_dom_pos: dict[int, int] = {}
    unmatched: list[tuple] = []

    h_thresh = 0.76 if strict_mode else 0.52
    p_thresh = 0.78 if strict_mode else 0.62
    glued_thresh = 0.84 if strict_mode else 0.74

    # v1.7.7: kotwice nadane już wcześniej (np. w Etapie 1c) też wyznaczają okno — wpis szukany pojedynczo
    # nie może wylądować PRZED nagłówkiem poprzedniego rozdziału.
    entry_ids = {e[0] for e in chunk_toc_entries}
    for el_anc in soup.find_all(id=re.compile(r"^toc-anchor-\d+$")):
        try:
            k_anc = int(str(el_anc.get("id")).rsplit("-", 1)[1])
        except Exception:
            continue
        if k_anc not in entry_ids:
            matched_dom_pos.setdefault(k_anc, dom_pos.get(id(el_anc), 0))

    def _valid_window(toc_idx: int) -> tuple[int, int]:
        lo = max((pos for k, pos in matched_dom_pos.items() if k < toc_idx), default=-1)
        hi = min((pos for k, pos in matched_dom_pos.items() if k > toc_idx), default=10**9)
        return lo, hi

    # Krok 1: dopasowanie do istniejących nagłówków H1-H4 z wymuszeniem rosnącej kolejności w DOM
    for entry in chunk_toc_entries:
        toc_idx, tr_title, orig_title, orig_page = entry[0], entry[1], entry[2], entry[3]
        match_tr = entry[4] if len(entry) > 4 else tr_title
        norm_tr = _normalize_text(match_tr)
        norm_orig = _normalize_text(orig_title)
        lo_pos, hi_pos = _valid_window(toc_idx)
        best_h = None
        best_score = 0.0

        for h in headings:
            if id(h) in used_nodes:
                continue
            pos = dom_pos.get(id(h), 0)
            if not (lo_pos < pos < hi_pos):
                continue
            raw_h = h.get_text(" ", strip=True)
            h_text = _normalize_text(raw_h)
            if not h_text or _foreign_chapter_number(raw_h, tr_title):
                continue
            score = _heading_match_score(h_text, norm_tr, norm_orig)
            if score > best_score:
                best_score = score
                best_h = h

        if best_h is not None and best_score >= h_thresh:
            used_nodes.add(id(best_h))
            matched_dom_pos[toc_idx] = dom_pos.get(id(best_h), 0)
            anchor_id = f"toc-anchor-{toc_idx}"
            best_h["id"] = anchor_id
            _add_heading_class(best_h)
            best_h.string = tr_title
            matched_anchors[toc_idx] = anchor_id
        else:
            unmatched.append(entry)

    # Krok 2: dopasowanie do samodzielnych krótkich akapitów <p> w oknie (lo_pos, hi_pos)
    after_step2: list[tuple] = []
    if unmatched:
        short_ps = [
            p for p in soup.find_all("p")
            if not str(p.get("id") or "").startswith("toc-anchor-")
            and not p.find(["img", "svg", "math"])
            and 3 <= len(p.get_text(" ", strip=True)) <= 120
        ]
        for entry in unmatched:
            toc_idx, tr_title, orig_title, orig_page = entry[0], entry[1], entry[2], entry[3]
            match_tr = entry[4] if len(entry) > 4 else tr_title
            norm_tr = _normalize_text(match_tr)
            norm_orig = _normalize_text(orig_title)
            lo_pos, hi_pos = _valid_window(toc_idx)
            best_p = None
            best_score = 0.0
            for p in short_ps:
                if id(p) in used_nodes:
                    continue
                pos = dom_pos.get(id(p), 0)
                if not (lo_pos < pos < hi_pos):
                    continue
                raw_p = p.get_text(" ", strip=True)
                p_text = _normalize_text(raw_p)
                if not p_text or _foreign_chapter_number(raw_p, tr_title):
                    continue
                score = _heading_match_score(p_text, norm_tr, norm_orig)
                req_sc = max(0.84, p_thresh) if raw_p.endswith(".") else p_thresh
                if score >= req_sc and score > best_score:
                    best_score = score
                    best_p = p

            if best_p is not None:
                used_nodes.add(id(best_p))
                matched_dom_pos[toc_idx] = dom_pos.get(id(best_p), 0)
                anchor_id = f"toc-anchor-{toc_idx}"
                new_h = soup.new_tag("h2", id=anchor_id)
                _add_heading_class(new_h)
                new_h.string = tr_title
                best_p.replace_with(new_h)
                matched_anchors[toc_idx] = anchor_id
            else:
                after_step2.append(entry)

    # Krok 2b: rozcinanie tytułów sklejonych z pierwszym zdaniem akapitu w oknie (lo_pos, hi_pos)
    still_unmatched: list[tuple] = []
    if after_step2:
        all_ps = [
            p for p in soup.find_all("p")
            if id(p) not in used_nodes and not str(p.get("id") or "").startswith("toc-anchor-")
        ]
        for entry in after_step2:
            toc_idx, tr_title, orig_title, orig_page = entry[0], entry[1], entry[2], entry[3]
            match_tr = entry[4] if len(entry) > 4 else tr_title
            norm_tr = _normalize_text(match_tr)
            norm_orig = _normalize_text(orig_title)
            lo_pos, hi_pos = _valid_window(toc_idx)
            anchor_id = f"toc-anchor-{toc_idx}"
            did_split = False
            for p in all_ps:
                if id(p) in used_nodes:
                    continue
                pos = dom_pos.get(id(p), 0)
                if not (lo_pos < pos < hi_pos):
                    continue
                if _try_split_glued_heading_p(soup, p, tr_title, norm_tr, norm_orig, anchor_id, min_score=glued_thresh):
                    used_nodes.add(id(p))
                    matched_dom_pos[toc_idx] = pos
                    matched_anchors[toc_idx] = anchor_id
                    did_split = True
                    break
            if not did_split:
                still_unmatched.append(entry)

    # Krok 3: WYŁĄCZNIE cicha kotwica w oknie (lo_pos, hi_pos) — NIGDY nie wstawia obcego <h2> w środek zdań!
    p_start, p_end = page_range
    if allow_fallback_anchor and still_unmatched and p_start > 0:
        paragraphs = [p for p in soup.find_all("p") if len(p.get_text(strip=True)) > 0]

        def _in_soup(el) -> bool:
            # v1.7.8: element mógł zostać usunięty/podmieniony przy poprzednim wpisie TOC (decompose/replace_with)
            return el is not None and any(par is soup for par in el.parents)

        for entry in still_unmatched:
            toc_idx, tr_title, orig_page = entry[0], entry[1], entry[3]
            if not (p_start <= orig_page <= p_end):
                continue
            paragraphs = [p for p in paragraphs if _in_soup(p)]
            lo_pos, hi_pos = _valid_window(toc_idx)
            anchor_id = f"toc-anchor-{toc_idx}"
            target_p = None
            in_win = [p for p in paragraphs if lo_pos < dom_pos.get(id(p), 0) < hi_pos]
            cand_ps = in_win if in_win else [p for p in paragraphs if dom_pos.get(id(p), 0) >= lo_pos]
            if cand_ps:
                ratio = (orig_page - p_start) / max(1, (p_end - p_start + 1))
                t_idx = max(0, min(int(round(ratio * len(cand_ps))), len(cand_ps) - 1))
                target_p = cand_ps[t_idx]
                matched_dom_pos[toc_idx] = dom_pos.get(id(target_p), lo_pos + 1)
            # v1.7.6: odzyskanie WIDOCZNEGO nagłówka rozdziału (tytuł ze spisu treści, zgodny z glosariuszem):
            #  a) resztka nagłówka z numerem rozdziału ('19 przepustek', '14', <h2>14</h2>) w pobliżu → podmiana,
            #  b) pusty slot grafiki z Doclinga (tytuł złożony dużą czcionką uznany za obraz) w pobliżu → podmiana,
            #  c) w ostateczności nagłówek wstawiony przed akapitem wskazanym przez pozycję strony.
            heading_el = None
            if target_p is not None and cand_ps:
                try:
                    t_pos = cand_ps.index(target_p)
                except ValueError:
                    t_pos = 0
                near = cand_ps[max(0, t_pos - 8): t_pos + 9]
                near_ids = {id(x) for x in near}
                for hcand in soup.find_all(["h1", "h2", "h3", "h4", "p"]):
                    if id(hcand) in used_nodes or hcand.get("id"):
                        continue
                    if hcand.name == "p" and id(hcand) not in near_ids:
                        continue
                    if hcand.name != "p":
                        hp = dom_pos.get(id(hcand), -1)
                        if not (lo_pos < hp < hi_pos):
                            continue
                    htxt = hcand.get_text(" ", strip=True)
                    if _foreign_chapter_number(htxt, tr_title):
                        continue  # v1.7.7: numer INNEGO rozdziału ('5' nad 'Leki…') — nie podmieniaj
                    if 0 < len(htxt) <= 70 and re.match(r"^\d{1,3}\.?(?:\s+\S.*)?$", htxt) and not _text_ends_sentence(htxt.rstrip(".")):
                        heading_el = hcand
                        nxt_h = hcand.find_next_sibling()
                        if (
                            re.fullmatch(r"\d{1,3}\.?", htxt)
                            and nxt_h is not None and nxt_h.name in ("h1", "h2", "h3", "h4", "p")
                            and not nxt_h.get("id")
                            and 0 < len(nxt_h.get_text(" ", strip=True)) <= 60
                            and not _text_ends_sentence(nxt_h.get_text(" ", strip=True))
                        ):
                            nxt_h.decompose()  # sam numer + osobna linia tytułu → jeden nagłówek
                        break
                if heading_el is None:
                    for p_near in near:
                        prev_sl = p_near.find_previous_sibling()
                        if prev_sl is not None and prev_sl.name == "div" and "docling-image-slot" in (prev_sl.get("class") or []) and not prev_sl.find("img"):
                            target_p = p_near  # nagłówek ZA slotem (prawdziwa ilustracja zostaje, pusty slot zniknie)
                            break
            # v1.7.8: zanim wstawimy NOWY nagłówek — czy w oknie nie ma istniejącego, niedopasowanego nagłówka,
            # który jest tym samym tytułem przetłumaczonym inaczej? Wtedy tylko przypinamy do niego kotwicę
            # (bez dubla tytułu w tekście). Ważne przy wielkich spisach (Vivekananda: ~1500 rozdziałów).
            if heading_el is None:
                adopt_el, adopt_sc = None, 0.0
                n_tr, n_or = _normalize_text(tr_title), _normalize_text(entry[2] or tr_title)
                for hc in soup.find_all(["h1", "h2", "h3", "h4"]):
                    if id(hc) in used_nodes or hc.get("id"):
                        continue
                    hp = dom_pos.get(id(hc), -1)
                    if not (lo_pos < hp < hi_pos):
                        continue
                    htxt_a = hc.get_text(" ", strip=True)
                    if not htxt_a or len(htxt_a) > 160 or _foreign_chapter_number(htxt_a, tr_title):
                        continue
                    sc_a = _heading_match_score(_normalize_text(htxt_a), n_tr, n_or)
                    if sc_a >= 0.35 and sc_a > adopt_sc:
                        adopt_el, adopt_sc = hc, sc_a
                if adopt_el is not None:
                    adopt_el["id"] = anchor_id
                    _add_heading_class(adopt_el)
                    used_nodes.add(id(adopt_el))
                    matched_dom_pos[toc_idx] = dom_pos.get(id(adopt_el), lo_pos + 1)
                    matched_anchors[toc_idx] = anchor_id
                    continue
            new_h = soup.new_tag("h2", id=anchor_id)
            new_h.string = tr_title
            _add_heading_class(new_h)
            _add_heading_class(new_h, "toc-recovered-heading")
            if heading_el is not None and _in_soup(heading_el):
                heading_el.replace_with(new_h)
                used_nodes.add(id(new_h))
            elif target_p is not None and _in_soup(target_p):
                target_p.insert_before(new_h)
            else:
                soup.append(new_h)
            matched_anchors[toc_idx] = anchor_id

    # v1.7.7: sam numer rozdziału w osobnej linii nad nagłówkiem, który już ma ten numer w tytule → usuń dubel
    tr_by_idx = {e[0]: e[1] for e in chunk_toc_entries}
    for k_m, anc in matched_anchors.items():
        h_el = soup.find(id=anc)
        if h_el is not None:
            _drop_chapter_number_remnant(h_el, tr_by_idx.get(k_m, ""))

    return str(soup), matched_anchors


def enforce_global_toc_monotonic(
    chunk_sections: list[str],
    toc_meta: list[tuple[int, str, str]],
    toc_heading: str,
    max_local_reorder: int = 2,
) -> tuple[list[str], str, list[tuple[int, str, str]], dict]:
    """
    v1.7.5: GLOBALNA kontrola monotoniczności zakładek TOC w całym złożonym dokumencie (wszystkie paczki naraz).

    Gwarantuje, że kolejne zakładki spisu treści prowadzą do elementów w ściśle niemalejącej
    kolejności DOM całej książki (sekcja paczki, pozycja w sekcji):
      0) zakładki na całą paczkę (#chunk-N) zamieniane na ciche kotwice na początku sekcji,
         zdublowane id kotwic usuwane (zostaje wystąpienie pasujące do kolejności),
         cele <p> zamieniane na <h2> (krótki tytuł) lub cichą kotwicę przed akapitem;
      1) najdłuższy niemalejący podciąg pozycji (LNDS) zostaje bez zmian;
      2) lokalne przestawienia (np. zamienione numery stron w oryginalnym TOC PDF) z realnym nagłówkiem
         H1–H4 → przestawienie wpisu w spisie treści na właściwe miejsce (≤ max_local_reorder pozycji);
      3) pozostałe cofnięte / martwe kotwice → id zdjęte z błędnego elementu i nowa cicha kotwica
         wstawiona bezpośrednio za poprzednią zakładką (albo przed następną).
    Zwraca: (chunk_sections, nav_html, toc_meta, stats).
    """
    import bisect
    stats = {"reordered": 0, "relocated": 0, "dead_fixed": 0, "p_fixed": 0, "dups_removed": 0, "chunk_targets": 0, "remaining": 0}
    if not toc_meta or not chunk_sections:
        return chunk_sections, _render_toc_nav_html(toc_meta, toc_heading), toc_meta, stats

    soups: list[BeautifulSoup | None] = []
    for sec in chunk_sections:
        try:
            soups.append(BeautifulSoup(sec, "html.parser"))
        except Exception:
            soups.append(None)
    dirty: set[int] = set()

    def _find_sec_of(el) -> int:
        top = el
        while top.parent is not None:
            top = top.parent
        for si, sp in enumerate(soups):
            if sp is top:
                return si
        return -1

    def _index_ids() -> tuple[dict[str, list], dict[int, tuple[int, int]]]:
        occ: dict[str, list] = {}
        pos_of: dict[int, tuple[int, int]] = {}
        for si, sp in enumerate(soups):
            if sp is None:
                continue
            for di, el in enumerate(sp.find_all(True)):
                pos_of[id(el)] = (si, di)
                tid = el.get("id")
                if tid:
                    occ.setdefault(str(tid), []).append(el)
        return occ, pos_of

    def _new_silent(si: int, anchor_id: str):
        sp = soups[si]
        span = sp.new_tag("span", id=anchor_id, attrs={"class": "toc-silent-anchor"})
        span.string = "​"
        return span

    meta = [list(m) for m in toc_meta]
    movable = [i for i, m in enumerate(meta) if m[2] not in _TOC_SPECIAL_TARGETS]
    if not movable:
        return chunk_sections, _render_toc_nav_html(toc_meta, toc_heading), toc_meta, stats

    # Krok 0a: #chunk-N → cicha kotwica toc-anchor-* na początku sekcji (żeby każda zakładka miała własny punkt w DOM)
    occ, _ = _index_ids()
    used_ids = set(occ.keys())
    for i in movable:
        tid = meta[i][2]
        if not tid.startswith("chunk-"):
            continue
        els = occ.get(tid) or []
        if not els:
            continue
        sec_el = els[0]
        si = _find_sec_of(sec_el)
        if si < 0:
            continue
        new_id = f"toc-anchor-g{i}"
        while new_id in used_ids:
            new_id += "x"
        used_ids.add(new_id)
        span = _new_silent(si, new_id)
        # kolejne zakładki na tę samą paczkę: po już wstawionych kotwicach (zachowanie kolejności)
        last_silent = None
        for ch in sec_el.find_all("span", class_="toc-silent-anchor", recursive=False):
            if str(ch.get("id") or "").startswith("toc-anchor-g"):
                last_silent = ch
        if last_silent is not None:
            last_silent.insert_after(span)
        else:
            sec_el.insert(0, span)
        meta[i][2] = new_id
        dirty.add(si)
        stats["chunk_targets"] += 1

    # Krok 0b: zdublowane id + cele <p>
    occ, pos_of = _index_ids()
    last_pos = (-1, -1)
    chosen: dict[int, object] = {}
    for i in movable:
        tid = meta[i][2]
        els = occ.get(tid) or []
        if not els:
            continue
        el = els[0]
        if len(els) > 1:
            fit = [e for e in els if pos_of.get(id(e), (-1, -1)) >= last_pos]
            el = fit[0] if fit else els[0]
            for other in els:
                if other is not el:
                    del other["id"]
                    dirty.add(_find_sec_of(other))
                    stats["dups_removed"] += 1
        chosen[i] = el
        last_pos = max(last_pos, pos_of.get(id(el), last_pos))

    for i, el in list(chosen.items()):
        if (el.name or "").lower() != "p":
            continue
        si = _find_sec_of(el)
        txt = el.get_text(" ", strip=True)
        if 0 < len(txt) <= 110 and not el.find(["img", "svg", "math", "table"]) and not txt.endswith((".", ",", ";", ":")):
            el.name = "h2"
            _add_heading_class(el)
        else:
            anchor_id = el["id"]
            del el["id"]
            span = _new_silent(si, anchor_id)
            el.insert_before(span)
            chosen[i] = span
        dirty.add(si)
        stats["p_fixed"] += 1

    # Krok 1: LNDS po pozycjach globalnych
    _, pos_of = _index_ids()
    seq = [(i, pos_of.get(id(chosen[i]))) for i in movable if i in chosen and id(chosen[i]) in pos_of]
    n = len(seq)
    keep_set: set[int] = set()
    if n:
        tails_pos: list[tuple[int, int]] = []
        tails_idx: list[int] = []
        prev_link = [-1] * n
        for k, (_, p) in enumerate(seq):
            j = bisect.bisect_right(tails_pos, p)
            if j > 0:
                prev_link[k] = tails_idx[j - 1]
            if j == len(tails_pos):
                tails_pos.append(p)
                tails_idx.append(k)
            else:
                tails_pos[j] = p
                tails_idx[j] = k
        k = tails_idx[-1] if tails_idx else -1
        while k != -1:
            keep_set.add(seq[k][0])
            k = prev_link[k]

    kept_sorted = [i for i in movable if i in keep_set]
    kept_pos = [pos_of[id(chosen[i])] for i in kept_sorted]

    # Krok 2: lokalne przestawienia wpisów z realnym nagłówkiem
    reorder_set: set[int] = set()
    for i, p in seq:
        if i in keep_set:
            continue
        el = chosen[i]
        if (el.name or "").lower() not in ("h1", "h2", "h3", "h4"):
            continue
        r_orig = sum(1 for k_i in kept_sorted if k_i < i)
        r_new = bisect.bisect_right(kept_pos, p)
        if abs(r_new - r_orig) <= max_local_reorder:
            reorder_set.add(i)

    placed = [i for i in movable if i in keep_set or i in reorder_set]
    placed.sort(key=lambda i: (pos_of[id(chosen[i])], i))
    stats["reordered"] = len(reorder_set)

    # Krok 3: relokacja pozostałych (cofnięte lub martwe) — ciche kotwice za poprzednią zakładką
    relocate = [i for i in movable if i not in keep_set and i not in reorder_set]
    for i in relocate:
        preds = [j for j in placed if j < i]
        if preds:
            best_pred = max(preds)
            ins_at = placed.index(best_pred) + 1
            while ins_at < len(placed) and placed[ins_at] in relocate and placed[ins_at] < i:
                ins_at += 1
        else:
            ins_at = 0
        placed.insert(ins_at, i)

    for i in relocate:
        anchor_id = meta[i][2]
        old_el = chosen.get(i)
        if old_el is None:
            stats["dead_fixed"] += 1
        else:
            stats["relocated"] += 1
            o_si = _find_sec_of(old_el)
            if "toc-silent-anchor" in (old_el.get("class") or []):
                old_el.decompose()
            elif old_el.get("id") is not None:
                del old_el["id"]
            if o_si >= 0:
                dirty.add(o_si)
        k = placed.index(i)
        pred_el = chosen.get(placed[k - 1]) if k > 0 else None
        succ_el = None
        for j in placed[k + 1:]:
            if j in relocate and j > i:
                continue  # jeszcze nieprzeniesiona — jej stary element leży w złym miejscu
            cand = chosen.get(j)
            if cand is not None and cand.parent is not None:
                succ_el = cand
                break
        if pred_el is not None and pred_el.parent is not None:
            si = _find_sec_of(pred_el)
            span = _new_silent(si, anchor_id)
            pred_el.insert_after(span)
        elif succ_el is not None and succ_el.parent is not None:
            si = _find_sec_of(succ_el)
            span = _new_silent(si, anchor_id)
            succ_el.insert_before(span)
        else:
            si = next((s for s, sp in enumerate(soups) if sp is not None and sp.find("section")), -1)
            if si < 0:
                continue
            span = _new_silent(si, anchor_id)
            soups[si].find("section").insert(0, span)
        chosen[i] = span
        dirty.add(si)

    specials_front = []
    specials_back = []
    first_mov = movable[0]
    for i, m in enumerate(meta):
        if m[2] in _TOC_SPECIAL_TARGETS:
            (specials_front if i < first_mov else specials_back).append(i)
    new_order = specials_front + placed + specials_back
    new_meta = [(int(meta[i][0]), meta[i][1], meta[i][2]) for i in new_order]

    # Weryfikacja końcowa (ta sama reguła co analizator: pozycja < poprzedniej = poza kolejnością)
    _, pos_of = _index_ids()
    occ, _ = _index_ids()
    prev_p = None
    remaining = 0
    for _lvl, _t, tid in new_meta:
        if tid in _TOC_SPECIAL_TARGETS:
            continue
        els = occ.get(tid) or []
        if not els:
            remaining += 1
            continue
        p = pos_of.get(id(els[0]))
        if prev_p is not None and p < prev_p:
            remaining += 1
        else:
            prev_p = p
    stats["remaining"] = remaining

    out_sections = list(chunk_sections)
    for si in dirty:
        if 0 <= si < len(soups) and soups[si] is not None:
            out_sections[si] = str(soups[si])
    return out_sections, _render_toc_nav_html(new_meta, toc_heading), new_meta, stats


def strip_duplicate_toc_from_html(
    chunk_sections: list[str],
    toc_titles: list[str] | None = None,
) -> tuple[list[str], int]:
    """Usuwa z treści przetłumaczonej duplikat oryginalnego Spisu treści (w tym 'Indeks', sklejony na końcu akapitu 'Spis treści:' oraz bezgłowe bloki TOC), zachowując zdjęcia i prawdziwy Indeks alfabetyczny."""
    from bs4 import Tag

    cleaned_sections: list[str] = []
    removed_blocks = 0
    norm_known = [_normalize_text(_strip_existing_toc_number(t)) for t in (toc_titles or []) if len(_normalize_text(t)) >= 4]
    norm_known = list(dict.fromkeys(norm_known))
    norm_known_set = set(norm_known)

    # v1.7.8: indeks słów tytułów (5 pierwszych liter słowa ≥4 zn.) — porównanie rozmyte tylko z tytułami,
    # które mają wspólne słowo. Przy 1500 tytułach i dziesiątkach tysięcy krótkich linii (Vivekananda)
    # pełne porównanie każdej linii z każdym tytułem trwało godzinami.
    def _stem_keys(s_norm: str) -> set[str]:
        return {w[:5] for w in s_norm.split() if len(w) >= 4}

    _title_index: dict[str, list[int]] = {}
    _short_titles: list[int] = []
    for _i_kt, _kt in enumerate(norm_known):
        _keys = _stem_keys(_kt)
        if not _keys:
            _short_titles.append(_i_kt)
        for _k in _keys:
            _title_index.setdefault(_k, []).append(_i_kt)
    _match_cache: dict[str, bool] = {}
    _common_lim = max(30, int(len(norm_known) * 0.05))  # słowa obecne w wielu tytułach ('rozdział', 'tom') nie zawężają wyboru

    def _matches_known_toc_title(txt: str) -> bool:
        if not norm_known:
            return False
        t = re.sub(r"(?:[\.\s·•…\-–—]{2,}|(?:pag|str|p|s)\.\s*|\s+)\d{1,4}\s*$", "", (txt or "").strip(), flags=re.IGNORECASE).strip()
        nt = _normalize_text(_strip_existing_toc_number(t))
        if len(nt) < 4:
            return False
        if nt in _match_cache:
            return _match_cache[nt]
        if nt in norm_known_set:
            _match_cache[nt] = True
            return True
        cand_ids: set[int] = set(_short_titles)
        _keys_nt = [k for k in _stem_keys(nt) if k in _title_index]
        _rare = [k for k in _keys_nt if len(_title_index[k]) <= _common_lim]
        for _k in (_rare or _keys_nt):
            cand_ids.update(_title_index[_k])
        res = any(_heading_match_score(nt, norm_known[i_c], norm_known[i_c]) >= 0.64 for i_c in cand_ids)
        _match_cache[nt] = res
        return res

    def _looks_like_alpha_index_line(txt: str) -> bool:
        """Rozpoznaje wpis prawdziwego Indeksu rzeczowego (np. 'Medytacja, 12, 45-48')."""
        return bool(re.search(r",\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?(?:,\s*\d{1,4})+\s*$", (txt or "").strip()))

    def _looks_like_toc_line(txt: str) -> bool:
        t = (txt or "").strip()
        if not t or len(t) > 160:
            return False
        if _is_toc_entry_line(t, allow_single_space=True):
            return True
        if _matches_known_toc_title(t):
            return True
        if re.match(r"^\d{1,3}(?:\.\d+)*\s*[\.\)\-–—]\s+\S+", t) and len(t) <= 110 and not t.endswith((".", "!", "?")):
            return True
        return False

    def _is_passthrough_media(tag) -> bool:
        tname = (tag.name or "").lower()
        if tname in ("figure", "img"):
            return True
        cls = tag.get("class") or []
        if isinstance(cls, str):
            cls = cls.split()
        if "docling-image-slot" in cls or "scene-break" in cls:
            return True
        if tname == "div" and tag.find("img") and not tag.get_text(" ", strip=True):
            return True
        return False

    def _collect_item_texts(el) -> list[str]:
        tname = (el.name or "").lower()
        if tname in ("ul", "ol"):
            return [li.get_text(" ", strip=True) for li in el.find_all("li") if li.get_text(" ", strip=True)]
        if tname == "table":
            return [tr.get_text(" ", strip=True) for tr in el.find_all("tr") if tr.get_text(" ", strip=True)]
        txt = el.get_text(" ", strip=True)
        return [txt] if txt else []

    for sec in chunk_sections:
        if 'id="glossary-appendix"' in sec or 'class="colophon-box' in sec:
            cleaned_sections.append(sec)
            continue

        soup = BeautifulSoup(sec, "html.parser")
        if soup.find("div", class_="index-note") or len(soup.find_all("p", class_="index-entry")) >= 5:
            cleaned_sections.append(sec)
            continue

        changed = False

        # 1. Usuń wbudowane stare bloki <nav> ze spisem treści (poza naszym #toc-page)
        for nav_el in list(soup.find_all("nav")):
            if nav_el.get("id") == "toc-page":
                continue
            links = nav_el.find_all(["li", "a"])
            if len(links) >= 3:
                nav_el.decompose()
                removed_blocks += 1
                changed = True

        # 2. Usuń bloki zaczynające się od nagłówka Spis treści / Contents / Índice / Indeks (również gdy 'Spis treści:' jest doklejone na końcu akapitu Przedmowy!)
        for hdr in list(soup.find_all(["h1", "h2", "h3", "h4", "p"])):
            if hdr.parent is None:
                continue
            if str(hdr.get("id") or "").startswith("toc-anchor-"):
                continue
            raw_hdr = hdr.get_text(" ", strip=True)
            hdr_clean = raw_hdr.strip(" .:;-–—")
            is_strict_toc_hdr = bool(_TOC_HEADER_RE.fullmatch(hdr_clean))
            is_index_alias_hdr = (not is_strict_toc_hdr) and bool(_INDEX_TOC_ALIAS_RE.fullmatch(hdr_clean))
            glued_match = (not is_strict_toc_hdr and not is_index_alias_hdr and hdr.name == "p") and _GLUED_TRAILING_TOC_HDR_RE.search(raw_hdr)
            if not is_strict_toc_hdr and not is_index_alias_hdr and not glued_match:
                continue

            to_remove = []
            entry_count = 0
            known_title_hits = 0
            alpha_index_hits = 0
            sib = hdr.next_sibling
            while sib is not None:
                if not isinstance(sib, Tag):
                    if not str(sib).strip():
                        sib = sib.next_sibling
                        continue
                    break
                if str(sib.get("id") or "").startswith("toc-anchor-") or sib.find(id=re.compile(r"^toc-anchor-")):
                    break
                if _is_passthrough_media(sib):
                    # Przeskocz wstawione w środek zdjęcie (NIE usuwaj go!), ale kontynuuj czyszczenie linii TOC po nim
                    sib = sib.next_sibling
                    continue
                tname = (sib.name or "").lower()
                if tname in ("ul", "ol"):
                    lis = sib.find_all("li")
                    texts = [li.get_text(" ", strip=True) for li in lis if li.get_text(" ", strip=True)]
                    ref_lis = sum(1 for li in lis if _looks_like_toc_line(li.get_text(" ", strip=True)) or li.find("a"))
                    if len(lis) >= 3 and ref_lis / max(1, len(lis)) >= 0.45:
                        to_remove.append(sib)
                        entry_count += len(lis)
                        known_title_hits += sum(1 for x in texts if _matches_known_toc_title(x))
                        alpha_index_hits += sum(1 for x in texts if _looks_like_alpha_index_line(x))
                        sib = sib.next_sibling
                        continue
                    break
                if tname == "table":
                    trs = sib.find_all("tr")
                    texts = [tr.get_text(" ", strip=True) for tr in trs if tr.get_text(" ", strip=True)]
                    ref_trs = sum(1 for tr in trs if _looks_like_toc_line(tr.get_text(" ", strip=True)))
                    if len(trs) >= 3 and ref_trs / max(1, len(trs)) >= 0.45:
                        to_remove.append(sib)
                        entry_count += len(trs)
                        known_title_hits += sum(1 for x in texts if _matches_known_toc_title(x))
                        alpha_index_hits += sum(1 for x in texts if _looks_like_alpha_index_line(x))
                        sib = sib.next_sibling
                        continue
                    break
                if tname in ("p", "div", "h1", "h2", "h3", "h4"):
                    stxt = sib.get_text(" ", strip=True)
                    if not stxt and not sib.find("img"):
                        to_remove.append(sib)
                        sib = sib.next_sibling
                        continue
                    if stxt and len(stxt) <= 160 and (_looks_like_toc_line(stxt) or (sib.find("a") and len(stxt) <= 100)):
                        to_remove.append(sib)
                        entry_count += 1
                        if _matches_known_toc_title(stxt):
                            known_title_hits += 1
                        if _looks_like_alpha_index_line(stxt):
                            alpha_index_hits += 1
                        sib = sib.next_sibling
                        continue
                    break
                break

            should_drop = False
            if (is_strict_toc_hdr or glued_match) and entry_count >= 3:
                should_drop = True
            elif is_index_alias_hdr and entry_count >= 3:
                if alpha_index_hits / max(1, entry_count) < 0.35 and (
                    known_title_hits >= 3
                    or (known_title_hits >= 2 and known_title_hits / max(1, entry_count) >= 0.35)
                ):
                    should_drop = True

            if should_drop:
                if glued_match:
                    hdr.string = raw_hdr[:glued_match.start()].rstrip()
                else:
                    hdr.decompose()
                for el in to_remove:
                    el.decompose()
                removed_blocks += 1
                changed = True

        # 3. Kontynuacja lub „bezgłowy” duplikat Spisu treści (również z przemieszanymi <p>/<h2> oraz zdjęciem po drodze)
        if norm_known:
            for blk in list(soup.find_all(["ul", "ol", "table"])):
                if blk.parent is None or blk.find_parent("nav", id="toc-page"):
                    continue
                if blk.find(id=re.compile(r"^toc-anchor-")):
                    continue
                texts = _collect_item_texts(blk)
                if len(texts) < 4:
                    continue
                k_hits = sum(1 for x in texts if _matches_known_toc_title(x))
                a_hits = sum(1 for x in texts if _looks_like_alpha_index_line(x))
                avg_len = sum(len(x) for x in texts) / max(1, len(texts))
                if k_hits >= 4 and (k_hits / len(texts)) >= 0.55 and a_hits / len(texts) < 0.30 and avg_len <= 115:
                    blk.decompose()
                    removed_blocks += 1
                    changed = True

            # 3b. Zwarty ciąg krótkich <p>/<h1>/<h2>/<h3>/<h4> będących listą rozdziałów z TOC (przeskakuje media <figure>)
            cand_nodes = [
                el for el in soup.find_all(["p", "h1", "h2", "h3", "h4"])
                if el.parent is not None and not el.find_parent("nav", id="toc-page") and not el.find_parent("figure")
            ]
            run: list = []

            def _only_media_between(a, b) -> bool:
                cur = a.next_sibling
                while cur is not None:
                    if cur == b:
                        return True
                    if isinstance(cur, Tag):
                        if not _is_passthrough_media(cur) and cur.get_text(" ", strip=True):
                            return False
                    elif str(cur).strip():
                        return False
                    cur = cur.next_sibling
                return False

            def _flush_run(r_list: list):
                nonlocal removed_blocks, changed
                if len(r_list) < 4:
                    return
                texts = [el.get_text(" ", strip=True) for el in r_list]
                k_hits = sum(1 for x in texts if _matches_known_toc_title(x))
                p_hits = sum(1 for x in texts if _is_toc_entry_line(x, allow_single_space=True))
                a_hits = sum(1 for x in texts if _looks_like_alpha_index_line(x))
                if (k_hits >= 4 or (k_hits >= 3 and p_hits >= 2)) and ((k_hits + p_hits) / len(r_list)) >= 0.65 and a_hits / len(r_list) < 0.30:
                    # Ochrona: jeśli OSTATNI element serii to prawdziwy tytuł rozdziału stojący tuż przed treścią akapitu (>= 160 zn.) i NIE kończy się numerem strony, zostaw go!
                    while r_list:
                        last_el = r_list[-1]
                        last_txt = last_el.get_text(" ", strip=True)
                        nxt = last_el.find_next_sibling()
                        while nxt is not None and isinstance(nxt, Tag) and _is_passthrough_media(nxt):
                            nxt = nxt.find_next_sibling()
                        if (
                            nxt is not None
                            and nxt.name == "p"
                            and len(nxt.get_text(" ", strip=True)) >= 160
                            and not _is_toc_entry_line(last_txt, allow_single_space=True)
                        ):
                            r_list = r_list[:-1]
                        else:
                            break
                    if len(r_list) >= 4:
                        for el in r_list:
                            el.decompose()
                        removed_blocks += 1
                        changed = True

            for el in cand_nodes:
                if str(el.get("id") or "").startswith("toc-anchor-") or el.find(["img", "svg", "math"]):
                    _flush_run(run)
                    run = []
                    continue
                etxt = el.get_text(" ", strip=True)
                if etxt and len(etxt) <= 135 and _looks_like_toc_line(etxt):
                    if run and not _only_media_between(run[-1], el):
                        _flush_run(run)
                        run = []
                    run.append(el)
                else:
                    _flush_run(run)
                    run = []
            _flush_run(run)

        cleaned_sections.append(str(soup) if changed else sec)

    return cleaned_sections, removed_blocks
