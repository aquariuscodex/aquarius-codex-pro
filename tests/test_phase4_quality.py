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

    def test_image_translate_enforces_hard_85_percent_gate(self, tmp_path):
        from acx_core.builders.image_translate import LabelBox, evaluate_image_labels_gate, replace_image_labels_safe

        src_img = tmp_path / "diagram.png"
        Image.new("RGB", (320, 200), (245, 245, 245)).save(src_img)
        orig_bytes = src_img.read_bytes()

        # 3/5 = 60% (< 85%) -> MUST keep original untouched
        low_labels = [
            LabelBox("Input", "Wejście", (10, 10, 90, 35), confidence=0.95),
            LabelBox("Output", "Wyjście", (10, 50, 90, 75), confidence=0.92),
            LabelBox("Heat", "Ciepło", (10, 90, 90, 115), confidence=0.90),
            LabelBox("Unclear1", "", (10, 130, 90, 155), confidence=0.40),
            LabelBox("Unclear2", "?", (10, 165, 90, 190), confidence=0.50, bg_uniform=False),
        ]
        gate_low = evaluate_image_labels_gate(low_labels)
        assert gate_low["allow"] is False
        out_kept = tmp_path / "diagram_kept.png"
        res_kept = replace_image_labels_safe(str(src_img), str(out_kept), low_labels, target_lang="pl")
        assert res_kept["applied"] is False
        assert res_kept["kept_original"] is True
        assert out_kept.read_bytes() == orig_bytes

        # 6/6 = 100% (>= 85%) -> applies translation cleanly on copy
        good_labels = [
            LabelBox(f"Label {i}", f"Etykieta {i}", (20, 10 + i * 28, 160, 32 + i * 28), confidence=0.95)
            for i in range(6)
        ]
        out_tr = tmp_path / "diagram_pl.png"
        res_tr = replace_image_labels_safe(str(src_img), str(out_tr), good_labels, target_lang="pl")
        assert res_tr["applied"] is True
        assert res_tr["kept_original"] is False
        assert res_tr["replaced"] == 6
        assert out_tr.read_bytes() != orig_bytes

    def test_translate_book_images_safe_backs_up_original_and_caches(self, tmp_path):
        import json as _json
        from acx_core.builders.image_translate import _parse_vision_labels_json, translate_book_images_safe

        img_dir = tmp_path / "book_imgs"
        img_dir.mkdir()
        diag = img_dir / "strona_001_img_1.png"
        Image.new("RGB", (400, 240), (250, 250, 250)).save(diag)
        orig_bytes = diag.read_bytes()

        # Pure chemical formulas / numbers are ignored by parser
        parsed = _parse_vision_labels_json(
            '```json\n{"has_translatable_text": true, "labels": ['
            '{"text": "H2O", "translation": "H2O", "bbox": [10, 10, 100, 80], "confidence": 0.99},'
            '{"text": "Molar mass", "translation": "Masa molowa", "bbox": [100, 100, 450, 220], "confidence": 0.96}'
            ']}\n```',
            400,
            240,
        )
        assert len(parsed) == 1
        assert parsed[0].translation == "Masa molowa"

        calls = {"n": 0}

        def _fake_vision(eng, messages):
            calls["n"] += 1
            return _json.dumps({
                "has_translatable_text": True,
                "labels": [
                    {"text": "Mass of compound", "translation": "Masa związku", "bbox": [80, 80, 480, 220], "confidence": 0.96},
                    {"text": "Moles of compound", "translation": "Mole związku", "bbox": [80, 320, 480, 460], "confidence": 0.95},
                ],
            })

        sections = ['<figure class="image-zone"><img src="book_imgs/strona_001_img_1.png"/></figure>']
        progress = {}
        fake_chain = [{"name": "TestVision", "api_url": "http://127.0.0.1:1234/v1", "model_id": "gemma-4", "api_key": "local"}]

        st1 = translate_book_images_safe(
            chunk_sections=sections,
            images_dir=str(img_dir),
            target_lang="pl",
            target_lang_name="Polish",
            vision_chain=fake_chain,
            progress=progress,
            call_vision=_fake_vision,
        )
        assert st1["applied"] == 1
        assert calls["n"] == 1
        # Untouched original is preserved in _orig_img/ and target PNG was updated
        assert (img_dir / "_orig_img" / "strona_001_img_1.png").read_bytes() == orig_bytes
        assert diag.read_bytes() != orig_bytes

        # Second run (e.g. --rebuild) hits cache and makes 0 extra Vision calls
        st2 = translate_book_images_safe(
            chunk_sections=sections,
            images_dir=str(img_dir),
            target_lang="pl",
            target_lang_name="Polish",
            vision_chain=fake_chain,
            progress=progress,
            call_vision=_fake_vision,
        )
        assert st2["cached"] == 1
        assert calls["n"] == 1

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

    def test_image_vision_chain_priority_and_safe_chat_completion_signature(self, tmp_path, monkeypatch):
        import json as _json
        import acx_core.llm.client as llm_client
        from acx_core.builders.image_translate import detect_and_translate_image_labels, sort_image_vision_chain

        # Priority order: Gemma (local) -> DeepSeek -> Gemini -> others
        chain = [
            {"api_url": "https://api.mistral.ai/v1", "model_id": "mistral-large", "api_key": "k"},
            {"api_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model_id": "gemini-2.5-flash", "api_key": "k"},
            {"api_url": "https://api.deepseek.com/v1", "model_id": "deepseek-flash", "api_key": "k"},
            {"api_url": "http://127.0.0.1:1234/v1", "model_id": "google/gemma-4-12b", "api_key": "local"},
        ]
        ordered = sort_image_vision_chain(chain)
        assert [e["model_id"] for e in ordered] == [
            "google/gemma-4-12b",
            "deepseek-flash",
            "gemini-2.5-flash",
            "mistral-large",
        ]

        # Verify actual safe_chat_completion(u, k, payload, ...) signature without call_vision override
        captured = {}

        def _fake_safe_chat(api_url, api_key, payload, **kwargs):
            captured["api_url"] = api_url
            captured["payload"] = payload
            captured["kwargs"] = kwargs
            return _json.dumps({
                "has_translatable_text": True,
                "labels": [
                    {"text": "Temperature", "translation": "Temperatura", "bbox": [50, 50, 400, 180], "confidence": 0.96},
                ],
            })

        monkeypatch.setattr(llm_client, "safe_chat_completion", _fake_safe_chat)
        img_p = tmp_path / "chart.png"
        Image.new("RGB", (320, 200), (255, 255, 255)).save(img_p)
        labels, used_model = detect_and_translate_image_labels(str(img_p), "Polish", ordered)
        assert used_model == "google/gemma-4-12b"
        assert captured["payload"]["model"] == "google/gemma-4-12b"
        assert captured["kwargs"].get("use_stream") is False
        assert len(labels) == 1 and labels[0].translation == "Temperatura"
