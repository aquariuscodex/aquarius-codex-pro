"""Regression tests for all issues discovered in the K1/K3/K4/K5 comparative audit (Stages 1-4)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from PIL import Image
import numpy as np
import pytest

from acx_core.builders import html_postprocess, toc_builder, toc_extract
from acx_core.extractors import image_layout, layout_cleaner, media_extractor, pypdf_fallback
from acx_core.llm import workers
from acx_core.quality import quality_gate, text_cleaner
from acx_core.shared import latex


# ---------------------------------------------------------------------------
# Stage 1: Assembler, image ordering, TOC, title capitalization
# ---------------------------------------------------------------------------

def test_relocate_html_images_preserves_latex_equation_before_caption(tmp_path):
    img_dir = tmp_path / "imgs"
    img_dir.mkdir()
    Image.new("RGB", (200, 120), (240, 240, 240)).save(img_dir / "strona_021_rys_1_fig51.png")

    html = (
        "<p>Zatem zapisujemy, jako równanie krzywej narysowanej na Rys. 51,</p>"
        r"<p>$$y = \frac{1}{10}x^2 + C.$$</p>"
        "<p>Rys. 51.</p>"
    )
    out = image_layout.relocate_html_images(
        html, str(tmp_path / "chunk_5.html"), str(img_dir), "imgs", 5,
        ["strona_021_rys_1_fig51.png"], "21-23", page_range=(21, 23),
    )
    assert r"\frac{1}{10}x^2 + C." in out
    assert "strona_021_rys_1_fig51.png" in out


def test_relocate_html_images_maps_docling_pages_with_skipped_toc_and_preserves_leftover_order(tmp_path):
    img_dir = tmp_path / "imgs"
    img_dir.mkdir()
    for idx_i, name in enumerate(["strona_004_img_1.png", "strona_004_img_2.png", "strona_004_img_3.png"]):
        arr_i = np.full((100, 180, 3), 240, dtype=np.uint8)
        if idx_i == 0:
            arr_i[10:90, 10:60] = (20, 20, 20)
        elif idx_i == 1:
            arr_i[10:40, 10:170] = (20, 20, 20)
        else:
            arr_i[50:95, 90:175] = (20, 20, 20)
        Image.fromarray(arr_i).save(img_dir / name)

    # 1) Docling slot on relative page 1 with skipped_pages={1,2,3} maps to real page 4
    html_slots = (
        "<p>Akapit pierwszy wprowadzający.</p>"
        '<div class="docling-image-slot"></div>'
        "<p>Akapit drugi pod ilustracją.</p>"
        "<p>Akapit trzeci zamykający.</p>"
    )
    out_slots = image_layout.relocate_html_images(
        html_slots, str(tmp_path / "chunk_1.html"), str(img_dir), "imgs", 1,
        ["strona_004_img_1.png"], "1-5", page_range=(1, 5),
        docling_pics=[{"page": 1, "bbox": [50, 400, 250, 280]}],
        skipped_pages={1, 2, 3},
    )
    assert "strona_004_img_1.png" in out_slots
    assert "docling-image-slot" not in out_slots

    # 2) Leftovers anchored to same paragraph keep natural order img_1 -> img_2 -> img_3 (not reversed!)
    html_no_slots = "<p>Akapit 1.</p><p>Akapit 2.</p><p>Akapit 3.</p><p>Akapit 4.</p>"
    out_left = image_layout.relocate_html_images(
        html_no_slots, str(tmp_path / "chunk_1.html"), str(img_dir), "imgs", 1,
        ["strona_004_img_1.png", "strona_004_img_2.png", "strona_004_img_3.png"],
        "1-5", page_range=(1, 5), skipped_pages={1, 2, 3},
    )
    p1 = out_left.index("strona_004_img_1.png")
    p2 = out_left.index("strona_004_img_2.png")
    p3 = out_left.index("strona_004_img_3.png")
    assert p1 < p2 < p3


def test_deduplicate_adjacent_paragraphs_keeps_distinct_headings_separated_by_list():
    sec = (
        "<h2>ROŚLINY JADALNE STREFY UMIARKOWANEJ</h2>"
        "<ul><li>Kasztan</li><li>Mniszek lekarski</li></ul>"
        "<h2>ROŚLINY JADALNE STREFY TROPIKALNEJ</h2>"
        "<ul><li>Bambus</li><li>Kokos</li></ul>"
    )
    out_secs, removed = text_cleaner.deduplicate_adjacent_paragraphs([sec])
    assert removed == 0
    assert "STREFY UMIARKOWANEJ" in out_secs[0]
    assert "STREFY TROPIKALNEJ" in out_secs[0]


def test_toc_numbering_preserves_section_numbers_and_fallback_filters_noise():
    # K1: "1.4 Pomiary" must not become "1. 1.4 Pomiary"
    numbered = toc_builder.apply_toc_numbering([[1, "1.4 Pomiary", 2, "1.4 Measurements"]])
    assert numbered[0][1] == "1.4 Pomiary"

    # K3 & K5: fallback TOC filters WARNING/UWAGA/POPRAWKI/errata/running headers/duplicates and builds hierarchy
    parts = [(
        "<h2>POPRAWKI.</h2>"
        "<h2>STRONA 14, l. 20, za Leiligen czytaj heiligen.</h2>"
        "<h2>RĘKOPISY.</h2>"
        "<h2>ROZDZIAŁ 7 - ROZPALANIE OGNIA</h2>"
        "<h2>OSTRZEŻENIE</h2>"
        "<h2>UWAGA</h2>"
        "<h2>Zapałki</h2>"
        "<h2>Wodorosty</h2>"
        "<h2>Wodorosty</h2>"
        "<h2>ROŚLINY JADALNE STREFY UMIARKOWANEJ</h2>"
        "<h2>Krzesiwo</h2><h2>Bateria</h2><h2>Szkło powiększające</h2><h2>Tipi</h2><h2>Daszek</h2>"
        "<h2>Piramida</h2><h2>Gwiazda</h2><h2>Kanał</h2>"
    )]
    _, _, toc_meta = toc_builder.build_fallback_toc_from_html(
        parts, "Spis treści", running_headers={"rękopisy"},
    )
    titles = [t[1] for t in toc_meta]
    assert not any("OSTRZEŻENIE" in t or "UWAGA" in t or "POPRAWKI" in t or "STRONA 14" in t or "RĘKOPISY" in t for t in titles)
    assert titles.count("Wodorosty") == 1
    lvl_by_title = {t[1]: t[0] for t in toc_meta}
    assert lvl_by_title["ROZDZIAŁ 7 - ROZPALANIE OGNIA"] == 1
    assert lvl_by_title["ROŚLINY JADALNE STREFY UMIARKOWANEJ"] == 1
    assert lvl_by_title["Zapałki"] == 2


def test_capitalize_book_title():
    assert toc_extract._capitalize_book_title("chemia 2e") == "Chemia 2e"
    assert toc_extract._capitalize_book_title("iPhone w praktyce") == "iPhone w praktyce"


# ---------------------------------------------------------------------------
# Stage 2: LaTeX repair, bare exponents, reflow hyphens, boundary overlap, QG
# ---------------------------------------------------------------------------

def test_rejoin_sentences_split_by_figures_does_not_reorder_plain_paragraphs():
    sec = (
        "<p>To jest długie urwane wyrażenie matematyczne bez figury w okolicy v²</p>"
        "<p>Ponieważ oba te reszty są nieskończenie małe, możemy je pominąć.</p>"
        "<p>Mamy zatem:</p>"
        "<p>co można zapisać jako wynik końcowy.</p>"
    )
    out, fixed = html_postprocess.rejoin_sentences_split_by_figures([sec])
    assert fixed == 0
    assert out[0].index("Ponieważ oba te reszty") < out[0].index("co można zapisać jako")


def test_broken_display_math_and_bare_exponents_converted_cleanly():
    raw = r"<p>$$\overline{\frac{u $$- \frac{du \cdot dv}{v} + \frac{u \cdot dv \cdot dv}{v^2}$</p>"
    merged, n_m = latex.merge_split_display_math(raw)
    assert n_m == 0
    readable, _ = latex.latex_to_readable_html(merged)
    assert r"\overline" not in readable
    assert r"\frac" not in readable

    sci_html = "<p>Masa to 2,98 · 10^5 kg oraz 2,5 · 10^-6 kg.</p>"
    sci_out, n_rd = latex.latex_to_readable_html(sci_html)
    assert n_rd >= 2
    assert "10⁵" in sci_out
    assert "10⁻⁶" in sci_out


def test_reflow_pdf_source_text_strips_soft_line_hyphens():
    raw = "You must hunt for that curious cub called dy/dx. The process is called dif-\nferentiating, and ei-\nther way works."
    out = workers.reflow_pdf_source_text(raw)
    assert "differentiating" in out
    assert "either" in out
    assert "dif-" not in out
    assert "ei-" not in out


def test_trim_block_boundary_overlap_handles_uppercase_and_li_duplicates():
    prev_blk = "<p>Ozdobione inicjałami. Na welinie; z XIV wieku. Mały Quarto. [15,681.]</p>"
    next_blk = "<ul><li>Na welinie; z XIV wieku. Mały format czwartkowy (Quarto). [15,681.]</li><li>Kolejny wpis katalogowy.</li></ul>"
    trimmed, did = layout_cleaner._trim_block_boundary_overlap(prev_blk, next_blk)
    assert did is True
    assert "15,681" not in trimmed
    assert "Kolejny wpis katalogowy." in trimmed


def test_quality_gate_detects_rejected_proofread_blocks_odd_dollars_and_li_dups(tmp_path):
    p = tmp_path / "chunk_1.html"
    p.write_text(
        "<html><body>"
        "<p>Normalny akapit po polsku o wystarczającej długości, żeby przejść kontrolę języka.</p>"
        "<ul>"
        "<li>Relacja z turniejów w Norymberdze z pełnym opisem herbowym i barwnymi postaciami.</li>"
        "<li>Relacja z turniejów w Norymberdze z pełnym opisem herbowym i barwnymi postaciami.</li>"
        "</ul>"
        "<p>$$x = y + z</p>"
        "<!-- ACX_PROOFREAD_REJECTED_BLOCKS:1 -->"
        "</body></html>",
        encoding="utf-8",
    )
    res = quality_gate._qg_audit_single_chunk(str(p), "", "pl")
    warns = " | ".join(res["warn"])
    assert "odrzucony pod-blok korekty AI" in warns
    assert "niedomknięte wzory blokowe $$" in warns
    assert "zdublowane akapity" in warns


# local sample books (TEST/ is not in the repository: these tests are skipped in a clean clone)
_SAMPLES = Path(__file__).resolve().parents[1] / "TEST" / "paczki_testowe" / "01_pl_PL"


# ---------------------------------------------------------------------------
# Real PDF regression checks (K1 script restoration + K4 vector cropping)
# ---------------------------------------------------------------------------

def test_k1_real_pdf_script_restoration():
    k1_pdf = _SAMPLES / "K1_chemistry-2e_-_WEB_15str.pdf"
    if not k1_pdf.is_file():
        pytest.skip("K1 test PDF not present")
    smap = pypdf_fallback.pdf_script_map(str(k1_pdf), 11, 15)
    sample = "1 10 -15 s | 1 10 3 m | 3 10 6 Hz | 8 10 9 lat | H2 i O2 i H2O | 103 strony"
    out, n = pypdf_fallback.restore_scripts_in_text(sample, smap)
    assert n >= 7
    assert "10⁻¹⁵" in out and "10³" in out and "10⁶" in out and "10⁹" in out
    assert "H₂" in out and "O₂" in out and "H₂O" in out
    assert "103 strony" in out


def test_k4_real_pdf_vector_figures_clean_crop(tmp_path):
    k4_pdf = _SAMPLES / "K4_Calculus_made_easy_3str.pdf"
    if not k4_pdf.is_file():
        pytest.skip("K4 test PDF not present")
    pm: dict[int, list[str]] = {}
    n = media_extractor.extract_vector_figures(str(k4_pdf), str(tmp_path), pm)
    assert n == 6
    assert pm[15] == ["strona_015_rys_1_fig46.png"]
    assert pm[17] == ["strona_017_rys_1_fig47.png"]  # inline triangle strona_017_rys_2 must be skipped
    with Image.open(tmp_path / "strona_015_rys_1_fig46.png") as im:
        assert im.height <= 120  # no 3 lines of prose above the brace


# ---------------------------------------------------------------------------
# Stage 4: AIOCR Translator guards (API v1 unchanged)
# ---------------------------------------------------------------------------

def _import_aiocr():
    aiocr_dir = str(Path(__file__).resolve().parent.parent / "AIOCR Translator")
    if aiocr_dir not in sys.path:
        sys.path.insert(0, aiocr_dir)
    import aiocr_api, aiocr_filters, aiocr_render, aiocr_translate
    return aiocr_api, aiocr_filters, aiocr_render, aiocr_translate


def test_aiocr_element_symbol_at_and_fuzzy_iupac():
    _, flt, _, _ = _import_aiocr()
    assert flt.no_translate_reason("At") == "wzór chemiczny"
    assert flt.no_translate_reason("AT") == ""
    assert flt.no_translate_reason("No") == ""  # must still translate No -> Nie on flowcharts
    assert flt.lookup_iupac_fuzzy("eodymium", "pl") == "neodym"
    assert flt.lookup_iupac_fuzzy("praseody", "pl") == "prazeodym"
    assert flt.lookup_iupac_fuzzy("prosium", "pl") == "dysproz"
    assert flt.lookup_iupac_fuzzy("tellurium", "pl") == "tellur"
    assert flt.lookup_iupac_fuzzy("thulium", "pl") == "tul"
    assert flt.lookup_iupac_fuzzy("ytterbium", "pl") == "iterb"


def test_aiocr_7g4_rejects_arabic_switch_and_truncation():
    _, _, _, tr = _import_aiocr()
    arr = np.full((60, 300, 3), 255, dtype=np.uint8)
    # Paint dark text pixels crossing right edge x=119 into x=120..128 so [7G.4] detects a genuinely clipped glyph
    arr[22:30, 117:127] = (20, 20, 20)
    im = Image.fromarray(arr)
    ink = np.zeros((60, 300), dtype=bool)
    ink[22:30, 117:127] = True

    class _MockAI:
        def __init__(self, replies):
            self._r = replies
            self.calls = 0
        def read_snippets(self, crops):
            self.calls += 1
            return list(self._r[:len(crops)])

    def _mk_block(txt):
        ln = {"box": [20, 20, 119, 32], "h": 12, "text": txt, "comps": []}
        return [{"box": [20, 20, 119, 32], "lines": [ln], "vertical": False, "angled": False}]

    # Arabic hallucination rejected
    ai1 = _MockAI(["فَرَدٍ"])
    b1 = _mk_block("Figure 4-4. Application of tourniquet")
    tr.extend_clipped_text_lines(b1, im, ink, ai=ai1)
    assert ai1.calls == 1
    assert b1[0]["lines"][0]["text"] == "Figure 4-4. Application of tourniquet"

    # Severe truncation ('4') rejected
    ai2 = _MockAI(["4"])
    b2 = _mk_block("4 K 20 Ca 21 Sc 22 Ti")
    tr.extend_clipped_text_lines(b2, im, ink, ai=ai2)
    assert ai2.calls == 1
    assert b2[0]["lines"][0]["text"] == "4 K 20 Ca 21 Sc 22 Ti"

    # Real extension accepted
    ai3 = _MockAI(["promethium"])
    b3 = _mk_block("methium")
    tr.extend_clipped_text_lines(b3, im, ink, ai=ai3)
    assert ai3.calls == 1
    assert b3[0]["lines"][0]["text"] == "promethium"


def test_aiocr_grow_frame_respects_colored_object_in_vertical_margin():
    _, _, rnd, _ = _import_aiocr()
    arr = np.full((60, 200, 3), 255, dtype=np.uint8)
    # Red oxygen atom sitting in the top margin of frame (y=12..16), outside text box (y=18..30)
    arr[12:17, 100:120] = (220, 30, 30)
    occ = np.zeros((60, 200), dtype=bool)
    blk = {
        "frame": [40, 12, 90, 34],
        "box": [44, 18, 86, 30],
        "bg": (255, 255, 255),
        "lines": [{"h": 12, "box": [44, 18, 86, 30]}],
    }
    grown = rnd.grow_frame(blk, occ, arr, "left")
    assert grown[2] <= 98  # must stop before the red sphere at x=100


def test_aiocr_api_glossary_merges_default_and_book_override(tmp_path):
    api, _, _, _ = _import_aiocr()
    assert api.AIOCR_API_VERSION == "1"
    g_empty, tmp_e = api._prepare_glossary_file([], str(tmp_path))
    assert tmp_e is None
    if os.path.isfile(api.DEFAULT_GLOSSARY_PATH):
        assert g_empty == api.DEFAULT_GLOSSARY_PATH

    g_merged, tmp_m = api._prepare_glossary_file([("aluminum", "aluminium"), ("custom_term", "własny")], str(tmp_path))
    try:
        content = Path(g_merged).read_text(encoding="utf-8")
        assert "aluminum = aluminium" in content
        assert "custom_term = własny" in content
        if os.path.isfile(api.DEFAULT_GLOSSARY_PATH):
            assert "kindling =" in content.lower()
    finally:
        if tmp_m and os.path.exists(tmp_m):
            os.remove(tmp_m)


# ---------------------------------------------------------------------------
# Stage 5: Nightly batch regression fixes (_compat_exports, K3 QG, sample TOC)
# ---------------------------------------------------------------------------

def test_compat_exports_load_docling_pics_accepts_scientific_mode(tmp_path):
    import json
    import acx_core._compat_exports as compat

    chunk_pdf = tmp_path / "book_PL_chunk_1.pdf"
    chunk_pdf.write_bytes(b"%PDF-1.4\n")
    sci_pics = [{"page": 1, "bbox": [10, 20, 100, 120]}]
    reg_pics = [{"page": 2, "bbox": [30, 40, 150, 180]}]
    Path(str(chunk_pdf) + ".docling_sci_pics.json").write_text(json.dumps(sci_pics), encoding="utf-8")
    Path(str(chunk_pdf) + ".docling_pics.json").write_text(json.dumps(reg_pics), encoding="utf-8")

    assert compat.load_docling_pics(str(chunk_pdf), scientific_mode=True) == sci_pics
    assert compat.load_docling_pics(str(chunk_pdf), scientific_mode=False) == reg_pics
    assert compat.load_docling_pics(str(chunk_pdf)) in (sci_pics, reg_pics)


def test_quality_gate_allows_k3_catalog_names_folios_and_quoted_titles(tmp_path):
    src_ocr = (
        "Nicholas Felton of Stretham, f. 1; - Mr. Crossland of Bottisham, f. 3 b.; "
        "- Richard Peacock of Swaffham Prior, f. 4 b.; - Dr. Nicholas Gray of Castle. "
        "Calendarium, f. 2; - Psalterium ad usum ecclesi accommodatum, cum lectionibus, hymnis, et collectis, f. 8; "
        "- Cantica sacra, f. 181 b.; - Symbolum Athanasii, f. 193 b.; - Precationes breves, et collectae, f. "
        "BrLdNisse und beschreibungen aller zu den Hutten und Bergbau gehorigen Beamten und Bergleuten; zusammen getragen vom R. P."
    )
    html_p = tmp_path / "k3_chunk.html"
    html_p.write_text(
        "<html><body>"
        "<p>Nicholas Felton ze Stretham, f. 1; – Mr. Crossland z Bottisham, f. 3 b.; "
        "– Richard Peacock ze Swaffham Prior, f. 4 b.; – dr Nicholas Gray z Zamku</p>"
        "<ul>"
        "<li>CaLeNDARium, f. 2; — Psalterium ad usum ecclesi accommodatum, cum lectionibus, hymnis, et collectis, f. 8; "
        "— Cantica sacra, f. 181 b.; — Symbolum Athanasii, f. 193 b.; — Precationes breves, et collectæ, f.</li>"
        "<li>„BrLdNisse und beschreibungen aller zu den Hütten und Bergbau gehörigen Beamten und Bergleuten; zusammen getragen vom R. P.</li>"
        "</ul>"
        "<p>BrLdNisse i opisy wszystkich urzędników i górników należących do hut i górnictwa; zebrane przez R.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    res = quality_gate._qg_audit_single_chunk(str(html_p), src_ocr, "pl")
    assert res["crit"] == []

    # Genuine untranslated lowercase English prose must still be caught as ORIG/EN
    bad_p = tmp_path / "bad_chunk.html"
    untranslated = (
        "When the commissioners examined witnesses from several parishes during the summer months, "
        "they recorded every complaint against delinquent ministers and ordered immediate sequestration "
        "of their benefices until further parliamentary review could take place."
    )
    bad_p.write_text(f"<html><body><p>{untranslated}</p></body></html>", encoding="utf-8")
    bad_res = quality_gate._qg_audit_single_chunk(str(bad_p), untranslated, "pl")
    assert bad_res["crit"], "Genuine untranslated English paragraph must trigger critical QG failure"


def test_k1_sample_printed_toc_count_ignores_out_of_range_chapters():
    from acx_core.builders import toc_repair

    k1_pdf = _SAMPLES / "K1_chemistry-2e_-_WEB_15str.pdf"
    if not k1_pdf.is_file():
        pytest.skip("K1 test PDF not present")
    n_pr = toc_repair._count_printed_toc_entries(str(k1_pdf))
    assert n_pr <= 2


# ---------------------------------------------------------------------------
# Stage 6: Vision Audit 2.0 Tool Matrix (AUTO/MANUAL), Direct Vision+LaTeX & UI scaling
# ---------------------------------------------------------------------------

def test_vision_audit_tools_matrix_decides_per_regime():
    from acx_core.extractors.vision_audit import compute_tools_matrix

    # K4 math book (>=50% formulas): direct Vision+LaTeX ON, slow Docling formula_enrichment OFF
    m_math = compute_tools_matrix(span_pages=5, formulas_pages=3, figures=1, regime="formulas_tables", book_kind="scientific")
    assert m_math["vision_direct_latex"] is True
    assert m_math["docling_formula_enrichment"] is False
    assert "docling_formula_enrichment" in m_math["tools_off"]
    assert m_math["pdf_script_restore"] is True
    assert m_math["qg_profile"] == "scientific_calc"

    # K3 historical scan (>=50% scanned, 0 formulas, 0 figures): OCR ON, vector_crop/scripts/aiocr OFF, catalog QG
    m_scan = compute_tools_matrix(span_pages=5, scanned_pages=5, regime="scanned", book_kind="nonfiction")
    assert m_scan["docling_ocr"] is True
    assert m_scan["vision_direct_latex"] is False
    assert m_scan["vector_crop"] is False
    assert m_scan["pdf_script_restore"] is False
    assert m_scan["aiocr_labels"] is False
    assert m_scan["qg_profile"] == "catalog_citations"

    # K6 plain text: heavy math/image tools extinguished
    m_plain = compute_tools_matrix(span_pages=5, regime="plain_text", book_kind="nonfiction")
    assert m_plain["vision_direct_latex"] is False
    assert m_plain["docling_ocr"] is False
    assert m_plain["pdf_script_restore"] is False
    assert m_plain["vector_crop"] is False
    assert m_plain["aiocr_labels"] is False
    assert m_plain["qg_profile"] == "prose"


def test_book_plan_includes_tools_matrix_and_manual_toggle(tmp_path):
    from acx_core.shared.book_plan import build_book_plan, load_book_plan_pair, save_book_plan_pair, set_stage_tool_override

    profile = {"kind": "scientific", "figures": 2, "pages_seen": list(range(1, 11))}
    page_audit = {
        "zakresy": [
            {"start_page": 1, "end_page": 5, "kind": "plain_text", "description": "wstęp", "formulas_pages": 0, "tables_pages": 0, "figures": 0, "scanned_pages": 0},
            {"start_page": 6, "end_page": 10, "kind": "formulas_tables", "description": "równania", "formulas_pages": 4, "tables_pages": 1, "figures": 2, "scanned_pages": 0, "scientific": True},
        ]
    }
    plan = build_book_plan(
        book_profile=profile,
        page_audit=page_audit,
        recs=["scientific", "translate_image_labels"],
        toc_meta=[(1, "Wstęp", 1, "Intro"), (1, "Rachunek", 6, "Calculus")],
        chunk_page_ranges={1: (1, 5), 2: (6, 10)},
        book_title="CalculusTest",
    )
    st_2a = next(s for s in plan["stages"] if s["id"] == "2A")
    st_2b = next(s for s in plan["stages"] if s["id"] == "2B")
    assert st_2a["recipe"]["tools"]["vision_direct_latex"] is False
    assert st_2b["recipe"]["tools"]["vision_direct_latex"] is True
    assert "Vision+LaTeX" in st_2b["recipe_text"]

    md_p = str(tmp_path / "plan_ksiazki_etapy.md")
    js_p = str(tmp_path / "plan_ksiazki.json")
    save_book_plan_pair(plan, md_p, js_p)
    assert "NARZĘDZIA:" in Path(md_p).read_text(encoding="utf-8")

    # Manual override toggles vision_direct_latex ON for 2A
    set_stage_tool_override(plan, "2A", "vision_direct_latex", True, md_path=md_p, json_path=js_p)
    reloaded = load_book_plan_pair(md_p, js_p)
    r_2a = next(s for s in reloaded["stages"] if s["id"] == "2A")
    assert r_2a["recipe"]["tools"]["vision_direct_latex"] is True
    assert "Vision+LaTeX" in r_2a["recipe_text"]


def test_stage_vision_direct_latex_skips_slow_docling(tmp_path, monkeypatch):
    from acx_core import runtime
    from acx_core.extractors import vision_audit

    docling_calls = []
    monkeypatch.setattr(workers, "extract_pdf_markdown_docling", lambda *a, **kw: (docling_calls.append(1) or ""))
    monkeypatch.setattr(workers, "extract_pages_raw_text", lambda *a, **kw: "Differentiate y = x^2 + c.")
    monkeypatch.setattr(
        vision_audit,
        "vision_translate_pdf_pages",
        lambda *a, **kw: "## Rozdział VI\n\nZróżniczkujmy równanie $$y = x^2 + c.$$",
    )
    monkeypatch.setattr(vision_audit, "_FORMULA_VISION_CHAIN", [{"model_id": "test-vision", "api_url": "http://127.0.0.1:1234/v1", "api_key": "local"}])
    monkeypatch.setattr(runtime, "STAGE_VISION_DIRECT_LATEX", True)
    workers._VISION_MD_CACHE.clear()

    out_html = tmp_path / "chunk_1_fallback.html"
    dummy_pdf = tmp_path / "dummy.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4\n")
    ok = workers.translate_chunk_fallback_llm(
        str(dummy_pdf), 1, 5, "pl", "Polish",
        "https://translate.googleapis.com", "", "google-translate",
        str(out_html), use_google_free=True, chunk_pdf_path=str(dummy_pdf),
    )
    assert ok is True
    assert docling_calls == [], "Docling must not be invoked when STAGE_VISION_DIRECT_LATEX is active"
    assert "x^2 + c" in out_html.read_text(encoding="utf-8")


def test_gui_scaling_auto_manual_controls_and_all_4_languages(tmp_path, monkeypatch):
    import json
    import acx_gui.translator_api as tr_mod
    import acx_gui.translator_config as cfg_mod
    from acx_gui.ui_loader import load_ui_html

    rendered = load_ui_html("translator", {"__LOGO_HTML__": "<img/>", "__APP_VERSION__": "2.2.0"})
    for elem in (
        "ui-scale-sel",
        "btn-audit-ctrl",
        "btn-plan-tools-mode",
        "bp-mode-switch",
        "bp-tools",
        "prof-menu.open-up",
        "max-height: calc(100% - 20px)",
    ):
        assert elem in rendered, f"Missing UI element/rule: {elem}"

    required_i18n = {
        "tip_vision_ctrl_title",
        "tip_ui_scale_title",
        "plan_tools_auto",
        "plan_tools_manual",
        "bp_tool_vision_latex",
        "bp_tool_dense",
    }
    for lang_code in ("pl", "en", "ru", "zh"):
        strings = tr_mod.load_ui_strings(lang_code)
        missing = required_i18n - set(strings.keys())
        assert not missing, f"Language {lang_code} missing keys: {missing}"

    monkeypatch.setattr(cfg_mod, "CONFIG_FILE", str(tmp_path / "temp_gui_cfg.json"))
    api = tr_mod.HermesAPI()
    assert api.set_vision_audit_control("manual")["vision_audit_control"] == "manual"
    assert api.set_vision_audit_control("auto")["vision_audit_control"] == "auto"
    assert api.set_ui_scale("90")["ui_scale"] == "90"

    ans_p = tmp_path / "book_PL_profile_answer.json"
    res = api.answer_book_profile(str(ans_p), ["scientific"], {"vision_direct_latex": True, "vector_crop": False}, "manual")
    assert res["ok"] is True
    saved_ans = json.loads(ans_p.read_text(encoding="utf-8"))
    assert saved_ans["mode"] == "manual"
    assert saved_ans["tools"] == {"vision_direct_latex": True, "vector_crop": False}


