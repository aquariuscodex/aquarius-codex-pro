"""Bilingual AI proofreading worker."""
from __future__ import annotations

import difflib
import logging
import os
import re
import time
from bs4 import BeautifulSoup

from acx_core import runtime
from acx_core.builders.html_builder import emit_attempt_warning
from acx_core.extractors.docling_reader import _realign_split_paragraphs
from acx_core.extractors.layout_cleaner import (
    _block_ends_sentence,
    _heal_split_paragraphs_soup,
    _merge_restarted_paragraphs_soup,
    _snap_excerpt_end,
    _snap_excerpt_start,
    _trim_block_boundary_overlap,
    clean_and_convert_chunk,
    heal_split_paragraphs_html,
)
from acx_core.llm.client import safe_chat_completion
from acx_core.llm.router import (
    _COOLDOWN_LOCK,
    _MODEL_REJECT_STREAK,
    _dedupe_engines,
    _eng_sig,
    _has_valid_api_key,
    _is_google_translate_engine,
    _mark_model_cooldown,
    _mark_provider_dead,
    _order_engines_by_health,
    _supervisor_acquire,
    _supervisor_record_success,
    _supervisor_record_timeout,
    _supervisor_release,
)
from acx_core.llm.workers import reflow_pdf_source_text
from acx_core.quality.response_guard import (
    _passes_language_guard,
    _unwrap_llm_json_response,
    has_repetition_loop,
    strip_aquarius_artifacts_html,
)
from acx_core.quality.text_cleaner import (
    _text_ends_sentence,
    _text_starts_lowercase,
)
from acx_core.shared.glossary import merge_ai_glossary_updates
from acx_core.shared.html_utils import _normalize_text
from acx_core.shared.lang_detect import _SENT_END_EXT_RE, get_length_thresholds, get_script_profile
from acx_core.shared.latex import (
    _protect_latex_tokens,
    _restore_latex_tokens,
    repair_latex_control_chars,
)
from acx_core.shared.terminology_runtime import (
    extract_ai_glossary_updates_from_response,
    filter_glossary_for_text,
    format_glossary_prompt,
    format_human_corrections_prompt,
)

logger = logging.getLogger(__name__)

def _trim_to_sentence_boundary(text: str, max_chars: int) -> str:
    """Ucina tekst źródłowy wyłącznie na granicy akapitu/zdania, nigdy w pół wyrazu."""
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    for sep in ("\n\n", "\n", ". ", "! ", "? "):
        idx = cut.rfind(sep)
        if idx >= int(max_chars * 0.65):
            return cut[: idx + len(sep)].strip()
    return cut.rsplit(" ", 1)[0].strip()


def proofread_html_chunk(
    html_path: str,
    target_lang_name: str,
    proofread_chain: list[dict],
    glossary_prompt: str = "",
    source_text: str = "",
    expected_headings: list[str] | None = None,
    human_corrections_prompt: str = "",
    local_gpu_lock=None,
    rules_text: str = "",
    prompt_template: str = "",
    glossary_path: str = "",
    used_model_out: list[str] | None = None,
) -> bool:
    """Dwujęzyczna korekta literacka (oryginał + szkic HTML) z automatycznym podziałem gęstych paczek na pod-bloki."""
    if not html_path or not os.path.exists(html_path) or not proofread_chain:
        return False

    try:
        with open(html_path, "r", encoding="utf-8") as f:
            raw_html = f.read()
    except Exception:
        return False

    soup = BeautifulSoup(raw_html, "html.parser")
    body_html = soup.body.decode_contents().strip() if soup.body else raw_html.strip()
    if '"output":' in (soup.body.get_text() if soup.body else raw_html):
        body_html = clean_and_convert_chunk(raw_html).strip()
        try:
            with open(html_path, "w", encoding="utf-8") as f_clean:
                f_clean.write(f"<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body>\n{body_html}\n</body></html>")
        except Exception as err:
            logger.warning("Nie udało się zapisać oczyszczonego pliku HTML: %s", err)
    if len(body_html) < 20:
        return False

    b64_map: dict[str, str] = {}

    def _mask_b64(m):
        tok = f"ACXB64IMG{len(b64_map):04d}END"
        b64_map[tok] = m.group(0)
        return tok

    body_html = re.sub(r"data:image/[^\"'<>\s)]+", _mask_b64, body_html)
    slot_map: dict[str, str] = {}
    def _mask_slot(m):
        tok = f"ACXIMGSLOT{len(slot_map):04d}END"
        slot_map[tok] = "<!-- image -->"
        return f"\n<p>{tok}</p>\n"
    body_html = re.sub(r"<!--\s*image\s*-->|<div[^>]*class=[\"']docling-image-slot[\"'][^>]*>\s*</div>", _mask_slot, body_html, flags=re.IGNORECASE)
    body_soup = BeautifulSoup(body_html, "html.parser")
    try:
        n_heal_pr = _heal_split_paragraphs_soup(body_soup)
        if n_heal_pr:
            body_html = str(body_soup)
            print(f"  🩹 Szkic: sklejono {n_heal_pr} akapit(ów) rozciętych granicą strony przed korektą.")
    except Exception:
        logger.debug("Failed to heal split paragraphs before proofreading", exc_info=True)
    orig_txt_len = len(body_soup.get_text(" ", strip=True))
    if orig_txt_len < 15:
        return False

    active_chain = [
        eng for eng in proofread_chain
        if not _is_google_translate_engine(eng)
        and _has_valid_api_key(eng.get("api_url", ""), eng.get("api_key", ""), eng.get("model_id", ""))
    ]
    if not active_chain:
        return False

    ordered_active = _order_engines_by_health(active_chain)
    max_block_chars = 2600

    top_nodes = [c for c in body_soup.contents if str(c).strip()]
    blocks: list[tuple[str, int]] = []
    if orig_txt_len <= max_block_chars or len(top_nodes) < 3:
        blocks.append((body_html, orig_txt_len))
    else:
        cur_nodes: list[str] = []
        cur_txt_len = 0
        last_node = None
        for node in top_nodes:
            n_html = str(node)
            n_txt_len = len(node.get_text(" ", strip=True)) if hasattr(node, "get_text") else len(str(node).strip())
            # v1.7.5 (P3): nie tnij pod-bloku w środku zdania (chyba że blok urósłby ponad 1,6× limitu)
            safe_cut = last_node is None or _block_ends_sentence(last_node) or cur_txt_len > int(max_block_chars * 1.6)
            last_node = node
            if cur_nodes and (cur_txt_len + n_txt_len > max_block_chars) and safe_cut:
                blocks.append(("\n".join(cur_nodes), max(1, cur_txt_len)))
                cur_nodes = []
                cur_txt_len = 0
            cur_nodes.append(n_html)
            cur_txt_len += n_txt_len
        if cur_nodes:
            blocks.append(("\n".join(cur_nodes), max(1, cur_txt_len)))

    src_clean = re.sub(r"\n{3,}", "\n\n", (source_text or "")).strip()
    try:
        src_clean = reflow_pdf_source_text(src_clean)  # v1.7.6 (T1): akapity zamiast linii druku
    except Exception:
        logger.debug("Failed to reflow PDF source text", exc_info=True)
    has_source = len(src_clean) >= 20

    gloss_rule = f"\n6. GLOSSARY ENFORCEMENT (HIGHEST PRIORITY): {glossary_prompt}" if glossary_prompt else ""
    human_rule = f"\n6b. HUMAN EDITOR OVERRIDES (ABSOLUTE PRIORITY): {human_corrections_prompt}" if human_corrections_prompt else ""
    sci_rule = (
        "\n7. SCIENTIFIC/TECHNICAL INTEGRITY (CRITICAL): Keep ALL LaTeX formulas ($...$, $$...$$, \\(...\\), \\[...\\]), "
        "chemical equations, Greek symbols, variable names, subscripts/superscripts, and SI units intact. "
        "Fix OCR typos inside formulas ONLY if clearly broken compared to <SOURCE_TEXT>, and use rigorous academic terminology."
        if runtime.SCIENTIFIC_MODE
        else ""
    )
    headings_rule = ""
    if expected_headings:
        h_joined = " | ".join(expected_headings)
        headings_rule = (
            f"\n- CHAPTER/SECTION HEADINGS: ONLY when one of these exact chapters/sections actually appears in this excerpt, "
            f"render its heading as a clean <h2> tag using its exact {target_lang_name} title: {h_joined}. "
            "NEVER overwrite an unrelated heading (such as a Preface, Foreword, or Invitation) with a different title from this list."
        )

    bilingual_block = (
        "You are given BOTH the original <SOURCE_TEXT> (detect its source language automatically — it may be any language or script) "
        f"and the machine-translated <DRAFT_HTML> in {target_lang_name}.\n"
        "YOUR BILINGUAL EDITING TASKS:\n"
        "- Cross-check <DRAFT_HTML> sentence-by-sentence against <SOURCE_TEXT> to fix mistranslations, false friends, homonyms, and literal pivot-translation errors.\n"
        "- Fix unnatural syntax, calques, declension/conjugation, idioms, and register so every sentence reads naturally in fluent, publication-grade "
        f"{target_lang_name}.\n"
        "- Maintain strict grammatical gender, person, and pronoun consistency for narrators and characters based on context in <SOURCE_TEXT>.\n"
        "- Keep personal names, surnames, places, brands, and organizations faithful to <SOURCE_TEXT> (never distort or literally translate surnames).\n"
        "- In archival/catalog or historical texts, preserve standard bibliographic abbreviations (f., ff., fol., ib., Ms., Mss., 4to, 8vo, 12mo) and Latin or historical foreign-language book titles/quotes instead of expanding or mistranslating them.\n"
        f"- Translate any leftover untranslated headings/subheadings into {target_lang_name} and fix awkward grammatical cases in headings.{headings_rule}\n"
        if has_source
        else (
            f"Proofread and refine the following translated book excerpt in {target_lang_name}.\n"
            "YOUR LITERARY PROOFREADING TASKS (the text is ALREADY translated — DO NOT translate it into another language):\n"
            f"- Polish style, syntax, punctuation, declension/conjugation, and idioms so every sentence reads naturally in publication-grade {target_lang_name}.\n"
            "- Fix unnatural machine-translation calques, broken OCR words/hyphens, gender/pronoun inconsistencies, and typos.\n"
            f"- Translate ONLY isolated leftover untranslated foreign words or headings into {target_lang_name}.{headings_rule}\n"
        )
    )

    rules_rule = f"\n5b. CUSTOM BOOK RULES (from rules.txt — FOLLOW STRICTLY):\n{rules_text.strip()}" if (rules_text or "").strip() else ""
    dyn_gloss_rule = (
        '\n8. DYNAMIC TERMINOLOGY (OPTIONAL): If you standardize a NEW specialized term not yet in the glossary, '
        'you may append at the VERY END (after the HTML) a single tag: <GLOSSARY_UPDATES>{"Original Term": "Standardized translation"}</GLOSSARY_UPDATES>. '
        "NEVER override Human Editor Corrections; omit the tag if no new terms were added."
        if (runtime.DYNAMIC_GLOSSARY_AI and glossary_path)
        else ""
    )

    if (prompt_template or "").strip():
        system_msg = (
            prompt_template
            .replace("{TARGET_LANG}", target_lang_name)
            .replace("{TASK_BLOCK}", bilingual_block)
            .replace("{RULES}", rules_rule)
            .replace("{GLOSSARY}", gloss_rule)
            .replace("{HUMAN_CORRECTIONS}", human_rule)
            .replace("{HEADINGS}", headings_rule)
            .replace("{SCIENTIFIC_RULES}", sci_rule)
            .replace("{DYNAMIC_GLOSSARY}", dyn_gloss_rule)
        )
        if rules_rule and rules_text.strip() not in system_msg:
            system_msg += rules_rule
        if human_rule and human_corrections_prompt not in system_msg:
            system_msg += human_rule
    else:
        system_msg = (
            f"You are an experienced bilingual literary editor and native {target_lang_name} language teacher.\n"
            f"{bilingual_block}"
            "STRICT RULES:\n"
            "1. Preserve ALL HTML tags (<h1>, <h2>, <h3>, <p>, <table>, <img>, <ul>, <li>, <!-- image -->, etc.) and their attributes intact.\n"
            "2. Do NOT omit, summarize, merge, or add any sentences. Keep the exact scope of <DRAFT_HTML> — if <SOURCE_TEXT> contains extra surrounding sentences before or after <DRAFT_HTML>, IGNORE them and NEVER translate or append them.\n"
            "3. Do NOT convert numbers, dates, currencies, or units of measurement.\n"
            "4. Preserve brand names, proper nouns, and terminology consistently throughout the excerpt.\n"
            "5. Return ONLY the corrected HTML fragment for <DRAFT_HTML>, with NO <DRAFT_HTML> wrapper tags, NO JSON wrappers (NEVER return {\"output\": ...}), NO explanations, and NO markdown code fences."
            f"{rules_rule}{gloss_rule}{human_rule}{sci_rule}{dyn_gloss_rule}"
        )

    if len(blocks) > 1:
        print(f"  ✂️ Gęsta paczka ({orig_txt_len} zn.) — podzielono korektę na {len(blocks)} pod-bloki po max ~{max_block_chars} zn.")

    final_blocks: list[str] = []
    any_block_improved = False
    rejected_blocks = 0
    cum_chars = 0

    for b_idx, (blk_html, blk_txt_len) in enumerate(blocks, start=1):
        start_ratio = cum_chars / max(1, orig_txt_len)
        end_ratio = (cum_chars + blk_txt_len) / max(1, orig_txt_len)
        cum_chars += blk_txt_len

        src_excerpt = ""
        if has_source:
            if len(blocks) == 1:
                src_excerpt = _trim_to_sentence_boundary(src_clean, min(14000, max(6000, int(blk_txt_len * 1.8))))
            else:
                s_pos = max(0, int(start_ratio * len(src_clean)))
                e_pos = min(len(src_clean), int(end_ratio * len(src_clean)))
                # v1.7.6 (T1): granice wycinka na początku/końcu ZDANIA, nie na końcu linii druku (tighter overlap prevents boundary dupes)
                s_pos = _snap_excerpt_start(src_clean, s_pos, max_back=180)
                e_pos = _snap_excerpt_end(src_clean, e_pos, max_fwd=220)
                max_blk_src = max(1000, int(blk_txt_len * 1.45) + 250)
                src_excerpt = _trim_to_sentence_boundary(src_clean[s_pos:e_pos].strip(), max_blk_src)
            user_msg = f"<SOURCE_TEXT>\n{src_excerpt}\n</SOURCE_TEXT>\n\n<DRAFT_HTML>\n{blk_html}\n</DRAFT_HTML>"
        else:
            user_msg = blk_html

        blk_result = blk_html
        blk_improved = False
        struct_rejected = False  # v1.7.9b: chmura odrzucona za strukturę akapitów → lokalny model zrobi to samo
        for eng in _order_engines_by_health(proofread_chain):
            if _is_google_translate_engine(eng) or not _has_valid_api_key(eng.get("api_url", ""), eng.get("api_key", ""), eng.get("model_id", "")):
                continue
            if struct_rejected and eng["api_url"].lower().startswith("http://"):
                print(f"  ⏭️ Pomijam [{eng['name']}] dla tego bloku — ten sam problem z akapitami (oszczędność ~1 min).")
                continue

            payload = {
                "model": eng["model_id"],
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                "temperature": runtime.AI_TEMPERATURE,
            }
            is_local = eng["api_url"].lower().startswith("http://")
            mode_lbl = "dwujęzyczna" if has_source else "jednojęzyczna"
            sub_lbl = f" [blok {b_idx}/{len(blocks)}]" if len(blocks) > 1 else ""
            _supervisor_acquire(eng["api_url"], eng["model_id"])
            t_req_start = time.monotonic()
            try:
                print(f"  🎓 Korekta {mode_lbl}{sub_lbl} przez [{eng['name']}] ({eng['model_id']})...")
                if is_local and local_gpu_lock is not None:
                    with local_gpu_lock:
                        raw_corr = safe_chat_completion(
                            eng["api_url"],
                            eng["api_key"],
                            payload,
                            idle_timeout=300,
                            total_timeout=900,
                            max_retries=2,
                            retry_delays=[8, 18],
                            apply_controls=True,
                            apply_temperature=True,
                            source_chars=max(blk_txt_len, len(blk_html)),
                            max_char_mult=2.6,
                        )
                else:
                    raw_corr = safe_chat_completion(
                        eng["api_url"],
                        eng["api_key"],
                        payload,
                        idle_timeout=300 if is_local else runtime.CLOUD_STREAM_IDLE_TIMEOUT,
                        total_timeout=900 if is_local else max(240, runtime.CLOUD_STREAM_IDLE_TIMEOUT * 4),
                        max_retries=2,
                        retry_delays=[8, 18],
                        apply_controls=True,
                        apply_temperature=True,
                        source_chars=max(blk_txt_len, len(blk_html)),
                        max_char_mult=2.6,
                    )
                if True:
                    elapsed_req = time.monotonic() - t_req_start
                    corrected = (raw_corr or "").strip()
                    corrected = re.sub(
                        r"<(?:think|thought)>.*?</(?:think|thought)>|<\|thought\|>.*?<\|thought\|>",
                        "",
                        corrected,
                        flags=re.DOTALL | re.IGNORECASE,
                    ).strip()
                    if corrected.startswith("```"):
                        corrected = re.sub(r"^```[a-zA-Z]*\s*", "", corrected)
                        corrected = re.sub(r"\s*```$", "", corrected).strip()
                    corrected = re.sub(r"<SOURCE_TEXT>.*?</SOURCE_TEXT>", "", corrected, flags=re.DOTALL | re.IGNORECASE).strip()
                    corrected = re.sub(r"</?DRAFT_HTML>\s*", "", corrected, flags=re.IGNORECASE).strip()
                    corrected = re.sub(r"(?<!<)\b(?:paragraph|\.p)>", "", corrected, flags=re.IGNORECASE)
                    corrected, ai_gloss_updates = extract_ai_glossary_updates_from_response(corrected)
                    if '"output"' in corrected:
                        corrected = _unwrap_llm_json_response(corrected)

                    corr_soup = BeautifulSoup(corrected, "html.parser")
                    corr_plain = corr_soup.get_text(" ", strip=True)
                    corr_txt_len = len(corr_plain)
                    blk_soup = BeautifulSoup(blk_html, "html.parser")
                    blk_plain = blk_soup.get_text(" ", strip=True)
                    blk_p_count = len(blk_soup.find_all("p"))
                    corr_p_count = len(corr_soup.find_all("p"))

                    _pr_prof = get_script_profile(target_lang_name)
                    # Dense CJK source (e.g. classical Chinese) legitimately expands further during literary proofreading
                    _src_is_cjk = bool(has_source and src_excerpt and len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff]", src_excerpt)) >= max(15, int(len(src_excerpt) * 0.25)))
                    _cjk_src_boost = 1.25 if (_src_is_cjk and not _pr_prof["is_cjk"]) else 1.0
                    if _pr_prof["is_cjk"]:
                        if blk_txt_len >= 100:
                            min_len = int(blk_txt_len * 0.72)
                            max_len = int(blk_txt_len * 1.40)
                        elif blk_txt_len >= 30:
                            min_len = int(blk_txt_len * 0.62)
                            max_len = int(blk_txt_len * 1.55)
                        else:
                            min_len = 2
                            max_len = max(120, int(blk_txt_len * 2.5))
                    elif blk_txt_len >= 600:
                        min_len = int(blk_txt_len * 0.78)
                        max_len = int(blk_txt_len * 1.32 * _cjk_src_boost)
                    elif blk_txt_len >= 250:
                        # v1.8.1: krótki blok — korektor uzupełnia zgubione zdanie ze źródła (+1 zdanie = +40%)
                        min_len = int(blk_txt_len * 0.75)
                        max_len = int(blk_txt_len * 1.5 * _cjk_src_boost)
                    elif blk_txt_len >= 80:
                        min_len = int(blk_txt_len * 0.68)
                        max_len = int(blk_txt_len * 1.45 * _cjk_src_boost)
                    else:
                        min_len = 3
                        max_len = max(220, int(blk_txt_len * 2.5))

                    p_ratio_ok = True
                    if blk_p_count >= 4:
                        p_ratio_ok = (corr_p_count >= max(2, int(blk_p_count * 0.75))) and (corr_p_count <= int(blk_p_count * 1.35) + 1)
                    # v1.7.9b: model pociął akapity (np. 16 vs 11) — zamiast odrzucać, sklej je wg proporcji szkicu
                    if not p_ratio_ok and corr_p_count > blk_p_count and min_len <= corr_txt_len <= max_len:
                        realigned = _realign_split_paragraphs(blk_html, corrected)
                        if realigned:
                            r_soup = BeautifulSoup(realigned, "html.parser")
                            if len(r_soup.find_all("p")) == blk_p_count:
                                print(f"  🧩 Korekta pocięła akapity ({corr_p_count} vs {blk_p_count}) — sklejono do układu szkicu.")
                                corrected, corr_soup = realigned, r_soup
                                corr_plain = corr_soup.get_text(" ", strip=True)
                                corr_txt_len = len(corr_plain)
                                corr_p_count = blk_p_count
                                p_ratio_ok = True

                    suspicious_ellipsis = (
                        corr_plain.endswith(("...", "…"))
                        and not blk_plain.endswith(("...", "…"))
                        and corr_txt_len < int(blk_txt_len * 0.90)
                    )
                    lang_ok, lang_reason = _passes_language_guard(corr_plain, target_lang_name, src_excerpt if has_source else "")
                    # v1.7.6 (T2): blok szkicu kończył się pełnym zdaniem, a korekta kończy się w pół zdania
                    # (AI dopisało niedokończony akapit ze źródła albo ucięło koniec) → odrzuć
                    if lang_ok and _pr_prof.get("script") != "thai":
                        d_last = [x.get_text(" ", strip=True) for x in blk_soup.find_all("p")]
                        d_last = [t for t in d_last if t and not re.fullmatch(r"ACXIMGSLOT\d+END", t)]
                        c_last = [x.get_text(" ", strip=True) for x in corr_soup.find_all("p")]
                        c_last = [t for t in c_last if t and not re.fullmatch(r"ACXIMGSLOT\d+END", t)]
                        if d_last and c_last and _text_ends_sentence(d_last[-1]) and not _text_ends_sentence(c_last[-1]):
                            lang_ok, lang_reason = False, "urwany koniec bloku (zdanie bez zakończenia — dopisek/ucięcie ze źródła)"
                    # v1.7.5 (P4): blok zaczyna się kontynuacją zdania (mała litera) — AI nie może jej wyciąć,
                    # ale może poprawić błędne pierwsze słowo szkicu (np. 'ukryta funkcja' -> 'funkcja uwikłana').
                    if lang_ok and _text_starts_lowercase(blk_plain):
                        d_lead_words = [w[:4] for w in _normalize_text(blk_plain).split()[:5] if len(w) >= 3]
                        c_first = _normalize_text(corr_plain)[:200]
                        d_first_p = (blk_soup.find("p").get_text(" ", strip=True) if blk_soup.find("p") else blk_plain)
                        c_first_p = (corr_soup.find("p").get_text(" ", strip=True) if corr_soup.find("p") else corr_plain)
                        lead_hit = any(w in c_first for w in d_lead_words) if d_lead_words else True
                        first_p_len_ok = len(c_first_p) >= int(len(d_first_p) * 0.65)
                        if not lead_hit and not first_p_len_ok:
                            lang_ok, lang_reason = False, "zgubiony początek bloku (kontynuacja zdania z poprzedniej strony)"

                    m_sig = _eng_sig(eng["api_url"], eng["model_id"])
                    if not corrected or not (min_len <= corr_txt_len <= max_len) or not p_ratio_ok or suspicious_ellipsis or not lang_ok:
                        if not lang_ok:
                            rej_reason = lang_reason
                        elif suspicious_ellipsis:
                            rej_reason = f"ucięty koniec wielokropkiem ({corr_txt_len} vs {blk_txt_len})"
                        elif not p_ratio_ok:
                            rej_reason = f"zgubione/nadmiarowe akapity ({corr_p_count} vs {blk_p_count})"
                            if not is_local:
                                struct_rejected = True
                        else:
                            rej_reason = f"podejrzana długość tekstu ({corr_txt_len} vs {blk_txt_len})"
                        print(f"  [!] Korekta odrzucona ({eng['model_id']}{sub_lbl}): {rej_reason}.")
                        # v1.7.9: cooldown tylko za PUSTĄ odpowiedź — odrzucenie treści przez walidator (inna liczba
                        # akapitów, urwany koniec źródła…) nie znaczy, że API nie działa; sprawny silnik zostaje w obiegu.
                        if not is_local and not corrected:
                            with _COOLDOWN_LOCK:
                                _MODEL_REJECT_STREAK[m_sig] = _MODEL_REJECT_STREAK.get(m_sig, 0) + 1
                                streak = _MODEL_REJECT_STREAK[m_sig]
                            if streak >= 2:
                                _mark_model_cooldown(eng["api_url"], eng["model_id"], cooldown_sec=600, reason="2x pusta/odrzucona odpowiedź")
                                with _COOLDOWN_LOCK:
                                    _MODEL_REJECT_STREAK[m_sig] = 0
                        continue

                    _supervisor_record_success(eng["api_url"], eng["model_id"], elapsed_req)
                    with _COOLDOWN_LOCK:
                        _MODEL_REJECT_STREAK[m_sig] = 0
                    if used_model_out is not None:
                        used_model_out.append(eng["model_id"])
                    if ai_gloss_updates and glossary_path and runtime.DYNAMIC_GLOSSARY_AI:
                        saved_u = merge_ai_glossary_updates(glossary_path, ai_gloss_updates, source=f"teacher:{eng['model_id']}")
                        if saved_u:
                            print("  ✨ [Nauczyciel AI → Glosariusz] Dopisano: " + ", ".join(f"{o} → {t}" for o, t in saved_u), flush=True)
                    blk_result = corrected
                    blk_improved = True
                    any_block_improved = True
                    break
            except Exception as e:
                err_s = str(e)
                low_e = err_s.lower()
                if not is_local and ("timed out" in low_e or isinstance(e, TimeoutError)):
                    _supervisor_record_timeout(eng["api_url"], eng["model_id"], reason=f"timeout ciszy {runtime.CLOUD_STREAM_IDLE_TIMEOUT}s")
                elif is_local and ("refused" in low_e or "10061" in low_e or "failed to establish" in low_e):
                    _mark_provider_dead(eng["api_url"], eng["api_key"], "serwer lokalny nie odpowiada")
                print(f"  [!] Korekta przez {eng['model_id']}{sub_lbl} nie powiodła się ({err_s}) — przechodzę do kolejnego silnika.")
            finally:
                _supervisor_release(eng["api_url"], eng["model_id"])

        if not blk_improved:
            rejected_blocks += 1
            print(f"  ⚠️ [Korekta] Pod-blok {b_idx}/{len(blocks)} pozostał bez korekty AI (wszystkie silniki odrzucone).")
        final_blocks.append(blk_result)

    if not any_block_improved:
        return False

    # v1.7.5 (P4): powtórzona końcówka zdania na styku pod-bloków korekty
    for k_b in range(1, len(final_blocks)):
        try:
            trimmed, did_trim = _trim_block_boundary_overlap(final_blocks[k_b - 1], final_blocks[k_b])
            if did_trim:
                final_blocks[k_b] = trimmed
                print(f"  ✂️ Usunięto powtórzony fragment zdania na styku bloków {k_b}/{k_b + 1}.")
        except Exception:
            logger.debug("Failed to trim block boundary overlap", exc_info=True)

    merged_corrected = "\n".join(final_blocks)
    if rejected_blocks > 0:
        merged_corrected += f"\n<!-- ACX_PROOFREAD_REJECTED_BLOCKS:{rejected_blocks} -->"
    try:
        mc_soup = BeautifulSoup(merged_corrected, "html.parser")
        n_rs = _merge_restarted_paragraphs_soup(mc_soup)
        if n_rs:
            merged_corrected = str(mc_soup)
            print(f"  🧵 Scalono {n_rs} akapit(ów) z powtórzonym/urwanym zdaniem.")
    except Exception:
        logger.debug("Failed to merge restarted paragraphs", exc_info=True)
    for tok, orig_b64 in b64_map.items():
        merged_corrected = re.sub(re.escape(tok), lambda _, v=orig_b64: v, merged_corrected, flags=re.IGNORECASE)
    for tok, orig_slot in slot_map.items():
        merged_corrected = re.sub(rf"<p>\s*{re.escape(tok)}\s*</p>|{re.escape(tok)}", lambda _, v=orig_slot: v, merged_corrected, flags=re.IGNORECASE)

    out_full = f"<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body>\n{merged_corrected}\n</body></html>"
    tmp_pr = html_path + ".pr_tmp.html"
    try:
        with open(tmp_pr, "w", encoding="utf-8") as f_out:
            f_out.write(out_full)

        is_loop, loop_reason = has_repetition_loop(tmp_pr, source_text=source_text)
        if is_loop:
            print(f"  [!] Korekta odrzucona: wykryto pętlę ({loop_reason}).")
            os.remove(tmp_pr)
            return False

        os.replace(tmp_pr, html_path)
        return True
    except Exception:
        if os.path.exists(tmp_pr):
            try:
                os.remove(tmp_pr)
            except Exception:  # intentionally silent: cleanup of temporary file
                pass
        return False


