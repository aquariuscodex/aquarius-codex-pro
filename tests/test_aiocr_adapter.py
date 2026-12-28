"""Tests for AIOCR API v1 adapter (Podetapy 1A & 1B)."""

from __future__ import annotations

import json
import os
import types
from PIL import Image

from acx_core.builders.aiocr_adapter import (
    AIOCR_CACHE_VERSION,
    audit_book_images_aiocr,
    build_aiocr_cfg,
    discover_aiocr_dir,
    load_aiocr_api,
    translate_book_images_aiocr,
)


def _make_png(path: str, color: tuple[int, int, int] = (240, 240, 255), size: tuple[int, int] = (220, 140)) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img = Image.new("RGB", size, color=color)
    img.save(path, format="PNG")


class TestAiocrAdapter1A:
    def test_discover_aiocr_dir_from_neighbor_and_env_without_hardcoded_drive(self, tmp_path, monkeypatch):
        fake_root = tmp_path / "workspace_drive"
        pro_dir = fake_root / "Aquarius Codex PRO"
        ideas_aiocr = fake_root / "Aquarius Ideas" / "Aquarius Codex AIOCR"
        pro_dir.mkdir(parents=True)
        ideas_aiocr.mkdir(parents=True)
        (ideas_aiocr / "aiocr_api.py").write_text("AIOCR_API_VERSION = '1'\n", encoding="utf-8")

        monkeypatch.delenv("AQUARIUS_AIOCR_DIR", raising=False)
        monkeypatch.delenv("AIOCR_DIR", raising=False)
        from acx_core import runtime

        monkeypatch.setattr(runtime, "AIOCR_DIR", "")

        found = discover_aiocr_dir(app_dir=str(pro_dir))
        assert os.path.abspath(found) == os.path.abspath(str(ideas_aiocr))

        override_dir = tmp_path / "custom_aiocr"
        override_dir.mkdir()
        (override_dir / "aiocr_api.py").write_text("AIOCR_API_VERSION = '1'\n", encoding="utf-8")
        monkeypatch.setenv("AQUARIUS_AIOCR_DIR", str(override_dir))
        assert os.path.abspath(discover_aiocr_dir(app_dir=str(pro_dir))) == os.path.abspath(str(override_dir))

    def test_discover_aiocr_dir_does_not_scan_arbitrary_neighbor_folders(self, tmp_path, monkeypatch):
        from acx_core import runtime

        fake_root = tmp_path / "isolated_drive"
        pro_dir = fake_root / "Aquarius Codex PRO"
        random_neighbor = fake_root / "przypadkowy_folder_z_dysku"
        pro_dir.mkdir(parents=True)
        random_neighbor.mkdir(parents=True)
        (random_neighbor / "aiocr_api.py").write_text("AIOCR_API_VERSION = '1'\n", encoding="utf-8")

        monkeypatch.delenv("AQUARIUS_AIOCR_DIR", raising=False)
        monkeypatch.delenv("AIOCR_DIR", raising=False)
        monkeypatch.setattr(runtime, "AIOCR_DIR", "")

        assert discover_aiocr_dir(app_dir=str(pro_dir)) == ""

    def test_build_aiocr_cfg_maps_chains_glossary_and_book_kind(self, tmp_path):
        gloss_file = tmp_path / "book_PL_glossary.txt"
        gloss_file.write_text("Water = Woda\nAcid = Kwas\n", encoding="utf-8")

        vision_chain = [
            {"name": "Local VL", "api_url": "http://127.0.0.1:1234/v1", "api_key": "local", "model_id": "qwen/qwen3-vl-4b"}
        ]
        text_chain = [
            {"name": "GT", "api_url": "https://translate.googleapis.com/translate_a/single", "api_key": "free", "model_id": "google-translate"},
            {"name": "Local Txt", "api_url": "http://127.0.0.1:1234/v1", "api_key": "local", "model_id": "google/gemma-4-12b-qat"},
        ]

        cfg = build_aiocr_cfg(
            vision_chain=vision_chain,
            text_chain=text_chain,
            target_lang="PL",
            glossary=str(gloss_file),
            book_kind="scientific",
            cache_dir=str(tmp_path / "cache"),
        )
        assert cfg["api_url"] == "http://127.0.0.1:1234/v1"
        assert cfg["vision_model"] == "qwen/qwen3-vl-4b"
        assert cfg["translate_model"] == "google/gemma-4-12b-qat"
        assert cfg["target_lang"] == "pl"
        assert "science" in cfg["context"]
        assert cfg["glossary"] == [("Water", "Woda"), ("Acid", "Kwas")]
        assert cfg["jakosc"] == "wylacz"
        assert cfg["tryb_modeli"] == "auto"
        assert cfg["detector"] == "hybrid"

    def test_load_aiocr_api_rejects_wrong_version_and_audit_summary_works(self, tmp_path):
        bad_mod = types.SimpleNamespace(
            AIOCR_API_VERSION="2",
            audit_images=lambda paths, cfg: [],
            translate_images=lambda *a, **kw: [],
        )
        mod, err = load_aiocr_api(api_module=bad_mod)
        assert mod is None
        assert "AIOCR_API_VERSION" in err

        img1 = tmp_path / "img1.png"
        img2 = tmp_path / "img2.png"
        _make_png(str(img1))
        _make_png(str(img2))

        good_mod = types.SimpleNamespace(
            AIOCR_API_VERSION="1",
            audit_images=lambda paths, cfg: [
                {"plik": "img1.png", "sciezka": paths[0], "receptura": "standard", "powody": [], "typ": "diagram", "api_version": "1"},
                {"plik": "img2.png", "sciezka": paths[1], "receptura": "pomin", "powody": ["zdjęcie bez napisów"], "typ": "photo", "api_version": "1"},
            ],
            translate_images=lambda *a, **kw: [],
        )
        res = audit_book_images_aiocr([str(img1), str(img2)], cfg={"target_lang": "pl"}, api_module=good_mod)
        assert res["ok"] is True
        assert res["total"] == 2
        assert res["to_translate"] == 1
        assert res["to_skip"] == 1
        assert res["skip_reasons"] == {"zdjęcie bez napisów": 1}


class TestAiocrExportIntegration1B:
    def test_three_images_mock_progress_per_image_originals_and_artifacts(self, tmp_path):
        images_dir = tmp_path / "pdf_out" / "Chemia"
        out_dir = tmp_path / "pdf_out"
        img_names = ["fig_1.png", "fig_2.png", "fig_3.png"]
        orig_colors = [(250, 200, 200), (200, 250, 200), (200, 200, 250)]
        for fn, col in zip(img_names, orig_colors):
            _make_png(str(images_dir / fn), color=col)

        sections = [
            '<section id="chunk-1"><img src="Chemia/fig_1.png"><img src="Chemia/fig_2.png"></section>',
            '<section id="chunk-2"><img src="Chemia/fig_3.png"></section>',
        ]

        captured_cfgs: list[dict] = []
        save_snapshots: list[dict] = []
        progress: dict = {"completed": {}}
        prog_file = str(out_dir / "Chemia_PL_progress.json")

        def _save_prog(pf: str, data: dict) -> None:
            save_snapshots.append(json.loads(json.dumps(data)))
            with open(pf, "w", encoding="utf-8") as fh:
                json.dump(data, fh)

        def _fake_audit(paths, cfg):
            captured_cfgs.append(dict(cfg))
            return [
                {"plik": os.path.basename(p), "sciezka": p, "receptura": "standard", "powody": [], "typ": "diagram", "pewnosc": 0.95, "api_version": "1"}
                for p in paths
            ]

        def _fake_translate(paths, work_out, cfg, log=None, progress=None, stop=None):
            rep_dir = os.path.join(work_out, "raport_aiocr")
            os.makedirs(rep_dir, exist_ok=True)
            rep_html = os.path.join(rep_dir, "raport.html")
            with open(rep_html, "w", encoding="utf-8") as fh:
                fh.write("<html></html>")

            # Write translated image for fig_1.png with a new pixel color
            po_1 = os.path.join(work_out, "fig_1_pl.png")
            _make_png(po_1, color=(10, 180, 90))

            if progress:
                progress(1, 3, "fig_1.png")

            rows = [
                {
                    "plik": "fig_1.png",
                    "sciezka": paths[0],
                    "status": "przetlumaczono",
                    "liczba_napisow": 4,
                    "liczba_blokow": 2,
                    "sciezka_po": po_1,
                    "sciezka_podglad_po": "",
                    "sciezka_ramki": "",
                    "raport": rep_html,
                    "receptura": "standard",
                    "typ": "diagram",
                    "bledy": [],
                    "api_version": "1",
                },
                {
                    "plik": "fig_2.png",
                    "sciezka": paths[1],
                    "status": "bez_zmian",
                    "liczba_napisow": 0,
                    "liczba_blokow": 0,
                    "sciezka_po": "",
                    "sciezka_podglad_po": "",
                    "sciezka_ramki": "",
                    "raport": rep_html,
                    "receptura": "pomin",
                    "typ": "photo",
                    "bledy": [],
                    "api_version": "1",
                },
                {
                    "plik": "fig_3.png",
                    "sciezka": paths[2],
                    "status": "blad",
                    "liczba_napisow": 0,
                    "liczba_blokow": 0,
                    "sciezka_po": "",
                    "sciezka_podglad_po": "",
                    "sciezka_ramki": "",
                    "raport": rep_html,
                    "receptura": "standard",
                    "typ": "diagram",
                    "bledy": ["timeout Vision"],
                    "api_version": "1",
                },
            ]
            with open(os.path.join(work_out, "audyt_obrazkow.json"), "w", encoding="utf-8") as fa:
                json.dump(_fake_audit(paths, cfg), fa)
            with open(os.path.join(rep_dir, "wyniki.json"), "w", encoding="utf-8") as fw:
                json.dump(rows, fw)
            return rows

        mock_api = types.SimpleNamespace(
            AIOCR_API_VERSION="1",
            audit_images=_fake_audit,
            translate_images=_fake_translate,
        )

        stats = translate_book_images_aiocr(
            chunk_sections=sections,
            images_dir=str(images_dir),
            target_lang="pl",
            target_lang_name="Polski",
            vision_chain=[{"name": "VL", "api_url": "http://127.0.0.1:1234/v1", "api_key": "local", "model_id": "qwen/qwen3-vl-4b"}],
            progress=progress,
            progress_file=prog_file,
            save_progress_fn=_save_prog,
            glossary=[("Water", "Woda")],
            book_kind="scientific",
            artifact_dir=str(out_dir),
            api_module=mock_api,
        )

        assert stats["engine_used"] == "aiocr"
        assert stats["checked"] == 3
        assert stats["applied"] == 1
        assert stats["labels"] == 4
        assert stats["kept_original"] == 1
        assert stats["no_text"] == 1
        assert stats["errors"] == 1
        # Per-image saves happened (>= 3 image saves + progress callback)
        assert len(save_snapshots) >= 3

        # Originals preserved in _orig_img
        for fn, expected_col in zip(img_names, orig_colors):
            orig_p = images_dir / "_orig_img" / fn
            assert orig_p.is_file()
            with Image.open(orig_p) as im:
                assert im.getpixel((10, 10)) == expected_col

        # fig_1 replaced in images_dir, fig_2 and fig_3 kept original
        with Image.open(images_dir / "fig_1.png") as im1:
            assert im1.getpixel((10, 10)) == (10, 180, 90)
        with Image.open(images_dir / "fig_3.png") as im3:
            assert im3.getpixel((10, 10)) == orig_colors[2]

        # Cache contains fig_1 and fig_2, but NOT fig_3 (error must not be cached so rebuild retries)
        tr_cache = progress["translated_images"]
        assert f"fig_1.png|pl|{AIOCR_CACHE_VERSION}|ai" in tr_cache
        assert f"fig_2.png|pl|{AIOCR_CACHE_VERSION}|ai" in tr_cache
        assert f"fig_3.png|pl|{AIOCR_CACHE_VERSION}|ai" not in tr_cache

        # Artifacts audyt_obrazkow.json and wyniki.json saved in artifact_dir
        assert (out_dir / "audyt_obrazkow.json").is_file()
        assert (out_dir / "wyniki.json").is_file()
        wyniki_loaded = json.loads((out_dir / "wyniki.json").read_text(encoding="utf-8"))
        assert len(wyniki_loaded) == 3

    def test_missing_aiocr_falls_back_to_aiocr_v2_legacy(self, tmp_path, monkeypatch):
        from acx_core import runtime

        images_dir = tmp_path / "imgs"
        _make_png(str(images_dir / "only.png"), size=(80, 50))  # small image -> legacy skips locally without network
        monkeypatch.setattr(runtime, "AIOCR_DIR", "")
        monkeypatch.delenv("AQUARIUS_AIOCR_DIR", raising=False)
        monkeypatch.delenv("AIOCR_DIR", raising=False)

        progress: dict = {}
        stats = translate_book_images_aiocr(
            chunk_sections=['<section><img src="imgs/only.png"></section>'],
            images_dir=str(images_dir),
            target_lang="pl",
            target_lang_name="Polski",
            vision_chain=[{"name": "VL", "api_url": "http://127.0.0.1:1234/v1", "api_key": "local", "model_id": "qwen/qwen3-vl-4b"}],
            progress=progress,
            app_dir=str(tmp_path / "isolated_pro_app"),
        )
        assert stats["engine_used"] == "aiocr_v2_legacy"
        assert stats["kept_original"] == 1


class TestAiocrRobustness:
    def test_translate_images_exception_keeps_originals_and_caches_nothing(self, tmp_path):
        img_dir = tmp_path / "imgs"
        for n in ("strona_001_img_1.png", "strona_002_img_1.png"):
            _make_png(str(img_dir / n))
        orig_bytes = (img_dir / "strona_001_img_1.png").read_bytes()

        def _boom(paths, work_out, cfg, log=None, progress=None, stop=None):
            raise ConnectionError("LM Studio is not running")

        api = types.SimpleNamespace(AIOCR_API_VERSION="1", audit_images=lambda paths, cfg: [], translate_images=_boom)
        progress: dict = {}
        sections = ['<img src="imgs/strona_001_img_1.png"/><img src="imgs/strona_002_img_1.png"/>']
        st = translate_book_images_aiocr(sections, str(img_dir), "pl", "Polish", [], progress=progress,
                                         api_module=api, artifact_dir=str(tmp_path / "out"))
        assert st["errors"] == 2 and st["applied"] == 0
        assert (img_dir / "strona_001_img_1.png").read_bytes() == orig_bytes
        assert not any(k.endswith(f"|{AIOCR_CACHE_VERSION}|ai") for k in progress.get("translated_images", {}))
        assert progress["aiocr_images"]["strona_001_img_1.png"]["status"] == "blad"
        assert not (img_dir / "_aiocr_work").exists()

    def test_translation_model_never_taken_from_another_server(self):
        vision = [{"name": "LM", "api_url": "http://127.0.0.1:1234/v1", "api_key": "local", "model_id": "qwen/qwen3-vl-4b"}]
        text = [{"name": "DS", "api_url": "https://api.deepseek.com/v1", "api_key": "k", "model_id": "deepseek-chat"}]
        cfg = build_aiocr_cfg(vision_chain=vision, text_chain=text)
        assert cfg["api_url"] == "http://127.0.0.1:1234/v1"
        assert cfg["translate_model"] != "deepseek-chat"  # would be requested from LM Studio
        cloud_v = [{"name": "Gem", "api_url": "https://generativelanguage.googleapis.com/v1beta/openai", "api_key": "k",
                    "model_id": "gemini-2.5-flash"}]
        cfg2 = build_aiocr_cfg(vision_chain=cloud_v, text_chain=text)
        assert cfg2["translate_model"] == "gemini-2.5-flash"  # the Vision model also translates on its server
        cfg3 = build_aiocr_cfg(vision_chain=[], text_chain=text)
        assert cfg3["api_url"] == "http://127.0.0.1:1234/v1" and cfg3["translate_model"] != "deepseek-chat"


def test_dense_reference_chart_keeps_original_and_is_cached(tmp_path):
    """A full periodic table (hundreds of micro-cells, few labels written) keeps the clean original - and the
    export does not crash (this branch once used an undefined name)."""
    img_dir = tmp_path / "imgs"
    _make_png(str(img_dir / "strona_005_img_1.png"))
    orig_bytes = (img_dir / "strona_005_img_1.png").read_bytes()
    out_png = tmp_path / "aiocr_out.png"
    _make_png(str(out_png), color=(10, 200, 10))

    def _translate(paths, work_out, cfg, log=None, progress=None, stop=None):
        return [{"plik": "strona_005_img_1.png", "status": "przetlumaczono", "liczba_napisow": 40,
                 "liczba_blokow": 250, "sciezka_po": str(out_png), "bledy": []}]

    api = types.SimpleNamespace(AIOCR_API_VERSION="1", audit_images=lambda paths, cfg: [], translate_images=_translate)
    progress: dict = {}
    st = translate_book_images_aiocr(['<img src="imgs/strona_005_img_1.png"/>'], str(img_dir), "pl", "Polish", [],
                                     progress=progress, api_module=api, artifact_dir=str(tmp_path / "out"))
    assert st["applied"] == 0 and st["kept_original"] == 1
    assert (img_dir / "strona_005_img_1.png").read_bytes() == orig_bytes
    key = f"strona_005_img_1.png|pl|{AIOCR_CACHE_VERSION}|ai"
    assert progress["translated_images"][key]["status"] == "kept_dense_chart"
