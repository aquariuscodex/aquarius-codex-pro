"""Number check: years, quantities and other figures of the original against the translation (no AI, no tokens).

A wrong number reads perfectly smoothly, so neither the language nor the length checks notice it. Numbers are compared
by their digits only (1,000 = 1 000 = 1.000, 3.14 = 3,14); words, Roman numerals and Chinese numerals count as numbers."""

from __future__ import annotations

import os
import re
from collections import Counter

REPORT_NAME = "kontrola_liczb.md"
_SUBSUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉⁻₋⁺₊", "01234567890123456789--++")
_FULLWIDTH = str.maketrans("０１２３４５６７８９％．，", "0123456789%.,")
_TOKEN = re.compile(r"\d+(?:(?:[.,:'’]|[ \u00a0\u202f\u2009](?=\d{3}(?!\d)))\d+)*")
_GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f\u2009]\d{3})+(?!\d)")
_ROMAN = re.compile(r"\b(?=[IVXLCDM]{2,})M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})\b")
_PAGE_LINE = re.compile(r"^\s*(?:第\s*\d+\s*页|(?:page|strona|str\.|s\.)?\s*[-–—]?\s*\d{1,4}\s*[-–—]?(?:\s*(?:of|z|/)\s*\d{1,4})?)\s*$", re.I)
_CJK_DIGIT = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"〇": 0, "两": 2, "兩": 2, "廿": 20, "卅": 30}
_CJK_UNIT = {"十": 10, "百": 100, "千": 1000, "万": 10000, "萬": 10000, "亿": 100000000, "億": 100000000}
_CJK_RUN = re.compile("[" + "".join(list(_CJK_DIGIT) + list(_CJK_UNIT)) + "]{2,}|[" + "".join(_CJK_UNIT) + "]")
_WORDS_EN = {
    w: v for v, ws in {
        10: "ten", 11: "eleven", 12: "twelve twelfth dozen", 13: "thirteen thirteenth", 14: "fourteen fourteenth",
        15: "fifteen fifteenth", 16: "sixteen sixteenth", 17: "seventeen seventeenth", 18: "eighteen eighteenth",
        19: "nineteen nineteenth", 20: "twenty twentieth", 30: "thirty thirtieth", 40: "forty", 50: "fifty", 60: "sixty",
        70: "seventy", 80: "eighty", 90: "ninety", 100: "hundred hundreds hundredth century", 1000: "thousand thousands thousandth",
        1000000: "million millions", 1000000000: "billion billions",
    }.items() for w in ws.split()
}
# beginnings of Polish number words (they are inflected); the longest beginning wins
_STEMS_PL = {
    "dziesię": 10, "dziesią": 10, "jedenast": 11, "jedenaś": 11, "dwunast": 12, "dwanaś": 12, "tuzin": 12, "trzynast": 13,
    "trzynaś": 13, "czternast": 14, "czternaś": 14, "piętnast": 15, "piętnaś": 15, "szesnast": 16, "szesnaś": 16,
    "siedemnast": 17, "siedemnaś": 17, "osiemnast": 18, "osiemnaś": 18, "dziewiętnast": 19, "dziewiętnaś": 19,
    "dwudziest": 20, "dwadzieśc": 20, "trzydzie": 30, "czterdzie": 40, "pięćdziesi": 50, "sześćdziesi": 60,
    "siedemdziesi": 70, "osiemdziesi": 80, "dziewięćdziesi": 90, "setk": 100, "stulec": 100, "dwieśc": 200, "dwustu": 200, "trzyst": 300,
    "czteryst": 400, "pięćset": 500, "sześćset": 600, "siedemset": 700, "osiemset": 800, "dziewięćset": 900,
    "tysiąc": 1000, "tysięc": 1000, "tysiącl": 1000, "milion": 1000000, "miliard": 1000000000, "półtora": 15,
}
_STEM_RE = re.compile(r"\b(" + "|".join(sorted(_STEMS_PL, key=len, reverse=True)) + r")\w*|\b(sto|stu)\b", re.I)


def _digits(token: str) -> str:
    return re.sub(r"\D", "", token)


def _roman(s: str) -> int:
    v = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    return sum(-v[a] if i + 1 < len(s) and v[a] < v[s[i + 1]] else v[a] for i, a in enumerate(s))


def _cjk_value(run: str) -> int | None:
    if not any(c in _CJK_UNIT for c in run):  # 一九八四
        return int("".join(str(_CJK_DIGIT[c]) for c in run)) if all(_CJK_DIGIT[c] < 10 for c in run) else None
    total = section = cur = 0
    for c in run:
        if c in _CJK_DIGIT:
            cur = _CJK_DIGIT[c]
        else:
            u = _CJK_UNIT[c]
            if u >= 10000:
                total += (section + cur or 1) * u
                section = cur = 0
            else:
                section += (cur or 1) * u
                cur = 0
    return total + section + cur


def clean_source(text: str) -> str:
    """Without lines that hold only a page number; words divided at a line end stay as they are."""
    return "\n".join(ln for ln in (text or "").splitlines() if not _PAGE_LINE.match(ln))


def _normal(text: str) -> str:
    t = (text or "").translate(_SUBSUP).translate(_FULLWIDTH)
    t = t.replace("{,}", ",").replace("−", "-")
    t = re.sub(r"\^\s*\{?\s*\d*\s*[-+]\s*\}?(?!\d)", " ", t)  # an ion's charge, SO_4^{2-}, is not part of the number before it
    t = re.sub(r"\s*[\^_]\s*\{?\s*([-+]?\d+)\s*\}?", r"\1", t)  # 10^{3} reads as 103, the way PDF text gives 10³
    return re.sub(r'"id"\s*:\s*"[^"]*"', " ", t)


def numbers_in(text: str) -> list[tuple[str, int]]:
    """[(token as printed, position)]"""
    return [(m.group(0), m.start()) for m in _TOKEN.finditer(_normal(text))]


def _known(text: str) -> set[str]:
    """Digit strings of everything in the text that can stand for a number."""
    t = _normal(text)
    out: set[str] = set()
    for m in _TOKEN.finditer(t):
        out.add(_digits(m.group(0)))
        out.update(re.findall(r"\d+", m.group(0)))
    out.update(re.findall(r"\d+", t))
    out.update(_digits(m.group(0)) for m in _GROUPED.finditer(t))
    out.update(str(_roman(m.group(0))) for m in _ROMAN.finditer(t))
    for m in _CJK_RUN.finditer(t):
        v = _cjk_value(m.group(0))
        if v is not None:
            out.add(str(v))
    low = t.lower()
    words = re.findall(r"[a-z]+", low)
    vals = [_WORDS_EN.get(w) for w in words]
    small = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9}
    for i, v in enumerate(vals):
        if v is None:
            continue
        out.add(str(v))
        nxt = small.get(words[i + 1]) if i + 1 < len(words) else None
        prv = (small.get(words[i - 1]) or vals[i - 1]) if i else None
        if 20 <= v <= 90 and nxt:
            out.add(str(v + nxt))
        if v >= 100 and prv:
            out.add(str(prv * v))
    for m in _STEM_RE.finditer(low):
        out.add(str(_STEMS_PL.get(m.group(1), 100) if m.group(1) else 100))
    return out


def _has(num: str, known: set[str], joined: str) -> bool:
    n = num.lstrip("0") or "0"
    if num in known or n in known:
        return True
    if len(n) == 4 and n[0] in "12":
        if n.endswith("0") and (n[2:] in known or str(int(n[:2]) + 1) in known and n[2:] in known):
            return True  # the 1950s / lata 50. XX wieku
        if n[2:] in known and any(len(k) == 4 and k[:2] == n[:2] for k in known):
            return True  # 1914-18
        if n.endswith("00") and str(int(n[:2])) in known:
            return True  # the 1800s / XVIII wiek
    if len(n) == 2 and any(len(k) == 4 and k[0] in "12" and (k.endswith(n) or k.startswith(n)) for k in known):
        return True  # '95, the 70s, a year divided by the layout
    if n.endswith("000") and any(n[:-3 * k].rstrip("0") in known or n[:-3 * k] in known for k in (1, 2, 3) if len(n) > 3 * k and n.endswith("000" * k)):
        return True  # 5 000 000 / 5 mln
    if n + "000" in known or n + "000000" in known:
        return True
    # scales written differently: "1.5 million" - "1 500 000"
    core = n.rstrip("0")
    if len(n) > 4 and len(core) >= 2 and core in known:
        return True
    return len(n) >= 4 and n in joined  # glued or divided by the layout


_LABEL_BEFORE = re.compile(r"(?:fig(?:ure|ura|\.)?|table|tab\.|rys\.?|page|pages|pp?\.|str\.|footnote|chapter|图|表|第)\s*(?:\d+[-–.]\s*)?$", re.I)


def _is_marker(text: str, tok: str, pos: int) -> bool:
    """Footnote marks [12], list numbers at a line start and figure or page references: layout, not content."""
    t = _normal(text)
    before, after = t[max(0, pos - 14):pos], t[pos + len(tok):pos + len(tok) + 3]
    if before.endswith("[") and after.startswith("]"):
        return True
    if re.search(r"[—–•]\s*$", before) and len(tok) <= 2:  # "— 13 Jeśli…": a list number moved behind a dash
        return True
    if re.search(r"(?:^|\n)\s*[(\[]?$", before if pos > 14 else "\n" + before) and re.match(r"[.)\]]", after):
        return True
    if re.match(r"\s*月", t[pos + len(tok):]):  # a month: its name is used in the translation
        return True
    return bool(_LABEL_BEFORE.search(before))


def _worth(num: str) -> bool:
    return len(num.lstrip("0")) >= 2


def _around(text: str, pos: int, width: int = 60) -> str:
    t = _normal(text)
    return re.sub(r"\s+", " ", t[max(0, pos - width): pos + width]).strip()


def compare_numbers(source: str, translation: str, body: str | None = None) -> dict:
    """{'total', 'missing': [(number, source context)], 'extra': [(number, translation context)]}"""
    src = clean_source(source)
    body = translation if body is None else body  # without headings: their numbers may be added by the program
    s_tok, t_tok = numbers_in(src), numbers_in(body)
    s_known, t_known = _known(src), _known(translation)
    s_join, t_join = re.sub(r"\D", "", _normal(src)), re.sub(r"\D", "", _normal(translation))
    res = {"total": 0, "missing": [], "extra": []}

    def scan(tokens, text, known, joined, bucket):
        seen: Counter = Counter()
        for tok, pos in tokens:
            num = _digits(tok)
            if not _worth(num):
                continue
            if bucket == "missing":
                res["total"] += 1
            if _has(num, known, joined) or _is_marker(text, tok, pos):
                continue
            parts = [p for p in re.findall(r"\d+", tok) if _worth(p)]
            if len(re.findall(r"\d+", tok)) > 1 and all(_has(p, known, joined) for p in parts) and parts:
                continue
            seen[num] += 1
            if seen[num] == 1:
                res[bucket].append((tok, _around(text, pos)))

    scan(s_tok, src, t_known, t_join, "missing")
    scan(t_tok, body, s_known, s_join, "extra")
    return res


def html_texts(html: str) -> tuple[str, str]:
    """(whole text, text without headings) of a translated chunk."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    for el in soup.find_all(["head", "style", "script", "noscript"]):
        el.decompose()
    for el in soup.find_all(["sup", "sub", "b", "i", "em", "strong", "span"]):
        el.unwrap()
    soup.smooth()
    whole = soup.get_text(" ")
    for el in soup.find_all(["h1", "h2", "h3", "h4"]):
        el.decompose()
    return whole, soup.get_text(" ")


def _drop_layout_numbers(results: dict[int, dict], ranges: dict[int, tuple[int, int]]) -> None:
    """Printed page numbers (constant shift against the PDF page) and numbers of running headers leave the list."""
    n = len(results)
    if n < 3:
        return
    for bucket in ("missing", "extra"):
        shift: dict[int, set[int]] = {}
        spread: dict[str, set[int]] = {}
        for idx, r in results.items():
            for tok, _ctx in r[bucket]:
                num = _digits(tok)
                spread.setdefault(num, set()).add(idx)
                if idx in ranges and tok.isdigit() and len(num) <= 4:
                    for p in range(ranges[idx][0], ranges[idx][1] + 1):
                        shift.setdefault(int(num) - p, set()).add(idx)
        need = max(3, round(0.08 * n))
        pages = {d for d, chunks in shift.items() if len(chunks) >= need}
        header = {num for num, chunks in spread.items() if len(chunks) >= max(4, round(0.2 * n))}
        for idx, r in results.items():
            a, b = ranges.get(idx, (1, 0))
            r[bucket] = [
                (tok, ctx) for tok, ctx in r[bucket]
                if _digits(tok) not in header
                and not (tok.isdigit() and any(int(tok) - p in pages for p in range(a, b + 1)))
            ]


def check_book(sources: dict[int, str], htmls: dict[int, str], ranges: dict[int, tuple[int, int]] | None = None) -> dict[int, dict]:
    """{chunk: {'total', 'missing', 'extra'}} for every chunk that has a source text."""
    results = {}
    for idx, src in sources.items():
        if not (src or "").strip() or idx not in htmls:
            continue
        whole, body = html_texts(htmls[idx])
        if len(whole.strip()) < 40:
            continue
        results[idx] = compare_numbers(src, whole, body)
    _drop_layout_numbers(results, ranges or {})
    return results


def chunk_warning(r: dict) -> str:
    parts = []
    if r["missing"]:
        parts.append("brak " + ", ".join(t for t, _ in r["missing"][:5]) + ("…" if len(r["missing"]) > 5 else ""))
    if r["extra"]:
        parts.append("nie ma w oryginale " + ", ".join(t for t, _ in r["extra"][:5]) + ("…" if len(r["extra"]) > 5 else ""))
    return "liczby do sprawdzenia: " + "; ".join(parts) if parts else ""


def report_markdown(results: dict[int, dict], ranges: dict[int, tuple[int, int]], title: str = "") -> str:
    bad = {i: r for i, r in sorted(results.items()) if r["missing"] or r["extra"]}
    total = sum(r["total"] for r in results.values())
    n = sum(len(r["missing"]) + len(r["extra"]) for r in bad.values())
    out = [f"# 🔢 Kontrola liczb{' — ' + title if title else ''}", "",
           f"Liczb w oryginale: **{total}** · do sprawdzenia: **{n}** · paczek z uwagami: **{len(bad)}** z {len(results)}", "",
           "To podpowiedź, nie wyrok: liczba zapisana słownie w innym języku albo zgubiona w układzie strony też może się tu znaleźć.", ""]
    for i, r in bad.items():
        a, b = ranges.get(i, (0, 0))
        out += [f"## Paczka {i}" + (f" (str. {a}–{b})" if a else ""), ""]
        out += [f"- **{t}** — jest w oryginale, nie ma w tłumaczeniu: „…{c}…”" for t, c in r["missing"]]
        out += [f"- **{t}** — jest w tłumaczeniu, nie ma w oryginale: „…{c}…”" for t, c in r["extra"]]
        out.append("")
    return "\n".join(out)


def run_after_gate(html_files: dict[int, str], src_texts: dict[int, str], ranges: dict[int, tuple[int, int]],
                   report_dir: str, title: str = "") -> str:
    """Step of the quality gate: prints chunks with doubtful numbers, saves the report, returns a summary line."""
    htmls = {}
    for idx, path in html_files.items():
        if path and os.path.isfile(path) and not path.lower().endswith("_toc_skipped.html"):
            with open(path, encoding="utf-8", errors="replace") as fh:
                htmls[idx] = fh.read()
    results = check_book(src_texts, htmls, ranges)
    if not results:
        return ""
    bad = {i: chunk_warning(r) for i, r in sorted(results.items()) if r["missing"] or r["extra"]}
    total = sum(r["total"] for r in results.values())
    if not bad:
        line = f"🔢 Kontrola liczb: ✅ {total} liczb z oryginału zgadza się z tłumaczeniem."
        print(line, flush=True)
        return line
    n = sum(len(results[i]["missing"]) + len(results[i]["extra"]) for i in bad)
    path = os.path.join(report_dir, REPORT_NAME)
    os.makedirs(report_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(report_markdown(results, ranges, title))
    print(f"🔢 Kontrola liczb: ⚠️ {n} do sprawdzenia w {len(bad)} paczkach (liczb w oryginale: {total}).")
    for i, w in list(bad.items())[:12]:
        print(f"    🔢 Paczka #{i}: {w}")
    if len(bad) > 12:
        print(f"    … i {len(bad) - 12} kolejnych paczek.")
    print(f"    Pełna lista ze zdaniami: {path}", flush=True)
    return f"🔢 Kontrola liczb: ⚠️ {n} do sprawdzenia w {len(bad)} paczkach — lista w {REPORT_NAME} (folder backupu)."


def check_backup(folder: str) -> str:
    """A finished book from its backup folder (chunk PDFs and HTML files side by side). Returns the summary line."""
    from pypdf import PdfReader

    pdfs, htmls = {}, {}
    for fn in os.listdir(folder):
        m = re.search(r"_chunk_(\d+)([._].*)$", fn)
        if m and m.group(2) == ".pdf":
            pdfs[int(m.group(1))] = os.path.join(folder, fn)
        elif m and fn.lower().endswith(".html"):
            htmls[int(m.group(1))] = os.path.join(folder, fn)
    src, ranges, page = {}, {}, 1
    for idx in sorted(pdfs):
        try:
            pages = PdfReader(pdfs[idx]).pages
            src[idx] = "\n".join(p.extract_text() or "" for p in pages)
        except Exception:
            continue
        ranges[idx] = (page, page + len(pages) - 1)
        page += len(pages)
    return run_after_gate({i: htmls[i] for i in src if i in htmls}, src, ranges, folder, os.path.basename(os.path.normpath(folder)))


if __name__ == "__main__":
    import sys

    for _folder in sys.argv[1:]:
        print(f"\n=== {os.path.basename(os.path.normpath(_folder))}")
        print(check_backup(_folder) or "Brak paczek z tekstem źródłowym w tym folderze.")
