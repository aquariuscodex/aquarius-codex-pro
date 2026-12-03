import os
import py_compile
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TRANS_PATH = os.path.join(SCRIPT_DIR, "aquarius_translator.py")
ANALYZE_PATH = os.path.join(SCRIPT_DIR, "analiza_backup.py")


def replace_func_block(src: str, start_marker: str, next_marker: str, new_block: str, label: str) -> tuple[str, bool]:
    i1 = src.find(start_marker)
    if i1 == -1:
        print(f"  ⚠️ [{label}] Nie znaleziono początku: {start_marker!r}")
        return src, False
    i2 = src.find(next_marker, i1 + len(start_marker))
    if i2 == -1:
        print(f"  ⚠️ [{label}] Nie znaleziono końca: {next_marker!r}")
        return src, False
    updated = src[:i1] + new_block.rstrip() + "\n\n\n" + src[i2:]
    print(f"  ✅ [{label}] Zaktualizowano.")
    return updated, True


NEW_CLEAN_AND_CONVERT = r'''def clean_and_convert_chunk(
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
                    frag = BeautifulSoup(_markdown_to_html(md_seg), "html.parser")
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
                    new_body_parts.append(_markdown_to_html(re.sub(r"\n{3,}", "\n\n", md_j).strip()))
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
        for p_tag in soup.body.find_all("p"):
            txt_p = p_tag.get_text(strip=True)
            if (
                txt_p.isdigit()
                or bool(re.fullmatch(r"(?:image\s*)+", txt_p, flags=re.IGNORECASE))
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
        for ul in list(soup.body.find_all("ul")):
            lis = ul.find_all("li", recursive=False)
            if not lis or ul.find("a"):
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
        body_html = soup.body.decode_contents()
        body_html = re.sub(
            r"<!--\s*image\s*-->",
            '<div class="docling-image-slot"></div>',
            body_html,
            flags=re.IGNORECASE,
        )
        return clean_spurious_latex_quotes(strip_aquarius_artifacts_html(body_html))

    return clean_spurious_latex_quotes(strip_aquarius_artifacts_html(raw_html_text))'''


NEW_DUP_VISUAL_SIG = r'''def _is_duplicate_visual_sig(
    sig: tuple[int, int, tuple[float, ...], float] | None,
    seen_sigs: list[tuple[int, int, tuple[float, ...], float]],
    max_dist: int = 12,
) -> bool:
    """Wykrywa identyczne oraz lekko przycięte/skompresowane duplikaty (Docling vs pypdf), chroniąc różne klatki sekwencji."""
    if sig is None:
        return False
    fh, ch, uv, asp = sig
    for pfh, pch, puv, pasp in seen_sigs:
        if (fh ^ pfh).bit_count() <= max_dist:
            return True
        if (ch ^ pch).bit_count() <= 10 and min(asp, pasp) / max(asp, pasp, 0.01) >= 0.75:
            return True
        if min(asp, pasp) / max(asp, pasp, 0.01) >= 0.76:
            corr = sum(a * b for a, b in zip(uv, puv))
            if corr >= 0.925 and (ch ^ pch).bit_count() <= 16:
                return True
    return False'''


NEW_HEADING_MATCH = r'''_ORDINAL_MAP = {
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
            # Skrócony tytuł TOC (np. 'Yin i Yang') w dłuższym nagłówku ('Korzystanie z relacji Yin i Yang')
            ref_kw = [w for w in ref.split() if len(w) >= 3]
            if len(ref_kw) >= 2 and all(w in c_words for w in ref_kw) and len(c) <= max(65, len(ref) * 4):
                ratio = max(ratio, 0.80)
            if ratio > best:
                best = ratio
    return best'''


NEW_STRIP_TOC_NUM = r'''def _strip_existing_toc_number(title: str) -> str:
    """Usuwa wyłącznie numerację z separatorem ('4. ', '2.1. ', '1) '), chroniąc liczby będące częścią tytułu ('12 PROGRESYWNYCH...')."""
    s = (title or "").strip()
    s = re.sub(r"^\s*\d+(?:\.\d+)*\s*[\.\)\-–—:]\s+", "", s)
    return s.strip()'''


NEW_SYNC_HEADINGS = r'''def sync_headings_with_toc(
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
            h_text = _normalize_text(h.get_text(" ", strip=True))
            if not h_text:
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
                if not p_text:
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

    # Krok 3: zapasowa kotwica z poszanowaniem kolejności (lo_pos, hi_pos)
    p_start, p_end = page_range
    if allow_fallback_anchor and still_unmatched and p_start > 0:
        empty_slots = soup.find_all("div", class_="docling-image-slot") if not has_real_images else []
        paragraphs = [p for p in soup.find_all("p") if len(p.get_text(strip=True)) > 0]
        for entry in still_unmatched:
            toc_idx, tr_title, orig_page = entry[0], entry[1], entry[3]
            if not (p_start <= orig_page <= p_end):
                continue
            lo_pos, hi_pos = _valid_window(toc_idx)
            anchor_id = f"toc-anchor-{toc_idx}"
            if empty_slots and orig_page <= p_start and lo_pos < dom_pos.get(id(empty_slots[0]), 0) < hi_pos:
                slot = empty_slots.pop(0)
                matched_dom_pos[toc_idx] = dom_pos.get(id(slot), 0)
                new_h = soup.new_tag("h2", id=anchor_id)
                _add_heading_class(new_h)
                new_h.string = tr_title
                slot.replace_with(new_h)
            else:
                target_p = None
                in_win = [p for p in paragraphs if lo_pos < dom_pos.get(id(p), 0) < hi_pos]
                cand_ps = in_win if in_win else [p for p in paragraphs if dom_pos.get(id(p), 0) >= lo_pos]
                if cand_ps:
                    ratio = (orig_page - p_start) / max(1, (p_end - p_start + 1))
                    t_idx = max(0, min(int(round(ratio * len(cand_ps))), len(cand_ps) - 1))
                    target_p = cand_ps[t_idx]
                    matched_dom_pos[toc_idx] = dom_pos.get(id(target_p), lo_pos + 1)
                if target_p is not None and not target_p.get("id"):
                    target_p["id"] = anchor_id
                else:
                    silent = soup.new_tag("span", id=anchor_id, attrs={"class": "toc-silent-anchor"})
                    silent.string = "\u200b"
                    if target_p is not None:
                        target_p.insert_before(silent)
                    else:
                        soup.append(silent)
            matched_anchors[toc_idx] = anchor_id

    return str(soup), matched_anchors'''


def patch_print_css(src: str) -> tuple[str, bool]:
    if "ACX_PRINT_FIX_V173" in src:
        print("  ℹ️ [print_css] Już obecny — pomijam.")
        return src, True

    idx_bar = src.find(".acx-reader-bar")
    if idx_bar == -1:
        print("  ⚠️ [print_css] Nie znaleziono '.acx-reader-bar' w aquarius_translator.py.")
        return src, False

    idx_style_end = src.find("</style>", idx_bar)
    if idx_style_end == -1:
        print("  ⚠️ [print_css] Nie znaleziono '</style>' po '.acx-reader-bar'.")
        return src, False

    snippet_window = src[max(0, idx_bar - 100):idx_style_end]
    doubled = "{{" in snippet_window
    o, c = ("{{", "}}") if doubled else ("{", "}")

    css_add = (
        f"\n/* ACX_PRINT_FIX_V173 */\n"
        f"@media print {o}\n"
        f"    .acx-reader-bar, #acx-reader-bar {o} display: none !important; visibility: hidden !important; height: 0 !important; margin: 0 !important; padding: 0 !important; {c}\n"
        f"    table.glossary-table thead {o} display: table-row-group !important; {c}\n"
        f"    table.glossary-table tr {o} break-inside: avoid; page-break-inside: avoid; {c}\n"
        f"{c}\n"
    )
    updated = src[:idx_style_end] + css_add + src[idx_style_end:]
    print(f"  ✅ [print_css] Wstrzyknięto @media print (klamry={'podwójne f-string' if doubled else 'zwykłe'}).")
    return updated, True


def patch_translator():
    if not os.path.isfile(TRANS_PATH):
        print(f"❌ Nie znaleziono {TRANS_PATH}")
        return False

    print(f"🔧 Łatanie: {TRANS_PATH}")
    bak = TRANS_PATH + ".v172.bak"
    shutil.copy2(TRANS_PATH, bak)
    with open(TRANS_PATH, "r", encoding="utf-8") as f:
        src = f.read()

    src, ok1 = replace_func_block(
        src,
        "def clean_and_convert_chunk(",
        "def extract_pdf_images(",
        NEW_CLEAN_AND_CONVERT,
        "clean_and_convert_chunk (JSON + image image)",
    )
    src, ok2 = replace_func_block(
        src,
        "def _is_duplicate_visual_sig(",
        "_OCR_BANNER_JUNK_RE = re.compile(",
        NEW_DUP_VISUAL_SIG,
        "_is_duplicate_visual_sig (dHash par zdjęć)",
    )
    src, ok3 = replace_func_block(
        src,
        "def _heading_match_score(",
        "_FRONT_MATTER_RE = re.compile(",
        NEW_HEADING_MATCH,
        "_heading_match_score (liczebniki porządkowe + skróty TOC)",
    )
    src, ok4 = replace_func_block(
        src,
        "def _strip_existing_toc_number(",
        "def _capitalize_toc_title(",
        NEW_STRIP_TOC_NUM,
        "_strip_existing_toc_number (ochrona '12 PROGRESYWNYCH...')",
    )
    src, ok5 = replace_func_block(
        src,
        "def sync_headings_with_toc(",
        "def build_html_toc(",
        NEW_SYNC_HEADINGS,
        "sync_headings_with_toc (monotoniczność zakładek DOM)",
    )
    src, ok6 = patch_print_css(src)

    with open(TRANS_PATH, "w", encoding="utf-8") as f:
        f.write(src)

    try:
        py_compile.compile(TRANS_PATH, doraise=True)
        print("  ✅ py_compile: aquarius_translator.py kompiluje się bezbłędnie!")
        return all((ok1, ok2, ok3, ok4, ok5, ok6))
    except Exception as e:
        print(f"  ❌ BŁĄD składni po łataniu ({e}) — przywracam kopię z {bak}!")
        shutil.copy2(bak, TRANS_PATH)
        return False


NEW_ANALYZE_HEADING_SCORE = r'''_ORDINAL_MAP = {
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
    return best'''


def patch_analyzer():
    if not os.path.isfile(ANALYZE_PATH):
        print(f"ℹ️ Pomijam analiza_backup.py (nie znaleziono w {SCRIPT_DIR}).")
        return True

    print(f"\n🔧 Łatanie: {ANALYZE_PATH}")
    bak = ANALYZE_PATH + ".v172.bak"
    shutil.copy2(ANALYZE_PATH, bak)
    with open(ANALYZE_PATH, "r", encoding="utf-8") as f:
        src = f.read()

    src, ok1 = replace_func_block(
        src,
        "def heading_match_score(",
        "def _strip_running_header_digits(",
        NEW_ANALYZE_HEADING_SCORE,
        "heading_match_score (skrócone tytuły TOC + liczebniki)",
    )

    old_pat = 'pat_o = re.compile(rf"(?<!\\w){re.escape(orig)}(?!\\w)", flags=re.IGNORECASE)'
    new_pat = 'pat_o = re.compile(rf"(?<![\\w(]){re.escape(orig)}(?![\\w)])", flags=re.IGNORECASE)'
    if old_pat in src:
        src = src.replace(old_pat, new_pat, 1)
        print("  ✅ [_compile_glossary_rules] Pomijanie oryginałów w nawiasie np. (8 Pieces of Brocade).")
        ok2 = True
    elif new_pat in src:
        print("  ℹ️ [_compile_glossary_rules] Już załatane.")
        ok2 = True
    else:
        print("  ⚠️ [_compile_glossary_rules] Nie znaleziono linii pat_o.")
        ok2 = False

    with open(ANALYZE_PATH, "w", encoding="utf-8") as f:
        f.write(src)

    try:
        py_compile.compile(ANALYZE_PATH, doraise=True)
        print("  ✅ py_compile: analiza_backup.py kompiluje się bezbłędnie!")
        return ok1 and ok2
    except Exception as e:
        print(f"  ❌ BŁĄD składni analiza_backup.py ({e}) — przywracam kopię z {bak}!")
        shutil.copy2(bak, ANALYZE_PATH)
        return False


if __name__ == "__main__":
    ok_t = patch_translator()
    ok_a = patch_analyzer()
    print("\n" + ("🎉 WSZYSTKIE ŁATKI v1.7.3 ZAINSTALOWANE POMYŚLNIE!" if (ok_t and ok_a) else "⚠️ Sprawdź ostrzeżenia powyżej."))
    sys.exit(0 if (ok_t and ok_a) else 1)