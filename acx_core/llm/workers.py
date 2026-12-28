"""Chunk translation workers (PDF fallback LLM, Vision fallback, EPUB LLM, no-translate reflow)."""
from __future__ import annotations

import html as html_lib
import logging
import os
import re
import time
import markdown
from bs4 import BeautifulSoup
from pypdf import PdfReader

from acx_core import runtime
from acx_core.extractors import vision_audit
from acx_core.extractors.docling_reader import (
    _realign_split_paragraphs,
    extract_pages_raw_text,
    extract_pdf_markdown_docling,
    is_index_text,
)
from acx_core.extractors.layout_cleaner import (
    _normalize_dialogue_lists_html,
    clean_and_convert_chunk,
    heal_split_paragraphs_html,
    heal_split_paragraphs_md,
)
from acx_core.extractors.vision_audit import _LOST_FORMULA_RE, _VISION_MD_CACHE
from acx_core.llm.client import _StreamLoopAborted, safe_chat_completion
from acx_core.llm.google_client import (
    _gt_split_half,
    translate_text_google_free as _core_translate_text_google_free,
)
from acx_core.llm.prompts import SCIENTIFIC_DRAFT_PROMPT
from acx_core.llm.router import (
    _is_google_translate_engine,
    _supervisor_record_success,
    _supervisor_record_timeout,
)
from acx_core.quality.response_guard import (
    _passes_language_guard,
    _salvage_json_output,
    _unwrap_llm_json_response,
    strip_aquarius_artifacts_html,
)
from acx_core.quality.text_cleaner import (
    _text_ends_sentence,
    _text_starts_lowercase,
    strip_repeating_copyright_footers_md,
)
from acx_core.shared.lang_detect import get_length_thresholds
from acx_core.shared.latex import repair_latex_control_chars
from acx_core.shared.terminology_runtime import (
    filter_glossary_for_text,
    format_glossary_prompt,
    format_human_corrections_prompt,
)

logger = logging.getLogger(__name__)

def translate_text_google_free(text: str, target_lang: str, timeout: int = 20) -> str:
    return _core_translate_text_google_free(text, target_lang, scientific_mode=runtime.SCIENTIFIC_MODE)

_DOCLING_MD_CACHE: dict[str, str] = {}


def translate_chunk_fallback_llm(
    pdf_path: str,
    start_page_1based: int,
    end_page_1based: int,
    target_lang: str,
    target_lang_name: str,
    api_url: str,
    api_key: str,
    model_id: str,
    out_html_path: str,
    extra_prompt: str = "",
    last_error_out: list[str] | None = None,
    use_google_free: bool = False,
    chunk_pdf_path: str = "",
    doctranslate_exe: str = "",
    skip_pages: set[int] | None = None,
    running_headers: set[str] | None = None,
) -> bool:
    raw_text = ""
    _vision_md = ""
    _direct_vision_latex = bool(
        runtime.STAGE_VISION_DIRECT_LATEX
        and pdf_path
        and vision_audit._FORMULA_VISION_CHAIN
    )
    if _direct_vision_latex:
        _v_key = (os.path.abspath(pdf_path), start_page_1based, end_page_1based, target_lang_name)
        if _v_key in _VISION_MD_CACHE and _VISION_MD_CACHE[_v_key]:
            _vision_md = _VISION_MD_CACHE[_v_key]
            print("  ⚡ Vision (plan Reżysera): używam odczytu obrazem z pamięci podręcznej.", flush=True)
        else:
            _v_names = " → ".join(e["model_id"] for e in vision_audit._FORMULA_VISION_CHAIN[:2])
            print(
                f"  👁️ Audyt Vision [≥50% wzorów]: wygaszono wolne wzory Doclinga — "
                f"przepisuję strony bezpośrednio przez Vision [{_v_names}] (wzory w LaTeX)...",
                flush=True,
            )
            _vision_md = vision_audit.vision_translate_pdf_pages(
                pdf_path, start_page_1based, end_page_1based, target_lang_name, skip_pages=skip_pages
            )
            if _vision_md:
                _pp_chk = extract_pages_raw_text(
                    pdf_path, start_page_1based, end_page_1based,
                    skip_pages=skip_pages, running_headers=running_headers,
                ) or ""
                _pp_chk_len = len(re.sub(r"\s+", " ", _pp_chk).strip())
                if _pp_chk_len >= 400:
                    _v_len = len(re.sub(r"\s+", " ", re.sub(r"[#*_>`]", " ", _vision_md)).strip())
                    _v_thr = get_length_thresholds(_pp_chk, target_lang, _pp_chk_len)["sse_mult"]
                    if _v_len > 0.9 * _v_thr * _pp_chk_len:
                        print(
                            f"  ✗ Vision: {_v_len} zn. przy {_pp_chk_len} zn. tekstu PDF — "
                            "odczyt obrazem odrzucony (pętla modelu), przełączam na Docling/pypdf.",
                            flush=True,
                        )
                        _vision_md = ""
            _VISION_MD_CACHE[_v_key] = _vision_md
            if len(_VISION_MD_CACHE) > 16:
                _VISION_MD_CACHE.pop(next(iter(_VISION_MD_CACHE)))
            if _vision_md:
                print(
                    f"  ✓ Vision: przepisano i przetłumaczono {end_page_1based - start_page_1based + 1} str. ze wzorami (bez oczekiwania na Doclinga).",
                    flush=True,
                )
        if _vision_md:
            raw_text = _vision_md

    # v1.7.9: Markdown z Doclinga jest zapamiętywany — gdy Google Translate odmówi (HTTP 429), następny silnik
    # (np. lokalna Gemma przez Plan B) korzysta z tej samej analizy układu zamiast liczyć ją od nowa.
    _dl_key = os.path.abspath(chunk_pdf_path) if chunk_pdf_path else ""
    if not _vision_md:
        if _dl_key and _dl_key in _DOCLING_MD_CACHE:
            raw_text = _DOCLING_MD_CACHE[_dl_key]
        elif use_google_free and chunk_pdf_path:
            print("  📄 Docling: analiza układu i nagłówków przed Google Translate...")
            raw_text = extract_pdf_markdown_docling(chunk_pdf_path, doctranslate_exe, running_headers=running_headers)
            if raw_text:
                if len(_DOCLING_MD_CACHE) > 8:
                    _DOCLING_MD_CACHE.clear()
                _DOCLING_MD_CACHE[_dl_key] = raw_text
    # v1.7.9zl: Docling bez rozpoznawania wzorów zastępuje je „<!-- formula-not-decoded -->” — w książkach pełnych
    # wzorów (Calculus #53: odpowiedzi do ćwiczeń) szkic miał 23% tekstu. Gdy Docling zgubił dużo treści,
    # bierzemy tekst warstwy PDF (pypdf), w którym wzory zostają jako zwykły zapis (np. „dS/dx = 2x − 4V/x²”).
    # v1.7.9zo: także gdy szkic robi model (Plan B po blokadzie Google) z Markdownu Doclinga z cache
    # oraz gdy Docling przekroczył limit czasu w trybie naukowym (raw_text == "") -> uruchamiamy Vision!
    _docling_timed_out_sci = bool(
        not _vision_md
        and not raw_text
        and pdf_path
        and use_google_free
        and runtime.SCIENTIFIC_MODE
        and vision_audit._FORMULA_VISION_CHAIN
    )
    if (not _vision_md) and ((raw_text and pdf_path and (use_google_free or "formula-not-decoded" in raw_text)) or _docling_timed_out_sci):
        try:
            _n_formula = len(re.findall(r"<!--\s*formula-not-decoded\s*-->", raw_text, flags=re.IGNORECASE)) if raw_text else 0
            _dl_plain = re.sub(r"<!--.*?-->", " ", raw_text, flags=re.DOTALL) if raw_text else ""
            _dl_len = len(re.sub(r"\s+", " ", re.sub(r"[#*_|>`]", " ", _dl_plain)).strip()) if raw_text else 0
            _pp_text = extract_pages_raw_text(
                pdf_path, start_page_1based, end_page_1based,
                skip_pages=skip_pages, running_headers=running_headers,
            ) or ""
            _pp_len = len(re.sub(r"\s+", " ", _pp_text).strip())
            # v1.7.9zn: już 2 nieodczytane wzory to zgubiona treść (Calculus #37/#38/#51: zdanie urwane przed wzorem)
            _need_vision = (
                (_pp_len >= 400 and _docling_timed_out_sci)
                or (_pp_len >= 800 and (_dl_len < 0.55 * _pp_len or _n_formula >= 2))
            )
            if _need_vision:
                _v_key = (os.path.abspath(pdf_path), start_page_1based, end_page_1based, target_lang_name)
                if _v_key in _VISION_MD_CACHE:
                    # v1.8.1: ten sam odczyt obrazem już był (zmiana silnika tekstowego nie zmienia wyniku Vision)
                    _vision_md = _VISION_MD_CACHE[_v_key]
                    if _vision_md:
                        print("  ⚡ Vision: używam odczytu obrazem z poprzedniej próby (bez ponownego wywołania).", flush=True)
                elif vision_audit._FORMULA_VISION_CHAIN:
                    _v_names = " → ".join(e["model_id"] for e in vision_audit._FORMULA_VISION_CHAIN[:2])
                    if _docling_timed_out_sci:
                        print(f"  👁️ Docling przekroczył limit czasu (tryb naukowy) — "
                              f"czytam strony obrazem przez model Vision [{_v_names}] (wzory w LaTeX)...", flush=True)
                    else:
                        print(f"  👁️ Docling zgubił wzory ({_dl_len / _pp_len:.0%} tekstu PDF, nieodczytanych: {_n_formula}) — "
                              f"czytam strony obrazem przez model Vision [{_v_names}] (wzory w LaTeX)...", flush=True)
                    _vision_md = vision_translate_pdf_pages(
                        pdf_path, start_page_1based, end_page_1based, target_lang_name, skip_pages=skip_pages)
                    # v1.8.1: ta sama miara co kontrola „zapętlonego szkicu” — Vision nie może dać szkicu, który i tak
                    # zostanie odrzucony (K7: 4 silniki × ten sam odczyt 23,7 tys. zn. przy 5,6 tys. zn. źródła)
                    if _vision_md:
                        _v_len = len(re.sub(r"\s+", " ", re.sub(r"[#*_>`]", " ", _vision_md)).strip())
                        _v_thr = get_length_thresholds(_pp_text, target_lang, _pp_len)["sse_mult"]
                        if _v_len > 0.9 * _v_thr * _pp_len:
                            print(f"  ✗ Vision: {_v_len} zn. przy {_pp_len} zn. tekstu PDF (×{_v_len / max(1, _pp_len):.1f}) — "
                                  f"odczyt obrazem odrzucony (pętla modelu), tłumaczę tekst PDF.", flush=True)
                            try:
                                _diag = os.path.splitext(chunk_pdf_path or pdf_path)[0] + "_vision_odrzucony.txt"
                                with open(_diag, "w", encoding="utf-8") as _fd:
                                    _fd.write(_vision_md)
                                print(f"     (odrzucony odczyt zapisany do diagnostyki: {os.path.basename(_diag)})", flush=True)
                            except Exception:
                                logger.debug("Failed to write rejected vision output diagnostics", exc_info=True)
                            _vision_md = ""
                    _VISION_MD_CACHE[_v_key] = _vision_md
                    if len(_VISION_MD_CACHE) > 16:
                        _VISION_MD_CACHE.pop(next(iter(_VISION_MD_CACHE)))
                    if _vision_md:
                        print(f"  ✓ Vision: przepisano i przetłumaczono {end_page_1based - start_page_1based + 1} str. ze wzorami.", flush=True)
                if not _vision_md and raw_text:
                    print(f"  🧮 Docling zgubił część treści ({_dl_len / _pp_len:.0%} tekstu PDF, nieodczytanych wzorów: "
                          f"{_n_formula}) — tłumaczę tekst warstwy PDF (pypdf), wzory zostają w zapisie liniowym.", flush=True)
                    raw_text = _pp_text
                    if _dl_key:
                        _DOCLING_MD_CACHE[_dl_key] = raw_text
        except Exception:
            logger.debug("Failed to compare Docling output with PDF text layer", exc_info=True)
    if not raw_text:
        raw_text = extract_pages_raw_text(
            pdf_path, start_page_1based, end_page_1based,
            skip_pages=skip_pages, running_headers=running_headers,
        )
        if raw_text and not _vision_md and not is_index_text(raw_text):
            raw_text = reflow_pdf_source_text(raw_text)
    if not raw_text:
        if last_error_out is not None:
            last_error_out.append("empty raw text")
        return False

    is_index = is_index_text(raw_text)
    translated_text = ""
    if not is_index:
        # v1.7.5 (P1/P2): całe zdania przed tłumaczeniem — stopki Copyright out, akapity rozcięte granicą strony sklejone
        raw_text, _n_ft = strip_repeating_copyright_footers_md(raw_text, running_headers)
        raw_text, n_heal = heal_split_paragraphs_md(raw_text)
        if n_heal or _n_ft:
            print(f"  🩹 Ciągłość źródła: sklejono {n_heal} akapit(ów) rozciętych granicą strony, usunięto {_n_ft} stopek.")

    if _vision_md:
        translated_text = _vision_md  # v1.7.9zq: gotowe tłumaczenie z obrazu strony (wzory w LaTeX)
    elif use_google_free:
        print("  🌐 Tłumaczenie paczki PDF przez Google Translate...")
        try:
            # Ochrona znaczników obrazów Doclinga przed translatorem
            protected_md = re.sub(r"<!--\s*image\s*-->", "[[IMG:DOCLING_SLOT]]", raw_text, flags=re.IGNORECASE)
            # v1.8.1: znacznik zgubionego wzoru też chroniony (Google tłumaczył go na „formuła-nie-dekodowana”)
            protected_md = re.sub(r"<!--\s*formula-not-decoded\s*-->", "[[FX:LOST]]", protected_md, flags=re.IGNORECASE)
            translated_text = translate_text_google_free(protected_md, target_lang)
            translated_text = translated_text.replace("[[IMG:DOCLING_SLOT]]", "\n\n<!-- image -->\n\n")
            translated_text = re.sub(r"\[\[\s*FX\s*:\s*LOST\s*\]\]", " <!-- formula-not-decoded --> ", translated_text)
        except Exception as e:
            # v1.7.9b: bez długiego adresu zapytania (z całym tekstem) w logu
            err_short = re.sub(r"\s*\|?\s*https?://\S+", "", str(e)).strip()[:200] or "błąd połączenia"
            print(f"  ✗ Błąd Google Translate: {err_short}")
            if last_error_out is not None:
                last_error_out.append(err_short)
            return False
    else:
        extra_suffix = f" {extra_prompt}" if extra_prompt else ""
        is_local_fb = api_url.lower().startswith("http://")
        sci_suffix = f" {SCIENTIFIC_DRAFT_PROMPT}" if runtime.SCIENTIFIC_MODE else ""

        def _run_plan_b_segment(seg_text: str, seg_label: str = "") -> tuple[str, str]:
            if is_index:
                if not seg_label:
                    print("  ℹ️ Plan B wykrył Indeks — tłumaczenie pojęć jako osobne akapity do wyszukiwania w czytniku...")
                sys_m = (
                    f"You are a professional book translator into {target_lang_name}. "
                    "You are translating a book Index (list of terms with page numbers). "
                    "Translate every term naturally into the target language, keep the original page numbers next to each term, "
                    f"and put EVERY SINGLE index entry on its own separate line. Do not merge entries. Return only the translated list.{extra_suffix}"
                )
                usr_m = f"Translate this book index into {target_lang_name} (one entry per line):\n\n{seg_text}"
            else:
                if not seg_label:
                    print("  ℹ️ Plan B — tłumaczenie trudnego układu (kolumny/ćwiczenia) bezpośrednio przez LLM...")
                else:
                    print(f"  ℹ️ Plan B ({seg_label}) — tłumaczenie połówki przez LLM ({len(seg_text)} zn.)...")
                sys_m = (
                    f"You are a professional book translator into {target_lang_name}. "
                    "Translate the following text accurately, preserving headings, lists, and exercises in clean Markdown. "
                    f"Return ONLY the translated text, with no extra commentary.{sci_suffix}{extra_suffix}"
                )
                usr_m = f"Translate the following book pages into {target_lang_name}:\n\n{seg_text}"

            pld = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": sys_m},
                    {"role": "user", "content": usr_m},
                ],
                "temperature": 0.3,
            }
            seg_len = len(re.sub(r"\s+", " ", seg_text).strip())
            seg_thr = get_length_thresholds(seg_text, target_lang, seg_len)
            t_req0 = time.monotonic()
            try:
                out_t = safe_chat_completion(
                    api_url,
                    api_key,
                    pld,
                    idle_timeout=300 if is_local_fb else max(60, runtime.CLOUD_STREAM_IDLE_TIMEOUT),
                    total_timeout=900 if is_local_fb else max(180, runtime.CLOUD_STREAM_IDLE_TIMEOUT * 3),
                    max_retries=2,
                    retry_delays=[8, 18],
                    apply_controls=True,
                    apply_temperature=False,
                    source_chars=seg_len,
                    max_char_mult=seg_thr["sse_mult"],
                ).strip()
            except _StreamLoopAborted as e_loop:
                if last_error_out is not None:
                    last_error_out.append(str(e_loop))
                return "", "loop"
            except Exception as e:
                err_s = str(e)
                if not is_local_fb and ("timed out" in err_s.lower() or isinstance(e, TimeoutError)):
                    _supervisor_record_timeout(api_url, model_id, reason="timeout Plan B")
                print(f"  ✗ Plan B — błąd API LLM: {err_s}")
                if last_error_out is not None:
                    last_error_out.append(err_s)
                return "", "error"

            if out_t and '"output"' in out_t:
                out_t = _unwrap_llm_json_response(out_t)
                if '"output":' in out_t:
                    print('  ⚠️ Plan B: odrzucono uszkodzony szkic z wyciekiem surowego JSON ("output":).', flush=True)
                    if last_error_out is not None:
                        last_error_out.append("raw JSON leak")
                    return "", "json"

            out_plain_len = len(re.sub(r"\s+", " ", out_t).strip())
            if seg_len >= 400 and out_plain_len < int(seg_len * seg_thr["plan_b_min"]):
                pct_short = (out_plain_len / max(1, seg_len)) * 100.0
                print(
                    f"  ⚠️ Plan B zwrócił pusty/ucięty wynik ({out_plain_len} / {seg_len} zn., {pct_short:.0f}%)",
                    flush=True,
                )
                if last_error_out is not None:
                    last_error_out.append(f"plan B empty/short ({pct_short:.0f}%)")
                return "", "short"

            _supervisor_record_success(api_url, model_id, time.monotonic() - t_req0)
            return out_t, ""

        translated_text, pb_err = _run_plan_b_segment(raw_text)
        # v1.7.10: przy zapętleniu, wycieku JSON lub pustym/uciętym wyniku w Planie B — podziel paczkę na 2 połówki
        if pb_err in ("loop", "short", "json") and not is_index and len(raw_text) >= 800:
            print(f"  ✂️ Plan B ({pb_err}): dzielę paczkę ({len(raw_text)} zn.) na 2 połówki i tłumaczę osobno...", flush=True)
            part_a, part_b = _gt_split_half(raw_text)
            ta, err_a = _run_plan_b_segment(part_a.strip(), seg_label="połówka 1/2")
            tb, err_b = ("", "skip") if err_a else _run_plan_b_segment(part_b.strip(), seg_label="połówka 2/2")
            if ta and tb and not err_a and not err_b:
                translated_text = ta.strip() + "\n\n" + tb.strip()
                pb_err = ""
            else:
                translated_text = ""
        if pb_err or not translated_text:
            return False

    if translated_text and '"output"' in translated_text:
        translated_text = _unwrap_llm_json_response(translated_text)
        if '"output":' in translated_text:
            print('  ⚠️ Plan B: wyciek surowego JSON ("output":) — odrzucam.', flush=True)
            if last_error_out is not None:
                last_error_out.append("raw JSON leak")
            return False
    if not translated_text:
        if last_error_out is not None:
            last_error_out.append("empty response")
        return False

    if is_index:
        note_html = (
            '<div class="index-note">'
            "ℹ️ <strong>Indeks — numery stron tylko w oryginale.</strong> "
            "Każde pojęcie zostało umieszczone w osobnym akapicie, aby ułatwić kliknięcie i wyszukanie słowa kluczowego w czytniku."
            "</div>\n"
        )
        entry_paragraphs = []
        for line in translated_text.splitlines():
            clean_ln = line.strip().lstrip("-•* ")
            if not clean_ln:
                continue
            entry_paragraphs.append(f'<p class="index-entry">{html_lib.escape(clean_ln)}</p>')
        body_html = note_html + "\n".join(entry_paragraphs)
    else:
        body_html = _normalize_dialogue_lists_html(runtime._markdown_to_html(translated_text))

    full_chunk_html = f"<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body>\n{body_html}\n</body></html>"
    try:
        with open(out_html_path, "w", encoding="utf-8") as f:
            f.write(full_chunk_html)
        return True
    except Exception as e:
        print(f"  ✗ Plan B — błąd zapisu pliku HTML: {e}")
        if last_error_out is not None:
            last_error_out.append(str(e))
        return False


# Vision audit & Vision formula transcription imported from acx_core.extractors.vision_audit above.
def vision_translate_pdf_pages(
    pdf_path: str,
    start_page_1based: int,
    end_page_1based: int,
    target_lang_name: str,
    skip_pages: set[int] | None = None,
    vision_chain: list[dict] | None = None,
) -> str:
    return vision_audit.vision_translate_pdf_pages(
        pdf_path,
        start_page_1based,
        end_page_1based,
        target_lang_name,
        skip_pages=skip_pages,
        vision_chain=vision_chain if vision_chain is not None else vision_audit._FORMULA_VISION_CHAIN,
        salvage_json_fn=_salvage_json_output,
    )



def translate_epub_chunk_llm(
    md_text: str,
    target_lang: str,
    target_lang_name: str,
    api_url: str,
    api_key: str,
    model_id: str,
    out_html_path: str,
    rel_folder_name: str,
    extra_prompt: str = "",
    last_error_out: list[str] | None = None,
    use_google_free: bool = False,
) -> bool:
    if not md_text.strip():
        if last_error_out is not None:
            last_error_out.append("empty chunk")
        return False

    img_markers = re.findall(r"\[\[IMG:([^\]]+)\]\]", md_text)
    translated_md = ""

    if use_google_free:
        print("  🌐 Tłumaczenie paczki EPUB przez Google Translate...")
        try:
            translated_md = translate_text_google_free(md_text, target_lang)
        except Exception as e:
            print(f"  ✗ Błąd Google Translate (EPUB): {e}")
            if last_error_out is not None:
                last_error_out.append(str(e))
            return False
    else:
        extra_suffix = f" {extra_prompt}" if extra_prompt else ""

        sci_suffix = f" {SCIENTIFIC_DRAFT_PROMPT}" if runtime.SCIENTIFIC_MODE else ""
        system_msg = (
            f"You are a professional literary book translator into {target_lang_name}. "
            "Translate the provided Markdown faithfully and naturally. "
            "Preserve all Markdown headings (#, ##, ###), lists, blockquotes, tables, and scene breaks (---). "
            "Keep every [[IMG:...]] placeholder EXACTLY unchanged on its own line. "
            f"Return ONLY the translated Markdown, with no extra commentary.{sci_suffix}{extra_suffix}"
        )

        payload = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": md_text},
            ],
            "temperature": 0.25,
        }

        try:
            is_local_ep = api_url.lower().startswith("http://")
            md_plain_len = len(re.sub(r"\s+", " ", md_text).strip())
            ep_thr = get_length_thresholds(md_text, target_lang, md_plain_len)
            t_ep0 = time.monotonic()
            translated_md = safe_chat_completion(
                api_url,
                api_key,
                payload,
                idle_timeout=300 if is_local_ep else max(60, runtime.CLOUD_STREAM_IDLE_TIMEOUT),
                total_timeout=900 if is_local_ep else max(180, runtime.CLOUD_STREAM_IDLE_TIMEOUT * 3),
                max_retries=2,
                retry_delays=[8, 18],
                apply_controls=True,
                apply_temperature=False,
                source_chars=md_plain_len,
                max_char_mult=ep_thr["sse_mult"],
            ).strip()
            _supervisor_record_success(api_url, model_id, time.monotonic() - t_ep0)
        except _StreamLoopAborted as e_lp:
            print(f"  ✗ Błąd tłumaczenia paczki EPUB (SSE kill switch): {e_lp}")
            if last_error_out is not None:
                last_error_out.append(str(e_lp))
            return False
        except Exception as e:
            err_s = str(e)
            if not api_url.lower().startswith("http://") and ("timed out" in err_s.lower() or isinstance(e, TimeoutError)):
                _supervisor_record_timeout(api_url, model_id, reason="timeout EPUB")
            print(f"  ✗ Błąd tłumaczenia paczki EPUB (API LLM): {err_s}")
            if last_error_out is not None:
                last_error_out.append(err_s)
            return False

    if translated_md and '"output"' in translated_md:
        translated_md = _unwrap_llm_json_response(translated_md)
        if '"output":' in translated_md:
            print('  ⚠️ EPUB: odrzucono uszkodzony szkic z wyciekiem surowego JSON ("output":).', flush=True)
            if last_error_out is not None:
                last_error_out.append("raw JSON leak")
            return False
    if not translated_md:
        if last_error_out is not None:
            last_error_out.append("empty response")
        return False
    if not use_google_free:
        _md_src_l = len(re.sub(r"\s+", " ", md_text).strip())
        _md_out_l = len(re.sub(r"\s+", " ", translated_md).strip())
        _ep_thr2 = get_length_thresholds(md_text, target_lang, _md_src_l)
        if _md_src_l >= 400 and _md_out_l < int(_md_src_l * _ep_thr2["plan_b_min"]):
            print(
                f"  ⚠️ EPUB: model zwrócił pusty/ucięty wynik ({_md_out_l} / {_md_src_l} zn., {_md_out_l / max(1, _md_src_l):.0%}) — odrzucam.",
                flush=True,
            )
            if last_error_out is not None:
                last_error_out.append("empty/truncated EPUB response")
            return False

    if translated_md.startswith("```"):
        translated_md = re.sub(r"^```[a-zA-Z]*\s*", "", translated_md)
        translated_md = re.sub(r"\s*```$", "", translated_md).strip()

    for fname in img_markers:
        token = f"[[IMG:{fname}]]"
        if token not in translated_md:
            translated_md += f"\n\n{token}"

    body_html = markdown.markdown(runtime._escape_standalone_ordinals(translated_md), extensions=["tables", "fenced_code"])
    body_html = re.sub(
        r"<p>\s*\[\[IMG:([^\]]+)\]\]\s*</p>",
        lambda m: f'<img src="{rel_folder_name}/{m.group(1).strip()}" />',
        body_html,
    )
    body_html = re.sub(
        r"\[\[IMG:([^\]]+)\]\]",
        lambda m: f'<img src="{rel_folder_name}/{m.group(1).strip()}" />',
        body_html,
    )
    body_html = _normalize_dialogue_lists_html(body_html)

    full_chunk_html = f"<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body>\n{body_html}\n</body></html>"
    try:
        with open(out_html_path, "w", encoding="utf-8") as f:
            f.write(full_chunk_html)
        return True
    except Exception as e:
        print(f"  ✗ Błąd zapisu paczki EPUB HTML: {e}")
        if last_error_out is not None:
            last_error_out.append(str(e))
        return False

def prepare_pdf_chunk_html_no_translate(
    pdf_path: str,
    start_page_1based: int,
    end_page_1based: int,
    chunk_pdf_path: str,
    doctranslate_exe: str,
    out_html_path: str,
    skip_pages: set[int] | None = None,
    running_headers: set[str] | None = None,
) -> bool:
    """Konwertuje paczkę już przetłumaczonego PDF do czystego HTML pod Korektę AI (bez tłumaczenia)."""
    print("  📄 Docling: analiza układu i tekstu przed korektą AI...")
    raw_md = extract_pdf_markdown_docling(chunk_pdf_path, doctranslate_exe, running_headers=running_headers)
    if not raw_md:
        raw_md = extract_pages_raw_text(
            pdf_path, start_page_1based, end_page_1based,
            skip_pages=skip_pages, running_headers=running_headers,
        )
    if not raw_md:
        return False

    protected_md = re.sub(r"<!--\s*image\s*-->", "\n\n[[IMG:DOCLING_SLOT]]\n\n", raw_md, flags=re.IGNORECASE)
    body_html = runtime._markdown_to_html(protected_md)
    body_html = re.sub(r"<p>\s*\[\[IMG:DOCLING_SLOT\]\]\s*</p>", "<!-- image -->", body_html)
    body_html = body_html.replace("[[IMG:DOCLING_SLOT]]", "<!-- image -->")
    body_html = _normalize_dialogue_lists_html(strip_aquarius_artifacts_html(body_html))
    full_html = f"<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body>\n{body_html}\n</body></html>"
    try:
        with open(out_html_path, "w", encoding="utf-8") as f:
            f.write(full_html)
        return True
    except Exception as e:
        print(f"  ✗ Błąd zapisu paczki HTML do korekty: {e}")
        return False


def prepare_epub_chunk_html_no_translate(
    md_text: str,
    out_html_path: str,
    rel_folder_name: str,
) -> bool:
    """Konwertuje paczkę już przetłumaczonego EPUB do czystego HTML pod Korektę AI (bez tłumaczenia)."""
    if not md_text or not md_text.strip():
        return False
    body_html = runtime._markdown_to_html(md_text)
    body_html = re.sub(
        r"<p>\s*\[\[IMG:([^\]]+)\]\]\s*</p>",
        lambda m: f'<img src="{rel_folder_name}/{m.group(1).strip()}" />',
        body_html,
    )
    body_html = re.sub(
        r"\[\[IMG:([^\]]+)\]\]",
        lambda m: f'<img src="{rel_folder_name}/{m.group(1).strip()}" />',
        body_html,
    )
    body_html = _normalize_dialogue_lists_html(body_html)
    full_html = f"<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body>\n{body_html}\n</body></html>"
    try:
        with open(out_html_path, "w", encoding="utf-8") as f:
            f.write(full_html)
        return True
    except Exception as e:
        print(f"  ✗ Błąd zapisu paczki EPUB HTML do korekty: {e}")
        return False

# ============================================================
# PROFIL SKRYPTU I JĘZYKA DOCELOWEGO (29 JĘZYKÓW / CJK / CYRYLICA / RTL)
# (Imported from acx_core.shared.lang_detect above.)
# ============================================================


# _passes_language_guard imported from acx_core.quality.response_guard above.


def reflow_pdf_source_text(text: str) -> str:
    """
    v1.7.6 (T1): pypdf łamie tekst co linię druku (~70–80 zn.). Korektor AI dostawał źródło pocięte w pół zdania,
    a wycinek dla pod-bloku kończył się na końcu LINII — AI dopisywało wtedy niedokończony akapit albo ucinało zdanie.
    Ta funkcja odtwarza akapity: linie są łączone, a nowy akapit zaczyna się tylko po zdaniu zakończonym w krótszej
    linii (koniec akapitu w druku) lub przed kwestią dialogową. Strony (\n\n) rozcięte w pół zdania też są sklejane.
    """
    if not text or "\n" not in text:
        return text or ""
    blocks = [b for b in re.split(r"\n[ \t]*\n", text) if b.strip()]
    all_lens = sorted(len(ln.strip()) for b in blocks for ln in b.splitlines() if ln.strip())
    if not all_lens:
        return text
    typical = all_lens[int(len(all_lens) * 0.8)] if len(all_lens) >= 5 else max(all_lens)
    short_lim = max(20, int(typical * 0.85))

    def _join(prev: str, nxt: str) -> str:
        # Remove PDF line-break soft hyphen (e.g. 'dif-\nferentiating' -> 'differentiating', 'ei-\nther' -> 'either')
        if re.search(r"[^\W\d_]{2,}-$", prev) and nxt[:1].islower():
            return prev[:-1] + nxt
        if re.search(r"[^\W\d_]-$", prev) and nxt[:1].isalpha():
            return prev + nxt
        return prev + " " + nxt

    heading_lim = max(60, int(typical * 0.6))

    def _is_heading_line(t: str) -> bool:
        """v1.7.6: krótka samodzielna linia tytułu / numeru rozdziału (bez kropki) — nie wolno jej sklejać z tekstem."""
        t = t.strip()
        if not t or len(t) > heading_lim or t.endswith((",", ";", "-", "–", ":")):
            return False
        if re.fullmatch(r"(?:\d{1,3}|[IVXLC]{1,7})\.?", t):
            return True
        return t[:1].isupper() or t[:1].isdigit()

    paras: list[str] = []
    for b in blocks:
        cur = ""
        prev_len = 0
        cur_lines = 0
        for raw_ln in b.splitlines():
            ln = raw_ln.strip()
            if not ln:
                continue
            if not cur:
                cur, prev_len, cur_lines = ln, len(ln), 1
                continue
            starts_dialog = ln[:1] in ("–", "—", "-", "«", "„", '"', "“")
            starts_upper = ln[:1].isupper() or ln[:1].isdigit() or starts_dialog
            new_para = _text_ends_sentence(cur) and (prev_len < short_lim or starts_dialog)
            # tytuł rozdziału: pojedyncza krótka linia bez kropki, po której zaczyna się nowe zdanie
            if not new_para and cur_lines == 1 and starts_upper and _is_heading_line(cur):
                new_para = True
            if new_para:
                paras.append(cur)
                cur, cur_lines = ln, 1
            else:
                cur = _join(cur, ln)
                cur_lines += 1
            prev_len = len(ln)
        if cur:
            # granica strony w pół zdania → sklej z poprzednim akapitem
            if paras and not _text_ends_sentence(paras[-1]) and _text_starts_lowercase(cur):
                paras[-1] = _join(paras[-1], cur)
            else:
                paras.append(cur)
    return "\n\n".join(paras)


