"""Pipeline stage: stage_prepare."""
from __future__ import annotations
import logging

from acx_core._compat_exports import *  # noqa: F401, F403

logger = logging.getLogger(__name__)


def run_stage_prepare(ctx: dict) -> None:
    ai_mode = ctx["ai_mode"]
    api_key = ctx["api_key"]
    api_url = ctx["api_url"]
    auto_glossary = ctx["auto_glossary"]
    auto_scan_glossary = ctx["auto_scan_glossary"]
    base_name = ctx["base_name"]
    chunk_size = ctx["chunk_size"]
    cloud_slots = ctx["cloud_slots"]
    cover_png = ctx["cover_png"]
    doctranslate_prompt_flag = ctx["doctranslate_prompt_flag"]
    e_key = ctx["e_key"]
    e_model = ctx["e_model"]
    e_url = ctx["e_url"]
    env_proofread_chain = ctx["env_proofread_chain"]
    epub_data = ctx["epub_data"]
    expert_chain = ctx["expert_chain"]
    gloss_ws = ctx["gloss_ws"]
    glossary_file = ctx["glossary_file"]
    images_dir = ctx["images_dir"]
    input_pdf = ctx["input_pdf"]
    is_epub = ctx["is_epub"]
    lang_upper = ctx["lang_upper"]
    local_engine = ctx["local_engine"]
    model_id = ctx["model_id"]
    output_dir = ctx["output_dir"]
    progress = ctx["progress"]
    progress_file = ctx["progress_file"]
    rebuild_only = ctx["rebuild_only"]
    start_page = ctx["start_page"]
    target_lang = ctx["target_lang"]
    target_lang_name = ctx["target_lang_name"]
    tee_err = ctx["tee_err"]
    tee_out = ctx["tee_out"]
    total_chunks = ctx["total_chunks"]
    total_pages = ctx["total_pages"]
    translate_title_enabled = ctx["translate_title_enabled"]
    translation_chain = ctx["translation_chain"]
    use_glossary = ctx["use_glossary"]
    version_db_path = ctx["version_db_path"]


    _bk_base = (
        re.sub(r'[\\/*?:"<>|]', "_", ctx.get("out_base_name") or base_name)
        if runtime.PROOFREAD_ONLY
        else (ctx.get("safe_base") or re.sub(r'[\\/*?:"<>|]', "_", base_name))
    )
    book_backup_dir = ctx.get("backup_target_override") or os.path.join(
        ctx.get("script_dir") or APP_DIR,
        "backup",
        f"{ctx.get('mode_prefix') or 'LO'}_{_bk_base}_{lang_upper}",
    )
    os.makedirs(book_backup_dir, exist_ok=True)
    audit_file = os.path.join(book_backup_dir, "audyt_stron.json")
    ctx["book_backup_dir"] = book_backup_dir
    ctx["audit_file"] = audit_file

    # v1.8.1 / PRO 6: wzrokowy audyt książki (pełny 4-etapowy lub szybki ~21 stron) — zapis w audyt_stron.json i progress.json
    if runtime.VISION_AUDIT and not runtime.PROOFREAD_ONLY:
        try:
            from acx_core.extractors.page_scan import load_page_audit_json, pages_with_images, save_page_audit_json, scan_all_pages
            from acx_core.extractors.vision_audit import (
                build_book_profile_from_audit,
                estimate_book_run as _estimate_book_run,
            )

            _profile = progress.get("book_profile") if isinstance(progress.get("book_profile"), dict) else {}
            _fresh_audit = False
            if is_epub:
                if not _profile or not os.path.isfile(audit_file):
                    _ep_scans = scan_all_pages(input_pdf, audit_file=audit_file, save_every=50)
                    if _ep_scans:
                        _profile = build_book_profile_from_audit(
                            total_pages=len(_ep_scans),
                            scan_pages=_ep_scans,
                            vision_pages={},
                            audit_mode="epub_scan",
                        )
                        _ad_ep = load_page_audit_json(audit_file)
                        _ad_ep["zakresy"] = _profile.get("zakresy") or []
                        save_page_audit_json(audit_file, _ad_ep)
                        progress["book_profile"] = _profile
                        save_progress(progress_file, progress)
            elif (
                not _profile
                or _profile.get("version") != _AUDIT_PROFILE_VERSION
                or _profile.get("audit_mode") == "scan_only"  # poprzednio Vision nie zadziałał — przy wznowieniu próbujemy jeszcze raz
            ):
                _a_chain = build_vision_engine_chain(
                    ai_mode, local_engine if ai_mode == "local" else None,
                    expert_chain, cloud_slots, env_proofread_chain or [])
                _a_chain.sort(key=lambda e: (0 if "gemini" in (e.get("model_id") or "").lower() else 1))
                _audit_mode = getattr(runtime, "VISION_AUDIT_MODE", "full")
                if (
                    total_pages > getattr(runtime, "VISION_AUDIT_LARGE_BOOK_PAGES", 800)
                    and "AQUARIUS_VISION_AUDIT_MODE" not in os.environ
                ):
                    if runtime.VISION_AUDIT_CONFIRM:
                        _ask_p = os.path.join(output_dir, f"{base_name}_{lang_upper}_audit_mode_answer.json")
                        try:
                            if os.path.exists(_ask_p):
                                os.remove(_ask_p)
                        except OSError:
                            pass
                        _ask_payload = {
                            "book": os.path.basename(input_pdf),
                            "total_pages": total_pages,
                            "answer": _ask_p,
                            "timeout": 30,
                        }
                        print("@@AUDIT_MODE_ASK:" + json.dumps(_ask_payload, ensure_ascii=False) + "@@", flush=True)
                        _t_ask = time.time() + 30
                        while time.time() < _t_ask:
                            if os.path.exists(_ask_p):
                                time.sleep(0.15)
                                try:
                                    with open(_ask_p, "r", encoding="utf-8") as _mf:
                                        _m_ans = json.load(_mf)
                                    if _m_ans.get("mode") in ("full", "fast"):
                                        _audit_mode = _m_ans["mode"]
                                except Exception:
                                    logger.debug("Nie udało się odczytać wyboru trybu audytu", exc_info=True)
                                try:
                                    os.remove(_ask_p)
                                except OSError:
                                    pass
                                break
                            time.sleep(0.4)
                    print(
                        f"   ℹ️ Duża książka ({total_pages} str. > {runtime.VISION_AUDIT_LARGE_BOOK_PAGES}) — wybrany tryb audytu: "
                        f"{'pełny (wszystkie strony)' if _audit_mode == 'full' else 'szybki (~21 stron)'}.",
                        flush=True,
                    )
                if _a_chain:
                    if _audit_mode == "fast":
                        print("🔍 Audyt Vision książki (tryb szybki): oglądam ok. 20 stron (okładka, spis, środek, koniec)…", flush=True)
                    else:
                        print(f"🔍 Pełny audyt książki ({total_pages} str.): szybki skan układu + arkusze Vision…", flush=True)
                    _profile = vision_book_audit(
                        input_pdf,
                        total_pages,
                        _a_chain,
                        audit_file=audit_file,
                        progress=progress,
                        progress_file=progress_file,
                        save_progress_fn=save_progress,
                        mode=_audit_mode,
                    )
                    if _profile:
                        _fresh_audit = True
                    else:
                        print("   ℹ️ Audyt Vision bez wyniku (żaden model z obrazem nie zwrócił opisu stron — szczegóły wyżej) — używam skanu stron bez AI.", flush=True)
                else:
                    print("ℹ️ Audyt Vision pominięty: brak modelu z obsługą obrazu (np. Gemini, Gemma 4) — wykonuję szybki skan układu bez AI.", flush=True)
                if not _profile:
                    _fallback_scans = scan_all_pages(input_pdf, audit_file=audit_file, save_every=50)
                    if _fallback_scans:
                        _profile = build_book_profile_from_audit(
                            total_pages=total_pages,
                            scan_pages=_fallback_scans,
                            vision_pages={},
                            audit_mode="scan_only",
                        )
                        _ad_fb = load_page_audit_json(audit_file)
                        _ad_fb["zakresy"] = _profile.get("zakresy") or []
                        save_page_audit_json(audit_file, _ad_fb)
            else:
                print("🔍 Audyt Vision: profil książki z poprzedniej sesji.", flush=True)
                if not os.path.isfile(audit_file):
                    _res_scans = scan_all_pages(input_pdf, audit_file=audit_file, save_every=50)
                    if _res_scans and not _profile.get("zakresy"):
                        _fb_prof = build_book_profile_from_audit(
                            total_pages=total_pages, scan_pages=_res_scans, vision_pages={}, audit_mode="scan_only"
                        )
                        _profile["zakresy"] = _fb_prof.get("zakresy") or []
                        _ad_rs = load_page_audit_json(audit_file)
                        _ad_rs["zakresy"] = _profile["zakresy"]
                        save_page_audit_json(audit_file, _ad_rs)
            if _profile and not is_epub:
                runtime.BOOK_KIND = _profile.get("kind") or "unknown"
                print(f"   📖 Rodzaj: {_AUDIT_KIND_PL.get(runtime.BOOK_KIND, runtime.BOOK_KIND)} | okładka: {'TAK' if _profile.get('has_cover') else 'NIE'}"
                      f" | wzory: {int(round(100 * float(_profile.get('formula_share') or 0)))}% stron treści"
                      f" | rysunki: {_profile.get('figures', 0)} | spis treści: str. {_profile.get('toc_pages') or '—'}"
                      f" | stopka redakcyjna: str. {_profile.get('imprint_pages') or '—'}"
                      f" | model: {_profile.get('engine') or '?'}", flush=True)
                if _profile.get("zakresy"):
                    _z_preview = "; ".join(z.get("label", "") for z in (_profile.get("zakresy") or [])[:6] if z.get("label"))
                    print(f"   🧭 Zakresy jednorodne ({len(_profile['zakresy'])}): {_z_preview}", flush=True)
                _est_draft = translation_chain[0] if translation_chain else None
                _est_pr = (
                    env_proofread_chain[0]
                    if env_proofread_chain
                    else (expert_chain[0] if (ai_mode in ("hybrid", "cloud") and expert_chain) else None)
                )
                _run_est = _estimate_book_run(
                    total_pages=total_pages,
                    chunk_size=chunk_size,
                    profile=_profile,
                    ai_mode=ai_mode,
                    run_profile=runtime.RUN_PROFILE,
                    draft_engine=_est_draft,
                    proofread_engine=_est_pr,
                )
                print(f"   ⏱️ Szacunek: {_run_est['summary']}", flush=True)
                # Zalecenia: klucz → opis do logu. Ustawienia tylko w bezpiecznym kierunku.
                _has_chunks = bool(progress.get("completed")) or any(
                    f.endswith(".html") and "_chunk_" in f and base_name.lower() in f.lower() for f in os.listdir(output_dir))
                _want_start = 1 if _profile.get("has_cover") else 0
                _recs: dict[str, str] = {}
                if not rebuild_only and not _has_chunks and total_pages > 1 and _want_start != start_page:
                    _recs["start_p2" if _want_start == 1 else "start_p1"] = (
                        "okładka na str. 1 — tłumaczenie od str. 2" if _want_start == 1 else "brak okładki — tłumaczenie od str. 1")
                if runtime.BOOK_KIND == "scientific" and not runtime.SCIENTIFIC_MODE:
                    _recs["scientific"] = "włączono tryb naukowy (wzory jako notacja matematyczna)"
                if runtime.NUMBER_TOC and _profile.get("chapter_numbering") == "word":
                    _recs["no_toc_numbers"] = "wyłączono numerowanie spisu (książka ma własne „Rozdział I, II…”)"
                if runtime.BOOK_KIND in ("scientific", "manual"):
                    _recs["careful_filters"] = "ostrożne filtry składu (bez usuwania podobnych zdań w obliczeniach i procedurach)"
                _env_img_tr = os.environ.get("AQUARIUS_TRANSLATE_IMAGE_LABELS", "").strip()
                # Skan bez AI ogląda KAŻDĄ stronę, więc obrazek w środku książki włącza AIOCR także przy szybkim lub nieudanym audycie Vision.
                _img_pages = pages_with_images(load_page_audit_json(audit_file))
                if _img_pages and int(_profile.get("figures") or 0) < 1:
                    print(f"   🖼️ Skan stron: obrazki na {len(_img_pages)} str. ({', '.join(map(str, _img_pages[:12]))}{'…' if len(_img_pages) > 12 else ''}) — przekażę je do AIOCR.", flush=True)
                if (_img_pages or int(_profile.get("figures") or 0) >= 1) and _env_img_tr != "0":
                    _recs["translate_image_labels"] = (
                        "włączono tłumaczenie napisów na ilustracjach ("
                        + ("RapidOCR" if runtime.IMAGE_OCR_ENGINE == "rapidocr" else "AIOCR / Vision")
                        + ", zasada „wszystko albo nic”)"
                    )
                _accepted: list[str] = list(_recs)
                _tool_overrides: dict[str, bool] = {}
                _prof_tools = dict(_profile.get("tools") or {})
                if not _fresh_audit and isinstance(_profile.get("tool_overrides"), dict):
                    _tool_overrides = {
                        str(k): bool(v)
                        for k, v in _profile["tool_overrides"].items()
                        if isinstance(v, bool)
                    }
                if not _fresh_audit and isinstance(_profile.get("accepted"), list):
                    _accepted = [k for k in _profile["accepted"] if k in _recs or k == "careful_filters"]
                    if "careful_filters" in _accepted and "careful_filters" not in _recs:
                        _recs["careful_filters"] = "ostrożne filtry składu (wybrane wcześniej)"
                    # v2.0: starsze profile zapisane przed dodaniem Fazy 2b nie mają jeszcze decyzji o ilustracjach —
                    # domyślnie włączamy bezpieczną nakładkę (próg >=85%, na --rebuild także działa).
                    if (
                        "translate_image_labels" in _recs
                        and "translate_image_labels" not in _accepted
                        and not _profile.get("image_labels_decided")
                    ):
                        _accepted.append("translate_image_labels")
                elif _fresh_audit and (_recs or _prof_tools) and runtime.VISION_AUDIT_CONFIRM and runtime.VISION_AUDIT_CONTROL == "manual":
                    _ans_path = os.path.join(output_dir, f"{base_name}_{lang_upper}_profile_answer.json")
                    try:
                        if os.path.exists(_ans_path):
                            os.remove(_ans_path)
                    except Exception:  # intentionally silent: cleanup of stale answer file
                        pass
                    _preview_start = _want_start if ("start_p2" in _recs or "start_p1" in _recs) else start_page
                    _preview_cpr = {
                        _ci: (_pi + 1, min(_pi + chunk_size, total_pages))
                        for _ci, _pi in enumerate(range(_preview_start, total_pages, chunk_size), start=1)
                    }
                    _preview_toc = progress.get("toc_translated") or []
                    if not _preview_toc and not is_epub:
                        try:
                            _preview_toc = _extract_pdfium_toc(input_pdf) or _extract_pypdf_toc(input_pdf) or []
                        except Exception:
                            _preview_toc = []
                    _preview_plan_stages: list[dict] = []
                    try:
                        from acx_core.shared.book_plan import build_book_plan as _build_preview_plan

                        _p_plan = _build_preview_plan(
                            book_profile=_profile,
                            page_audit=load_page_audit_json(audit_file),
                            recs=list(_recs),
                            toc_meta=_preview_toc,
                            chunk_page_ranges=_preview_cpr,
                            book_title=base_name,
                        )
                        _preview_plan_stages = [
                            {
                                "id": s["id"],
                                "title": s["title"],
                                "recipe": s.get("recipe_text", ""),
                                "tools_text": s.get("tools_text", ""),
                            }
                            for s in (_p_plan.get("stages") or [])
                        ]
                    except Exception:
                        logger.debug("Nie udało się zbudować podglądu planu do okna profilu", exc_info=True)

                    _msg = {k: _profile.get(k) for k in ("kind", "has_cover", "formula_share", "figures", "toc_pages",
                                                         "imprint_pages", "engine", "scanned_pages", "two_column_pages")}
                    _msg.update({
                        "recs": list(_recs),
                        "tools": _prof_tools,
                        "control_mode": runtime.VISION_AUDIT_CONTROL,
                        "answer": _ans_path,
                        "timeout": runtime.VISION_AUDIT_CONFIRM_TIMEOUT,
                        "book": os.path.basename(input_pdf),
                        "estimate": _run_est["summary"],
                        "audit_estimate": _profile.get("audit_time_estimate") or "",
                        "ranges": [z.get("label", "") for z in (_profile.get("zakresy") or []) if z.get("label")],
                        "range_recommendations": list(_profile.get("range_recommendations") or []),
                        "plan_stages": _preview_plan_stages,
                    })
                    print("@@BOOK_PROFILE:" + json.dumps(_msg, ensure_ascii=False) + "@@", flush=True)
                    print(f"   ⏳ [Tryb MANUAL] Czekam na wybór narzędzi w oknie Profilu książki (maks. {runtime.VISION_AUDIT_CONFIRM_TIMEOUT} s; "
                          "potem stosuję zalecenia)…", flush=True)
                    _t_end = time.time() + runtime.VISION_AUDIT_CONFIRM_TIMEOUT
                    while time.time() < _t_end:
                        if os.path.exists(_ans_path):
                            time.sleep(0.2)
                            try:
                                with open(_ans_path, "r", encoding="utf-8") as _af:
                                    _ans = json.load(_af)
                                if str(_ans.get("mode") or "").lower() == "auto":
                                    runtime.VISION_AUDIT_CONTROL = "auto"
                                    _accepted = list(_recs)
                                    _tool_overrides = {}
                                    print("   🤖 Przełączono na tryb AUTO — stosuję autonomiczny plan narzędzi Audytu Vision.", flush=True)
                                else:
                                    _accepted = [k for k in (_ans.get("accept") or []) if k in _recs]
                                    if isinstance(_ans.get("tools"), dict):
                                        _tool_overrides = {
                                            str(tk): bool(tv)
                                            for tk, tv in _ans["tools"].items()
                                            if isinstance(tv, bool)
                                        }
                                    print("   ✅ Profil książki i ręczny wybór narzędzi (MANUAL) potwierdzone w oknie programu.", flush=True)
                            except Exception:
                                logger.debug("Failed to read book profile answer file", exc_info=True)
                            try:
                                os.remove(_ans_path)
                            except Exception:  # intentionally silent: cleanup of answer file
                                pass
                            break
                        time.sleep(0.5)
                    else:
                        print("   ⏱️ Brak odpowiedzi — stosuję autonomiczne zalecenia audytu.", flush=True)
                elif _fresh_audit and _prof_tools:
                    _t_on = ", ".join(_prof_tools.get("tools_on") or []) or "standard"
                    _t_off = ", ".join(_prof_tools.get("tools_off") or []) or "—"
                    print(
                        f"   🤖 Audyt Vision [AUTO]: autonomicznie dobrano narzędzia planu (ON: {_t_on} | OFF: {_t_off}).",
                        flush=True,
                    )
                if _fresh_audit:
                    _profile["accepted"] = _accepted
                    _profile["tool_overrides"] = _tool_overrides
                    if "translate_image_labels" in _recs:
                        _profile["image_labels_decided"] = True
                    progress["book_profile"] = _profile
                    save_progress(progress_file, progress)
                _eff_tools = dict(_prof_tools)
                _eff_tools.update(_tool_overrides)
                if "vector_crop" in _eff_tools:
                    runtime.VECTOR_CROP_ENABLED = bool(_eff_tools["vector_crop"])
                if "skip_dense_charts" in _eff_tools:
                    runtime.SKIP_DENSE_CHARTS = bool(_eff_tools["skip_dense_charts"])
                if "aiocr_labels" in _tool_overrides:
                    if _tool_overrides["aiocr_labels"] and "translate_image_labels" not in _accepted and "translate_image_labels" in _recs:
                        _accepted.append("translate_image_labels")
                    elif not _tool_overrides["aiocr_labels"] and "translate_image_labels" in _accepted:
                        _accepted = [k for k in _accepted if k != "translate_image_labels"]
                _chg: list[str] = []
                if "start_p2" in _accepted or "start_p1" in _accepted:
                    start_page = _want_start
                    total_chunks = math.ceil((total_pages - start_page) / chunk_size) if total_pages > start_page else 1
                if "scientific" in _accepted:
                    runtime.SCIENTIFIC_MODE = True; runtime.sync_runtime_clients()
                if "no_toc_numbers" in _accepted:
                    runtime.NUMBER_TOC = False
                if "careful_filters" in _accepted:
                    runtime.CAREFUL_FILTERS = True
                if "translate_image_labels" in _accepted:
                    runtime.TRANSLATE_IMAGE_LABELS = True
                elif "translate_image_labels" in _recs:
                    runtime.TRANSLATE_IMAGE_LABELS = False  # odznaczone w oknie „Profil książki”
                _chg = [_recs[k] for k in _accepted if k in _recs]
                for _k in _recs:
                    if _k not in _accepted:
                        print(f"   ↩️ Audyt: pominięto na życzenie — {_recs[_k]}.", flush=True)
                for _c in _chg:
                    print(f"   ⚙️ Audyt: {_c}.", flush=True)
                if int(_profile.get("scanned_pages") or 0) >= max(2, int(_profile.get("body_pages_seen") or 0) // 2):
                    print("   ⚠️ Audyt: większość stron to skan bez warstwy tekstu — jakość zależy od OCR/Vision.", flush=True)
                if int(_profile.get("two_column_pages") or 0) >= 2:
                    print("   ℹ️ Audyt: układ dwukolumnowy na części stron.", flush=True)
        except Exception as e_aud:
            print(f"[!] Ostrzeżenie: audyt Vision pominięty: {e_aud}", flush=True)

    # v1.8.1: zapisane paczki muszą mieć tę samą stronę startową — inaczej strony paczek się przesuwają
    if not is_epub and not runtime.PROOFREAD_ONLY:
        _sp_saved = progress.get("start_page")
        _has_done = bool(progress.get("completed"))
        if isinstance(_sp_saved, int) and _has_done and _sp_saved != start_page and 0 <= _sp_saved < total_pages:
            print(f"⚠️ Zapisane paczki zaczynają się od str. {_sp_saved + 1}, a obecne ustawienie — od str. {start_page + 1}. "
                  f"Używam zapisanej strony, żeby paczki nie przesunęły się względem oryginału "
                  f"(nowy podział: zresetuj paczki w Analizatorze).", flush=True)
            start_page = _sp_saved
            total_chunks = math.ceil((total_pages - start_page) / chunk_size) if total_pages > start_page else 1
        if progress.get("start_page") != start_page:
            progress["start_page"] = start_page
            try:
                save_progress(progress_file, progress)
            except Exception as err:
                logger.warning("Nie udało się zapisać pliku postępu (progress.json): %s", err)

    # Paczki przetłumaczone, zanim program umiał odczytać liczby zapisane jako obrazki, wracają do tłumaczenia (tylko one)
    if not is_epub and not runtime.PROOFREAD_ONLY and (not rebuild_only or runtime.REBUILD_HEAL):
        from acx_core.extractors.inline_images import set_aside_chunks

        _again = set_aside_chunks(progress, output_dir, f"{base_name}_{lang_upper}",
                                  (ctx.get("inline_text_info") or {}).get("replaced_pages") or [], start_page, chunk_size,
                                  aside_dir=os.path.join(book_backup_dir, "przed_poprawka"))
        if _again:
            print(f"🔁 Liczby odczytane z obrazków: ponownie tłumaczę tylko paczki {_again} ({len(_again)} z {total_chunks}).", flush=True)
        save_progress(progress_file, progress)

    # Lokalny CPU (grafiki, okładka, żywe paginy) startuje w tle równolegle ze skanowaniem AI
    def _prep_pdf_assets():
        rh_local = detect_running_headers(input_pdf)
        p_map: dict[int, list[str]] = {}
        if progress.get("images_extracted") and int(progress.get("images_v") or 0) < 3 and os.path.exists(images_dir):
            from acx_core.extractors.inline_images import saved_images_are_stale

            if progress.get("retranslate_pending") or not progress.get("images_v") and saved_images_are_stale(input_pdf, progress.get("page_images_map") or {}):
                print("🖼️ Zapisane grafiki pochodzą ze starszej wersji (część odwrócona) — wyodrębniam je ponownie z oryginału.")
                for _dir in (images_dir, os.path.join(images_dir, "_orig_img")):
                    for _fn in os.listdir(_dir) if os.path.isdir(_dir) else []:
                        if re.match(r"^strona_\d+_", _fn):
                            os.remove(os.path.join(_dir, _fn))
                with _PROGRESS_LOCK:
                    for _k in ("images_extracted", "vector_figs_v1", "page_images_map", "translated_images", "aiocr_images", "aiocr_progress"):
                        progress.pop(_k, None)
        if progress.get("images_extracted") and os.path.exists(images_dir):
            raw_map = progress.get("page_images_map", {})
            p_map = {int(k): v for k, v in raw_map.items()}
            img_cnt = sum(len(v) for v in p_map.values())
            print(f"✓ Grafiki już wyodrębnione wcześniej ({img_cnt} szt.). Pomijam skanowanie PDF.")
        else:
            print(f"Wyodrębnianie grafik do folderu: {images_dir}...")
            img_cnt, p_map = extract_pdf_images(input_pdf, images_dir)
            print(f"Zapisano {img_cnt} grafik.")
            with _PROGRESS_LOCK:
                progress["images_extracted"] = True
                progress["images_v"] = 3 if progress.get("inline_text_v") else 2  # 3 = without the numbers now kept in the text
                progress["page_images_map"] = {str(k): v for k, v in p_map.items()}
            save_progress(progress_file, progress)
        # v1.7.9zp: rysunki wektorowe (także dla książek, których grafiki wyodrębniono wcześniej);
        # wygaszane na czystych skanach tekstu i książkach bez wykresów wg Matrycy Narzędzi Audytu Vision
        if not is_epub and not progress.get("vector_figs_v1") and runtime.VECTOR_CROP_ENABLED:
            try:
                n_vf = extract_vector_figures(input_pdf, images_dir, p_map)
                if n_vf:
                    print(f"🖼️ Rysunki wektorowe (wykresy, schematy z LaTeX-a/PDF): {n_vf} szt. — wycięte z oryginału.")
                with _PROGRESS_LOCK:
                    progress["vector_figs_v1"] = True
                    progress["page_images_map"] = {str(k): v for k, v in p_map.items()}
                save_progress(progress_file, progress)
            except Exception as e_vf:
                print(f"[!] Rysunki wektorowe pominięte: {e_vf}")

        if start_page == 1:
            if os.path.exists(cover_png):
                print("✓ Okładka już wyodrębniona wcześniej. Pomijam.")
            else:
                print("Wyodrębniam pierwszą stronę jako okładkę...")
                try:
                    pdf_doc = pdfium.PdfDocument(input_pdf)
                    bitmap = pdf_doc[0].render(scale=300 / 72)
                    bitmap.to_pil().save(cover_png, format="PNG")
                    pdf_doc.close()
                except Exception as e:
                    print(f"[!] Ostrzeżenie okładki ({e}).")
        return rh_local, p_map

    assets_executor = ThreadPoolExecutor(max_workers=1) if not is_epub else None
    assets_future = assets_executor.submit(_prep_pdf_assets) if assets_executor else None

    if use_glossary and auto_scan_glossary and not os.path.exists(glossary_file):
        print("🔍 Auto-skanowanie glosariusza dla nowej książki...")
        _bp_gloss = progress.get("book_profile") or {}
        _gloss_skip: set[int] = set()
        for _k_sp in ("toc_pages", "imprint_pages"):
            for _p_sp in (_bp_gloss.get(_k_sp) or []):
                try:
                    _gloss_skip.add(int(_p_sp))
                except Exception:
                    pass
        if _bp_gloss.get("has_cover"):
            _gloss_skip.add(1)
        scan_book_for_glossary(
            input_pdf, glossary_file, target_lang_name, e_url, e_key, e_model,
            fallback_api_url=api_url, fallback_api_key=api_key, fallback_model_id=model_id,
            expert_chain=expert_chain,
            skip_pages=_gloss_skip or None,
        )

    if use_glossary:
        g_count = len(load_glossary_dict(glossary_file))
        flag_info = "natywny EPUB" if is_epub else (doctranslate_prompt_flag if doctranslate_prompt_flag else "Plan B + TOC")
        print(f"Glosariusz:        ✅ Aktywny ({g_count} pojęć | auto-aktualizacja: {'TAK' if auto_glossary else 'NIE'} | tryb: {flag_info})")
    else:
        print("Glosariusz:        Wyłączony")
    print(f"Ukończonych paczek z poprzednich sesji: {len(progress.get('completed', {}))}/{total_chunks}")
    # v1.7.9c: Szybka przebudowa nie może po cichu tłumaczyć książki od nowa
    _done_n = len(progress.get("completed", {}) or {})
    if rebuild_only and total_chunks and _done_n < math.ceil(total_chunks * 0.5):
        print(f"❌ ZATRZYMANO Szybką przebudowę: gotowych paczek tylko {_done_n} z {total_chunks}.")
        print("   To nie jest przebudowa, tylko tłumaczenie od nowa (zużyłoby czas i limity). Sprawdź, czy wskazany backup")
        print("   należy do tej książki, albo uruchom zwykłe tłumaczenie / kontynuację z backupu.")
        sys.stdout = tee_out.terminal
        sys.stderr = tee_err.terminal
        tee_out.close()
        tee_err.close()
        sys.exit(1)
    if rebuild_only and runtime.REBUILD_HEAL:
        _comp_keys = {str(k) for k in (progress.get("completed", {}) or {})}
        _missing = [n for n in range(1, (total_chunks or 0) + 1) if str(n) not in _comp_keys]
        print(f"🔁 Do dotłumaczenia: {_missing if _missing else 'brak'} | do naprawy: paczki krytyczne wskazane przez Bramkę Jakości (etap 4.5).")
        # gotowe paczki z backupu nie idą ponownie do korekty — tylko nowe
        _pr_map = progress.setdefault("proofread", {})
        for _k in _comp_keys:
            _pr_map[_k] = True
    print("💡 Wskazówka: Wciśnij Ctrl+C w dowolnym momencie, aby bezpiecznie zapauzować i zapisać postęp.")

    initial_glossary = load_glossary_dict(glossary_file) if use_glossary else {}

    emit_progress(6, t_log("log_stage_toc_title"))
    translated_book_title = progress.get("translated_title", "").strip()
    need_title_tr = translate_title_enabled and not translated_book_title

    def _task_title():
        src_title = extract_source_book_title(input_pdf, epub_data["title"] if epub_data else "")
        title_gloss = format_glossary_prompt(filter_glossary_for_text(initial_glossary, src_title)) if initial_glossary else ""
        tr_t = translate_book_title(src_title, target_lang, target_lang_name, expert_chain, title_gloss)
        if tr_t:
            with _PROGRESS_LOCK:
                progress["translated_title"] = tr_t
            save_progress(progress_file, progress)
            print(f"🏷️ Przetłumaczony tytuł: {tr_t}")
        return tr_t

    def _task_toc():
        return extract_and_translate_toc(
            input_pdf, progress, progress_file, target_lang, target_lang_name, expert_chain, initial_glossary,
            preextracted_toc=epub_data["raw_toc"] if epub_data else None,
            allow_llm=(not rebuild_only) or runtime.REBUILD_TRANSLATE_TOC,
        )

    is_exp_local = bool(expert_chain) and expert_chain[0]["api_url"].lower().startswith("http://")
    if need_title_tr and not is_exp_local:
        with ThreadPoolExecutor(max_workers=2) as start_ex:
            fut_title = start_ex.submit(_task_title)
            fut_toc = start_ex.submit(_task_toc)
            translated_book_title = fut_title.result() or ""
            toc_translated = fut_toc.result()
    else:
        if need_title_tr:
            translated_book_title = _task_title() or ""
        toc_translated = _task_toc()

    emit_progress(9, "...")
    running_headers: set[str] = set()
    skipped_toc_pages: set[int] = set()
    page_images_map: dict[int, list[str]] = {}
    print(
        f"🎛️ Parametry AI: kreatywność (temperature)={runtime.AI_TEMPERATURE:.2f} | "
        f"myślenie (Reasoning)={'WYŁĄCZONE ⚡' if runtime.DISABLE_REASONING else 'DOMYŚLNE 🧠'} | "
        f"streaming SSE={'AKTYWNY 📡' if runtime.USE_STREAMING else 'OFF'} (timeout ciszy: {runtime.CLOUD_STREAM_IDLE_TIMEOUT} s)"
    )
    if runtime.RUN_PROFILE == "eco":
        print("🌱 Profil: EKO — bez myślenia, bez AI-glosariusza i AI-podpisów obrazów, 1 przebieg Auto-Naprawy; "
              f"przy blokadzie Google czekam do ~{sum(_GT_LONG_WAITS) // 60} min przed płatną chmurą.", flush=True)
    elif runtime.RUN_PROFILE == "premium":
        print(f"💎 Profil: PREMIUM — {runtime.QUALITY_GATE_MAX_PASSES} przebiegi Auto-Naprawy Bramki Jakości, "
              "bez długiego czekania na Google (chmura od razu).", flush=True)
    else:
        print("⚖️ Profil: STANDARD — Twoje ustawienia bez zmian.", flush=True)
    if runtime.NUMBER_TOC and toc_translated:
        book_title_refs = [
            translated_book_title,
            base_name,
            extract_source_book_title(input_pdf, epub_data["title"] if epub_data else ""),
        ]
        orig_nums = {}
        if not is_epub:
            try:
                orig_nums = detect_original_chapter_numbers(input_pdf, toc_translated)
            except Exception:
                orig_nums = {}
        toc_translated = apply_toc_numbering(toc_translated, book_titles=book_title_refs, orig_numbers=orig_nums)
        runtime._TOC_NUMBERS_FROM_ORIGINAL = bool(orig_nums)
        if orig_nums:
            print(f"🔢 Numerowanie spisu treści: z ORYGINAŁU ({len(orig_nums)} numerów rozdziałów, wpisy bez numeru w oryginale — bez numeru).")
        else:
            print(f"🔢 Numerowanie spisu treści: AKTYWNE ({len(toc_translated)} pozycji — spójne w spisie i rozdziałach).")
    if is_epub:
        print(f"✓ EPUB przygotowany: {epub_data['img_count']} grafik w {images_dir}.")
    else:
        _t_assets = time.time()
        if assets_future is not None:
            print("⏳ Analiza żywych pagin i rozmieszczenia grafik w PDF…", flush=True)
            running_headers, page_images_map = assets_future.result()
            print(f"   ✓ gotowe ({time.time() - _t_assets:.0f} s)", flush=True)
        if assets_executor is not None:
            assets_executor.shutdown(wait=False)
        if not runtime.FIX_STRIP_HEADERS:
            running_headers = set()
            skipped_toc_pages = set()
        else:
            if running_headers:
                print(f"🧹 Wykryto {len(running_headers)} powtarzających się żywych pagin PDF (zostaną usunięte z treści).")
            if toc_translated:
                toc_title_list = [item[3] if len(item) > 3 else item[1] for item in toc_translated] + [item[1] for item in toc_translated]
                _t_tocp = time.time()
                print(f"⏳ Szukam stron drukowanego spisu treści ({len(toc_translated)} tytułów)…", flush=True)
                skipped_toc_pages = detect_printed_toc_pages(input_pdf, running_headers, toc_titles=toc_title_list)
                print(f"   ✓ gotowe ({time.time() - _t_tocp:.0f} s)", flush=True)
                # v1.7.9b: strony spisu treści znalezione już na etapie „TOC + Tytuł” (zapisane w progress.json);
                # dla książek przetłumaczonych wcześniej (brak wpisu) — szybkie skanowanie bez LLM
                if "text_toc_pages" not in progress:
                    try:
                        extract_text_toc_via_llm(input_pdf, [], pages_only=True)
                        progress["text_toc_pages"] = sorted(_toc_extract._TEXT_TOC_PAGES)
                        save_progress(progress_file, progress)
                    except Exception:
                        logger.debug("Failed to detect text TOC pages", exc_info=True)
                try:
                    _txt_toc_p = {int(x) for x in (progress.get("text_toc_pages") or []) if int(x) > 0}
                except Exception:
                    _txt_toc_p = set()
                if _txt_toc_p - set(skipped_toc_pages):
                    skipped_toc_pages = set(skipped_toc_pages) | _txt_toc_p
                if skipped_toc_pages:
                    print(f"✂️ Strony oryginalnego Spisu treści ({sorted(skipped_toc_pages)}) zostaną pominięte — zastąpi je klikalny Spis treści.")

    html_files = {}
    chunk_page_ranges = {}
    chunk_pdfs = []
    pages_since_glossary_update = 0
    glossary_buffer_text = []
    proofread_mode = os.environ.get("AQUARIUS_PROOFREAD_MODE", "off").strip().lower()
    proofread_chain: list[dict] = []
    if rebuild_only and runtime.REBUILD_HEAL:
        print("🔁 Tryb --rebuild + „Dotłumacz i napraw”: brakujące paczki zostaną przetłumaczone (z korektą),")
        print("   a Bramka Jakości (etap 4.5) naprawi przez AI paczki krytyczne. Pozostałe paczki — z backupu, bez zmian.")
    if rebuild_only and not runtime.REBUILD_HEAL:
        proofread_chain = []
        print("🔧 Tryb --rebuild: składanie gotowych paczek HTML z cache/backup (bez ponownego tłumaczenia i korekty).")
        print(
            f"   Filtry naprawcze: duplikaty={'ON' if runtime.FIX_DEDUPE else 'OFF'} | "
            f"TOC={'ON' if runtime.FIX_TOC else 'OFF'} | pseudowzory={'ON' if runtime.FIX_SPURIOUS_LATEX else 'OFF'} | "
            f"czyste grafiki={'ON' if not runtime.SHOW_IMAGE_DEBUG_CAPTIONS else 'OFF'} | "
            f"paginy/stary TOC={'ON' if runtime.FIX_STRIP_HEADERS else 'OFF'} | "
            f"tłumacz TOC AI={'ON' if runtime.REBUILD_TRANSLATE_TOC else 'OFF'}"
        )
        pass  
    elif env_proofread_chain is not None:
        proofread_chain = [e for e in env_proofread_chain if not _is_google_translate_engine(e)]
    elif proofread_mode in ("local", "cloud"):
        if proofread_mode == "local":
            proofread_chain = [{"name": "Local", "model_id": model_id, "api_url": api_url, "api_key": api_key or "local"}]
        else:
            cloud_candidates = [
                eng for eng in (expert_chain + cloud_slots)
                if not _is_google_translate_engine(eng) and not eng["api_url"].lower().startswith("http://")
            ]
            proofread_chain = _dedupe_engines(cloud_candidates)
            if not proofread_chain:
                proofread_chain = _dedupe_engines([eng for eng in expert_chain if not _is_google_translate_engine(eng)])

    # v1.7.9zq: łańcuch Vision do stron ze wzorami (Gemini i inne modele z obrazem — najpierw chmura, lokalny tylko w trybie lokalnym)
    try:
        _fv = build_vision_engine_chain(ai_mode, local_engine if ai_mode == "local" else None,
                                        expert_chain, cloud_slots, proofread_chain)
        _fv.sort(key=lambda e: (0 if "gemini" in (e.get("model_id") or "").lower() else 1))
        _FORMULA_VISION_CHAIN[:] = _fv
    except Exception:
        _FORMULA_VISION_CHAIN[:] = []
    local_parallel_gpu = os.environ.get("AQUARIUS_LOCAL_PARALLEL_GPU", "0").strip() == "1"
    include_local_worker = os.environ.get("AQUARIUS_PR_INCLUDE_LOCAL", "0").strip() == "1"
    tr_first_url = translation_chain[0]["api_url"].strip().rstrip("/").lower() if translation_chain else ""

    pr_worker_engines: list[dict] = []
    seen_worker_hosts: set[tuple[str, str]] = set()
    for eng_i, eng in enumerate(proofread_chain):
        if _is_google_translate_engine(eng):
            continue
        if not _has_valid_api_key(eng.get("api_url", ""), eng.get("api_key", ""), eng.get("model_id", "")):
            continue
        u_norm = eng["api_url"].strip().rstrip("/").lower()
        is_loc_eng = u_norm.startswith("http://")
        if is_loc_eng:
            if not runtime.PROOFREAD_ONLY and u_norm == tr_first_url and not local_parallel_gpu:
                continue
            if eng_i > 0 and not include_local_worker:
                continue
        parsed_host = urllib.parse.urlparse(u_norm).netloc.lower() or u_norm
        w_key = (parsed_host, (eng.get("api_key") or "").strip())
        if w_key in seen_worker_hosts:
            continue
        seen_worker_hosts.add(w_key)
        pr_worker_engines.append(eng)
        if len(pr_worker_engines) >= 6:
            break

    only_local_pdf = (
        len(pr_worker_engines) == 1
        and pr_worker_engines[0]["api_url"].strip().lower().startswith("http://")
        and runtime.PROOFREAD_ONLY
        and not is_epub
        and not local_parallel_gpu
    )
    use_parallel_proofread = bool(pr_worker_engines) and not only_local_pdf

    hot_reloader = TerminologyHotReloader(
        book_glossary_path=glossary_file,
        shared_glossary_json=gloss_ws["shared_glossary_json"],
        rules_file=gloss_ws["rules_file"],
        prompt_template_file=gloss_ws["prompt_template_file"],
        use_glossary=use_glossary,
    )
    version_store = TerminologyVersionStore(version_db_path)
    guardian_engine = (
        find_local_guardian_engine(
            translation_chain, expert_chain, proofread_chain,
            fallback_url=api_url, fallback_key=api_key, fallback_model=model_id,
        )
        if (runtime.TERM_GUARDIAN_ENABLED and use_glossary and auto_glossary and not rebuild_only and not runtime.PROOFREAD_ONLY)
        else None
    )
    if runtime.TERM_GUARDIAN_ENABLED and use_glossary and not auto_glossary and not rebuild_only and not runtime.PROOFREAD_ONLY:
        print("ℹ️ Nadzorca Terminologiczny: wyłączony, bo auto-aktualizacja glosariusza jest wyłączona (szkic nie czeka na lokalny model).")
    init_bundle = hot_reloader.check_and_reload(silent=True)
    print(
        f"🔥 Hot-Reload terminologii: AKTYWNY ({init_bundle['bundle_version']} | "
        f"watchdog={'TAK' if hot_reloader._observer else 'mtime'} | "
        f"rules.txt={'OK' if init_bundle['rules_text'] else 'brak'} | "
        f"prompt_template={'OK' if init_bundle['prompt_template'] else 'domyślny'})"
    )
    if guardian_engine:
        print(f"🛡️  Nadzorca Terminologiczny: AKTYWNY ({guardian_engine['model_id']} @ {guardian_engine['api_url']}) — skanuje paczki w tle (szkic na niego nie czeka).")
    print(f"🗄️  Historia wersji (SQLite): {os.path.basename(version_db_path)}")

    # PRO 6 (Podetap 3B): Reżyser — plan etapowy książki (plan_ksiazki_etapy.md + plan_ksiazki.json w backupie książki)
    plan_md_path = os.path.join(book_backup_dir, "plan_ksiazki_etapy.md")
    plan_json_path = os.path.join(book_backup_dir, "plan_ksiazki.json")
    book_plan = None
    chunk_stage_notes: dict[int, str] = {}
    if not runtime.PROOFREAD_ONLY:
        try:
            from acx_core.extractors.page_scan import load_page_audit_json
            from acx_core.shared.book_plan import (
                build_book_plan,
                get_chunk_translator_notes,
                load_book_plan_pair,
                save_book_plan_pair,
                update_stage_status,
            )

            if is_epub and epub_data:
                _plan_cpr = {idx_e: (idx_e, idx_e) for idx_e in range(1, len(epub_data["chunks"]) + 1)}
            else:
                _plan_cpr = {
                    idx_p: (p_off + 1, min(p_off + chunk_size, total_pages))
                    for idx_p, p_off in enumerate(range(start_page, total_pages, chunk_size), start=1)
                }
            chunk_page_ranges.update(_plan_cpr)

            existing_plan = load_book_plan_pair(plan_md_path, plan_json_path)
            if existing_plan and int(existing_plan.get("total_chunks") or 0) == len(_plan_cpr):
                book_plan = existing_plan
                _cur_title = (translated_book_title or "").strip()
                if _cur_title and book_plan.get("book_title") != _cur_title:
                    book_plan["book_title"] = _cur_title
                    save_book_plan_pair(book_plan, plan_md_path, plan_json_path)
                print(f"🎬 Reżyser: wczytano istniejący plan książki ({os.path.basename(plan_md_path)} — statusy zachowane).", flush=True)
            else:
                _prof_for_plan = dict(progress.get("book_profile") or {})
                if not _prof_for_plan.get("figures") and page_images_map:
                    _prof_for_plan["figures"] = sum(len(v) for v in page_images_map.values())
                _imgs_audit = None
                if (
                    runtime.TRANSLATE_IMAGE_LABELS
                    and getattr(runtime, "IMAGE_OCR_ENGINE", "aiocr") == "aiocr"
                    and os.path.isdir(images_dir)
                ):
                    try:
                        from acx_core.builders.aiocr_adapter import audit_book_images_aiocr, collect_referenced_images

                        _all_imgs = [os.path.join(images_dir, fn) for fn in collect_referenced_images(None, images_dir)]
                        if _all_imgs:
                            _ia_res = audit_book_images_aiocr(
                                _all_imgs,
                                aiocr_dir=getattr(runtime, "AIOCR_DIR", ""),
                                app_dir=ctx.get("script_dir"),
                            )
                            if _ia_res.get("ok"):
                                _imgs_audit = _ia_res
                    except Exception:
                        logger.debug("Szybki audyt obrazków AIOCR do planu pominięty", exc_info=True)

                _acc_recs = list(_prof_for_plan.get("accepted") or [])
                if runtime.SCIENTIFIC_MODE and "scientific" not in _acc_recs:
                    _acc_recs.append("scientific")
                if runtime.CAREFUL_FILTERS and "careful_filters" not in _acc_recs:
                    _acc_recs.append("careful_filters")
                if runtime.TRANSLATE_IMAGE_LABELS and "translate_image_labels" not in _acc_recs:
                    _acc_recs.append("translate_image_labels")

                book_plan = build_book_plan(
                    book_profile=_prof_for_plan,
                    page_audit=load_page_audit_json(audit_file),
                    recs=_acc_recs,
                    toc_meta=toc_translated,
                    chunk_page_ranges=_plan_cpr,
                    images_audit=_imgs_audit,
                    book_title=translated_book_title or base_name,
                )
                save_book_plan_pair(book_plan, plan_md_path, plan_json_path)
                print(
                    f"🎬 Reżyser: utworzono plan etapowy książki ({len(book_plan.get('stages') or [])} etapów) → {plan_md_path}",
                    flush=True,
                )

            if book_plan is not None:
                _img_total = sum(len(v) for v in page_images_map.values()) if not is_epub else int((epub_data or {}).get("img_count") or 0)
                update_stage_status(
                    book_plan,
                    "1",
                    "x",
                    result_line=f"spis: {len(toc_translated or [])} poz. | glosariusz: {len(initial_glossary)} pojęć | grafiki: {_img_total} | paczki: {len(_plan_cpr)}",
                    md_path=plan_md_path,
                    json_path=plan_json_path,
                )
                chunk_stage_notes = get_chunk_translator_notes(book_plan)
        except Exception as e_plan:
            print(f"[!] Ostrzeżenie Reżysera: nie udało się przygotować planu książki: {e_plan}", flush=True)

    ctx["book_plan"] = book_plan
    ctx["book_plan_json_path"] = plan_json_path
    ctx["book_plan_md_path"] = plan_md_path
    ctx["chunk_page_ranges"] = chunk_page_ranges
    ctx["chunk_stage_notes"] = chunk_stage_notes
    ctx["chunk_pdfs"] = chunk_pdfs
    ctx["glossary_buffer_text"] = glossary_buffer_text
    ctx["guardian_engine"] = guardian_engine
    ctx["hot_reloader"] = hot_reloader
    ctx["html_files"] = html_files
    ctx["initial_glossary"] = initial_glossary
    ctx["local_parallel_gpu"] = local_parallel_gpu
    ctx["page_images_map"] = page_images_map
    ctx["pages_since_glossary_update"] = pages_since_glossary_update
    ctx["pr_worker_engines"] = pr_worker_engines
    ctx["proofread_chain"] = proofread_chain
    ctx["proofread_mode"] = proofread_mode
    ctx["running_headers"] = running_headers
    ctx["skipped_toc_pages"] = skipped_toc_pages
    ctx["start_page"] = start_page
    ctx["toc_translated"] = toc_translated
    ctx["total_chunks"] = total_chunks
    ctx["translated_book_title"] = translated_book_title
    ctx["use_parallel_proofread"] = use_parallel_proofread
    ctx["version_store"] = version_store
