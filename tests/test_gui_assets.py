"""Tests for separated GUI assets (HTML/CSS/JS), i18n JSON files, licensing and thin GUI entrypoints."""

from __future__ import annotations

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestGuiEntrypointsAndAssets:
    def test_gui_launchers_are_thin_entrypoints(self):
        gl_lines = (ROOT / "gui_launcher.py").read_text(encoding="utf-8").splitlines()
        ga_lines = (ROOT / "gui_analiza_launcher.py").read_text(encoding="utf-8").splitlines()
        assert len(gl_lines) < 150
        assert len(ga_lines) < 150

    def test_ui_loader_assembles_translator_and_analyzer_cleanly(self):
        from acx_gui.ui_loader import load_ui_html

        for app in ("translator", "analyzer"):
            rendered = load_ui_html(app, {"__LOGO_HTML__": "<img/>", "__APP_VERSION__": "2.0.0"})
            assert "<!DOCTYPE html>" in rendered
            assert "/*__ACX_INLINE_CSS__*/" not in rendered
            assert "/*__ACX_INLINE_JS__*/" not in rendered
            assert "__LOGO_HTML__" not in rendered
            assert "__APP_VERSION__" not in rendered
            assert "<style>" in rendered and "<script>" in rendered

    def test_analyzer_i18n_json_key_parity_across_all_4_languages(self):
        from acx_gui.ui_loader import load_i18n_dict

        bundle = load_i18n_dict("analyzer", ("pl", "en", "zh", "ru"))
        assert set(bundle.keys()) == {"pl", "en", "zh", "ru"}
        pl_keys = set(bundle["pl"].keys())
        assert len(pl_keys) >= 200
        for code in ("en", "zh", "ru"):
            assert set(bundle[code].keys()) == pl_keys, f"Key mismatch in analyzer_{code}.json"

    def test_translator_i18n_fallback_and_lang_files(self):
        from acx_gui.translator_config import load_ui_strings

        fb = json.loads((ROOT / "acx_gui/i18n/translator_fallback.json").read_text(encoding="utf-8"))
        assert "btn_start" in fb and "mode_hybrid" in fb
        pl_strings = load_ui_strings("pl", force_reload=True)
        en_strings = load_ui_strings("en", force_reload=True)
        assert pl_strings.get("btn_start")
        assert en_strings.get("btn_start")


class TestLicensingAndGuiApis:
    def test_licensing_module_validates_key_format_offline(self):
        from acx_core.licensing import normalize_activation_key, verify_activation_key_online

        assert normalize_activation_key(" acp-test-1234-5678 ") == "ACP-TEST-1234-5678"
        bad = verify_activation_key_online("not-a-valid-key")
        assert bad["ok"] is False
        assert bad["code"] == "format"

    def test_gui_entrypoints_import_and_expose_apis_without_opening_windows(self):
        import gui_analiza_launcher as ga
        import gui_launcher as gl

        assert ga.AnalyzerGUIAPI is not None
        assert gl.HermesAPI is not None
        an_bundle = ga.get_i18n_bundle("pl")
        assert isinstance(an_bundle, dict) and len(an_bundle) >= 200

    def test_hex_cards_sorted_by_pipeline_stage_order(self):
        app_js = (ROOT / "acx_gui/ui/translator/app.js").read_text(encoding="utf-8")
        assert "function _hexCardStageRank(" in app_js
        assert "function _stripCardNumPrefix(" in app_js
        assert ".sort((a, b) => a.rank - b.rank)" in app_js
        # Cloud mode uses localized titles (hex_c1_title/hex_c2_title/hex_c3_title) and never duplicates #4 badge
        assert "t.hex_c3_title || 'Cloud #3'" in app_js
        assert "title: 'Cloud #1'" not in app_js
        assert "title: 'Cloud #2'" not in app_js
        assert "title: 'Cloud #3'" not in app_js
        assert "primaryRoles: (cPrOn && cPrSrc === 'cascade') ? [1, 2, 3, 4]" not in app_js

    def test_translator_has_aiocr_window_button_and_updated_4lang_tooltips(self, monkeypatch):
        import subprocess
        from acx_gui.translator_api import HermesAPI
        from acx_gui.translator_config import load_ui_strings
        from acx_gui.ui_loader import load_ui_html

        html = load_ui_html("translator", {"__LOGO_HTML__": "", "__APP_VERSION__": "2.2.0"})
        assert "btn-open-aiocr" in html
        assert "openAiocrWindow()" in html
        assert "white-space:normal" in html

        for lang in ("pl", "en", "ru", "zh"):
            s = load_ui_strings(lang, force_reload=True)
            assert s.get("btn_open_aiocr"), f"Missing btn_open_aiocr in {lang}"
            body = s.get("tip_aiocr_body", "")
            assert body and "LM Studio" in body, f"Updated AIOCR tooltip missing LM Studio in {lang}"
            assert "niedokładne" not in body and "inaccurate" not in body and "неточны" not in body

        launched = []

        def _fake_popen(cmd, **kw):
            launched.append((cmd, kw))
            return object()

        monkeypatch.setattr(subprocess, "Popen", _fake_popen)
        api = HermesAPI.__new__(HermesAPI)
        res = api.open_aiocr_window()
        assert res.get("ok") is True
        assert launched and launched[0][0][1].endswith("image_text_GUI.py")
