"""Release v2.0.0 tests: version single-source, Free/Pro licensing flags, Quick Start 3-page sample."""

from __future__ import annotations

import pathlib
from pypdf import PdfReader

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestVersionAndLicensingTiers:
    def test_single_source_version_is_2_0_0_everywhere(self):
        from acx_core.licensing import APP_VERSION as LIC_VER
        from acx_core.version import APP_VERSION
        from acx_gui.analyzer_api import APP_VERSION as AN_VER
        from acx_gui.translator_config import APP_VERSION as TR_VER

        assert APP_VERSION == "2.2.0"
        assert LIC_VER == APP_VERSION
        assert AN_VER == APP_VERSION
        assert TR_VER == APP_VERSION

    def test_license_tiers_and_feature_flags(self):
        from acx_core.licensing import get_feature_flags, get_license_tier

        assert get_license_tier({}) == "free"
        assert get_license_tier({"activation_ok": True}) == "non_commercial"
        pro_key = "ACP-PRO-1234-5678"
        assert get_license_tier({"activation_key": pro_key}) == "free"  # sam wygląd klucza nic nie daje
        assert get_license_tier({"license_tier": "pro"}) == "free"
        assert get_license_tier({"activation": {"key": pro_key, "activated": False, "type": "pro"}}) == "free"
        assert get_license_tier({"activation": {"key": pro_key, "activated": True, "type": "non-commercial"}}) == "non_commercial"
        pro_cfg = {"activation": {"key": pro_key, "activated": True, "type": "pro"}}
        assert get_license_tier(pro_cfg) == "pro"
        assert get_license_tier(dict(pro_cfg, license_tier="free")) == "free"

        f_free = get_feature_flags({})
        assert f_free["is_pro"] is False
        assert f_free["commercial_use"] is False
        assert f_free["vision_audit"] is True

        f_pro = get_feature_flags(pro_cfg)
        assert f_pro["is_pro"] is True
        assert f_pro["commercial_use"] is True
        assert f_pro["remove_watermark"] is True


class TestQuickStartSample:
    def test_quickstart_sample_is_valid_3_page_pdf(self, tmp_path):
        from acx_core.quickstart import DEFAULT_QUICKSTART_PDF, ensure_quickstart_sample

        built = ensure_quickstart_sample(str(tmp_path / "qs.pdf"))
        r = PdfReader(built)
        assert len(r.pages) == 3
        assert "Table of Contents" in (r.pages[0].extract_text() or "")
        assert "Chapter 1" in (r.pages[1].extract_text() or "")
        assert "Chapter 2" in (r.pages[2].extract_text() or "")
        assert pathlib.Path(DEFAULT_QUICKSTART_PDF).is_file()

    def test_translator_ui_exposes_quickstart_button_and_api(self):
        from acx_gui.translator_api import HermesAPI
        from acx_gui.ui_loader import load_ui_html

        html = load_ui_html("translator")
        assert "btn-quickstart" in html
        assert "loadQuickstartSample" in html
        assert hasattr(HermesAPI, "load_quickstart_sample")


class TestWindowsInstallerManifest:
    def test_inno_setup_script_bundles_v2_packages_and_version(self):
        from acx_core.version import APP_VERSION

        iss = (ROOT / "installer" / "AquariusCodexPro.iss").read_text(encoding="utf-8")
        assert f'#define AppVersion "{APP_VERSION}"' in iss
        for required_entry in (
            'Source: "acx_core\\*"',
            'Source: "acx_analyzer\\*"',
            'Source: "acx_gui\\*"',
            'Source: "samples\\quickstart_sample_3p.pdf"',
            'Source: "requirements.txt"',
            'Source: "requirements-optional.txt"',
            'Source: "AIOCR Translator\\aiocr_*.py"',
            'Source: "AIOCR Translator\\slownik_pl\\*"',
            "recursesubdirs",
            "WebView2Installed",
        ):
            assert required_entry in iss, f"Missing installer entry: {required_entry}"
        licenses = (ROOT / "THIRD_PARTY_LICENSES").read_text(encoding="utf-8")
        assert "RapidOCR" in licenses and "ONNX Runtime" in licenses
