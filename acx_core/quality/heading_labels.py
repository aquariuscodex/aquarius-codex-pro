"""One translation for a heading that repeats all over the book ("Summary", "大意"), whatever the drafts called it.

Chunks are translated separately, so the same source label came back as "Streszczenie", "Główna myśl" and even
"Nieostrożny". The label is recognised by counting source lines; no AI is used."""

from __future__ import annotations

import difflib
import re
from collections import Counter

from bs4 import BeautifulSoup

_H = ["h1", "h2", "h3", "h4", "h5", "h6"]


def _key(t: str) -> str:
    return re.sub(r"[\W_]+", "", (t or "").lower())


def _title_key(t: str) -> str:
    return _key(re.sub(r"^\s*(?:\d+\.)+\s*", "", t or ""))


def _is_toc_title(text: str, titles: list[str]) -> bool:
    k = _title_key(text)
    return any(k == t or (len(t) >= 6 and (k in t and len(k) > 0.6 * len(t) or t in k and len(t) > 0.6 * len(k)
               or difflib.SequenceMatcher(None, k, t).ratio() >= 0.8)) for t in titles)


def recurring_label(src_texts: dict[int, str], skip: set[str] | None = None) -> str:
    """The one short source line that stands alone in many chunks, or "" when there is none or more than one."""
    per_chunk: Counter = Counter()
    total: Counter = Counter()
    for txt in src_texts.values():
        lines = [re.sub(r"^[【〔\[（(\s]+|[】〕\]）):：\s]+$", "", ln) for ln in (txt or "").splitlines()]
        short = [ln for ln in lines if 2 <= len(ln) <= 30 and not re.search(r"\d|[.,;!?。，；！？、]", ln) and _key(ln)]
        total.update(short)
        per_chunk.update(set(short))
    n = len([t for t in src_texts.values() if (t or "").strip()])
    good = [ln for ln, c in per_chunk.items() if c >= max(4, round(0.3 * n)) and total[ln] >= 6 and _key(ln) not in (skip or set())]
    return good[0] if len(good) == 1 else ""


def unify_headings(html_files: dict[int, str], src_texts: dict[int, str], toc_translated: list[list] | None,
                   glossary: dict[str, str] | None = None, running_headers: set[str] | None = None) -> tuple[str, str, int]:
    """Rewrites the chunk files in place. Returns (source label, chosen translation, number of headings changed)."""
    toc = toc_translated or []
    skip = {_key(h) for h in (running_headers or set())} | {_title_key(str(it[3] if len(it) > 3 else it[1])) for it in toc}
    label = recurring_label(src_texts, skip)
    if not label:
        return "", "", 0
    titles = [k for it in toc if (k := _title_key(str(it[1])))]
    soups, own, clean = {}, {}, 0
    variants: Counter = Counter()
    holders = 0
    for idx, path in sorted(html_files.items()):
        want = sum(1 for ln in (src_texts.get(idx) or "").splitlines() if _key(ln) == _key(label))
        if not want or not path or path.lower().endswith("_toc_skipped.html"):
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            soups[idx] = BeautifulSoup(fh.read(), "html.parser")
        holders += 1
        own[idx] = [h for h in soups[idx].find_all(_H) if h.get_text(strip=True) and not _is_toc_title(h.get_text(" ", strip=True), titles)]
        if len(own[idx]) == want:
            clean += 1
            variants.update(h.get_text(" ", strip=True) for h in own[idx])
    if clean < 4 or clean < 0.5 * holders or len({_key(v) for v in variants}) < 2:
        return label, "", 0
    canon = next((v.split("|")[0].strip() for k, v in (glossary or {}).items() if _key(k) == _key(label) and v), "") \
        or variants.most_common(1)[0][0]
    known = {_key(v) for v in variants}
    changed = 0
    for idx, heads in own.items():
        dirty = False
        for h in heads:
            t = h.get_text(" ", strip=True)
            if _key(t) in known and t != canon:
                h.string = canon
                changed, dirty = changed + 1, True
        if dirty:
            with open(html_files[idx], "w", encoding="utf-8") as fh:
                fh.write(str(soups[idx]))
    return label, canon, changed
