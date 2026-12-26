"""Tests for built-in AIOCR Translator inside Aquarius Codex PRO (Podetap 2B)."""

from __future__ import annotations

import os
import pathlib
from PIL import Image, ImageDraw

from acx_core import runtime
from acx_core.builders.aiocr_adapter import (
    audit_book_images_aiocr,
    discover_aiocr_dir,
    load_aiocr_api,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _write_stub_api(folder: pathlib.Path, marker: str = "stub") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "aiocr_api.py").write_text(
        f'AIOCR_API_VERSION = "1"\n'
        f'MARKER = {marker!r}\n'
        f'def audit_images(paths, cfg=None):\n'
        f'    return [{{"plik": p, "receptura": "standard", "powody": [], "typ": "diagram", "api_version": "1"}} for p in paths]\n'
        f'def translate_images(paths, out_dir, cfg=None, **kw):\n'
        f'    return []\n',
        encoding="utf-8",
    )


def _clear_aiocr_env(monkeypatch) -> None:
    monkeypatch.delenv("AQUARIUS_AIOCR_DIR", raising=False)
    monkeypatch.delenv("AIOCR_DIR", raising=False)
    monkeypatch.setattr(runtime, "AIOCR_DIR", "")


class TestBuiltInAiocrDiscoveryAndRealAudit:
    def test_pro_finds_builtin_aiocr_before_legacy_neighbor(self, tmp_path, monkeypatch):
        _clear_aiocr_env(monkeypatch)
        pro_dir = tmp_path / "Aquarius Codex PRO"
        builtin_dir = pro_dir / "AIOCR Translator"
        legacy_dir = tmp_path / "Aquarius Codex AIOCR"
        _write_stub_api(builtin_dir, "builtin")
        _write_stub_api(legacy_dir, "legacy")

        found = discover_aiocr_dir(app_dir=str(pro_dir))
        assert os.path.abspath(found) == os.path.abspath(str(builtin_dir))

    def test_explicit_folder_takes_priority_over_builtin(self, tmp_path, monkeypatch):
        _clear_aiocr_env(monkeypatch)
        pro_dir = tmp_path / "Aquarius Codex PRO"
        builtin_dir = pro_dir / "AIOCR Translator"
        explicit_arg_dir = tmp_path / "explicit_arg_aiocr"
        explicit_env_dir = tmp_path / "explicit_env_aiocr"
        _write_stub_api(builtin_dir, "builtin")
        _write_stub_api(explicit_arg_dir, "arg")
        _write_stub_api(explicit_env_dir, "env")

        monkeypatch.setenv("AQUARIUS_AIOCR_DIR", str(explicit_env_dir))
        assert os.path.abspath(discover_aiocr_dir(app_dir=str(pro_dir))) == os.path.abspath(str(explicit_env_dir))
        assert (
            os.path.abspath(discover_aiocr_dir(aiocr_dir=str(explicit_arg_dir), app_dir=str(pro_dir)))
            == os.path.abspath(str(explicit_arg_dir))
        )

    def test_missing_explicit_folder_does_not_break_fallback_to_builtin(self, tmp_path, monkeypatch):
        _clear_aiocr_env(monkeypatch)
        pro_dir = tmp_path / "Aquarius Codex PRO"
        builtin_dir = pro_dir / "AIOCR Translator"
        _write_stub_api(builtin_dir, "builtin")

        nonexistent = str(tmp_path / "nieistniejacy_katalog_aiocr")
        monkeypatch.setenv("AQUARIUS_AIOCR_DIR", nonexistent)
        found = discover_aiocr_dir(aiocr_dir=str(tmp_path / "brak_takiego_folderu"), app_dir=str(pro_dir))
        assert os.path.abspath(found) == os.path.abspath(str(builtin_dir))

    def test_path_with_spaces_and_polish_characters_works(self, tmp_path, monkeypatch):
        _clear_aiocr_env(monkeypatch)
        pro_dir = tmp_path / "Katalog główny żółć ąćęłńóśźż" / "Aquarius PRO"
        builtin_dir = pro_dir / "AIOCR Translator"
        _write_stub_api(builtin_dir, "polish_unicode")

        found = discover_aiocr_dir(app_dir=str(pro_dir))
        assert os.path.abspath(found) == os.path.abspath(str(builtin_dir))

        mod, err = load_aiocr_api(app_dir=str(pro_dir))
        assert err == ""
        assert mod is not None
        assert getattr(mod, "MARKER", "") == "polish_unicode"

    def test_real_builtin_aiocr_api_loads_and_audits_drawn_image_offline(self, tmp_path, monkeypatch):
        _clear_aiocr_env(monkeypatch)
        expected_dir = ROOT / "AIOCR Translator"
        assert (expected_dir / "aiocr_api.py").is_file()

        found = discover_aiocr_dir(app_dir=str(ROOT))
        assert os.path.abspath(found) == os.path.abspath(str(expected_dir))

        mod, err = load_aiocr_api(app_dir=str(ROOT))
        assert err == "", f"Unexpected load error: {err}"
        assert mod is not None
        assert str(getattr(mod, "AIOCR_API_VERSION", "")) == "1"
        assert os.path.abspath(os.path.dirname(mod.__file__)) == os.path.abspath(str(expected_dir))

        # Draw a simple diagram image locally (no network, no models)
        img_path = tmp_path / "diagram_testowy_żółć.png"
        im = Image.new("RGB", (480, 320), (255, 255, 255))
        draw = ImageDraw.Draw(im)
        draw.rectangle([40, 40, 220, 140], outline=(20, 40, 90), width=3)
        draw.line([220, 90, 320, 90], fill=(20, 40, 90), width=3)
        draw.text((65, 80), "Water (H2O)", fill=(10, 10, 10))
        draw.text((330, 80), "Vapor", fill=(10, 10, 10))
        im.save(img_path, format="PNG")

        res = audit_book_images_aiocr([str(img_path)], cfg={"target_lang": "pl"}, app_dir=str(ROOT))
        assert res["ok"] is True, f"audit_book_images_aiocr failed: {res}"
        assert res["total"] == 1
        assert len(res["audits"]) == 1
        assert isinstance(res["audits"][0], dict)
        assert res["audits"][0].get("api_version") == "1"

    def test_builtin_aiocr_survives_missing_optional_packages(self, tmp_path):
        """AIOCR must import and run audit_images even when cv2, rapidocr_onnxruntime, spylls, webview are absent."""
        import subprocess, sys

        img_path = tmp_path / "opt_test.png"
        im = Image.new("RGB", (320, 180), (255, 255, 255))
        draw = ImageDraw.Draw(im)
        draw.text((40, 70), "Sample Label", fill=(0, 0, 0))
        im.save(img_path, format="PNG")

        aiocr_dir = str(ROOT / "AIOCR Translator")
        code = (
            "import builtins, sys\n"
            f"sys.path.insert(0, {aiocr_dir!r})\n"
            "blocked = {'cv2', 'rapidocr_onnxruntime', 'spylls', 'webview'}\n"
            "orig_import = builtins.__import__\n"
            "def guarded(name, *a, **kw):\n"
            "    if name.split('.')[0] in blocked:\n"
            "        raise ImportError('blocked optional: ' + name)\n"
            "    return orig_import(name, *a, **kw)\n"
            "builtins.__import__ = guarded\n"
            "import aiocr_api, aiocr_detect, aiocr_enhance, aiocr_filters, aiocr_render, aiocr_translate\n"
            f"res = aiocr_api.audit_images([{str(img_path)!r}], {{'target_lang': 'pl'}})\n"
            "assert isinstance(res, list) and len(res) == 1\n"
            "print('OPT_MISSING_OK', res[0].get('api_version'))\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
        assert "OPT_MISSING_OK 1" in proc.stdout
