"""LLM-based book glossary scanner and incremental auto-updater."""
from __future__ import annotations

import json
import os
import re
from pypdf import PdfReader

from acx_core import runtime
from acx_core.extractors.docling_reader import is_index_text
from acx_core.extractors.epub_reader import extract_epub_sample_text
from acx_core.llm.client import safe_chat_completion
from acx_core.llm.prompts import SCIENTIFIC_GLOSSARY_NOTE
from acx_core.llm.router import (
    _has_valid_api_key,
    _is_google_translate_engine,
    _order_draft_chain_by_cooldown,
    _supervisor_record_timeout,
)
from acx_core.shared.glossary import (
    load_glossary_dict,
    merge_ai_glossary_updates,
    save_glossary_dict,
)

def _call_llm_extract_terms(
    sample_text: str,
    target_lang_name: str,
    api_url: str,
    api_key: str,
    model_id: str,
    existing_keys: set[str] | None = None,
    max_new: int = 40,
) -> dict[str, str]:
    if not sample_text.strip() or not _has_valid_api_key(api_url, api_key, model_id):
        return {}

    existing_note = ""
    if existing_keys:
        sample_existing = ", ".join(sorted(list(existing_keys))[:60])
        existing_note = f"Skip terms already in this list: {sample_existing}.\n"

    sci_note = SCIENTIFIC_GLOSSARY_NOTE if runtime.SCIENTIFIC_MODE else ""
    prompt = (
        f"Extract up to {max_new} most important proper nouns, character names, place names, "
        f"and key domain-specific terms from the book excerpt below, and provide their consistent "
        f"translation into {target_lang_name}.\n"
        f"{sci_note}"
        f"{existing_note}"
        "STRICTLY SKIP chapter titles, section headings, book series titles, common everyday words (e.g. Mother, Nature, Greeks), chapter numbers, and page numbers. "
        "Include ONLY proper names (people, places, institutions) and specialized domain terms, verifying exact spelling in the target language.\n"
        'Return ONLY a valid JSON object mapping "Original Term": "Translated Term", with no extra text.\n\n'
        + sample_text[:10000]
    )

    payload = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": "You are a literary terminology extractor. Return only valid JSON."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
    }

    extracted: dict[str, str] = {}
    forbidden_keys = {"id", "output", "input", "original", "translation", "text"}
    try:
        is_local_api = api_url.lower().startswith("http://")
        content = safe_chat_completion(
            api_url,
            api_key,
            payload,
            idle_timeout=180 if is_local_api else runtime.CLOUD_STREAM_IDLE_TIMEOUT,
            total_timeout=420 if is_local_api else 150,
            max_retries=2,
            retry_delays=[5, 12],
            apply_controls=True,
            apply_temperature=False,
        ).strip()
        if True:

            idx_list = content.find("[")
            idx_dict = content.find("{")
            candidates = [i for i in (idx_list, idx_dict) if i != -1]

            if candidates:
                start_idx = min(candidates)
                parsed, _ = json.JSONDecoder().raw_decode(content[start_idx:])

                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict):
                            orig = str(item.get("id") or item.get("original") or "").strip()
                            trans = str(item.get("output") or item.get("translation") or "").strip()
                            if len(orig) >= 2 and trans and len(orig) <= 80:
                                extracted[orig] = trans

                elif isinstance(parsed, dict) and "id" in parsed and "output" in parsed:
                    orig = str(parsed["id"]).strip()
                    trans = str(parsed["output"]).strip()
                    if len(orig) >= 2 and trans and len(orig) <= 80:
                        extracted[orig] = trans

                elif isinstance(parsed, dict):
                    for k, v in parsed.items():
                        k_str = str(k).strip()
                        v_str = str(v).strip()
                        if k_str.lower() in forbidden_keys:
                            continue
                        if len(k_str) >= 2 and v_str and len(k_str) <= 80:
                            extracted[k_str] = v_str
    except Exception as e:
        err_low = str(e).lower()
        if not api_url.lower().startswith("http://") and ("timed out" in err_low or isinstance(e, TimeoutError)):
            _supervisor_record_timeout(api_url, model_id, reason="timeout glosariusza")
        print(f"[!] Ostrzeżenie ekstraktora glosariusza: {e}")

    return extracted


def scan_book_for_glossary(
    pdf_path: str,
    glossary_path: str,
    target_lang_name: str,
    api_url: str,
    api_key: str,
    model_id: str,
    fallback_api_url: str = "",
    fallback_api_key: str = "",
    fallback_model_id: str = "",
    expert_chain: list[dict] | None = None,
    skip_pages: set[int] | None = None,
) -> dict[str, str]:
    existing = load_glossary_dict(glossary_path)
    parts = []

    if pdf_path.lower().endswith(".epub"):
        front_txt, back_txt = extract_epub_sample_text(pdf_path)
        if front_txt:
            parts.append("=== BOOK OPENING ===\n" + front_txt[:6000])
        if back_txt:
            parts.append("=== BOOK END / INDEX ===\n" + back_txt[:6000])
    else:
        try:
            reader = PdfReader(pdf_path)
        except Exception as e:
            print(f"[!] Błąd otwierania PDF do skanu glosariusza: {e}")
            return existing

        total = len(reader.pages)
        skip_set = {int(p) for p in (skip_pages or ()) if isinstance(p, (int, float)) or str(p).isdigit()}
        content_indices = [i for i in range(total) if (i + 1) not in skip_set]
        if not content_indices:
            content_indices = list(range(total))

        # Sample across beginning, middle and end of content pages (not just skipped TOC or first 3 pages)
        n_c = len(content_indices)
        if n_c <= 12:
            zone_specs = [
                ("BOOK START", content_indices[: max(1, n_c // 3)], 2600),
                ("BOOK MIDDLE", content_indices[max(1, n_c // 3) : max(2, (2 * n_c) // 3)], 2600),
                ("BOOK END", content_indices[max(2, (2 * n_c) // 3) :], 2600),
            ]
        else:
            mid = n_c // 2
            zone_specs = [
                ("BOOK START", content_indices[: min(10, n_c)], 2600),
                ("BOOK MIDDLE", content_indices[max(0, mid - 4) : min(n_c, mid + 4)], 2600),
                ("BOOK END", content_indices[max(0, n_c - 8) :], 2600),
            ]

        seen_z: set[int] = set()
        for lbl, idxs, char_cap in zone_specs:
            z_texts = []
            for p_idx in idxs:
                if p_idx in seen_z:
                    continue
                seen_z.add(p_idx)
                txt = (reader.pages[p_idx].extract_text() or "").strip()
                if txt and not is_index_text(txt):
                    z_texts.append(txt)
            if z_texts:
                parts.append(f"=== {lbl} ===\n" + "\n\n".join(z_texts)[:char_cap])

        back_index_pages = []
        if total > 20:
            for p_idx in range(max(20, total - 20), total):
                txt = (reader.pages[p_idx].extract_text() or "").strip()
                if txt and is_index_text(txt):
                    back_index_pages.append(txt)

        if back_index_pages:
            print(f"📖 Wykryto strony Indeksu ({len(back_index_pages)} str.) — używam ich do budowy glosariusza.")
            parts.append("=== BOOK INDEX ===\n" + "\n\n".join(back_index_pages)[:6000])

    sample = "\n\n".join(parts)
    if not sample.strip():
        print("[!] Brak tekstu do przeskanowania.")
        return existing

    candidates = list(expert_chain) if expert_chain else []
    if not candidates:
        candidates.append({"model_id": model_id, "api_url": api_url, "api_key": api_key})
        if fallback_api_url and fallback_model_id:
            candidates.append({"model_id": fallback_model_id, "api_url": fallback_api_url, "api_key": fallback_api_key or "local"})

    new_terms: dict[str, str] = {}
    for eng in _order_draft_chain_by_cooldown(candidates):
        if _is_google_translate_engine(eng) or not _has_valid_api_key(eng.get("api_url", ""), eng.get("api_key", ""), eng.get("model_id", "")):
            continue
        print(f"🔍 Analiza pojęć przez {eng['model_id']}...")
        new_terms = _call_llm_extract_terms(
            sample, target_lang_name, eng["api_url"], eng["api_key"], eng["model_id"],
            existing_keys=set(existing.keys()), max_new=45,
        )
        if new_terms:
            break

    added = 0
    existing_lower = {k.lower() for k in existing.keys()}
    for k, v in new_terms.items():
        if k.lower() not in existing_lower:
            existing[k] = v
            existing_lower.add(k.lower())
            added += 1

    if existing:
        save_glossary_dict(glossary_path, existing)
        print(f"✅ Glosariusz zaktualizowany: dodano {added} nowych pojęć (łącznie: {len(existing)}).")
        print(f"   Plik: {glossary_path}")
    else:
        print("⚠️ Nie udało się wykryć pojęć (serwer AI nie odpowiedział lub tekst nie zawiera nazw własnych). Pusty plik nie został zapisany.")
    return existing


def auto_update_glossary_from_text(
    accumulated_text: str,
    glossary_path: str,
    target_lang_name: str,
    expert_chain: list[dict],
):
    existing = load_glossary_dict(glossary_path)
    new_terms: dict[str, str] = {}
    for eng in _order_draft_chain_by_cooldown(expert_chain):
        if _is_google_translate_engine(eng) or not _has_valid_api_key(eng.get("api_url", ""), eng.get("api_key", ""), eng.get("model_id", "")):
            continue
        new_terms = _call_llm_extract_terms(
            accumulated_text, target_lang_name, eng["api_url"], eng["api_key"], eng["model_id"],
            existing_keys=set(existing.keys()), max_new=15,
        )
        if new_terms:
            break
    if not new_terms:
        return

    added = 0
    existing_lower = {k.lower() for k in existing.keys()}
    for k, v in new_terms.items():
        if k.lower() not in existing_lower:
            existing[k] = v
            existing_lower.add(k.lower())
            added += 1

    if added > 0:
        save_glossary_dict(glossary_path, existing)
        print(f"📖 Auto-aktualizacja glosariusza: dopisano {added} nowych pojęć (łącznie: {len(existing)}).")


