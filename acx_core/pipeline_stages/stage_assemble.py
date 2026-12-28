"""Pipeline stage: stage_assemble."""
from __future__ import annotations
import logging

from acx_core._compat_exports import *  # noqa: F401, F403

logger = logging.getLogger(__name__)


def run_stage_assemble(ctx: dict) -> None:
    base_name = ctx["base_name"]
    chunk_page_ranges = ctx["chunk_page_ranges"]
    chunk_pdfs = ctx["chunk_pdfs"]
    display_book_title = ctx["display_book_title"]
    doctranslate_exe = ctx["doctranslate_exe"]
    epub_data = ctx["epub_data"]
    expert_chain = ctx["expert_chain"]
    failed_chunks = ctx["failed_chunks"]
    glossary_file = ctx["glossary_file"]
    hot_reloader = ctx["hot_reloader"]
    html_files = ctx["html_files"]
    images_dir = ctx["images_dir"]
    initial_glossary = ctx["initial_glossary"]
    input_pdf = ctx["input_pdf"]
    is_epub = ctx["is_epub"]
    output_dir = ctx["output_dir"]
    page_images_map = ctx["page_images_map"]
    progress = ctx["progress"]
    progress_file = ctx["progress_file"]
    proofread_chain = ctx["proofread_chain"]
    proofread_mode = ctx["proofread_mode"]
    reader = ctx["reader"]
    rebuild_only = ctx["rebuild_only"]
    running_headers = ctx["running_headers"]
    script_dir = ctx.get("script_dir")
    skipped_toc_pages = ctx["skipped_toc_pages"]
    start_page = ctx["start_page"]
    target_lang = ctx["target_lang"]
    target_lang_name = ctx["target_lang_name"]
    toc_heading = ctx["toc_heading"]
    toc_translated = ctx["toc_translated"]
    translation_chain = ctx["translation_chain"]
    use_glossary = ctx["use_glossary"]
    use_parallel_proofread = ctx["use_parallel_proofread"]
    version_store = ctx["version_store"]

    if proofread_chain and not use_parallel_proofread:
        if True:
            chain_names = " → ".join(f"{e['name']}:{e['model_id']}" for e in proofread_chain)
            print(f"\n🎓 Rozpoczynam korektę dwujęzyczną ({proofread_mode.upper()}) dla {len(html_files)} paczek...")
            print(f"   Łańcuch korekty: {chain_names}")
            proofread_done = progress.setdefault("proofread", {})
            total_pr = len(html_files)
            for pr_i, idx in enumerate(sorted(html_files.keys()), start=1):
                if proofread_done.get(str(idx)):
                    print(f"[Korekta {idx}/{total_pr}] ✓ Już poprawione (z cache). Pomijam.")
                    continue
                _saved_draft_eng = progress.get("draft_engine", {}).get(str(idx))
                if (
                    not runtime.PROOFREAD_ONLY
                    and isinstance(_saved_draft_eng, (list, tuple))
                    and len(_saved_draft_eng) == 2
                    and _should_skip_same_local_proofread(
                        _eng_sig(_saved_draft_eng[0], _saved_draft_eng[1]),
                        proofread_chain,
                    )
                ):
                    print(f"[Korekta {idx}/{total_pr}] ⏭️ Pomijam Korektę AI — szkic wykonał już ten sam model lokalny (oszczędność czasu GPU).")
                    proofread_done[str(idx)] = True
                    save_progress(progress_file, progress)
                    emit_progress(82 + int((pr_i / max(1, total_pr)) * 2), t_log("log_stage_proofread", done=pr_i, total=total_pr))
                    continue
                print(f"[Korekta {idx}/{total_pr}] Porównanie z oryginałem, składnia i sens zdań...")
                seq_bundle = hot_reloader.check_and_reload()

                src_chunk_txt = ""
                if not runtime.PROOFREAD_ONLY:
                    try:
                        if is_epub and epub_data and 1 <= idx <= len(epub_data["chunks"]):
                            src_chunk_txt = epub_data["chunks"][idx - 1]
                        elif not is_epub and idx in chunk_page_ranges:
                            ps, pe = chunk_page_ranges[idx]
                            src_chunk_txt = extract_pages_raw_text(
                                input_pdf, ps, pe,
                                skip_pages=skipped_toc_pages, running_headers=running_headers,
                            )
                    except Exception:
                        src_chunk_txt = ""

                matched_pr: dict[str, str] = {}
                g_prompt = ""
                if use_glossary and seq_bundle["glossary_dict"]:
                    try:
                        match_basis = src_chunk_txt
                        if not match_basis:
                            with open(html_files[idx], "r", encoding="utf-8") as fg:
                                match_basis = fg.read()
                        matched_pr = filter_glossary_for_text(seq_bundle["glossary_dict"], match_basis)
                        g_prompt = format_glossary_prompt(matched_pr)
                        if matched_pr:
                            print(f"  📖 Glosariusz (korekta, {seq_bundle['bundle_version']}): przekazano {len(matched_pr)} pojęć ze źródła.")
                    except Exception:
                        logger.debug("Failed to build glossary prompt for proofreading", exc_info=True)

                h_prompt_seq = ""
                if use_glossary:
                    try:
                        live_entries_seq = seq_bundle["entries"]
                        with open(html_files[idx], "r", encoding="utf-8") as fg_s:
                            draft_basis_seq = fg_s.read()
                        h_prompt_seq = format_human_corrections_prompt(live_entries_seq, (src_chunk_txt or "") + "\n" + draft_basis_seq)
                    except Exception:
                        logger.debug("Failed to build human corrections prompt", exc_info=True)

                pr_expected_headings = []
                if toc_translated and idx in chunk_page_ranges:
                    ps, pe = chunk_page_ranges[idx]
                    pr_expected_headings = [item[1] for item in toc_translated if ps <= item[2] <= pe]

                seq_used_models: list[str] = []
                if proofread_html_chunk(
                    html_files[idx],
                    target_lang_name,
                    proofread_chain,
                    glossary_prompt=g_prompt,
                    source_text=src_chunk_txt,
                    expected_headings=pr_expected_headings,
                    human_corrections_prompt=h_prompt_seq,
                    rules_text=seq_bundle["rules_text"],
                    prompt_template=seq_bundle["prompt_template"],
                    glossary_path=glossary_file if use_glossary else "",
                    used_model_out=seq_used_models,
                ):
                    used_m = seq_used_models[-1] if seq_used_models else proofread_chain[0]["model_id"]
                    version_store.record(idx, "proofread", used_m, seq_bundle, matched_pr)
                    proofread_done[str(idx)] = True
                    progress.setdefault("chunk_versions", {})[str(idx)] = seq_bundle["bundle_version"]
                    save_progress(progress_file, progress)
                    print(f"  ✓ Paczka {idx} poprawiona ({seq_bundle['bundle_version']}).")
                else:
                    print(f"  ⚠ Zachowano oryginalne tłumaczenie paczki {idx}.")
                emit_progress(82 + int((pr_i / max(1, total_pr)) * 2), t_log("log_stage_proofread", done=pr_i, total=total_pr))
    qg_report = None
    if runtime.QUALITY_GATE_ENABLED:
        _src_texts: dict[int, str] = {}
        qg_report = run_quality_gate_and_heal(
            html_files=html_files,
            chunk_page_ranges=chunk_page_ranges,
            input_pdf=input_pdf,
            is_epub=is_epub,
            epub_data=epub_data,
            pdf_reader=reader,
            output_dir=output_dir,
            base_name=base_name,
            target_lang=target_lang,
            target_lang_name=target_lang_name,
            translation_chain=translation_chain,
            proofread_chain=proofread_chain,
            progress=progress,
            progress_file=progress_file,
            toc_translated=toc_translated,
            skipped_toc_pages=skipped_toc_pages,
            running_headers=running_headers,
            use_glossary=use_glossary,
            glossary_file=glossary_file,
            doctranslate_exe=doctranslate_exe,
            chunk_pdfs=chunk_pdfs,
            rebuild_only=(rebuild_only and not runtime.REBUILD_HEAL),
            proofread_only=runtime.PROOFREAD_ONLY,
            max_heal_passes=runtime.QUALITY_GATE_MAX_PASSES,
            src_out=_src_texts,
        )
        if not runtime.PROOFREAD_ONLY:
            try:
                from acx_core.quality.heading_labels import unify_headings

                _lab, _canon, _n_lab = unify_headings(html_files, _src_texts, toc_translated,
                                                      load_glossary_dict(glossary_file) if use_glossary else {}, running_headers)
                if _n_lab:
                    print(f"🏷️ Powtarzający się nagłówek „{_lab}”: w całej książce „{_canon}” (ujednolicono {_n_lab}).", flush=True)
            except Exception as err:
                logger.warning("Ujednolicanie nagłówków pominięte: %s", err)
        # Kontrola liczb (bez AI): zła data lub ilość czyta się gładko, więc pozostałe testy jej nie widzą
        if not runtime.PROOFREAD_ONLY and os.environ.get("AQUARIUS_NUMBER_CHECK", "1").strip() != "0":
            try:
                from acx_core.quality.number_check import run_after_gate

                _num_line = run_after_gate(html_files, _src_texts, chunk_page_ranges,
                                           ctx.get("book_backup_dir") or output_dir, base_name)
                if _num_line and qg_report:
                    qg_report["summary_line"] = f"{qg_report.get('summary_line', '')}\n{_num_line}".strip()
            except Exception as err:
                logger.warning("Kontrola liczb pominięta: %s", err)
        failed_chunks = progress.get("failed", [])

    # v1.7.9c: ETAP 4.5 — zgubione nagłówki rozdziałów (tekst jest, tytułu brak)
    if not is_epub and runtime.FIX_TOC:
        try:
            n_heads = repair_missing_chapter_headings(
                input_pdf, html_files, chunk_page_ranges, target_lang, target_lang_name, expert_chain,
                skip_pages=set(skipped_toc_pages or ()) | set(_toc_extract._TEXT_TOC_PAGES),
            )
            if n_heads:
                print(f"🧩 Przywrócono {n_heads} zgubionych nagłówków rozdziałów.")
        except Exception as e:
            print(f"⚠️ Kontrola nagłówków rozdziałów pominięta: {e}")

    # v1.7.9b: kontrola spisu treści względem oryginału (kompletność + prawdziwe strony rozdziałów)
    if not is_epub and runtime.FIX_TOC:
        try:
            toc_translated, skipped_toc_pages = audit_and_repair_toc(
                input_pdf, toc_translated, progress, progress_file, target_lang, target_lang_name,
                expert_chain, initial_glossary, skipped_toc_pages, allow_llm=True,
            )
        except Exception as e:
            print(f"⚠️ Kontrola spisu treści pominięta: {e}")

    print(f"\nSklejanie {len(html_files)} paczek w całość i synchronizacja rozdziałów...")
    emit_progress(84, t_log("log_stage_html"))
    if failed_chunks:
        print(f"\n⚠ UWAGA! Nie udało się przetłumaczyć paczek: {sorted(failed_chunks)} ⚠")

    possible_css = [
        os.path.join(script_dir, "style.css"),
        os.path.join(script_dir, "styl.css"),
        os.path.join(output_dir, "style.css"),
    ]
    css_file_path = next((p for p in possible_css if os.path.exists(p)), None)

    image_zone_css = """
    <style>
    /* v1.7.8: bloki <pre>/<code> z Doclinga (często wcięte cytaty) NIGDY nie mogą być szersze od strony —
       inaczej Chrome/Edge zmniejsza przy druku CAŁY dokument (okładka na 1/3 strony, drobny tekst). */
    pre, pre code {
        white-space: pre-wrap !important;
        overflow-wrap: anywhere;
        word-break: break-word;
    }
    pre {
        margin: 0.8em 1.5em;
        padding: 0;
        overflow: visible;
    }
    code { overflow-wrap: anywhere; }
    html, body {
        margin: 0;
        padding: 0;
    }
    @page cover-a4 {
        size: A4;
        margin: 0;
    }
    .cover-page {
        page: cover-a4;
        width: 210mm !important;
        height: 296mm !important;
        max-width: 210mm !important;
        max-height: 296mm !important;
        display: block !important;
        page-break-after: always !important;
        break-after: page !important;
        page-break-inside: avoid !important;
        margin: 0 !important;
        padding: 0 !important;
        overflow: hidden !important;
    }
    .cover-page img {
        width: 100% !important;
        height: 100% !important;
        max-width: none !important;
        max-height: none !important;
        object-fit: fill !important;
        display: block !important;
        margin: 0 !important;
    }
    .toc-page {
        page-break-after: always;
        break-after: page;
        padding: 0.4cm 0;
    }
    .toc-synced-heading {
        font-weight: 700 !important;
    }
    h1, h2, h3, h4 {
        break-inside: avoid;
        page-break-inside: avoid;
    }
    .chapter-start {
        page-break-before: always;
        break-before: page;
    }
    .toc-main-title {
        font-size: 16pt;
        border-bottom: 2px solid #2b4c7e;
        padding-bottom: 6px;
        margin-bottom: 14px;
        color: #102a43;
    }
    .toc-list {
        list-style: none;
        padding-left: 0;
        margin: 0.8em 0;
    }
    .toc-list li {
        line-height: 1.45;
    }
    .toc-list a {
        text-decoration: none;
        color: #1a1a1a;
        display: block;
    }
    .toc-list a:hover {
        text-decoration: underline;
    }
    .toc-level-1 {
        font-family: 'Segoe UI', Arial, sans-serif;
        font-weight: 700;
        font-size: 11.5pt;
        margin-top: 0.85em !important;
        padding-bottom: 3px;
        border-bottom: 1px solid #e2e8f0;
        color: #0f2942;
    }
    .toc-level-2 {
        padding-left: 1.4em;
        font-size: 10.2pt;
        margin-top: 0.25em;
        color: #2d3748;
    }
    .toc-level-2 a::before {
        content: "– ";
        color: #4a6fa5;
        font-weight: bold;
    }
    .toc-level-3 {
        padding-left: 2.6em;
        font-size: 9.6pt;
        margin-top: 0.18em;
        color: #4a5568;
    }
    .toc-level-3 a::before {
        content: "• ";
        color: #718096;
    }
    .toc-level-4 {
        padding-left: 3.6em;
        font-size: 9.2pt;
        color: #718096;
    }
    section.glossary-appendix {
        page-break-before: always;
        break-before: page;
        padding-top: 0.3cm;
    }
    table.glossary-table {
        width: 100%;
        border-collapse: collapse;
        margin-top: 1em;
        font-size: 9.5pt;
        table-layout: fixed;
        page-break-inside: auto !important;
        break-inside: auto !important;
    }
    table.glossary-table thead {
        display: table-header-group;
    }
    table.glossary-table tr {
        page-break-inside: avoid;
        break-inside: avoid;
    }
    table.glossary-table th:first-child,
    table.glossary-table td:first-child {
        width: 46%;
    }
    table.glossary-table th {
        background-color: #eef4fa;
        color: #102a43;
        font-family: 'Segoe UI', Arial, sans-serif;
        font-weight: bold;
        padding: 7px 10px;
        border: 1px solid #cbd5e1;
        text-align: left;
    }
    table.glossary-table td {
        padding: 6px 10px;
        border: 1px solid #cbd5e1;
        vertical-align: top;
    }
    table.glossary-table tr:nth-child(even) td {
        background-color: #f8fafc;
    }
    div.scene-break {
        height: 1.8em;
        line-height: 1.8em;
        font-size: 1pt;
        color: transparent;
        margin: 0;
        padding: 0;
    }
    div.index-note {
        background-color: #f4f7fb;
        border-left: 3px solid #0078D7;
        padding: 8px 12px;
        margin: 1em 0;
        font-family: 'Segoe UI', Arial, sans-serif;
        font-size: 9.5pt;
        text-align: left;
        color: #1a1a1a;
    }
    p.index-entry {
        text-indent: 0 !important;
        margin-bottom: 0.35em !important;
        text-align: left !important;
    }
    figure.image-zone {
        width: 100%;
        max-width: 16cm;
        margin: 1.2em auto;
        padding: 4px 0;
        border: none;
        background-color: #ffffff;
        box-sizing: border-box;
        text-align: center;
        page-break-inside: avoid;
        break-inside: avoid;
    }
    figure.image-zone img.scaled-img {
        max-width: 100%;
        max-height: 14cm;
        width: auto;
        height: auto;
        object-fit: contain;
        display: block;
        margin: 0 auto;
    }
    figure.image-zone figcaption.acx-fig-caption {
        font-family: inherit !important; font-size: 9.5pt !important; font-style: italic; color: #333 !important;
    }
    figure.image-zone figcaption {
        margin-top: 6px;
        font-family: 'Segoe UI', Arial, sans-serif;
        font-size: 8.5pt;
        color: #b30000;
        background-color: #fff8c4;
        text-align: center;
        font-weight: bold;
        padding: 4px 8px;
        border-radius: 3px;
    }
    figure.placeholder-zone {
        min-height: 2.5cm;
        display: flex;
        align-items: center;
        justify-content: center;
        background-color: #fffdf0;
        border: 2px dashed #cc9900;
    }
    aside.colophon-box {
        margin: 1.5em auto;
        padding: 14px 18px;
        border: 1px solid #cbd5e1;
        border-left: 4px solid #2b4c7e;
        background-color: #f8fafc;
        font-family: 'Segoe UI', Arial, sans-serif;
        font-size: 9pt;
        line-height: 1.5;
        color: #334155;
        text-align: left !important;
        page-break-inside: avoid;
        break-inside: avoid;
    }
    aside.colophon-start {
        page-break-after: always;
        break-after: page;
    }
    aside.colophon-end {
        page-break-before: always;
        break-before: page;
        margin-top: 2em;
    }
    aside.colophon-box p {
        text-indent: 0 !important;
        margin: 0.4em 0 !important;
        text-align: left !important;
    }
    aside.colophon-box a {
        color: #1d4ed8;
        text-decoration: none;
        font-weight: 600;
    }
    aside.colophon-box .colophon-license {
        font-size: 8pt;
        color: #64748b;
        border-top: 1px solid #e2e8f0;
        padding-top: 8px;
        margin-top: 8px !important;
    }
    div.math-block {
        display: block;
        text-align: center;
        margin: 0.9em auto;
        padding: 4px 0;
        overflow-x: auto;
        page-break-inside: avoid;
        break-inside: avoid;
    }
    span.math-inline {
        display: inline-block;
        vertical-align: middle;
        line-height: 1;
        margin: 0 0.08em;
    }
    div.math-block svg, span.math-inline svg {
        max-width: 100%;
        height: auto;
        vertical-align: middle;
    }
    .math-fallback {
        font-family: 'Cambria Math', 'STIX Two Math', 'DejaVu Serif', Georgia, serif;
        font-style: italic;
        background-color: #f8fafc;
        padding: 1px 4px;
        border-radius: 3px;
    }
    </style>
    """

    if not runtime.SCIENTIFIC_MODE:
        # v1.7.8: w książkach (nie naukowych) <pre> z Doclinga to wcięte cytaty/wiersze — czcionka książki, nie maszynowa
        image_zone_css += "\n<style>pre, pre code { font-family: inherit; font-size: inherit; }</style>\n"
    _pdf_h_weight = "700" if BOOK_HEADING_BOLD else "600"
    _pdf_h_under = "border-bottom: 1.5px solid #2b4c7e; padding-bottom: 3px;" if BOOK_HEADING_UNDERLINE else ""
    _pdf_h1_pt = round(BOOK_HEADING_SIZE_PT + 2.5, 1)
    _pdf_h2_pt = round(BOOK_HEADING_SIZE_PT, 1)
    _pdf_h3_pt = round(max(BOOK_FONT_SIZE_PT + 0.5, BOOK_HEADING_SIZE_PT - 1.5), 1)

    _pdf_h_border = "1.5px solid #2b4c7e" if BOOK_HEADING_UNDERLINE else "none"
    _pdf_h_pad = "3px" if BOOK_HEADING_UNDERLINE else "0"
    if css_file_path:
        with open(css_file_path, "r", encoding="utf-8") as css_f:
            custom_css = f"<style>\n{css_f.read()}\n</style>\n{image_zone_css}"
        # v1.8.0: własny styl.css ma Georgię — dla wietnamskiego nadpisz krój pełnym zestawem glifów
        if _lang_body_font_css(target_lang) != BOOK_BODY_FONT_CSS:
            custom_css += f"<style>body {{ font-family: {_lang_body_font_css(target_lang)}; }}</style>\n"
        if runtime.SCIENTIFIC_MODE:
            custom_css += "<style>body { font-variant-numeric: lining-nums tabular-nums; }</style>\n"
    else:
        _sci_num_css = " font-variant-numeric: lining-nums tabular-nums;" if runtime.SCIENTIFIC_MODE else ""
        custom_css = f"""
        <style>
        :root {{
            --acx-body-font: {_lang_body_font_css(target_lang)};
            --acx-head-font: {BOOK_HEADING_FONT_CSS};
            --acx-base-size: {BOOK_FONT_SIZE_PT:.1f}pt;
            --acx-h1-size: {_pdf_h1_pt:.1f}pt;
            --acx-h2-size: {_pdf_h2_pt:.1f}pt;
            --acx-h3-size: {_pdf_h3_pt:.1f}pt;
            --acx-h-weight: {_pdf_h_weight};
            --acx-h-border: {_pdf_h_border};
            --acx-h-pad: {_pdf_h_pad};
        }}
        @page {{ size: A4; margin: 1.5cm; }}
        @page :first {{ margin: 0; }}
        body {{ font-family: var(--acx-body-font); font-size: var(--acx-base-size); line-height: 1.55; color: #1a1a1a; text-align: justify; hyphens: auto;{_sci_num_css} }}
        h1, h2, h3, h4 {{ font-family: var(--acx-head-font); font-weight: var(--acx-h-weight) !important; text-align: left; page-break-after: avoid; break-after: avoid; margin-top: 1.25em; margin-bottom: 0.45em; }}
        h1 {{ font-size: var(--acx-h1-size); border-bottom: var(--acx-h-border); padding-bottom: var(--acx-h-pad); }}
        h2 {{ font-size: var(--acx-h2-size); border-bottom: var(--acx-h-border); padding-bottom: var(--acx-h-pad); }}
        h3, h4 {{ font-size: var(--acx-h3-size); }}
        .toc-synced-heading {{ font-weight: var(--acx-h-weight) !important; border-bottom: var(--acx-h-border); padding-bottom: var(--acx-h-pad); }}
        p {{ margin-top: 0; margin-bottom: 0.7em; text-indent: 1.2em; orphans: 3; widows: 3; }}
        h1 + p, h2 + p, h3 + p {{ text-indent: 0; }}
        p.math-block {{ text-align: center; text-indent: 0; margin: 0.35em 0 0.65em 0; }}
        p.acx-subhead {{ text-indent: 0; font-style: italic; margin: 0.8em 0 0.35em 0; page-break-after: avoid; break-after: avoid; }}
        table.acx-md-table {{ width: auto; margin: 0.8em auto; }}
        a.acx-pageref {{ color: inherit; text-decoration: none; border-bottom: 1px dotted #7a8ca8; }}
        p.acx-footnote {{ text-indent: 0; font-size: 0.86em; color: #444; margin: 0.2em 0 0.8em 0; padding-left: 0.8em; border-left: 2px solid #d5dbe5; }}
        table {{ width: 100%; border-collapse: collapse; margin: 1.2em 0; font-size: 9.5pt; page-break-inside: auto; break-inside: auto; }}
        table.glossary-table {{ table-layout: fixed; }}
        table.glossary-table th, table.glossary-table td {{ width: 50%; word-break: normal; overflow-wrap: break-word; }}
        table tr {{ page-break-inside: avoid; break-inside: avoid; }}
        th, td {{ border: 1px solid #bbb; padding: 6px 8px; text-align: left; }}
        .acx-reader-bar {{
            position: fixed; top: 12px; right: 14px; z-index: 9999;
            display: flex; align-items: center; gap: 5px;
            background: rgba(13, 34, 57, 0.92); color: #e2f1ff;
            border: 1px solid #38bdf8; border-radius: 999px;
            padding: 4px 10px; font-family: 'Segoe UI', Arial, sans-serif;
            font-size: 12px; box-shadow: 0 4px 14px rgba(0,0,0,0.28);
            opacity: 0.55; transition: opacity 0.2s ease;
        }}
        .acx-reader-bar:hover {{ opacity: 1; }}
        .acx-reader-bar button, .acx-reader-bar select {{
            background: rgba(255,255,255,0.12); color: #fff;
            border: 1px solid rgba(56,189,248,0.45); border-radius: 6px;
            padding: 2px 7px; font-size: 12px; font-weight: 700; cursor: pointer;
        }}
        .acx-reader-bar select option {{ background: #0d2239; color: #fff; }}
        @media print {{ .acx-reader-bar {{ display: none !important; }} }}
    
    </style>
        {image_zone_css}
        """
    print(
        f"🔤 Typografia: czcionka={BOOK_FONT_KEY} | tekst={BOOK_FONT_SIZE_PT:.1f}pt | "
        f"rozdziały={BOOK_HEADING_SIZE_PT:.1f}pt (bold={'TAK' if BOOK_HEADING_BOLD else 'NIE'}, "
        f"podkreślenie={'TAK' if BOOK_HEADING_UNDERLINE else 'NIE'})"
    )

    # v1.7.5 (P6): literówki terminów glosariusza w tytułach spisu treści (z zachowaniem odmiany)
    if toc_translated and use_glossary:
        try:
            toc_term_fixes = fix_toc_title_term_misspellings(toc_translated, load_glossary_dict(glossary_file))
            for old_t, new_t in toc_term_fixes:
                print(f"🔤 TOC ↔ glosariusz: „{old_t}” → „{new_t}”")
        except Exception as e_tf:
            print(f"[!] Ostrzeżenie: korekta terminów w tytułach TOC nie powiodła się: {e_tf}")

    chunk_sections = []
    section_meta: list[tuple[int, int, int, bool]] = []
    matched_anchors: dict[int, str] = {}
    matched_sec_by_toc: dict[int, int] = {}
    has_existing_index = False
    total_math_rendered = 0
    total_num_dollar = 0
    total_latex_fixed = 0
    total_latex_readable = 0
    total_math_merged = 0
    total_math_tables = 0
    total_wall_split = 0
    lost_formula_report: list[tuple[int, int]] = []
    raw_latex_report: list[tuple[int, int]] = []
    global_img_sigs: list = []

    header_refs = list(running_headers)
    for ref_cand in (display_book_title, base_name, extract_source_book_title(input_pdf, epub_data["title"] if epub_data else "")):
        n_ref = _normalize_text(ref_cand)
        if len(n_ref) >= 4 and n_ref not in header_refs:
            header_refs.append(n_ref)
    protected_toc_norms = [_normalize_text(item[1]) for item in toc_translated] if toc_translated else []
    pre_known_toc_titles = (
        [it[1] for it in toc_translated]
        + [it[3] for it in toc_translated if len(it) > 3]
        + [it[4] for it in toc_translated if len(it) > 4]
    ) if toc_translated else []

    # v1.7.9c: sklejanie „39” / „MANIFESTACJE” / „JEDNOCZESNE (I)” w jeden nagłówek
    _merge_num_heads = (not toc_translated) or _titles_have_own_numbers([it[4] if len(it) > 4 else it[1] for it in toc_translated])
    total_merged_heads = 0

    # Etap 1a: czyszczenie paczek + relokacja grafik (ZANIM przypiszemy kotwice TOC!)
    for idx in sorted(html_files.keys()):
        h_file = html_files[idx]
        with open(h_file, "r", encoding="utf-8") as f:
            raw_content = f.read()

        p_start, p_end = chunk_page_ranges.get(idx, (0, 0))
        pages_str = f"{p_start}–{p_end}"
        chunk_imgs = []
        for p_num in range(p_start, p_end + 1):
            if p_num == 1 and start_page == 1:
                continue
            chunk_imgs.extend(page_images_map.get(p_num, []))

        cleaned_html = clean_and_convert_chunk(
            raw_content,
            page_range=(p_start, p_end) if not is_epub else (0, 0),
            header_refs=header_refs if not is_epub else None,
            protected_headings=protected_toc_norms,
        )
        if _merge_num_heads:
            cleaned_html, _n_mh = merge_split_numbered_headings(cleaned_html)
            total_merged_heads += _n_mh
        if 'class="index-note"' in cleaned_html:
            has_existing_index = True

        if not is_epub and runtime.PRESERVE_SCENE_BREAKS and p_start > 0:
            break_ratios = extract_chunk_scene_break_ratios(input_pdf, p_start, p_end, pdf_reader=reader)
            cleaned_html = inject_scene_breaks(cleaned_html, break_ratios)

        # v1.7.9zo/zp (przed rozmieszczeniem grafik — podpisy „Rys. N.” jako osobne akapity): „ściana tekstu” → osobne akapity, wzory blokowe i podtytuły „Przypadek 2.”
        try:
            cleaned_html, _n_wall = split_wall_paragraphs(cleaned_html)
            total_wall_split += _n_wall
        except Exception:
            logger.debug("Failed to split wall paragraphs", exc_info=True)
        _pics = None
        if not is_epub:
            _cpdf = next((cp for cp in chunk_pdfs if cp.endswith(f"_chunk_{idx}.pdf")), "")
            _pics = load_docling_pics(_cpdf, scientific_mode=runtime.SCIENTIFIC_MODE)
        cleaned_html = relocate_html_images(
            cleaned_html, h_file, images_dir, base_name, idx, chunk_imgs, pages_str,
            page_range=(p_start, p_end) if not is_epub else (0, 0),
            global_seen_sigs=global_img_sigs,
            docling_pics=_pics,
            skipped_pages=skipped_toc_pages if not is_epub else None,
        )
        # v1.7.9zo: znaczniki zgubionych wzorów Doclinga nie mogą trafić do książki jako tekst
        if re.search(r"formula-not-decoded", cleaned_html, flags=re.I) or _LOST_FORMULA_RE.search(cleaned_html):
            _n_lf = len(re.findall(r"<!--\s*formula-not-decoded\s*-->", cleaned_html, flags=re.I)) + len(
                _LOST_FORMULA_RE.findall(re.sub(r"<!--\s*formula-not-decoded\s*-->", "", cleaned_html, flags=re.I)))
            cleaned_html = re.sub(r"<!--\s*formula-not-decoded\s*-->", "", cleaned_html, flags=re.I)
            cleaned_html = re.sub(r"\s*(?:formula-not-decoded|wz[oó]r[\s-]+nie[\s-]*odkodowany|\[formula\])\s*", " ", cleaned_html, flags=re.I)
            cleaned_html = _LOST_FORMULA_RE.sub(" ", cleaned_html)
            cleaned_html = re.sub(r"<p\b[^>]*>\s*</p>", "", cleaned_html)
            lost_formula_report.append((idx, _n_lf))
        # v1.8.1: blok $$…$$ rozcięty na akapity → jeden; bez trybu naukowego tabela array → tabela HTML
        try:
            cleaned_html, _n_mm = merge_split_display_math(cleaned_html)
            total_math_merged += _n_mm
            if not runtime.SCIENTIFIC_MODE:
                cleaned_html, _n_mt = display_math_arrays_to_tables(cleaned_html)
                total_math_tables += _n_mt
        except Exception:
            logger.debug("Failed to merge split display math", exc_info=True)
        # v2.0: sanityzacja tabel (obce znaki CJK w tabelach, uszkodzone colspan/rowspan, puste wiersze)
        # oraz samotnych śmieci OCR CJK / doklejonych pagin podręcznikowych (np. <p>米</p>, '1000 20 • Ćwiczenia')
        try:
            from acx_core.quality.text_cleaner import clean_docling_ocr_artifacts, sanitize_tables_html
            if "<table" in cleaned_html.lower():
                cleaned_html, _ = sanitize_tables_html(cleaned_html, target_lang=target_lang)
            cleaned_html, _ = clean_docling_ocr_artifacts(cleaned_html, target_lang=target_lang)
        except Exception:
            logger.debug("Failed to sanitize tables / OCR artifacts", exc_info=True)
        # v1.8.1: resztki znacznika akapitu jako tekst („p>„Dzisiaj…”)
        cleaned_html = re.sub(r"(<p\b[^>]*>)(\s*)(?:&lt;)?/?p&gt;", r"\1\2", cleaned_html)
        if runtime.FIX_SPURIOUS_LATEX:
            cleaned_html, _n_numd = strip_numeric_dollar_math(cleaned_html)
            total_num_dollar += _n_numd
            cleaned_html, _n_ltx = repair_latex_control_chars(cleaned_html)
            total_latex_fixed += _n_ltx
        if runtime.SCIENTIFIC_MODE:
            cleaned_html, m_cnt = render_latex_math_in_html(cleaned_html)
            total_math_rendered += m_cnt
        if runtime.FIX_SPURIOUS_LATEX:
            # v1.7.9zm: pozostały surowy LaTeX → czytelny zapis („$\frac{1}{60}$” → „1/60”, „x^{2}” → „x²”)
            try:
                cleaned_html, _n_rd = latex_to_readable_html(cleaned_html)
                total_latex_readable += _n_rd
            except Exception:
                logger.debug("Failed to convert LaTeX to readable HTML", exc_info=True)
        _n_raw = count_raw_latex(cleaned_html)
        if _n_raw:
            raw_latex_report.append((idx, _n_raw))

        chunk_sections.append(f'<section id="chunk-{idx}" class="chunk-{idx}">\n{cleaned_html}\n</section>')
        section_meta.append((idx, p_start, p_end, bool(chunk_imgs)))

    # v1.7.9zl: żywe paginy z numerem strony w środku akapitów („…kosztowi KRZYWIZNA KRZYWYCH 117 1 tony węgla”)
    try:
        chunk_sections, _n_rh_inline = strip_inline_running_headers(chunk_sections)
        if _n_rh_inline:
            print(f"🧹 Usunięto {_n_rh_inline} żywych pagin (tytuł + numer strony) ze środka akapitów.")
    except Exception as e_rh:
        print(f"[!] Ostrzeżenie: czyszczenie żywych pagin w akapitach pominięte: {e_rh}")

    # v1.8.1: „\n” wpisane przez model jako tekst („…Natury.\n”) → podział akapitu
    try:
        chunk_sections, _n_lit_nl = fix_literal_newlines(chunk_sections)
        if _n_lit_nl:
            print(f"🧹 Zamieniono {_n_lit_nl} dosłownych znaków „\\n” w tekście na podział akapitu.")
    except Exception as e_nl:
        print(f"[!] Ostrzeżenie: czyszczenie dosłownych „\\n” pominięte: {e_nl}")

    # v1.8.1: zdanie z końca akapitu powtórzone (innymi słowami) na początku następnego
    try:
        _n_dup_s = 0
        for _pass in (range(0) if runtime.CAREFUL_FILTERS else range(3)):
            chunk_sections, _n_ds_pass = dedupe_boundary_sentences(chunk_sections)
            _n_dup_s += _n_ds_pass
            if not _n_ds_pass:
                break
        if _n_dup_s:
            print(f"🧹 Usunięto {_n_dup_s} zdublowanych zdań na styku akapitów.")
    except Exception as e_ds:
        print(f"[!] Ostrzeżenie: usuwanie zdublowanych zdań pominięte: {e_ds}")

    # Etap 1b: KLUCZOWE — wytnij stary drukowany Spis treści (np. z cache Paczki 1) PRZED przypisywaniem zakładek TOC!
    if runtime.FIX_STRIP_HEADERS and pre_known_toc_titles:
        _pre_strip_secs = list(chunk_sections)
        chunk_sections, pre_removed_tocs = strip_duplicate_toc_from_html(chunk_sections, toc_titles=pre_known_toc_titles)
        if pre_removed_tocs:
            print(f"✂️ Usunięto zduplikowany stary Spis treści przed synchronizacją zakładek ({pre_removed_tocs} blok).")
            # v1.7.8: diagnostyka — z których paczek i ile tekstu zniknęło (kontrola, czy nie wycięto treści)
            try:
                _strip_report = []
                for _si, (_old_s, _new_s) in enumerate(zip(_pre_strip_secs, chunk_sections)):
                    if _old_s == _new_s:
                        continue
                    _o_txt = BeautifulSoup(_old_s, "html.parser").get_text(" ", strip=True)
                    _n_txt = BeautifulSoup(_new_s, "html.parser").get_text(" ", strip=True)
                    _lost = len(_o_txt) - len(_n_txt)
                    _strip_report.append((section_meta[_si][0] if _si < len(section_meta) else _si + 1, _lost, len(_o_txt)))
                for _cidx, _lost, _tot in _strip_report[:60]:
                    _flag = "  ⚠️ DUŻO" if _tot and _lost / _tot > 0.25 else ""
                    print(f"   ✂️ Paczka #{_cidx}: −{_lost} zn. z {_tot}{_flag}")
            except Exception:
                logger.debug("Failed to build stripped-text report", exc_info=True)

    if total_merged_heads:
        print(f"🧩 Sklejono {total_merged_heads} nagłówków rozdziałów rozbitych na numer i kawałki tytułu.")
    # v1.7.9c: nagłówki z numerem rozdziału, których brakuje w spisie (niekompletne zakładki oryginału)
    if toc_translated:
        try:
            toc_translated, n_gap = fill_toc_gaps_from_numbered_headings(chunk_sections, section_meta, toc_translated)
            if n_gap:
                print(f"📑 Spis treści uzupełniony o {n_gap} rozdziałów znalezionych w tekście (brakowało ich w spisie/zakładkach oryginału).")
                progress["toc_translated"] = toc_translated
                save_progress(progress_file, progress)
        except Exception as e:
            print(f"⚠️ Uzupełnianie spisu z nagłówków pominięte: {e}")

    # Etap 1c: dopasowanie realnych nagłówków w ich właściwych paczkach (±2 str., z zachowaniem kolejności!)
    if toc_translated:
        for sec_i, (idx, p_start, p_end, has_imgs) in enumerate(section_meta):
            chunk_toc_entries = []
            for toc_idx, item in enumerate(toc_translated):
                if toc_idx in matched_anchors:
                    continue
                orig_page = item[2]
                if (p_start - 2) <= orig_page <= (p_end + 2):
                    # Zachowaj kolejność: nie przypisuj późniejszego rozdziału wcześniej niż już dopasowany wcześniejszy
                    prev_sec = max((matched_sec_by_toc[k] for k in matched_sec_by_toc if k < toc_idx), default=0)
                    if sec_i < prev_sec:
                        continue
                    tr_title = item[1]
                    orig_title = item[3] if len(item) > 3 else tr_title
                    match_tr = item[4] if len(item) > 4 else tr_title
                    chunk_toc_entries.append((toc_idx, tr_title, orig_title, orig_page, match_tr))
            if not chunk_toc_entries:
                continue
            updated_sec, new_anchors = sync_headings_with_toc(
                chunk_sections[sec_i],
                chunk_toc_entries,
                page_range=(p_start, p_end),
                has_real_images=has_imgs,
                allow_fallback_anchor=False,
            )
            if new_anchors:
                chunk_sections[sec_i] = updated_sec
                matched_anchors.update(new_anchors)
                for k_anc in new_anchors:
                    matched_sec_by_toc[k_anc] = sec_i

    appendix_title = ""
    if runtime.SCIENTIFIC_MODE:
        print(f"🧪 Wzory naukowe (SVG/MathML): wyrenderowano {total_math_rendered} wyrażeń.")
    if runtime.FIX_DEDUPE:
        chunk_sections, removed_dups = deduplicate_adjacent_paragraphs(chunk_sections)
        if removed_dups:
            print(f"🧹 Usunięto zdublowane bloki/akapity: {removed_dups} szt.")

    # Etap 2: dla pozostałych niedopasowanych wpisów TOC — ścisłe szukanie MONOTONICZNE w oknie ±2 paczki, potem ciche kotwice
    if toc_translated and len(matched_anchors) < len(toc_translated):
        def _expected_sec_for_page(pg_num: int) -> int:
            for si, (_, ps, pe, _) in enumerate(section_meta):
                if ps <= pg_num <= pe:
                    return si
            return -1

        for toc_idx, item in enumerate(toc_translated):
            if toc_idx in matched_anchors:
                continue
            orig_page = item[2]
            exp_si = _expected_sec_for_page(orig_page)
            prev_si = max((matched_sec_by_toc[k] for k in matched_sec_by_toc if k < toc_idx), default=0)
            next_si = min((matched_sec_by_toc[k] for k in matched_sec_by_toc if k > toc_idx), default=len(section_meta) - 1)
            if exp_si >= 0:
                lo_si = max(prev_si, exp_si - 2)
                hi_si = min(next_si, exp_si + 2)
            else:
                lo_si, hi_si = prev_si, next_si
            entry_one = [(toc_idx, item[1], item[3] if len(item) > 3 else item[1], orig_page, item[4] if len(item) > 4 else item[1])]
            for sec_i in range(lo_si, hi_si + 1):
                _, p_start, p_end, has_imgs = section_meta[sec_i]
                updated_sec, new_anchors = sync_headings_with_toc(
                    chunk_sections[sec_i],
                    entry_one,
                    page_range=(p_start, p_end),
                    has_real_images=has_imgs,
                    allow_fallback_anchor=False,
                    strict_mode=True,
                )
                if new_anchors:
                    chunk_sections[sec_i] = updated_sec
                    matched_anchors.update(new_anchors)
                    matched_sec_by_toc[toc_idx] = sec_i
                    break

        for sec_i, (idx, p_start, p_end, has_imgs) in enumerate(section_meta):
            fallback_entries = [
                (toc_idx, item[1], item[3] if len(item) > 3 else item[1], item[2], item[4] if len(item) > 4 else item[1])
                for toc_idx, item in enumerate(toc_translated)
                if toc_idx not in matched_anchors and p_start <= item[2] <= p_end
            ]
            if not fallback_entries:
                continue
            updated_sec, new_anchors = sync_headings_with_toc(
                chunk_sections[sec_i],
                fallback_entries,
                page_range=(p_start, p_end),
                has_real_images=has_imgs,
                allow_fallback_anchor=True,
            )
            if new_anchors:
                chunk_sections[sec_i] = updated_sec
                matched_anchors.update(new_anchors)
                for k_anc in new_anchors:
                    matched_sec_by_toc[k_anc] = sec_i

    if toc_translated:
        chunk_sections, n_frag = merge_chapter_heading_fragments(chunk_sections, toc_translated)
        if n_frag:
            print(f"🧩 Nagłówki rozdziałów: usunięto {n_frag} samotnych numerów / kawałków podtytułu.")
        # v1.7.9v (Etap 4.5): nagłówki ułożone jeden pod drugim bez treści → na prawdziwe miejsce w tekście
        try:
            chunk_sections, n_mv, n_stk = relocate_stacked_toc_headings(chunk_sections, toc_translated)
            if n_stk:
                print(f"🧭 Nagłówki rozdziałów ułożone jeden pod drugim bez treści: {n_stk} — przeniesiono na właściwe miejsce: {n_mv}"
                      + ("" if n_mv >= n_stk else f" (zostało {n_stk - n_mv} — sprawdź w Analizatorze)"))
        except Exception as e_stk:
            print(f"[!] Ostrzeżenie: kontrola nagłówków ułożonych w stos pominięta: {e_stk}")
        # v1.8.1: żywa pagina z tytułem rozdziału sformatowana jako nagłówek → powtórzony nagłówek w środku rozdziału
        try:
            chunk_sections, n_rep_h, n_rep_rh = strip_repeated_chapter_headings(chunk_sections)
            if n_rep_h or n_rep_rh:
                print(f"🧹 Usunięto powtórzone nagłówki rozdziałów (żywa pagina jako nagłówek): {n_rep_h} szt.; "
                      f"żywe paginy z numerem strony: {n_rep_rh} szt.")
        except Exception as e_rep:
            print(f"[!] Ostrzeżenie: usuwanie powtórzonych nagłówków rozdziałów pominięte: {e_rep}")
    # v1.8.1: zdanie przerwane rysunkiem/podpisem → jeden akapit; akapity-kolosy → akapity
    try:
        chunk_sections, n_fig_join = rejoin_sentences_split_by_figures(chunk_sections)
        if n_fig_join:
            print(f"🧵 Sklejono {n_fig_join} zdań przerwanych rysunkiem lub podpisem (podpis przeniesiony za akapit).")
    except Exception as e_fj:
        print(f"[!] Ostrzeżenie: sklejanie zdań przerwanych rysunkiem pominięte: {e_fj}")
    try:
        chunk_sections, n_dcap = drop_repeated_captions(chunk_sections)
        if n_dcap:
            print(f"🖼️ Usunięto powtórzone podpisy rysunków: {n_dcap}.")
    except Exception as e_dc:
        print(f"[!] Ostrzeżenie: usuwanie powtórzonych podpisów pominięte: {e_dc}")
    try:
        chunk_sections, n_loi_link, n_loi = link_list_of_illustrations(chunk_sections)
        if n_loi:
            print(f"🖼️ Spis ilustracji: usunięto numery stron druku ({n_loi} poz.), linki do ilustracji: {n_loi_link}.")
    except Exception as e_loi:
        print(f"[!] Ostrzeżenie: linkowanie spisu ilustracji pominięte: {e_loi}")
    try:
        chunk_sections, n_wall_p = split_prose_walls(chunk_sections)
        if n_wall_p:
            print(f"📐 Podzielono akapity-kolosy (proza, przypisy) — nowych akapitów: {n_wall_p}.")
    except Exception as e_wp:
        print(f"[!] Ostrzeżenie: dzielenie akapitów-kolosów pominięte: {e_wp}")
    if lost_formula_report:
        print(f"⚠️ Zgubione wzory (Docling): {sum(n for _, n in lost_formula_report)} w paczkach "
              + ", ".join(f"#{c}" for c, _ in lost_formula_report[:20])
              + " — znaczniki usunięte z tekstu; przetłumacz te paczki ponownie (Analizator → 🔄).")
    if total_wall_split:
        print(f"📐 Rozbito {total_wall_split} „ścian tekstu” na akapity, wzory blokowe i podtytuły.")
    if total_num_dollar:
        print(f"🧮 Usunięto znaki $ wokół {total_num_dollar} samych liczb („$2.11$” → „2.11”).")
    if total_latex_fixed:
        print(f"🧮 Naprawiono {total_latex_fixed} wzorów LaTeX zepsutych przez model („$ rac{{dy}}{{dx}}$” → „$\\frac{{dy}}{{dx}}$”).")
    if total_math_merged or total_math_tables:
        print(f"🧮 Wzory blokowe: scalono {total_math_merged} akapitów rozciętego „$$…$$”; tabele LaTeX → tabele: {total_math_tables}.")
    if total_latex_readable:
        print(f"🧮 Zamieniono {total_latex_readable} wzorów LaTeX na czytelny zapis („$\\frac{{1}}{{60}}$” → „1/60”, „x^{{2}}” → „x²”).")
    if raw_latex_report:
        print(f"⚠️ Surowy zapis LaTeX w tekście: {sum(n for _, n in raw_latex_report)} miejsc, paczki: "
              + ", ".join(f"#{c}" for c, _ in raw_latex_report[:20])
              + " — zresetuj je w Analizatorze lub włącz tryb naukowy.")

    if use_glossary:
        final_glossary = load_glossary_dict(glossary_file)
        if final_glossary:
            appendix_html, appendix_title = build_glossary_appendix_html(
                final_glossary, target_lang, has_existing_index
            )
            if appendix_html:
                chunk_sections.append(appendix_html)
                print(f"📖 Dodano załącznik z glosariuszem na końcu książki ({len(final_glossary)} pojęć).")

    if toc_translated:
        print(f"Zsynchronizowano dokładnie {len(matched_anchors)}/{len(toc_translated)} nagłówków rozdziałów ze spisem treści.")
        toc_html, toc_meta = build_html_toc(
            toc_translated, chunk_page_ranges, start_page, matched_anchors, toc_heading, appendix_title
        )
    else:
        chunk_sections, toc_html, toc_meta = build_fallback_toc_from_html(
            chunk_sections, toc_heading, appendix_title,
            running_headers=running_headers if not is_epub else None,
        )
        if toc_meta:
            print(f"Wygenerowano awaryjny spis treści z nagłówków H1/H2 ({len(toc_meta)} pozycji).")
    if toc_html and runtime.FIX_STRIP_HEADERS:
        known_toc_titles = [t[1] for t in toc_meta] + ([it[3] for it in toc_translated if len(it) > 3] if toc_translated else [])
        chunk_sections, removed_dup_tocs = strip_duplicate_toc_from_html(chunk_sections, toc_titles=known_toc_titles)
        if removed_dup_tocs:
            print(f"✂️ Usunięto zduplikowany oryginalny Spis treści z treści książki ({removed_dup_tocs} blok).")

    # v1.7.6 (T3): zdania urwane / zaczęte od nowa na styku paczek
    try:
        chunk_sections, n_cross = merge_restarted_paragraphs_across_sections(chunk_sections)
        if n_cross:
            print(f"🧵 Scalono {n_cross} zdań rozciętych na styku paczek.")
    except Exception as e_cross:
        print(f"[!] Ostrzeżenie: scalanie zdań na styku paczek nie powiodło się: {e_cross}")

    # v1.7.9zo: „str. 27” / „Odpowiedzi na stronie 263” → klikalny link do miejsca w książce
    if not is_epub:
        try:
            chunk_sections, _n_pref = link_page_references(chunk_sections, section_meta, input_pdf)
            if _n_pref:
                print(f"🔗 Odwołania do stron oryginału zamienione na linki: {_n_pref}.")
        except Exception as e_pref:
            print(f"[!] Ostrzeżenie: linkowanie odwołań do stron pominięte: {e_pref}")

    # v1.7.9zr: spójne etykiety („Zadania IV” → „Ćwiczenia IV”) i przypisy wyjęte ze środka zdań
    try:
        chunk_sections, _n_lab = unify_structural_labels(chunk_sections)
        if _n_lab:
            print(f"🏷️ Ujednolicono etykiety strukturalne (np. „Zadania IV” → „Ćwiczenia IV”): {_n_lab}.")
        chunk_sections, _n_fn = relocate_inline_footnotes(chunk_sections)
        if _n_fn:
            print(f"📝 Przypisy wstawione w środek zdania przeniesione za zdanie: {_n_fn}.")
    except Exception as e_st:
        print(f"[!] Ostrzeżenie: etykiety/przypisy pominięte: {e_st}")

    # v1.7.5: GLOBALNA monotoniczność zakładek TOC w całym dokumencie (nie tylko w obrębie paczki)
    if toc_html and toc_meta:
        try:
            chunk_sections, toc_html, toc_meta, mono_stats = enforce_global_toc_monotonic(
                chunk_sections, toc_meta, toc_heading
            )
            if any(mono_stats.get(k) for k in ("reordered", "relocated", "dead_fixed", "p_fixed", "dups_removed")):
                print(
                    "🧭 Kolejność zakładek TOC (globalnie): "
                    f"przestawione wpisy={mono_stats['reordered']}, przeniesione kotwice={mono_stats['relocated']}, "
                    f"naprawione martwe={mono_stats['dead_fixed']}, <p>→<h2>/kotwica={mono_stats['p_fixed']}, "
                    f"zdublowane id={mono_stats['dups_removed']} | pozostało poza kolejnością: {mono_stats['remaining']}"
                )
        except Exception as e_mono:
            print(f"[!] Ostrzeżenie: globalna kontrola kolejności zakładek TOC nie powiodła się: {e_mono}")

    # v1.7.6: każdy rozdział (wpis TOC poziomu 1) od nowej strony w PDF i w osobnym pliku EPUB
    if toc_meta:
        try:
            _ch_limit = None
            if not toc_translated:
                # Fallback TOC built from every H1/H2 (e.g. manuals with 38 subheadings in 19 pages)
                # should not force page breaks when heading density exceeds ~1 heading per 2 pages.
                _est_pages = max(1, int(ctx.get("total_pages") or 0))
                _ch_limit = max(12, _est_pages // 2)
            chunk_sections, n_ch = mark_chapter_starts(
                chunk_sections, toc_meta, max_chapters=_ch_limit
            )
            if n_ch:
                print(f"📄 Rozdziały od nowej strony (PDF) i w osobnych plikach (EPUB): {n_ch}")
        except Exception as e_ch:
            print(f"[!] Ostrzeżenie: oznaczanie początków rozdziałów nie powiodło się: {e_ch}")

    ctx["chunk_sections"] = chunk_sections
    ctx["custom_css"] = custom_css
    ctx["failed_chunks"] = failed_chunks
    ctx["qg_report"] = qg_report
    ctx["raw_latex_count"] = sum(n for _, n in raw_latex_report)
    ctx["lost_formula_count"] = sum(n for _, n in lost_formula_report)
    ctx["rendered_math_count"] = total_math_rendered
    ctx["toc_html"] = toc_html
    ctx["toc_meta"] = toc_meta
