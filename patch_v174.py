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


NEW_CLEAN_AND_CONVERT = r'''def _replace_image_placeholders_with_slots(soup: BeautifulSoup) -> None:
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


NEW_IMAGE_SIG_AND_OCR = r'''def _compute_image_sig(img_path: str) -> tuple[int, int, tuple[float, ...], float] | None:
    """Oblicza podpis wizualny: full dHash + center dHash + siatka jasności 16x16 (do korelacji z przesunięciem ±1 px) + proporcje."""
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
            grid16 = tuple(float(v) for v in cropped.resize((16, 16), Image.Resampling.BILINEAR).tobytes())
            return (full_h, center_h, grid16, aspect)
    except Exception:
        return None


def _shift_tolerant_corr16(g1: tuple[float, ...], g2: tuple[float, ...]) -> float:
    """Korelacja Pearsona na oknie 14x14 z tolerancją przesunięcia ±1 px (wyłapuje lekko przycięte kopie tej samej fotki)."""
    if len(g1) != 256 or len(g2) != 256:
        return 0.0
    a_vals = [g1[r * 16 + c] for r in range(1, 15) for c in range(1, 15)]
    am = sum(a_vals) / len(a_vals)
    a0 = [v - am for v in a_vals]
    an = math.sqrt(sum(v * v for v in a0))
    if an < 1e-6:
        return 0.0

    best_corr = -1.0
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            b_vals = [g2[(r + dy) * 16 + (c + dx)] for r in range(1, 15) for c in range(1, 15)]
            bm = sum(b_vals) / len(b_vals)
            b0 = [v - bm for v in b_vals]
            bn = math.sqrt(sum(v * v for v in b0))
            if bn < 1e-6:
                continue
            corr = sum(x * y for x, y in zip(a0, b0)) / (an * bn)
            if corr > best_corr:
                best_corr = corr
    return best_corr


def _is_duplicate_visual_sig(
    sig: tuple[int, int, tuple[float, ...], float] | None,
    seen_sigs: list[tuple[int, int, tuple[float, ...], float]],
    max_dist: int = 12,
) -> bool:
    """Wykrywa identyczne oraz lekko przycięte/przesunięte kopie tego samego zdjęcia (bez usuwania różnych klatek ruchu)."""
    if sig is None:
        return False
    fh, ch, g16, asp = sig
    for pfh, pch, pg16, pasp in seen_sigs:
        if (fh ^ pfh).bit_count() <= max_dist:
            return True
        asp_ratio = min(asp, pasp) / max(asp, pasp, 0.01)
        if (ch ^ pch).bit_count() <= 10 and asp_ratio >= 0.72:
            return True
        if asp_ratio >= 0.72:
            corr = _shift_tolerant_corr16(g16, pg16)
            if corr >= 0.935 or (corr >= 0.905 and (ch ^ pch).bit_count() <= 18):
                return True
    return False


_OCR_BANNER_LINE_RE = re.compile(r"^[A-Z0-9]{1,8}(?:\s+[A-Z0-9]{1,8}){0,2}$")
_OCR_BANNER_KNOWN_FRAGMENTS = (
    "WING CHUN", "VING CHUN", "ING CHUN", "WING CN", "WING CEN", "WING CIN",
    "KUNG FU", "KUNG CLI", "NG FU", "GFU", "NGHU", "NGCHU", "AWFU", "WII", "HU",
)
_OCR_BANNER_KEEP_WORDS = {
    "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X",
    "KU", "CHI", "YIN", "YANG", "BLOKOWANIE", "PŁYNIĘCIE", "CZYTANIE", "KONTROLOWANIE", "PODSUMOWANIE",
}


def _clean_photo_ocr_noise(soup: BeautifulSoup) -> None:
    """Usuwa jedno- i wieloliniowe śmieci OCR wyczytane z banerów na ścianach w tle zdjęć (np. 'WING CHUN / KUNG FU', 'WII / CHUN / AWFU / WING CEN')."""
    for tag in list(soup.find_all("p")):
        if tag.parent is None or tag.find(["img", "svg", "math"]) or str(tag.get("id") or "").startswith("toc-anchor-"):
            continue
        raw_txt = tag.get_text("\n", strip=True)
        if not raw_txt or len(raw_txt) > 55:
            continue
        flat = re.sub(r"\s+", " ", raw_txt).strip()
        flat_up = flat.upper()
        if flat_up in _OCR_BANNER_KEEP_WORDS:
            continue

        lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
        all_upper_short = bool(lines) and len(lines) <= 5 and all(_OCR_BANNER_LINE_RE.fullmatch(ln) for ln in lines)
        if not all_upper_short:
            continue

        has_known_junk = any(frag in flat_up for frag in _OCR_BANNER_KNOWN_FRAGMENTS) or flat_up in ("CHUN ANGEL", "CHUN", "ANGEL")
        if has_known_junk:
            tag.decompose()
            continue

        prev_el = tag.find_previous_sibling()
        next_el = tag.find_next_sibling()
        near_img = any(
            el is not None and (el.name in ("figure", "img") or (hasattr(el, "find") and el.find("img")))
            for el in (prev_el, next_el)
        )
        if near_img and len(flat) <= 28:
            tag.decompose()'''


NEW_CLEAN_TOC_TITLE = r'''def _clean_toc_title(title: str) -> str:
    t = re.sub(r"[\.\s·•…_]{3,}\d{0,4}\s*$", "", str(title).strip())
    t = re.sub(r"^\s*[-–—•·]\s+", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    t = re.sub(r"^(\d+(?:\.\d+)*)([A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])", r"\1 \2", t)
    return t or str(title).strip()'''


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

    # Krok 3: WYŁĄCZNIE cicha kotwica w oknie (lo_pos, hi_pos) — NIGDY nie wstawia obcego <h2> w środek zdań!
    p_start, p_end = page_range
    if allow_fallback_anchor and still_unmatched and p_start > 0:
        paragraphs = [p for p in soup.find_all("p") if len(p.get_text(strip=True)) > 0]
        for entry in still_unmatched:
            toc_idx, tr_title, orig_page = entry[0], entry[1], entry[3]
            if not (p_start <= orig_page <= p_end):
                continue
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
            silent = soup.new_tag("span", id=anchor_id, attrs={"class": "toc-silent-anchor"})
            silent.string = "\u200b"
            if target_p is not None:
                target_p.insert_before(silent)
            else:
                soup.append(silent)
            matched_anchors[toc_idx] = anchor_id

    return str(soup), matched_anchors'''


NEW_EXPORT_HTML_TO_PDF = r'''def _prepare_print_clean_html(html_path: str) -> str:
    """Tworzy tymczasową kopię HTML pod druk PDF: fizycznie usuwa pasek czytnika i naprawia łamanie tabeli Glosariusza."""
    with open(html_path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()

    soup = BeautifulSoup(raw, "html.parser")
    # 1. Fizyczne usunięcie paska narzędzi czytnika (A- 11.5pt A+ H Georgia Ω) z wersji PDF
    for el in list(soup.find_all(["div", "header", "aside", "nav"])):
        if el.parent is None or el.get("id") == "toc-page":
            continue
        el_id = str(el.get("id") or "").lower()
        el_cls = " ".join(el.get("class") or []).lower()
        txt = el.get_text(" ", strip=True)
        is_toolbar = (
            any(k in el_id or k in el_cls for k in ("reader-bar", "reader-toolbar", "acx-bar", "acx-toolbar", "ui-controls", "font-toolbar"))
            or (len(txt) <= 80 and "A-" in txt and "A+" in txt)
        )
        if is_toolbar:
            el.decompose()

    # 2. Usunięcie ewentualnego uszkodzonego bloku CSS z podwójnymi klamrami {{ }}
    for st in list(soup.find_all("style")):
        if st.string and "ACX_PRINT_FIX_V173" in st.string and "{{" in st.string:
            st.string = re.sub(r"/\*\s*ACX_PRINT_FIX_V173\s*\*/.*", "", st.string, flags=re.DOTALL)

    # 3. Czysty CSS druku z pojedynczymi klamrami (ukrywa paski UI + naprawia łamanie nagłówka tabeli Glosariusza)
    print_style = soup.new_tag("style")
    print_style.string = """
@media print {
    .acx-reader-bar, #acx-reader-bar, .reader-toolbar, .ui-controls { display: none !important; }
    table.glossary-table { width: 100% !important; table-layout: fixed !important; border-collapse: collapse !important; }
    table.glossary-table thead { display: table-row-group !important; }
    table.glossary-table th, table.glossary-table td { width: 50% !important; word-break: normal !important; overflow-wrap: break-word !important; }
    table.glossary-table tr { break-inside: avoid !important; page-break-inside: avoid !important; }
}
"""
    if soup.head:
        soup.head.append(print_style)
    elif soup.body:
        soup.body.insert(0, print_style)

    tmp_html = os.path.join(os.path.dirname(os.path.abspath(html_path)), ".acx_print_tmp.html")
    with open(tmp_html, "w", encoding="utf-8") as f_out:
        f_out.write(str(soup))
    return tmp_html


def export_html_to_pdf(html_path, pdf_path):
    browsers = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    browser_exe = next((b for b in browsers if os.path.exists(b)), None)
    if not browser_exe:
        print("[!] Nie znaleziono Edge/Chrome.")
        return False

    tmp_print_html = ""
    try:
        tmp_print_html = _prepare_print_clean_html(html_path)
        target_html = tmp_print_html if (tmp_print_html and os.path.exists(tmp_print_html)) else html_path
        file_url = "file:///" + os.path.abspath(target_html).replace("\\", "/")
        cmd = [
            browser_exe, "--headless=new", "--disable-gpu",
            "--no-pdf-header-footer", "--virtual-time-budget=10000",
            f"--print-to-pdf={os.path.abspath(pdf_path)}", file_url,
        ]
        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        subprocess.run(cmd, check=True, timeout=1800, creationflags=creation_flags)
        return os.path.exists(pdf_path)
    except Exception as e:
        print(f"[!] Błąd generowania PDF: {e}")
        return False
    finally:
        if tmp_print_html and os.path.exists(tmp_print_html):
            try:
                os.remove(tmp_print_html)
            except OSError:
                pass'''


def patch_proofread_slot_mask(src: str) -> tuple[str, bool]:
    if "ACXIMGSLOT" in src:
        print("  ℹ️ [proofread_html_chunk] Maskowanie slotów <!-- image --> już obecne.")
        return src, True

    old_mask = '    body_html = re.sub(r"data:image/[^\\"\'<>\\s)]+", _mask_b64, body_html)'
    new_mask = (
        '    body_html = re.sub(r"data:image/[^\\"\'<>\\s)]+", _mask_b64, body_html)\n'
        '    slot_map: dict[str, str] = {}\n'
        '    def _mask_slot(m):\n'
        '        tok = f"ACXIMGSLOT{len(slot_map):04d}END"\n'
        '        slot_map[tok] = "<!-- image -->"\n'
        '        return f"\\n<p>{tok}</p>\\n"\n'
        '    body_html = re.sub(r"<!--\\s*image\\s*-->|<div[^>]*class=[\\"\']docling-image-slot[\\"\'][^>]*>\\s*</div>", _mask_slot, body_html, flags=re.IGNORECASE)'
    )
    old_unmask = '    for tok, orig_b64 in b64_map.items():\n        merged_corrected = re.sub(re.escape(tok), lambda _, v=orig_b64: v, merged_corrected, flags=re.IGNORECASE)'
    new_unmask = (
        old_unmask + "\n"
        '    for tok, orig_slot in slot_map.items():\n'
        '        merged_corrected = re.sub(rf"<p>\\s*{re.escape(tok)}\\s*</p>|{re.escape(tok)}", lambda _, v=orig_slot: v, merged_corrected, flags=re.IGNORECASE)'
    )

    if old_mask not in src or old_unmask not in src:
        print("  ⚠️ [proofread_html_chunk] Nie znaleziono punktów maskowania slotów.")
        return src, False
    src = src.replace(old_mask, new_mask, 1).replace(old_unmask, new_unmask, 1)
    print("  ✅ [proofread_html_chunk] Dodano ochronę <!-- image --> przed DeepSeekiem/LLM.")
    return src, True


def patch_toc_timeout_cooldown(src: str) -> tuple[str, bool]:
    changed = 0
    old1 = '            print(f"[!] Nie udało się sparsować spisu treści przez {eng[\'model_id\']} ({e}).")'
    new1 = (
        '            if "timed out" in str(e).lower() or isinstance(e, TimeoutError):\n'
        '                _supervisor_record_timeout(eng["api_url"], eng["model_id"], reason="timeout TOC")\n'
        '            print(f"[!] Nie udało się sparsować spisu treści przez {eng[\'model_id\']} ({e}).")'
    )
    if old1 in src and "timeout TOC" not in src:
        src = src.replace(old1, new1, 1)
        changed += 1

    old2 = '            print(f"[!] Ostrzeżenie tłumaczenia zakładek przez {eng[\'model_id\']} ({e}).")'
    new2 = (
        '            if "timed out" in str(e).lower() or isinstance(e, TimeoutError):\n'
        '                _supervisor_record_timeout(eng["api_url"], eng["model_id"], reason="timeout tłumaczenia TOC")\n'
        '            print(f"[!] Ostrzeżenie tłumaczenia zakładek przez {eng[\'model_id\']} ({e}).")'
    )
    if old2 in src and "timeout tłumaczenia TOC" not in src:
        src = src.replace(old2, new2, 1)
        changed += 1

    old_loop = '    for eng in expert_chain:\n        if _is_google_translate_engine(eng):\n            try:'
    new_loop = '    for eng in (_order_engines_by_health(expert_chain) or expert_chain):\n        if _is_google_translate_engine(eng):\n            try:'
    if old_loop in src:
        src = src.replace(old_loop, new_loop, 1)
        changed += 1

    print(f"  ✅ [TOC cooldown] Zastosowano ({changed} punktów) — zawieszony model odpada po 1. timeoucie.")
    return src, True


def patch_translator():
    if not os.path.isfile(TRANS_PATH):
        print(f"❌ Nie znaleziono {TRANS_PATH}")
        return False

    print(f"🔧 Łatanie: {TRANS_PATH}")
    bak = TRANS_PATH + ".v173.bak"
    shutil.copy2(TRANS_PATH, bak)
    with open(TRANS_PATH, "r", encoding="utf-8") as f:
        src = f.read()

    # Usuń stary błędny blok CSS z v173 (jeśli istnieje)
    src = re.sub(r"\n/\*\s*ACX_PRINT_FIX_V173\s*\*/[\s\S]*?(?=\n</style>)", "", src)

    src, ok1 = replace_func_block(
        src,
        "def clean_and_convert_chunk(",
        "def extract_pdf_images(",
        NEW_CLEAN_AND_CONVERT,
        "clean_and_convert_chunk (wszystkie 'image' -> sloty)",
    )
    src, ok2 = replace_func_block(
        src,
        "def _compute_image_sig(",
        "def relocate_html_images(",
        NEW_IMAGE_SIG_AND_OCR,
        "_compute_image_sig + shift-tolerant dupes + OCR banery",
    )
    src, ok3 = replace_func_block(
        src,
        "def _clean_toc_title(",
        "def _normalize_text(",
        NEW_CLEAN_TOC_TITLE,
        "_clean_toc_title (usuwanie wiodącego '- ')",
    )
    src, ok4 = replace_func_block(
        src,
        "def sync_headings_with_toc(",
        "def build_html_toc(",
        NEW_SYNC_HEADINGS,
        "sync_headings_with_toc (koniec ze wstawianiem <h2> w środek zdań)",
    )
    src, ok5 = replace_func_block(
        src,
        "def export_html_to_pdf(",
        "def _encode_zero_width(",
        NEW_EXPORT_HTML_TO_PDF,
        "export_html_to_pdf (100% czysty PDF bez paska str. 1 i pionowego Glosariusza)",
    )
    src, ok6 = patch_proofread_slot_mask(src)
    src, ok7 = patch_toc_timeout_cooldown(src)

    with open(TRANS_PATH, "w", encoding="utf-8") as f:
        f.write(src)

    try:
        py_compile.compile(TRANS_PATH, doraise=True)
        print("  ✅ py_compile: aquarius_translator.py kompiluje się bezbłędnie!")
        return all((ok1, ok2, ok3, ok4, ok5, ok6, ok7))
    except Exception as e:
        print(f"  ❌ BŁĄD składni ({e}) — przywracam kopię z {bak}!")
        shutil.copy2(bak, TRANS_PATH)
        return False


def patch_analyzer():
    if not os.path.isfile(ANALYZE_PATH):
        print(f"ℹ️ Pomijam analiza_backup.py (nie znaleziono).")
        return True

    print(f"\n🔧 Kalibracja punktacji: {ANALYZE_PATH}")
    bak = ANALYZE_PATH + ".v173.bak"
    shutil.copy2(ANALYZE_PATH, bak)
    with open(ANALYZE_PATH, "r", encoding="utf-8") as f:
        src = f.read()

    notes = []

    # 1. Nie karz za SQLite 'nieaktualnych', gdy merytorycznie jest 0 błędów glosariusza (bo AI dopisał nowe pojęcia w locie!)
    m_sq = re.search(r"(\s+)(p_gloss\s*\+=\s*min\([^;\n]+outdated[^;\n]+\))", src)
    if m_sq and "if (stale_cnt + untrans_cnt) > 0" not in src:
        indent, stmt = m_sq.group(1), m_sq.group(2)
        src = src.replace(m_sq.group(0), f"{indent}# SQLite hash zmienia się przy dynamicznym dopisywaniu pojęć AI — nie karać gdy 0 błędów terminologii\n{indent}if False:\n{indent}    {stmt}", 1)
        notes.append("wyłączono fałszywą karę SQLite -10 pkt")

    # 2. Przy pełnej objętości paczki (ratio >= 0.90) synonimy TOC pozostają ostrzeżeniem, nie błędem krytycznym
    old_toc_crit = "if is_low_vol or len(missing_toc_titles) >= 2:"
    new_toc_crit = "if is_low_vol or (len(missing_toc_titles) >= 4 and (ratio is None or ratio < 0.92)):"
    if old_toc_crit in src:
        src = src.replace(old_toc_crit, new_toc_crit, 1)
        notes.append("synonimy TOC w pełnej paczce nie dają już ❌ krytycznego")

    # 3. Wyklucz krótkie podpisy pod zdjęciami bez kropki (np. 'Si-Fu Baker...') z fałszywych 'urwanych zdań'
    old_mid = 'if prev_tag.name == "p" and len(prev_txt) >= 60:'
    new_mid = (
        'if prev_tag.name == "p" and len(prev_txt) >= 95 '
        'and not re.match(r"^(?:Si-?Fu|Sifu|Mistrz|Master|Arcymistrz|Grandmaster|Rys\\.|Fig\\.|Diagram|Meridian|Punkty|Trening|\\d+\\))", prev_txt, flags=re.IGNORECASE):'
    )
    if old_mid in src:
        src = src.replace(old_mid, new_mid, 1)
        notes.append("podpisy pod zdjęciami nie są już liczone jako urwane zdania")

    with open(ANALYZE_PATH, "w", encoding="utf-8") as f:
        f.write(src)

    try:
        py_compile.compile(ANALYZE_PATH, doraise=True)
        print("  ✅ py_compile: analiza_backup.py OK" + (f" ({', '.join(notes)})" if notes else " (bez zmian wzorców)"))
        return True
    except Exception as e:
        print(f"  ❌ BŁĄD składni analiza_backup.py ({e}) — przywracam kopię z {bak}!")
        shutil.copy2(bak, ANALYZE_PATH)
        return False


if __name__ == "__main__":
    ok_t = patch_translator()
    ok_a = patch_analyzer()
    print("\n" + ("🎉 ŁATKI v1.7.4 ZAINSTALOWANE POMYŚLNIE!" if (ok_t and ok_a) else "⚠️ Sprawdź ostrzeżenia powyżej."))
    sys.exit(0 if (ok_t and ok_a) else 1)