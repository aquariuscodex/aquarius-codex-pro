"""Pipeline stage: stage_translate."""
from __future__ import annotations
import logging

from acx_core._compat_exports import *  # noqa: F401, F403

logger = logging.getLogger(__name__)


def run_stage_translate(ctx: dict) -> None:
    ai_mode = ctx["ai_mode"]
    auto_glossary = ctx["auto_glossary"]
    base_name = ctx["base_name"]
    chunk_page_ranges = ctx["chunk_page_ranges"]
    chunk_pdfs = ctx["chunk_pdfs"]
    chunk_size = ctx["chunk_size"]
    chunk_stage_notes = ctx.get("chunk_stage_notes") or {}
    book_plan = ctx.get("book_plan")
    plan_md_path = ctx.get("book_plan_md_path") or ""
    plan_json_path = ctx.get("book_plan_json_path") or ""
    book_backup_dir = ctx.get("book_backup_dir") or ""
    doctranslate_exe = ctx["doctranslate_exe"]
    doctranslate_prompt_flag = ctx["doctranslate_prompt_flag"]
    doctranslate_temp_flag = ctx["doctranslate_temp_flag"]
    doctranslate_thinking_args = ctx["doctranslate_thinking_args"]
    epub_data = ctx["epub_data"]
    expert_chain = ctx["expert_chain"]
    glossary_buffer_text = ctx["glossary_buffer_text"]
    glossary_file = ctx["glossary_file"]
    guardian_engine = ctx["guardian_engine"]
    hot_reloader = ctx["hot_reloader"]
    html_files = ctx["html_files"]
    input_pdf = ctx["input_pdf"]
    is_epub = ctx["is_epub"]
    lang_upper = ctx["lang_upper"]
    local_parallel_gpu = ctx["local_parallel_gpu"]
    mode_prefix = ctx["mode_prefix"]
    out_base_name = ctx["out_base_name"]
    output_dir = ctx["output_dir"]
    pages_since_glossary_update = ctx["pages_since_glossary_update"]
    pr_worker_engines = ctx["pr_worker_engines"]
    progress = ctx["progress"]
    progress_file = ctx["progress_file"]
    proofread_chain = ctx["proofread_chain"]
    reader = ctx["reader"]
    rebuild_only = ctx["rebuild_only"]
    running_headers = ctx["running_headers"]
    skipped_toc_pages = ctx["skipped_toc_pages"]
    start_page = ctx["start_page"]
    target_lang = ctx["target_lang"]
    target_lang_name = ctx["target_lang_name"]
    tee_err = ctx["tee_err"]
    tee_out = ctx["tee_out"]
    toc_translated = ctx["toc_translated"]
    total_chunks = ctx["total_chunks"]
    total_pages = ctx["total_pages"]
    translate_title_enabled = ctx["translate_title_enabled"]
    translated_book_title = ctx["translated_book_title"]
    translation_chain = ctx["translation_chain"]
    use_glossary = ctx["use_glossary"]
    use_parallel_proofread = ctx["use_parallel_proofread"]
    version_store = ctx["version_store"]

    _PIPELINE_LOCK = threading.Lock()
    _LOCAL_GPU_LOCK = threading.Lock()
    _LOCAL_DRAFT_BUSY = threading.Event()  # v1.7.9w: model lokalny robi szkic → korekta czeka (bez dwóch zadań naraz)
    pr_queue: queue.Queue = queue.Queue()
    pr_stop_event = threading.Event()
    pr_done_set: set[int] = set()
    pr_threads: list[threading.Thread] = []

    def _emit_pipeline_progress(log_line: bool = True):
        with _PIPELINE_LOCK:
            d_cnt = len(html_files)
            p_cnt = len(pr_done_set)
        if use_parallel_proofread:
            print_progress_status(d_cnt, total_chunks, pr_done=p_cnt, log_line=log_line)
        else:
            print_progress_status(d_cnt, total_chunks, log_line=log_line)

    def _enqueue_for_proofread(idx_c: int, h_path: str, is_stub: bool = False, draft_eng: dict | None = None):
        if not use_parallel_proofread:
            return
        with _PROGRESS_LOCK:
            already_pr = bool(progress.setdefault("proofread", {}).get(str(idx_c)))
        if already_pr or is_stub:
            if is_stub and not already_pr:
                with _PROGRESS_LOCK:
                    progress.setdefault("proofread", {})[str(idx_c)] = True
                save_progress(progress_file, progress)
            with _PIPELINE_LOCK:
                pr_done_set.add(idx_c)
            return
        if not runtime.PROOFREAD_ONLY and draft_eng is not None and not _is_google_translate_engine(draft_eng):
            _d_sig = _eng_sig(draft_eng.get("api_url", ""), draft_eng.get("model_id", ""))
            if _should_skip_same_local_proofread(_d_sig, proofread_chain):
                print("  ⏭️ Pomijam Korektę AI — szkic wykonał już ten sam model lokalny (oszczędność czasu GPU).", flush=True)
                with _PROGRESS_LOCK:
                    progress.setdefault("proofread", {})[str(idx_c)] = True
                save_progress(progress_file, progress)
                with _PIPELINE_LOCK:
                    pr_done_set.add(idx_c)
                return
        with _PIPELINE_LOCK:
            pr_done_set.discard(idx_c)
        pr_queue.put((idx_c, h_path))

    if use_parallel_proofread:
        workers_desc = " + ".join(f"[{e['name']}:{e['model_id']}]" for e in pr_worker_engines)
        print(f"⚡ Potok równoległy AKTYWNY ({len(pr_worker_engines)} równoległe silniki Korekty AI): {workers_desc}")

        def _make_proofread_worker(w_idx: int, w_eng: dict):
            w_sig = (w_eng["api_url"].strip().rstrip("/").lower(), w_eng["model_id"].strip().lower())
            worker_chain = [w_eng] + [
                e for e in proofread_chain
                if (e["api_url"].strip().rstrip("/").lower(), e["model_id"].strip().lower()) != w_sig
            ]
            w_tag = f"W{w_idx}:{w_eng['name']}"

            def _proofread_worker():
                while True:
                    item = pr_queue.get()
                    if item is None:
                        pr_queue.task_done()
                        break
                    if pr_stop_event.is_set():
                        pr_queue.task_done()
                        continue
                    idx_c, h_path = item
                    try:
                        if runtime.LOCAL_GT_DRAFT and w_eng["api_url"].strip().lower().startswith("http://"):
                            while _LOCAL_DRAFT_BUSY.is_set() and not pr_stop_event.is_set():
                                time.sleep(2.0)
                        print(f"\n[🎓 Korekta równoległa {idx_c}/{total_chunks} | {w_tag}] Start dla gotowej paczki...")
                        src_chunk_txt = ""
                        if not runtime.PROOFREAD_ONLY:
                            try:
                                if is_epub and epub_data and 1 <= idx_c <= len(epub_data["chunks"]):
                                    src_chunk_txt = epub_data["chunks"][idx_c - 1]
                                elif not is_epub and idx_c in chunk_page_ranges:
                                    ps, pe = chunk_page_ranges[idx_c]
                                    src_chunk_txt = extract_pages_raw_text(
                                        input_pdf, ps, pe,
                                        skip_pages=skipped_toc_pages, running_headers=running_headers,
                                    )
                                    # Scanned PDFs have no embedded text layer for pypdf, but Docling already OCR'd
                                    # the chunk into its markdown cache — reuse it so proofreading runs bilingually.
                                    if len((src_chunk_txt or "").strip()) < 40:
                                        _c_pdf = os.path.join(output_dir, f"{base_name}_{lang_upper}_chunk_{idx_c}.pdf")
                                        for _sfx in (".docling_sci_cache.md", ".docling_cache.md"):
                                            _cand_md = _c_pdf + _sfx
                                            if os.path.isfile(_cand_md) and os.path.getsize(_cand_md) > 40:
                                                with open(_cand_md, "r", encoding="utf-8", errors="replace") as _fmd:
                                                    _md_src = re.sub(r"<!--\s*image\s*-->", "", _fmd.read()).strip()
                                                if len(_md_src) >= 40:
                                                    src_chunk_txt = _md_src
                                                    break
                            except Exception:
                                src_chunk_txt = ""

                        pr_bundle = hot_reloader.check_and_reload()
                        matched_pr: dict[str, str] = {}
                        g_prompt = ""
                        if use_glossary:
                            live_g = pr_bundle["glossary_dict"]
                            if live_g:
                                try:
                                    match_basis = src_chunk_txt
                                    if not match_basis:
                                        with open(h_path, "r", encoding="utf-8") as fg:
                                            match_basis = fg.read()
                                    matched_pr = filter_glossary_for_text(live_g, match_basis)
                                    g_prompt = format_glossary_prompt(matched_pr)
                                    if matched_pr:
                                        print(f"  📖 Glosariusz (korekta {idx_c}, {pr_bundle['bundle_version']}): przekazano {len(matched_pr)} pojęć.")
                                except Exception:
                                    logger.debug("Failed to build glossary prompt for proofreading", exc_info=True)

                        h_prompt = ""
                        if use_glossary:
                            try:
                                live_entries = pr_bundle["entries"]
                                with open(h_path, "r", encoding="utf-8") as fg_h:
                                    draft_basis = fg_h.read()
                                h_prompt = format_human_corrections_prompt(live_entries, (src_chunk_txt or "") + "\n" + draft_basis)
                                if h_prompt:
                                    print(f"  ✍️ Korekta człowieka (paczka {idx_c}): przekazano priorytetowe poprawki do Nauczyciela AI.")
                            except Exception:
                                logger.debug("Failed to build human corrections prompt", exc_info=True)

                        pr_expected_headings = []
                        if toc_translated and idx_c in chunk_page_ranges:
                            ps, pe = chunk_page_ranges[idx_c]
                            pr_expected_headings = [it[1] for it in toc_translated if ps <= it[2] <= pe]

                        pr_used_models: list[str] = []
                        if proofread_html_chunk(
                            h_path,
                            target_lang_name,
                            worker_chain,
                            glossary_prompt=g_prompt,
                            source_text=src_chunk_txt,
                            expected_headings=pr_expected_headings,
                            human_corrections_prompt=h_prompt,
                            local_gpu_lock=(None if local_parallel_gpu else _LOCAL_GPU_LOCK),
                            rules_text=pr_bundle["rules_text"],
                            prompt_template=pr_bundle["prompt_template"],
                            glossary_path=glossary_file if use_glossary else "",
                            used_model_out=pr_used_models,
                        ):
                            used_m = pr_used_models[-1] if pr_used_models else w_eng["model_id"]
                            version_store.record(idx_c, "proofread", used_m, pr_bundle, matched_pr)
                            with _PROGRESS_LOCK:
                                progress.setdefault("proofread", {})[str(idx_c)] = True
                                progress.setdefault("chunk_versions", {})[str(idx_c)] = pr_bundle["bundle_version"]
                            save_progress(progress_file, progress)
                            print(f"  ✓ [🎓 Korekta {idx_c}/{total_chunks} | {w_tag}] Paczka {idx_c} poprawiona ({pr_bundle['bundle_version']}).")
                        else:
                            print(f"  ⚠ [🎓 Korekta {idx_c}/{total_chunks} | {w_tag}] Zachowano oryginalne tłumaczenie paczki {idx_c}.")
                    except Exception as e:
                        print(f"  [!] Błąd wątku korekty ({w_tag}) dla paczki {idx_c}: {e}")
                    finally:
                        with _PIPELINE_LOCK:
                            pr_done_set.add(idx_c)
                        _emit_pipeline_progress(log_line=True)
                        pr_queue.task_done()

            return _proofread_worker

        for w_idx, w_eng in enumerate(pr_worker_engines, start=1):
            t_w = threading.Thread(target=_make_proofread_worker(w_idx, w_eng), daemon=True)
            t_w.start()
            pr_threads.append(t_w)

    try:
        _split_banner_printed = [False]

        def _translate_chunk_subset(_only_chunks: set[int] | None = None) -> None:
            nonlocal pages_since_glossary_update, glossary_buffer_text, total_chunks
            if is_epub:
                for idx_chunk, epub_md in enumerate(epub_data["chunks"], start=1):
                    chunk_prefix = f"{'PR_' if runtime.PROOFREAD_ONLY else ''}{base_name}_{lang_upper}_chunk_{idx_chunk}"
                    chunk_page_ranges[idx_chunk] = (idx_chunk, idx_chunk)
                    if _only_chunks is not None and idx_chunk not in _only_chunks:
                        continue

                    completed = progress.get("completed", {})
                    if str(idx_chunk) in completed and os.path.exists(completed[str(idx_chunk)]):
                        print(f"[Paczka EPUB {idx_chunk}/{total_chunks}] ✓ Już gotowe (z cache). Pomijam.")
                        html_files[idx_chunk] = completed[str(idx_chunk)]
                        _enqueue_for_proofread(idx_chunk, completed[str(idx_chunk)])
                        _emit_pipeline_progress()
                        continue

                    out_chunk_html = os.path.join(output_dir, f"{chunk_prefix}.html")
                    if os.path.exists(out_chunk_html):
                        is_loop, reason = has_repetition_loop(out_chunk_html)
                        if is_loop:
                            print(f"[Paczka EPUB {idx_chunk}/{total_chunks}] ⚠ Pętla w cache ({reason}). Tłumaczę od nowa.")
                            os.remove(out_chunk_html)
                        else:
                            print(f"[Paczka EPUB {idx_chunk}/{total_chunks}] ✓ Znaleziono na dysku. Pomijam.")
                            html_files[idx_chunk] = out_chunk_html
                            completed[str(idx_chunk)] = out_chunk_html
                            progress["completed"] = completed
                            save_progress(progress_file, progress)
                            _enqueue_for_proofread(idx_chunk, out_chunk_html)
                            _emit_pipeline_progress()
                            continue
                    if runtime.PROOFREAD_ONLY:
                        print(f"\n[Paczka EPUB {idx_chunk}/{total_chunks}] Przygotowanie tekstu do korekty ({len(epub_md)} zn., {lang_upper})...")
                        if prepare_epub_chunk_html_no_translate(epub_md, out_chunk_html, base_name):
                            html_files[idx_chunk] = out_chunk_html
                            completed[str(idx_chunk)] = out_chunk_html
                            progress["completed"] = completed
                            save_progress(progress_file, progress)
                            _enqueue_for_proofread(idx_chunk, out_chunk_html)
                            _emit_pipeline_progress()
                        else:
                            if idx_chunk not in progress.get("failed", []):
                                progress.setdefault("failed", []).append(idx_chunk)
                            save_progress(progress_file, progress)
                        continue

                    ep_bundle = hot_reloader.check_and_reload()
                    if guardian_engine and use_glossary and epub_md:
                        # v1.7.9b: w tle — nowe pojęcia dostaną kolejne paczki i korekta (Hot-Reload)
                        _GUARDIAN_ASYNC.submit(
                            run_local_terminology_guardian,
                            epub_md, idx_chunk, target_lang_name, guardian_engine,
                            glossary_file, dict(ep_bundle["glossary_dict"]), ep_bundle["rules_text"],
                            local_gpu_lock=(None if local_parallel_gpu else _LOCAL_GPU_LOCK),
                        )

                    prompt_parts = []
                    if runtime.SCIENTIFIC_MODE:
                        prompt_parts.append(SCIENTIFIC_DRAFT_PROMPT)
                    rules_p = format_rules_prompt(ep_bundle["rules_text"])
                    if rules_p:
                        prompt_parts.append(rules_p)
                    matched_terms: dict[str, str] = {}
                    if use_glossary:
                        live_glossary = ep_bundle["glossary_dict"]
                        matched_terms = filter_glossary_for_text(live_glossary, epub_md)
                        g_prompt = format_glossary_prompt(matched_terms)
                        if g_prompt:
                            prompt_parts.append(g_prompt)
                            print(f"  📖 Glosariusz ({ep_bundle['bundle_version']}): dopasowano {len(matched_terms)} pojęć dla tej paczki.")
                    if toc_translated:
                        expected_headings = [item[1] for item in toc_translated if item[2] == idx_chunk]
                        if expected_headings:
                            prompt_parts.append("Use these exact chapter/section headings where they appear: " + " | ".join(expected_headings) + ".")
                    if chunk_stage_notes.get(idx_chunk):
                        prompt_parts.append(f"[Director stage note: {chunk_stage_notes[idx_chunk]}]")
                    chunk_extra_prompt = " ".join(prompt_parts).strip()

                    print(f"\n[Paczka EPUB {idx_chunk}/{total_chunks}] Tłumaczenie ({len(epub_md)} znaków, {lang_upper})...")
                    success = False
                    attempts_made = 0
                    err_log: list[str] = []

                    ep_chain = _order_draft_chain_by_cooldown(translation_chain)
                    for eng_idx, eng in enumerate(ep_chain):
                        is_gt = _is_google_translate_engine(eng)
                        if not is_gt and not _has_valid_api_key(eng["api_url"], eng["api_key"], eng.get("model_id", "")):
                            continue
                        if not is_gt:
                            _cd_ep = _is_engine_cooling(eng["api_url"], eng["model_id"])
                            if _cd_ep > 0 and any(
                                _is_google_translate_engine(o)
                                or (_has_valid_api_key(o["api_url"], o["api_key"], o.get("model_id", ""))
                                    and _is_engine_cooling(o["api_url"], o["model_id"]) <= 0)
                                for o in ep_chain[eng_idx + 1:]
                            ):
                                print(
                                    f"  ⏭️ Pomijam [{eng['name']}] ({eng['model_id']}) — w cooldownie Nadzorcy jeszcze {max(1, int(_cd_ep // 60) + 1)} min.",
                                    flush=True,
                                )
                                continue
                        if eng_idx > 0:
                            print(t_log(
                                "log_switch_engine",
                                slot_name=eng["name"],
                                model=eng["model_id"],
                                url=eng["api_url"],
                                reason=(err_log[-1] if err_log else "previous engine failed"),
                            ))
                        for attempt in range(1, 3):
                            attempts_made += 1
                            print(f"  → [{eng['name']}] Próba {attempt}/2...")
                            if translate_epub_chunk_llm(
                                epub_md, target_lang, target_lang_name, eng["api_url"], eng["api_key"], eng["model_id"],
                                out_chunk_html, base_name, extra_prompt=chunk_extra_prompt,
                                last_error_out=err_log, use_google_free=is_gt,
                            ):
                                if _draft_is_runaway(out_chunk_html, epub_md, eng, err_log, target_lang=target_lang):
                                    continue
                                is_loop, reason = has_repetition_loop(out_chunk_html, source_text=epub_md, is_google_translate=is_gt)
                                if is_loop:
                                    print(f"  ⚠ Wykryto zapętlenie modelu ({reason})! Ponawiam próbę.")
                                    err_log.append(f"loop: {reason}")
                                    os.remove(out_chunk_html)
                                    continue
                                html_files[idx_chunk] = out_chunk_html
                                completed[str(idx_chunk)] = out_chunk_html
                                progress["completed"] = completed
                                if not is_gt:
                                    progress.setdefault("draft_engine", {})[str(idx_chunk)] = [eng["api_url"], eng["model_id"]]
                                if idx_chunk in progress.get("failed", []):
                                    progress["failed"].remove(idx_chunk)
                                version_store.record(idx_chunk, "draft", eng["model_id"], ep_bundle, matched_terms)
                                progress.setdefault("chunk_versions", {})[str(idx_chunk)] = ep_bundle["bundle_version"]
                                save_progress(progress_file, progress)
                                print(f"  ✓ Sukces: {os.path.basename(out_chunk_html)} ({ep_bundle['bundle_version']})")
                                _enqueue_for_proofread(idx_chunk, out_chunk_html, draft_eng=eng)
                                _emit_pipeline_progress()
                                success = True
                                break
                            # Jeśli silnik właśnie trafił na cooldown/czarną listę albo GT jest w cooldownie — nie powtarzaj 2. próby
                            if is_gt and _gt_cooldown_remaining() > 0:
                                break
                            if not is_gt and (
                                _is_engine_cooling(eng["api_url"], eng["model_id"]) > 0
                                or not _has_valid_api_key(eng["api_url"], eng["api_key"], eng.get("model_id", ""))
                            ):
                                break
                            time.sleep(3)
                        if success:
                            break

                    if not success:
                        if idx_chunk not in progress.get("failed", []):
                            progress.setdefault("failed", []).append(idx_chunk)
                        save_progress(progress_file, progress)
                        emit_attempt_warning(
                            attempts=attempts_made,
                            context=f"EPUB {idx_chunk}/{total_chunks}",
                            done=len(progress.get("completed", {})),
                            total=total_chunks,
                            reason=(err_log[-1] if err_log else "no response"),
                        )

                    if ai_mode == "cloud" and idx_chunk < total_chunks:
                        time.sleep(2)

                    if use_glossary and auto_glossary:
                        pages_since_glossary_update += chunk_size
                        glossary_buffer_text.append(epub_md[:2500])
                        if pages_since_glossary_update >= 25:
                            auto_update_glossary_from_text(
                                "\n\n".join(glossary_buffer_text),
                                glossary_file, target_lang_name, expert_chain,
                            )
                            pages_since_glossary_update = 0
                            glossary_buffer_text = []
            else:
                if not _split_banner_printed[0]:
                    print(f"Podział co {chunk_size} stron, od strony {start_page + 1}...")
                    _split_banner_printed[0] = True
                for idx_chunk, i in enumerate(range(start_page, total_pages, chunk_size), start=1):
                    chunk_prefix = f"{'PR_' if runtime.PROOFREAD_ONLY else ''}{base_name}_{lang_upper}_chunk_{idx_chunk}"
                    end_page = min(i + chunk_size, total_pages)
                    chunk_page_ranges[idx_chunk] = (i + 1, end_page)
                    if _only_chunks is not None and idx_chunk not in _only_chunks:
                        continue

                    completed = progress.get("completed", {})
                    if str(idx_chunk) in completed:
                        cached_path = completed[str(idx_chunk)]
                        # v1.7.9c: zapętlony szkic z wcześniejszej sesji (Calculus #11/#22) — tłumaczymy paczkę od nowa
                        if (
                            os.path.exists(cached_path) and not rebuild_only and not runtime.PROOFREAD_ONLY
                            and not cached_path.endswith("_toc_skipped.html")
                        ):
                            try:
                                _src_cached = extract_pages_raw_text(
                                    input_pdf, i + 1, end_page, skip_pages=skipped_toc_pages, running_headers=running_headers,
                                )
                                if _draft_is_runaway(cached_path, _src_cached, {"name": f"paczka {idx_chunk} z cache"}, [], target_lang=target_lang):
                                    completed.pop(str(idx_chunk), None)
                                    progress["completed"] = completed
                                    progress.setdefault("proofread", {}).pop(str(idx_chunk), None)
                                    save_progress(progress_file, progress)
                                    print(f"[Paczka {idx_chunk}/{total_chunks}] ⚠ Zapętlony szkic z poprzedniej sesji — tłumaczę paczkę od nowa.")
                            except Exception:
                                logger.debug("Failed to check cached draft for runaway output", exc_info=True)
                    if str(idx_chunk) in completed:
                        cached_path = completed[str(idx_chunk)]
                        if os.path.exists(cached_path):
                            print(f"[Paczka {idx_chunk}/{total_chunks}] ✓ Już gotowe (z cache). Pomijam.")
                            html_files[idx_chunk] = cached_path
                            _enqueue_for_proofread(idx_chunk, cached_path, is_stub=cached_path.endswith("_toc_skipped.html"))
                            _emit_pipeline_progress()
                            continue
                        else:
                            print(f"[Paczka {idx_chunk}/{total_chunks}] ⚠ Plik w progress.json nie istnieje. Tłumaczę od nowa.")

                    found_html = find_chunk_html(output_dir, chunk_prefix)
                    if found_html:
                        is_loop, reason = has_repetition_loop(found_html)
                        if is_loop:
                            print(f"[Paczka {idx_chunk}/{total_chunks}] ⚠ Znaleziono w cache plik z pętlą ({reason}). Usuwam i tłumaczę od nowa.")
                            os.remove(found_html)
                        else:
                            print(f"[Paczka {idx_chunk}/{total_chunks}] ✓ Znaleziono plik na dysku. Pomijam.")
                            html_files[idx_chunk] = found_html
                            completed[str(idx_chunk)] = found_html
                            progress["completed"] = completed
                            if idx_chunk in progress.get("failed", []):
                                progress["failed"].remove(idx_chunk)
                            save_progress(progress_file, progress)
                            _enqueue_for_proofread(idx_chunk, found_html, is_stub=found_html.endswith("_toc_skipped.html"))
                            _emit_pipeline_progress()
                            continue

                    # v1.7.9zc: zwykła Szybka przebudowa nie tłumaczy brakujących paczek (bez AI i kosztów)
                    if rebuild_only and not runtime.REBUILD_HEAL:
                        print(f"[Paczka {idx_chunk}/{total_chunks}] ⏭ Brak w backupie — pomijam (włącz „🔁 Dotłumacz i napraw”, aby ją przetłumaczyć).")
                        if idx_chunk not in progress.setdefault("failed", []):
                            progress["failed"].append(idx_chunk)
                        continue

                    pages_to_add = [j for j in range(i, end_page) if (j + 1) not in skipped_toc_pages]
                    if not pages_to_add:
                        stub_html = os.path.join(output_dir, f"{chunk_prefix}_toc_skipped.html")
                        with open(stub_html, "w", encoding="utf-8") as f_stub:
                            f_stub.write("<!DOCTYPE html><html><head><meta charset='UTF-8'></head><body></body></html>")
                        html_files[idx_chunk] = stub_html
                        completed[str(idx_chunk)] = stub_html
                        progress["completed"] = completed
                        save_progress(progress_file, progress)
                        print(f"[Paczka {idx_chunk}/{total_chunks}] ✂️ Pominięto oryginalny Spis treści (str. {i + 1}-{end_page}).")
                        _enqueue_for_proofread(idx_chunk, stub_html, is_stub=True)
                        _emit_pipeline_progress()
                        continue

                    chunk_pdf = os.path.join(output_dir, f"{chunk_prefix}.pdf")
                    chunk_pdfs.append(chunk_pdf)
                    if not (_docling_prefetch_pending(chunk_pdf) and os.path.exists(chunk_pdf)):
                        write_clean_pdf_slice(reader, pages_to_add, chunk_pdf)
                    # v1.7.9b: przygotuj w tle Doclinga dla NASTĘPNEJ paczki (tylko gdy szkic robi Google Translate i etap używa Doclinga)
                    if (
                        not runtime.PROOFREAD_ONLY
                        and not runtime.STAGE_VISION_DIRECT_LATEX
                        and translation_chain
                        and _is_google_translate_engine(translation_chain[0])
                        and i + chunk_size < total_pages
                    ):
                        try:
                            n_idx = idx_chunk + 1
                            n_prefix = f"{base_name}_{lang_upper}_chunk_{n_idx}"
                            n_pdf = os.path.join(output_dir, f"{n_prefix}.pdf")
                            n_end = min(i + 2 * chunk_size, total_pages)
                            n_pages = [j for j in range(i + chunk_size, n_end) if (j + 1) not in skipped_toc_pages]
                            if (
                                n_pages and str(n_idx) not in completed and not find_chunk_html(output_dir, n_prefix)
                                and not _docling_prefetch_pending(n_pdf)
                            ):
                                write_clean_pdf_slice(reader, n_pages, n_pdf)
                                _docling_prefetch(n_pdf, doctranslate_exe)
                        except Exception:
                            logger.debug("Failed to prefetch next chunk for Docling", exc_info=True)
                    if runtime.PROOFREAD_ONLY:
                        print(f"\n[Paczka {idx_chunk}/{total_chunks}] Ekstrakcja tekstu do korekty (str. {i + 1}-{end_page}, {lang_upper})...")
                        pr_chunk_html = os.path.join(output_dir, f"{chunk_prefix}_extracted.html")
                        if local_parallel_gpu:
                            pr_ext_ok = prepare_pdf_chunk_html_no_translate(
                                input_pdf, i + 1, end_page, chunk_pdf, doctranslate_exe, pr_chunk_html,
                                skip_pages=skipped_toc_pages, running_headers=running_headers,
                            )
                        else:
                            with _LOCAL_GPU_LOCK:
                                pr_ext_ok = prepare_pdf_chunk_html_no_translate(
                                    input_pdf, i + 1, end_page, chunk_pdf, doctranslate_exe, pr_chunk_html,
                                    skip_pages=skipped_toc_pages, running_headers=running_headers,
                                )
                            time.sleep(0.05)
                        if pr_ext_ok:
                            html_files[idx_chunk] = pr_chunk_html
                            completed[str(idx_chunk)] = pr_chunk_html
                            progress["completed"] = completed
                            save_progress(progress_file, progress)
                            _enqueue_for_proofread(idx_chunk, pr_chunk_html)
                            _emit_pipeline_progress()
                        else:
                            if idx_chunk not in progress.get("failed", []):
                                progress.setdefault("failed", []).append(idx_chunk)
                            save_progress(progress_file, progress)
                        continue

                    pdf_bundle = hot_reloader.check_and_reload()
                    chunk_raw_text = (
                        extract_pages_raw_text(
                            input_pdf, i + 1, end_page,
                            skip_pages=skipped_toc_pages, running_headers=running_headers,
                        )
                        if (use_glossary or pdf_bundle["rules_text"])
                        else ""
                    )
                    if guardian_engine and use_glossary and chunk_raw_text:
                        # v1.7.9b: w tle — nowe pojęcia dostaną kolejne paczki i korekta (Hot-Reload)
                        _GUARDIAN_ASYNC.submit(
                            run_local_terminology_guardian,
                            chunk_raw_text, idx_chunk, target_lang_name, guardian_engine,
                            glossary_file, dict(pdf_bundle["glossary_dict"]), pdf_bundle["rules_text"],
                            local_gpu_lock=(None if local_parallel_gpu else _LOCAL_GPU_LOCK),
                        )

                    prompt_parts = []
                    if runtime.SCIENTIFIC_MODE:
                        prompt_parts.append(SCIENTIFIC_DRAFT_PROMPT)
                    rules_p = format_rules_prompt(pdf_bundle["rules_text"])
                    if rules_p:
                        prompt_parts.append(rules_p)

                    matched_terms: dict[str, str] = {}
                    if use_glossary:
                        live_glossary = pdf_bundle["glossary_dict"]
                        matched_terms = filter_glossary_for_text(live_glossary, chunk_raw_text)
                        g_prompt = format_glossary_prompt(matched_terms)
                        if g_prompt:
                            prompt_parts.append(g_prompt)
                            print(f"  📖 Glosariusz ({pdf_bundle['bundle_version']}): dopasowano {len(matched_terms)} pojęć dla tej paczki.")

                    if toc_translated:
                        expected_headings = [
                            item[1] for item in toc_translated
                            if (i + 1) <= item[2] <= end_page
                        ]
                        if expected_headings:
                            h_list = " | ".join(expected_headings)
                            prompt_parts.append(f"Use these exact chapter/section headings in order where they appear: {h_list}.")
                    if chunk_stage_notes.get(idx_chunk):
                        prompt_parts.append(f"[Director stage note: {chunk_stage_notes[idx_chunk]}]")

                    chunk_extra_prompt = " ".join(prompt_parts).strip()

                    print(f"\n[Paczka {idx_chunk}/{total_chunks}] Przetwarzanie stron {i + 1}-{end_page} ({lang_upper})...")

                    success = False
                    attempts_made = 0
                    err_log: list[str] = []

                    # v1.7.9b/1.7.10: respektujemy cooldown Nadzorcy dla silników chmurowych w łańcuchu Draft
                    run_chain = _order_draft_chain_by_cooldown(translation_chain)
                    gt_eng_ref = next((e for e in translation_chain if _is_google_translate_engine(e)), None)
                    gt_long_wait_done = False
                    eng_idx = -1
                    while eng_idx + 1 < len(run_chain):
                        _LOCAL_DRAFT_BUSY.clear()
                        if success:
                            break
                        eng_idx += 1
                        eng = run_chain[eng_idx]
                        is_gt = _is_google_translate_engine(eng)
                        if not is_gt and _is_engine_cooling(eng["api_url"], eng["model_id"]) > 0:
                            _cd_pdf = _is_engine_cooling(eng["api_url"], eng["model_id"])
                            if any(
                                _is_google_translate_engine(o)
                                or (_has_valid_api_key(o["api_url"], o["api_key"], o.get("model_id", ""))
                                    and _is_engine_cooling(o["api_url"], o["model_id"]) <= 0)
                                for o in run_chain[eng_idx + 1:]
                            ):
                                print(
                                    f"  ⏭️ Pomijam [{eng['name']}] ({eng['model_id']}) — w cooldownie Nadzorcy jeszcze {max(1, int(_cd_pdf // 60) + 1)} min.",
                                    flush=True,
                                )
                                continue
                        if (
                            not is_gt and gt_eng_ref is not None and _GT_STATE["blocked"]
                            and not eng["api_url"].lower().startswith("http://")
                            and not _GT_STATE["force_long_wait"]
                            and runtime.RUN_PROFILE != "premium"
                        ):
                            if not gt_long_wait_done:
                                gt_long_wait_done = True
                                _GT_STATE["force_long_wait"] = True
                                print("⏳ Google Translate zablokowany, a model lokalny nie dał rady — czekam na Google "
                                      f"(do ~{sum(_GT_LONG_WAITS) // 60} min) zamiast zużywać tokeny płatnego modelu...", flush=True)
                                run_chain.insert(eng_idx, gt_eng_ref)
                                eng = gt_eng_ref
                                is_gt = True
                        # v1.7.9w: Tylko lokalny + szkic GT — przy blokadzie Google karta najpierw kończy korektę gotowych
                        # szkiców (szkic czeka i co 5 min próbuje Google); model lokalny tłumaczy sam, gdy kolejka pusta.
                        if (
                            runtime.LOCAL_GT_DRAFT and not is_gt and gt_eng_ref is not None and _GT_STATE["blocked"]
                            and eng["api_url"].lower().startswith("http://") and use_parallel_proofread
                            and pr_queue.unfinished_tasks > 0 and not pr_stop_event.is_set()
                        ):
                            print(f"⏸ Google zablokowany — model lokalny kończy korektę ({pr_queue.unfinished_tasks} paczek w kolejce); "
                                  "szkic czeka na Google (próba co 5 min)...", flush=True)
                            _w_end = time.time() + 300
                            while time.time() < _w_end and pr_queue.unfinished_tasks > 0 and not pr_stop_event.is_set():
                                time.sleep(5)
                            if pr_queue.unfinished_tasks > 0 and not pr_stop_event.is_set():
                                run_chain.insert(eng_idx, gt_eng_ref)
                                eng = gt_eng_ref
                                is_gt = True
                            else:
                                print("▶️ Kolejka korekty pusta — szkic robi teraz model lokalny.", flush=True)
                        if runtime.LOCAL_GT_DRAFT and not is_gt and eng["api_url"].lower().startswith("http://"):
                            _LOCAL_DRAFT_BUSY.set()
                        if eng_idx > 0:
                            print(t_log(
                                "log_switch_engine",
                                slot_name=eng["name"],
                                model=eng["model_id"],
                                url=eng["api_url"],
                                reason=(err_log[-1] if err_log else "previous engine failed"),
                            ))

                        # v1.7.9: przełącznik „myślenie WYŁĄCZONE” ma działać także na ścieżce zapasowej (DocuTranslate).
                        # Gdy DocuTranslate nie ma takiej opcji, lokalny model z myśleniem (Gemma 4, Qwen3…) tłumaczy
                        # bezpośrednio przez Plan B z wyłączonym reasoningiem (bez ~40 tys. tokenów myślenia na paczkę).
                        # v1.7.9b: przełącznik DocuTranslate nie działa z LM Studio (log: 30,8 tys. z 36 tys. tokenów to
                        # „myślenie”, ~10 min/paczkę) — lokalny model z myśleniem ZAWSZE idzie bezpośrednio przez Plan B.
                        skip_docu = (
                            not is_gt and runtime.DISABLE_REASONING
                            and _is_local_reasoning_model(eng.get("api_url", ""), eng.get("model_id", ""))
                        )
                        if skip_docu:
                            print(f"  ⚡ [{eng['name']}] Myślenie WYŁĄCZONE — tłumaczę bezpośrednio (Plan B) bez reasoningu (DocuTranslate pominięty).")
                        # v1.7.9c: DocuTranslate uruchamia własnego Doclinga (ze wzorami) — Calculus #48: 2× po 36 min
                        # na samą konwersję, potem timeout. Gdy Docling w tej książce jest za wolny → zawsze Plan B
                        # (korzysta z gotowego Markdownu/pypdf, bez ponownej analizy układu).
                        _sci_cache = chunk_pdf + ".docling_sci_cache.md"
                        if not is_gt and not skip_docu and (
                            runtime.STAGE_VISION_DIRECT_LATEX
                            or _DOCLING_STATE["formula_off"] or _DOCLING_STATE["off"]
                            or (runtime.SCIENTIFIC_MODE and os.path.exists(_sci_cache) and os.path.getsize(_sci_cache) > 0)
                        ):
                            skip_docu = True
                            if runtime.STAGE_VISION_DIRECT_LATEX:
                                print(f"  ⚡ [{eng['name']}] Etap z ≥50% wzorów (Vision+LaTeX) — DocuTranslate/Docling wygaszony.")
                            else:
                                print(f"  ⚡ [{eng['name']}] Docling w tej książce za wolny — tłumaczę bezpośrednio (Plan B), DocuTranslate pominięty.")
                        skip_plan_b_for_eng = False
                        if not is_gt and not skip_docu:
                            cmd = [
                                doctranslate_exe, "translate", chunk_pdf,
                                "--base-url", eng["api_url"], "--api-key", eng["api_key"], "--model-id", eng["model_id"],
                                "--to-lang", target_lang, "--formats", "html",
                                "--convert-engine", "docling", "--concurrent", "1", "--out-dir", output_dir,
                            ]
                            if doctranslate_prompt_flag and chunk_extra_prompt:
                                cmd.extend([doctranslate_prompt_flag, chunk_extra_prompt])
                            if doctranslate_temp_flag:
                                cmd.extend([doctranslate_temp_flag, "0.3"])
                            if doctranslate_thinking_args:
                                cmd.extend(doctranslate_thinking_args)
                            attempt = 1
                            rate_limit_hits = 0
                            while attempt <= 2:
                                attempts_made += 1
                                try:
                                    print(f"  → [{eng['name']}] Próba {attempt}/2...")
                                    run_logged_subprocess(cmd, timeout=1800, max_md_chunks=max(25, chunk_size * 5))

                                    found_html = find_chunk_html(output_dir, chunk_prefix)
                                    if found_html:
                                        is_loop, reason = has_repetition_loop(found_html, source_text=chunk_raw_text)
                                        if is_loop:
                                            print(f"  ⚠ Wykryto zapętlenie modelu ({reason})! Usuwam wadliwy plik i ponawiam próbę.")
                                            os.remove(found_html)
                                            raise ValueError("Model wpadł w pętlę")

                                        _normalize_dialogue_lists_file(found_html)
                                        html_files[idx_chunk] = found_html
                                        completed[str(idx_chunk)] = found_html
                                        progress["completed"] = completed
                                        if not is_gt:
                                            progress.setdefault("draft_engine", {})[str(idx_chunk)] = [eng["api_url"], eng["model_id"]]
                                        if idx_chunk in progress.get("failed", []):
                                            progress["failed"].remove(idx_chunk)
                                        version_store.record(idx_chunk, "draft", eng["model_id"], pdf_bundle, matched_terms)
                                        progress.setdefault("chunk_versions", {})[str(idx_chunk)] = pdf_bundle["bundle_version"]
                                        save_progress(progress_file, progress)
                                        print(f"  ✓ Sukces: {os.path.basename(found_html)} ({pdf_bundle['bundle_version']})")
                                        _enqueue_for_proofread(idx_chunk, found_html, draft_eng=eng)
                                        _emit_pipeline_progress()
                                        success = True
                                        break
                                    else:
                                        err_log.append("missing HTML output")
                                        print("  ✗ Docling zakończył pracę, ale brak pliku HTML.")
                                except subprocess.TimeoutExpired:
                                    err_log.append("timeout")
                                    print(f"  ✗ Timeout LLM - próba {attempt}/2.")
                                except subprocess.CalledProcessError as e:
                                    err_log.append(f"exit code {e.returncode}")
                                    print(f"  ✗ Błąd API (kod {e.returncode}) - próba {attempt}/2.")
                                except ValueError as e:
                                    err_log.append(str(e))
                                    if "FATAL_AUTH_BILLING" in str(e) or is_fatal_auth_or_billing_error(str(e)):
                                        _mark_provider_dead(eng["api_url"], eng["api_key"], "HTTP 401/402/403")
                                        skip_plan_b_for_eng = True
                                        print(f"  ✗ {e}")
                                        break
                                    if "FATAL_MODEL_404" in str(e) or is_model_not_found_error(str(e)):
                                        _mark_model_dead(eng["api_url"], eng["model_id"], "HTTP 404 model_not_found")
                                        skip_plan_b_for_eng = True
                                        print(f"  ✗ {e}")
                                        break
                                    if "FATAL_DOCU_CONN" in str(e):
                                        _supervisor_record_timeout(eng["api_url"], eng["model_id"], reason="DocuTranslate zerwane połączenia")
                                        skip_plan_b_for_eng = True
                                        print(f"  ✗ {e}")
                                        break

                                    if is_rate_limit_error(str(e)) and rate_limit_hits < 3:
                                        rate_limit_hits += 1
                                        wait_for_rate_limit(rate_limit_hits, context=f"Paczka {idx_chunk}/{total_chunks}")
                                        continue
                                    print(f"  ✗ {e}")
                                    if "przełączam na Plan B" in str(e):
                                        break

                                attempt += 1
                                if attempt <= 2:
                                    time.sleep(5)

                        if not success and not skip_plan_b_for_eng and (is_gt or _has_valid_api_key(eng["api_url"], eng["api_key"], eng.get("model_id", ""))):
                            attempts_made += 1
                            fallback_html = os.path.join(output_dir, f"{chunk_prefix}_fallback.html")
                            if translate_chunk_fallback_llm(
                                input_pdf, i + 1, end_page, target_lang, target_lang_name,
                                eng["api_url"], eng["api_key"], eng["model_id"],
                                fallback_html, extra_prompt=chunk_extra_prompt,
                                last_error_out=err_log, use_google_free=is_gt,
                                chunk_pdf_path=chunk_pdf, doctranslate_exe=doctranslate_exe,
                                skip_pages=skipped_toc_pages, running_headers=running_headers,
                            ) and not _draft_is_runaway(
                                fallback_html, chunk_raw_text or extract_pages_raw_text(
                                    input_pdf, i + 1, end_page, skip_pages=skipped_toc_pages, running_headers=running_headers,
                                ), eng, err_log, target_lang=target_lang,
                            ):
                                html_files[idx_chunk] = fallback_html
                                completed[str(idx_chunk)] = fallback_html
                                progress["completed"] = completed
                                if not is_gt:
                                    progress.setdefault("draft_engine", {})[str(idx_chunk)] = [eng["api_url"], eng["model_id"]]
                                if idx_chunk in progress.get("failed", []):
                                    progress["failed"].remove(idx_chunk)
                                version_store.record(idx_chunk, "draft", eng["model_id"], pdf_bundle, matched_terms)
                                progress.setdefault("chunk_versions", {})[str(idx_chunk)] = pdf_bundle["bundle_version"]
                                save_progress(progress_file, progress)
                                print(f"  ✓ Sukces ({'Google Translate' if is_gt else 'Plan B'}): {os.path.basename(fallback_html)} ({pdf_bundle['bundle_version']})")
                                _enqueue_for_proofread(idx_chunk, fallback_html, draft_eng=eng)
                                _emit_pipeline_progress()
                                success = True

                        if is_gt:
                            _GT_STATE["force_long_wait"] = False
                        if success:
                            break

                    _GT_STATE["force_long_wait"] = False
                    _LOCAL_DRAFT_BUSY.clear()
                    if not success:
                        if idx_chunk not in progress.get("failed", []):
                            progress.setdefault("failed", []).append(idx_chunk)
                        save_progress(progress_file, progress)
                        emit_attempt_warning(
                            attempts=attempts_made,
                            context=f"Chunk {idx_chunk}/{total_chunks}",
                            done=len(progress.get("completed", {})),
                            total=total_chunks,
                            reason=(err_log[-1] if err_log else "no response"),
                        )

                    if ai_mode == "cloud" and idx_chunk < total_chunks:
                        time.sleep(2)

                    if use_glossary and auto_glossary and chunk_raw_text:
                        pages_since_glossary_update += (end_page - i)
                        glossary_buffer_text.append(chunk_raw_text[:2500])
                        if pages_since_glossary_update >= 25:
                            auto_update_glossary_from_text(
                                "\n\n".join(glossary_buffer_text),
                                glossary_file, target_lang_name, expert_chain,
                            )
                            pages_since_glossary_update = 0
                            glossary_buffer_text = []

                if rebuild_only:
                    completed_all = progress.get("completed", {})
                    extra_keys = sorted(
                        int(k) for k in completed_all.keys()
                        if str(k).isdigit() and int(k) > total_chunks
                    )
                    if extra_keys:
                        print(
                            f"⚠️ W backup/ jest więcej paczek ({extra_keys[-1]}) niż wynika ze stron wskazanego PDF ({total_chunks}) "
                            f"— dołączam paczki {extra_keys[0]}–{extra_keys[-1]}, aby nie uciąć końca książki."
                        )
                        for ex_idx in extra_keys:
                            ex_path = completed_all.get(str(ex_idx))
                            if ex_path and os.path.exists(ex_path):
                                html_files[ex_idx] = ex_path
                                ex_start = start_page + (ex_idx - 1) * chunk_size + 1
                                ex_end = ex_start + chunk_size - 1
                                chunk_page_ranges[ex_idx] = (ex_start, ex_end)
                        total_chunks = max(total_chunks, extra_keys[-1])


        def _get_stage_chunk_source(c_idx: int) -> str:
            try:
                if is_epub and epub_data and 1 <= c_idx <= len(epub_data["chunks"]):
                    return epub_data["chunks"][c_idx - 1]
                if not is_epub and c_idx in chunk_page_ranges:
                    ps, pe = chunk_page_ranges[c_idx]
                    raw_s = extract_pages_raw_text(
                        input_pdf, ps, pe, skip_pages=skipped_toc_pages, running_headers=running_headers
                    )
                    if raw_s and raw_s.strip():
                        return raw_s
                    # Fallback for scanned PDFs without embedded text layer: read Docling OCR cache
                    _c_pdf = os.path.join(output_dir, f"{base_name}_{lang_upper}_chunk_{c_idx}.pdf")
                    for _sfx in (".docling_sci_cache.md", ".docling_cache.md"):
                        _md_p = _c_pdf + _sfx
                        if os.path.exists(_md_p) and os.path.getsize(_md_p) > 0:
                            with open(_md_p, "r", encoding="utf-8", errors="replace") as _fm:
                                _md_txt = _fm.read().strip()
                            if _md_txt:
                                return _md_txt
            except Exception:
                return ""
            return ""

        def _apply_stage_recipe(recipe: dict) -> tuple[bool, bool, bool, bool, str]:
            prev_state = (
                runtime.SCIENTIFIC_MODE,
                runtime.CAREFUL_FILTERS,
                runtime.FIX_SCRIPTS,
                runtime.STAGE_VISION_DIRECT_LATEX,
                runtime.STAGE_QG_PROFILE,
            )
            tools = dict(recipe.get("tools") or {}) if isinstance(recipe.get("tools"), dict) else {}
            v_direct = bool(tools.get("vision_direct_latex", False))
            runtime.STAGE_VISION_DIRECT_LATEX = v_direct

            if tools:
                want_sci = bool(recipe.get("scientific") or v_direct)
                if runtime.SCIENTIFIC_MODE != want_sci:
                    runtime.SCIENTIFIC_MODE = want_sci
                    runtime.sync_runtime_clients()
                runtime.CAREFUL_FILTERS = bool(tools.get("careful_filters", recipe.get("careful_filters", runtime.CAREFUL_FILTERS)))
                if "pdf_script_restore" in tools:
                    runtime.FIX_SCRIPTS = bool(tools["pdf_script_restore"])
                runtime.STAGE_QG_PROFILE = str(tools.get("qg_profile") or "")
                t_on = ", ".join(tools.get("tools_on") or []) or "—"
                t_off = ", ".join(tools.get("tools_off") or []) or "—"
                print(
                    f"  🛠️ [Narzędzia etapu]: ON=[{t_on}] | OFF=[{t_off}] | QG={runtime.STAGE_QG_PROFILE or 'prose'}",
                    flush=True,
                )
            else:
                if recipe.get("scientific") and not runtime.SCIENTIFIC_MODE:
                    runtime.SCIENTIFIC_MODE = True
                    runtime.sync_runtime_clients()
                if recipe.get("careful_filters") and not runtime.CAREFUL_FILTERS:
                    runtime.CAREFUL_FILTERS = True
            return prev_state

        def _restore_stage_recipe(prev_state: tuple[bool, bool, bool, bool, str]) -> None:
            prev_sci, prev_careful, prev_scripts, prev_vdirect, prev_qg = prev_state
            if runtime.SCIENTIFIC_MODE != prev_sci:
                runtime.SCIENTIFIC_MODE = prev_sci
                runtime.sync_runtime_clients()
            runtime.CAREFUL_FILTERS = prev_careful
            runtime.FIX_SCRIPTS = prev_scripts
            runtime.STAGE_VISION_DIRECT_LATEX = prev_vdirect
            runtime.STAGE_QG_PROFILE = prev_qg

        from acx_core.notifications import notify_autopilot_event
        from acx_core.shared.book_plan import execute_translation_plan_stages, get_translation_stages

        _tr_plan_stages = get_translation_stages(book_plan) if (book_plan and not rebuild_only and not runtime.PROOFREAD_ONLY) else []
        if _tr_plan_stages:
            _plan_res = execute_translation_plan_stages(
                plan=book_plan,
                translate_chunks_fn=lambda ch_list: _translate_chunk_subset(set(ch_list)),
                html_files=html_files,
                progress=progress,
                progress_file=progress_file,
                save_progress_fn=save_progress,
                md_path=plan_md_path,
                json_path=plan_json_path,
                backup_dir=book_backup_dir,
                autopilot=bool(getattr(runtime, "AUTOPILOT", True)),
                max_retries=1,
                wait_proofread_fn=(lambda: pr_queue.join()) if use_parallel_proofread else None,
                source_text_getter=_get_stage_chunk_source,
                target_lang=target_lang,
                proofread_only=runtime.PROOFREAD_ONLY,
                pause_dir=output_dir,
                notify_fn=notify_autopilot_event,
                book_name=base_name,
                lang_upper=lang_upper,
                log_path=ctx.get("log_file_path") or "",
                on_stage_recipe_fn=_apply_stage_recipe,
                restore_recipe_fn=_restore_stage_recipe,
            )
            ctx["autopilot_result"] = _plan_res
            if _plan_res.get("stopped"):
                ctx["autopilot_stopped"] = _plan_res
            elif _plan_res.get("paused"):
                ctx["autopilot_paused"] = _plan_res
        else:
            _translate_chunk_subset(None)
        _GUARDIAN_ASYNC.shutdown()
        if use_parallel_proofread and pr_threads:
            for _ in pr_threads:
                pr_queue.put(None)
            if any(t.is_alive() for t in pr_threads):
                print(
                    f"\n⏳ Draft ukończony — czekam na dokończenie ostatnich paczek przez równoległą Korektę AI ({len(pr_threads)} wątków)...",
                    flush=True,
                )
                for t in pr_threads:
                    t.join()

    except KeyboardInterrupt:
        if use_parallel_proofread and pr_threads:
            pr_stop_event.set()
            while not pr_queue.empty():
                try:
                    pr_queue.get_nowait()
                    pr_queue.task_done()
                except queue.Empty:
                    break
            for _ in pr_threads:
                pr_queue.put(None)
            for t in pr_threads:
                t.join(timeout=4)
        save_progress(progress_file, progress)
        done_count = len(progress.get("completed", {}))

        print("\n" + "=" * 60)
        print("⏸️  PAUZA — PRACA BEZPIECZNIE WSTRZYMANA PRZEZ UŻYTKOWNIKA")
        print(f"Zapisany postęp ({lang_upper}): {done_count} / {total_chunks} paczek ukończonych.")
        print(f"Plik postępu:    {progress_file}")
        print("Możesz bezpiecznie zamknąć okno i wyłączyć komputer.")
        print("Aby wznowić dokładnie od tego miejsca, uruchom ponownie ten sam plik i wybierz ten sam język.")
        print("=" * 60)
        print(f"Wstrzymano: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        sys.stdout = tee_out.terminal
        sys.stderr = tee_err.terminal
        tee_out.close()
        tee_err.close()
        sys.exit(0)

    safe_tr_title = sanitize_filename_part(translated_book_title) if translate_title_enabled else ""
    if safe_tr_title and safe_tr_title.lower() != sanitize_filename_part(base_name).lower():
        final_stem = f"{mode_prefix}_{out_base_name if runtime.PROOFREAD_ONLY else base_name}_{lang_upper}_{safe_tr_title}"
    else:
        final_stem = f"{mode_prefix}_{out_base_name if runtime.PROOFREAD_ONLY else base_name}_{lang_upper}"
    display_book_title = translated_book_title if translated_book_title else f"{base_name} ({lang_upper})"

    final_html = os.path.join(output_dir, f"{final_stem}.html")
    final_pdf = os.path.join(output_dir, f"{final_stem}.pdf")
    final_epub = os.path.join(output_dir, f"{final_stem}.epub")
    failed_chunks = progress.get("failed", [])

    ctx["display_book_title"] = display_book_title
    ctx["failed_chunks"] = failed_chunks
    ctx["final_epub"] = final_epub
    ctx["final_html"] = final_html
    ctx["final_pdf"] = final_pdf
    ctx["total_chunks"] = total_chunks
