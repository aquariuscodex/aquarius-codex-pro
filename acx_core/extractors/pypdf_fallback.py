"""PDF script/subscript recovery (H₂O, 1s²2s²) and scene-break spacing extraction via pypdf/pypdfium2."""

from __future__ import annotations

import ctypes
import logging
import os
import re
from bs4 import BeautifulSoup
from pypdf import PdfReader

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

_SCRIPT_SUP = dict(zip("0123456789+-−–=()niaxyzlhk", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁻⁼⁽⁾ⁿⁱᵃˣʸᶻˡʰᵏ"))
_SCRIPT_SUB = dict(zip("0123456789+-−–=()aeioxnmsthklpj", "₀₁₂₃₄₅₆₇₈₉₊₋₋₋₌₍₎ₐₑᵢₒₓₙₘₛₜₕₖₗₚⱼ"))
_SCRIPT_MAP_CACHE: dict[tuple[str, int], dict[str, str]] = {}


def _script_run(chars: str, kind: str) -> str:
    table = _SCRIPT_SUP if kind == "sup" else _SCRIPT_SUB
    if all(c in table for c in chars):
        return "".join(table[c] for c in chars)
    return ("^(" if kind == "sup" else "_(") + chars + ")"


def page_script_tokens(pdf_doc, page_index: int) -> dict[str, str]:
    """Maps flattened PDF words ('1s22s2', 'H2O') to superscript/subscript Unicode forms ('1s²2s²', 'H₂O')."""
    try:
        import pypdfium2.raw as pdfium_raw
    except Exception:
        return {}
    try:
        page = pdf_doc[page_index]
        tp = page.get_textpage()
    except Exception:
        return {}
    out: dict[str, str] = {}
    try:
        n = tp.count_chars()
        if n <= 0 or n > 60000:
            return {}
        xo, yo = ctypes.c_double(), ctypes.c_double()
        lines: list[list[tuple[str, float, float, float]]] = [[]]
        prev_x, prev_y, prev_sz = None, None, 0.0
        for i in range(n):
            u = pdfium_raw.FPDFText_GetUnicode(tp.raw, i)
            ch = chr(u) if u else ""
            if not ch:
                continue
            if ch in ("\r", "\n"):
                if lines[-1] and lines[-1][-1][0] != " ":
                    lines[-1].append((" ", 0.0, prev_y or 0.0, prev_x or 0.0))
                continue
            sz = float(pdfium_raw.FPDFText_GetFontSize(tp.raw, i))
            pdfium_raw.FPDFText_GetCharOrigin(tp.raw, i, ctypes.byref(xo), ctypes.byref(yo))
            x, y = float(xo.value), float(yo.value)
            ref = max(sz, prev_sz, 4.0)
            if prev_x is not None and (x < prev_x - 1.5 * ref or abs(y - prev_y) > 1.3 * ref):
                lines.append([])
            if not ch.isspace():
                prev_x, prev_y, prev_sz = x, y, sz
            lines[-1].append((ch, sz, y, x))
        for ln in lines:
            sizes = [s for c, s, _y, _x in ln if s > 0 and not c.isspace()]
            if len(sizes) < 2:
                continue
            kinds = []
            ref_y, ref_s, ref_x = None, 0.0, 0.0
            for c, s, y, x in ln:
                k = "n"
                if not c.isspace() and c not in ".,;:" and ref_y is not None and 0 < s < 0.88 * ref_s:
                    if y > ref_y + 0.15 * ref_s:
                        k = "sup"
                    elif y < ref_y - 0.08 * ref_s:
                        k = "sub"
                if k == "n" and not c.isspace() and s > 0:
                    ref_y, ref_s, ref_x = y, s, x
                kinds.append(k)
            j = 0
            while j < len(kinds):
                if kinds[j] != "n":
                    e = j
                    while e < len(kinds) and kinds[e] == kinds[j]:
                        e += 1
                    _run_txt = "".join(t_[0] for t_ in ln[j:e])
                    _base_i = max((q for q in range(j) if not ln[q][0].isspace()), default=None)
                    _attached = _base_i is not None and (ln[j][3] - ln[_base_i][3]) < 1.2 * max(ln[_base_i][1], 4.0) and \
                        not (j > 0 and ln[j - 1][0].isspace() and kinds[_base_i] == "n" and (ln[j][3] - ln[_base_i][3]) > 0.9 * max(ln[_base_i][1], 4.0))
                    if (e - j > 6 or not _attached
                            or (re.fullmatch(r"[^\W\d_]+", _run_txt) and len(_run_txt) > 1)
                            or len(re.findall(r"[^\W\d_]", _run_txt)) > 2):
                        for q in range(j, e):
                            kinds[q] = "n"
                    j = e
                else:
                    j += 1
            if all(k == "n" for k in kinds):
                continue
            word_flat, word_scr, has, run, run_kind = [], [], False, "", ""
            word_sp: list[str] = []

            def _flush_run():
                nonlocal run, run_kind
                if run:
                    word_scr.append(_script_run(run, run_kind))
                    word_sp.append(" " + run + " ")
                    run, run_kind = "", ""

            def _flush_word():
                nonlocal has
                _flush_run()
                f, s_ = "".join(word_flat), "".join(word_scr)
                sp_raw = re.sub(r"\s+", " ", "".join(word_sp)).strip()
                f_core, s_core = f.rstrip(".,;:"), s_.rstrip(".,;:")
                sp_core = sp_raw.rstrip(".,;:")
                _n_scr = sum(1 for ch_ in s_core if ch_ in "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱᵃˣʸᶻˡʰᵏ₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑᵢₒₓₙₘₛₜₕₖₗₚⱼ^_")
                _is_ten_pow = bool(re.fullmatch(r"10[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,2}", s_core))
                if (has and 2 <= len(f_core) <= 40 and f_core != s_core
                        and (re.search(r"[^\W\d_]", f_core) or _is_ten_pow)
                        and f_core.upper() not in ("LATEX", "TEX", "XELATEX", "PDFLATEX", "LUALATEX", "BIBTEX", "METAFONT")
                        and f_core.isprintable() and _n_scr <= max(1, 0.75 * len(f_core))):
                    if re.search(r"[^\W\d_]", f_core) or ("-" in f_core or "−" in f_core):
                        out.setdefault(f_core, s_core)
                        if "−" in f_core:
                            out.setdefault(f_core.replace("−", "-"), s_core)
                        _pre = re.match(r"^[^\w]+", f_core)
                        if _pre and s_core.startswith(_pre.group(0)) and len(f_core) - len(_pre.group(0)) >= 2:
                            out.setdefault(f_core[len(_pre.group(0)):], s_core[len(_pre.group(0)):])
                    # Also register spaced variant ('10 -15', '10 3') for Docling Markdown matching
                    if sp_core and " " in sp_core and sp_core != s_core:
                        out.setdefault(sp_core, s_core)
                        if "−" in sp_core:
                            out.setdefault(sp_core.replace("−", "-"), s_core)
                word_flat.clear()
                word_scr.clear()
                word_sp.clear()
                has = False

            nonsp = [j for j, t_ in enumerate(ln) if not t_[0].isspace()]
            for j, ((c, s, y, _x), k) in enumerate(zip(ln, kinds)):
                if k == "n" and c in "=+−-×·,;:<>≤≥≈" and not c.isspace():
                    _flush_word()
                    continue
                if c.isspace():
                    nxt = min((q for q in nonsp if q > j), default=None)
                    # Only bridge space directly before a super/subscript (e.g. '10 -15'), never glue 'H₂' to 'and' or '10⁵' to 'kg'
                    if nxt is not None and kinds[nxt] != "n":
                        continue
                    _flush_word()
                    continue
                word_flat.append(c)
                if k == "n":
                    _flush_run()
                    word_scr.append(c)
                    word_sp.append(c)
                else:
                    has = True
                    if run and run_kind != k:
                        _flush_run()
                    run += c
                    run_kind = k
            _flush_word()
    except Exception:
        return out
    finally:
        try:
            tp.close()
        except Exception:
            logger.debug("Closing pdfium text page failed", exc_info=True)
    return out


def pdf_script_map(pdf_path: str, start_page_1based: int, end_page_1based: int) -> dict[str, str]:
    m: dict[str, str] = {}
    if pdfium is None:
        return m
    try:
        doc = pdfium.PdfDocument(pdf_path)
    except Exception:
        return m
    try:
        for p in range(max(1, start_page_1based), min(len(doc), end_page_1based) + 1):
            key = (os.path.abspath(pdf_path), p)
            if key not in _SCRIPT_MAP_CACHE:
                if len(_SCRIPT_MAP_CACHE) > 4000:
                    _SCRIPT_MAP_CACHE.clear()
                _SCRIPT_MAP_CACHE[key] = page_script_tokens(doc, p - 1)
            for k, v in _SCRIPT_MAP_CACHE[key].items():
                m.setdefault(k, v)
    finally:
        try:
            doc.close()
        except Exception:
            logger.debug("Closing pdfium document failed", exc_info=True)
    return m


def restore_scripts_in_text(text: str, smap: dict[str, str]) -> tuple[str, int]:
    """Replaces flattened tokens ('1s22s22p6', 'Sm3+') with Unicode super/subscripts on whole-word boundaries."""
    if not text or not smap:
        return text, 0
    n = 0
    keys = sorted(smap, key=len, reverse=True)
    keys = [k for k in keys if not re.fullmatch(r"[\d.,]+", k)]
    if not keys:
        return text, 0
    rx = re.compile(r"(?<![\w^_])(" + "|".join(re.escape(k) for k in keys[:3000]) + r")(?![\w])")

    def _rep(mm):
        nonlocal n
        n += 1
        return smap[mm.group(1)]

    return rx.sub(_rep, text), n


def extract_chunk_scene_break_ratios(
    pdf_path: str,
    start_page_1based: int,
    end_page_1based: int,
    pdf_reader: PdfReader | None = None,
    preserve_scene_breaks: bool = True,
) -> list[float]:
    if not preserve_scene_breaks:
        return []
    try:
        reader = pdf_reader if pdf_reader is not None else PdfReader(pdf_path)
    except Exception:
        return []

    all_gaps = []
    gap_positions = []
    total_lines = 0

    for p_num in range(start_page_1based, end_page_1based + 1):
        p_idx = p_num - 1
        if p_idx < 0 or p_idx >= len(reader.pages):
            continue
        page = reader.pages[p_idx]
        page_height = float(page.mediabox.height)
        line_ys: list[float] = []

        def visitor(text, cm, tm, font_dict, font_size):
            if text and len(text.strip()) >= 3:
                y = float(tm[5])
                if not line_ys or abs(line_ys[-1] - y) > 3.0:
                    line_ys.append(y)

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:
            continue

        line_ys.sort(reverse=True)
        for i in range(len(line_ys) - 1):
            gap = line_ys[i] - line_ys[i + 1]
            if 2.0 < gap < page_height * 0.35:
                all_gaps.append(gap)
                gap_positions.append((total_lines + i, gap))
        total_lines += len(line_ys)

    if not all_gaps or total_lines < 3:
        return []

    sorted_gaps = sorted(all_gaps)
    median_gap = sorted_gaps[len(sorted_gaps) // 2]
    threshold = max(18.0, median_gap * 2.2)

    ratios = []
    for idx_pos, gap in gap_positions:
        if gap >= threshold:
            ratios.append((idx_pos + 1) / total_lines)
    return ratios


def inject_scene_breaks(html_str: str, break_ratios: list[float], preserve_scene_breaks: bool = True) -> str:
    if not preserve_scene_breaks or not break_ratios:
        return html_str

    soup = BeautifulSoup(html_str, "html.parser")
    if soup.find("div", class_="index-note"):
        return html_str

    paragraphs = [p for p in soup.find_all("p") if len(p.get_text(strip=True)) > 0]
    if len(paragraphs) < 3:
        return html_str

    inserted_indices = set()
    for ratio in break_ratios:
        target_idx = int(round(ratio * len(paragraphs))) - 1
        target_idx = max(0, min(target_idx, len(paragraphs) - 2))
        if target_idx in inserted_indices:
            continue
        inserted_indices.add(target_idx)

        spacer = soup.new_tag("div", attrs={"class": "scene-break"})
        spacer.string = "\u00a0"
        paragraphs[target_idx].insert_after(spacer)

    return str(soup)
