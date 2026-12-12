"""Book quality score (0-100) and penalty breakdown calculator."""
from __future__ import annotations


# ============================================================
# MODUŁ 4: OCENA PUNKTOWA (SCORE 0–100) I PORÓWNYWARKA A vs B
# ============================================================
def compute_book_quality_score(
    total_chunks: int,
    critical_count: int,
    warning_count: int,
    final_audit: dict,
    glossary_human_violations: int,
    sqlite_outdated_count: int,
    glossary_untranslated_violations: int = 0,
    toc_glossary_mismatches: int = 0,
    missing_count: int = 0,
) -> tuple[int, str, dict]:
    """Oblicza czytelną ocenę jakości 0–100 z podziałem na 4 filary."""
    if total_chunks <= 0:
        return 0, "—", {"chunks": 0, "final_file": 0, "images": 0, "glossary": 0}

    # 1. Paczki (krytyczne + brakujące + ostrzeżenia) — max kara 55 pkt
    eff_total = max(1, total_chunks + max(0, int(missing_count or 0)))
    crit_pen = min(42.0, (critical_count + max(0, int(missing_count or 0))) * max(3.5, 42.0 / eff_total))
    # v1.7.9: ostrzeżenia karane PROPORCJONALNIE do udziału paczek z ostrzeżeniami (5% paczek ≈ −2,25 pkt,
    # limit −13 przy ~29%) — duża książka nie traci punktów tylko dlatego, że ma więcej paczek.
    warn_pen = min(13.0, (warning_count / eff_total) * 45.0)
    pen_chunks = round(crit_pen + warn_pen, 1)

    # 2. Plik końcowy (HTML/PDF: objętość, TOC, kolejność zakładek, wycieki) — max kara 25 pkt
    pen_final = 0.0
    if final_audit.get("has_final_html"):
        if final_audit.get("volume_drop_pp") is not None and (
            final_audit["volume_drop_pp"] > 8.0 or (final_audit.get("final_pct") or 100.0) < 78.0
        ):
            pen_final += 12.0
        if final_audit.get("duplicate_toc_blocks", 0) > 0:
            pen_final += min(6.0, final_audit["duplicate_toc_blocks"] * 4.0)
        # v1.7.9b: niekompletny spis treści / resztki drukowanego spisu / nagłówki same na stronie
        if final_audit.get("toc_incomplete"):
            ti = final_audit["toc_incomplete"]
            miss_ratio = 1.0 - (ti.get("links", 0) / max(1, ti.get("expected", 1)))
            pen_final += round(min(10.0, 4.0 + miss_ratio * 8.0), 1)
        if final_audit.get("printed_toc_leftover", 0) >= 4:
            pen_final += 4.0
        if final_audit.get("lonely_heading_pages", 0) > 0:
            pen_final += min(3.0, final_audit["lonely_heading_pages"] * 1.0)
        if final_audit.get("lost_chapter_headings"):
            pen_final += min(8.0, 2.0 + len(final_audit["lost_chapter_headings"]) * 0.5)
        if final_audit.get("double_numbered_headings", 0) > 0:
            pen_final += 2.0
        if final_audit.get("lone_number_headings", 0) > 0:
            pen_final += min(2.0, final_audit["lone_number_headings"] * 0.5)
        if final_audit.get("stacked_headings", 0) > 0:
            pen_final += min(6.0, 1.0 + final_audit["stacked_headings"] * 0.3)
        if final_audit.get("raw_latex", 0) > 0:
            pen_final += min(3.0, final_audit["raw_latex"] * 0.2)
        if final_audit.get("wall_text", 0) > 0:
            pen_final += min(8.0, 1.0 + final_audit["wall_text"] * 0.25)
        if final_audit.get("dup_sentences", 0) > 0:
            pen_final += min(3.0, final_audit["dup_sentences"] * 0.3)
        if final_audit.get("fig_refs", 0) >= 5 and final_audit.get("fig_images", 0) < 0.5 * final_audit["fig_refs"]:
            pen_final += round(min(10.0, 10.0 * (1.0 - final_audit["fig_images"] / max(1, final_audit["fig_refs"]))), 1)
        if final_audit.get("garbled_math", 0) > 0:
            pen_final += min(4.0, 1.0 + final_audit["garbled_math"] * 0.05)
        if final_audit.get("dead_page_refs", 0) > 0:
            pen_final += min(2.0, final_audit["dead_page_refs"] * 0.02)
        if final_audit.get("label_inconsistency", 0) > 0:
            pen_final += 1.0
        if final_audit.get("bookmarks_clustered"):
            pen_final += 6.0
        if final_audit.get("toc_dead_links", 0) > 0:
            pen_final += min(6.0, final_audit["toc_dead_links"] * 2.0)
        if final_audit.get("toc_out_of_order", 0) > 0:
            pen_final += min(8.0, final_audit["toc_out_of_order"] * 3.0)
        if final_audit.get("json_leak_final"):
            pen_final += 8.0
        if final_audit.get("think_leak_final", 0) > 0:
            pen_final += 5.0
        if final_audit.get("lost_formulas_final", 0) > 0:
            pen_final += round(min(14.0, 2.0 + final_audit["lost_formulas_final"] * 0.6), 1)
        if final_audit.get("running_header_leaks", 0) > 0:
            pen_final += min(4.0, final_audit["running_header_leaks"] * 0.5)
    if final_audit.get("pdf_bookmarks_out_of_order", 0) > 0:
        pen_final += min(8.0, final_audit["pdf_bookmarks_out_of_order"] * 3.0)
    # v1.7.5: rzeczywisty audyt wyrenderowanego PDF
    pdf_aud = final_audit.get("pdf_audit") or {}
    if pdf_aud.get("checked"):
        if pdf_aud.get("cover_issue"):
            pen_final += 6.0
        if pdf_aud.get("glossary_vertical_runs", 0) > 0:
            pen_final += 4.0
        if pdf_aud.get("bookmarks_missing"):
            pen_final += 4.0
        if pdf_aud.get("bookmarks_blank_targets", 0) > 0:
            pen_final += min(4.0, pdf_aud["bookmarks_blank_targets"] * 1.0)
    pen_final = round(min(25.0, pen_final), 1)

    # 3. Grafiki i podpisy AI — max kara 10 pkt
    imgs = final_audit.get("images") or {}
    pen_img = 0.0
    pen_img += imgs.get("missing_files", 0) * 3.0
    pen_img += imgs.get("visual_duplicates", 0) * 1.5
    pen_img += imgs.get("debug_captions", 0) * 1.0
    pen_img += imgs.get("caption_collisions", 0) * 2.0
    pen_img += imgs.get("ocr_noise_near_img", 0) * 0.6
    pen_img += min(3.0, ((final_audit.get("pdf_audit") or {}).get("image_word_leaks", 0) or 0) * 0.5)
    pen_img = round(min(10.0, pen_img), 1)

    # 4. Glosariusz i SQLite — max kara 10 pkt
    # v1.7.5: dynamiczny glosariusz AI dopisuje pojęcia w locie i naturalnie zmienia hash SQLite —
    # gdy faktycznych błędów terminologii (stare terminy kol. 2 + nieprzetłumaczone) jest 0,
    # licznik nieaktualnych paczek SQLite jest wyłącznie informacją w raporcie (bez kary).
    real_term_errors = int(glossary_human_violations or 0) + int(glossary_untranslated_violations or 0)
    # v1.7.6: historia SQLite karze najwyżej -2 (sam hash zmienia się w locie); błędy terminów karane osobno
    sqlite_pen = min(2.0, sqlite_outdated_count * 0.5) if real_term_errors > 0 else 0.0
    untr_pen = min(4.0, max(0, int(glossary_untranslated_violations or 0)) * 0.3)
    toc_gl_pen = min(3.0, max(0, int(toc_glossary_mismatches or 0)) * 0.5)
    pen_gloss = round(min(10.0, glossary_human_violations * 1.5 + untr_pen + sqlite_pen + toc_gl_pen), 1)

    score = int(round(max(0.0, min(100.0, 100.0 - pen_chunks - pen_final - pen_img - pen_gloss))))
    if score >= 95:
        grade = "A+"
    elif score >= 88:
        grade = "A"
    elif score >= 75:
        grade = "B"
    elif score >= 60:
        grade = "C"
    else:
        grade = "D"

    breakdown = {
        "chunks_penalty": pen_chunks,
        "final_penalty": pen_final,
        "images_penalty": pen_img,
        "glossary_penalty": pen_gloss,
    }
    return score, grade, breakdown


