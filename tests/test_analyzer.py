"""Unit & smoke tests for acx_analyzer package and thin analiza_backup.py CLI entrypoint."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestAnalyzerModularArchitecture:
    def test_analiza_backup_is_thin_cli_entrypoint(self):
        lines = (ROOT / "analiza_backup.py").read_text(encoding="utf-8").splitlines()
        assert len(lines) < 150

    def test_acx_analyzer_has_zero_webview_dependency(self):
        for py_file in (ROOT / "acx_analyzer").rglob("*.py"):
            for ln in py_file.read_text(encoding="utf-8").splitlines():
                s = ln.strip()
                assert not s.startswith("import webview"), f"webview import in {py_file}"
                assert not s.startswith("from webview"), f"webview import in {py_file}"

    def test_backward_compatible_exports_for_gui_and_tests(self):
        import analiza_backup as ab
        from acx_analyzer import actions, chunk_auditor, comparator, final_auditor, scorer, text_checks

        assert ab.analyze_book_dir is chunk_auditor.analyze_book_dir
        assert ab.audit_final_book_files is final_auditor.audit_final_book_files
        assert ab.compute_book_quality_score is scorer.compute_book_quality_score
        assert ab.compare_book_dirs is comparator.compare_book_dirs
        assert ab.reset_chunks_in_book_dir is actions.reset_chunks_in_book_dir
        assert ab.check_language is text_checks.check_language


class TestAnalyzerChecksAndScorer:
    def test_scorer_clean_vs_penalized_book(self):
        from acx_analyzer.scorer import compute_book_quality_score

        clean_score, clean_grade, clean_bd = compute_book_quality_score(
            total_chunks=5,
            critical_count=0,
            warning_count=0,
            final_audit={"has_final_html": True},
            glossary_human_violations=0,
            sqlite_outdated_count=0,
        )
        assert clean_score == 100
        assert clean_grade

        broken_score, _, broken_bd = compute_book_quality_score(
            total_chunks=5,
            critical_count=2,
            warning_count=2,
            final_audit={"has_final_html": True, "duplicate_toc_blocks": 1},
            glossary_human_violations=2,
            sqlite_outdated_count=1,
            missing_count=1,
        )
        assert broken_score < clean_score
        assert broken_bd["chunks_penalty"] > 0

    def test_discover_and_reset_backup_dir(self, tmp_path):
        from acx_analyzer.actions import discover_book_dirs, is_book_backup_dir, reset_chunks_in_book_dir

        book_dir = tmp_path / "SampleBook_PL"
        book_dir.mkdir()
        (book_dir / "SampleBook_PL_progress.json").write_text(
            json.dumps({"completed": {"1": "SampleBook_chunk_1_PL.html"}, "failed": [2]}),
            encoding="utf-8",
        )
        (book_dir / "SampleBook_chunk_1_PL.html").write_text("<p>Test</p>", encoding="utf-8")

        assert is_book_backup_dir(str(book_dir)) is True
        found = discover_book_dirs(str(tmp_path))
        assert any(pathlib.Path(d).name == "SampleBook_PL" for d in found)

        res = reset_chunks_in_book_dir(str(book_dir), [1])
        assert res["ok"] is True
        assert res["reset_count"] == 1
        assert res["removed_files"] == 1

    def test_cli_help_runs_cleanly(self):
        r = subprocess.run(
            [sys.executable, str(ROOT / "analiza_backup.py"), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        assert r.returncode == 0
        assert "backup" in r.stdout.lower()
