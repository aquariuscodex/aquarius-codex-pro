import pytest

import aquarius_translator as at
import analiza_backup as ab


class TestJsonLatexEscaping:
    def test_escape_preserves_valid_double_backslashes_and_newlines(self):
        raw = r'{"output": "Linia 1\nLinia 2: $\\text{H}_2\\text{O}$ i $2 \\times 10^{-3}$"}'
        escaped = at._escape_latex_in_json_text(raw)
        out = at._unwrap_llm_json_response(escaped)
        assert "Linia 1\nLinia 2:" in out
        assert r"\text{H}_2\text{O}" in out
        assert r"\times 10^{-3}" in out

    def test_unwrap_json_single_backslash_chemistry_formulas(self):
        broken_json = (
            r'{"output": "Reakcja: $\text{H}_2\text{O}$ oraz $6.022 \times 10^{23}$, '
            r'ułamek $\frac{1}{2}$, strzałka $\rightarrow$, gęstość $\rho$, rozpad $\beta$."}'
        )
        out = at._unwrap_llm_json_response(broken_json)
        assert r"\text{H}_2\text{O}" in out
        assert r"\times 10^{23}" in out
        assert r"\frac{1}{2}" in out
        assert r"\rightarrow" in out
        assert r"\rho" in out
        assert r"\beta" in out
        for ctrl in ("\t", "\x0c", "\x08", "\r"):
            assert ctrl not in out
        for eaten in (" ext{", " imes", " rac{", " ightarrow"):
            assert eaten not in out

    def test_salvage_truncated_json_keeps_latex_commands(self):
        truncated = (
            r'[{"id": 1, "output": "Wzór: $\frac{\text{mol}}{\text{dm}^3} = 2 \times 10^{-2}$ i $\begin{aligned}x=1\end{aligned}$'
        )
        out = at._salvage_json_output(truncated)
        assert r"\frac{\text{mol}}{\text{dm}^3}" in out
        assert r"\times 10^{-2}" in out
        assert r"\begin{aligned}" in out

    def test_plain_json_escapes_not_corrupted(self):
        raw = r'{"output": "Pierwszy akapit.\nNastępny akapit: next table total."}'
        out = at._unwrap_llm_json_response(raw)
        assert out == "Pierwszy akapit.\nNastępny akapit: next table total."


class TestRepairLatexControlChars:
    def test_repairs_control_chars_inside_dollar_and_paren_math(self):
        html = (
            "<p>Woda $\text{H}_2\text{O}$, stała $6.02 \times 10^{23}$, "
            "ułamek $\frac{dy}{dx}$, kąt $\theta$, równanie \\(\beta + \rho \\neq 0\\).</p>"
        )
        # Explicitly embed actual control chars (\t, \x0c, \x08, \r, \n) as after raw json.loads
        corrupted = (
            "<p>Woda $\text{H}_2\text{O}$, stała $6.02 \times 10^{23}$, "
            "ułamek $\x0crac{dy}{dx}$, kąt $\theta$, równanie \\(\x08eta + \rho \neq 0\\).</p>"
        )
        fixed, count = at.repair_latex_control_chars(corrupted)
        assert count >= 4
        assert r"$\text{H}_2\text{O}$" in fixed
        assert r"$6.02 \times 10^{23}$" in fixed
        assert r"$\frac{dy}{dx}$" in fixed
        assert r"$\theta$" in fixed
        assert r"\(\beta + \rho \neq 0\)" in fixed

    def test_repairs_eaten_tails_when_control_chars_already_stripped(self):
        html = (
            "<p>Wzór: $ ext{H}_2 ext{O} + 2 imes 10^{-3} = rac{1}{2}$, "
            "$$ egin{aligned} a ightarrow b \\end{aligned}$$ oraz \\( extbf{NaCl} + heta \\).</p>"
        )
        fixed, count = at.repair_latex_control_chars(html)
        assert count == 3
        assert r"\text{H}_2 \text{O}" in fixed
        assert r"\times 10^{-3}" in fixed
        assert r"\frac{1}{2}" in fixed
        assert r"\begin{aligned}" in fixed
        assert r"\rightarrow" in fixed
        assert r"\textbf{NaCl}" in fixed
        assert r"\theta" in fixed

    def test_does_not_touch_normal_prose_outside_math(self):
        html = "<p>Prose words: race, extra, times, begin, theta, fractional.</p>"
        fixed, count = at.repair_latex_control_chars(html)
        assert fixed == html
        assert count == 0


class TestLatexToReadableAndParity:
    @pytest.mark.parametrize(
        "expr,expected",
        [
            (r"\frac{1}{60}", "1/60"),
            (r"x^{2} + y_{1}", "x² + y₁"),
            (r"\sqrt{a+b}", "√(a+b)"),
            (r"\text{H}_2\text{O}", "H₂O"),
            (r"6.022 \times 10^{23}", "6.022 × 10²³"),
        ],
    )
    def test_latex_to_unicode_and_analyzer_parity(self, expr, expected):
        tr_out = at.latex_to_unicode(expr)
        ab_out = ab.latex_to_unicode(expr)
        assert tr_out == expected
        assert ab_out == tr_out

    def test_latex_to_readable_html_preserves_svg_math_code_and_currency(self):
        html = (
            r'<p>Cena od $5 do $10, wzór $\frac{1}{2} \times x^2$, '
            r'kod <code>$\frac{a}{b}$</code> i <svg>$\times$</svg>.</p>'
        )
        out_tr, n_tr = at.latex_to_readable_html(html)
        out_ab, n_ab = ab.latex_to_readable_html(html)
        assert n_tr >= 1
        assert "$5" in out_tr and "$10" in out_tr
        assert "1/2 × x²" in out_tr
        assert r"<code>$\frac{a}{b}$</code>" in out_tr
        assert r"<svg>$\times$</svg>" in out_tr
        assert out_ab == out_tr
        assert n_ab == n_tr

    def test_normalize_spaced_docling_latex_fixes_numbers_and_words_safely(self):
        from acx_core.shared.latex import normalize_spaced_docling_latex

        raw = r"2 8 . 3 5 \div g l y c i n e = 0 . 3 7 8 \, m o l \ g l y c i n e"
        fixed = normalize_spaced_docling_latex(raw)
        assert "28.35" in fixed
        assert "0.378" in fixed
        assert r"\text{glycine}" in fixed
        assert r"\text{mol}" in fixed
        assert "g l y c i n e" not in fixed

        # Plain algebra is untouched
        algebra = r"a x + b y = c"
        assert normalize_spaced_docling_latex(algebra) == algebra

        # Both translator and analyzer produce clean Unicode
        uni = at.latex_to_unicode(raw)
        assert "28.35" in uni and "0.378" in uni and "mol" in uni and "glycine" in uni
        assert ab.latex_to_unicode(raw) == uni
