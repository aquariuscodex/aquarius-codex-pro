"""Regression tests for Phase 4b quality improvements: fallback TOC, table sanitization, EPUB image compression, y-anchoring."""

from __future__ import annotations

import zipfile
from PIL import Image

from acx_core.builders import epub_builder, toc_builder
from acx_core.extractors import image_layout
from acx_core.quality import text_cleaner


class TestFallbackTocAndPartsOrder:
    def test_fallback_toc_skips_answer_and_solution_headings(self):
        parts = [
            '<section id="chunk-1"><h1>Rozdział 1. Termodynamika</h1><p>Treść.</p>'
            '<h2>Odpowiedź:</h2><p>42 J</p><h2>Rozwiązanie 1:</h2><p>Krok 1.</p>'
            '<h2>Answer:</h2><p>42 J</p><h2>1.1. Entalpia</h2><p>Więcej treści.</p></section>'
        ]
        _, toc_html, toc_meta = toc_builder.build_fallback_toc_from_html(parts, "Spis treści", number_toc=False)
        titles = [t for _, t, _ in toc_meta]
        assert any("Termodynamika" in t for t in titles)
        assert any("Entalpia" in t for t in titles)
        assert not any(t.lower().startswith(("odpowiedź", "rozwiązanie", "answer")) for t in titles)
        assert "Odpowiedź" not in toc_html

    def test_fallback_toc_preserves_parts_and_stories_order(self):
        parts = [
            '<section id="chunk-1"><h2>Część I: Studium w szkarłacie</h2><p>Tekst.</p>'
            '<h2>Rozdział 1. Pan Sherlock Holmes</h2><p>Tekst.</p></section>',
            '<section id="chunk-2"><h2>Część II: Kraj Świętych</h2><p>Tekst.</p>'
            '<h2>Rozdział 1. Na wielkiej równinie</h2><p>Tekst.</p></section>',
        ]
        _, _, toc_meta = toc_builder.build_fallback_toc_from_html(parts, "Spis treści", number_toc=False)
        titles = [t for _, t, _ in toc_meta]
        assert titles == [
            "Część I: Studium w szkarłacie",
            "Rozdział 1. Pan Sherlock Holmes",
            "Część II: Kraj Świętych",
            "Rozdział 1. Na wielkiej równinie",
        ]
        assert toc_meta[0][0] == 1 and toc_meta[2][0] == 1


class TestTableSanitization:
    def test_sanitize_tables_replaces_stray_cjk_units_and_clamps_spans(self):
        html = (
            "<table>"
            '<tr><th colspan="9">Wyniki pomiarów</th></tr>'
            '<tr><td>Długość</td><td>10 米</td></tr>'
            '<tr><td>Czas</td><td>5 秒 (测试)</td></tr>'
            '<tr><td></td><td>   </td></tr>'
            "</table>"
        )
        out, fixes = text_cleaner.sanitize_tables_html(html, target_lang="pl")
        assert fixes >= 3
        assert "米" not in out and "秒" not in out and "测试" not in out
        assert "10 m" in out and "5 s" in out
        assert 'colspan="2"' in out
        # Empty row was removed
        assert out.count("<tr>") == 3

    def test_sanitize_tables_preserves_cjk_when_target_is_chinese(self):
        html = "<table><tr><td>长度</td><td>10 米</td></tr></table>"
        out, fixes = text_cleaner.sanitize_tables_html(html, target_lang="zh")
        assert fixes == 0
        assert "10 米" in out


class TestEpubImageCompression:
    def test_large_opaque_png_is_compressed_to_jpeg_in_epub(self, tmp_path):
        import random

        img_path = tmp_path / "strona_3_img_1.png"
        # Create a photo-like noisy 1200x800 PNG (> 150 KB)
        rng = random.Random(42)
        im = Image.frombytes("RGB", (600, 400), rng.randbytes(600 * 400 * 3)).resize((1200, 800))
        im.save(img_path, format="PNG")
        orig_size = img_path.stat().st_size
        assert orig_size > 90 * 1024

        epub_out = tmp_path / "compressed.epub"
        sections = [
            '<section id="chunk-1"><h1 id="ch1">Rozdział 1</h1>'
            '<figure><img src="book/strona_3_img_1.png" alt="Fig"/></figure>'
            '<p>Akapit testowy.</p></section>'
        ]
        ok = epub_builder.export_html_to_epub(
            epub_path=str(epub_out),
            book_title="Test EPUB",
            target_lang="pl",
            toc_heading="Spis treści",
            has_cover=False,
            cover_png="",
            chunk_sections=sections,
            images_dir=str(tmp_path),
            rel_folder_name="book",
            toc_meta=[(1, "Rozdział 1", "ch1")],
        )
        assert ok is True
        with zipfile.ZipFile(epub_out, "r") as zf:
            img_entries = [i for i in zf.infolist() if i.filename.startswith("OEBPS/images/")]
            assert len(img_entries) == 1
            assert img_entries[0].filename.endswith(".jpg")
            assert img_entries[0].file_size < orig_size * 0.7


class TestFigureYRatioAnchoring:
    def test_compute_figure_y_ratio_top_and_bottom(self):
        # PDF bottom-left coordinates (y1 > y2): top of page near 750 -> ratio near 0.05..0.15
        top_r = image_layout.compute_figure_y_ratio([50, 740, 400, 660], page_height=792.0)
        bot_r = image_layout.compute_figure_y_ratio([50, 140, 400, 60], page_height=792.0)
        assert top_r is not None and bot_r is not None
        assert top_r < 0.25
        assert bot_r > 0.75

    def test_relocate_html_images_uses_docling_y_coordinate(self, tmp_path):
        img_name = "strona_1_img_1.png"
        Image.new("RGB", (200, 150), (120, 140, 160)).save(tmp_path / img_name)
        html = "".join(f"<p>Akapit numer {i} z treścią książki testowej.</p>" for i in range(1, 11))

        # Top-of-page bbox (PDF bottom-left y near 740/792 -> y_norm ~ 0.1)
        out_top = image_layout.relocate_html_images(
            html_str=html,
            html_file_path=str(tmp_path / "chunk_1.html"),
            images_dir=str(tmp_path),
            rel_folder_name="book",
            chunk_idx=1,
            chunk_fallback_imgs=[img_name],
            pages_range_str="1-1",
            page_range=(1, 1),
            docling_pics=[{"page": 1, "bbox": [50, 760, 350, 680]}],
        )
        # Bottom-of-page bbox (PDF bottom-left y near 80/792 -> y_norm ~ 0.9)
        out_bot = image_layout.relocate_html_images(
            html_str=html,
            html_file_path=str(tmp_path / "chunk_1.html"),
            images_dir=str(tmp_path),
            rel_folder_name="book",
            chunk_idx=1,
            chunk_fallback_imgs=[img_name],
            pages_range_str="1-1",
            page_range=(1, 1),
            docling_pics=[{"page": 1, "bbox": [50, 120, 350, 40]}],
        )
        assert out_top.index("<figure") < out_top.index("Akapit numer 5")
        assert out_bot.index("<figure") > out_bot.index("Akapit numer 6")


class TestBookRunEstimatorAndImageTranslate:
    def test_estimate_book_run_scales_with_formulas_and_profile(self):
        from acx_core.extractors.vision_audit import estimate_book_run

        eco = estimate_book_run(
            total_pages=150,
            chunk_size=5,
            profile={"formula_share": 0.0, "figures": 2, "scanned_pages": 0, "body_pages_seen": 10},
            ai_mode="hybrid",
            run_profile="eco",
        )
        prem_sci = estimate_book_run(
            total_pages=150,
            chunk_size=5,
            profile={"formula_share": 0.8, "figures": 15, "scanned_pages": 0, "body_pages_seen": 10},
            ai_mode="hybrid",
            run_profile="premium",
        )
        assert eco["chunks"] == 30
        assert prem_sci["local_minutes_max"] > eco["local_minutes_max"]
        assert prem_sci["cloud_cost_usd_max"] > eco["cloud_cost_usd_max"]
        assert "paczek" in eco["summary"]

        loc = estimate_book_run(total_pages=50, chunk_size=5, profile={}, ai_mode="local")
        assert "$0.00" in loc["summary"]

    def test_estimate_book_run_deepseek_peak_vs_offpeak_and_free_limits(self):
        from datetime import datetime, timezone
        from acx_core.extractors.vision_audit import estimate_book_run

        gt_eng = {"api_url": "https://translate.googleapis.com/translate_a/single", "model_id": "google-translate"}
        ds_flash = {"api_url": "https://api.deepseek.com/v1", "model_id": "deepseek-flash"}
        ds_pro = {"api_url": "https://api.deepseek.com/v1", "model_id": "deepseek-v4-pro"}
        groq_eng = {"api_url": "https://api.groq.com/openai/v1", "model_id": "openai/gpt-oss-120b"}

        # Mon 02:00 UTC -> DeepSeek peak (2x)
        mon_peak = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)
        # Sat 20:00 UTC -> DeepSeek off-peak (1/2 price)
        sat_off = datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc)

        hy_peak = estimate_book_run(
            total_pages=200, chunk_size=5, profile={}, ai_mode="hybrid",
            draft_engine=gt_eng, proofread_engine=ds_flash, now_utc=mon_peak,
        )
        hy_off = estimate_book_run(
            total_pages=200, chunk_size=5, profile={}, ai_mode="hybrid",
            draft_engine=gt_eng, proofread_engine=ds_flash, now_utc=sat_off,
        )
        assert hy_peak["is_peak_now"] is True
        assert hy_off["is_peak_now"] is False
        assert hy_peak["cost_now_usd"] > hy_off["cost_now_usd"]
        assert "TERAZ (szczyt" in hy_peak["summary"]
        assert "poza szczytem" in hy_peak["summary"]
        assert "TERAZ (poza szczytem" in hy_off["summary"]

        # deepseek-v4-pro is pricier than deepseek-flash
        pro_off = estimate_book_run(
            total_pages=200, chunk_size=5, profile={}, ai_mode="cloud",
            draft_engine=ds_flash, proofread_engine=ds_pro, now_utc=sat_off,
        )
        assert pro_off["cost_offpeak_usd"] > hy_off["cost_offpeak_usd"]

        # Free limits (Google Translate + Groq)
        free_run = estimate_book_run(
            total_pages=100, chunk_size=5, profile={}, ai_mode="cloud",
            draft_engine=gt_eng, proofread_engine=groq_eng, now_utc=mon_peak,
        )
        assert free_run["using_free_limits"] is True
        assert free_run["cost_now_usd"] == 0.0
        assert "darmowych limitów ($0.00)" in free_run["summary"]

    def test_gui_preset_tooltips_cover_all_providers(self):
        import pathlib

        app_js = (pathlib.Path(__file__).resolve().parent.parent / "acx_gui/ui/translator/app.js").read_text(encoding="utf-8")
        for key in ("deepseek", "gemini", "google_translate", "openrouter", "groq", "cerebras", "cohere", "mistral", "nvidia", "zai", "custom"):
            assert f"pk === '{key}'" in app_js, f"Missing tooltip branch for provider {key}"

    def test_sanitize_tables_merges_repeated_cells_and_fixes_cjk_equals(self):
        from acx_core.quality.text_cleaner import clean_docling_ocr_artifacts, sanitize_tables_html

        raw_tbl = (
            "<table><tbody>"
            "<tr><td>C</td><td>2</td><td>X</td><td>12,01</td><td>二</td><td>24,02</td></tr>"
            "<tr>"
            "<td>Masa cząsteczkowa (g/mol związku)</td>"
            "<td>Masa cząsteczkowa (g/mol związku)</td>"
            "<td>Masa cząsteczkowa (g/mol związku)</td>"
            "<td>Masa cząsteczkowa (g/mol związku)</td>"
            "<td>Masa cząsteczkowa (g/mol związku)</td>"
            "<td>75,07</td>"
            "</tr>"
            "</tbody></table>"
        )
        cleaned, fixes = sanitize_tables_html(raw_tbl, target_lang="pl")
        assert fixes >= 5
        assert "<td>=</td>" in cleaned
        assert "二" not in cleaned
        assert 'colspan="5"' in cleaned
        assert cleaned.count("Masa cząsteczkowa (g/mol związku)") == 1

        raw_p = "<p>米</p><p>Określ stopień utlenienia: (a) (b) 1000 20 • Ćwiczenia</p>"
        cleaned_p, p_fixes = clean_docling_ocr_artifacts(raw_p, target_lang="pl")
        assert p_fixes == 2
        assert "米" not in cleaned_p
        assert "1000 20 • Ćwiczenia" not in cleaned_p
        assert "(a) (b)" in cleaned_p


def _label_image(path, labels, size=(420, 240), bg=(250, 250, 250)):
    """Test illustration: real letters (TrueType) + a leader line next to each label."""
    from PIL import ImageDraw
    from acx_core.builders import image_translate as it

    im = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(im)
    font = it._font(it._font_path("pl"), 22)
    boxes = []
    for i, txt in enumerate(labels):
        y = 20 + i * 60
        d.text((120, y), txt, font=font, fill=(0, 0, 0))
        bb = d.textbbox((120, y), txt, font=font)
        d.line((20, (bb[1] + bb[3]) // 2, 110, (bb[1] + bb[3]) // 2), fill=(0, 0, 0), width=2)
        boxes.append(bb)
    im.save(path)
    return boxes


def _yx_line(bb, size, text):
    w, h = size
    return f"{int(bb[1] / h * 1000)}|{int(bb[0] / w * 1000)}|{int(bb[3] / h * 1000)}|{int(bb[2] / w * 1000)}|{text}"


class TestImageLabelsV2:
    """Phase 2b v2: probe protocol (lines with boxes), text-only translation, letter-pixel rendering."""

    def test_parse_read_lines_understands_gemma_and_qwen_formats(self):
        from acx_core.builders.image_translate import parse_read_lines

        items, ok = parse_read_lines("100|200|150|400|Molar mass\n300|10|340|90|42", "yx")
        assert ok and items[0]["box"] == [100, 200, 150, 400] and items[0]["text"] == "Molar mass"
        items, ok = parse_read_lines("200|100|400|150|Molar mass", "xy")  # Qwen-VL: x1|y1|x2|y2
        assert ok and items[0]["box"] == [100, 200, 150, 400]
        items, ok = parse_read_lines('[{"id": "1", "output": "100|200|150|400|Signal"}]', "yx")
        assert ok and items[0]["text"] == "Signal"
        items, ok = parse_read_lines('[{"box_2d": [100, 200, 150, 400], "label": "Open end"}]', "xy")
        assert ok and items[0]["box"] == [100, 200, 150, 400]  # box_2d is always y-first
        assert parse_read_lines("NONE", "yx") == ([], True)
        assert parse_read_lines("[]", "yx") == ([], True)  # Gemma: photo without text
        assert parse_read_lines("I cannot see any labels here.", "yx")[1] is False

    def test_no_translate_filter_skips_formulas_acronyms_letters(self):
        from acx_core.builders.image_translate import no_translate_reason

        for t in ("KCl", "H2O", "C₂H₅O₂N (g)", "AM", "FM", "A", "x", "42", "6.00 in.", "U-238", "kJ", "Ag+", "CO2- Na+"):
            assert no_translate_reason(t), t
        for t in ("Molar mass", "Drop of oil", "Signal", "Volume of pure substance A"):
            assert no_translate_reason(t) == "", t

    def test_render_erases_letters_only_and_keeps_leader_line(self, tmp_path):
        from acx_core.builders.image_translate import LabelBox, replace_image_labels_safe

        src = tmp_path / "fig.png"
        boxes = _label_image(src, ["Drop of oil", "Signal"])
        out = tmp_path / "fig_pl.png"
        labels = [LabelBox("Drop of oil", "Kropla oleju", tuple(boxes[0]), 0.95),
                  LabelBox("Signal", "Sygnał", tuple(boxes[1]), 0.95)]
        res = replace_image_labels_safe(str(src), str(out), labels, target_lang="pl")
        assert res["applied"] is True and res["replaced"] == 2
        orig, new = Image.open(src).convert("RGB"), Image.open(out).convert("RGB")
        assert orig.tobytes() != new.tobytes()
        y_mid = (boxes[0][1] + boxes[0][3]) // 2
        assert all(new.getpixel((x, y_mid))[0] < 100 for x in range(30, 100, 10))  # leader line untouched

    def test_low_confidence_or_busy_background_keeps_original(self, tmp_path):
        from acx_core.builders.image_translate import LabelBox, replace_image_labels_safe

        src = tmp_path / "fig.png"
        boxes = _label_image(src, ["Molar mass"])
        out = tmp_path / "fig_pl.png"
        res = replace_image_labels_safe(str(src), str(out),
                                        [LabelBox("Molar mass", "Masa molowa", tuple(boxes[0]), 0.40)], target_lang="pl")
        assert res["applied"] is False and out.read_bytes() == src.read_bytes()
        noisy = tmp_path / "photo.png"
        im = Image.new("RGB", (300, 120))
        im.putdata([((x * 37) % 256, (x * 91) % 256, (x * 13) % 256) for x in range(300 * 120)])
        im.save(noisy)
        res2 = replace_image_labels_safe(str(noisy), str(tmp_path / "photo_pl.png"),
                                         [LabelBox("Label", "Etykieta", (40, 40, 160, 70), 0.95)], target_lang="pl")
        assert res2["applied"] is False

    def test_all_or_nothing_keeps_whole_illustration_original(self, tmp_path):
        from acx_core.builders.image_translate import LabelBox, replace_image_labels_safe

        src = tmp_path / "fig.png"
        boxes = _label_image(src, ["Drop of oil", "Signal"])
        out = tmp_path / "fig_pl.png"
        labels = [LabelBox("Drop of oil", "Kropla oleju", tuple(boxes[0]), 0.95),
                  LabelBox("Signal", "Sygnał", tuple(boxes[1]), 0.95)]
        # the written "Signal" is not read back correctly -> nothing is written at all
        res = replace_image_labels_safe(str(src), str(out), labels, target_lang="pl",
                                        verify_fn=lambda im, rect, tr: tr != "Sygnał")
        assert res["applied"] is False and res["reason"] == "not_all_labels"
        assert out.read_bytes() == src.read_bytes()
        # one unverified label (low confidence) -> gate refuses before rendering
        labels2 = [LabelBox("Drop of oil", "Kropla oleju", tuple(boxes[0]), 0.95),
                   LabelBox("Signal", "Sygnał", tuple(boxes[1]), 0.50)]
        res2 = replace_image_labels_safe(str(src), str(tmp_path / "fig2.png"), labels2, target_lang="pl")
        assert res2["applied"] is False

    def test_untranslated_label_keeps_whole_illustration_original(self, tmp_path):
        from acx_core.builders.image_translate import LabelBox, replace_image_labels_safe, same_text_allowed

        src = tmp_path / "fig.png"
        boxes = _label_image(src, ["Drop of oil", "Molar mass"])
        out = tmp_path / "fig_pl.png"
        labels = [LabelBox("Drop of oil", "Kropla oleju", tuple(boxes[0]), 0.95),
                  LabelBox("Molar mass", "Molar mass", tuple(boxes[1]), 0.95)]  # translator returned the input
        res = replace_image_labels_safe(str(src), str(out), labels, target_lang="pl")
        assert res["applied"] is False and res["reason"] == "not_all_labels"
        assert labels[1].status == "untranslated" and "Molar mass: untranslated" in res["failed"]
        assert out.read_bytes() == src.read_bytes()
        for t in ("Gas", "KCl", "Tucson", "NASA", "H2O"):
            assert same_text_allowed(t), t
        for t in ("Molar mass", "Temperature change", "pressure"):
            assert not same_text_allowed(t), t

    def test_same_short_words_names_and_formulas_do_not_block(self, tmp_path):
        from acx_core.builders.image_translate import LabelBox, replace_image_labels_safe

        src = tmp_path / "fig.png"
        texts = ["Drop of oil", "Gas", "KCl", "Tucson"]
        boxes = _label_image(src, texts)
        out = tmp_path / "fig_pl.png"
        trs = ["Kropla oleju", "Gas", "KCl", "Tucson"]
        labels = [LabelBox(t, tr, tuple(b), 0.95) for t, tr, b in zip(texts, trs, boxes)]
        res = replace_image_labels_safe(str(src), str(out), labels, target_lang="pl")
        assert res["applied"] is True and res["replaced"] == 1
        assert [lb.status for lb in labels] == ["replaced", "same", "same", "same"]

    def test_second_look_snaps_offset_model_box(self):
        from acx_core.builders import image_translate as it

        img = Image.new("RGB", (400, 200), (255, 255, 255))
        from PIL import ImageDraw
        d = ImageDraw.Draw(img)
        font = it._font(it._font_path("pl"), 22)
        d.text((200, 120), "Molar mass", font=font, fill=(0, 0, 0))
        real = d.textbbox((200, 120), "Molar mass", font=font)
        calls = []

        def fake(eng, messages):
            txt = messages[0]["content"][0]["text"]
            calls.append(txt[:40])
            if txt.startswith("This image is a zoomed-in crop"):
                return "300|300|700|700"  # roughly the centre of the crop
            return "NONE"

        nb = it.refine_box(img, (190, 110, 320, 150), "Molar mass", {"model_id": "google/gemma-4-12b"}, fake)
        assert nb is not None and nb[0] < nb[2] and nb[1] < nb[3]
        assert any(c.startswith("This image is a zoomed") for c in calls)
        an = it.analyse_label(img, (real[0] + 15, real[1] + 3, real[2] - 10, real[3] - 2))  # too tight model box
        assert an["ok"] and an["tight"][0] <= real[0] + 3 and an["tight"][2] >= real[2] - 3

    def test_box_on_other_object_is_rejected(self):
        from acx_core.builders.image_translate import _font_path, box_matches_text

        fp = _font_path("pl")
        assert box_matches_text("Energy (kJ)", 30, 70, fp) is False  # model box on stacked axis numbers
        assert box_matches_text("Drop of oil", 115, 22, fp) is True

    def test_book_runner_caches_v6_and_never_caches_read_errors(self, tmp_path):
        from acx_core.builders.image_translate import translate_book_images_safe

        img_dir = tmp_path / "imgs"
        img_dir.mkdir()
        fig = img_dir / "strona_001_img_1.png"
        boxes = _label_image(fig, ["Drop of oil", "Ionic end"])
        orig_bytes = fig.read_bytes()
        size = Image.open(fig).size
        answer = "\n".join(_yx_line(b, size, t) for b, t in zip(boxes, ["Drop of oil", "Ionic end"])) + "\n10|10|60|60|H2O"
        calls = {"vision": 0, "text": 0}

        def fake_vision(eng, messages):
            calls["vision"] += 1
            return answer

        def fake_text(eng, messages):
            calls["text"] += 1
            return "1|Kropla oleju\n2|Koniec jonowy"

        sections = ['<figure><img src="imgs/strona_001_img_1.png"/></figure>']
        chain = [{"api_url": "http://127.0.0.1:1234/v1", "model_id": "google/gemma-4-12b", "api_key": "local"}]
        progress: dict = {}
        st = translate_book_images_safe(sections, str(img_dir), "pl", "Polish", chain, progress=progress,
                                        call_vision=fake_vision, text_chain=chain, call_text=fake_text, verify=False)
        assert st["applied"] == 1 and st["labels"] == 2
        assert (img_dir / "_orig_img" / "strona_001_img_1.png").read_bytes() == orig_bytes
        assert fig.read_bytes() != orig_bytes
        assert "strona_001_img_1.png|pl|v6|ai" in progress["translated_images"]
        st2 = translate_book_images_safe(sections, str(img_dir), "pl", "Polish", chain, progress=progress,
                                         call_vision=fake_vision, text_chain=chain, call_text=fake_text, verify=False)
        assert st2["cached"] == 1 and calls["vision"] == 1

        # unknown answer format = read error: counted, NOT cached (a later rebuild retries)
        fig2 = img_dir / "strona_002_img_1.png"
        _label_image(fig2, ["Signal"])
        progress2: dict = {}
        st3 = translate_book_images_safe(['<img src="imgs/strona_002_img_1.png"/>'], str(img_dir), "pl", "Polish", chain,
                                         progress=progress2, call_vision=lambda e, m: "Sorry, I can't help.",
                                         text_chain=chain, call_text=fake_text, verify=False)
        assert st3["errors"] == 1
        assert "strona_002_img_1.png|pl|v6|ai" not in progress2.get("translated_images", {})

    def test_aiocr_detector_plugin_contract(self, tmp_path):
        from acx_core.builders.image_translate import LabelBox, translate_book_images_safe

        img_dir = tmp_path / "imgs"
        img_dir.mkdir()
        fig = img_dir / "strona_005_img_1.png"
        boxes = _label_image(fig, ["Drop of oil", "Ionic end"])
        orig_bytes = fig.read_bytes()
        seen = {}

        def detector(img, vision_chain, call_vision=None, verify=True):
            seen.update(size=img.size, chain=list(vision_chain), call_vision=call_vision, verify=verify)
            return ([LabelBox(t, "", tuple(b), 1.0) for t, b in zip(["Drop of oil", "Ionic end"], boxes)],
                    "my-aiocr", "ok")

        def fake_text(e, m):
            return "1|Kropla oleju\n2|Koniec jonowy"

        def fake_vision(e, m):
            return ""

        chain = [{"api_url": "http://127.0.0.1:1234/v1", "model_id": "google/gemma-4-12b", "api_key": "local"}]
        progress: dict = {}
        st = translate_book_images_safe(['<img src="imgs/strona_005_img_1.png"/>'], str(img_dir), "pl", "Polish", chain,
                                        progress=progress, call_vision=fake_vision, text_chain=chain, call_text=fake_text,
                                        verify=False, aiocr_detector=detector)
        assert st["applied"] == 1 and st["labels"] == 2
        assert seen["size"] == Image.open(img_dir / "_orig_img" / "strona_005_img_1.png").size
        assert seen["call_vision"] is fake_vision and seen["verify"] is False and seen["chain"]
        assert fig.read_bytes() != orig_bytes
        entry = progress["translated_images"]["strona_005_img_1.png|pl|v6|ai"]
        assert entry["engine"] == "my-aiocr" and entry["status"] == "applied"

        # read error (status or exception) is counted and NEVER cached
        fig2 = img_dir / "strona_006_img_1.png"
        _label_image(fig2, ["Signal"])
        for bad in (lambda img, ch, call_vision=None, verify=True: ([], "my-aiocr", "error:timeout"),
                    lambda img, ch, call_vision=None, verify=True: (_ for _ in ()).throw(RuntimeError("boom"))):
            p2: dict = {}
            st2 = translate_book_images_safe(['<img src="imgs/strona_006_img_1.png"/>'], str(img_dir), "pl", "Polish",
                                             [], progress=p2, text_chain=chain, call_text=fake_text, verify=False,
                                             aiocr_detector=bad)
            assert st2["errors"] == 1 and st2["checked"] == 1
            assert "strona_006_img_1.png|pl|v6|ai" not in p2.get("translated_images", {})

    # --- RapidOCR (v2.0, 12.12.2026) --------------------------------------------------------------------------
    @staticmethod
    def _fake_rapid(lines):
        """Fake rapidocr_onnxruntime 1.x engine: engine(arr) -> ([[poly, text, score], ...], elapse)."""
        def _poly(bb):
            l, t, r, b = bb
            return [[l - 2, t - 2], [r + 2, t - 2], [r + 2, b + 2], [l - 2, b + 2]]

        res = [[_poly(bb), txt, sc] for bb, txt, sc in lines]

        class _Eng:
            def __call__(self, arr):
                return (res, 0.01)

        return _Eng()

    def test_rapidocr_groups_lines_and_keeps_leader_labels_apart(self):
        from PIL import ImageDraw
        from acx_core.builders import image_translate as it

        im = Image.new("RGB", (520, 300), (250, 250, 250))
        d = ImageDraw.Draw(im)
        f = it._font(it._font_path("pl"), 20)
        lines = []

        def put(x, y, t, leader=False):
            d.text((x, y), t, font=f, fill=(0, 0, 0))
            bb = d.textbbox((x, y), t, font=f)
            if leader:
                d.line((bb[2] + 6, (bb[1] + bb[3]) // 2, bb[2] + 80, (bb[1] + bb[3]) // 2), fill=(0, 0, 0), width=2)
            lines.append((bb, t, 0.97))

        put(20, 20, "Volume"); put(20, 45, "of pure"); put(20, 70, "substance A")
        put(300, 20, "Trailing", True); put(300, 45, "Captive", True)
        put(20, 200, "KCl"); put(300, 200, "Molar mass")
        lines.append(((300, 250, 360, 270), "Noise", 0.40))  # low OCR score -> dropped
        labs, _, _ = it.detect_image_labels_ocr(im, self._fake_rapid(lines))
        texts = [l.text for l in labs]
        assert "Volume of pure substance A" in texts
        assert "Trailing" in texts and "Captive" in texts  # stacked labels with leader lines stay separate
        assert "Molar mass" in texts and "Noise" not in texts
        vol = next(l for l in labs if l.text.startswith("Volume"))
        assert vol.info["source"] == "ocr" and len(vol.info["line_texts"]) == 3
        kcl = [l for l in labs if l.text == "KCl"]
        assert not kcl or kcl[0].status != "ready"  # formula is never translated

    def test_rapidocr_runner_caches_ocr_key_without_vision_chain(self, tmp_path):
        from acx_core.builders.image_translate import translate_book_images_safe

        img_dir = tmp_path / "imgs"
        img_dir.mkdir()
        fig = img_dir / "strona_003_img_1.png"
        boxes = _label_image(fig, ["Drop of oil", "Ionic end"])
        orig_bytes = fig.read_bytes()
        eng = self._fake_rapid([(b, t, 0.98) for b, t in zip(boxes, ["Drop of oil", "Ionic end"])])
        calls = {"vision": 0, "text": 0}

        def fake_vision(e, m):
            calls["vision"] += 1
            return ""

        def fake_text(e, m):
            calls["text"] += 1
            return "1|Kropla oleju\n2|Koniec jonowy"

        chain = [{"api_url": "http://127.0.0.1:1234/v1", "model_id": "deepseek-chat", "api_key": "local"}]
        progress: dict = {}
        st = translate_book_images_safe(['<img src="imgs/strona_003_img_1.png"/>'], str(img_dir), "pl", "Polish", [],
                                        progress=progress, call_vision=fake_vision, text_chain=chain,
                                        call_text=fake_text, verify=False, ocr_engine="rapidocr", rapid_engine=eng)
        assert st["applied"] == 1 and st["labels"] == 2
        assert calls["vision"] == 0 and calls["text"] == 1  # OCR reads, the model only translates
        assert fig.read_bytes() != orig_bytes
        assert (img_dir / "_orig_img" / "strona_003_img_1.png").read_bytes() == orig_bytes
        assert "strona_003_img_1.png|pl|v7|ocr" in progress["translated_images"]

    def test_render_margin_clipped_at_image_edge(self, tmp_path):
        from acx_core.builders import image_translate as it

        fig = tmp_path / "edge.png"
        im = Image.new("RGB", (220, 90), (250, 250, 250))
        from PIL import ImageDraw
        d = ImageDraw.Draw(im)
        f = it._font(it._font_path("pl"), 22)
        d.text((2, 30), "Signal", font=f, fill=(0, 0, 0))
        bb = d.textbbox((2, 30), "Signal", font=f)
        im.save(fig)
        eng = self._fake_rapid([(bb, "Signal", 0.98)])
        labs, _, _ = it.detect_image_labels_ocr(Image.open(fig).convert("RGB"), eng)
        assert len(labs) == 1
        labs[0].translation = "Sygnał"
        res = it.replace_image_labels_safe(str(fig), str(tmp_path / "edge_pl.png"), labs, "pl")
        assert res.get("applied") and labs[0].status == "replaced"

    def test_ocr_cleanup_cjk_artefacts_dashes_and_formula_lines(self):
        from PIL import ImageDraw
        from acx_core.builders import image_translate as it

        im = Image.new("RGB", (700, 200), (255, 255, 255))
        d = ImageDraw.Draw(im)
        f = it._font(it._font_path("pl"), 20)
        d.line((10, 22, 120, 22), fill=(0, 0, 0), width=2)  # leader line running into the text
        d.text((122, 12), "Significant figures", font=f, fill=(0, 0, 0))
        bb = d.textbbox((122, 12), "Significant figures", font=f)
        lines = [
            {"box": (100, bb[1] - 2, bb[2] + 2, bb[3] + 2), "text": "-Significantfigures", "score": 0.95, "angle": 0.0},
            {"box": (10, 60, 60, 80), "text": "个个", "score": 0.95, "angle": 0.0},
            {"box": (10, 90, 120, 110), "text": "gives H一C三N：", "score": 0.95, "angle": 0.0},
            {"box": (300, 60, 360, 80), "text": "KCI", "score": 0.95, "angle": 0.0},
            {"box": (300, 90, 380, 110), "text": "C8H18", "score": 0.95, "angle": 0.0},
            {"box": (300, 120, 480, 140), "text": "High conductivity", "score": 0.95, "angle": 0.0},
        ]
        words, kept = it.clean_ocr_lines(im, lines)
        texts = [w["text"] for w in words]
        assert texts == ["Significant figures", "High conductivity"]  # space restored from the pixel gap
        assert words[0]["box"][0] >= 118  # box moved past the leader line, the line is not erased
        assert {k["text"] for k in kept} == {"KCI", "C8H18"}  # formulas keep their pixels, never glued to words

    def test_ocr_row_fragments_are_merged_without_double_letter(self):
        from acx_core.builders.image_translate import merge_row_fragments

        out = merge_row_fragments([
            {"box": (119, 145, 503, 168), "text": "Thesezeroscouldbesignificant", "score": 0.9, "angle": 0.0},
            {"box": (494, 145, 974, 169), "text": "t(measured),ortheycouldbeplaceholders", "score": 0.9, "angle": 0.0},
            {"box": (119, 300, 200, 322), "text": "Molarity", "score": 0.9, "angle": 0.0},
        ])
        assert len(out) == 2
        assert out[0]["text"] == "Thesezeroscouldbesignificant(measured),ortheycouldbeplaceholders"
        assert out[0]["box"] == (119, 145, 974, 169)

    def test_compact_similarity_subscripts_and_line_split(self):
        from acx_core.builders import image_translate as it

        assert it._similar_compact("Masamolowa", "Masa molowa")[0] >= 0.9
        assert it._similar_compact("Wspolczynnik stechiometryczny", "Współczynnik stechiometryczny")[0] >= 0.9
        assert it.subscript_formulas("Masa O2") == "Masa O₂"
        assert it.subscript_formulas("Woda 2H2O") == "Woda 2H₂O"
        assert it.subscript_formulas("Co-60 i MP3") == "Co-60 i MP3"
        assert it._split_like("etanol Brak przewodnictwa".split(), ["ethanol", "No conductivity"]) == ["etanol", "Brak przewodnictwa"]
        f = it._font(it._font_path("pl"), 30)
        assert it._rich_bbox(f, "O₂")[3] > f.getbbox("O")[3]  # subscript drawn below the baseline

    def test_glued_translation_and_vertical_label_keep_original(self, tmp_path):
        from acx_core.builders import image_translate as it

        fig = tmp_path / "g.png"
        boxes = _label_image(fig, ["Three significant figures"])
        lb = it.LabelBox(text="Threesignificantfigures", translation="Trzycyfryznaczącezauważże", bbox=boxes[0], confidence=0.95)
        lb.info.update({"source": "ocr", "line_texts": ["Threesignificantfigures"]})
        res = it.replace_image_labels_safe(str(fig), str(tmp_path / "g_pl.png"), [lb], "pl")
        assert not res.get("applied") and lb.status == "glued"
        im = Image.new("RGB", (300, 300), (255, 255, 255))
        # rotated axis title: when neither rotated crop reads the label, the whole figure stays original
        only_full = self._fake_rapid([((10, 50, 40, 200), "Energy (kJ)", 0.95)])

        class _FullOnly:
            def __call__(self, arr, **kw):
                return only_full(arr) if arr.shape[:2] == (300, 300) else ([], 0.0)

        labs, _, _ = it.detect_image_labels_ocr(im, _FullOnly())
        assert labs and labs[0].status == "tilted"
        # text along an arrow (about 30 degrees) is never rewritten
        skew = [[[[10, 50], [110, 108], [100, 125], [0, 67]], "Signal line", 0.95]]

        class _Skew:
            def __call__(self, arr, **kw):
                return (skew, 0.0)

        labs, _, _ = it.detect_image_labels_ocr(im, _Skew())
        assert labs and labs[0].status == "tilted"

    def test_vertical_label_direction_from_two_rotated_reads(self):
        from acx_core.builders import image_translate as it

        im = Image.new("RGB", (300, 300), (255, 255, 255))

        def engine(good_call):
            calls = {"n": 0}

            def _eng(arr, use_cls=None):
                if arr.shape[:2] == (300, 300):
                    return ([[[[10, 50], [40, 50], [40, 200], [10, 200]], "Energy (kJ)", 0.99]], 0.0)
                calls["n"] += 1
                assert use_cls is False  # the 180-degree classifier would read both directions alike
                return ([[[[0, 0], [9, 0], [9, 9], [0, 9]], "Energy (kJ)" if calls["n"] == good_call else "()", 0.9]], 0.0)
            return _eng

        labs, _, _ = it.detect_image_labels_ocr(im, engine(1))  # first read = clockwise turn (270)
        assert labs[0].status == "" and labs[0].info["rotate"] == 270
        labs, _, _ = it.detect_image_labels_ocr(im, engine(2))  # second read = counter-clockwise turn (90)
        assert labs[0].info["rotate"] == 90
        for rot in (90, 270):  # box mapping of the lossless transpose and back
            box = (3, 72, 38, 215)
            loc = it._rot_box(box, 80, 300, rot)
            assert it._rot_box(loc, 300, 80, 360 - rot) == box

    def test_vertical_label_written_on_rotated_crop(self, tmp_path):
        from PIL import ImageDraw
        from acx_core.builders import image_translate as it

        fig = tmp_path / "axis.png"
        im = Image.new("RGB", (360, 320), (255, 255, 255))
        txt = Image.new("RGB", (190, 40), (255, 255, 255))
        f = it._font(it._font_path("pl"), 26)
        ImageDraw.Draw(txt).text((4, 2), "Energy (kJ)", font=f, fill=(0, 0, 0))
        bb = ImageDraw.Draw(txt).textbbox((4, 2), "Energy (kJ)", font=f)
        txt = txt.crop((bb[0] - 1, bb[1] - 1, bb[2] + 1, bb[3] + 1))
        im.paste(txt.transpose(Image.Transpose.ROTATE_90), (10, 70))  # reads bottom-to-top, like an axis title
        im.save(fig)
        box = (10, 70, 10 + txt.height, 70 + txt.width)
        lb = it.LabelBox(text="Energy (kJ)", translation="Energia (kJ)", bbox=box, confidence=0.95)
        lb.info.update({"source": "ocr", "line_texts": ["Energy (kJ)"], "vertical": True, "rotate": 270})
        seen = {}

        def verify(sub, rect, tr):
            seen.update(size=sub.size, rect=rect, tr=tr)
            return True

        res = it.replace_image_labels_safe(str(fig), str(tmp_path / "axis_pl.png"), [lb], "pl", verify_fn=verify)
        assert res.get("applied") and lb.status == "replaced"
        assert seen["rect"][2] - seen["rect"][0] > seen["rect"][3] - seen["rect"][1]  # written horizontally on the crop
        r = lb.info["rect"]
        assert r[3] - r[1] > r[2] - r[0]  # ... and vertical in the illustration
        orig, new = Image.open(fig).convert("RGB"), Image.open(tmp_path / "axis_pl.png").convert("RGB")
        from PIL import ImageChops
        diff = ImageChops.difference(orig, new).getbbox()
        allowed = (min(r[0], lb.info["erase_box"][0]), min(r[1], lb.info["erase_box"][1]),
                   max(r[2], lb.info["erase_box"][2]) + 1, max(r[3], lb.info["erase_box"][3]) + 1)
        assert diff and diff[0] >= allowed[0] and diff[1] >= allowed[1] and diff[2] <= allowed[2] and diff[3] <= allowed[3]

    def test_respace_from_pixel_gaps_and_row_merge_of_different_heights(self):
        from PIL import ImageDraw
        from acx_core.builders import image_translate as it

        im = Image.new("RGB", (700, 80), (250, 250, 250))
        d = ImageDraw.Draw(im)
        f = it._font(it._font_path("pl"), 22)
        for txt, y in (("First nonzero figure on the left", 10), ("Element", 45)):
            d.text((10, y), txt, font=f, fill=(0, 0, 0))
        b1 = d.textbbox((10, 10), "First nonzero figure on the left", font=f)
        b2 = d.textbbox((10, 45), "Element", font=f)
        assert it.respace_ocr_text(im, (b1[0] - 2, b1[1] - 2, b1[2] + 2, b1[3] + 2), "Firstnonzerofigureontheleft") \
            == "First nonzero figure on the left"
        assert it.respace_ocr_text(im, (b2[0] - 2, b2[1] - 2, b2[2] + 2, b2[3] + 2), "Element") == "Element"
        out = it.merge_row_fragments([
            {"box": (423, 111, 482, 128), "text": "mass", "score": 0.9, "angle": 0.0},
            {"box": (488, 104, 570, 134), "text": "(g/mol)", "score": 0.9, "angle": 0.0},
        ])
        assert len(out) == 1 and out[0]["text"] == "mass (g/mol)"
        assert it._formula_like("CH2—(") and not it._formula_like("Molar mass")

    def test_uniform_size_for_labels_of_equal_original_size(self, tmp_path):
        from PIL import ImageDraw
        from acx_core.builders import image_translate as it

        fig = tmp_path / "u.png"
        im = Image.new("RGB", (900, 260), (255, 255, 255))
        d = ImageDraw.Draw(im)
        f = it._font(it._font_path("pl"), 20)
        labs = []
        for (x, y), right in (((20, 20), 900), ((20, 140), 330)):
            d.text((x, y), "First figure", font=f, fill=(0, 0, 0))
            bb = d.textbbox((x, y), "First figure", font=f)
            d.line((right - 10, 0, right - 10, 260), fill=(0, 0, 0), width=3)  # the second label has less room
            lb = it.LabelBox(text="First figure", translation="Pierwsza niezerowa cyfra", bbox=(bb[0] - 2, bb[1] - 2, bb[2] + 2, bb[3] + 2), confidence=0.95)
            lb.info.update({"source": "ocr", "line_texts": ["First figure"]})
            labs.append(lb)
        im.save(fig)
        res = it.replace_image_labels_safe(str(fig), str(tmp_path / "u_pl.png"), labs, "pl")
        assert res.get("applied")
        assert labs[0].info["size"] == labs[1].info["size"]

    def test_chain_order_and_safe_chat_completion_signature(self, tmp_path, monkeypatch):
        import acx_core.llm.client as llm_client
        from acx_core.builders.image_translate import detect_image_labels, sort_image_vision_chain

        chain = [
            {"api_url": "https://api.mistral.ai/v1", "model_id": "mistral-large", "api_key": "k"},
            {"api_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model_id": "gemini-2.5-flash", "api_key": "k"},
            {"api_url": "https://api.deepseek.com/v1", "model_id": "deepseek-flash", "api_key": "k"},
            {"api_url": "http://127.0.0.1:1234/v1", "model_id": "google/gemma-4-12b", "api_key": "local"},
        ]
        ordered = sort_image_vision_chain(chain)
        assert [e["model_id"] for e in ordered] == ["google/gemma-4-12b", "deepseek-flash", "gemini-2.5-flash", "mistral-large"]

        fig = tmp_path / "chart.png"
        boxes = _label_image(fig, ["Temperature"])
        size = Image.open(fig).size
        captured = {}

        def fake_safe_chat(api_url, api_key, payload, **kwargs):
            captured.update(api_url=api_url, payload=payload, kwargs=kwargs)
            return _yx_line(boxes[0], size, "Temperature")

        monkeypatch.setattr(llm_client, "safe_chat_completion", fake_safe_chat)
        labels, model, status = detect_image_labels(Image.open(fig).convert("RGB"), ordered, verify=False)
        assert status == "ok" and model == "google/gemma-4-12b"
        assert captured["payload"]["model"] == "google/gemma-4-12b" and captured["kwargs"].get("use_stream") is False
        assert len(labels) == 1 and labels[0].text == "Temperature"

    def test_refusing_engine_is_skipped_for_the_rest_of_the_book(self, tmp_path):
        from acx_core.builders import image_translate as it

        fig = tmp_path / "x.png"
        _label_image(fig, ["Signal"])
        img = Image.open(fig).convert("RGB")
        chain = [{"api_url": "https://api.mistral.ai/v1", "model_id": "mistral-large-test", "api_key": "k"}]

        def refuse(eng, messages):
            raise RuntimeError("HTTP Error 422 | input rejected by content safety screening")

        _, _, status = it.detect_image_labels(img, chain, call_vision=refuse, verify=False)
        assert status.startswith("error")
        assert ("https://api.mistral.ai/v1", "mistral-large-test") in it._REFUSING_ENGINES
