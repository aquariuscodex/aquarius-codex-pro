"""Regression tests for fixes from the 2026-12-27 batch log analysis (K1, K3, K4, K5, K6 & AIOCR)."""

from __future__ import annotations

import importlib.util
import io
import os
import sys
import unittest
from unittest.mock import patch

from PIL import Image
from pypdf import PdfWriter


class TestLogFixesPRO(unittest.TestCase):
    def test_match_model_id_variants_and_lms_fallback(self):
        from acx_core.builders import aiocr_adapter as ad

        self.assertEqual(ad._match_model_id("qwen/qwen3-vl-4b", ["qwen3-vl-4b-q4_k_m"]), "qwen3-vl-4b-q4_k_m")
        self.assertEqual(ad._match_model_id("qwen/qwen3-vl-4b", ["qwen/qwen3-vl-4b@q4"]), "qwen/qwen3-vl-4b@q4")
        self.assertEqual(ad._match_model_id("qwen/qwen3-vl-4b", ["QWEN3-VL-4B:latest"]), "QWEN3-VL-4B:latest")
        self.assertEqual(ad._match_model_id("qwen/qwen3-vl-4b", ["google/gemma-4-12b-qat"]), "")

        cfg = {
            "api_url": "http://127.0.0.1:1234/v1",
            "api_key": "local",
            "vision_model": "google/gemma-4-12b-qat",
            "translate_model": "google/gemma-4-12b-qat",
        }
        with patch.object(ad, "_server_models", return_value=["google/gemma-4-12b-qat"]), patch.object(
            ad, "_lms_loaded_models", return_value=["qwen/qwen3-vl-4b", "google/gemma-4-12b-qat"]
        ):
            out = ad.split_eyes_and_translator(cfg)
        self.assertEqual(out["vision_model"], "qwen/qwen3-vl-4b")

    def test_language_guard_allows_proper_nouns_and_urls(self):
        from acx_core.quality.response_guard import _passes_language_guard

        pl_front_matter = (
            "Podręcznik OpenStax korzysta z zasobów PhET Interactive Simulations, "
            "wykładów TED Talks oraz standardów IUPAC dostępnych na stronie https://openstax.org/chemistry. "
            "Wszystkie materiały dydaktyczne zostały przygotowane dla uczniów i studentów chemii."
        )
        ok, reason = _passes_language_guard(pl_front_matter, "Polish", "")
        self.assertTrue(ok, f"Unexpected rejection: {reason}")

        en_leak = (
            "This textbook provides comprehensive coverage of core chemistry concepts and is designed "
            "for students who are taking introductory courses with laboratory experiments and exercises."
        )
        ok_en, _ = _passes_language_guard(en_leak, "Polish", "")
        self.assertFalse(ok_en)

    def test_glossary_stem_matching(self):
        from acx_core.shared.terminology_runtime import filter_glossary_for_text

        gloss = {
            "integration": "całkowanie",
            "differentiation": "różniczkowanie",
            "implicit function": "funkcja uwikłana",
            "unrelated term": "niepowiązane",
        }
        src = "When integrating and differentiating implicit functions we observe rapid convergence."
        matched = filter_glossary_for_text(gloss, src)
        self.assertIn("integration", matched)
        self.assertIn("differentiation", matched)
        self.assertIn("implicit function", matched)
        self.assertNotIn("unrelated term", matched)

    def test_has_cover_blocked_when_page1_is_toc_or_dense_text(self):
        from acx_core.extractors.vision_audit import build_book_profile_from_audit

        scan_pages = [
            {"page": 1, "char_count": 620, "image_area_share": 0.02, "is_scan": False},
            {"page": 2, "char_count": 1200, "image_area_share": 0.0, "is_scan": False},
        ]
        vision_pages = {
            1: {"type": "cover", "figures": 0, "formulas": False},
            2: {"type": "body", "figures": 0, "formulas": False},
        }
        prof = build_book_profile_from_audit(
            total_pages=15,
            scan_pages=scan_pages,
            vision_pages=vision_pages,
            page1_is_toc=True,
        )
        self.assertFalse(prof["has_cover"])

        # Even without page1_is_toc flag, dense text-only page 1 is not a cover
        prof2 = build_book_profile_from_audit(
            total_pages=15,
            scan_pages=scan_pages,
            vision_pages=vision_pages,
            page1_is_toc=False,
        )
        self.assertFalse(prof2["has_cover"])

    def test_mark_chapter_starts_respects_custom_limit(self):
        from acx_core.builders.epub_builder import mark_chapter_starts

        sections = ["".join(f'<h2 id="h{i}">Sekcja {i}</h2><p>Tekst</p>' for i in range(25))]
        toc_meta = [(1, f"Sekcja {i}", f"h{i}") for i in range(25)]
        out_secs, marked = mark_chapter_starts(sections, toc_meta, max_chapters=12)
        self.assertEqual(marked, 0)
        self.assertNotIn("chapter-start", out_secs[0])

    def test_fullpage_scan_filter_detects_scanned_book_pages(self):
        from acx_core.extractors.media_extractor import _image_page_coverage

        # Full A4 page placement (595 x 842 pt)
        cov_full = _image_page_coverage((595.0, 0.0, 0.0, 842.0, 0.0, 0.0), 595.0 * 842.0)
        self.assertGreaterEqual(cov_full, 0.99)
        # Small inline figure (150 x 120 pt on A4)
        cov_small = _image_page_coverage((150.0, 0.0, 0.0, 120.0, 50.0, 200.0), 595.0 * 842.0)
        self.assertLess(cov_small, 0.10)


class TestLogFixesAIOCR(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        aiocr_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "AIOCR Translator"))
        spec = importlib.util.spec_from_file_location("aiocr_filters_reg", os.path.join(aiocr_dir, "aiocr_filters.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cls.F = mod

    def test_iupac_lookup_and_pipe_normalization(self):
        F = self.F
        self.assertGreaterEqual(len(F.IUPAC_ELEMENTS_EN_PL), 118)
        self.assertEqual(F.lookup_iupac_translation("tellurium", "pl"), "tellur")
        self.assertEqual(F.lookup_iupac_translation("Thulium", "pl"), "Tul")
        self.assertEqual(F.lookup_iupac_translation("ytterbium", "pl"), "iterb")
        self.assertEqual(F.lookup_iupac_translation("dysprosium", "pl"), "dysproz")
        self.assertEqual(
            F.lookup_iupac_translation("niobium|molybdenum|technetium|ruthenium|rhodium", "pl"),
            "niob|molibden|technet|ruten|rod",
        )
        self.assertEqual(
            F.normalize_pipe_spacing(
                "niobium|molybdenum|technetium",
                "niob | molibden | technet",
            ),
            "niob|molibden|technet",
        )
        self.assertTrue(
            F.translation_ok(
                "niobium|molybdenum|technetium|ruthenium|rhodium",
                "niob | molibden | technet | ruten | rod",
                "pl",
            )
        )

    def test_spellcheck_skips_mid_sentence_proper_nouns_and_iupac(self):
        F = self.F
        sp = F.get_polish_spellchecker()
        if not sp.available:
            self.skipTest("Hunspell pl_PL not installed")
        # Mid-sentence MixedCase proper nouns (historical German/Latin places & names) must not trigger retry
        unk_names = F.find_unknown_polish_words(
            "Autographs obtained at Padua and Tübingen, collected by Bartholomäus in Schönbart.",
            "Autografy zebrane w Padwie i Tübingenie przez Bartholomäusa w Schönbartu.",
            spell=sp,
        )
        self.assertEqual(unk_names, [])
        # Polish IUPAC element names must never be flagged as unknown
        unk_elem = F.find_unknown_polish_words(
            "tellurium, thulium, ytterbium, dysprosium",
            "tellur, tul, iterb, dysproz",
            spell=sp,
        )
        self.assertEqual(unk_elem, [])


if __name__ == "__main__":
    unittest.main()
