from acx_core.quality import quality_gate, response_guard, text_cleaner


class TestResponseGuard:
    def test_passes_language_guard_rejects_english_leak_in_polish(self):
        en_block = (
            "The water molecule consists of two hydrogen atoms and one oxygen atom. "
            "This fundamental property makes water essential for all living organisms on Earth and for chemistry."
        )
        ok, reason = response_guard._passes_language_guard(en_block, "Polish")
        assert ok is False
        assert "wyciek" in reason.lower() or "polskich" in reason.lower()

        pl_block = (
            "Cząsteczka wody składa się z dwóch atomów wodoru i jednego atomu tlenu. "
            "Ta podstawowa właściwość sprawia, że woda jest niezbędna dla wszystkich organizmów żywych."
        )
        ok_pl, _ = response_guard._passes_language_guard(pl_block, "Polish")
        assert ok_pl is True

    def test_strip_aquarius_artifacts_html(self):
        html = '<aside class="colophon-box">Aquarius</aside><p>Właściwy tekst książki.</p>'
        out = response_guard.strip_aquarius_artifacts_html(html)
        assert "colophon-box" not in out
        assert "Właściwy tekst książki." in out


class TestTextCleanerAndQualityGate:
    def test_strip_repeating_copyright_footers_keeps_single_drops_repeating(self):
        md_single = "Copyright John Smith 2020\n\nNormalny tekst książki."
        out1, n1 = text_cleaner.strip_repeating_copyright_footers_md(md_single)
        assert n1 == 0 and "Copyright John Smith 2020" in out1

        md_rep = "Copyright John Smith 2020\n\nAkapit 1.\n\nCopyright John Smith 2020\n\nAkapit 2."
        out2, n2 = text_cleaner.strip_repeating_copyright_footers_md(md_rep)
        assert n2 == 2 and "Copyright John Smith 2020" not in out2

    def test_fix_literal_newlines_preserves_latex_nu(self):
        sections = [r"<p>Pierwsze zdanie.\nDrugie zdanie ze wzorem $\nu = c / \lambda$.</p>"]
        fixed, n = text_cleaner.fix_literal_newlines(sections)
        assert n >= 1
        assert r"\nu" in fixed[0]

    def test_qg_address_list_guard(self):
        addr = "Prof. E. A. Muller, D-3400 Gottingen, West Germany; Dr. H. Schmidt, 8000 Zurich, Switzerland"
        assert quality_gate._qg_looks_like_address_list(addr) is True
        prose = "The professor walked down the street in Germany and spoke with his friend about the weather."
        assert quality_gate._qg_looks_like_address_list(prose) is False
