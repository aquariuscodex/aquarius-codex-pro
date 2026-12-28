"""Shared LaTeX escaping, control-char repair, array conversion and Unicode rendering.

Used identically by both Aquarius Translator and Backup Analyzer so that
formulas seen by the reader and checked by the analyzer always match 1:1.
"""

from __future__ import annotations

import html as html_lib
import re
from bs4 import BeautifulSoup

# Protect unescaped LaTeX backslashes (\text, \times, \frac, \begin, \rho...) before json.loads
_JSON_LATEX_ESC_RE = re.compile(
    r'(?<!\\)((?:\\\\)*)\\(?=(?:'
    r'(?:[dt]?frac|text(?:bf|it|rm|sf|tt)?|tilde|begin|binom|boxed)\s*\{'
    r'|(?:forall|times|theta|triangle|bullet|beta|bigl|bigr|bmod|rightarrow|rho|rangle|rfloor|rceil|nabla|neq|nleq|ngeq)(?![A-Za-z])'
    r'|right(?=[)\]\}|.\\])'
    r'))'
)


def _escape_latex_in_json_text(raw: str) -> str:
    """Doubles unescaped LaTeX backslashes (\\text, \\times, \\frac, \\begin, \\rho...) before json.loads."""
    if not raw or "\\" not in raw:
        return raw
    return _JSON_LATEX_ESC_RE.sub(r"\1\\\\", raw)


escape_latex_in_json_text = _escape_latex_in_json_text

_RAW_LATEX_RE = re.compile(
    r"\$[^$\n]{0,160}\\[A-Za-z]{2,}[^$\n]{0,160}\$"
    r"|\\(?:frac|sqrt|cdot|alpha|beta|theta|pi|sum|int|left|right)\b"
)
_NUM_DOLLAR_RE = re.compile(r"(?<![\\$])\$(\s?[-−]?[£€¥]?\s?\d+(?:[.,]\d+)*\s?)\$(?![$\d])")

_LATEX_CTRL_FIX = [
    ("\x0c", "f", ("rac", "orall", "lat")),
    ("\x08", "b", ("eta", "egin", "ar", "igl", "igr", "ig", "inom", "ullet", "oxed", "f", "mod")),
    ("\t", "t", ("imes", "heta", "anh", "an", "extbf", "extit", "extrm", "extsf", "exttt", "ext", "au", "ilde", "op", "o", "riangle", "frac")),
    ("\r", "r", ("ho", "ightarrow", "ight", "angle", "m", "floor", "ceil")),
    ("\x07", "a", ("lpha", "pprox", "ngle", "rcsin", "rccos", "rctan", "st")),
    ("\x0b", "v", ("ec", "arepsilon", "arphi", "dots", "ee")),
    ("\n", "n", ("eq", "abla", "eg", "leq", "geq")),
]
_LATEX_CTRL_RES = [
    (re.compile(re.escape(ch) + r"(?=(?:" + "|".join(tails) + r")(?![a-z]))"), "\\" + letter)
    for ch, letter, tails in _LATEX_CTRL_FIX
]
_LATEX_INLINE_NL_NU_RE = re.compile(r"\n(?=u(?![A-Za-z]))")
_LATEX_EATEN_TAIL_RES = [
    (re.compile(r"(?<![\\A-Za-z])rac(?=\s*\{)"), r"\frac"),
    (re.compile(r"(?<![\\A-Za-z])ext(bf|it|rm|sf|tt)?(?=\s*\{)"), r"\text\1"),
    (re.compile(r"(?<![\\A-Za-z])imes(?![A-Za-z])"), r"\times"),
    (re.compile(r"(?<![\\A-Za-z])egin(?=\s*\{)"), r"\begin"),
    (re.compile(r"(?<![\\A-Za-z])ightarrow(?![A-Za-z])"), r"\rightarrow"),
    (re.compile(r"(?<![\\A-Za-z])heta(?![A-Za-z])"), r"\theta"),
]
_MATH_SPAN_RE = re.compile(
    r"(\$\$)(?!\s*\$)([^$]{1,1500}?)\1"
    r"|(\$)(?!\$)([^$]{1,1500}?)\3"
    r"|(\\\()(.{1,1500}?)(\\\))"
    r"|(\\\[)(.{1,1500}?)(\\\])",
    flags=re.DOTALL,
)


def repair_latex_control_chars(html_str: str) -> tuple[str, int]:
    """Restores LaTeX commands corrupted by JSON control chars (\\f->FF, \\t->TAB, \\b->BS, \\r->CR, \\n->LF)
    and eaten tails (ext{, imes, rac{, egin{, ightarrow, heta) inside math delimiters."""
    if not html_str or ("$" not in html_str and "\\(" not in html_str and "\\[" not in html_str):
        return html_str, 0
    n = 0

    def _fix(m):
        nonlocal n
        if m.group(1) is not None:
            open_d, body, close_d = m.group(1), m.group(2), m.group(1)
        elif m.group(3) is not None:
            open_d, body, close_d = m.group(3), m.group(4), m.group(3)
        elif m.group(5) is not None:
            open_d, body, close_d = m.group(5), m.group(6), m.group(7)
        else:
            open_d, body, close_d = m.group(8), m.group(9), m.group(10)
        new = body
        for rx, repl in _LATEX_CTRL_RES:
            new = rx.sub(lambda _m, r=repl: r, new)
        if open_d in ("$", "\\("):
            new = _LATEX_INLINE_NL_NU_RE.sub(lambda _m: r"\n", new)
        for rx, repl in _LATEX_EATEN_TAIL_RES:
            if r"\1" in repl:
                new = rx.sub(lambda mm, p=repl: p.replace(r"\1", mm.group(1) or ""), new)
            else:
                new = rx.sub(lambda _m, r=repl: r, new)
        if open_d == "$" and "\\" in new and new != new.strip():
            new = new.strip()
        if new != body:
            n += 1
        return open_d + new + close_d

    return _MATH_SPAN_RE.sub(_fix, html_str), n


def merge_split_display_math(html_str: str) -> tuple[str, int]:
    """Merges a $$ ... $$ display block split across adjacent <p> tags into a single paragraph."""
    if not html_str or html_str.count("$$") < 2:
        return html_str, 0
    soup = BeautifulSoup(html_str, "html.parser")
    merged = 0
    for p in list(soup.find_all("p")):
        if getattr(p, "decomposed", False) or p.parent is None:
            continue
        if p.get_text().count("$$") % 2 == 0:
            continue
        group = []
        cnt = p.get_text().count("$$")
        nxt = p.find_next_sibling()
        while nxt is not None and nxt.name == "p" and len(group) < 6:
            group.append(nxt)
            cnt += nxt.get_text().count("$$")
            if cnt % 2 == 0:
                break
            nxt = nxt.find_next_sibling()
        if cnt % 2 == 1:
            p_txt = p.get_text()
            if p_txt.count("$$") % 2 == 1:
                # Repair broken display-math delimiters inside a single <p> (e.g. "$$\\overline{... $$- ...$")
                if p_txt.count("$$") >= 3 and re.search(r"(?<!\$)\$\s*$", p_txt):
                    # Starts with $$ and ends with single $ -> upgrade trailing $ to $$ and strip stray middle $$
                    new_txt = re.sub(r"(?<!\$)\$(\s*)$", r"$$\1", p_txt)
                    # Keep only outermost $$ pair when inner $$ sits inside an unclosed expression
                    if new_txt.count("$$") > 2:
                        first_i = new_txt.find("$$")
                        last_i = new_txt.rfind("$$")
                        inner = new_txt[first_i + 2 : last_i].replace("$$", " ")
                        new_txt = new_txt[: first_i + 2] + inner + new_txt[last_i:]
                    p.clear()
                    p.append(new_txt)
                else:
                    # Single unmatched $$ — strip only the stray delimiter without counting as a paragraph merge
                    for t_node in list(p.find_all(string=lambda x: "$$" in x)):
                        t_node.replace_with(t_node.replace("$$", ""))
            continue
        for g in group:
            p.append(" ")
            for ch in list(g.contents):
                p.append(ch.extract())
            g.decompose()
            merged += 1
    return (str(soup), merged) if merged else (html_str, 0)


_ARRAY_BLOCK_RE = re.compile(
    r"^\s*\$\$\s*\\begin\{(array|tabular|matrix|pmatrix|bmatrix)\}(?:\{[^}]*\})?(.*?)\\end\{\1\}\s*\$\$\s*$",
    re.S,
)


def display_math_arrays_to_tables(html_str: str) -> tuple[str, int]:
    """Converts $$\\begin{array}...\\end{array}$$ blocks into readable HTML tables when not in scientific mode."""
    if not html_str or "begin{" not in html_str:
        return html_str, 0
    soup = BeautifulSoup(html_str, "html.parser")
    n = 0
    for p in list(soup.find_all("p")):
        if p.find(["img", "svg", "math", "table"]):
            continue
        m = _ARRAY_BLOCK_RE.match(p.get_text())
        if not m:
            continue
        body = re.sub(r"\\rule\s*\{[^}]*\}\s*\{[^}]*\}|\\hline|\\cline\{[^}]*\}", " ", m.group(2))
        rows = []
        for row in re.split(r"\\\\", body):
            cells = [latex_to_unicode(c).strip() for c in row.split("&")]
            if any(cells):
                rows.append(cells)
        if not rows:
            continue
        width = max(len(r) for r in rows)
        tbl = soup.new_tag("table")
        tbl["class"] = ["acx-math-table"]
        for ri, r in enumerate(rows):
            tr = soup.new_tag("tr")
            for c in r + [""] * (width - len(r)):
                td = soup.new_tag("th" if ri == 0 else "td")
                td.string = c
                tr.append(td)
            tbl.append(tr)
        p.replace_with(tbl)
        n += 1
    return (str(soup), n) if n else (html_str, 0)


def strip_numeric_dollar_math(html_str: str) -> tuple[str, int]:
    """Strips redundant $ delimiters around bare numbers/prices like $2.11$ -> 2.11."""
    if not html_str or "$" not in html_str:
        return html_str, 0
    n = 0

    def _sub(m):
        nonlocal n
        n += 1
        return m.group(1).strip()

    return _NUM_DOLLAR_RE.sub(_sub, html_str), n


def count_raw_latex(html_str: str) -> int:
    """Counts remaining raw LaTeX expressions outside rendered SVG/MathML/code blocks."""
    if not html_str or ("\\" not in html_str and "$" not in html_str):
        return 0
    txt = re.sub(r"(?is)<(svg|math|script|style|code|pre)\b.*?</\1>", " ", html_str)
    txt = re.sub(r"<[^>]+>", " ", txt)
    return len(_RAW_LATEX_RE.findall(html_lib.unescape(txt)))


_LTX_SYMBOLS = {
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "neq": "≠", "ne": "≠", "approx": "≈", "infty": "∞", "to": "→", "rightarrow": "→", "leftarrow": "←",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔", "iff": "⇔", "implies": "⇒", "int": "∫", "iint": "∬",
    "oint": "∮", "sum": "Σ", "prod": "Π", "partial": "∂", "nabla": "∇", "Delta": "Δ", "delta": "δ", "alpha": "α",
    "beta": "β", "gamma": "γ", "Gamma": "Γ", "theta": "θ", "Theta": "Θ", "pi": "π", "Pi": "Π", "epsilon": "ε",
    "varepsilon": "ε", "mu": "μ", "sigma": "σ", "Sigma": "Σ", "omega": "ω", "Omega": "Ω", "phi": "φ", "varphi": "φ",
    "Phi": "Φ", "lambda": "λ", "Lambda": "Λ", "rho": "ρ", "tau": "τ", "eta": "η", "zeta": "ζ", "xi": "ξ", "kappa": "κ",
    "nu": "ν", "chi": "χ", "psi": "ψ", "Psi": "Ψ", "ldots": "…", "dots": "…", "cdots": "⋯", "vdots": "⋮",
    "propto": "∝", "equiv": "≡", "sim": "∼", "simeq": "≃", "angle": "∠", "circ": "°", "degree": "°", "prime": "′",
    "in": "∈", "notin": "∉", "subset": "⊂", "cup": "∪", "cap": "∩", "forall": "∀", "exists": "∃", "neg": "¬",
    "parallel": "∥", "perp": "⊥", "therefore": "∴", "because": "∵", "cdotp": "·", "ast": "∗", "star": "⋆",
    "langle": "⟨", "rangle": "⟩", "lbrace": "{", "rbrace": "}", "{": "{", "}": "}", "%": "%", "$": "$", "&": "&",
    "_": "_", "#": "#", "quad": " ", "qquad": "  ", ",": " ", ";": " ", ":": " ", "!": "", " ": " ",
}
_LTX_FUNCS = (
    "sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "lim", "exp", "max", "min", "sinh", "cosh",
    "tanh", "arcsin", "arccos", "arctan", "det", "deg", "sup", "inf", "lg",
)
_LTX_DROP = (
    "left", "right", "displaystyle", "textstyle", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl",
    "Bigr", "limits", "nolimits", "mathrm", "mathbf", "mathit", "mathsf", "mathcal", "boldsymbol", "rm", "bf", "it",
    "overline", "underline", "widehat", "widetilde",
)
_SUP = dict(zip("0123456789+-−=()nixyabcdeklmoprstuvw", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿⁱˣʸᵃᵇᶜᵈᵉᵏˡᵐᵒᵖʳˢᵗᵘᵛʷ"))
_SUB = dict(zip("0123456789+-−=()aeioxhklmnpstj", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑᵢₒₓₕₖₗₘₙₚₛₜⱼ"))
_BR = r"\{((?:[^{}]|\{[^{}]*\})*)\}"


def _ltx_wrap(s: str) -> str:
    s = s.strip()
    if len(s) <= 1 or re.fullmatch(r"[\w.,′!]+|\([^()]*\)|√\S+|[\w.]+[⁰¹²³⁴⁵⁶⁷⁸⁹ⁿˣʸ]+", s):
        return s
    return "(" + s + ")"


def _ltx_script(s: str, table: dict, mark: str) -> str:
    s = s.strip()
    if s and all(ch in table for ch in s):
        return "".join(table[ch] for ch in s)
    return mark + (s if len(s) == 1 else "(" + s + ")")


_SPACED_DOCLING_SIG_RE = re.compile(
    r"(?:\b\d\s+\d\s*\.\s*\d|\b\d\s+\.\s+\d|\b[a-z](?:\s+[a-z]){3,}\b)"
)
_SPACED_3LETTER_UNITS = {
    "mol", "cal", "atm", "bar", "sec", "min", "day", "amp", "ohm", "erg",
    "rad", "deg", "gas", "ion", "air", "ice", "log", "sin", "cos", "tan",
    "max", "sum", "lim", "ppm", "ppb", "amu", "vol", "sol",
}
_SPACED_LETTERS_RE = re.compile(r"(?<![\\A-Za-z])([a-z](?: [a-z]){2,})(?![A-Za-z])")


def normalize_spaced_docling_latex(expr: str) -> str:
    """Repairs Docling OCR spaced-out LaTeX tokens (e.g. '2 8 . 3 5', 'g l y c i n e', 'm o l')
    while leaving ordinary algebraic formulas like 'a x + b' untouched."""
    if not expr or not _SPACED_DOCLING_SIG_RE.search(expr):
        return expr
    s = expr
    # Tighten Docling spaces around command braces / delimiters
    s = re.sub(r"\\left\s+([(\[{|])", r"\\left\1", s)
    s = re.sub(r"\\right\s+([)\]}|])", r"\\right\1", s)
    s = re.sub(r"\\(frac|dfrac|tfrac|sqrt|text|mathrm)\s+\{", r"\\\1{", s)
    # Collapse spaced decimal numbers: '2 8 . 3 5' -> '28.35', '0 . 3 7 8' -> '0.378'
    s = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", s)
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"(?<=\d) (?=\d)", "", s)
    # Collapse spaced lowercase words (>=4 letters or known 3-letter scientific units/words)
    def _join_word(m):
        joined = m.group(1).replace(" ", "")
        if len(joined) >= 4 or joined in _SPACED_3LETTER_UNITS:
            return r"\text{" + joined + "}"
        return m.group(0)

    s = _SPACED_LETTERS_RE.sub(_join_word, s)
    return s


def latex_to_unicode(expr: str) -> str:
    """Converts a LaTeX expression to readable Unicode (e.g. \\frac{1}{60} -> 1/60, x^{2} -> x²)."""
    s = normalize_spaced_docling_latex(expr)
    s = re.sub(r"\\(?:text|textrm|textit|textbf|operatorname|mbox|mathrm|mathbf|mathit)\s*" + _BR, r"\1", s)
    for _ in range(6):
        prev = s
        s = re.sub(
            r"\\[dt]?frac\s*" + _BR + r"\s*" + _BR,
            lambda m: _ltx_wrap(latex_to_unicode(m.group(1))) + "/" + _ltx_wrap(latex_to_unicode(m.group(2))),
            s,
        )
        s = re.sub(
            r"\\sqrt\s*\[([^\]]+)\]\s*" + _BR,
            lambda m: _ltx_script(m.group(1), _SUP, "") + "√" + _ltx_wrap(latex_to_unicode(m.group(2))),
            s,
        )
        s = re.sub(r"\\sqrt\s*" + _BR, lambda m: "√" + _ltx_wrap(latex_to_unicode(m.group(1))), s)
        s = re.sub(r"\\sqrt\s*(\w)", r"√\1", s)
        if s == prev:
            break
    s = re.sub(r"\^\s*\{?\s*\\(?:circ|degree)\s*\}?", "°", s)
    s = re.sub(r"\^\s*" + _BR, lambda m: _ltx_script(latex_to_unicode(m.group(1)), _SUP, "^"), s)
    s = re.sub(r"_\s*" + _BR, lambda m: _ltx_script(latex_to_unicode(m.group(1)), _SUB, "_"), s)
    s = re.sub(r"\^\s*([\w+\-−])", lambda m: _ltx_script(m.group(1), _SUP, "^"), s)
    s = re.sub(r"_\s*([\w])", lambda m: _ltx_script(m.group(1), _SUB, "_"), s)

    def _cmd(m):
        name = m.group(1)
        if name in _LTX_SYMBOLS:
            return _LTX_SYMBOLS[name]
        if name in _LTX_FUNCS:
            return name + " "
        if name in _LTX_DROP:
            return ""
        return name

    s = re.sub(r"\\([A-Za-z]+|[{}%$&_#,;:! ])", _cmd, s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\b(" + "|".join(_LTX_FUNCS) + r") +([⁰¹²³⁴⁵⁶⁷⁸⁹⁻ⁿ]+)", r"\1\2", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\s+([,.;)])", r"\1", s)
    return s.strip()


_LTX_SPAN_RE = re.compile(
    r"(?<![\\$])(\${1,2})(?!\s*\d+(?:[.,]\d+)?\s*\$)([^$<>]{1,800}?)(?<!\\)\1(?!\d)",
    flags=re.DOTALL,
)
_LTX_BARE_RE = re.compile(r"\\(?:[dt]?frac|sqrt)\s*(?:\[[^\]]+\]\s*)?" + _BR + r"(?:\s*" + _BR + r")?")
_LTX_BARE_SYM_RE = re.compile(
    r"\\(" + "|".join(
        sorted([k for k in list(_LTX_SYMBOLS) + list(_LTX_DROP) if re.fullmatch(r"[A-Za-z]{2,}", k)], key=len, reverse=True)
    ) + r")(?![A-Za-z])"
)
_LTX_SKIP_TAGS_RE = re.compile(r"(?is)<(svg|math|script|style|code|pre)\b.*?</\1>")


def latex_to_readable_html(html_str: str) -> tuple[str, int]:
    """Replaces raw LaTeX inside HTML text nodes with readable Unicode while keeping SVG/MathML/code intact."""
    if not html_str or ("\\" not in html_str and "$" not in html_str and "^" not in html_str):
        return html_str, 0
    n = 0
    keep: list[str] = []

    def _stash(m):
        keep.append(m.group(0))
        return f"\x00K{len(keep) - 1}\x00"

    work = _LTX_SKIP_TAGS_RE.sub(_stash, html_str)
    parts = re.split(r"(<[^>]+>)", work)
    for i, seg in enumerate(parts):
        if not seg or seg.startswith("<") or ("\\" not in seg and "$" not in seg and "^" not in seg):
            continue

        def _span(m):
            nonlocal n
            body = m.group(2)
            if "\\" not in body and not re.search(r"[\^_{}]", body):
                if not re.search(
                    r"[=+\-−×·/]|^\s*[A-Za-z]\s*$|^\s*[A-Za-z][\w]{0,3}\s*$|^\s*[A-Za-z]['′]*\([^()$]{0,20}\)\s*$",
                    body,
                ):
                    if not (
                        body == body.strip()
                        and len(body) <= 40
                        and re.fullmatch(r"[\w\s,.;'′()\[\]]+", body)
                        and all(len(w) <= 4 for w in re.findall(r"[^\W\d_]+", body))
                        and re.search(r"[A-Za-z]", body)
                    ):
                        return m.group(0)
            n += 1
            return latex_to_unicode(body)

        seg2 = _LTX_SPAN_RE.sub(_span, seg)

        def _bare(m):
            nonlocal n
            n += 1
            return latex_to_unicode(m.group(0))

        seg2 = _LTX_BARE_RE.sub(_bare, seg2)

        def _bare_sym(m):
            nonlocal n
            n += 1
            k = m.group(1)
            return _LTX_SYMBOLS.get(k, "")

        seg2 = _LTX_BARE_SYM_RE.sub(_bare_sym, seg2)
        # Clean broken/unclosed LaTeX command prefixes like '\overline{\frac{u'
        if "\\overline" in seg2 or "\\underline" in seg2:
            seg2 = re.sub(r"\\(?:overline|underline)\s*\{?", "", seg2)
        if "\\frac{" in seg2:
            seg2 = re.sub(r"\\[dt]?frac\s*\{", "", seg2)

        def _sup_repl(m):
            nonlocal n
            n += 1
            return "".join(_SUP.get(ch, ch) for ch in m.group(1))

        seg2 = re.sub(
            r"(?<=[\w)\]])\^([-−+]?\d{1,3}|[nxy])(?![\w{])",
            _sup_repl,
            seg2,
        )
        parts[i] = seg2
    out = "".join(parts)
    out = re.sub(r"\x00K(\d+)\x00", lambda m: keep[int(m.group(1))], out)
    return out, n


def _reader_text(txt: str) -> str:
    """Text as seen by the reader after assembly (LaTeX converted to readable Unicode)."""
    if not txt or ("\\" not in txt and "$" not in txt):
        return txt
    try:
        return latex_to_readable_html(txt.replace("<", "‹").replace(">", "›"))[0]
    except Exception:
        return txt


_FORMULA_START_RE = re.compile(
    r"^(?:[^\s=]{1,18}\s*=|(?:log|ln|lg|sin|cos|tan|cot|lim|exp|max|min|d[a-zα-ω]?/d|d[²³]|∫|√|[a-zα-ω]\s*[(/=+\-−×·]))",
)


def _is_formula_para(txt: str) -> bool:
    t = (txt or "").strip()
    return bool(_FORMULA_START_RE.match(t)) or ("=" in t[:30] and len(re.findall(r"[^\W\d_]{4,}", t[:40])) <= 2)


_DISPLAY_MATH_RE = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", flags=re.DOTALL)
_INLINE_PAREN_RE = re.compile(r"\\\((.+?)\\\)", flags=re.DOTALL)
_INLINE_DOLLAR_RE = re.compile(r"(?<!\\)(?<!\$)\$(?!\$)(?=\S)([^\n$]{1,320}?)(?<=\S)\$(?!\$)(?!\d)")


def _is_valid_inline_math(expr: str) -> bool:
    s = (expr or "").strip()
    if not s or len(s) > 320:
        return False
    if re.fullmatch(r"\d+(?:[.,\s]\d+)*", s):
        return False
    if re.search(r"[\\^_=+\-*/<>|{}()\[\]≤≥≠≈∞∑∫∂√±×÷·→←⇌α-ωΑ-Ω]", s):
        return True
    if len(s) <= 4 and re.fullmatch(r"[A-Za-z][A-Za-z0-9']*", s):
        return True
    return False


def _protect_latex_tokens(text: str, include_inline_dollar: bool = True) -> tuple[str, dict[str, str]]:
    """Replaces LaTeX expressions with safe placeholder tokens before Google Translate or Markdown."""
    if not text:
        return text, {}
    math_map: dict[str, str] = {}

    def _store(val: str, is_block: bool) -> str:
        prefix = "ACXMATHBLK" if is_block else "ACXMATHINL"
        tok = f"{prefix}{len(math_map):04d}END"
        math_map[tok] = val
        return f"\n\n{tok}\n\n" if is_block else tok

    out = _DISPLAY_MATH_RE.sub(lambda m: _store(m.group(0), True), text)
    out = _INLINE_PAREN_RE.sub(lambda m: _store(m.group(0), False), out)
    if include_inline_dollar:
        def _sub_inline(m):
            if _is_valid_inline_math(m.group(1)):
                return _store(m.group(0), False)
            return m.group(0)
        out = _INLINE_DOLLAR_RE.sub(_sub_inline, out)
    return out, math_map


def _restore_latex_tokens(text: str, math_map: dict[str, str]) -> str:
    if not math_map or not text:
        return text
    out = text
    for tok, orig in math_map.items():
        out = re.sub(re.escape(tok), lambda _, v=orig: v, out, flags=re.IGNORECASE)
    return out
