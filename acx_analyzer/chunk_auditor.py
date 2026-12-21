"""1:1 chunk auditor (HTML <-> PDF) and full single-book backup analyzer."""
from __future__ import annotations

from collections import Counter
import json
import logging
import math
import os
import re
import sqlite3
from bs4 import BeautifulSoup, Tag
from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)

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
from acx_analyzer.actions import _check_cancel, _scan_dir_files, reset_chunks_in_book_dir
from acx_analyzer.final_auditor import (
    _check_toc_headings_for_book,
    _empty_pdf_audit,
    _find_backup_root_sibling_pdf_out,
    audit_final_book_files,
    locate_final_book_pdf,
)
from acx_analyzer.scorer import compute_book_quality_score
from acx_analyzer.text_checks import (
    ARTIFACT_HTML_RE,
    ARTIFACT_LATEX_RE,
    COPYRIGHT_LINE_RE,
    CORRUPTED_LATEX_ESC_RE,
    DEBUG_IMG_CAP_RE,
    LOST_FORMULA_RE,
    THINK_LEAK_RE,
    UNTRANSLATED_LABELS_RE,
    _add_snippet,
    _az_boundary_dup_sentences,
    _clip,
    _compile_glossary_rules,
    _strip_running_header_digits,
    check_chunk_glossary_compliance,
    check_language,
    check_language_by_paragraphs,
    check_sentence_continuity,
    check_toc_titles_vs_glossary,
    count_duplicate_paragraphs,
    count_glued_poetry_words,
    detect_duplicate_blocks,
    detect_photo_ocr_noise,
    detect_running_headers_from_chunk_pdfs,
    extract_pdf_text,
)

logger = logging.getLogger(__name__)


def analyze_book_dir(
    book_dir: str,
    reset_bad: bool = False,
    progress_cb=None,
    reset_truncated: bool = False,
    cancel_event=None,
    reset_warnings: bool = False,
) -> dict:
    """Przeprowadza pełną diagnostykę jednego folderu książki (paczki + plik końcowy + grafiki + glosariusz + SQLite + Score 0–100)."""
    book_dir = os.path.abspath(book_dir)
    folder_name = os.path.basename(os.path.normpath(book_dir))
    target_lang = detect_target_lang_from_folder(folder_name)

    lines: list[str] = [
        "=" * 88,
        f"KSIĄŻKA: {folder_name}",
        f"Ścieżka: {book_dir}",
        "=" * 88,
    ]

    def _stage(frac: float, key: str) -> None:
        _check_cancel(cancel_event)
        if progress_cb:
            try:
                progress_cb(folder_name, frac, -1, key)
            except Exception:
                logger.debug("Progress callback failed", exc_info=True)

    _stage(0.0, "st_files")
    chunk_htmls, chunk_pdfs, progress_path, prog_data = _scan_dir_files(book_dir)
    glossary_entries, glossary_files = load_book_glossary_entries(book_dir)
    human_rules, untr_rules = _compile_glossary_rules(glossary_entries)
    _stage(0.02, "st_sqlite")
    sqlite_audit = audit_sqlite_versions(book_dir, glossary_entries)

    empty_final = {
        "has_final_html": False, "final_html_file": "", "final_html_chars": 0,
        "final_pct": None, "volume_drop_pp": None, "has_final_pdf": False,
        "final_pdf_file": "", "toc_total_links": 0, "toc_dead_links": 0,
        "toc_heading_targets": 0, "toc_p_targets": 0, "toc_fallback_targets": 0,
        "toc_out_of_order": 0, "pdf_bookmarks_total": 0, "pdf_bookmarks_out_of_order": 0,
        "pdf_audit": _empty_pdf_audit(),
        "duplicate_toc_blocks": 0, "running_header_leaks": 0, "json_leak_final": False,
        "think_leak_final": 0, "lost_formulas_final": 0,
        "images": {
            "total": 0, "missing_files": 0, "empty_slots": 0, "debug_captions": 0,
            "visual_duplicates": 0, "ocr_noise_near_img": 0, "orig_captions": 0,
            "ai_captions": 0, "caption_collisions": 0, "uncaptioned": 0,
        },
        "issues": [],
    }

    if not chunk_htmls:
        lines.append("⚠️ Brak plików *_chunk_*.html w tym folderze.")
        lines.append("")
        return {
            "folder_name": folder_name,
            "path": book_dir,
            "target_lang": target_lang,
            "progress_path": progress_path,
            "has_progress": bool(progress_path),
            "total_chunks": 0,
            "chunks_with_pdf": 0,
            "critical_count": 0,
            "warning_count": 0,
            "ok_count": 0,
            "critical_chunks": [],
            "missing_chunks": sorted(chunk_pdfs.keys()),
            "missing_count": len(chunk_pdfs),
            "truncated_chunks": [],
            "warning_chunks": [],
            "status": "empty",
            "score": 0,
            "grade": "—",
            "score_breakdown": {"chunks_penalty": 0, "final_penalty": 0, "images_penalty": 0, "glossary_penalty": 0},
            "sum_html_chars": 0,
            "sum_pdf_chars": 0,
            "overall_ratio": None,
            "final_audit": empty_final,
            "glossary_audit": {
                "files": glossary_files,
                "total_entries": len(glossary_entries),
                "human_entries": sum(1 for e in glossary_entries if e.get("human_edit")),
                "ai_entries": sum(1 for e in glossary_entries if e.get("ai_edit")),
                "human_violations_count": 0,
                "untranslated_terms_count": 0,
                "violated_chunks": [],
            },
            "sqlite_audit": sqlite_audit,
            "rows": [],
            "reset_info": None,
            "text_lines": lines,
        }

    sorted_indices = sorted(chunk_htmls.keys())
    total_chunks = len(sorted_indices)
    chunk_raws: dict[int, str] = {}
    chunk_soups: dict[int, BeautifulSoup] = {}
    read_errors: dict[int, str] = {}

    _stage(0.04, "st_read_chunks")
    for _ri, idx in enumerate(sorted_indices, start=1):
        if _ri % 10 == 0 and progress_cb:
            try:
                progress_cb(folder_name, 0.04 + 0.06 * _ri / max(1, len(sorted_indices)), -1, f"st_read_chunks|{_ri}|{len(sorted_indices)}")
            except Exception:
                logger.debug("Progress callback failed", exc_info=True)
        try:
            with open(chunk_htmls[idx], "r", encoding="utf-8", errors="replace") as f:
                raw_h = f.read()
            chunk_raws[idx] = raw_h
            chunk_soups[idx] = extract_visible_body_soup(raw_h)
        except Exception as e:
            read_errors[idx] = str(e)

    _stage(0.10, "st_headers")
    running_headers = detect_running_headers_from_chunk_pdfs(chunk_pdfs)
    _stage(0.13, "st_toc_heads")
    missing_toc_map, unformatted_toc_map, skipped_absent_toc = _check_toc_headings_for_book(
        chunk_soups, prog_data, chunk_pdfs, running_headers=running_headers
    )
    pending_pdf_chunks = sorted(idx for idx in chunk_pdfs.keys() if idx not in chunk_htmls)

    critical_chunks: list[int] = []
    warning_chunks: list[int] = []
    ok_count = 0
    chunks_with_pdf = 0
    rows: list[dict] = []
    total_gloss_human_viol = 0
    total_gloss_untr_viol = 0
    gloss_violated_chunks: list[int] = []
    toc_syn_msgs_by_chunk: dict[int, list[str]] = {}
    final_fix_data: dict[int, dict] = {}
    toc_unf_msgs_by_chunk: dict[int, list[str]] = {}
    json_msgs_by_chunk: dict[int, list[str]] = {}
    line_idx_by_chunk: dict[int, int] = {}

    lines.append(f"{'Paczka':<8} | {'HTML zn.':>8} | {'PDF zn.':>8} | {'Stosunek':>8} | {'Status / Wykryte problemy'}")
    lines.append("-" * 88)

    for pos, idx in enumerate(sorted_indices, start=1):
        h_path = chunk_htmls[idx]
        p_path = chunk_pdfs.get(idx, "")
        if p_path:
            chunks_with_pdf += 1

        _check_cancel(cancel_event)
        if progress_cb:
            try:
                progress_cb(folder_name, pos, total_chunks)
            except Exception:
                logger.debug("Progress callback failed", exc_info=True)

        if idx in read_errors:
            msg = f"Błąd odczytu HTML: {read_errors[idx]}"
            lines.append(f"#{idx:<7} | {'ERR':>8} | {'-':>8} | {'-':>8} | ❌ {msg}")
            critical_chunks.append(idx)
            rows.append({
                "idx": idx,
                "html_file": os.path.basename(h_path),
                "pdf_file": os.path.basename(p_path) if p_path else "",
                "html_len": 0,
                "pdf_len": 0,
                "ratio": None,
                "status": "critical",
                "crit_flags": [msg],
                "warn_flags": [],
                "snippets": [{"severity": "critical", "category": "io", "message": msg, "excerpt": ""}],
                "preview": "",
            })
            continue

        raw_html = chunk_raws[idx]
        soup = chunk_soups[idx]
        html_plain = extract_visible_body_text(soup)
        pdf_plain = extract_pdf_text(p_path, running_headers=running_headers) if p_path else ""

        h_len = len(_reader_text(html_plain))  # v1.7.9zn: „$\frac{1}{2}$” (13 zn.) to dla czytelnika „1/2”
        p_len = len(pdf_plain)
        ratio = (h_len / p_len) if p_len >= 150 else None

        crit_flags: list[str] = []
        warn_flags: list[str] = []
        snippets: list[dict] = []

        _len_thr = get_length_thresholds(pdf_plain or "", target_lang, p_len)
        if ratio is not None:
            crit_thr = _len_thr["crit_min"]
            warn_thr = _len_thr["warn_min"]
            if ratio < crit_thr:
                msg_c = f"UCIĘTY TEKST ({ratio:.0%} oryginału!)"
                crit_flags.append(msg_c)
                _add_snippet(snippets, "critical", "volume", msg_c, f"Koniec paczki: …{html_plain[-180:]}")
            elif ratio < warn_thr:
                msg_w = f"podejrzanie krótki ({ratio:.0%})"
                warn_flags.append(msg_w)
                _add_snippet(snippets, "warning", "volume", msg_w, f"Koniec paczki: …{html_plain[-160:]}")
            elif ratio > _len_thr["crit_max"]:
                # v1.7.9zi: >crit_max oryginału to nie duble, tylko śmieci (np. ucięty JSON z pustymi liniami) — do resetu
                msg_c = f"NADMIAR TEKSTU / ŚMIECI ({ratio:.0%} oryginału!)"
                crit_flags.append(msg_c)
                _add_snippet(snippets, "critical", "volume", msg_c, f"Objętość {h_len} zn. vs {p_len} zn. PDF")
            elif ratio > _len_thr["warn_max"]:
                msg_w = f"nadmiar tekstu / duble ({ratio:.0%})"
                warn_flags.append(msg_w)
                _add_snippet(snippets, "warning", "volume", msg_w, f"Objętość {h_len} zn. vs {p_len} zn. PDF")
        elif h_len < (50 if get_script_profile(target_lang)["is_cjk"] else 150) and p_len >= 250:
            warn_flags.append("bardzo krótka paczka (<150 zn.)")
            _add_snippet(snippets, "warning", "volume", "Bardzo krótka paczka (<150 zn.)", html_plain)

        pdf_stripped = (pdf_plain or "").strip()
        pdf_ended_sentence = bool(_SENT_END_EXT_RE.search(pdf_stripped))
        if (
            html_plain.endswith(("...", "…"))
            and pdf_stripped
            and not pdf_stripped.endswith(("...", "…"))
            and (pdf_ended_sentence or (ratio is not None and ratio < _len_thr["low_vol"]))
        ):
            crit_flags.append("URWANY KONIEC (...)")
            _add_snippet(snippets, "critical", "trunc_end", "Urwany koniec paczki wielokropkiem", f"…{html_plain[-180:]}")

        # 1. Detekcja języka (cała paczka + akapit po akapicie)
        lang_issues = check_language_by_paragraphs(
            soup, html_plain, pdf_plain, target_lang=target_lang, snippets_out=snippets
        )
        crit_flags.extend(lang_issues)

        # 2. Brakujące i nieformatowane nagłówki rozdziałów z TOC
        is_low_vol = (ratio is not None and ratio < _len_thr["low_vol"])
        # v1.7.5: paczka o pełnej objętości — brakujące/synonimiczne tytuły TOC to nie ucięty rozdział
        is_full_vol = (ratio is not None and ratio >= _len_thr["full_vol"])
        if idx in missing_toc_map:
            if (is_low_vol or len(missing_toc_map[idx]) >= 2) and not is_full_vol:
                msg_m = "BRAK ROZDZIAŁU Z TOC: " + ", ".join(missing_toc_map[idx])
                crit_flags.append(msg_m)
                _add_snippet(snippets, "critical", "toc_missing", msg_m, html_plain[:200])
            else:
                msg_w = "niezgodny tytuł z TOC (możliwy synonim): " + ", ".join(missing_toc_map[idx])
                warn_flags.append(msg_w)
                toc_syn_msgs_by_chunk.setdefault(idx, []).append(msg_w)
                _add_snippet(snippets, "warning", "toc_missing", msg_w, html_plain[:180])
        if idx in unformatted_toc_map:
            titles_only = [t for t, _ in unformatted_toc_map[idx]]
            msg_unf = "nieformatowany tytuł (<p> zamiast <h2>): " + ", ".join(titles_only)
            warn_flags.append(msg_unf)
            toc_unf_msgs_by_chunk.setdefault(idx, []).append(msg_unf)
            for t_lbl, raw_p_ex in unformatted_toc_map[idx]:
                _add_snippet(snippets, "warning", "toc_unformatted", f"Tytuł w <p> zamiast <h2>: {t_lbl}", raw_p_ex)

        # 3. Wyciek surowego JSON i tagów myślenia / chattera AI
        raw_text_in_soup = soup.get_text(" ", strip=True)
        # v1.7.9zo: znacznik Doclinga „formula-not-decoded” (też przetłumaczony: „wzór-nie-odkodowany”, „[formula]”)
        # widoczny w tekście = wzór zgubiony. Od 3 w paczce → krytyczna (reset + ponowne tłumaczenie z tekstem PDF).
        _lf_matches = list(LOST_FORMULA_RE.finditer(raw_text_in_soup))
        _n_lost_f = len(_lf_matches)
        if _n_lost_f >= 3:
            _lf_s0 = _lf_matches[0]
            crit_flags.append(f"ZGUBIONE WZORY ({_n_lost_f} × „formula-not-decoded”)")
            _add_snippet(snippets, "critical", "lost_formulas", f"Zgubione wzory: {_n_lost_f} (znacznik Doclinga w tekście)",
                         raw_text_in_soup[max(0, _lf_s0.start() - 55): _lf_s0.end() + 45])
        elif _n_lost_f:
            _lf_s0 = _lf_matches[0]
            warn_flags.append(f"zgubione wzory: {_n_lost_f}")
            _add_snippet(snippets, "warning", "lost_formulas", f"Zgubione wzory: {_n_lost_f} (znacznik Doclinga w tekście)",
                         raw_text_in_soup[max(0, _lf_s0.start() - 55): _lf_s0.end() + 45])
        if '"output":' in raw_text_in_soup and not re.search(r'"output"\s*:\s*"(?:[^"\\]|\\.)*"', raw_text_in_soup, flags=re.DOTALL):
            # v1.7.9zi: ucięty JSON (bez zamykającego cudzysłowu) — składanie go nie rozpakuje, trafia do książki
            msg_c = 'WYCIEK SUROWEGO JSON (ucięty — nie do rozpakowania)'
            crit_flags.append(msg_c)
            m_j = re.search(r'.{0,35}"output"\s*:\s*.{0,120}', raw_text_in_soup)
            _add_snippet(snippets, "critical", "json_leak", msg_c, m_j.group(0) if m_j else '"output":')
        elif '"output":' in raw_text_in_soup:
            warn_flags.append('wyciek surowego JSON ("output":)')
            json_msgs_by_chunk.setdefault(idx, []).append('wyciek surowego JSON ("output":)')
            m_j = re.search(r'.{0,35}"output"\s*:\s*.{0,120}', raw_text_in_soup)
            _add_snippet(snippets, "warning", "json_leak", 'Wyciek surowego JSON ("output":)', m_j.group(0) if m_j else '"output":')

        th_chunk_hits = list(THINK_LEAK_RE.finditer(raw_html))
        if th_chunk_hits:
            crit_flags.append(f"WYCIEK MYŚLENIA AI (<think>/chatter: {len(th_chunk_hits)})")
            _add_snippet(
                snippets, "critical", "think_leak",
                "Wyciek tagów myślenia lub komentarza AI",
                raw_html[max(0, th_chunk_hits[0].start() - 20): th_chunk_hits[0].end() + 120],
            )

        # 4. Duble jedno- i wieloakapitowe + zdublowane nagłówki
        dup_cnt, max_dup_blk, dup_hdrs = detect_duplicate_blocks(soup, snippets_out=snippets)
        if max_dup_blk >= 3 or dup_cnt >= 4:
            crit_flags.append(f"DUBLE WIELOAKAPITOWE ({dup_cnt} akap., blok {max_dup_blk})")
        elif dup_cnt > 0:
            warn_flags.append(f"zdublowane akapity: {dup_cnt}" + (f" (blok {max_dup_blk})" if max_dup_blk >= 2 else ""))
        if dup_hdrs > 0 and idx == 1:
            # v1.7.6: tytuł książki / serii powtarza się na stronach tytułowych — informacja, nie błąd
            snippets[:] = [sn for sn in snippets if sn.get("category") != "dup_heading"]
        elif dup_hdrs > 0:
            warn_flags.append(f"zdublowany nagłówek rozdziału: {dup_hdrs}")

        # 5. Ciągłość zdań wewnątrz paczki
        cont_pairs: list[dict] = []
        orph_lower, mid_trunc = check_sentence_continuity(soup, pairs_out=cont_pairs, snippets_out=snippets)
        total_cont = orph_lower + mid_trunc
        if (total_cont >= 2 and is_low_vol) or total_cont >= 5:
            cont_msg = f"URWANY TEKST / BRAK CIĄGŁOŚCI (mała litera: {orph_lower}, urwane: {mid_trunc})"
            crit_flags.append(cont_msg)
        elif total_cont >= 1:
            cont_msg = f"drobne przerwania akapitów / OCR (mała lit.: {orph_lower}, urwane: {mid_trunc})"
            warn_flags.append(cont_msg)
        else:
            cont_msg = ""
        if cont_msg:
            final_fix_data[idx] = {"cont_msg": cont_msg, "pairs": cont_pairs}
        dup_msg_now = next((m for m in warn_flags + crit_flags if m.startswith("zdublowane akapity") or m.startswith("DUBLE WIELOAKAPITOWE")), "")
        if dup_msg_now:
            final_fix_data.setdefault(idx, {})
            final_fix_data[idx]["dup_msg"] = dup_msg_now
            final_fix_data[idx]["dup_texts"] = [
                sn.get("excerpt", "") for sn in snippets if sn.get("category") == "duplicate"
            ]

        # 6. Artefakty HTML, OCR LaTeX, zbita poezja, śmieci OCR ze zdjęć, etykiety i dialogi-listy
        art_html_hits = list(ARTIFACT_HTML_RE.finditer(raw_html))
        if art_html_hits:
            warn_flags.append(f"wyciek tagów HTML: {len(art_html_hits)}")
            _add_snippet(
                snippets, "warning", "html_artifact", "Wyciek tagów HTML",
                raw_html[max(0, art_html_hits[0].start() - 30): art_html_hits[0].end() + 90],
            )
        art_latex_hits = list(ARTIFACT_LATEX_RE.finditer(raw_html))
        if art_latex_hits:
            warn_flags.append(f"artefakty OCR LaTeX: {len(art_latex_hits)}")
            _add_snippet(
                snippets, "warning", "latex_artifact", "Artefakt OCR LaTeX",
                raw_html[max(0, art_latex_hits[0].start() - 30): art_latex_hits[0].end() + 90],
            )
        corr_latex_hits = list(CORRUPTED_LATEX_ESC_RE.finditer(html_plain))
        if len(corr_latex_hits) >= 2:
            warn_flags.append(f"uszkodzone komendy LaTeX (zjedzony \\): {len(corr_latex_hits)}")
            _add_snippet(
                snippets, "warning", "latex_corrupted",
                f"Uszkodzone komendy LaTeX (zjedzony \\: {len(corr_latex_hits)}×, np. ext/imes/rac)",
                html_plain[max(0, corr_latex_hits[0].start() - 35): corr_latex_hits[0].end() + 95],
            )

        glued_poetry = count_glued_poetry_words(soup, snippets_out=snippets)
        if glued_poetry > 0:
            warn_flags.append(f"zbita poezja / sklejone słowa: {glued_poetry} akap.")

        ocr_noise = detect_photo_ocr_noise(soup, snippets_out=snippets)
        if ocr_noise > 0:
            warn_flags.append(f"śmieci OCR ze zdjęć: {ocr_noise}")

        if target_lang == "pl":
            untr_lbl = list(UNTRANSLATED_LABELS_RE.finditer(html_plain))
            if untr_lbl:
                warn_flags.append(f"nieprzetłumaczone etykiety: {len(untr_lbl)}")
                _add_snippet(
                    snippets, "warning", "untr_label", "Nieprzetłumaczona etykieta",
                    html_plain[max(0, untr_lbl[0].start() - 30): untr_lbl[0].end() + 90],
                )

        ul_dialogues = 0
        ul_texts_flagged: list[str] = []
        for ul in soup.find_all("ul"):
            lis = ul.find_all("li", recursive=False)
            # v1.7.9: prawdziwe wyliczenia (a), (1), 1., a) to lista, nie dialog
            if lis and sum(
                1 for li in lis
                if re.match(r"^\s*(?:\(\s*[0-9a-zA-Z]{1,4}\s*\)|[0-9a-zA-Z]{1,3}[.)])\s", li.get_text(" ", strip=True))
            ) >= max(1, len(lis) // 2):
                continue
            if (
                lis
                and sum(
                    1
                    for li in lis
                    if len(li.get_text(strip=True)) >= 25
                    and re.search(r'[.!?…"”»]\s*$', li.get_text(strip=True))
                )
                / len(lis)
                >= 0.7
            ):
                ul_dialogues += 1
                ul_texts_flagged.extend(li.get_text(" ", strip=True) for li in lis)
                _add_snippet(snippets, "warning", "ul_dialogue", "Dialog sformatowany jako lista (•)", lis[0].get_text(" ", strip=True))
        if ul_dialogues:
            ul_msg = f"dialogi jako lista (•): {ul_dialogues}"
            warn_flags.append(ul_msg)
            final_fix_data.setdefault(idx, {})
            final_fix_data[idx]["ul_msg"] = ul_msg
            final_fix_data[idx]["ul_texts"] = ul_texts_flagged

        # 7. Zgodność z 4-kolumnowym glosariuszem
        g_human_hits, g_untr_hits = check_chunk_glossary_compliance(
            soup, human_rules, untr_rules, snippets_out=snippets
        )
        if g_human_hits:
            total_gloss_human_viol += len(g_human_hits)
            gloss_violated_chunks.append(idx)
            warn_flags.append("glosariusz (stary termin zamiast kol. 3): " + ", ".join(g_human_hits[:3]))
        if g_untr_hits:
            total_gloss_untr_viol += len(g_untr_hits)
            gl_msg = "glosariusz (nieprzetłumaczone): " + ", ".join(g_untr_hits[:3])
            warn_flags.append(gl_msg)
            # v1.7.9b: do sprawdzenia w pliku końcowym (np. stary spis treści usunięty przy składaniu)
            final_fix_data.setdefault(idx, {})
            final_fix_data[idx]["gl_msg"] = gl_msg
            final_fix_data[idx]["gl_terms"] = [
                m.group(1) for m in (re.match(r"„(.+?)”", h) for h in g_untr_hits) if m
            ]
            final_fix_data[idx]["gl_count"] = len(g_untr_hits)

        if crit_flags:
            row_status = "critical"
            critical_chunks.append(idx)
        elif warn_flags:
            row_status = "warning"
            warning_chunks.append(idx)
        else:
            row_status = "ok"
            ok_count += 1

        if crit_flags or warn_flags:
            ratio_str = f"{ratio * 100:6.1f}%" if ratio is not None else "    n/d"
            p_str = str(p_len) if p_len else "n/d"
            all_msgs = [f"❌ {m}" for m in crit_flags] + [f"⚠️ {m}" for m in warn_flags]
            line_idx_by_chunk[idx] = len(lines)
            lines.append(f"#{idx:<7} | {h_len:>8} | {p_str:>8} | {ratio_str:>8} | " + " ; ".join(all_msgs))

        rows.append({
            "idx": idx,
            "html_file": os.path.basename(h_path),
            "pdf_file": os.path.basename(p_path) if p_path else "",
            "html_len": h_len,
            "pdf_len": p_len,
            "ratio": round(ratio * 100, 1) if ratio is not None else None,
            "status": row_status,
            "crit_flags": crit_flags,
            "warn_flags": warn_flags,
            "snippets": snippets,
            "preview": _clip(html_plain, 260),
        })

    sum_html_chars = sum(r["html_len"] for r in rows)
    sum_pdf_chars = sum(r["pdf_len"] for r in rows if r["pdf_len"])
    overall_ratio = round((sum_html_chars / sum_pdf_chars) * 100.0, 1) if sum_pdf_chars >= 500 else None

    # Audyt pliku końcowego (HTML + PDF + grafiki + podpisy AI)
    _stage(0.70, "st_final_html")
    final_audit = audit_final_book_files(
        book_dir=book_dir,
        running_headers=running_headers,
        sum_pdf_chars=sum_pdf_chars,
        sum_html_chars=sum_html_chars,
        prog_data=prog_data,
        stage_cb=lambda fr, k: _stage(fr, k),
    )
    _stage(0.96, "st_score")

    # v1.7.5: problemy TOC w SUROWYCH paczkach, które finalny HTML już naprawił, są tylko informacją (ℹ️), bez kary:
    #   - synonimy / brakujące tytuły TOC   → gdy finalny HTML ma 0 martwych linków TOC,
    #   - tytuł w <p> zamiast <h2>          → gdy finalny HTML ma 0 zakładek prowadzących do <p>.
    fin_toc_ok = bool(final_audit.get("has_final_html")) and final_audit.get("toc_total_links", 0) > 0
    info_rules: list[tuple[dict[int, list[str]], str, bool]] = [
        (toc_syn_msgs_by_chunk, "toc_missing", fin_toc_ok and final_audit.get("toc_dead_links", 0) == 0),
        (toc_unf_msgs_by_chunk, "toc_unformatted", fin_toc_ok and final_audit.get("toc_p_targets", 0) == 0),
        # v1.7.9: wyciek JSON z surowej paczki, którego NIE ma w finalnym HTML (składanie go usuwa) — informacja, bez kary
        (json_msgs_by_chunk, "json_leak", bool(final_audit.get("has_final_html")) and not final_audit.get("json_leak_final")),
    ]
    toc_syn_info_chunks: list[int] = []
    toc_unf_info_chunks: list[int] = []
    for row in rows:
        r_idx = row["idx"]
        moved: list[str] = []
        for msg_map, cat, active in info_rules:
            if not active:
                continue
            msgs_r = msg_map.get(r_idx) or []
            if not msgs_r:
                continue
            row["warn_flags"] = [m for m in row["warn_flags"] if m not in msgs_r]
            row["snippets"] = [
                sn for sn in row["snippets"]
                if not (sn.get("category") == cat and sn.get("severity") == "warning")
            ]
            if cat == "json_leak":
                moved.append("wyciek JSON usunięty w pliku końcowym")
                continue
            moved.extend(msgs_r)
            (toc_syn_info_chunks if cat == "toc_missing" else toc_unf_info_chunks).append(r_idx)
        if not moved:
            continue
        row["info_flags"] = list(row.get("info_flags") or []) + moved
        if row["status"] == "warning" and not row["warn_flags"]:
            row["status"] = "ok"
            if r_idx in warning_chunks:
                warning_chunks.remove(r_idx)
            ok_count += 1
        if r_idx in line_idx_by_chunk:
            ratio_v = row.get("ratio")
            ratio_str = f"{ratio_v:6.1f}%" if ratio_v is not None else "    n/d"
            p_str = str(row["pdf_len"]) if row["pdf_len"] else "n/d"
            msgs = (
                [f"❌ {m}" for m in row["crit_flags"]]
                + [f"⚠️ {m}" for m in row["warn_flags"]]
                + [f"ℹ️ {m}" for m in row["info_flags"]]
            )
            lines[line_idx_by_chunk[r_idx]] = (
                f"#{r_idx:<7} | {row['html_len']:>8} | {p_str:>8} | {ratio_str:>8} | " + " ; ".join(msgs)
            )

    # v1.7.6: przerwania zdań i duble z surowych paczek, które składanie (--rebuild) naprawiło w finalnym HTML,
    # są tylko informacją (ℹ️) — paczki w backup/ się nie zmieniają, ale gotowa książka jest poprawna.
    fixed_in_final: dict[int, list[str]] = {}
    fin_name = final_audit.get("final_html_file") or ""
    fin_path = os.path.join(book_dir, fin_name) if fin_name else ""
    if final_fix_data and fin_path and os.path.isfile(fin_path):
        try:
            with open(fin_path, "r", encoding="utf-8", errors="replace") as fh_fix:
                fin_soup_fix = BeautifulSoup(fh_fix.read(), "html.parser")

            def _nf(t: str) -> str:
                t = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", t or "")
                return re.sub(r"\s+", " ", t).strip().lower().rstrip("…").strip()

            fin_ps = [_nf(x.get_text(" ", strip=True)) for x in fin_soup_fix.find_all(["p", "li"])]
            fin_ps = [x for x in fin_ps if x]
            fin_all = "\n".join(fin_ps)

            fin_li_set = {_nf(x.get_text(" ", strip=True))[:80] for x in fin_soup_fix.find_all("li")}
            # bez tabeli glosariusza na końcu książki (tam termin oryginalny występuje celowo)
            fin_full_low = "\n".join(
                _nf(x.get_text(" ", strip=True)) for x in fin_soup_fix.find_all(["p", "li", "h1", "h2", "h3", "h4"])
            )

            def _pair_still_broken(pr: dict) -> bool:
                head = _nf(pr["cur"])[:35]
                # v1.7.9b: poprzedni „akapit” to żywa pagina z numerem strony (np. „48 – Friedrich Jüergenson”),
                # którą składanie usuwa — naprawa = akapit z `cur` w pliku końcowym NIE zaczyna się od jego początku
                prev_raw = _nf(pr["prev"])
                if len(prev_raw) <= 70 and re.match(r"^\d{1,4}\s*[-–—|]\s*\S|^\S.{2,60}\s[-–—|]\s*\d{1,4}$", prev_raw):
                    if head and head in fin_all:
                        hits = [ptxt for ptxt in fin_ps if head in ptxt]
                        if hits and all(not ptxt.startswith(head) for ptxt in hits):
                            return False
                    return True
                # v1.7.9: numer strony / samotny '„' na końcu surowego akapitu znikają przy składaniu
                prev_clean = re.sub(r"[\s„“\"]+$", "", re.sub(r"\s*\d{1,4}\s*$", "", _nf(pr["prev"])))
                tail = prev_clean[-45:]
                if not tail or tail not in fin_all:
                    return True  # nie da się potwierdzić naprawy — zostaje ostrzeżenie
                for i_f, ptxt in enumerate(fin_ps[:-1]):
                    if ptxt.endswith(tail) and fin_ps[i_f + 1].startswith(head):
                        return True
                return False

            for row in rows:
                r_idx = row["idx"]
                fd = final_fix_data.get(r_idx)
                if not fd:
                    continue
                notes: list[str] = []
                if fd.get("cont_msg") and fd.get("pairs"):
                    left = [pr for pr in fd["pairs"] if _pair_still_broken(pr)]
                    n_fixed = len(fd["pairs"]) - len(left)
                    if n_fixed > 0:
                        old_m = fd["cont_msg"]
                        row["warn_flags"] = [m for m in row["warn_flags"] if m != old_m]
                        row["crit_flags"] = [m for m in row["crit_flags"] if m != old_m]
                        fixed_tails = [_nf(pr["prev"])[-40:] for pr in fd["pairs"] if pr not in left]
                        row["snippets"] = [
                            sn for sn in row["snippets"]
                            if not (sn.get("category") == "continuity" and any(ft and ft in _nf(sn.get("excerpt", "")) for ft in fixed_tails))
                        ]
                        if left:
                            lo = sum(1 for pr in left if pr["kind"] == "lower")
                            tr = len(left) - lo
                            row["warn_flags"].append(f"drobne przerwania akapitów / OCR (mała lit.: {lo}, urwane: {tr})")
                        notes.append(f"przerwania zdań naprawione w pliku końcowym: {n_fixed}")
                if fd.get("dup_msg") and fd.get("dup_texts"):
                    dup_ok = all(fin_all.count(_nf(t)[:110]) <= 1 for t in fd["dup_texts"] if _nf(t)[:110])
                    if dup_ok:
                        row["warn_flags"] = [m for m in row["warn_flags"] if m != fd["dup_msg"]]
                        row["crit_flags"] = [m for m in row["crit_flags"] if m != fd["dup_msg"]]
                        row["snippets"] = [sn for sn in row["snippets"] if sn.get("category") != "duplicate"]
                        notes.append("duble usunięte w pliku końcowym")
                if fd.get("gl_msg") and fd.get("gl_terms"):
                    # v1.7.9b: termin nieprzetłumaczony tylko w surowej paczce (np. stary spis treści usunięty przy składaniu)
                    if all(_nf(t) not in fin_full_low for t in fd["gl_terms"] if _nf(t)):
                        row["warn_flags"] = [m for m in row["warn_flags"] if m != fd["gl_msg"]]
                        row["snippets"] = [
                            sn for sn in row["snippets"]
                            if not (sn.get("category") == "glossary" and "Nieprzetłumaczony" in str(sn.get("message", sn.get("msg", ""))))
                        ]
                        total_gloss_untr_viol = max(0, total_gloss_untr_viol - int(fd.get("gl_count") or 0))
                        notes.append("nieprzetłumaczony termin nie występuje w pliku końcowym")
                if fd.get("ul_msg") and fd.get("ul_texts"):
                    # v1.7.9: cytaty/dialogi z jednoelementowych list są w finalnym HTML zwykłymi akapitami
                    if all(_nf(t)[:80] not in fin_li_set for t in fd["ul_texts"] if _nf(t)):
                        row["warn_flags"] = [m for m in row["warn_flags"] if m != fd["ul_msg"]]
                        row["snippets"] = [sn for sn in row["snippets"] if sn.get("category") != "ul_dialogue"]
                        notes.append("listy-cytaty zamienione na akapity w pliku końcowym")
                if not notes:
                    continue
                fixed_in_final[r_idx] = notes
                row["info_flags"] = list(row.get("info_flags") or []) + notes
                if row["status"] == "critical" and not row["crit_flags"]:
                    row["status"] = "warning" if row["warn_flags"] else "ok"
                    if r_idx in critical_chunks:
                        critical_chunks.remove(r_idx)
                    if row["status"] == "warning":
                        warning_chunks.append(r_idx)
                    else:
                        ok_count += 1
                elif row["status"] == "warning" and not row["warn_flags"]:
                    row["status"] = "ok"
                    if r_idx in warning_chunks:
                        warning_chunks.remove(r_idx)
                    ok_count += 1
                if r_idx in line_idx_by_chunk:
                    ratio_v = row.get("ratio")
                    ratio_str = f"{ratio_v:6.1f}%" if ratio_v is not None else "    n/d"
                    p_str = str(row["pdf_len"]) if row["pdf_len"] else "n/d"
                    msgs = (
                        [f"❌ {m}" for m in row["crit_flags"]]
                        + [f"⚠️ {m}" for m in row["warn_flags"]]
                        + [f"ℹ️ {m}" for m in row["info_flags"]]
                    )
                    lines[line_idx_by_chunk[r_idx]] = (
                        f"#{r_idx:<7} | {row['html_len']:>8} | {p_str:>8} | {ratio_str:>8} | " + " ; ".join(msgs)
                    )
            warning_chunks.sort()
        except Exception as e_fix:
            lines.append(f"⚠️ Weryfikacja napraw w pliku końcowym nieudana: {e_fix}")

    # v1.7.5 (etap 2): tytuły spisu treści vs glosariusz
    toc_gloss_hits = check_toc_titles_vs_glossary(prog_data, glossary_entries)

    score, grade, score_breakdown = compute_book_quality_score(
        total_chunks=total_chunks,
        critical_count=len(critical_chunks),
        warning_count=len(warning_chunks),
        final_audit=final_audit,
        glossary_human_violations=total_gloss_human_viol,
        sqlite_outdated_count=len(sqlite_audit.get("outdated_chunks") or []),
        glossary_untranslated_violations=total_gloss_untr_viol,
        toc_glossary_mismatches=len(toc_gloss_hits),
        missing_count=len(pending_pdf_chunks),
    )

    # Podsumowanie tekstowe do raportu
    lines.append("-" * 88)
    lines.append(f"⭐ OCENA JAKOŚCI KSIĄŻKI: {score}/100 ({grade})  [kary: paczki -{score_breakdown['chunks_penalty']} | plik końcowy -{score_breakdown['final_penalty']} | grafiki -{score_breakdown['images_penalty']} | glosariusz -{score_breakdown['glossary_penalty']}]")
    # v1.7.9: czytelne wyjaśnienie, skąd bierze się kara za paczki
    _n_crit = len(critical_chunks)
    _n_miss = len(pending_pdf_chunks)
    _n_warn = len(warning_chunks)
    _eff_tot = max(1, total_chunks + _n_miss)
    _crit_pen_v = round(min(42.0, (_n_crit + _n_miss) * max(3.5, 42.0 / _eff_tot)), 1)
    _warn_pen_v = round(min(13.0, (_n_warn / _eff_tot) * 45.0), 1)
    _miss_note = f" + brakujące {_n_miss}" if _n_miss else ""
    lines.append(
        f"   ℹ️ Jak liczona jest kara za paczki: ❌ krytyczne{_miss_note} −3,5 pkt za KAŻDĄ paczkę (max −42) → {_n_crit + _n_miss} × 3,5 = −{_crit_pen_v}; "
        f"⚠️ ostrzeżenia proporcjonalnie do udziału paczek: {_n_warn}/{_eff_tot} = "
        f"{(_n_warn / _eff_tot) * 100:.1f}% × 0,45 = −{_warn_pen_v} (max −13 przy ~29% paczek). "
        f"Błędy krytyczne i brakujące paczki ważą najwięcej; ostrzeżenia to drobne usterki."
    )
    lines.append(f"Sprawdzono paczek: {total_chunks} (porównanych 1:1 z PDF: {chunks_with_pdf})")
    if overall_ratio is not None:
        lines.append(f"📊 Łączna objętość treści <body> (bez CSS/JS): {sum_html_chars:,} / {sum_pdf_chars:,} zn. ({overall_ratio:.1f}% oryginału)")

    if final_audit["has_final_html"]:
        fpct_str = f" ({final_audit['final_pct']:.1f}% oryginału)" if final_audit["final_pct"] is not None else ""
        lines.append(
            f"📘 Plik końcowy HTML ({final_audit['final_html_file']}): {final_audit['final_html_chars']:,} zn.{fpct_str}"
        )
        if final_audit["toc_total_links"] > 0:
            lines.append(
                f"📑 Zakładki HTML: {final_audit['toc_total_links']} linków | "
                f"nagłówki H1-H4={final_audit['toc_heading_targets']}, <p>={final_audit['toc_p_targets']}, "
                f"fallback={final_audit['toc_fallback_targets']} | martwe={final_audit['toc_dead_links']} | "
                f"poza kolejnością={final_audit['toc_out_of_order']}"
            )
        if final_audit.get("toc_incomplete"):
            ti = final_audit["toc_incomplete"]
            lines.append(
                f"❌ Spis treści NIEKOMPLETNY: {ti['links']} zakładek, oryginał ~{ti['expected']} "
                f"(drukowany spis: {ti['printed']} poz., rozdziały w tekście: {ti['chapters']}) — szybka przebudowa uzupełni spis (Etap 4.5)."
            )
        if final_audit.get("printed_toc_leftover", 0) >= 4:
            lines.append(f"❌ Resztki drukowanego spisu treści w książce: {final_audit['printed_toc_leftover']} wpisów (stare numery stron).")
        if final_audit.get("lost_chapter_headings"):
            lc = final_audit["lost_chapter_headings"]
            lines.append(f"❌ Zgubione nagłówki rozdziałów: {len(lc)} (rozdz. {', '.join(str(x) for x in lc[:20])}) — szybka przebudowa przywróci je.")
        if final_audit.get("double_numbered_headings", 0) > 0:
            lines.append(f"⚠️ Numeracja spisu niezgodna z numerami rozdziałów książki („1.50. 48 …”, „2.1.1. …”): {final_audit['double_numbered_headings']} nagłówków.")
        if final_audit.get("lone_number_headings", 0) > 0:
            lines.append(f"⚠️ Samotne numery rozdziałów jako osobne nagłówki: {final_audit['lone_number_headings']}.")
        if final_audit.get("lonely_heading_pages", 0) > 0:
            lines.append(f"⚠️ Nagłówki rozdziałów same na stronie (PDF): {final_audit['lonely_heading_pages']}")
        if final_audit.get("stacked_headings", 0) > 0:
            lines.append(f"❌ Nagłówki rozdziałów ułożone jeden pod drugim bez treści: {final_audit['stacked_headings']} — szybka przebudowa przeniesie je na właściwe miejsca.")
        if final_audit.get("bookmarks_clustered"):
            bc = final_audit["bookmarks_clustered"]
            lines.append(f"❌ Zakładki PDF skupione na str. {bc['first']}–{bc['last']} ({bc['count']} zakładek, książka ma {bc['pages']} str.) — szybka przebudowa poprawi strony spisu.")
        if final_audit.get("raw_latex", 0) > 0:
            lines.append(f"⚠️ Surowy zapis LaTeX w tekście: {final_audit['raw_latex']} miejsc (np. „$2.11$”, „\\frac”).")
        if final_audit.get("wall_text", 0) > 0:
            lines.append(f"{'❌' if final_audit['wall_text'] >= 10 else '⚠️'} Ściana tekstu (wzory/podtytuły w jednym akapicie): {final_audit['wall_text']} akapitów — szybka przebudowa je rozbije.")
        if final_audit.get("dup_sentences", 0) > 0:
            lines.append(f"⚠️ Zdublowane zdania na styku akapitów (koniec akapitu powtórzony na początku następnego): {final_audit['dup_sentences']} miejsc — szybka przebudowa je usunie.")
        if final_audit.get("fig_refs", 0) >= 5 and final_audit.get("fig_images", 0) < 0.5 * final_audit["fig_refs"]:
            lines.append(f"❌ Brak rysunków: odwołań do rysunków {final_audit['fig_refs']}, rysunków w książce {final_audit['fig_images']}.")
        if final_audit.get("garbled_math", 0) > 0:
            lines.append(f"⚠️ Rozbite wzory (np. „dy dx = 13x12”): {final_audit['garbled_math']} miejsc — paczki do ponownego tłumaczenia.")
        if final_audit.get("label_inconsistency", 0) > 0:
            lines.append("⚠️ Niespójne etykiety strukturalne (np. „Zadania IV” i „Ćwiczenia IV”) — szybka przebudowa ujednolici.")
        if final_audit.get("dead_page_refs", 0) > 0:
            lines.append(f"⚠️ Odwołania „str. N” bez linku: {final_audit['dead_page_refs']} — szybka przebudowa zamieni je na linki.")
        if final_audit["duplicate_toc_blocks"] > 0:
            lines.append(f"❌ Wykryto zdublowany stary Spis treści w treści książki: {final_audit['duplicate_toc_blocks']} blok(i)!")
        if final_audit["running_header_leaks"] > 0:
            lines.append(f"⚠️ Pozostałe żywe paginy / Copyright w finalnym HTML: {final_audit['running_header_leaks']}")
        if final_audit["json_leak_final"] or final_audit["think_leak_final"]:
            lines.append(f"❌ Wycieki techniczne w finalnym HTML: JSON={'TAK' if final_audit['json_leak_final'] else 'NIE'}, <think>/chatter={final_audit['think_leak_final']}")
        if final_audit.get("lost_formulas_final", 0) > 0:
            _lf_ic = "❌" if final_audit["lost_formulas_final"] >= 3 else "⚠️"
            lines.append(f"{_lf_ic} Nieodkodowane wzory w finalnym HTML (formula-not-decoded / wzór-nie-zdekodowany): {final_audit['lost_formulas_final']} miejsc.")

        imgs = final_audit["images"]
        if imgs["total"] > 0 or imgs["empty_slots"] > 0:
            lines.append(
                f"🖼️ Grafiki ({imgs['total']} szt.): brakujące={imgs['missing_files']}, "
                f"duplikaty wizualne={imgs['visual_duplicates']}, puste sloty={imgs['empty_slots']}, "
                f"podpisy debug={imgs['debug_captions']}, śmieci OCR={imgs['ocr_noise_near_img']} | "
                f"podpisy: oryg. 1:1={imgs['orig_captions']}, AI Vision={imgs['ai_captions']}, "
                f"bez podpisu={imgs['uncaptioned']}, kolizje AI/oryg.={imgs['caption_collisions']}"
            )

    if final_audit["has_final_pdf"]:
        lines.append(
            f"📕 Finalny PDF ({final_audit['final_pdf_file']}): zakładki Outline={final_audit['pdf_bookmarks_total']}, "
            f"poza kolejnością={final_audit['pdf_bookmarks_out_of_order']}"
        )
        pa = final_audit.get("pdf_audit") or {}
        if pa.get("checked"):
            src_lbl = " [z pdf_out/]" if pa.get("source") == "pdf_out" else ""
            p1_lbl = (
                "❌ wyciek paska / brak okładki" if pa.get("cover_issue")
                else ("OK" if pa.get("cover_file_present") else "n/d (brak pliku *_cover.*)")
            )
            lines.append(
                f"🔎 Audyt PDF{src_lbl}: stron={pa['pages']} | str. 1: {p1_lbl} (grafik={pa.get('page1_images')}, "
                f"pasek A-/A+={'TAK' if pa.get('page1_reader_bar') else 'NIE'}) | "
                f"Glosariusz pionowe litery={pa['glossary_vertical_runs']} | napisy 'image'={pa['image_word_leaks']} | "
                f"zakładki: {pa['bookmarks_total']}"
                + (" (❌ BRAK)" if pa.get("bookmarks_missing") else "")
                + f", na puste strony={pa['bookmarks_blank_targets']}, cofnięte={pa['bookmarks_out_of_order']}"
            )
        elif pa.get("error"):
            lines.append(f"⚠️ Audyt PDF nieudany: {pa['error']}")

    if glossary_entries:
        h_cnt = sum(1 for e in glossary_entries if e.get("human_edit"))
        a_cnt = sum(1 for e in glossary_entries if e.get("ai_edit"))
        lines.append(
            f"📖 Glosariusz 4-kol. ({len(glossary_entries)} pojęć · ✍️ {h_cnt} ludzkich · 🎓 {a_cnt} AI): "
            f"stare terminy kol. 2={total_gloss_human_viol}, nieprzetłumaczone={total_gloss_untr_viol}"
        )
    if sqlite_audit["has_db"]:
        m_str = ", ".join(f"{k} ({v})" for k, v in list(sqlite_audit["models_used"].items())[:4]) or "brak"
        lines.append(
            f"🗄️ Historia SQLite ({sqlite_audit['tracked_chunks']} paczek): nieaktualnych={len(sqlite_audit['outdated_chunks'])} | modele: {m_str}"
            + (
                " | ℹ️ tylko informacyjnie (0 błędów terminologii — glosariusz AI zmienia hash w locie)"
                if sqlite_audit["outdated_chunks"] and (total_gloss_human_viol + total_gloss_untr_viol) == 0
                else ""
            )
        )

    if pending_pdf_chunks:
        lines.append(f"🔧 Paczki czekające na dogranie (zresetowane / brak HTML): {len(pending_pdf_chunks)} -> {pending_pdf_chunks}")
    if toc_gloss_hits:
        kind_lbl = {"missing_term": "brak terminu", "old_term": "stary termin kol. 2", "misspelling": "literówka terminu"}
        lines.append(f"🔤 Spis treści vs glosariusz: {len(toc_gloss_hits)} niezgodności")
        for h in toc_gloss_hits:
            if h["kind"] == "misspelling":
                detail = f"„{h['found']}” ≈ „{h['expected']}” ({h['term_orig']})"
            elif h["kind"] == "old_term":
                detail = f"„{h['found']}” → oczekiwano „{h['expected']}” ({h['term_orig']}, kol. 3)"
            else:
                detail = f"„{h['term_orig']}” → oczekiwano „{h['expected']}” ({h['source']})"
            lines.append(f"   ⚠️ str. {h['page']}: „{h['title']}” — {kind_lbl.get(h['kind'], h['kind'])}: {detail}")
    elif glossary_entries and prog_data and prog_data.get("toc_translated"):
        lines.append("🔤 Spis treści vs glosariusz: 0 niezgodności")
    if fixed_in_final:
        lines.append(
            f"ℹ️ Naprawione przy składaniu (finalny HTML) — bez kary: {len(fixed_in_final)} paczek -> {sorted(fixed_in_final)}"
        )
    if toc_syn_info_chunks:
        lines.append(
            f"ℹ️ Synonimy tytułów TOC w surowych paczkach bez kary (finalny HTML: 0 martwych linków): "
            f"{len(toc_syn_info_chunks)} -> {toc_syn_info_chunks}"
        )
    if toc_unf_info_chunks:
        lines.append(
            f"ℹ️ Tytuły <p> zamiast <h2> w surowych paczkach bez kary (finalny HTML: <p>=0): "
            f"{len(toc_unf_info_chunks)} -> {toc_unf_info_chunks}"
        )
    if skipped_absent_toc:
        lines.append(f"ℹ️ Pominięto kontrolę {skipped_absent_toc} rozdziałów TOC należących do brakujących/zresetowanych paczek.")
    lines.append(f"❌ Krytyczne (ucięte / język / brak TOC / duże duble): {len(critical_chunks)} -> {critical_chunks}")
    lines.append(f"⚠️ Ostrzeżenia (drobne duble / nagłówki <p> / artefakty / glosariusz): {len(warning_chunks)} -> {warning_chunks}")

    # v1.7.6: paczki z urwanym tekstem, którego składanie NIE naprawiło (do ponownego tłumaczenia)
    # v1.7.9y: tylko poważne urwania (URWANY TEKST). „Drobne przerwania akapitów” (1–2 akapity, często przed wzorem
    # lub przypisem) to ostrzeżenie — Calculus: reset 17 dobrych paczek z powodu akapitów kończących się przed wzorem.
    truncated_chunks = sorted(
        r["idx"] for r in rows
        if any(m.startswith("URWANY TEKST") for m in r["warn_flags"] + r["crit_flags"])
    )
    if truncated_chunks:
        lines.append(
            f"✂️ Urwany tekst (do ponownego tłumaczenia, --reset-truncated): {len(truncated_chunks)} -> {truncated_chunks}"
        )

    reset_info = None
    to_reset: list[int] = []
    reset_lbl: list[str] = []
    if reset_bad and critical_chunks:
        to_reset.extend(critical_chunks)
        reset_lbl.append("--reset-bad")
    if reset_truncated and truncated_chunks:
        to_reset.extend(truncated_chunks)
        reset_lbl.append("--reset-truncated")
    if reset_warnings and warning_chunks:
        to_reset.extend(warning_chunks)
        reset_lbl.append("--reset-warnings")
    to_reset = sorted(set(to_reset))
    if to_reset:
        reset_info = reset_chunks_in_book_dir(book_dir, to_reset)
        lbl = " + ".join(reset_lbl)
        if reset_info.get("ok"):
            lines.append(f"🔧 {lbl}: {reset_info['message']}")
            lines.append("💡 Skopiuj zawartość tego folderu do pdf_out/ i uruchom ponownie książkę — dogra TYLKO te brakujące paczki.")
        else:
            lines.append(f"⚠️ {lbl}: {reset_info['message']}")

    # v1.7.5: pełne cytaty wykrytych problemów (to samo, co okno podglądu paczki w GUI) — do skopiowania z raportu
    sev_icon = {"critical": "❌", "warning": "⚠️", "info": "ℹ️"}
    detail_rows = [r for r in rows if r.get("snippets") or r.get("info_flags")]
    fin_issues = final_audit.get("issues") or []
    if detail_rows or fin_issues:
        lines.append("")
        lines.append("-" * 88)
        lines.append("📝 SZCZEGÓŁY — CYTATY Z PACZEK (jak w podglądzie paczki)")
        lines.append("-" * 88)
        for r in detail_rows:
            st_lbl = {"critical": "❌ KRYTYCZNA", "warning": "⚠️ OSTRZEŻENIE", "ok": "✅ OK"}.get(r["status"], r["status"])
            ratio_v = r.get("ratio")
            lines.append(
                f"▶ Paczka #{r['idx']} [{st_lbl}] — {r.get('html_file', '')} | "
                f"{r['html_len']} / {r['pdf_len'] or 'n/d'} zn. ({f'{ratio_v:.1f}%' if ratio_v is not None else 'n/d'})"
            )
            for sn in r.get("snippets") or []:
                lines.append(f"   {sev_icon.get(sn.get('severity'), '•')} [{sn.get('category', '')}] {sn.get('message', '')}")
                if sn.get("excerpt"):
                    lines.append(f"      » {sn['excerpt']}")
            for im in r.get("info_flags") or []:
                lines.append(f"   ℹ️ {im}")
        if fin_issues:
            lines.append("▶ Plik końcowy (HTML / PDF)")
            for sn in fin_issues:
                lines.append(f"   {sev_icon.get(sn.get('severity'), '•')} [{sn.get('category', '')}] {sn.get('message', '')}")
                if sn.get("excerpt"):
                    lines.append(f"      » {sn['excerpt']}")

    lines.append("")

    has_final_crit = any(it["severity"] == "critical" for it in final_audit.get("issues") or [])
    book_status = "critical" if (critical_chunks or pending_pdf_chunks or has_final_crit) else ("warning" if (warning_chunks or final_audit.get("issues")) else "ok")

    return {
        "folder_name": folder_name,
        "path": book_dir,
        "target_lang": target_lang,
        "progress_path": progress_path,
        "has_progress": bool(progress_path),
        "total_chunks": total_chunks,
        "chunks_with_pdf": chunks_with_pdf,
        "critical_count": len(critical_chunks),
        "missing_count": len(pending_pdf_chunks),
        "warning_count": len(warning_chunks),
        "ok_count": ok_count,
        "critical_chunks": critical_chunks,
        "missing_chunks": pending_pdf_chunks,
        "truncated_chunks": truncated_chunks,
        "warning_chunks": warning_chunks,
        "status": book_status,
        "score": score,
        "grade": grade,
        "score_breakdown": score_breakdown,
        "sum_html_chars": sum_html_chars,
        "sum_pdf_chars": sum_pdf_chars,
        "overall_ratio": overall_ratio,
        "final_audit": final_audit,
        "glossary_audit": {
            "files": glossary_files,
            "total_entries": len(glossary_entries),
            "human_entries": sum(1 for e in glossary_entries if e.get("human_edit")),
            "ai_entries": sum(1 for e in glossary_entries if e.get("ai_edit")),
            "human_violations_count": total_gloss_human_viol,
            "untranslated_terms_count": total_gloss_untr_viol,
            "violated_chunks": sorted(set(gloss_violated_chunks)),
        },
        "sqlite_audit": sqlite_audit,
        "toc_glossary_audit": toc_gloss_hits,
        "rows": rows,
        "reset_info": reset_info,
        "text_lines": lines,
    }


