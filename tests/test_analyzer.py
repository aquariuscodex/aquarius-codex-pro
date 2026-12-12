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


class TestPhase4cNewAnalyzerChecks:
    def test_audit_rendered_pdf_detects_blank_pages(self, tmp_path):
        from pypdf import PdfWriter
        from acx_analyzer.final_auditor import audit_rendered_pdf

        pdf_path = tmp_path / "book_with_blank.pdf"
        w = PdfWriter()
        w.add_blank_page(width=400, height=600)
        w.add_blank_page(width=400, height=600)
        with open(pdf_path, "wb") as fh:
            w.write(fh)

        issues: list[dict] = []
        aud = audit_rendered_pdf(str(pdf_path), str(tmp_path), outline=[], expects_toc=False, issues=issues)
        assert aud["blank_pages"] == [1, 2]
        assert aud["blank_pages_count"] == 2
        assert any(i.get("category") == "pdf_blank_pages" for i in issues)

    def test_detect_detached_figure_captions(self):
        from bs4 import BeautifulSoup
        from acx_analyzer.final_auditor import detect_detached_figure_captions

        html = (
            '<figure><img src="a.png"/></figure>'
            "<p>Akapit 1 opisujący ogólny kontekst zagadnienia.</p>"
            "<p>Akapit 2 zupełnie inny temat w rozdziale.</p>"
            "<p>Akapit 3 kolejny blok tekstu.</p>"
            "<p>Akapit 4 oddziela obrazek od podpisu.</p>"
            "<p>Rys. 1. Schemat przepływu energii w układzie zamkniętym.</p>"
        )
        detached = detect_detached_figure_captions(BeautifulSoup(html, "html.parser"), max_gap_blocks=2)
        assert len(detached) == 1
        assert "Rys. 1." in detached[0]["caption"]
        assert detached[0]["block_distance"] >= 3

        html_ok = '<figure><img src="a.png"/></figure><p>Rys. 1. Podpis tuż pod grafiką.</p>'
        assert detect_detached_figure_captions(BeautifulSoup(html_ok, "html.parser"), max_gap_blocks=2) == []

    def test_detect_duplicate_blocks_ignores_distinct_list_items_and_si_units(self):
        from bs4 import BeautifulSoup
        from acx_analyzer.text_checks import detect_duplicate_blocks

        html_si = (
            "<p>1. Próbka roztworu wzorcowego o stężeniu 10 mL w temperaturze 20 °C przy ciśnieniu 101 kPa.</p>"
            "<p>2. Próbka roztworu wzorcowego o stężeniu 25 mL w temperaturze 40 °C przy ciśnieniu 202 kPa.</p>"
            "<p>3. Próbka roztworu wzorcowego o stężeniu 50 mL w temperaturze 60 °C przy ciśnieniu 303 kPa.</p>"
        )
        dup_p, max_b, _ = detect_duplicate_blocks(BeautifulSoup(html_si, "html.parser"))
        assert dup_p == 0 and max_b == 0

    def test_boundary_dup_sentences_ignores_distinct_chemical_labels_and_subscripts(self):
        from bs4 import BeautifulSoup
        from acx_analyzer.text_checks import _az_boundary_dup_sentences

        html_chem = (
            "<p>HCN: nie pozostają żadne elektrony walencyjne do dalszego rozdzielenia.</p>"
            "<p>H₃CCH₃: nie pozostają żadne elektrony walencyjne do dalszego rozdzielenia.</p>"
            "<p>HCCH: nie pozostają żadne elektrony walencyjne do dalszego rozdzielenia.</p>"
        )
        n_chem, _ = _az_boundary_dup_sentences(BeautifulSoup(html_chem, "html.parser").find_all("p"))
        assert n_chem == 0

        html_real_dup = (
            "<p>Pierwszy akapit kończy się tym samym długim zdaniem powtórzonym ponownie przez model.</p>"
            "<p>Pierwszy akapit kończy się tym samym długim zdaniem powtórzonym ponownie przez model. Kolejne zdanie.</p>"
        )
        n_dup, _ = _az_boundary_dup_sentences(BeautifulSoup(html_real_dup, "html.parser").find_all("p"))
        assert n_dup == 1

    def test_continuity_ignores_equations_chem_labels_and_long_figure_captions(self):
        from bs4 import BeautifulSoup
        from acx_analyzer.text_checks import check_sentence_continuity

        html_sci = (
            "<p>$$28.35 \\div \\text{glycine} = 0.378 \\, \\text{mol glycine}$$</p>"
            "<p>Wynik ten jest zgodny z przybliżonym oszacowaniem wykonanym wcześniej w rozdziale.</p>"
            "<p>5. Krok 5. W razie potrzeby przestaw elektrony, tworząc wiązania wielokrotne, aby uzyskać oktet: HCN: utwórz dwa kolejne wiązania C-N</p>"
            "<p>HCN: sześć elektronów umieszczonych na N H₃CCH₃: nie pozostały żadne elektrony NH₃: brak atomów końcowych</p>"
            "<p>HCN: nie pozostają żadne elektrony do dalszego rozdzielenia w strukturze cząsteczki</p>"
            "<p>W każdym z poniższych przykładów narysuj strukturę po minimalnym obniżeniu stopnia utlenienia atomu węgla: (a) (b)</p>"
            "<p>RYSUNEK 21.26 Rysunek w (a) przedstawia aparat kobaltowy-60 stosowany w leczeniu raka oraz schemat wiązki promieniowania gamma.</p>"
        )
        orph, trunc = check_sentence_continuity(BeautifulSoup(html_sci, "html.parser"))
        assert (orph, trunc) == (0, 0)

        html_real_trunc = (
            "<p>To jest długi, zupełnie zwykły akapit narracyjny w beletrystyce, który ewidentnie został ucięty w samym środku wypowiedzi przez błąd modelu bez żadnej</p>"
            "<p>Następny akapit zaczyna się wielką literą od zupełnie nowej myśli i opisuje dalsze wydarzenia w książce.</p>"
        )
        _, trunc_real = check_sentence_continuity(BeautifulSoup(html_real_trunc, "html.parser"))
        assert trunc_real == 1
