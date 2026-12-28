"""TOC extraction (PDF bookmarks / printed TOC via LLM), validation, translation and book title helpers."""
from __future__ import annotations

import difflib
import json
import logging
import math
import os
import re
import time
from pypdf import PdfReader
try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None

from acx_core import runtime
from acx_core.builders.toc_builder import (
    _is_toc_entry_line,
    _page_top_numbers,
)
from acx_core.extractors.docling_reader import (
    detect_printed_toc_pages,
    detect_running_headers,
    extract_pages_raw_text,
)
from acx_core.llm.client import safe_chat_completion
from acx_core.llm.google_client import (
    _google_translate_segment,
    translate_text_google_free as _core_translate_text_google_free,
)
from acx_core.llm.router import (
    _COOLDOWN_LOCK,
    _MODEL_COOLDOWN_UNTIL,
    _dedupe_engines,
    _eng_sig,
    _has_valid_api_key,
    _is_google_translate_engine,
    _order_draft_chain_by_cooldown,
    _supervisor_record_timeout,
)
from acx_core.shared.html_utils import (
    _clean_toc_title,
    _normalize_text,
    _strip_existing_toc_number,
    _strip_running_header_digits,
)
from acx_core.shared.lang_detect import detect_text_script_share, get_script_profile
from acx_core.shared.latex import _escape_latex_in_json_text
from acx_core.shared.terminology_runtime import filter_glossary_for_text, format_glossary_prompt
from acx_core.state import save_progress

logger = logging.getLogger(__name__)

def translate_text_google_free(text: str, target_lang: str, timeout: int = 20) -> str:
    return _core_translate_text_google_free(text, target_lang, scientific_mode=runtime.SCIENTIFIC_MODE)

_TEXT_TOC_PAGES: set[int] = set()


def _running_header_pages(doc, max_scan: int = 40) -> dict[str, list[int]]:
    """v1.8.1: na których stronach (1-bazowo) występuje każda linia brzegowa — jak w detect_running_headers."""
    out: dict[str, list[int]] = {}
    for p_idx in range(1, min(max_scan, len(doc.pages))):
        try:
            lines = [ln.strip() for ln in (doc.pages[p_idx].extract_text() or "").splitlines() if ln.strip()]
        except Exception:
            continue
        if not lines:
            continue
        for ln in ([lines[0]] if len(lines) == 1 else [lines[0], lines[-1]]):
            if len(ln) > 120:
                continue
            norm = _normalize_text(_strip_running_header_digits(ln))
            if 4 <= len(norm) <= 90:
                lst = out.setdefault(norm, [])
                if not lst or lst[-1] != p_idx + 1:
                    lst.append(p_idx + 1)
    return out


def _filter_toc_running_header_entries(doc, raw_entries: list[list]) -> list[list]:
    """v1.8.1: raw_entries = [poziom, tytuł, strona, klucz_żywej_paginy|None]. Wpis z kluczem zostaje, gdy pagina
    występuje tylko na stronach tego rozdziału (od jego początku do następnego wpisu, z zapasem na przesunięcie
    numeracji) — to tytuł rozdziału drukowany u góry stron. Pagina z całej książki (tytuł/autor) — wpis odpada."""
    if not any(len(e) > 3 and e[3] for e in raw_entries):
        return [e[:3] for e in raw_entries]
    rh_pages = _running_header_pages(doc)
    out: list[list] = []
    kept: list[str] = []
    for i, e in enumerate(raw_entries):
        key = e[3] if len(e) > 3 else None
        if not key:
            out.append(e[:3])
            continue
        pg = e[2]
        nxt = next((x[2] for x in raw_entries[i + 1:] if x[2] > pg), pg + 60)
        pages = rh_pages.get(key) or []
        if pages and min(pages) >= pg - 12 and max(pages) <= nxt + 12:
            out.append(e[:3])
            kept.append(e[1])
    if kept:
        print(f"ℹ️ Spis treści: zachowano {len(kept)} rozdz., których tytuł jest też żywą paginą (np. „{kept[0]}”).")
    return out


def extract_text_toc_via_llm(pdf_path: str, expert_chain: list[dict], pages_only: bool = False) -> list[list]:
    global _TEXT_TOC_PAGES
    _TEXT_TOC_PAGES = set()
    try:
        doc = PdfReader(pdf_path)
    except Exception:
        return []

    running_hdrs = detect_running_headers(pdf_path)

    def _strip_page_rh(raw_page_txt: str) -> str:
        if not running_hdrs or not raw_page_txt:
            return raw_page_txt
        p_lines = raw_page_txt.splitlines()
        while p_lines and not p_lines[0].strip():
            p_lines.pop(0)
        while p_lines and not p_lines[-1].strip():
            p_lines.pop()
        if p_lines and _normalize_text(_strip_running_header_digits(p_lines[0])) in running_hdrs:
            p_lines.pop(0)
        if p_lines and _normalize_text(_strip_running_header_digits(p_lines[-1])) in running_hdrs:
            p_lines.pop()
        return "\n".join(p_lines)

    max_scan = min(30, len(doc.pages))
    toc_pages_text = []
    toc_page_indices: set[int] = set()
    toc_found = False

    total_doc_p = len(doc.pages)
    for p_idx in range(max_scan):
        txt = _strip_page_rh(doc.pages[p_idx].extract_text() or "")
        lower_txt = txt.lower()
        has_kw_p = bool(re.search(r"\b(table of contents|contents|spis treści|inhalt|sommaire|sumário|índice|содержание)\b", lower_txt))
        lines_with_nums = sum(
            1 for ln in txt.splitlines()
            if _is_toc_entry_line(ln, max_page=total_doc_p, allow_single_space=(toc_found or has_kw_p))
        )
        single_sp_nums = sum(
            1 for ln in txt.splitlines()
            if _is_toc_entry_line(ln, max_page=total_doc_p, allow_single_space=True)
        )

        if has_kw_p and (single_sp_nums >= 3 or not toc_found):
            toc_found = True
            toc_pages_text.append(f"--- PDF_PAGE {p_idx + 1} ---\n{txt}")
            toc_page_indices.add(p_idx)
        elif toc_found and lines_with_nums >= 3:
            toc_pages_text.append(f"--- PDF_PAGE {p_idx + 1} ---\n{txt}")
            toc_page_indices.add(p_idx)
        elif toc_found and len(toc_pages_text) > 0:
            break
        elif not toc_found and (lines_with_nums >= 6 or single_sp_nums >= 10):
            toc_found = True
            toc_pages_text.append(f"--- PDF_PAGE {p_idx + 1} ---\n{txt}")
            toc_page_indices.add(p_idx)

    if not toc_pages_text:
        return []

    # v1.7.9b: zapamiętaj strony tekstowego spisu treści, które są CZYSTYM spisem (≥5 wpisów z numerem strony,
    # ≥35% linii) — będą pominięte w tłumaczeniu jak drukowany spis treści. Długie, łamane tytuły rozdziałów
    # sprawiały, że detect_printed_toc_pages uznawał taką stronę za prozę (Jürgenson: str. 6).
    for p_idx in sorted(toc_page_indices):
        try:
            lns = [ln for ln in _strip_page_rh(doc.pages[p_idx].extract_text() or "").splitlines() if ln.strip()]
        except Exception:
            continue
        n_ent = sum(1 for ln in lns if _is_toc_entry_line(ln, max_page=total_doc_p, allow_single_space=True))
        continues_toc = (p_idx in _TEXT_TOC_PAGES)  # poprzednia strona (1-based = p_idx) była stroną spisu
        if lns and n_ent / len(lns) >= 0.35 and (n_ent >= 5 or (continues_toc and n_ent >= 2)):
            _TEXT_TOC_PAGES.add(p_idx + 1)
    if pages_only:
        return []

    combined_toc_text = "\n\n".join(toc_pages_text)[:12000]
    print(f"Znaleziono tekstowy spis treści ({len(toc_pages_text)} str.). Analiza przez LLM...")

    prompt = (
        "Below is the Table of Contents text extracted from a PDF book. "
        "Extract ALL front-matter sections (such as Preface, Foreword, Introduction, Prologue, 'Rasgando véus', etc.), "
        "chapters, and subchapters in exact sequential order as a JSON array: "
        '[[level, "Original chapter title", page_number], ...]\n'
        "where level is 1 (main chapter/part/preface) or 2 (subchapter), and page_number is an integer. "
        "IMPORTANT: Include unnumbered prefaces/introductions with page numbers even if they appear ABOVE the word 'Índice'/'Contents'. "
        "NEVER include running page headers, author credit lines, or book-title page headers (e.g. '6 - Author Name', '7 - BOOK TITLE'). "
        "Remove trailing dots, 'pag.'/'str.', and page numbers from titles. Skip entries without a page number. "
        "Return ONLY a valid JSON array, with no extra text.\n\n"
        + combined_toc_text
    )

    raw_entries = []
    for eng in expert_chain:
        if _is_google_translate_engine(eng) or not _has_valid_api_key(eng.get("api_url", ""), eng.get("api_key", ""), eng.get("model_id", "")):
            continue
        payload = {
            "model": eng["model_id"],
            "messages": [
                {"role": "system", "content": "You are a Table of Contents parser. Return only valid JSON."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
        }
        try:
            is_local = eng["api_url"].lower().startswith("http://")
            content = safe_chat_completion(
                eng["api_url"],
                eng["api_key"],
                payload,
                idle_timeout=180 if is_local else runtime.CLOUD_STREAM_IDLE_TIMEOUT,
                total_timeout=420 if is_local else 150,
                max_retries=2,
                retry_delays=[5, 12],
                apply_controls=True,
                apply_temperature=False,
            ).strip()
            if content:
                match = re.search(r"\[.*\]", content, flags=re.DOTALL)
                if match:
                    parsed = json.loads(match.group(0))
                    for item in parsed:
                        if isinstance(item, list) and len(item) >= 3:
                            try:
                                lvl = max(1, min(int(item[0]), 4))
                                title = _clean_toc_title(str(item[1]))
                                pg = int(re.sub(r"[^\d]", "", str(item[2])))
                                if title and pg > 0:
                                    t_norm_rh = _normalize_text(_strip_running_header_digits(title))
                                    rh_key = None
                                    if running_hdrs and t_norm_rh:
                                        rh_key = next((rh for rh in running_hdrs
                                                       if t_norm_rh == rh or difflib.SequenceMatcher(None, t_norm_rh, rh).ratio() >= 0.85), None)
                                    raw_entries.append([lvl, title, pg, rh_key])
                            except Exception:
                                continue
            if raw_entries:
                break
        except Exception as e:
            if "timed out" in str(e).lower() or isinstance(e, TimeoutError):
                _supervisor_record_timeout(eng["api_url"], eng["model_id"], reason="timeout TOC")
            print(f"[!] Nie udało się sparsować spisu treści przez {eng['model_id']} ({e}).")

    if not raw_entries:
        return []

    # v1.8.1: wpis pasujący do żywej paginy — wyrzuć tylko paginę z tytułem KSIĄŻKI/autorem („7 - TYTUŁ KSIĄŻKI”),
    # zachowaj rozdział, którego tytuł jest drukowany u góry jego własnych stron („WHO WAS VIKTOR SCHAUBERGER?”).
    raw_entries = _filter_toc_running_header_entries(doc, raw_entries)

    offsets = []
    for _, title, book_page in raw_entries[:8]:
        norm_title = _normalize_text(title)
        if len(norm_title) < 4:
            continue
        # v1.8.1: druk ma często 5–10 stron przedtytułowych bez numeru (okładka, spis, nota) — okno -5 gubiło
        # początek wstępu i rozdziałów, a mediana dawała -3 zamiast -5 (złe strony = brak numerów rozdziałów)
        search_start = max(0, book_page - 12)
        search_end = min(len(doc.pages), book_page + 45)
        for p_idx in range(search_start, search_end):
            if p_idx in toc_page_indices:
                continue
            page_txt = _normalize_text(doc.pages[p_idx].extract_text() or "")
            if norm_title in page_txt:
                offsets.append((p_idx + 1) - book_page)
                break

    page_offset = 0
    if offsets:
        offsets.sort()
        page_offset = offsets[len(offsets) // 2]
        print(f"Skalibrowano przesunięcie numeracji stron: {page_offset:+d} str.")

    # Naprawa oczywistych literówek drukarskich w numerach stron (np. pag. 1144 -> 144, pag. 1147 -> 147)
    # Bezpieczeństwo dla wycinków/próbek: nie ucinamy cyfr (np. 405 -> 5, 114 -> 14), gdy plik zawiera tylko
    # fragment pełnej książki albo gdy dany tytuł w ogóle nie występuje na docelowej stronie.
    total_doc_pages = len(doc.pages)
    valid_pages = [
        (bp + page_offset) if (1 <= (bp + page_offset) <= total_doc_pages) else None
        for _, _, bp in raw_entries
    ]
    oob_count = sum(1 for v in valid_pages if v is None)
    is_partial_excerpt = len(raw_entries) >= 6 and (oob_count / len(raw_entries)) >= 0.45
    _page_norm_cache: dict[int, str] = {}

    def _title_on_page(p_1based: int, title_txt: str) -> bool:
        if p_1based not in _page_norm_cache:
            try:
                _page_norm_cache[p_1based] = _normalize_text(doc.pages[p_1based - 1].extract_text() or "")
            except Exception:
                _page_norm_cache[p_1based] = ""
        ptxt = _page_norm_cache[p_1based]
        if not ptxt:
            return False
        nt = _normalize_text(title_txt)
        if nt and len(nt) >= 4 and nt in ptxt:
            return True
        toks = [w for w in nt.split() if len(w) >= 4]
        return len(toks) >= 2 and all(w in ptxt for w in toks[:3])

    if not is_partial_excerpt:
        for e_idx, (lvl, title, book_page) in enumerate(raw_entries):
            pdf_page = book_page + page_offset
            if 1 <= pdf_page <= total_doc_pages:
                continue
            # Jeśli sąsiedni wpis również leży blisko poza zakresem (np. 405 i 414), to dalsza część książki, nie literówka
            neighbor_oob_near = any(
                0 <= k < len(raw_entries)
                and valid_pages[k] is None
                and abs(raw_entries[k][2] - book_page) <= 30
                for k in (e_idx - 1, e_idx + 1)
            )
            if neighbor_oob_near:
                continue
            prev_pg = next((valid_pages[k] for k in range(e_idx - 1, -1, -1) if valid_pages[k] is not None), 1)
            next_pg = next((valid_pages[k] for k in range(e_idx + 1, len(raw_entries)) if valid_pages[k] is not None), total_doc_pages)
            has_next_valid = any(valid_pages[k] is not None for k in range(e_idx + 1, len(raw_entries)))
            bp_str = str(book_page)
            cands: list[int] = []
            if len(bp_str) >= 3:
                for cut_i in range(len(bp_str)):
                    c_str = bp_str[:cut_i] + bp_str[cut_i + 1:]
                    if c_str.isdigit():
                        c_pdf = int(c_str) + page_offset
                        if prev_pg <= c_pdf <= next_pg and 1 <= c_pdf <= total_doc_pages:
                            if _title_on_page(c_pdf, title) or (has_next_valid and not _page_norm_cache.get(c_pdf, "")):
                                cands.append(int(c_str))
            if cands:
                fixed_bp = min(cands, key=lambda c: abs((c + page_offset) - ((prev_pg + next_pg) / 2.0)))
                print(f"🔧 Naprawiono literówkę numeru strony w Spisie treści: '{title}' (str. {book_page} → {fixed_bp}).")
                raw_entries[e_idx] = [lvl, title, fixed_bp]
                valid_pages[e_idx] = fixed_bp + page_offset

    calibrated = []
    skipped_oob = 0
    for lvl, title, book_page in raw_entries:
        pdf_page = book_page + page_offset
        if pdf_page < 1 or pdf_page > total_doc_pages:
            skipped_oob += 1
            continue
        calibrated.append([lvl, title, pdf_page])

    if skipped_oob:
        print(f"ℹ️ Pominięto {skipped_oob} pozycji spisu treści wykraczających poza zakres tego pliku ({len(doc.pages)} str.).")
    print(f"Wygenerowano {len(calibrated)} zakładek z tekstowego spisu treści.")
    return calibrated


_TOC_TR_CACHE: dict[tuple[str, str], str] = {}
_TOC_ENGINE_STATE: dict = {"preferred": None, "fails": {}}


def _toc_engine_key(eng: dict) -> str:
    return f"{eng.get('api_url', '')}|{eng.get('model_id', '')}"


def _translate_toc_batch(
    part: list[str],
    target_lang: str,
    target_lang_name: str,
    expert_chain: list[dict],
    glossary_prompt: str = "",
) -> tuple[list[str], str]:
    """Jedna partia tytułów. Zwraca (tłumaczenia, nazwa silnika). Odporna na zgubione/sklejone pozycje."""
    gloss_suffix = f" {glossary_prompt}" if glossary_prompt else ""
    numbered = {str(i + 1): t for i, t in enumerate(part)}
    prompt = (
        f"Translate the book chapter titles below into {target_lang_name}. "
        "Input is a JSON object: key = item number, value = title. "
        "Return ONLY a JSON object with the SAME keys and the translated titles as values — "
        f"no comments, no markdown, no extra keys.{gloss_suffix}\n\n"
        + json.dumps(numbered, ensure_ascii=False)
    )

    # Kolejność: silnik, który ostatnio zadziałał → kolejność z ustawień (TOC #1, #2…) → bez silników w cooldownie
    now = time.monotonic()
    chain = [e for e in expert_chain if not _is_google_translate_engine(e)]
    pref = _TOC_ENGINE_STATE.get("preferred")
    chain.sort(key=lambda e: (0 if _toc_engine_key(e) == pref else 1))
    fails = _TOC_ENGINE_STATE["fails"]

    for eng in chain:
        if not _has_valid_api_key(eng.get("api_url", ""), eng.get("api_key", "")):
            continue
        ek = _toc_engine_key(eng)
        if fails.get(ek, 0) >= 3:
            continue  # ten silnik zawiódł już 3 razy w tym spisie — nie tracimy na niego czasu
        with _COOLDOWN_LOCK:
            if _MODEL_COOLDOWN_UNTIL.get(_eng_sig(eng.get("api_url", ""), eng.get("model_id", "")), 0.0) > now:
                continue
        is_local = eng["api_url"].lower().startswith("http://")
        payload = {
            "model": eng["model_id"],
            "messages": [
                {"role": "system", "content": f"You are a professional book translator into {target_lang_name}. Return only a clean JSON object."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
        }
        try:
            content = safe_chat_completion(
                eng["api_url"],
                eng["api_key"],
                payload,
                idle_timeout=120 if is_local else max(60, runtime.CLOUD_STREAM_IDLE_TIMEOUT),
                total_timeout=300 if is_local else 180,
                max_retries=1,
                retry_delays=[5],
                apply_controls=True,
                apply_temperature=False,
            ).strip()
            obj = None
            m_obj = re.search(r"\{.*\}", content or "", flags=re.DOTALL)
            if m_obj:
                try:
                    obj = json.loads(m_obj.group(0))
                except Exception:
                    obj = None
            if obj is None:
                m_arr = re.search(r"\[.*\]", content or "", flags=re.DOTALL)
                if m_arr:
                    try:
                        arr = json.loads(m_arr.group(0))
                        if isinstance(arr, list) and len(arr) == len(part):
                            obj = {str(i + 1): v for i, v in enumerate(arr)}
                    except Exception:
                        obj = None
            if isinstance(obj, dict):
                out: list[str] = []
                got = 0
                for i, orig_t in enumerate(part):
                    val = obj.get(str(i + 1))
                    if isinstance(val, dict):
                        val = val.get("output") or val.get("translation") or val.get("text") or (list(val.values())[-1] if val else "")
                    if isinstance(val, str) and val.strip():
                        out.append(_clean_toc_title(val))
                        got += 1
                    else:
                        out.append("")
                if got >= max(1, int(len(part) * 0.8)):
                    missing = [i for i, v in enumerate(out) if not v]
                    for i in missing:
                        try:
                            out[i] = _clean_toc_title(_google_translate_segment(part[i], target_lang) or part[i])
                        except Exception:
                            out[i] = _clean_toc_title(part[i])
                    _TOC_ENGINE_STATE["preferred"] = ek
                    fails[ek] = 0
                    return out, eng["model_id"]
                print(f"[!] Spis treści: {eng['model_id']} zwrócił tylko {got}/{len(part)} tytułów — próbuję kolejny silnik.")
            else:
                print(f"[!] Spis treści: {eng['model_id']} nie zwrócił poprawnego JSON — próbuję kolejny silnik.")
            fails[ek] = fails.get(ek, 0) + 1
        except Exception as e:
            fails[ek] = fails.get(ek, 0) + 1
            if "timed out" in str(e).lower() or isinstance(e, TimeoutError):
                _supervisor_record_timeout(eng["api_url"], eng["model_id"], reason="timeout tłumaczenia TOC")
            print(f"[!] Ostrzeżenie tłumaczenia zakładek przez {eng['model_id']} ({e}).")

    # Ostatnia deska ratunku: Google Translate tytuł po tytule (bez klucza), potem oryginał
    out_gt: list[str] = []
    gt_ok = True
    for t in part:
        if gt_ok:
            try:
                out_gt.append(_clean_toc_title(_google_translate_segment(t, target_lang) or t))
                continue
            except Exception:
                gt_ok = False
        out_gt.append(_clean_toc_title(t))
    return out_gt, ("Google Translate" if gt_ok else "—")


def translate_toc_titles(
    titles: list[str],
    target_lang: str,
    target_lang_name: str,
    expert_chain: list[dict],
    glossary_prompt: str = "",
) -> list[str]:
    """
    v1.7.8: tłumaczenie tytułów spisu treści w partiach po 25 (wcześniej 50 — modele gubiły pozycje i łapały timeouty),
    bez powtórzeń (te same tytuły tłumaczone raz), z zapamiętaniem silnika, który działa (lokalna Gemma nie jest już
    wypychana przez szybszy w teorii model chmurowy), i z Google Translate jako ostatnią deską ratunku.
    """
    if not titles:
        return []
    uniq = [t for t in dict.fromkeys(titles) if t and (target_lang, t) not in _TOC_TR_CACHE]
    if uniq:
        batch = 25
        n_b = math.ceil(len(uniq) / batch)
        if n_b > 1:
            print(f"🔤 Tłumaczenie spisu treści: {len(uniq)} unikalnych tytułów w {n_b} partiach po {batch}…")
        t_start = time.time()
        for b_i in range(n_b):
            part = uniq[b_i * batch:(b_i + 1) * batch]
            res, eng_name = _translate_toc_batch(part, target_lang, target_lang_name, expert_chain, glossary_prompt)
            for t_src, t_tr in zip(part, res):
                _TOC_TR_CACHE[(target_lang, t_src)] = t_tr
            if n_b > 1 and ((b_i + 1) % 5 == 0 or b_i + 1 == n_b):
                print(f"   🔤 Spis treści: partia {b_i + 1}/{n_b} ({eng_name}) — {int(time.time() - t_start)} s")
    return [_TOC_TR_CACHE.get((target_lang, t), _clean_toc_title(t)) if t else t for t in titles]


def _extract_pypdf_toc(reader: PdfReader) -> list[list]:
    toc: list[list] = []

    def _walk(items, level: int):
        for item in items:
            if isinstance(item, list):
                _walk(item, level + 1)
            else:
                try:
                    title = str(getattr(item, "title", "") or "").strip()
                    raw_pg = item.get("/Page") if hasattr(item, "get") else None
                    if isinstance(raw_pg, int) and not isinstance(raw_pg, bool):
                        # v1.7.8: niektóre generatory (np. konwersja HTML→PDF) zapisują stronę jako LICZBĘ (indeks),
                        # a nie odwołanie do obiektu strony — pypdf zwraca wtedy -1/None i zakładki uznawano za uszkodzone.
                        page_idx = int(raw_pg)
                    else:
                        page_idx = reader.get_destination_page_number(item)
                    if title and page_idx is not None and page_idx >= 0:
                        toc.append([level, title, page_idx + 1])
                except Exception:
                    continue

    try:
        if reader.outline:
            _walk(reader.outline, 1)
    except Exception:
        logger.debug("Reading pypdf outline failed", exc_info=True)
    return toc


def drop_absent_bookmarks(raw_toc: list[list], pdf_path: str, title_idx: int = 1) -> tuple[list[list], list[str]]:
    """Files with pages cut out keep bookmarks such as "cover", "copyright page", "contents", all pointing at one page.
    When 3 or more top-level bookmarks share a page, those whose title is not printed there are dropped (each would
    become an empty chapter page). Returns (kept, dropped titles)."""
    groups: dict[int, list[int]] = {}
    for i, it in enumerate(raw_toc):
        if int(it[0]) == 1:
            groups.setdefault(int(it[2]), []).append(i)
    drop: set[int] = set()
    for page_no, idxs in groups.items():
        if len(idxs) < 3:
            continue
        try:
            page = PdfReader(pdf_path).pages[page_no - 1]
            text = re.sub(r"[\W_]+", "", (page.extract_text() or "").lower())
        except Exception:
            continue
        if len(text) < 40:
            continue
        found = [i for i in idxs if (t := re.sub(r"[\W_]+", "", str(raw_toc[i][min(title_idx, len(raw_toc[i]) - 1)]).lower())) and t in text]
        keep = found or [idxs[0]]
        # a bookmark with its own sub-entries is a real part of the book
        drop.update(i for i in idxs if i not in keep and not (i + 1 < len(raw_toc) and int(raw_toc[i + 1][0]) > 1))
    return [it for i, it in enumerate(raw_toc) if i not in drop], [str(raw_toc[i][1]) for i in sorted(drop)]


def _extract_pdfium_toc(pdf_path: str) -> list[list]:
    """Odczytuje zakładki PDF bezpośrednio przez silnik PDFium (Chrome/Edge) — odporny na złożone drzewa stron."""
    toc: list[list] = []
    pdf_doc = None
    try:
        pdf_doc = pdfium.PdfDocument(pdf_path)
        for item in pdf_doc.get_toc():
            title = str(getattr(item, "title", "") or "").strip()
            page_idx = getattr(item, "page_index", None)
            lvl_raw = getattr(item, "level", 0)
            if title and page_idx is not None and int(page_idx) >= 0:
                lvl = max(1, min(int(lvl_raw) + 1, 4))
                toc.append([lvl, title, int(page_idx) + 1])
    except Exception:
        toc = []
    finally:
        if pdf_doc is not None:
            try:
                pdf_doc.close()
            except Exception:
                logger.debug("Closing pdfium document failed", exc_info=True)
    return toc


def _is_bare_roman_or_num(norm_title: str) -> bool:
    return bool(re.fullmatch(r"(?:\d+|[ivxlcdm]{1,7})", (norm_title or "").strip()))


def validate_pdf_toc_pages(
    pdf_path: str,
    toc_entries: list[list],
    title_idx: int = 1,
    pdf_reader: PdfReader | None = None,
) -> tuple[bool, int, int]:
    """Sprawdza na próbce do 24 zakładek, czy ich numery stron zgadzają się z rzeczywistym tekstem PDF."""
    if not toc_entries:
        return False, 0, 0
    try:
        reader = pdf_reader if pdf_reader is not None else PdfReader(pdf_path)
        total_p = len(reader.pages)
    except Exception:
        return True, 0, 0

    candidates = []
    for item in toc_entries:
        if not isinstance(item, list) or len(item) < 3:
            continue
        raw_t = str((item[title_idx] if len(item) > title_idx and item[title_idx] else item[1]) or "").strip()
        norm_t = _normalize_text(_strip_existing_toc_number(raw_t))
        if len(norm_t) < 5 or _is_bare_roman_or_num(norm_t):
            continue
        try:
            pg = int(item[2])
        except Exception:
            continue
        if 1 <= pg <= total_p:
            candidates.append((norm_t, pg))

    if len(candidates) < 3:
        return True, 0, 0

    max_samples = 24
    if len(candidates) > max_samples:
        step = len(candidates) / max_samples
        sample = [candidates[int(i * step)] for i in range(max_samples)]
    else:
        sample = candidates

    page_cache: dict[int, str] = {}

    def _get_page_norm(p_idx_0: int) -> str:
        if p_idx_0 not in page_cache:
            try:
                page_cache[p_idx_0] = _normalize_text(reader.pages[p_idx_0].extract_text() or "")
            except Exception:
                page_cache[p_idx_0] = ""
        return page_cache[p_idx_0]

    matched = 0
    for norm_t, pg in sample:
        words = [w for w in norm_t.split() if len(w) >= 4]
        found = False
        for p_idx in range(max(0, pg - 3), min(total_p, pg + 2)):
            p_txt = _get_page_norm(p_idx)
            if not p_txt:
                continue
            if norm_t in p_txt:
                found = True
                break
            if words and (sum(1 for w in words if w in p_txt) / len(words)) >= 0.65:
                found = True
                break
        if found:
            matched += 1

    return ((matched / max(1, len(sample))) >= 0.35), matched, len(sample)


def extract_and_translate_toc(
    pdf_path: str,
    progress: dict,
    progress_file: str,
    target_lang: str,
    target_lang_name: str,
    expert_chain: list[dict],
    glossary_dict: dict[str, str] | None = None,
    preextracted_toc: list[list] | None = None,
    allow_llm: bool = True,
) -> list[list]:
    is_epub = pdf_path.lower().endswith(".epub")
    old_tr_map: dict[str, str] = {}

    if "toc_translated" in progress and isinstance(progress["toc_translated"], list) and progress["toc_translated"]:
        cached = progress["toc_translated"]
        if is_epub:
            return cached
        if not runtime.FIX_TOC:
            return cached
        ok_cached, m_c, s_c = validate_pdf_toc_pages(pdf_path, cached, title_idx=3)
        if ok_cached:
            return drop_absent_bookmarks(cached, pdf_path, title_idx=3)[0]
        print(f"⚠️ Zapisane zakładki w progress.json mają błędne numery stron ({m_c}/{s_c}) — odświeżam Spis treści przez PDFium...")
        for it in cached:
            if isinstance(it, list) and len(it) > 3 and it[3] and it[1]:
                old_tr_map[_clean_toc_title(str(it[3])).lower()] = _clean_toc_title(str(it[1]))

    raw_toc = list(preextracted_toc) if preextracted_toc else []
    pdf_outline_corrupted = False

    if not raw_toc and not is_epub:
        pdfium_toc = _extract_pdfium_toc(pdf_path)
        if pdfium_toc:
            if not runtime.FIX_TOC:
                raw_toc = pdfium_toc
            else:
                ok_fi, m_f, s_f = validate_pdf_toc_pages(pdf_path, pdfium_toc, title_idx=1)
                if ok_fi:
                    raw_toc = pdfium_toc
                    print(f"✓ PDFium odczytał i zweryfikował {len(raw_toc)} zakładek PDF ({m_f}/{s_f} trafień na próbce).")
                else:
                    print(f"⚠️ Zakładki PDFium nie pasują do stron PDF ({m_f}/{s_f}). Sprawdzam zapasowy parser pypdf...")
                    pdf_outline_corrupted = True

        if not raw_toc:
            try:
                pypdf_toc = _extract_pypdf_toc(PdfReader(pdf_path))
                if pypdf_toc:
                    ok_py, m_p, s_p = validate_pdf_toc_pages(pdf_path, pypdf_toc, title_idx=1)
                    if ok_py:
                        raw_toc = pypdf_toc
                        pdf_outline_corrupted = False
                    else:
                        print(f"⚠️ Wbudowane zakładki PDF mają uszkodzone numery stron ({m_p}/{s_p}) — pomijam je; Spis treści powstanie z rzeczywistych nagłówków książki.")
                        pdf_outline_corrupted = True
            except Exception:
                logger.debug("Checking embedded PDF bookmarks failed", exc_info=True)

    if raw_toc and not is_epub:
        raw_toc, _absent = drop_absent_bookmarks(raw_toc, pdf_path)
        if _absent:
            print(f"🔖 Pominięto {len(_absent)} zakładek PDF bez treści w książce (strony, których w pliku nie ma): {', '.join(_absent[:8])}.")
    if raw_toc:
        src_label = "EPUB" if is_epub else "PDF"
        print(f"Znaleziono {len(raw_toc)} zakładek w {src_label}. Tłumaczenie na {target_lang_name}...")
    elif not is_epub:
        if pdf_outline_corrupted or not allow_llm:
            progress["toc_translated"] = []
            save_progress(progress_file, progress)
            return []
        print("Brak wbudowanych zakładek w PDF. Szukam tekstowego spisu treści...")
        raw_toc = extract_text_toc_via_llm(pdf_path, expert_chain)
        if raw_toc and _TEXT_TOC_PAGES:
            progress["text_toc_pages"] = sorted(_TEXT_TOC_PAGES)
        if not raw_toc:
            print("Nie znaleziono spisu treści — zakładki zostaną wygenerowane z nagłówków po tłumaczeniu.")
            return []
    else:
        print("Brak wbudowanego spisu treści w EPUB — zostanie wygenerowany z nagłówków H1/H2.")
        return []

    orig_titles = [_clean_toc_title(item[1]) for item in raw_toc]
    toc_gloss_prompt = ""
    if glossary_dict:
        filtered = filter_glossary_for_text(glossary_dict, " ".join(orig_titles))
        toc_gloss_prompt = format_glossary_prompt(filtered)

    if runtime.PROOFREAD_ONLY:
        tr_titles = list(orig_titles)
    else:
        tr_titles = [old_tr_map.get(t.lower(), "") for t in orig_titles]
        missing_idx = [i for i, v in enumerate(tr_titles) if not v]
        if missing_idx and allow_llm:
            missing_src = [orig_titles[i] for i in missing_idx]
            translated_missing = translate_toc_titles(
                missing_src, target_lang, target_lang_name, expert_chain, toc_gloss_prompt
            )
            for pos, i_orig in enumerate(missing_idx):
                tr_titles[i_orig] = translated_missing[pos] if pos < len(translated_missing) else orig_titles[i_orig]
        elif missing_idx:
            if len(missing_idx) > len(orig_titles) // 2:
                print("ℹ️ Tryb --rebuild: brak przetłumaczonych zakładek w progress.json — Spis treści powstanie z polskich nagłówków H1/H2.")
                return []
            for i_orig in missing_idx:
                tr_titles[i_orig] = orig_titles[i_orig]

    toc_translated = [[item[0], tr_titles[idx], item[2], orig_titles[idx]] for idx, item in enumerate(raw_toc)]
    progress["toc_translated"] = toc_translated
    save_progress(progress_file, progress)
    return toc_translated



_FRONT_BACK_MATTER_RE = re.compile(
    r"(?i)^\s*(?:\W*\s*)(?:publisher'?s note|note from the publisher|list of (?:illustrations|figures|plates|tables)|"
    r"contents|table of contents|foreword|preface|prologue|introduction|acknowledg(?:e)?ments?|dedication|"
    r"epilogue|afterword|appendix|appendices|notes|endnotes|references|bibliography|further reading|glossary|index|"
    r"about the author|nota wydawcy|od wydawcy|spis (?:ilustracji|rycin|tabel|treści)|przedmowa|wstęp|wprowadzenie|"
    r"prolog|epilog|posłowie|podziękowania|dodatek|aneks|przypisy|bibliografia|literatura|słowniczek|indeks|skorowidz|"
    r"prefacio|prólogo|introducción|introdução|apêndice|apéndice|notas|bibliografía|índice|vorwort|einleitung|anhang|"
    r"anmerkungen|literaturverzeichnis|préface|avant-propos|annexe|предисловие|введение|приложение|примечания|"
    r"библиография|содержание|послесловие)\b")


def detect_original_chapter_numbers(pdf_path: str, toc_translated: list[list], _try_shifts: bool = True) -> dict[int, int]:
    """v1.8.1: gdy strony spisu są przesunięte o 1–5 stron (stary spis z progress.json, złe przesunięcie numeracji),
    próbuje tych samych wpisów z przesunięciem — liczą się tylko indeksy wpisów, nie strony."""
    res = _detect_original_chapter_numbers_at(pdf_path, toc_translated)
    if res or not _try_shifts or not toc_translated:
        return res
    for shift in (-1, -2, 1, -3, 2, -4, -5):
        shifted = []
        for it in toc_translated:
            it2 = list(it)
            try:
                it2[2] = int(it2[2]) + shift
            except Exception:
                logger.debug("Shifting TOC page number failed", exc_info=True)
            shifted.append(it2)
        res = _detect_original_chapter_numbers_at(pdf_path, shifted)
        if res:
            return res
    return {}


def _detect_original_chapter_numbers_at(pdf_path: str, toc_translated: list[list]) -> dict[int, int]:
    """
    v1.7.6: czyta numery rozdziałów z ORYGINAŁU — strona rozdziału zaczyna się od samodzielnej liczby
    ('14' / 'CAPÍTULO 14' / 'XIV') nad tytułem. Zwraca {indeks wpisu TOC: numer}. Przedmowy bez numeru zostają bez numeru.
    v1.7.7: pomija numer STRONY drukowany u góry (np. '8' nad '1 / Imperativos Cristãos'), skleja liczby rozbite
    przez pypdf ('1 0' → 10), uzupełnia pojedynczą lukę (9 → ? → 11) i odrzuca ciągi, które nie idą kolejno (to nie rozdziały).
    """
    out: dict[int, int] = {}
    if not pdf_path or not pdf_path.lower().endswith(".pdf") or not toc_translated:
        return out
    try:
        reader = PdfReader(pdf_path)
        n_pages = len(reader.pages)
    except Exception:
        return out
    lvl1 = []
    for i, item in enumerate(toc_translated):
        try:
            lvl, pg = int(item[0]), int(item[2])
        except Exception:
            continue
        if lvl == 1 and 1 <= pg <= n_pages:
            lvl1.append((i, pg))
    if not lvl1:
        return out

    # 1. Czy książka drukuje numer strony u góry? (strona ZA początkiem rozdziału: pierwsza samodzielna liczba = nr strony + stała)
    diffs: dict[int, int] = {}
    samples = 0
    for _i, pg in lvl1:
        if pg + 1 > n_pages:
            continue
        nums_next = _page_top_numbers(reader, pg)  # strona pg+1 (indeks pg)
        samples += 1
        if nums_next:
            d = nums_next[0] - (pg + 1)
            diffs[d] = diffs.get(d, 0) + 1
    page_off = None
    if diffs and samples >= 3:
        d_best, d_cnt = max(diffs.items(), key=lambda kv: kv[1])
        if d_cnt >= max(3, int(samples * 0.6)):
            page_off = d_best

    # 2. Numer rozdziału = pierwsza samodzielna liczba, która NIE jest numerem strony
    for i, pg in lvl1:
        nums = _page_top_numbers(reader, pg - 1)
        if page_off is not None and nums and nums[0] == pg + page_off:
            nums = nums[1:]
        if nums:
            out[i] = nums[0]

    # 3. Pojedyncza luka między k-1 a k+1 → k (np. '1 0' nieczytelne w PDF)
    lvl1_idx = [i for i, _pg in lvl1]
    for a, b, c in zip(lvl1_idx, lvl1_idx[1:], lvl1_idx[2:]):
        if b not in out and a in out and c in out and out[c] - out[a] == 2:
            out[b] = out[a] + 1

    nums = [out[k] for k in sorted(out)]
    if len(nums) < 2 or any(b <= a for a, b in zip(nums, nums[1:])):
        return {}
    steps = [b - a for a, b in zip(nums, nums[1:])]
    if sum(1 for st in steps if st == 1) < len(steps) * 0.5:
        return {}  # numery skaczą co 2–3 — to numery stron, nie rozdziałów
    # v1.8.1: przedmowa, wstęp, dodatki, przypisy, bibliografia itp. nie mają numeru w oryginale — nie liczą się do progu
    n_core = sum(1 for i, _pg in lvl1 if not _FRONT_BACK_MATTER_RE.search(
        str(toc_translated[i][3] if len(toc_translated[i]) > 3 else toc_translated[i][1])))
    if len(out) < max(2, int(max(n_core, len(out)) * 0.6)):
        return {}
    return out



def _is_meaningful_title(title: str) -> bool:
    if not title:
        return False
    t = title.strip()
    if len(t) < 2 or len(t) > 160 or t.isdigit():
        return False
    low = t.lower()
    junk = ("microsoft word", "untitled", "document", "adobe", "indesign", ".pdf", ".docx", ".epub", "calibre")
    return not any(j in low for j in junk)


def extract_source_book_title(file_path: str, epub_meta_title: str = "") -> str:
    if epub_meta_title and _is_meaningful_title(epub_meta_title):
        return epub_meta_title.strip()

    if file_path.lower().endswith(".pdf"):
        try:
            meta_t = str((PdfReader(file_path).metadata or {}).get("/Title") or "").strip()
            if _is_meaningful_title(meta_t):
                return meta_t
        except Exception:
            logger.debug("Reading PDF metadata title failed", exc_info=True)

    base = os.path.splitext(os.path.basename(file_path))[0]
    # v1.8.1: znaczniki generatora próbek i kopii („K5_…_15str_OCR300”, „_3rozdz”, „(1)”) nie są częścią tytułu
    tb = re.sub(r"^K\d{1,2}_", "", base)
    tb = re.sub(r"_\d{1,4}(?:str|rozdz|pages?|ch)(?:_OCR\d{2,4})?$", "", tb, flags=re.I)
    tb = re.sub(r"\s*\(\d{1,3}\)$", "", tb)
    # v1.8.1: dopiski wersji pliku („_-_WEB”, „-web”, „_print”, „_final”) nie są częścią tytułu
    _tb2 = re.sub(r"(?:[\s_\-]+(?:WEB|web|Web|PRINT|print|Print|final|FINAL|Final)){1,2}$", "", tb)
    if len(re.findall(r"[^\W_]+", _tb2)) >= 2:
        tb = _tb2
    cleaned = re.sub(r"[_\-]+", " ", tb).strip()
    return cleaned or base


def _capitalize_book_title(title: str) -> str:
    t = (title or "").strip()
    if not t:
        return t
    # Capitalize leading lowercase letter unless camelCase brand like "iPhone" / "eBay"
    if t[0].islower() and (len(t) == 1 or not t[1].isupper()):
        return t[0].upper() + t[1:]
    return t


def translate_book_title(
    source_title: str,
    target_lang: str,
    target_lang_name: str,
    expert_chain: list[dict],
    glossary_prompt: str = "",
) -> str:
    if not source_title or not source_title.strip():
        return ""
    gloss_suffix = f" {glossary_prompt}" if glossary_prompt else ""

    for eng in _order_draft_chain_by_cooldown(expert_chain):
        if _is_google_translate_engine(eng):
            try:
                tr_g = _google_translate_segment(source_title, target_lang).strip()
                if 1 <= len(tr_g) <= 140:
                    return _capitalize_book_title(tr_g)
            except Exception:
                continue

        if not _has_valid_api_key(eng.get("api_url", ""), eng.get("api_key", ""), eng.get("model_id", "")):
            continue

        payload = {
            "model": eng["model_id"],
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"You are a book title translator into {target_lang_name}. "
                        "Return ONLY the clean translated book title on a single line, "
                        f"with no quotes, no subtitles explanation, and no extra commentary.{gloss_suffix}"
                    ),
                },
                {
                    "role": "user",
                    "content": f"Translate this book title into {target_lang_name}: {source_title}",
                },
            ],
            "temperature": 0.1,
        }
        try:
            is_local = eng["api_url"].lower().startswith("http://")
            raw = safe_chat_completion(
                eng["api_url"],
                eng["api_key"],
                payload,
                idle_timeout=120 if is_local else min(45, runtime.CLOUD_STREAM_IDLE_TIMEOUT),
                total_timeout=240 if is_local else 90,
                max_retries=2,
                retry_delays=[4, 10],
                apply_controls=True,
                apply_temperature=False,
            ).strip()
            if raw:
                raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
                first_line = raw.splitlines()[0].strip().strip('"\'«»„”*#[]{} ')
                if 2 <= len(first_line) <= 140 and re.search(
                    r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż0-9\u0400-\u04FF\u4e00-\u9fff\u0600-\u06FF\u0E00-\u0E7F\u1E00-\u1EFF\u0900-\u097F\u3040-\u30FF\uAC00-\uD7AF\u0590-\u05FF]",
                    first_line,
                ):
                    return _capitalize_book_title(first_line)
        except Exception as e:
            err_low = str(e).lower()
            if not eng["api_url"].lower().startswith("http://") and ("timed out" in err_low or isinstance(e, TimeoutError)):
                _supervisor_record_timeout(eng["api_url"], eng["model_id"], reason="timeout tytułu")
            print(f"[!] Ostrzeżenie tłumaczenia tytułu przez {eng['model_id']} ({e}).")
    return ""


