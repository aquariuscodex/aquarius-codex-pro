"""Pipeline stage: stage_export."""
from __future__ import annotations
import logging

from acx_core._compat_exports import *  # noqa: F401, F403

logger = logging.getLogger(__name__)


def _source_sample(ctx: dict) -> str:
    """Some text of the original from its beginning and middle: tells which script the book is printed in."""
    try:
        if ctx.get("is_epub"):
            chunks = (ctx.get("epub_data") or {}).get("chunks") or []
            return "\n".join(chunks[:2] + chunks[len(chunks) // 2:len(chunks) // 2 + 2])[:20000]
        pages = ctx["reader"].pages
        mid = len(pages) // 2
        nums = sorted({n for n in [*range(6), *range(mid, mid + 6)] if n < len(pages)})
        return "\n".join(pages[n].extract_text() or "" for n in nums)
    except Exception:
        logger.debug("Reading a source sample failed", exc_info=True)
        return ""


def run_stage_export(ctx: dict) -> None:
    ai_mode = ctx["ai_mode"]
    api_key = ctx["api_key"]
    api_url = ctx["api_url"]
    backup_target_override = ctx["backup_target_override"]
    base_name = ctx["base_name"]
    chunk_pdfs = ctx["chunk_pdfs"]
    chunk_sections = ctx["chunk_sections"]
    cloud_slots = ctx["cloud_slots"]
    cover_png = ctx["cover_png"]
    custom_css = ctx["custom_css"]
    display_book_title = ctx["display_book_title"]
    expert_chain = ctx["expert_chain"]
    failed_chunks = ctx["failed_chunks"]
    final_epub = ctx["final_epub"]
    final_html = ctx["final_html"]
    final_pdf = ctx["final_pdf"]
    gloss_ws = ctx["gloss_ws"]
    glossary_file = ctx["glossary_file"]
    hot_reloader = ctx["hot_reloader"]
    html_files = ctx["html_files"]
    images_dir = ctx["images_dir"]
    is_epub = ctx["is_epub"]
    lang_upper = ctx["lang_upper"]
    log_file_path = ctx["log_file_path"]
    mode_prefix = ctx["mode_prefix"]
    model_id = ctx["model_id"]
    out_base_name = ctx["out_base_name"]
    output_dir = ctx["output_dir"]
    progress = ctx["progress"]
    progress_file = ctx["progress_file"]
    proofread_chain = ctx["proofread_chain"]
    qg_report = ctx["qg_report"]
    rebuild_only = ctx["rebuild_only"]
    safe_base = ctx["safe_base"]
    script_dir = ctx.get("script_dir")
    start_page = ctx["start_page"]
    target_lang = ctx["target_lang"]
    target_lang_name = ctx["target_lang_name"]
    toc_heading = ctx["toc_heading"]
    toc_html = ctx["toc_html"]
    toc_meta = ctx["toc_meta"]
    total_chunks = ctx["total_chunks"]
    version_db_path = ctx["version_db_path"]
    version_store = ctx["version_store"]

    book_plan = ctx.get("book_plan")
    plan_md_path = ctx.get("book_plan_md_path") or ""
    plan_json_path = ctx.get("book_plan_json_path") or ""

    _aiocr_artifacts: list[str] = []
    _img_stage_summary = ""
    if runtime.TRANSLATE_IMAGE_LABELS and not is_epub and os.path.isdir(images_dir):
        if book_plan is not None:
            from acx_core.shared.book_plan import update_stage_status as _upd_st

            _st3 = next((s for s in (book_plan.get("stages") or []) if str(s.get("id")) == "3"), None)
            if _st3 and not _st3.get("skipped"):
                _upd_st(book_plan, "3", ">", md_path=plan_md_path, json_path=plan_json_path)
        from acx_core.builders.image_translate import (
            load_glossary_pairs as _load_img_gloss,
            sort_image_vision_chain as _sort_image_vision_chain,
            translate_book_images_safe as _translate_book_images_safe,
        )

        _loc_img_eng = ctx.get("local_engine") or (
            {"name": "Local", "model_id": os.environ.get("AQUARIUS_MODEL_ID", model_id).strip(), "api_url": os.environ.get("AQUARIUS_API_URL", api_url).strip(), "api_key": os.environ.get("AQUARIUS_API_KEY", api_key).strip() or "local"}
            if os.environ.get("AQUARIUS_API_URL", api_url).strip().lower().startswith("http://")
            else None
        )
        # etykiety tłumaczy łańcuch TEKSTOWY (bez obrazu) — także modele bez Vision (np. deepseek-chat); na końcu Google
        _img_text_chain: list[dict] = []
        _seen_txt: set[tuple[str, str]] = set()
        for _e in ([_loc_img_eng] if _loc_img_eng else []) + list(expert_chain or []) + list(cloud_slots or []) + list(proofread_chain or []):
            _k = ((_e.get("api_url") or "").strip().rstrip("/").lower(), (_e.get("model_id") or "").strip().lower())
            if _k[0] and _k[1] and _k not in _seen_txt:
                _seen_txt.add(_k)
                _img_text_chain.append(_e)
        _img_engine = getattr(runtime, "IMAGE_OCR_ENGINE", "aiocr")
        _img_vision_chain = [] if _img_engine == "rapidocr" else _sort_image_vision_chain(
            build_vision_engine_chain(ai_mode, _loc_img_eng, expert_chain, cloud_slots, proofread_chain)
        )
        _img_gloss_pairs = _load_img_gloss(glossary_file or "")
        if _img_engine == "aiocr":
            from acx_core.builders.aiocr_adapter import translate_book_images_aiocr as _translate_book_images_aiocr

            _aiocr_res = _translate_book_images_aiocr(
                chunk_sections=chunk_sections,
                images_dir=images_dir,
                target_lang=target_lang,
                target_lang_name=target_lang_name,
                vision_chain=_img_vision_chain,
                progress=progress,
                progress_file=progress_file,
                save_progress_fn=save_progress,
                text_chain=_sort_image_vision_chain(_img_text_chain),
                glossary=_img_gloss_pairs,
                book_kind=getattr(runtime, "BOOK_KIND", "unknown"),
                artifact_dir=output_dir,
                aiocr_dir=getattr(runtime, "AIOCR_DIR", ""),
                app_dir=script_dir,
                source_sample=_source_sample(ctx),
            )
            _aiocr_artifacts = list(_aiocr_res.get("artifact_files") or [])
            _img_stage_summary = (
                f"AIOCR: przetłumaczono {_aiocr_res.get('applied', 0)} obr. ({_aiocr_res.get('labels', 0)} napisów), "
                f"w oryginale: {_aiocr_res.get('kept_original', 0)}, błędy: {_aiocr_res.get('errors', 0)}"
            )
        elif _img_engine == "rapidocr" or (_img_engine == "aiocr_v2_legacy" and _img_vision_chain):
            _safe_res = _translate_book_images_safe(
                chunk_sections=chunk_sections,
                images_dir=images_dir,
                target_lang=target_lang,
                target_lang_name=target_lang_name,
                vision_chain=_img_vision_chain,
                progress=progress,
                progress_file=progress_file,
                save_progress_fn=save_progress,
                text_chain=_sort_image_vision_chain(_img_text_chain),
                glossary=_img_gloss_pairs,
                ocr_engine="rapidocr" if _img_engine == "rapidocr" else "aiocr",
            )
            _img_stage_summary = (
                f"{_img_engine}: przetłumaczono {_safe_res.get('applied', 0)} obr. ({_safe_res.get('labels', 0)} napisów), "
                f"w oryginale: {_safe_res.get('kept_original', 0)}"
            )
        else:
            print("ℹ️ Tłumaczenie napisów na ilustracjach (AIOCR) pominięte: brak modelu Vision w aktywnych silnikach — "
                  "włącz RapidOCR albo dodaj model z obrazem.", flush=True)
            _img_stage_summary = "pominięto (brak modelu Vision)"
    if book_plan is not None:
        from acx_core.shared.book_plan import update_stage_status as _upd_st3

        _st3_obj = next((s for s in (book_plan.get("stages") or []) if str(s.get("id")) == "3"), None)
        if _st3_obj and not _st3_obj.get("skipped"):
            _upd_st3(
                book_plan,
                "3",
                "x",
                result_line=_img_stage_summary or "pominięto (tłumaczenie napisów wyłączone)",
                md_path=plan_md_path,
                json_path=plan_json_path,
            )

    if runtime.AI_IMAGE_CAPTIONING and not runtime.SHOW_IMAGE_DEBUG_CAPTIONS:
        loc_vis_eng = (
            {"name": "Local", "model_id": os.environ.get("AQUARIUS_MODEL_ID", model_id).strip(), "api_url": os.environ.get("AQUARIUS_API_URL", api_url).strip(), "api_key": os.environ.get("AQUARIUS_API_KEY", api_key).strip() or "local"}
            if os.environ.get("AQUARIUS_API_URL", api_url).strip().lower().startswith("http://")
            else None
        )
        vision_chain = build_vision_engine_chain(ai_mode, loc_vis_eng, expert_chain, cloud_slots, proofread_chain)
        chunk_sections, _, _ = generate_ai_image_captions_for_sections(
            chunk_sections=chunk_sections,
            images_dir=images_dir,
            rel_folder_name=base_name,
            book_title=display_book_title,
            target_lang_name=target_lang_name,
            vision_chain=vision_chain,
            progress=progress,
            progress_file=progress_file,
            allow_ai=(not rebuild_only),
        )

    chunk_sections = inject_zero_width_fingerprint(chunk_sections)
    chunk_sections.append(build_colophon_html(target_lang, position="end"))

    body_parts = []
    custom_cover_path = os.environ.get("AQUARIUS_CUSTOM_COVER_PATH", "").strip()
    custom_cover_applied = apply_custom_cover(custom_cover_path, cover_png) if custom_cover_path else False
    has_cover = (custom_cover_applied or is_epub or start_page == 1) and os.path.exists(cover_png)

    if has_cover:
        with open(cover_png, "rb") as img_f:
            b64_cover = base64.b64encode(img_f.read()).decode("utf-8")
        body_parts.append(f'<div id="cover-page" class="cover-page"><img src="data:image/png;base64,{b64_cover}" alt="Cover" /></div>')

    else:  # the first page has zero margins only for a full-page cover; without one it is the table of contents
        custom_css = re.sub(r"@page\s*:first\s*\{\s*margin:\s*0;?\s*\}", "", custom_css)

    if toc_html:
        body_parts.append(toc_html)

    body_parts.extend(chunk_sections)

    dir_attr = ' dir="rtl"' if target_lang in RTL_LANGUAGES else ""
    reader_toolbar_html = f"""
    <div class="acx-reader-bar" aria-label="Reader typography controls">
      <button type="button" onclick="acxAdjFont(-0.5)" title="Zmniejsz czcionkę">A-</button>
      <span id="acx-sz-lbl">{BOOK_FONT_SIZE_PT:.1f}pt</span>
      <button type="button" onclick="acxAdjFont(0.5)" title="Powiększ czcionkę">A+</button>
      <button type="button" onclick="acxToggleUnderline()" title="Podkreślenie rozdziałów"><u>H</u></button>
      <select id="acx-font-sel" onchange="acxSetFont(this.value)" title="Czcionka">
        <option value="'Georgia', serif">Georgia</option>
        <option value="'Times New Roman', Times, serif">Times</option>
        <option value="'Palatino Linotype', 'Book Antiqua', serif">Palatino</option>
        <option value="'Segoe UI', Arial, sans-serif">Segoe UI</option>
        <option value="Verdana, Geneva, sans-serif">Verdana</option>
      </select>
      <button type="button" onclick="acxResetFont()" title="Domyślne">↺</button>
    </div>
    <script>
    (function(){{
      var defBase = {BOOK_FONT_SIZE_PT:.1f}, defHead = {BOOK_HEADING_SIZE_PT:.1f}, defUnder = {str(BOOK_HEADING_UNDERLINE).lower()};
      var curBase = defBase, curHead = defHead, curUnder = defUnder;
      var r = document.documentElement.style;
      function apply(){{
        r.setProperty('--acx-base-size', curBase.toFixed(1) + 'pt');
        r.setProperty('--acx-h1-size', (curHead + 2.5).toFixed(1) + 'pt');
        r.setProperty('--acx-h2-size', curHead.toFixed(1) + 'pt');
        r.setProperty('--acx-h3-size', Math.max(curBase + 0.5, curHead - 1.5).toFixed(1) + 'pt');
        r.setProperty('--acx-h-border', curUnder ? '1.5px solid #2b4c7e' : 'none');
        r.setProperty('--acx-h-pad', curUnder ? '3px' : '0');
        var lbl = document.getElementById('acx-sz-lbl');
        if (lbl) lbl.textContent = curBase.toFixed(1) + 'pt';
      }}
      window.acxAdjFont = function(d){{ curBase = Math.max(8.5, Math.min(22, curBase + d)); curHead = Math.max(11, Math.min(28, curHead + d)); apply(); }};
      window.acxToggleUnderline = function(){{ curUnder = !curUnder; apply(); }};
      window.acxSetFont = function(v){{ r.setProperty('--acx-body-font', v); }};
      window.acxResetFont = function(){{ curBase = defBase; curHead = defHead; curUnder = defUnder; r.removeProperty('--acx-body-font'); apply(); }};
    }})();
    </script>
    """
    full_html = (
        f'<!DOCTYPE html>\n<html lang="{target_lang}"{dir_attr}>\n<head>\n'
        '    <meta charset="UTF-8">\n'
        f'    <meta name="generator" content="{html_lib.escape(runtime.GENERATOR_TAG)}">\n'
        f"    <title>{html_lib.escape(display_book_title)}</title>\n"
        f"    {custom_css}\n</head>\n<body>\n"
        f"{reader_toolbar_html}"
        f'    {"".join(body_parts)}\n</body>\n</html>'
    )

    with open(final_html, "w", encoding="utf-8") as f:
        f.write(full_html)

    emit_progress(88, t_log("log_stage_epub"))
    print("\nGenerowanie EPUB...")
    epub_ok = export_html_to_epub(
        epub_path=final_epub,
        book_title=display_book_title,
        target_lang=target_lang,
        toc_heading=toc_heading,
        has_cover=has_cover,
        cover_png=cover_png,
        chunk_sections=chunk_sections,
        images_dir=images_dir,
        rel_folder_name=base_name,
        toc_meta=toc_meta,
    )

    emit_progress(92, t_log("log_stage_pdf"))
    print("Generowanie PDF (może chwilę potrwać)...")
    pdf_ok = export_html_to_pdf(final_html, final_pdf)
    wm_b64 = _prepare_watermark_logo_b64(script_dir)

    emit_progress(95, t_log("log_stage_finalize"))
    if pdf_ok:
        wm_pages = apply_pdf_logo_watermark(final_pdf, wm_b64)
        if wm_pages:
            print(f"🛡️ Znak wodny PDF (logo 4%): nałożono na {wm_pages} str. (co {runtime.WATERMARK_EVERY_N_PAGES}. strona).")
        ft_pages = apply_pdf_visible_footer(final_pdf, skip_first_page=bool(has_cover))
        if ft_pages:
            print(f"🏷️ Stopka atrybucji PDF: {ft_pages} str.")
        n_cimg, sz_b, sz_a = compress_pdf_images(final_pdf)
        if sz_a < sz_b:
            print(f"🗜️ Kompresja PDF (grafiki: {n_cimg} szt.): {sz_b / 1048576:.1f} MB → {sz_a / 1048576:.1f} MB.")
    if wm_b64:
        inject_html_print_watermark(final_html, wm_b64)

    bookmarks_ok = False
    if pdf_ok and toc_meta:
        print("Wstrzykiwanie zakładek do panelu bocznego PDF...")
        bookmarks_ok = inject_pdf_bookmarks(final_pdf, toc_meta, has_cover)
    if pdf_ok:
        apply_pdf_invisible_signature(final_pdf)

    emit_progress(98, "...")
    export_dir = os.environ.get("AQUARIUS_EXPORT_DIR", "").strip()
    if export_dir:
        try:
            os.makedirs(export_dir, exist_ok=True)
            copied_files = []
            for f_path, ok in ((final_pdf, pdf_ok), (final_epub, epub_ok)):
                if ok and os.path.exists(f_path):
                    shutil.copy2(f_path, os.path.join(export_dir, os.path.basename(f_path)))
                    copied_files.append(os.path.basename(f_path))
            if copied_files:
                print(f"☁️ Wyeksportowano do ({export_dir}): {', '.join(copied_files)}")
        except Exception as e:
            print(f"[!] Ostrzeżenie eksportu do {export_dir}: {e}")

    print("\n" + "=" * 60)
    print(f"SUKCES! Plik HTML: {final_html}")
    if epub_ok:
        print(f"SUKCES! Plik EPUB: {final_epub}")
    if pdf_ok:
        print(f"SUKCES! Plik PDF:  {final_pdf}")
    if bookmarks_ok:
        print(f"Zakładki PDF:      ✅ Zapisano ({len(toc_meta)} pozycji)")
    print(f"Grafiki:           {images_dir}")
    print(f"Przetłumaczonych paczek: {len(html_files)}/{total_chunks}")
    if qg_report and qg_report.get("summary_line"):
        print(qg_report["summary_line"])
    if failed_chunks:
        print(f"❌ NIEUDANE paczki: {sorted(failed_chunks)}")
    else:
        print("✅ Wszystkie paczki przetłumaczone pomyślnie!")
    print("🙏 Dziękujemy za skorzystanie z programu!")
    print("☕ Jeżeli uważasz, że ten program jest przydatny wesprzyj twórcę")
    print("   👉 https://ko-fi.com/jogin87")
    print("=" * 60)

    _bk_base = re.sub(r'[\\/*?:"<>|]', "_", out_base_name) if runtime.PROOFREAD_ONLY else safe_base
    book_backup_dir = backup_target_override or os.path.join(script_dir, "backup", f"{mode_prefix}_{_bk_base}_{lang_upper}")
    os.makedirs(book_backup_dir, exist_ok=True)
    print(f"\n📦 Tworzenie kopii zapasowej w: {book_backup_dir}")

    chunk_scan_prefix = f"{'PR_' if runtime.PROOFREAD_ONLY else ''}{base_name}_{lang_upper}_chunk_"
    chunk_scan_re = re.compile(rf"^{re.escape(chunk_scan_prefix)}\d+")
    extra_chunk_files: list[str] = []

    for fname in os.listdir(output_dir):
        if not chunk_scan_re.match(fname):
            continue
        full_p = os.path.join(output_dir, fname)
        if not os.path.isfile(full_p) or full_p in (final_pdf, final_epub):
            continue
        low_f = fname.lower()
        if low_f.endswith((".docling_cache.md", ".docling_sci_cache.md", ".docling_tmp.md", ".pr_tmp.html",
                           ".docling_pics.json", ".docling_sci_pics.json", ".docling_pics_tmp.json")):
            try:
                os.remove(full_p)
            except OSError:
                pass
        elif low_f.endswith((".pdf", ".html")):
            extra_chunk_files.append(full_p)

    # v1.8.1: decyzja „Docling bez wzorów / bez Doclinga” służy wznowieniu tej samej książki — po jej ukończeniu
    # (bez nieudanych paczek) jest usuwana, żeby nowe tłumaczenie od zera dało Doclingowi nową szansę
    if not failed_chunks and chunk_pdfs:
        _ds = _docling_state_path(chunk_pdfs[0])
        if os.path.exists(_ds):
            try:
                os.remove(_ds)
            except OSError:
                pass
    for cp in chunk_pdfs:
        for suffix in (".docling_cache.md", ".docling_sci_cache.md", ".docling_pics.json", ".docling_sci_pics.json"):
            cache_f = cp + suffix
            if os.path.exists(cache_f):
                try:
                    os.remove(cache_f)
                except OSError:
                    pass

    final_bundle = hot_reloader.check_and_reload(silent=True)
    outdated_final = version_store.find_outdated_chunks(final_bundle)
    if outdated_final:
        out_idxs = [r["chunk_idx"] for r in outdated_final]
        print(f"ℹ️  [Historia wersji SQLite] Paczki zrobione na starszej wersji glosariusza/rules.txt: {out_idxs} (użyj --check-outdated lub --reprocess-outdated, jeśli chcesz je ujednolicić).")
    hot_reloader.stop()

    for snap_src, snap_name in (
        (gloss_ws.get("rules_file", ""), "used_rules.txt"),
        (gloss_ws.get("prompt_template_file", ""), "used_prompt_template.txt"),
    ):
        if snap_src and os.path.isfile(snap_src):
            try:
                shutil.copy2(snap_src, os.path.join(book_backup_dir, snap_name))
            except Exception as err:
                logger.warning("Nie udało się skopiować pliku %s do kopii zapasowej książki: %s", snap_name, err)

    raw_backup = [
        final_html,
        cover_png,
        progress_file,
        glossary_file,
        get_glossary_json_path(glossary_file),
        get_glossary_editor_path(glossary_file),
        version_db_path,
        os.path.join(output_dir, "audyt_obrazkow.json"),
        os.path.join(output_dir, "wyniki.json"),
    ] + _aiocr_artifacts + list(html_files.values()) + chunk_pdfs + extra_chunk_files
    files_to_backup = list(dict.fromkeys(p for p in raw_backup if p))
    for f_path in files_to_backup:
        if os.path.exists(f_path):
            dest = os.path.join(book_backup_dir, os.path.basename(f_path))
            if os.path.exists(dest):
                os.remove(dest)
            shutil.move(f_path, dest)

    # Usuń osierocony plik blokady glosariusza (*.glossary.txt.lock) z katalogu wyjściowego
    if glossary_file:
        _lock_path = glossary_file + ".lock"
        if os.path.isfile(_lock_path):
            try:
                os.remove(_lock_path)
            except OSError:
                pass

    if os.path.exists(images_dir):
        dest = os.path.join(book_backup_dir, os.path.basename(images_dir))
        if os.path.exists(dest):
            shutil.rmtree(dest)
        shutil.move(images_dir, dest)

    print("✅ Pliki robocze, glosariusz oraz HTML (wraz z grafikami) przeniesione do backupu.")
    print("W katalogu pdf_out pozostały wyłącznie gotowe pliki PDF i EPUB.")

    if book_plan is not None:
        try:
            from acx_core.notifications import notify_autopilot_event
            from acx_core.shared.book_plan import update_stage_status, write_plan_report_md

            final_md_p = os.path.join(book_backup_dir, "plan_ksiazki_etapy.md")
            final_js_p = os.path.join(book_backup_dir, "plan_ksiazki.json")
            update_stage_status(
                book_plan,
                "4",
                "x",
                result_line=f"HTML: OK | EPUB: {'OK' if epub_ok else 'BŁĄD'} | PDF: {'OK' if pdf_ok else 'BŁĄD'} | zakładki: {len(toc_meta or [])}",
                md_path=final_md_p,
                json_path=final_js_p,
            )
            scored_2x = [
                int(s["score"])
                for s in (book_plan.get("stages") or [])
                if isinstance(s.get("score"), (int, float))
            ]
            avg_book_sc = int(round(sum(scored_2x) / len(scored_2x))) if scored_2x else 100
            # Adjust final score with real post-assembly findings (raw LaTeX, lost formulas, 0 SVG in formula-heavy scientific mode)
            _final_pen = 0
            _raw_ltx_n = int(ctx.get("raw_latex_count") or 0)
            _lost_f_n = int(ctx.get("lost_formula_count") or 0)
            _math_ren_n = int(ctx.get("rendered_math_count") or 0)
            _bp_fin = progress.get("book_profile") or {}
            if _raw_ltx_n > 0:
                _final_pen += min(15, 5 + _raw_ltx_n * 3)
            if _lost_f_n > 0:
                _final_pen += min(15, _lost_f_n * 3)
            if runtime.SCIENTIFIC_MODE and float(_bp_fin.get("formula_ratio") or 0.0) >= 0.05 and _math_ren_n == 0:
                _final_pen += 12
            if failed_chunks:
                _final_pen += min(30, len(failed_chunks) * 10)
            avg_book_sc = max(0, avg_book_sc - _final_pen)
            rep_md_p = os.path.join(book_backup_dir, "plan_ksiazki_raport.md")
            update_stage_status(
                book_plan,
                "5",
                "x",
                result_line=f"średnia ocena etapów: {avg_book_sc}/100 | paczki: {len(html_files)}/{total_chunks} | raport: plan_ksiazki_raport.md",
                md_path=final_md_p,
                json_path=final_js_p,
                extra_fields={"score": avg_book_sc},
            )
            write_plan_report_md(book_plan, rep_md_p, book_backup_dir=book_backup_dir)
            ctx["book_plan_report_path"] = rep_md_p
            print("@@PLAN_UPDATE:" + json.dumps({"stage_id": "5", "status": "x", "score": avg_book_sc, "plan_md": final_md_p, "report_md": rep_md_p}, ensure_ascii=False) + "@@", flush=True)
            print(f"📊 Raport planu książki zapisany: {rep_md_p}", flush=True)
            if getattr(runtime, "AUTOPILOT", True):
                notify_autopilot_event(
                    category="gotowe",
                    book_name=base_name,
                    lang_upper=lang_upper,
                    report_path=rep_md_p,
                    log_path=log_file_path,
                    send_email_fn=lambda **_kw: None,  # main summary email with attachments follows right below
                )
        except Exception as e_rep:
            logger.warning("Nie udało się zapisać końcowego raportu planu książki: %s", e_rep)

    status_info = (
        f"⚠️ UWAGA - nieudane paczki: {sorted(failed_chunks)}"
        if failed_chunks
        else "✅ Wszystkie paczki przetłumaczone pomyślnie."
    )
    epub_info = f"Plik EPUB: {final_epub}" if epub_ok else "⚠️ Nie udało się wygenerować pliku EPUB."
    pdf_info = f"Plik PDF: {final_pdf}" if pdf_ok else "⚠️ Nie udało się wygenerować pliku PDF."

    result_attachments = [p for p, ok in ((final_epub, epub_ok), (final_pdf, pdf_ok)) if ok]

    send_email_notification(
        subject=f"{'⚠️' if failed_chunks else '✅'} [{mode_prefix}] {'Korekta zakończona' if runtime.PROOFREAD_ONLY else 'Tłumaczenie zakończone'} ({lang_upper}): {base_name}",
        body=(
            f"Zakończono przetwarzanie książki '{base_name}' na język: {target_lang_name} ({target_lang}).\n"
            f"Przetłumaczonych paczek: {len(html_files)}/{total_chunks}\n"
            f"{status_info}\n"
            + (f"{qg_report['summary_line']}\n" if (qg_report and qg_report.get("summary_line")) else "")
            + f"{epub_info}\n"
            f"{pdf_info}\n"
            f"Plik z logiem: {log_file_path}\n\n"
            f"Gotowe pliki znajdziesz w katalogu:\n{output_dir}"
        ),
        attachments=result_attachments,
    )
