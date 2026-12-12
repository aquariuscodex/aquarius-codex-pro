"""Smoke tests for the thin CLI entrypoint, acx_core.pipeline orchestrator and RE_ assembly path."""

from __future__ import annotations

import importlib.util
import pathlib
import subprocess
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestThinEntrypointAndArchitecture:
    def test_aquarius_translator_is_thin_cli_entrypoint(self):
        cli_path = ROOT / "aquarius_translator.py"
        lines = cli_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) < 150, f"Expected thin entrypoint < 150 lines, got {len(lines)}"

    def test_acx_core_has_zero_webview_dependency_across_all_modules(self):
        for py_file in (ROOT / "acx_core").rglob("*.py"):
            txt = py_file.read_text(encoding="utf-8")
            for ln in txt.splitlines():
                stripped = ln.strip()
                if stripped.startswith("#"):
                    continue
                assert not stripped.startswith("import webview"), f"webview import in {py_file}"
                assert not stripped.startswith("from webview"), f"webview import in {py_file}"

    def test_spec_from_file_location_preserves_legacy_exports(self):
        cli_path = ROOT / "aquarius_translator.py"
        spec = importlib.util.spec_from_file_location("aquarius_translator_smoke_probe", str(cli_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for attr in (
            "main",
            "extract_pdf_images",
            "extract_vector_figures",
            "translate_text_google_free",
            "write_clean_pdf_slice",
            "latex_to_unicode",
            "load_glossary_dict",
            "build_fallback_toc_from_html",
            "run_quality_gate_and_heal",
        ):
            assert hasattr(mod, attr), f"Missing backward-compatible export: {attr}"

    def test_cli_missing_arg_and_missing_file_exit_cleanly(self):
        r1 = subprocess.run(
            [sys.executable, str(ROOT / "aquarius_translator.py")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        assert r1.returncode == 1
        assert "PDF" in r1.stdout or "Podaj" in r1.stdout

        r2 = subprocess.run(
            [sys.executable, str(ROOT / "aquarius_translator.py"), str(ROOT / "__nonexistent_test_book__.pdf")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        assert r2.returncode == 1
        assert "Nie znaleziono" in r2.stdout


class TestRebuildAssemblySmoke:
    def test_end_to_end_html_toc_fingerprint_and_epub_assembly(self, tmp_path):
        from acx_core.builders.epub_builder import export_html_to_epub, mark_chapter_starts
        from acx_core.builders.html_builder import (
            build_colophon_html,
            build_glossary_appendix_html,
            inject_zero_width_fingerprint,
            render_latex_math_in_html,
        )
        from acx_core.builders.html_postprocess import build_fallback_toc_from_html
        from acx_core.builders.toc_sync import enforce_global_toc_monotonic

        p_long = (
            "<p>To jest przykładowy akapit podręcznika chemii ogólnej z równaniem "
            "$E = mc^{2}$ oraz prostym opisem reakcji chemicznej.</p>"
        )
        sections = [
            f'<section id="chunk-1"><h1>Rozdział 1. Wstęp</h1>{p_long}{p_long}</section>',
            f'<section id="chunk-2"><h1>Rozdział 2. Termodynamika</h1>{p_long}{p_long}</section>',
        ]

        app_html, app_title = build_glossary_appendix_html({"enthalpy": "entalpia"}, "pl", has_existing_index=False)
        sections.append(app_html)

        sections, toc_html, toc_meta = build_fallback_toc_from_html(sections, "Spis treści", appendix_title=app_title)
        assert toc_html and len(toc_meta) >= 2

        sections, toc_html, toc_meta, _ = enforce_global_toc_monotonic(sections, toc_meta, "Spis treści")
        sections, _ = mark_chapter_starts(sections, toc_meta)
        rendered_sections = []
        total_math = 0
        for sec in sections:
            r_sec, n_m = render_latex_math_in_html(sec)
            rendered_sections.append(r_sec)
            total_math += n_m
        assert total_math >= 2

        fp_sections = inject_zero_width_fingerprint(rendered_sections)
        fp_sections.insert(0, build_colophon_html("pl", position="start"))
        fp_sections.append(build_colophon_html("pl", position="end"))

        epub_out = tmp_path / "RE_smoke_book_PL.epub"
        ok = export_html_to_epub(
            epub_path=str(epub_out),
            book_title="Chemia Testowa",
            target_lang="pl",
            toc_heading="Spis treści",
            has_cover=False,
            cover_png="",
            chunk_sections=fp_sections,
            images_dir=str(tmp_path),
            rel_folder_name="smoke",
            toc_meta=toc_meta,
        )
        assert ok is True
        assert epub_out.is_file()
        with zipfile.ZipFile(epub_out, "r") as zf:
            names = zf.namelist()
            assert "mimetype" in names
            assert any(n.endswith("toc.ncx") for n in names)
