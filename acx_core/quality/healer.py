"""Quality Gate orchestrator and automatic chunk healer (re-translation + Vision formula repair)."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from bs4 import BeautifulSoup

from acx_core import runtime
from acx_core.builders.html_builder import t_log
from acx_core.extractors import vision_audit
from acx_core.extractors.docling_reader import (
    _docling_prefetch,
    extract_chunk_scene_break_ratios,
    extract_pages_raw_text,
)
from acx_core.extractors.layout_cleaner import (
    _normalize_dialogue_lists_html,
    clean_and_convert_chunk,
    heal_split_paragraphs_html,
)
from acx_core.extractors.media_extractor import _is_likely_vision_engine
from acx_core.extractors.pdf_splitter import write_clean_pdf_slice
from acx_core.i18n_logs import print_progress_status
from acx_core.llm.prompts import SCIENTIFIC_DRAFT_PROMPT
from acx_core.llm.proofreader import proofread_html_chunk
from acx_core.llm.router import (
    _dedupe_engines,
    _eng_sig,
    _has_valid_api_key,
    _is_google_translate_engine,
    _order_draft_chain_by_cooldown,
)
from acx_core.llm.workers import (
    prepare_epub_chunk_html_no_translate,
    prepare_pdf_chunk_html_no_translate,
    translate_chunk_fallback_llm,
    translate_epub_chunk_llm,
    vision_translate_pdf_pages,
)
from acx_core.logger import emit_progress
from acx_core.quality.quality_gate import (
    _qg_audit_single_chunk,
    _qg_check_toc_missing,
    _qg_severity_score,
    _qg_try_instant_dedupe_file,
    _should_skip_same_local_proofread,
)
from acx_core.quality.response_guard import has_repetition_loop, strip_aquarius_artifacts_html
from acx_core.quality.text_cleaner import deduplicate_adjacent_paragraphs
from acx_core.shared.glossary import load_glossary_dict, load_glossary_entries
from acx_core.shared.html_utils import extract_visible_body_text
from acx_core.shared.latex import repair_latex_control_chars
from acx_core.shared.terminology_runtime import (
    filter_glossary_for_text,
    format_glossary_prompt,
    format_human_corrections_prompt,
)
from acx_core.state import _PROGRESS_LOCK, save_progress

logger = logging.getLogger(__name__)

def run_quality_gate_and_heal(
    html_files: dict[int, str],
    chunk_page_ranges: dict[int, tuple[int, int]],
    input_pdf: str,
    is_epub: bool,
    epub_data: dict | None,
    pdf_reader: PdfReader | None,
    output_dir: str,
    base_name: str,
    target_lang: str,
    target_lang_name: str,
    translation_chain: list[dict],
    proofread_chain: list[dict],
    progress: dict,
    progress_file: str,
    toc_translated: list[list],
    skipped_toc_pages: set[int],
    running_headers: set[str],
    use_glossary: bool,
    glossary_file: str,
    doctranslate_exe: str,
    chunk_pdfs: list[str],
    rebuild_only: bool = False,
    proofread_only: bool = False,
    max_heal_passes: int = 1,
    src_out: dict | None = None,
) -> dict:
    """
    Etap 4.5 — Bramka Jakości przed złożeniem HTML/PDF/EPUB.
    1) Audytuje wszystkie paczki 1:1 (objętość, język akapit po akapicie, duble wieloakapitowe, ciągłość zdań, TOC).
    2) Poziom 1 (natychmiastowy): czyści duble bez AI i weryfikuje, czy pod dublem nie kryło się ucięcie.
    3) Poziom 2 (Auto-Naprawa AI): dla pozostałych paczek krytycznych wykonuje ponowny Draft + Korektę
       z zabezpieczeniem przed pogorszeniem (rollback jeśli naprawa wypadła gorzej).
    """
    lang_upper = target_lang.upper()
    print("\n" + "=" * 68)
    print(f"🛡️  ETAP 4.5 — BRAMKA JAKOŚCI (audyt {len(html_files)} paczek przed złożeniem)")
    print("=" * 68, flush=True)
    emit_progress(83, t_log("log_stage_qg_audit"))

    # Pre-ekstrakcja tekstu źródłowego 1:1 dla każdej paczki
    src_texts: dict[int, str] = {}
    _qg_total = len(html_files)
    _qg_t0 = time.time()
    for _qg_n, idx in enumerate(sorted(html_files.keys()), 1):
        if _qg_total >= 100 and _qg_n % 100 == 0:
            print(f"   🛡️ Bramka: tekst źródłowy {_qg_n}/{_qg_total} paczek ({int(time.time() - _qg_t0)} s)…", flush=True)
        if html_files[idx].lower().endswith("_toc_skipped.html"):
            src_texts[idx] = ""
            continue
        if is_epub and epub_data and 1 <= idx <= len(epub_data["chunks"]):
            src_texts[idx] = re.sub(r"\[\[IMG:[^\]]+\]\]", " ", epub_data["chunks"][idx - 1]).strip()
        elif not is_epub and idx in chunk_page_ranges:
            ps, pe = chunk_page_ranges[idx]
            _src_t = extract_pages_raw_text(
                input_pdf, ps, pe,
                skip_pages=skipped_toc_pages, running_headers=running_headers,
            )
            if not (_src_t and _src_t.strip()):
                # Fallback for scanned PDFs without embedded text layer: read Docling OCR cache beside chunk PDF
                _hp = html_files.get(idx) or ""
                _c_pdf = re.sub(r"_fallback\.html$|_extracted\.html$|\.html$", ".pdf", _hp, flags=re.IGNORECASE)
                for _sfx in (".docling_sci_cache.md", ".docling_cache.md"):
                    _md_p = _c_pdf + _sfx
                    if _c_pdf and os.path.exists(_md_p) and os.path.getsize(_md_p) > 0:
                        try:
                            with open(_md_p, "r", encoding="utf-8", errors="replace") as _fm:
                                _src_t = _fm.read().strip()
                            if _src_t:
                                break
                        except Exception:
                            pass
            src_texts[idx] = _src_t or ""
        else:
            src_texts[idx] = ""

    if src_out is not None:
        src_out.update(src_texts)  # the number check compares the same source texts

    def _audit_all() -> dict[int, dict]:
        soups_map: dict[int, BeautifulSoup] = {}
        for c_i, hp in html_files.items():
            if hp and os.path.exists(hp) and not hp.lower().endswith("_toc_skipped.html"):
                try:
                    with open(hp, "r", encoding="utf-8", errors="replace") as fh:
                        _sp_raw = BeautifulSoup(fh.read(), "html.parser")
                    for _b in _sp_raw.find_all(["head", "style", "script", "noscript", "title", "meta", "link"]):
                        _b.decompose()
                    soups_map[c_i] = BeautifulSoup(_sp_raw.body.decode_contents(), "html.parser") if _sp_raw.body else _sp_raw
                except Exception:
                    logger.debug("Failed to parse chunk HTML for TOC check", exc_info=True)
        missing_toc = _qg_check_toc_missing(soups_map, chunk_page_ranges, toc_translated, skipped_toc_pages, running_headers=running_headers)
        results: dict[int, dict] = {}
        _a_total = len(html_files)
        _a_t0 = time.time()
        for _a_n, c_i in enumerate(sorted(html_files.keys()), 1):
            if _a_total >= 100 and _a_n % 100 == 0:
                print(f"   🛡️ Bramka: audyt {_a_n}/{_a_total} paczek ({int(time.time() - _a_t0)} s)…", flush=True)
            results[c_i] = _qg_audit_single_chunk(
                html_files[c_i],
                src_texts.get(c_i, ""),
                target_lang,
                missing_toc_titles=missing_toc.get(c_i),
                proofread_only=proofread_only,
            )
        return results

    audit = _audit_all()

    # Poziom 1 (natychmiastowa deduplikacja bez AI): obnaża ukryte ucięcia i naprawia czyste duble za darmo
    tier1_fixed = 0
    if runtime.FIX_DEDUPE and not rebuild_only:
        for idx, res in sorted(audit.items()):
            if res["dup_cnt"] >= 2 or res["max_dup_blk"] >= 2:
                rem = _qg_try_instant_dedupe_file(html_files[idx])
                if rem > 0:
                    tier1_fixed += 1
                    print(f"  🧹 [Bramka Poziom 1] Paczka #{idx}: usunięto {rem} zdublowanych akapitów przed ponowną oceną.")
        if tier1_fixed > 0:
            audit = _audit_all()

    crit_chunks = sorted(idx for idx, r in audit.items() if r["crit"])
    warn_chunks = sorted(idx for idx, r in audit.items() if not r["crit"] and r["warn"])

    if not crit_chunks:
        print(f"🛡️  BRAMKA JAKOŚCI: ✅ {len(html_files)}/{len(html_files)} paczek bez błędów krytycznych (ostrzeżenia: {len(warn_chunks)}).")
        if warn_chunks:
            for w_idx in warn_chunks[:10]:
                print(f"    ⚠️ Paczka #{w_idx}: " + " ; ".join(audit[w_idx]["warn"]))
        return {
            "total": len(html_files),
            "initial_critical": [],
            "healed_chunks": [],
            "remaining_critical": [],
            "remaining_warnings": warn_chunks,
            "summary_line": f"🛡️ Bramka Jakości: ✅ {len(html_files)}/{len(html_files)} paczek czystych (0 krytycznych, {len(warn_chunks)} ostrzeżeń).",
        }

    print(f"⚠️  [Bramka Jakości] Wykryto {len(crit_chunks)} paczek z błędami krytycznymi: {crit_chunks}")
    for c_idx in crit_chunks:
        r = audit[c_idx]
        r_str = f"{r['ratio']*100:.0f}%" if r["ratio"] is not None else "n/d"
        print(f"    ❌ Paczka #{c_idx} ({r['html_len']}/{r['src_len']} zn., {r_str}): " + " ; ".join(r["crit"]))

    healed_chunks: list[int] = []
    if rebuild_only or max_heal_passes <= 0:
        reason_skip = "tryb --rebuild (bez AI)" if rebuild_only else "wyłączona auto-naprawa"
        print(f"ℹ️  [Bramka Jakości] Pomijam auto-naprawę AI ({reason_skip}) — kontynuuję składanie.")
        return {
            "total": len(html_files),
            "initial_critical": crit_chunks,
            "healed_chunks": [],
            "remaining_critical": crit_chunks,
            "remaining_warnings": warn_chunks,
            "summary_line": f"🛡️ Bramka Jakości (tylko audyt): ❌ {len(crit_chunks)} krytycznych {crit_chunks}, ⚠️ {len(warn_chunks)} ostrzeżeń.",
        }

    # v1.7.9b: pamięć nieudanych napraw — ta sama paczka z tym samym problemem nie jest naprawiana co uruchomienie
    # (zapis w progress.json — trafia do backupu razem z paczkami)
    _qg_mem = progress.setdefault("qg_repair_failed", {})
    if not isinstance(_qg_mem, dict):
        _qg_mem = progress["qg_repair_failed"] = {}

    def _qg_sig(c_idx: int) -> str:
        try:
            with open(html_files[c_idx], "rb") as _fh:
                h = hashlib.md5(_fh.read()).hexdigest()[:16]
        except Exception:
            h = "?"
        return h + "|" + " ; ".join(sorted(audit[c_idx]["crit"]))

    _qg_skip = [c for c in crit_chunks if _qg_mem.get(str(c)) == _qg_sig(c)]
    if _qg_skip:
        print(f"ℹ️  [Bramka Jakości] Pomijam auto-naprawę paczek {_qg_skip} — poprzednia naprawa nie pomogła (ten sam problem). Do ręcznej poprawki w Analizatorze.")

    # Poziom 2: Automatyczna runda naprawcza AI (tylko dla wykrytych paczek krytycznych)
    for pass_no in range(1, max_heal_passes + 1):
        targets = sorted(idx for idx, r in audit.items() if r["crit"] and idx not in _qg_skip)
        if not targets:
            break
        print(f"\n🔧 [Bramka Jakości — Auto-Naprawa {pass_no}/{max_heal_passes}] Ponowne przetwarzanie {len(targets)} paczek: {targets}", flush=True)

        for pos_t, idx in enumerate(targets, start=1):
            emit_progress(83, t_log("log_stage_qg_heal", idx=idx, pos=pos_t, total=len(targets)))
            old_path = html_files[idx]
            old_audit = audit[idx]
            old_score = (len(old_audit["crit"]), len(old_audit["warn"]))
            prev_content = ""
            if old_path and os.path.exists(old_path):
                try:
                    with open(old_path, "r", encoding="utf-8", errors="replace") as fp:
                        prev_content = fp.read()
                except Exception:
                    prev_content = ""

            chunk_prefix = f"{'PR_' if proofread_only else ''}{base_name}_{lang_upper}_chunk_{idx}"
            heal_html = os.path.join(output_dir, f"{chunk_prefix}_healed.html")
            if os.path.exists(heal_html):
                try:
                    os.remove(heal_html)
                except OSError:
                    pass

            src_txt = src_texts.get(idx, "")
            p_start, p_end = chunk_page_ranges.get(idx, (0, 0))
            expected_headings = [it[1] for it in toc_translated if p_start <= it[2] <= p_end] if toc_translated else []

            prompt_parts = []
            if runtime.SCIENTIFIC_MODE:
                prompt_parts.append(SCIENTIFIC_DRAFT_PROMPT)
            g_prompt = ""
            if use_glossary:
                live_g = load_glossary_dict(glossary_file)
                matched_g = filter_glossary_for_text(live_g, src_txt)
                g_prompt = format_glossary_prompt(matched_g)
                if g_prompt:
                    prompt_parts.append(g_prompt)
            if expected_headings:
                prompt_parts.append("Use these exact chapter/section headings where they appear: " + " | ".join(expected_headings) + ".")
            extra_prompt = " ".join(prompt_parts).strip()

            print(f"\n  🔧 [Naprawa #{idx} ({pos_t}/{len(targets)})] Powód: " + " ; ".join(old_audit["crit"]), flush=True)
            regen_ok = False
            # v1.7.9b: naprawa NIE używa Google Translate (dałby ten sam szkic) — od razu silnik LLM (Plan B).
            # Google zostaje tylko wtedy, gdy nie skonfigurowano żadnego modelu.
            heal_chain = _order_draft_chain_by_cooldown([
                e for e in translation_chain
                if not _is_google_translate_engine(e) and _has_valid_api_key(e["api_url"], e["api_key"], e.get("model_id", ""))
            ] or list(translation_chain))
            heal_draft_sig: tuple[str, str] | None = None

            if is_epub and epub_data and 1 <= idx <= len(epub_data["chunks"]):
                epub_md = epub_data["chunks"][idx - 1]
                if proofread_only:
                    regen_ok = prepare_epub_chunk_html_no_translate(epub_md, heal_html, base_name)
                else:
                    for eng in heal_chain:
                        is_gt = _is_google_translate_engine(eng)
                        if not is_gt and not _has_valid_api_key(eng["api_url"], eng["api_key"], eng.get("model_id", "")):
                            continue
                        if translate_epub_chunk_llm(
                            epub_md, target_lang, target_lang_name,
                            eng["api_url"], eng["api_key"], eng["model_id"],
                            heal_html, base_name, extra_prompt=extra_prompt,
                            use_google_free=is_gt,
                        ):
                            is_lp, _ = has_repetition_loop(heal_html, source_text=epub_md, is_google_translate=is_gt)
                            if not is_lp:
                                regen_ok = True
                                if not is_gt:
                                    heal_draft_sig = _eng_sig(eng["api_url"], eng["model_id"])
                                break
                            try:
                                os.remove(heal_html)
                            except OSError:
                                pass
            elif not is_epub and p_start > 0:
                chunk_pdf = os.path.join(output_dir, f"{chunk_prefix}.pdf")
                if not os.path.exists(chunk_pdf) and pdf_reader is not None:
                    try:
                        pages_to_add = [j for j in range(p_start - 1, min(p_end, len(pdf_reader.pages))) if (j + 1) not in skipped_toc_pages]
                        write_clean_pdf_slice(pdf_reader, pages_to_add, chunk_pdf)
                        if chunk_pdf not in chunk_pdfs:
                            chunk_pdfs.append(chunk_pdf)
                    except Exception:
                        logger.debug("Failed to write chunk PDF slice", exc_info=True)

                # v1.7.9zq: zgubione wzory → najpierw strony obrazem przez model Vision (wzory w LaTeX)
                if (not proofread_only and vision_audit._FORMULA_VISION_CHAIN
                        and any("ZGUBIONE WZORY" in c or "UCIĘTY TEKST" in c for c in old_audit["crit"])):
                    print(f"  👁️ [Naprawa #{idx}] Czytam strony {p_start}–{p_end} obrazem (Vision, wzory w LaTeX)...", flush=True)
                    _v_md = vision_translate_pdf_pages(input_pdf, p_start, p_end, target_lang_name, skip_pages=skipped_toc_pages)
                    if _v_md:
                        try:
                            with open(heal_html, "w", encoding="utf-8") as f_vh:
                                f_vh.write("<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body>\n"
                                           + _normalize_dialogue_lists_html(runtime._markdown_to_html(_v_md)) + "\n</body></html>")
                            regen_ok = True
                        except Exception:
                            regen_ok = False
                if regen_ok:
                    pass
                elif proofread_only:
                    regen_ok = prepare_pdf_chunk_html_no_translate(
                        input_pdf, p_start, p_end, chunk_pdf, doctranslate_exe, heal_html,
                        skip_pages=skipped_toc_pages, running_headers=running_headers,
                    )
                else:
                    for eng in heal_chain:
                        is_gt = _is_google_translate_engine(eng)
                        if not is_gt and not _has_valid_api_key(eng["api_url"], eng["api_key"], eng.get("model_id", "")):
                            continue
                        if translate_chunk_fallback_llm(
                            input_pdf, p_start, p_end, target_lang, target_lang_name,
                            eng["api_url"], eng["api_key"], eng["model_id"],
                            heal_html, extra_prompt=extra_prompt,
                            use_google_free=is_gt, chunk_pdf_path=chunk_pdf,
                            doctranslate_exe=doctranslate_exe,
                            skip_pages=skipped_toc_pages, running_headers=running_headers,
                        ):
                            is_lp, _ = has_repetition_loop(heal_html, source_text=src_txt, is_google_translate=is_gt)
                            if not is_lp:
                                regen_ok = True
                                if not is_gt:
                                    heal_draft_sig = _eng_sig(eng["api_url"], eng["model_id"])
                                break
                            try:
                                os.remove(heal_html)
                            except OSError:
                                pass

            if not regen_ok or not os.path.exists(heal_html):
                print(f"  ⚠️ [Naprawa #{idx}] Nie udało się wygenerować nowej wersji — zachowuję poprzednią paczkę.")
                continue

            # Korekta AI nowej wersji (z pominięciem samokorekty tym samym modelem lokalnym)
            if proofread_chain and not (not proofread_only and _should_skip_same_local_proofread(heal_draft_sig, proofread_chain)):
                h_prompt = ""
                if use_glossary:
                    try:
                        live_ent = load_glossary_entries(glossary_file)
                        with open(heal_html, "r", encoding="utf-8", errors="replace") as fh_r:
                            draft_txt = fh_r.read()
                        h_prompt = format_human_corrections_prompt(live_ent, (src_txt or "") + "\n" + draft_txt)
                    except Exception:
                        logger.debug("Failed to build human corrections prompt", exc_info=True)
                proofread_html_chunk(
                    heal_html,
                    target_lang_name,
                    proofread_chain,
                    glossary_prompt=g_prompt,
                    source_text="" if proofread_only else src_txt,
                    expected_headings=expected_headings,
                    human_corrections_prompt=h_prompt,
                )
            elif proofread_chain and not proofread_only and _should_skip_same_local_proofread(heal_draft_sig, proofread_chain):
                print("  ⏭️ Pomijam Korektę AI — szkic naprawczy wykonał już ten sam model lokalny (oszczędność czasu GPU).")

            if runtime.FIX_DEDUPE:
                _qg_try_instant_dedupe_file(heal_html)

            # Ocena porównawcza (ważona punktacja krytyczności + odzyskanie objętości np. po Vision)
            heal_missing_toc = None
            if toc_translated and idx in chunk_page_ranges and os.path.exists(heal_html):
                try:
                    _h_soups: dict[int, BeautifulSoup] = {}
                    for _n_i in (idx - 1, idx, idx + 1):
                        _n_hp = heal_html if _n_i == idx else html_files.get(_n_i, "")
                        if _n_hp and os.path.exists(_n_hp) and not _n_hp.lower().endswith("_toc_skipped.html"):
                            with open(_n_hp, "r", encoding="utf-8", errors="replace") as _fh_t:
                                _sp_t = BeautifulSoup(_fh_t.read(), "html.parser")
                            for _bt in _sp_t.find_all(["head", "style", "script", "noscript", "title", "meta", "link"]):
                                _bt.decompose()
                            _h_soups[_n_i] = BeautifulSoup(_sp_t.body.decode_contents(), "html.parser") if _sp_t.body else _sp_t
                    if idx in _h_soups:
                        _h_ranges = {k: chunk_page_ranges[k] for k in _h_soups if k in chunk_page_ranges}
                        heal_missing_toc = _qg_check_toc_missing(
                            _h_soups, _h_ranges, toc_translated, skipped_toc_pages, running_headers=running_headers
                        ).get(idx)
                except Exception:
                    heal_missing_toc = None
            new_check = _qg_audit_single_chunk(
                heal_html, src_txt, target_lang,
                missing_toc_titles=heal_missing_toc,
                proofread_only=proofread_only,
            )
            old_ratio_pen = round(abs(1.0 - old_audit["ratio"]), 3) if old_audit["ratio"] is not None else 0.5
            new_ratio_pen = round(abs(1.0 - new_check["ratio"]), 3) if new_check["ratio"] is not None else 0.5
            old_cmp_score = (len(old_audit["crit"]), len(old_audit["warn"]), old_ratio_pen)
            new_cmp_score = (len(new_check["crit"]), len(new_check["warn"]), new_ratio_pen)
            new_score = (len(new_check["crit"]), len(new_check["warn"]))

            old_sev = _qg_severity_score(old_audit)
            new_sev = _qg_severity_score(new_check)
            old_r = old_audit.get("ratio")
            new_r = new_check.get("ratio")
            old_pct_s = f"{old_r * 100:.0f}%" if old_r is not None else "n/d"
            new_pct_s = f"{new_r * 100:.0f}%" if new_r is not None else "n/d"

            _old_was_trunc = (
                any("UCIĘTY TEKST" in c or "PUSTA/UCIĘTA" in c for c in old_audit["crit"])
                and (old_r is None or old_r < 0.60)
            )
            _new_clean_vol = (
                not any("ZAPĘTLENIE" in c or "WYCIEK SUROWEGO JSON" in c for c in new_check["crit"])
                and (new_r is None or new_r <= 1.80)
            )
            _vol_recovered = (
                _old_was_trunc
                and _new_clean_vol
                and new_r is not None
                and new_r >= 0.75
                and (new_r - (old_r or 0.0)) >= 0.25
                and new_sev < old_sev
            )

            accept_heal = (
                len(new_check["crit"]) < len(old_audit["crit"])
                or _vol_recovered
                or (len(new_check["crit"]) == len(old_audit["crit"]) and new_sev < old_sev)
                or (
                    len(new_check["crit"]) == len(old_audit["crit"])
                    and new_sev == old_sev
                    and len(new_check["warn"]) < len(old_audit["warn"])
                )
                or (not old_audit["crit"] and new_cmp_score < old_cmp_score)
            )

            if accept_heal:
                try:
                    with open(heal_html, "r", encoding="utf-8", errors="replace") as f_new:
                        healed_content = f_new.read()
                    with open(old_path, "w", encoding="utf-8") as f_dst:
                        f_dst.write(healed_content)
                    os.remove(heal_html)
                except Exception:
                    html_files[idx] = heal_html

                with _PROGRESS_LOCK:
                    progress.setdefault("completed", {})[str(idx)] = html_files[idx]
                    if proofread_chain:
                        progress.setdefault("proofread", {})[str(idx)] = True
                    if idx in progress.get("failed", []):
                        progress["failed"].remove(idx)
                save_progress(progress_file, progress)
                healed_chunks.append(idx)
                print(
                    f"  ✅ [Naprawa #{idx}] ZAAKCEPTOWANA "
                    f"(krytyczne: {old_score[0]} → {new_score[0]}, ostrzeżenia: {old_score[1]} → {new_score[1]}, "
                    f"objętość: {old_pct_s} → {new_pct_s}, waga błędów: {old_sev} → {new_sev})."
                )
            else:
                print(
                    f"  ↩️ [Naprawa #{idx}] Odrzucona "
                    f"(krytyczne: {old_score[0]} → {new_score[0]}, objętość: {old_pct_s} → {new_pct_s}, "
                    f"waga błędów: {old_sev} → {new_sev}) — przywracam poprzednią paczkę."
                )
                try:
                    os.remove(heal_html)
                except OSError:
                    pass
                if prev_content and old_path:
                    try:
                        with open(old_path, "w", encoding="utf-8") as f_rest:
                            f_rest.write(prev_content)
                    except Exception as err:
                        logger.warning("Nie udało się przywrócić poprzedniej wersji paczki: %s", err)
                try:
                    with _PROGRESS_LOCK:
                        _qg_mem[str(idx)] = _qg_sig(idx)
                    save_progress(progress_file, progress)
                except Exception as err:
                    logger.warning("Nie udało się zapisać pliku postępu (progress.json): %s", err)

        # Ponowny pełny audyt (razem z TOC) po rundzie naprawczej
        audit = _audit_all()

    final_crit = sorted(idx for idx, r in audit.items() if r["crit"])
    final_warn = sorted(idx for idx, r in audit.items() if not r["crit"] and r["warn"])

    print("-" * 68)
    if not final_crit:
        summary_line = (
            f"🛡️ Bramka Jakości: ✅ {len(html_files)}/{len(html_files)} paczek czystych "
            f"(auto-naprawiono: {len(set(healed_chunks))}, ostrzeżeń: {len(final_warn)})."
        )
        print(summary_line)
    else:
        summary_line = (
            f"🛡️ Bramka Jakości: ⚠️ Po auto-naprawie ({len(set(healed_chunks))} poprawionych) "
            f"pozostało {len(final_crit)} paczek z uwagami krytycznymi: {final_crit}."
        )
        print(summary_line)
        for c_idx in final_crit:
            print(f"    ❌ Paczka #{c_idx}: " + " ; ".join(audit[c_idx]["crit"]))
    print("=" * 68, flush=True)

    return {
        "total": len(html_files),
        "initial_critical": crit_chunks,
        "healed_chunks": sorted(set(healed_chunks)),
        "remaining_critical": final_crit,
        "remaining_warnings": final_warn,
        "summary_line": summary_line,
    }


# load_progress, _PROGRESS_LOCK, save_progress, find_chunk_html imported from acx_core.state above.
    return None


