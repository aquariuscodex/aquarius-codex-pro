"""Docling PDF markdown extraction, prefetching, running-header & printed-TOC detection."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import difflib
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
from bs4 import BeautifulSoup
from pypdf import PdfReader

from acx_core import runtime
from acx_core.builders.toc_builder import _INDEX_TOC_ALIAS_RE, _TOC_HEADER_RE, _is_toc_entry_line
from acx_core.extractors.pdf_splitter import (
    compute_pdf_page_hash,
    load_page_cache,
    save_page_cache,
    write_clean_pdf_slice,
)
from acx_core.extractors.pypdf_fallback import (
    extract_chunk_scene_break_ratios as extract_chunk_scene_break_ratios_core,
    inject_scene_breaks as inject_scene_breaks_core,
    page_script_tokens,
    pdf_script_map,
    restore_scripts_in_text,
)
from acx_core.quality.text_cleaner import strip_repeating_copyright_footers_md
from acx_core.shared.html_utils import (
    _heading_match_score,
    _normalize_text,
    _strip_running_header_digits,
)
from acx_core.shared.latex import repair_latex_control_chars

logger = logging.getLogger(__name__)

_DOCLING_STATE = {"timeouts": 0, "formula_off": False, "off": False, "timed_out_hashes": set()}
_DOCLING_LOCK = threading.Lock()
DOCLING_CONSECUTIVE_TIMEOUT_LIMIT = 2


def compute_chunk_pages_hash(chunk_pdf_path: str) -> str:
    """Deterministyczny 24-znakowy SHA-256 zawartości wszystkich stron paczki PDF (do globalnego cache _cache/pages/)."""
    if not chunk_pdf_path or not os.path.isfile(chunk_pdf_path):
        return ""
    try:
        reader = PdfReader(chunk_pdf_path)
        h = hashlib.sha256()
        for pg in reader.pages:
            h.update(compute_pdf_page_hash(pg).encode("ascii"))
            h.update(b"|")
        return h.hexdigest()[:24]
    except Exception:
        return ""


def _docling_state_path(chunk_pdf_path: str) -> str:
    base = re.sub(r"_chunk_\d+\.pdf$", "", chunk_pdf_path or "", flags=re.IGNORECASE)
    return base + "_docling_state.json"


def _docling_state_load(chunk_pdf_path: str) -> None:
    if _DOCLING_STATE.get("_loaded"):
        return
    _DOCLING_STATE["_loaded"] = True
    try:
        with open(_docling_state_path(chunk_pdf_path), "r", encoding="utf-8") as fh:
            d = json.load(fh) or {}
        if d.get("formula_off"):
            _DOCLING_STATE["formula_off"] = True
        if d.get("off"):
            _DOCLING_STATE["off"] = True
        if _DOCLING_STATE["off"]:
            print("  ⏭️ Docling wyłączony dla tej książki (zapamiętane z poprzedniej sesji) — układ czyta pypdf.", flush=True)
        elif _DOCLING_STATE["formula_off"]:
            print("  🧪 Docling bez rozpoznawania wzorów dla tej książki (zapamiętane z poprzedniej sesji).", flush=True)
    except Exception:
        logger.debug("Loading Docling state file failed", exc_info=True)


def _docling_state_save(chunk_pdf_path: str) -> None:
    try:
        with open(_docling_state_path(chunk_pdf_path), "w", encoding="utf-8") as fh:
            json.dump({"formula_off": _DOCLING_STATE["formula_off"], "off": _DOCLING_STATE["off"]}, fh)
    except Exception as err:
        logger.warning("Nie udało się zapisać stanu Docling dla książki: %s", err)


def _docling_pics_cache_path(chunk_pdf_path: str, scientific_mode: bool = False) -> str:
    """Path to Docling picture map beside Markdown cache (separate file in scientific mode)."""
    return chunk_pdf_path + (".docling_sci_pics.json" if scientific_mode else ".docling_pics.json")


def load_docling_pics(chunk_pdf_path: str, scientific_mode: bool = False) -> list[dict] | None:
    """List of Docling pictures in Markdown <!-- image --> order: {'page': page_no, 'bbox': [l,t,r,b]}."""
    if not chunk_pdf_path:
        return None
    for sci_flag in (scientific_mode, not scientific_mode):
        pth = _docling_pics_cache_path(chunk_pdf_path, scientific_mode=sci_flag)
        if not os.path.exists(pth):
            continue
        try:
            with open(pth, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list) and all(isinstance(d, dict) for d in data):
                return data
        except Exception:
            logger.debug("Loading cached Docling pictures failed", exc_info=True)
    return None

def is_index_text(text: str) -> bool:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 5:
        return False

    has_index_header = any(
        re.fullmatch(r"(index|indeks|skorowidz|register|indice|индекс|указатель)", ln.lower())
        for ln in lines[:10]
    )
    lines_with_page_refs = sum(
        1 for ln in lines
        if re.search(r",\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?(?:,\s*\d{1,4})*\s*$", ln)
    )
    ratio = lines_with_page_refs / len(lines)
    return has_index_header or ratio >= 0.35


# _TOC_HEADER_RE, _INDEX_TOC_ALIAS_RE imported from acx_core.builders.toc_builder above.


# _strip_running_header_digits imported from acx_core.shared.html_utils above.


def _rh_fuzzy_in(rem_norm: str, running_headers: set[str] | None) -> bool:
    """v1.7.9b: żywa pagina zniekształcona przez OCR („Fr iedrich Jüergenson”, „Jürgenson”) też jest paginą."""
    if not rem_norm or not running_headers:
        return False
    if rem_norm in running_headers:
        return True
    a = rem_norm.replace(" ", "")
    if len(a) < 6:
        return False
    for ref in running_headers:
        b = (ref or "").replace(" ", "")
        if len(b) < 6:
            continue
        if a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.82:
            return True
    return False


def detect_running_headers(pdf_path: str) -> set[str]:
    """Wykrywa powtarzające się żywe paginy (np. '2 - Autor', '5- TYTUŁ') z górnych/dolnych linii PDF."""
    try:
        reader = PdfReader(pdf_path)
    except Exception:
        return set()
    total = len(reader.pages)
    if total < 3:
        return set()
    max_scan = min(40, total)
    counts: Counter = Counter()
    for p_idx in range(1, max_scan):
        lines = [ln.strip() for ln in (reader.pages[p_idx].extract_text() or "").splitlines() if ln.strip()]
        if not lines:
            continue
        edge_lines = [lines[0]] if len(lines) == 1 else [lines[0], lines[-1]]
        seen_on_page: set[str] = set()
        for ln in edge_lines:
            if len(ln) > 120:
                continue
            rem = _strip_running_header_digits(ln)
            norm = _normalize_text(rem)
            if 4 <= len(norm) <= 90 and norm not in seen_on_page:
                seen_on_page.add(norm)
                counts[norm] += 1
    min_occ = 2 if max_scan <= 15 else 3
    return {norm for norm, c in counts.items() if c >= min_occ}


# _is_toc_entry_line imported from acx_core.builders.toc_builder above.


def detect_printed_toc_pages(
    pdf_path: str,
    running_headers: set[str] | None = None,
    toc_titles: list[str] | None = None,
) -> set[int]:
    """Zwraca zbiór 1-bazowych numerów stron będących czystym drukowanym Spisem treści (początek i koniec książki)."""
    try:
        reader = PdfReader(pdf_path)
    except Exception:
        return set()
    total = len(reader.pages)
    if total < 2:
        return set()
    rh = running_headers or set()
    norm_titles = list(dict.fromkeys(_normalize_text(t) for t in (toc_titles or []) if len(_normalize_text(t)) >= 4))
    pure_toc_pages: set[int] = set()

    # v1.7.9: indeks rdzeni słów tytułów TOC — przy ~1500 tytułach (Vivekananda) porównywanie każdej linii
    # z każdym tytułem zajmowało ~9 minut; teraz porównujemy tylko z tytułami o wspólnych słowach.
    title_set = set(norm_titles)
    stem_idx: dict[str, list[int]] = {}
    for ti, nt in enumerate(norm_titles):
        for w in set(nt.split()):
            if len(w) >= 3:
                stem_idx.setdefault(w[:5], []).append(ti)
    _match_cache: dict[str, bool] = {}

    def _title_like(rem_norm: str) -> bool:
        if not rem_norm:
            return False
        if rem_norm in title_set:
            return True
        if rem_norm in _match_cache:
            return _match_cache[rem_norm]
        counts: dict[int, int] = {}
        for w in set(rem_norm.split()):
            if len(w) >= 3:
                for ti in stem_idx.get(w[:5], ()):
                    counts[ti] = counts.get(ti, 0) + 1
        cands = sorted(counts, key=lambda k: -counts[k])[:40]
        res = any(_heading_match_score(rem_norm, norm_titles[ti], norm_titles[ti]) >= 0.72 for ti in cands)
        _match_cache[rem_norm] = res
        return res

    def _scan_range(indices: list[int], is_back: bool = False):
        toc_active = False
        for p_idx in indices:
            lines = [ln.strip() for ln in (reader.pages[p_idx].extract_text() or "").splitlines() if ln.strip()]
            if not lines:
                continue
            full_txt = "\n".join(lines)
            page_ref_cnt = 0
            title_match_cnt = 0
            numbered_cnt = 0
            non_toc_prose_chars = 0
            has_toc_kw = bool(_TOC_HEADER_RE.search(full_txt))
            if not has_toc_kw:
                # Na końcu książki słowo „Index” to niemal zawsze alfabetyczny indeks rzeczowy, nie spis treści
                for ln in lines[:5]:
                    cleaned_hdr = ln.strip(" .:;-–—")
                    if _INDEX_TOC_ALIAS_RE.fullmatch(cleaned_hdr):
                        if is_back and cleaned_hdr.lower() == "index":
                            continue
                        has_toc_kw = True
                        break

            for ln in lines:
                rem_norm = _normalize_text(_strip_running_header_digits(ln))
                if rem_norm in rh or ln.isdigit():
                    continue
                if _TOC_HEADER_RE.fullmatch(ln.strip(" .:;-–—")):
                    continue
                if _is_toc_entry_line(ln, max_page=total, allow_single_space=(has_toc_kw or toc_active)):
                    page_ref_cnt += 1
                elif norm_titles and len(ln) <= 120 and _title_like(rem_norm):
                    title_match_cnt += 1
                elif re.match(r"^\d{1,3}\s*[-–—.]\s+\S+", ln) and len(ln) <= 95:
                    numbered_cnt += 1
                elif len(ln) > 25:
                    non_toc_prose_chars += len(ln)

            strong_toc_cnt = page_ref_cnt + title_match_cnt
            total_toc_cnt = strong_toc_cnt + (numbered_cnt if (has_toc_kw or toc_active) else 0)

            alpha_idx_lines = sum(1 for ln in lines if re.search(r",\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?(?:,\s*\d{1,4})+\s*$", ln))
            single_idx_lines = sum(1 for ln in lines if re.search(r",\s*\d{1,4}\s*$", ln)) if is_back else 0
            is_real_alpha_index = (alpha_idx_lines >= 4 or (is_back and single_idx_lines >= 6)) and title_match_cnt < 3
            if is_back and not has_toc_kw and title_match_cnt < 3:
                # Na końcu długiej książki (np. podręcznik 1200 str.) wymagamy realnego dopasowania tytułów TOC
                is_real_alpha_index = True
            is_toc_candidate = (not is_real_alpha_index) and (
                (has_toc_kw and total_toc_cnt >= 3)
                or (toc_active and total_toc_cnt >= 3)
                or (not toc_active and strong_toc_cnt >= 5)
            )
            if is_toc_candidate:
                toc_active = True
                if non_toc_prose_chars < 220:
                    pure_toc_pages.add(p_idx + 1)
            elif toc_active:
                break

    front_indices = list(range(min(30, total)))
    _scan_range(front_indices, is_back=False)
    if total > 30:
        back_start = max(30, total - 15)
        _scan_range(list(range(back_start, total)), is_back=True)

    return pure_toc_pages


_PDF_READER_TLS = threading.local()


def _cached_pdf_reader(pdf_path: str) -> PdfReader:
    """v1.7.8: jeden PdfReader na plik (i wątek) zamiast otwierania 2400-stronicowego PDF setki razy."""
    try:
        key = (os.path.abspath(pdf_path), os.path.getmtime(pdf_path))
    except OSError:
        key = (os.path.abspath(pdf_path), 0.0)
    cache = getattr(_PDF_READER_TLS, "cache", None)
    if cache is None:
        cache = {}
        _PDF_READER_TLS.cache = cache
    rd = cache.get(key)
    if rd is None:
        if len(cache) > 3:
            cache.clear()
        rd = PdfReader(pdf_path)
        cache[key] = rd
    return rd


# page_script_tokens, pdf_script_map, restore_scripts_in_text imported from acx_core.extractors.pypdf_fallback above.


def extract_pages_raw_text(
    pdf_path: str,
    start_page_1based: int,
    end_page_1based: int,
    skip_pages: set[int] | None = None,
    running_headers: set[str] | None = None,
) -> str:
    try:
        reader = _cached_pdf_reader(pdf_path)
        pages_text = []
        skip_s = skip_pages or set()
        rh = running_headers or set()
        for p_num in range(start_page_1based, end_page_1based + 1):
            if p_num in skip_s:
                continue
            p_idx = p_num - 1
            if 0 <= p_idx < len(reader.pages):
                raw_p = reader.pages[p_idx].extract_text() or ""
                if rh and raw_p:
                    p_lines = raw_p.splitlines()
                    if p_lines and _normalize_text(_strip_running_header_digits(p_lines[0])) in rh:
                        p_lines = p_lines[1:]
                    if p_lines and _normalize_text(_strip_running_header_digits(p_lines[-1])) in rh:
                        p_lines = p_lines[:-1]
                    raw_p = "\n".join(p_lines)
                # v1.7.9zs: indeksy górne/dolne odtworzone z położenia znaków („1s22s2” → „1s²2s²”)
                if raw_p and runtime.FIX_SCRIPTS:
                    try:
                        raw_p, _ = restore_scripts_in_text(raw_p, pdf_script_map(pdf_path, p_num, p_num))
                    except Exception:
                        logger.debug("Restoring super/subscripts in raw page text failed", exc_info=True)
                pages_text.append(raw_p)
        return "\n\n".join(pages_text).strip()
    except Exception:
        return ""


def _realign_split_paragraphs(blk_html: str, corr_html: str) -> str | None:
    """v1.7.9b: korekta pocięła akapity szkicu na więcej <p> (np. 16 zamiast 11, dialogi, zdania).
    Skleja sąsiednie <p> korekty tak, by liczba i proporcje akapitów odpowiadały szkicowi.
    Zwraca nowy HTML albo None, gdy dopasowanie jest niepewne (wtedy korekta jest odrzucana jak dawniej)."""
    try:
        d_soup = BeautifulSoup(blk_html, "html.parser")
        c_soup = BeautifulSoup(corr_html, "html.parser")
        d_top = [el for el in d_soup.contents if getattr(el, "name", None)]
        c_top = [el for el in c_soup.contents if getattr(el, "name", None)]
        if not d_top or not c_top:
            return None
        # tylko proste przypadki: te same nie-akapitowe elementy (nagłówki, listy, grafiki) w tej samej kolejności
        d_kinds = [el.name for el in d_top if el.name != "p"]
        c_kinds = [el.name for el in c_top if el.name != "p"]
        if d_kinds != c_kinds:
            return None
        out_parts: list[str] = []

        def _runs(top):
            runs, cur = [], []
            for el in top:
                if el.name == "p":
                    cur.append(el)
                else:
                    runs.append(("p", cur))
                    runs.append(("x", [el]))
                    cur = []
            runs.append(("p", cur))
            return runs

        d_runs, c_runs = _runs(d_top), _runs(c_top)
        if len(d_runs) != len(c_runs):
            return None
        for (dk, d_list), (ck, c_list) in zip(d_runs, c_runs):
            if dk == "x":
                out_parts.append(str(c_list[0]))
                continue
            if len(c_list) <= len(d_list):
                if len(c_list) < len(d_list):
                    return None  # zgubione akapity — nie naprawiamy
                out_parts.extend(str(x) for x in c_list)
                continue
            d_len = [max(1, len(x.get_text(" ", strip=True))) for x in d_list]
            c_len = [max(1, len(x.get_text(" ", strip=True))) for x in c_list]
            d_tot, c_tot = float(sum(d_len)), float(sum(c_len))
            c_cum, acc = [], 0
            for v in c_len:
                acc += v
                c_cum.append(acc / c_tot)
            cuts, prev = [], -1
            acc = 0
            for k in range(len(d_len) - 1):
                acc += d_len[k]
                target = acc / d_tot
                remaining = len(d_len) - 1 - k
                lo, hi = prev + 1, len(c_cum) - 1 - remaining
                if lo > hi:
                    return None
                best = min(range(lo, hi + 1), key=lambda j: abs(c_cum[j] - target))
                if abs(c_cum[best] - target) > 0.08:
                    return None  # proporcje zbyt różne — to nie jest zwykłe pocięcie akapitów
                cuts.append(best)
                prev = best
            groups, start = [], 0
            for cut in cuts + [len(c_list) - 1]:
                groups.append(c_list[start: cut + 1])
                start = cut + 1
            for g in groups:
                if len(g) == 1:
                    out_parts.append(str(g[0]))
                else:
                    inner = " ".join(x.decode_contents().strip() for x in g)
                    out_parts.append(f"<p>{inner}</p>")
        return "\n".join(out_parts)
    except Exception:
        return None


# v1.7.9b: Docling NASTĘPNEJ paczki liczy się w tle, gdy Google Translate tłumaczy bieżącą (~15 s/paczkę mniej).
_DOCLING_PREFETCH: dict[str, object] = {}
_DOCLING_PREFETCH_LOCK = threading.Lock()
_DOCLING_PREFETCH_EX = None


def _docling_prefetch(chunk_pdf_path: str, doctranslate_exe: str) -> None:
    """Uruchamia w tle konwersję Doclinga (wynik ląduje w cache .docling_cache.md obok paczki)."""
    global _DOCLING_PREFETCH_EX
    # Avoid running two concurrent heavy formula-enrichment Docling processes fighting for CPU/GPU
    if runtime.SCIENTIFIC_MODE and not _DOCLING_STATE.get("formula_off"):
        return
    import concurrent.futures as _cf
    key = os.path.abspath(chunk_pdf_path)
    with _DOCLING_PREFETCH_LOCK:
        if key in _DOCLING_PREFETCH:
            return
        if _DOCLING_PREFETCH_EX is None:
            _DOCLING_PREFETCH_EX = _cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="acx-docling")
        _DOCLING_PREFETCH[key] = _DOCLING_PREFETCH_EX.submit(
            extract_pdf_markdown_docling, chunk_pdf_path, doctranslate_exe, None, True
        )


def _docling_prefetch_pending(chunk_pdf_path: str) -> bool:
    with _DOCLING_PREFETCH_LOCK:
        return os.path.abspath(chunk_pdf_path) in _DOCLING_PREFETCH



def _img_page_from_name(fname: str) -> int:
    m = re.search(r"strona_(\d+)", fname or "")
    return int(m.group(1)) if m else 0


def _assign_images_to_slots_by_page(
    slot_pages: list[int],
    slot_aspects: list[float | None],
    images: list[str],
    images_dir: str,
) -> tuple[list[str | None], list[str]]:
    """v1.8.1: przypisuje grafiki do slotów TEJ SAMEJ strony (najbliższe proporcje, potem kolejność).
    Zwraca (plik albo None dla każdego slotu, grafiki bez slotu)."""
    import itertools, math
    from collections import defaultdict

    def _aspect(fname: str) -> float | None:
        try:
            from PIL import Image
            with Image.open(os.path.join(images_dir, fname)) as im:
                w, h = im.size
            return (w / h) if w > 0 and h > 0 else None
        except Exception:
            return None

    by_page_imgs: dict[int, list[str]] = defaultdict(list)
    for f in images:
        by_page_imgs[_img_page_from_name(f)].append(f)
    by_page_slots: dict[int, list[int]] = defaultdict(list)
    for i, pg in enumerate(slot_pages):
        by_page_slots[pg].append(i)

    result: list[str | None] = [None] * len(slot_pages)
    used: set[str] = set()
    for pg, s_idx in by_page_slots.items():
        imgs = by_page_imgs.get(pg, [])
        if not imgs or pg <= 0:
            continue
        i_asp = [_aspect(f) for f in imgs]

        def _cost(si: int, ii: int, rank_s: int) -> float:
            a, b = slot_aspects[si], i_asp[ii]
            c = abs(math.log(a / b)) if (a and b and a > 0 and b > 0) else 0.5
            return c + 0.08 * abs(rank_s - ii)

        k = min(len(s_idx), len(imgs))
        best = None
        if len(s_idx) <= 7 and len(imgs) <= 7:
            # wybór k slotów i k grafik (gdy slotów jest więcej — nadmiarowe sloty zostają puste)
            for s_sel in itertools.combinations(range(len(s_idx)), k):
                for perm in itertools.permutations(range(len(imgs)), k):
                    tot = sum(_cost(s_idx[s_sel[j]], perm[j], s_sel[j]) for j in range(k))
                    if best is None or tot < best[0]:
                        best = (tot, s_sel, perm)
            pairs = [(s_idx[best[1][j]], imgs[best[2][j]]) for j in range(k)]
        else:
            pairs = list(zip(s_idx, imgs))  # dużo grafik na stronie: zwykła kolejność w obrębie strony
        for si, f in pairs:
            result[si] = f
            used.add(f)
    leftovers = [f for f in images if f not in used]
    return result, leftovers


def extract_pdf_markdown_docling(
    chunk_pdf_path: str,
    doctranslate_exe: str,
    running_headers: set[str] | None = None,
    _prefetch: bool = False,
) -> str:
    """Konwertuje paczkę PDF do czystego Markdownu przez Doclinga z cache na dysku."""
    if not chunk_pdf_path or not os.path.exists(chunk_pdf_path):
        return ""

    cache_md = chunk_pdf_path + (".docling_sci_cache.md" if runtime.SCIENTIFIC_MODE else ".docling_cache.md")
    cache_kind = "docling_sci" if runtime.SCIENTIFIC_MODE else "docling"
    chunk_hash = compute_chunk_pages_hash(chunk_pdf_path)
    md_out = ""

    if not _prefetch:
        with _DOCLING_PREFETCH_LOCK:
            fut = _DOCLING_PREFETCH.pop(os.path.abspath(chunk_pdf_path), None)
        if fut is not None:
            try:
                fut.result(timeout=900)  # czekamy na konwersję z tła zamiast liczyć drugi raz
            except Exception:
                logger.debug("Background Docling prefetch failed", exc_info=True)
    elif os.path.exists(cache_md) and os.path.getsize(cache_md) > 0:
        return ""

    if os.path.exists(cache_md) and os.path.getsize(cache_md) > 0:
        try:
            with open(cache_md, "r", encoding="utf-8") as f:
                md_out = f.read().strip()
            if md_out and not _prefetch:
                print("  ⚡ Docling cache: wczytano gotowy Markdown bez ponownego skanowania.")
        except Exception:
            md_out = ""

    # v2.0: globalny cache per SHA-256 stron (_cache/pages/<hash>_docling[_sci].json) — działa między sesjami i testami A/B
    if not md_out and chunk_hash:
        cached_payload = load_page_cache(chunk_hash, kind=cache_kind)
        if isinstance(cached_payload, dict) and cached_payload.get("markdown"):
            md_out = str(cached_payload["markdown"]).strip()
            if md_out:
                try:
                    with open(cache_md, "w", encoding="utf-8") as fc:
                        fc.write(md_out)
                except Exception as err:
                    logger.warning("Nie udało się zapisać pliku cache Markdown Docling: %s", err)
                cached_pics = cached_payload.get("pics")
                if isinstance(cached_pics, list):
                    try:
                        pics_cache_p = _docling_pics_cache_path(chunk_pdf_path, scientific_mode=runtime.SCIENTIFIC_MODE)
                        with open(pics_cache_p, "w", encoding="utf-8") as fp:
                            json.dump(cached_pics, fp)
                    except Exception as err:
                        logger.warning("Nie udało się zapisać cache obrazów Docling: %s", err)
                if not _prefetch:
                    print(f"  ⚡ Cache stron SHA-256 ({chunk_hash[:8]}): wczytano wynik Doclinga bez ponownego skanowania.")

    _docling_state_load(chunk_pdf_path)
    timed_out_set = _DOCLING_STATE.setdefault("timed_out_hashes", set())
    if not md_out and (_DOCLING_STATE["off"] or (chunk_hash and chunk_hash in timed_out_set)):
        pass  # v2.0: ciężka paczka lub globalny bezpiecznik — fallback na pypdf + Vision tylko dla tej paczki
    elif not md_out:
        env_python = os.path.join(os.path.dirname(doctranslate_exe), "python.exe")
        py_exe = env_python if os.path.exists(env_python) else sys.executable
        out_md = chunk_pdf_path + ".docling_tmp.md"
        if runtime.SCIENTIFIC_MODE and not _DOCLING_STATE["formula_off"]:
            code = (
                "import sys; from docling.document_converter import DocumentConverter; "
                "conv = None\n"
                "try:\n"
                "    from docling.document_converter import PdfFormatOption\n"
                "    from docling.datamodel.base_models import InputFormat\n"
                "    from docling.datamodel.pipeline_options import PdfPipelineOptions\n"
                "    opts = PdfPipelineOptions()\n"
                "    opts.do_formula_enrichment = True\n"
                "    conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})\n"
                "except Exception:\n"
                "    conv = DocumentConverter()\n"
                "res = conv.convert(sys.argv[1])\n"
                "open(sys.argv[2], 'w', encoding='utf-8').write(res.document.export_to_markdown())\n"
                "try:\n"
                "    import json as _j\n"
                "    from docling_core.types.doc import PictureItem as _PI\n"
                "    _pics = []\n"
                "    for _it, _lv in res.document.iterate_items():\n"
                "        if isinstance(_it, _PI):\n"
                "            _pv = _it.prov[0] if getattr(_it, 'prov', None) else None\n"
                "            _bb = _pv.bbox if _pv is not None else None\n"
                "            _pics.append({'page': int(_pv.page_no) if _pv is not None else 0, "
                "'bbox': [float(_bb.l), float(_bb.t), float(_bb.r), float(_bb.b)] if _bb is not None else None})\n"
                "    open(sys.argv[3], 'w', encoding='utf-8').write(_j.dumps(_pics))\n"
                "except Exception:\n"
                "    pass\n"
            )
        else:
            code = (
                "import sys; from docling.document_converter import DocumentConverter\n"
                "res = DocumentConverter().convert(sys.argv[1])\n"
                "open(sys.argv[2], 'w', encoding='utf-8').write(res.document.export_to_markdown())\n"
                "try:\n"
                "    import json as _j\n"
                "    from docling_core.types.doc import PictureItem as _PI\n"
                "    _pics = []\n"
                "    for _it, _lv in res.document.iterate_items():\n"
                "        if isinstance(_it, _PI):\n"
                "            _pv = _it.prov[0] if getattr(_it, 'prov', None) else None\n"
                "            _bb = _pv.bbox if _pv is not None else None\n"
                "            _pics.append({'page': int(_pv.page_no) if _pv is not None else 0, "
                "'bbox': [float(_bb.l), float(_bb.t), float(_bb.r), float(_bb.b)] if _bb is not None else None})\n"
                "    open(sys.argv[3], 'w', encoding='utf-8').write(_j.dumps(_pics))\n"
                "except Exception:\n"
                "    pass\n"
            )
        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        # v1.8.1: mapa obrazków Doclinga (strona + ramka każdego „<!-- image -->”) — grafiki trafiają do slotów swojej strony
        pics_cache = _docling_pics_cache_path(chunk_pdf_path, scientific_mode=runtime.SCIENTIFIC_MODE)
        pics_tmp = chunk_pdf_path + ".docling_pics_tmp.json"
        for _old in (pics_cache, pics_tmp):
            if os.path.exists(_old):
                try:
                    os.remove(_old)
                except OSError:
                    pass
        try:
            subprocess.run(
                [py_exe, "-c", code, chunk_pdf_path, out_md, pics_tmp],
                check=True,
                # With formula enrichment cap at 150s (2 consecutive timeouts disable formula_off -> fast Vision fallback)
                timeout=(150 if (runtime.SCIENTIFIC_MODE and not _DOCLING_STATE["formula_off"]) else 300),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )
            if os.path.exists(out_md):
                with open(out_md, "r", encoding="utf-8") as f:
                    md_out = f.read().strip()
                if md_out:
                    try:
                        with open(cache_md, "w", encoding="utf-8") as fc:
                            fc.write(md_out)
                    except Exception as err:
                        logger.warning("Nie udało się zapisać pliku cache Markdown Docling: %s", err)
                    pics_saved = None
                    if os.path.exists(pics_tmp):
                        try:
                            with open(pics_tmp, "r", encoding="utf-8") as fp_r:
                                pics_saved = json.load(fp_r)
                        except Exception:
                            pics_saved = None
                        try:
                            os.replace(pics_tmp, pics_cache)
                        except OSError:
                            pass
                    if chunk_hash:
                        try:
                            save_page_cache(
                                chunk_hash,
                                {
                                    "markdown": md_out,
                                    "pics": pics_saved if isinstance(pics_saved, list) else [],
                                    "scientific": bool(runtime.SCIENTIFIC_MODE),
                                },
                                kind=cache_kind,
                            )
                        except Exception as err:
                            logger.warning("Nie udało się zapisać wyniku Docling w cache: %s", err)
            with _DOCLING_LOCK:
                _DOCLING_STATE["timeouts"] = 0
        except subprocess.TimeoutExpired:
            # v2.0: inteligentny timeout per paczka — NIE wyłączamy Doclinga ani wzorów globalnie po 1 ciężkiej stronie;
            # tylko ta paczka przechodzi na pypdf + Vision, a kolejne paczki wracają do pełnego Doclinga.
            with _DOCLING_LOCK:
                if chunk_hash:
                    _DOCLING_STATE.setdefault("timed_out_hashes", set()).add(chunk_hash)
                _DOCLING_STATE["timeouts"] += 1
                n_to = _DOCLING_STATE["timeouts"]
                if n_to >= DOCLING_CONSECUTIVE_TIMEOUT_LIMIT and runtime.SCIENTIFIC_MODE and not _DOCLING_STATE["formula_off"]:
                    _DOCLING_STATE["formula_off"] = True
                    _DOCLING_STATE["timeouts"] = 0
                    # Clear timed-out hashes from the heavy formula_enrichment run so subsequent chunks retry fast with formula_off=True
                    _DOCLING_STATE.setdefault("timed_out_hashes", set()).clear()
                    print(
                        f"  🧪 Docling: {n_to} kolejnych paczek przekroczyło limit czasu — wyłączam rozpoznawanie wzorów "
                        "dla reszty książki (ochrona LaTeX/Vision zostaje aktywna).",
                        flush=True,
                    )
                    _docling_state_save(chunk_pdf_path)
                elif n_to >= DOCLING_CONSECUTIVE_TIMEOUT_LIMIT and not _DOCLING_STATE["off"]:
                    _DOCLING_STATE["off"] = True
                    print(
                        f"  ⏭️ Docling przekroczył limit czasu {n_to}× z rzędu — wyłączam go dla reszty książki "
                        "(układ czyta pypdf).",
                        flush=True,
                    )
                    _docling_state_save(chunk_pdf_path)
            if not _prefetch:
                print("  ⏱️ Docling: ciężka paczka przekroczyła limit — przełączam tylko tę paczkę na pypdf + Vision (kolejne wrócą do Doclinga).")
        except Exception as e:
            if not _prefetch:
                print(f"  [!] Docling (Markdown) nie powiódł się ({str(e)[:160]}) — wracam do pypdf.")
        finally:
            for _tmp in (out_md, pics_tmp):
                if os.path.exists(_tmp):
                    try:
                        os.remove(_tmp)
                    except Exception:  # intentionally silent: best-effort temp file cleanup
                        pass

    # v1.7.9zs: indeksy górne/dolne także w Markdownie Doclinga (chemia „H2O”, „Sm3+”, „1s22s22p6”)
    if md_out and runtime.FIX_SCRIPTS and not _prefetch:
        try:
            _smap = pdf_script_map(chunk_pdf_path, 1, 9999)
            if _smap:
                md_out, _n_sc = restore_scripts_in_text(md_out, _smap)
                if _n_sc:
                    print(f"  ⁿ Odtworzono indeksy górne/dolne z układu PDF: {_n_sc} (np. „1s²2s²”, „H₂O”, „x¹²”).", flush=True)
        except Exception:
            logger.debug("Restoring super/subscripts in Docling markdown failed", exc_info=True)
    if running_headers and md_out:
        kept_lines = []
        for ln in md_out.splitlines():
            stripped = re.sub(r"^#+\s*", "", ln).strip()
            if stripped and len(stripped) <= 120:
                rem_norm = _normalize_text(_strip_running_header_digits(stripped))
                if rem_norm and _rh_fuzzy_in(rem_norm, running_headers):
                    is_numbered_rh = bool(re.match(r"^\d{1,4}\s*[-–—]|[-–—]\s*\d{1,4}$", stripped))
                    is_standalone_rh = len(rem_norm) >= 4 and (ln.lstrip().startswith("#") or rem_norm == _normalize_text(stripped))
                    if is_numbered_rh or is_standalone_rh:
                        continue
            kept_lines.append(ln)
        md_out = "\n".join(kept_lines).strip()
    if _prefetch:
        return ""  # tylko rozgrzanie cache na dysku — właściwe przetwarzanie zrobi wątek główny
    if md_out:
        md_out, n_ft = strip_repeating_copyright_footers_md(md_out, running_headers)
        if n_ft:
            print(f"  🧽 Usunięto stopki Copyright ze źródła paczki: {n_ft}")
    return md_out



def extract_chunk_scene_break_ratios(
    pdf_path: str,
    start_page_1based: int,
    end_page_1based: int,
    pdf_reader: PdfReader | None = None,
) -> list[float]:
    return extract_chunk_scene_break_ratios_core(
        pdf_path, start_page_1based, end_page_1based,
        pdf_reader=pdf_reader, preserve_scene_breaks=runtime.PRESERVE_SCENE_BREAKS,
    )


def inject_scene_breaks(html_str: str, break_ratios: list[float]) -> str:
    return inject_scene_breaks_core(html_str, break_ratios, preserve_scene_breaks=runtime.PRESERVE_SCENE_BREAKS)


