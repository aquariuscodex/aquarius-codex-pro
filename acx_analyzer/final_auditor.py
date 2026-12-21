"""Final HTML/PDF audit: visual image deduplication, PDF bookmarks, source structure and TOC alignment."""
from __future__ import annotations

from collections import Counter
import difflib
import hashlib
import logging
import math
import os
import re
from bs4 import BeautifulSoup, Tag
from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)

from acx_analyzer.actions import AnalysisCancelled, _scan_dir_files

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
from acx_analyzer.text_checks import (
    ARTIFACT_HTML_RE,
    ARTIFACT_LATEX_RE,
    CAPTION_PREFIX_RE,
    COPYRIGHT_LINE_RE,
    CORRUPTED_LATEX_ESC_RE,
    DEBUG_IMG_CAP_RE,
    GLUED_TRAILING_TOC_HDR_RE,
    LOST_FORMULA_RE,
    THINK_LEAK_RE,
    TOC_HEADER_RE,
    UNTRANSLATED_LABELS_RE,
    _add_snippet,
    _az_boundary_dup_sentences,
    _clip,
    _extract_ordinal_num,
    _strip_running_header_digits,
    check_language,
    check_language_by_paragraphs,
    check_sentence_continuity,
    check_toc_titles_vs_glossary,
    count_glued_poetry_words,
    detect_duplicate_blocks,
    detect_photo_ocr_noise,
    heading_match_score,
)

logger = logging.getLogger(__name__)


# audit_sqlite_versions imported from acx_core.shared.sqlite_store above.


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
        logger.debug("Failed to extract PDF outline", exc_info=True)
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
        "blank_pages": [],
        "blank_pages_count": 0,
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

    # 5. v2.0: Wykrywanie całkowicie pustych stron w gotowym PDF (brak grafik i brak widocznego tekstu poza stopką)
    blank_pages_list: list[int] = []
    for pi in range(n_pages):
        raw_p = _txt(pi)
        cleaned_p = re.sub(r"Aquarius\s+Codex\s+Pro\s*[·•\-–—]?\s*aquariuscodex\.com", "", raw_p, flags=re.IGNORECASE)
        cleaned_p = re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", cleaned_p)
        if len(cleaned_p) < 3 and _pdf_page_image_count(pages[pi]) == 0:
            blank_pages_list.append(pi + 1)
    aud["blank_pages"] = blank_pages_list
    aud["blank_pages_count"] = len(blank_pages_list)
    if blank_pages_list:
        shown = ", ".join(str(p) for p in blank_pages_list[:10])
        suffix = f" (+{len(blank_pages_list) - 10})" if len(blank_pages_list) > 10 else ""
        _add_snippet(
            issues, "warning", "pdf_blank_pages",
            f"Wykryto puste strony w gotowym PDF ({len(blank_pages_list)})",
            f"strony: {shown}{suffix}",
        )
    return aud


_DETACHED_CAPTION_RE = re.compile(
    r"^(?:rys\.?|ryc\.?|rysunek|fig\.?|figure|ilustracja|schemat|wykres|diagram|fot\.?|zdj[ęe]cie|abb\.?|рис\.?)\s*\d+",
    flags=re.IGNORECASE,
)


def detect_detached_figure_captions(soup: BeautifulSoup, max_gap_blocks: int = 2) -> list[dict]:
    """Wykrywa w gotowym HTML podpisy ilustracji (np. 'Rys. 3. ...') oddalone od jakiegokolwiek <figure>/<img>."""
    if soup is None:
        return []
    seq = [
        el for el in soup.find_all(["figure", "img", "p"])
        if not (el.name == "img" and el.find_parent("figure"))
        and not (el.name == "p" and el.find_parent(("figure", "nav", "aside", "table")))
    ]
    fig_indices = [i for i, el in enumerate(seq) if el.name in ("figure", "img")]
    if not fig_indices:
        return []

    detached: list[dict] = []
    for i, el in enumerate(seq):
        if el.name != "p":
            continue
        txt = el.get_text(" ", strip=True)
        if not (8 <= len(txt) <= 220) or not _DETACHED_CAPTION_RE.match(txt):
            continue
        nearest = min(abs(i - fi) for fi in fig_indices)
        if nearest > max_gap_blocks + 1:
            detached.append({"caption": _clip(txt, 110), "block_distance": nearest - 1})
    return detached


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
            logger.debug("Stage callback failed", exc_info=True)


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
                    logger.debug("Stacked headings check failed", exc_info=True)
                try:
                    n_ltx, ltx_ex = _az_raw_latex(soup_fin)
                    if n_ltx:
                        res["raw_latex"] = n_ltx
                        _add_snippet(issues, "warning", "raw_latex",
                                     f"Surowy zapis LaTeX w tekście: {n_ltx} miejsc",
                                     " | ".join(ltx_ex[:6]))
                except Exception:
                    logger.debug("Raw LaTeX check failed", exc_info=True)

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
                    logger.debug("Dead page references check failed", exc_info=True)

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
                logger.debug("Printed TOC leftover check failed", exc_info=True)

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
            logger.debug("Lonely heading pages check failed", exc_info=True)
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
            logger.debug("Clustered bookmarks check failed", exc_info=True)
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

    # v2.0: ilustracje oddalone od podpisu (w gotowym HTML)
    try:
        # (fhtml_path exists whenever has_final_html is True; the old name final_html_path was never defined,
        # so this check silently never ran)
        if res.get("has_final_html") and fhtml_path and os.path.isfile(fhtml_path):
            with open(fhtml_path, "r", encoding="utf-8", errors="ignore") as _fh_cap:
                _cap_soup = BeautifulSoup(_fh_cap.read(), "html.parser")
            detached_caps = detect_detached_figure_captions(_cap_soup)
            res["detached_captions"] = detached_caps
            if detached_caps:
                _add_snippet(
                    issues, "warning", "detached_figure_caption",
                    f"Podpisy ilustracji oddalone od grafiki ({len(detached_caps)})",
                    f"{detached_caps[0]['caption']} (odstęp: {detached_caps[0]['block_distance']} akapitów)",
                )
    except Exception:
        logger.debug("Detached figure captions check failed", exc_info=True)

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
            logger.debug("Failed to read first chunk PDF page count", exc_info=True)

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


