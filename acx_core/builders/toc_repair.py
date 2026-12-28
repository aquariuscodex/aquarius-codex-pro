"""TOC heading repair, cluster relocation, gap filling and post-assembly TOC audit."""
from __future__ import annotations

from collections import Counter
import difflib
import html as html_lib
import logging
import os
import re
from bs4 import BeautifulSoup
from pypdf import PdfReader

from acx_core import runtime
from acx_core.builders import toc_extract
from acx_core.builders.toc_builder import (
    _INLINE_CHAP_RE,
    _SRC_HEADS_CACHE,
    _add_heading_class,
    _capitalize_toc_title,
    _is_toc_entry_line,
    _orig_line_number,
    _own_chapter_num,
    _toc_entry_chapter_num,
    _upper_ratio,
    apply_toc_numbering,
)
from acx_core.builders.toc_extract import (
    _is_bare_roman_or_num,
    detect_original_chapter_numbers,
    extract_and_translate_toc,
    extract_text_toc_via_llm,
    translate_toc_titles,
)
from acx_core.builders.toc_sync import _foreign_chapter_number, _toc_expected_chapter_num
from acx_core.extractors.docling_reader import _cached_pdf_reader, detect_running_headers
from acx_core.shared.html_utils import (
    _clean_toc_title,
    _heading_match_score,
    _normalize_text,
    _strip_existing_toc_number,
    _strip_leading_chapter_num,
    _strip_running_header_digits,
)
from acx_core.shared.lang_detect import get_length_thresholds
from acx_core.state import save_progress

logger = logging.getLogger(__name__)

def source_chapter_heads(pdf_path: str, skip_pages: set[int] | None = None) -> list[dict]:
    """v1.7.9c: początki rozdziałów w oryginale: {n, page (1-based), title, off (znak na stronie)}.
    Dwa zapisy: numer w osobnej linii nad tytułem („40” / „MANIFESTAÇÕES” / „SIMULTÂNEAS (II)”)
    oraz numer w jednej linii z tytułem WIELKIMI literami („11-COMECEMOS DE NÓS MESMOS”).
    Odrzuca numery stron, żywe paginy („47 – DESOBSESSÃO”) i przypadkowe liczby (najdłuższy rosnący ciąg)."""
    key = os.path.abspath(pdf_path or "")
    if key not in _SRC_HEADS_CACHE:
        cands: list[dict] = []
        try:
            reader = PdfReader(pdf_path)
            pages_txt = [(pg.extract_text() or "") for pg in reader.pages]
        except Exception:
            pages_txt = []
        inline_title_count: dict[str, int] = {}
        for pi, txt in enumerate(pages_txt):
            raw_lines = txt.splitlines()
            offs = []
            pos = 0
            for ln in raw_lines:
                offs.append(pos)
                pos += len(ln) + 1
            nonempty = [k for k, ln in enumerate(raw_lines) if ln.strip()]
            # a) numer sam w linii (wśród pierwszych 5 niepustych linii)
            for rank, k in enumerate(nonempty[:5]):
                n = _orig_line_number(raw_lines[k])
                if n is None:
                    continue
                title_parts = []
                for k2 in range(k + 1, min(len(raw_lines), k + 6)):
                    t2 = raw_lines[k2].strip()
                    if not t2:
                        if title_parts:
                            break
                        continue
                    if len(t2) > 60 or (title_parts and t2.endswith(".") and len(t2) > 40):
                        break
                    title_parts.append(t2)
                    if len(title_parts) >= 3:
                        break
                cands.append({"n": n, "page": pi + 1, "title": " ".join(title_parts), "off": offs[k], "kind": "a",
                              "titled": bool(title_parts)})
                break
            # b) „N-TYTUŁ” w jednej linii, wielkimi literami
            for k in nonempty:
                ln = raw_lines[k].strip()
                m = _INLINE_CHAP_RE.match(ln)
                if not m or _upper_ratio(m.group(2)) < 0.6:
                    continue
                tnorm = _normalize_text(m.group(2))
                inline_title_count[tnorm] = inline_title_count.get(tnorm, 0) + 1
                cands.append({"n": int(m.group(1)), "page": pi + 1, "title": m.group(2).strip(), "off": offs[k], "kind": "b", "tn": tnorm})
        # żywe paginy (ten sam „tytuł” na ≥3 stronach) to nie rozdziały
        cands = [c for c in cands if not (c["kind"] == "b" and inline_title_count.get(c.get("tn", ""), 0) >= 3)]
        # numery stron: stała różnica numer↔strona
        # (numer z krótkim tytułem pod spodem to rozdział — także gdy rozdziały mają po 1 stronie)
        a_c = [c for c in cands if c["kind"] == "a" and not c.get("titled")]
        if len(a_c) > 8:
            diffs: dict[int, int] = {}
            for c in a_c:
                diffs[c["page"] - c["n"]] = diffs.get(c["page"] - c["n"], 0) + 1
            if max(diffs.values()) >= 0.6 * len(a_c):
                cands = [c for c in cands if not (c["kind"] == "a" and not c.get("titled"))]
        cands.sort(key=lambda c: (c["page"], c["off"]))
        best: list[dict] = []
        seqs: list[list[dict]] = []
        for c in cands:
            base = max((sq for sq in seqs if sq[-1]["n"] < c["n"]), key=len, default=[])
            sq = base + [c]
            seqs.append(sq)
            if len(sq) > len(best):
                best = sq
        _SRC_HEADS_CACHE[key] = best if len(best) >= 3 else []
    skip = set(skip_pages or ())
    return [c for c in _SRC_HEADS_CACHE[key] if c["page"] not in skip]


def scan_source_chapter_starts(pdf_path: str, skip_pages: set[int] | None = None) -> dict[int, int]:
    """{numer rozdziału: strona PDF (1-based)} — na podstawie source_chapter_heads."""
    out: dict[int, int] = {}
    for c in source_chapter_heads(pdf_path, skip_pages):
        out.setdefault(c["n"], c["page"])
    return out


def _html_blocks(soup) -> list:
    tags = ("h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre", "table")
    out = []
    for el in soup.find_all(tags):
        if el.find_parent(tags):
            continue
        out.append(el)
    return out


def _heading_chapter_num(txt: str) -> int | None:
    t = re.sub(r"^\s*\d+(?:\.\d+)+\.\s+", "", (txt or "").strip())  # „1.50. 48 …” → „48 …”
    own = _own_chapter_num(t)
    if own:
        return own[0]
    m = re.match(r"^\s*(\d{1,3})\.?\s*$", t)
    if m:
        return int(m.group(1))
    return _toc_entry_chapter_num(t)


def repair_missing_chapter_headings(
    input_pdf: str,
    html_files: dict,
    chunk_page_ranges: dict,
    target_lang: str,
    target_lang_name: str,
    expert_chain: list[dict],
    skip_pages: set[int] | None = None,
) -> int:
    """v1.7.9c ETAP 4.5: nagłówki rozdziałów zgubione w tłumaczeniu (tekst jest, tytułu brak).
    Porównuje numery rozdziałów na stronach oryginału z nagłówkami paczki; brakujący tytuł tłumaczy (krótko)
    i wstawia przed akapitem, w którym zaczyna się rozdział (pozycja liczona proporcjonalnie między sąsiednimi
    nagłówkami). Samotny numer/krótki akapit z numerem zamienia w nagłówek."""
    heads = source_chapter_heads(input_pdf, skip_pages)
    if len(heads) < 5:
        return 0
    try:
        reader = PdfReader(input_pdf)
    except Exception:
        return 0
    plan = []  # (idx, head, soup, blocks, src_len, src_base)
    to_translate: list[str] = []
    for idx in sorted(html_files):
        rng = chunk_page_ranges.get(idx)
        h_path = html_files[idx]
        if not rng or not h_path or not os.path.exists(h_path):
            continue
        ps, pe = rng
        ch_heads = [c for c in heads if ps <= c["page"] <= pe]
        if not ch_heads:
            continue
        try:
            raw = open(h_path, "r", encoding="utf-8").read()
        except Exception:
            continue
        soup = BeautifulSoup(raw, "html.parser")
        blocks = _html_blocks(soup)
        present = set()
        for b in blocks:
            if b.name in ("h1", "h2", "h3", "h4"):
                n = _heading_chapter_num(b.get_text(" ", strip=True))
                if n is not None:
                    present.add(n)
        missing = [c for c in ch_heads if c["n"] not in present]
        if not missing:
            continue
        base = {}
        acc = 0
        for pg in range(ps, pe + 1):
            base[pg] = acc
            try:
                acc += len(reader.pages[pg - 1].extract_text() or "") + 1
            except Exception:
                logger.debug("Extracting page text for heading offsets failed", exc_info=True)
        plan.append((idx, h_path, soup, blocks, ch_heads, missing, base, max(1, acc), present))
        for c in missing:
            if c["title"]:
                to_translate.append(c["title"])
    if not plan:
        return 0
    n_src = sum(1 for c in heads if any(rng and rng[0] <= c["page"] <= rng[1] for rng in chunk_page_ranges.values()))
    n_miss = sum(len(pl[5]) for pl in plan)
    print(f"🔎 Kontrola numerów rozdziałów w paczkach: w oryginale {n_src}, bez numeru rozdziału w paczce {n_miss}.", flush=True)
    if n_src and n_miss / n_src > 0.5:
        print("   ℹ️ Ponad połowa bez numeru — paczki zapisują rozdziały bez numeracji z oryginału (spis treści i tak "
              "zsynchronizuje nagłówki przy składaniu); pomijam automatyczną naprawę.", flush=True)
        return 0
    tr_map: dict[str, str] = {}
    if to_translate:
        try:
            uniq = list(dict.fromkeys(to_translate))
            tr = translate_toc_titles(uniq, target_lang, target_lang_name, expert_chain)
            tr_map = {a: b for a, b in zip(uniq, tr) if b}
        except Exception as e:
            print(f"   ✗ Tłumaczenie brakujących tytułów nie powiodło się: {e}", flush=True)
    fixed = 0
    for idx, h_path, soup, blocks, ch_heads, missing, base, src_len, present in plan:
        # pozycje w HTML (narastające znaki)
        starts = []
        acc = 0
        for b in blocks:
            starts.append(acc)
            acc += len(b.get_text(" ", strip=True)) + 1
        html_len = max(1, acc)
        # kotwice: obecne nagłówki rozdziałów (src_off ↔ html_off)
        anchors = [(0, 0)]
        for c in ch_heads:
            if c["n"] in present:
                for bi, b in enumerate(blocks):
                    if b.name in ("h1", "h2", "h3", "h4") and _heading_chapter_num(b.get_text(" ", strip=True)) == c["n"]:
                        anchors.append((base.get(c["page"], 0) + c["off"], starts[bi]))
                        break
        anchors.append((src_len, html_len))
        anchors.sort()
        changed = False
        for c in missing:
            s_off = base.get(c["page"], 0) + c["off"]
            lo = max((a for a in anchors if a[0] <= s_off), default=(0, 0))
            hi = min((a for a in anchors if a[0] > s_off), default=(src_len, html_len))
            frac = (s_off - lo[0]) / max(1, hi[0] - lo[0])
            target = lo[1] + frac * (hi[1] - lo[1])
            span_ok = lambda bi: lo[1] <= starts[bi] <= hi[1] + 1
            done = ""
            # 1) samotny numer („<p>3</p>”, „<h2>49</h2>”) → doklej do nagłówka pod nim albo zamień w nagłówek
            for bi, b in enumerate(blocks):
                t = b.get_text(" ", strip=True)
                if b.name not in ("p", "h1", "h2", "h3", "h4") or not re.fullmatch(r"\d{1,3}\.?", t) or int(t.rstrip(".")) != c["n"]:
                    continue
                frags = _title_fragments_after(b)
                if frags:
                    nt = " ".join(re.sub(r"^\s*\d+(?:\.\d+)+\.\s+", "", x.get_text(" ", strip=True)) for x in frags)
                    new_h = soup.new_tag("h2")
                    new_h.string = f"{c['n']} {nt}"
                    b.replace_with(new_h)
                    blocks[bi] = new_h
                    for x in frags:
                        if x in blocks:
                            k = blocks.index(x)
                            del blocks[k]
                            del starts[k]
                        x.decompose()
                    done = f"numer sklejony z tytułem „{new_h.string[:60]}”"
                else:
                    ttl = tr_map.get(c["title"], "")
                    if not ttl:
                        break
                    new_h = soup.new_tag("h2")
                    new_h.string = f"{c['n']} {_capitalize_toc_title(ttl)}"
                    b.replace_with(new_h)
                    blocks[bi] = new_h
                    done = f"samotny numer zamieniony w nagłówek „{new_h.string[:60]}”"
                break
            # 2) nagłówek bez numeru w miejscu początku rozdziału → dopisz numer
            if not done:
                span_len = max(1, hi[1] - lo[1])
                best_bi, best_d = None, None
                for bi, b in enumerate(blocks):
                    if b.name not in ("h1", "h2", "h3", "h4") or not span_ok(bi):
                        continue
                    if _heading_chapter_num(b.get_text(" ", strip=True)) is not None:
                        continue
                    d = abs(starts[bi] - target)
                    if d <= max(400, 0.25 * span_len) and (best_d is None or d < best_d):
                        best_bi, best_d = bi, d
                if best_bi is not None:
                    hb = blocks[best_bi]
                    nt = re.sub(r"^\s*\d+(?:\.\d+)+\.\s+", "", hb.get_text(" ", strip=True))
                    nt = re.sub(r"\s+\d{1,3}\s*[-–—]\s*\S{0,6}$", "", nt)  # „INICJACJA CHRZEŚCIJAŃSKA 8-IN”
                    hb.string = f"{c['n']} {nt}"
                    done = f"dopisano numer do nagłówka „{hb.string[:60]}”"
            if done:
                fixed += 1
                changed = True
                print(f"   🧩 Paczka #{idx}: rozdział {c['n']} — {done}.", flush=True)
                continue
            ttl = tr_map.get(c["title"], "")
            if not ttl:
                print(f"   ⚠️ Paczka #{idx}: brak nagłówka rozdziału {c['n']} („{c['title'][:50]}”) — nie udało się przetłumaczyć tytułu.", flush=True)
                continue
            best_bi, best_d = None, None
            for bi, b in enumerate(blocks):
                if b.name in ("h1", "h2", "h3", "h4") or starts[bi] <= lo[1] or starts[bi] >= hi[1] + 1:
                    continue
                d = abs(starts[bi] - target)
                if best_d is None or d < best_d:
                    best_bi, best_d = bi, d
            if best_bi is None:
                print(f"   ⚠️ Paczka #{idx}: brak nagłówka rozdziału {c['n']} — nie znaleziono miejsca.", flush=True)
                continue
            new_h = soup.new_tag("h2")
            new_h.string = f"{c['n']} {_capitalize_toc_title(ttl)}"
            blocks[best_bi].insert_before(new_h)
            first_words = _clip_txt(blocks[best_bi].get_text(" ", strip=True), 50)
            fixed += 1
            changed = True
            print(f"   🧩 Paczka #{idx}: przywrócono zgubiony nagłówek „{new_h.string}” (przed: „{first_words}”).", flush=True)
        if changed:
            try:
                with open(h_path, "w", encoding="utf-8") as fh:
                    fh.write(str(soup))
            except Exception as e:
                print(f"   ✗ Zapis paczki #{idx}: {e}", flush=True)
    return fixed


def _draft_is_runaway(html_path: str, src_text: str, eng: dict, err_log: list, target_lang: str = "") -> bool:
    """v1.7.9c/1.7.10: szkic modelu zapętlony (z uwzględnieniem ekspansji CJK→łacina) lub z wyciekiem surowego JSON."""
    try:
        with open(html_path, "r", encoding="utf-8") as fh:
            out_txt = BeautifulSoup(fh.read(), "html.parser").get_text(" ", strip=True)
    except Exception:
        return False
    src_len = len(re.sub(r"\s+", " ", src_text or "").strip())
    out_len = len(out_txt)
    if '"output":' in out_txt and not re.search(r'"output"\s*:\s*"(?:[^"\\]|\\.)*"', out_txt, flags=re.DOTALL):
        print(
            f'  ✗ Szkic odrzucony ({eng.get("name", "?")}): wyciek surowego uciętego JSON ("output":) — próbuję kolejny silnik.',
            flush=True,
        )
        err_log.append('raw JSON leak ("output":)')
        try:
            os.remove(html_path)
        except OSError:
            pass
        return True
    thr = get_length_thresholds(src_text or "", target_lang, src_len)
    if src_len < 200 or out_len < 4000 or out_len <= src_len * thr["sse_mult"]:
        return False
    print(
        f"  ✗ Szkic odrzucony ({eng.get('name', '?')}): {out_len} zn. przy {src_len} zn. źródła "
        f"(×{out_len / max(1, src_len):.1f}) — model się zapętlił. Próbuję kolejny silnik.",
        flush=True,
    )
    err_log.append(f"zapętlony szkic (×{out_len / max(1, src_len):.1f})")
    try:
        os.remove(html_path)
    except OSError:
        pass
    return True


def _clip_txt(t: str, n: int) -> str:
    t = (t or "").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def _is_title_fragment(el) -> bool:
    if el is None or getattr(el, "name", None) not in ("h1", "h2", "h3", "h4", "p"):
        return False
    t = el.get_text(" ", strip=True)
    if not t or re.match(r"^\d", t) or el.find(["img", "svg"]):
        return False
    if el.name == "p":
        return len(t) <= 80 and not t.endswith((".", ",", ";", ":")) and _upper_ratio(t) >= 0.6
    return len(t) <= 90


def _title_fragments_after(el, max_n: int = 3) -> list:
    out = []
    nxt = el.find_next_sibling()
    while nxt is not None and len(out) < max_n and _is_title_fragment(nxt):
        if out and nxt.name in ("h1", "h2", "h3", "h4") and out[-1].name == "p":
            break
        out.append(nxt)
        nxt = nxt.find_next_sibling()
    return out


def merge_split_numbered_headings(html: str) -> tuple[str, int]:
    """v1.7.9c: „<h2>39</h2><h2>MANIFESTACJE</h2><h2>JEDNOCZESNE (I)</h2>” → „<h2>39 MANIFESTACJE JEDNOCZESNE (I)</h2>”."""
    if not re.search(r"<h[1-4][^>]*>\s*\d{1,3}\.?\s*</h[1-4]>", html or ""):
        return html, 0
    soup = BeautifulSoup(html, "html.parser")
    merged = 0
    for h in list(soup.find_all(["h1", "h2", "h3", "h4"])):
        if h.parent is None:
            continue
        t = h.get_text(" ", strip=True)
        if not re.fullmatch(r"\d{1,3}\.?", t):
            continue
        parts = _title_fragments_after(h)
        if not parts:
            continue
        title = " ".join(x.get_text(" ", strip=True) for x in parts)
        new_h = soup.new_tag(h.name if h.name != "h1" else "h2")
        new_h.string = f"{t.rstrip('.')} {title}"
        h.replace_with(new_h)
        for x in parts:
            x.decompose()
        merged += 1
    return (str(soup), merged) if merged else (html, 0)


def fill_toc_gaps_from_numbered_headings(
    chunk_sections: list[str],
    section_meta: list[tuple],
    toc_translated: list[list],
) -> tuple[list[list], int]:
    """v1.7.9c: spis z numerami rozdziałów („1-…”, „12-…”), a w tekście są nagłówki 11, 14, 17… których spis nie ma
    (np. niekompletne zakładki oryginalnego PDF) → dopisz je do spisu we właściwym miejscu."""
    if not toc_translated:
        return toc_translated, 0

    def _num_of(it):
        for cand in (it[1], it[3] if len(it) > 3 else "", it[4] if len(it) > 4 else ""):
            own = _own_chapter_num(_clean_toc_title(cand or ""))
            if own:
                return own[0]
        return None

    nums = [_num_of(it) for it in toc_translated]
    known = {n for n in nums if n is not None}
    if len(known) < 3:
        return toc_translated, 0
    lvls = [int(it[0]) for it, n in zip(toc_translated, nums) if n is not None]
    lvl_mode = max(set(lvls), key=lvls.count) if lvls else 2
    max_n = max(known)
    new_items: list[tuple[int, list]] = []
    for si, sec in enumerate(chunk_sections):
        if not re.search(r"<h[1-4]", sec):
            continue
        soup = BeautifulSoup(sec, "html.parser")
        p_start = section_meta[si][1] if si < len(section_meta) else 0
        for h in soup.find_all(["h1", "h2", "h3", "h4"]):
            txt = h.get_text(" ", strip=True)
            own = _own_chapter_num(txt)
            if not own or len(txt) > 120:
                continue
            n, rest = own
            if n in known or n > max_n + 10:
                continue
            known.add(n)
            title = f"{n}. {_capitalize_toc_title(rest)}" if runtime.NUMBER_TOC else txt
            new_items.append((n, [lvl_mode, title, p_start, txt, txt]))
    if not new_items:
        return toc_translated, 0
    toc = [list(it) for it in toc_translated]
    cur_nums = list(nums)
    for n, item in sorted(new_items, key=lambda x: x[0]):
        ins = None
        for k, kn in enumerate(cur_nums):
            if kn is not None and kn < n:
                ins = k + 1
        if ins is None:
            ins = next((k for k, kn in enumerate(cur_nums) if kn is not None), len(toc))
        toc.insert(ins, item)
        cur_nums.insert(ins, n)
    return toc, len(new_items)


def _count_printed_toc_entries(pdf_path: str) -> int:
    try:
        extract_text_toc_via_llm(pdf_path, [], pages_only=True)
        if not toc_extract._TEXT_TOC_PAGES:
            return 0
        reader = PdfReader(pdf_path)
        total_p = len(reader.pages)
        cnt = 0
        in_range_cnt = 0
        far_oob_cnt = 0
        for pg in sorted(toc_extract._TEXT_TOC_PAGES):
            for ln in (reader.pages[pg - 1].extract_text() or "").splitlines():
                s = ln.strip()
                if re.fullmatch(
                    r"(?:chapter|rozdział|part|część|section|unit|book|volume|tom|глава|часть)\s+\d{1,4}",
                    s,
                    flags=re.IGNORECASE,
                ):
                    continue
                if _is_toc_entry_line(s, max_page=total_p, allow_single_space=True):
                    cnt += 1
                    m_num = re.search(r"(\d{1,4})\s*$", s)
                    if m_num:
                        p_num = int(m_num.group(1))
                        if p_num <= total_p:
                            in_range_cnt += 1
                        elif p_num > total_p + 25:
                            far_oob_cnt += 1
        # Sample/excerpt PDF containing the full printed TOC of a much larger book:
        # count only entries whose target pages fall within this PDF slice.
        if cnt >= 5 and far_oob_cnt >= max(3, int(cnt * 0.5)):
            return in_range_cnt
        return cnt
    except Exception:
        return 0


def _toc_pages_clustered(pages: list[int], total_pages: int) -> bool:
    """v1.7.9v: ≥75% wpisów spisu (min. 8) wskazuje kilka sąsiednich stron długiej książki — strony spisu są błędne."""
    pg = sorted(int(x) for x in pages if isinstance(x, int) or str(x).isdigit())
    if len(pg) < 8 or total_pages < 60:
        return False
    win = max(6, int(total_pages * 0.05))
    best, j = 0, 0
    for i in range(len(pg)):
        while pg[i] - pg[j] > win:
            j += 1
        best = max(best, i - j + 1)
    return best >= 0.75 * len(pg)


def _relocate_toc_pages_by_text(input_pdf: str, toc: list[list], skip_pages: set[int]) -> list[int] | None:
    """v1.7.9v: szuka tytułu każdego rozdziału w tekście oryginału (po kolei, do przodu) i zwraca nowe strony.
    Strony, na których pasuje ≥4 różnych tytułów (drukowany spis), są pomijane. None = za mało trafień."""
    try:
        reader = PdfReader(input_pdf)
        total = len(reader.pages)
    except Exception:
        return None
    page_txt: list[str] = []
    for pi in range(total):
        try:
            page_txt.append(_normalize_text(reader.pages[pi].extract_text() or ""))
        except Exception:
            page_txt.append("")
    keys: list[tuple[str, list[str]] | None] = []
    for it in toc:
        orig = (it[3] if len(it) > 3 and it[3] else it[1]) or ""
        nt = _normalize_text(_strip_existing_toc_number(str(orig)))
        if len(nt) < 5 or _is_bare_roman_or_num(nt):
            keys.append(None)
            continue
        keys.append((nt, [w for w in nt.split() if len(w) >= 4]))

    def _hit(k, txt: str) -> bool:
        nt, words = k
        if nt in txt:
            return True
        return len(words) >= 2 and sum(1 for w in words if w in txt) / len(words) >= 0.8

    bad_pages = set(skip_pages or ())
    for pi in range(total):
        if pi + 1 in bad_pages or not page_txt[pi]:
            continue
        if sum(1 for k in keys if k is not None and _hit(k, page_txt[pi])) >= 4:
            bad_pages.add(pi + 1)
    found: dict[int, int] = {}
    cur = 1
    for i, k in enumerate(keys):
        if k is None:
            continue
        for pno in range(cur, total + 1):
            if pno in bad_pages:
                continue
            if _hit(k, page_txt[pno - 1]):
                found[i] = pno
                cur = pno
                break
    if len(found) < 0.5 * len(toc):
        return None
    new_pages: list[int] = []
    last = None
    for i in range(len(toc)):
        if i in found:
            last = found[i]
        elif last is None:
            last = min(found.values())
        new_pages.append(last)
    return new_pages


def fix_toc_page_clusters(input_pdf: str, toc: list[list], skip_pages: set[int]) -> int:
    """v1.7.9zb: wiele wpisów spisu na JEDNEJ stronie (Vivekananda: 76 wpisów → str. 1007, 208 → str. 1015 —
    zepsute zakładki oryginału). Dla każdej takiej grupy szuka tytułów w tekście oryginału między stronami
    sąsiednich, poprawnych wpisów (po kolei, do przodu). Krótkie tytuły („IV”, „XL”) — tylko cała linia."""
    from collections import Counter
    pages: list[int | None] = []
    for it in toc:
        try:
            pages.append(int(it[2]))
        except Exception:
            pages.append(None)
    cnt = Counter(p for p in pages if p)
    bad = {p for p, c in cnt.items() if c >= 6}
    if not bad:
        return 0
    try:
        reader = PdfReader(input_pdf)
        total = len(reader.pages)
    except Exception:
        return 0
    cache: dict[int, tuple[str, set[str]]] = {}

    def _short_key(t: str) -> str:
        return re.sub(r"[\s.\-–—:;,()\[\]]+", "", (t or "").lower())

    def _page(pno: int) -> tuple[str, set[str]]:
        if pno not in cache:
            try:
                raw = reader.pages[pno - 1].extract_text() or ""
            except Exception:
                raw = ""
            cache[pno] = (_normalize_text(raw), {_short_key(ln) for ln in raw.splitlines() if ln.strip()})
        return cache[pno]

    in_cl = [p in bad for p in pages]
    fixed = 0
    i = 0
    while i < len(toc):
        if not in_cl[i]:
            i += 1
            continue
        j = i
        while j < len(toc) and in_cl[j]:
            j += 1
        lo = next((pages[x] for x in range(i - 1, -1, -1) if pages[x] and not in_cl[x]), 1)
        hi = next((pages[x] for x in range(j, len(toc)) if pages[x] and not in_cl[x]), total)
        if hi < lo:
            hi = total
        print(f"   🔎 {j - i} wpisów spisu wskazuje tę samą stronę {pages[i]} — szukam ich w tekście oryginału (str. {lo}–{hi})…", flush=True)
        # v1.7.9ze: strony ze spisem treści tomu/części (Vivekananda: str. 505 — lista rozdziałów Bhakti-jogi)
        # pasują do wielu tytułów naraz — pomijamy je, inaczej wszystkie rozdziały trafiają na stronę spisu.
        _keys = []
        for x in range(i, j):
            _t = _strip_existing_toc_number(str((toc[x][3] if len(toc[x]) > 3 and toc[x][3] else toc[x][1]) or ""))
            _sk = _short_key(_t)
            if len(_sk) > 6:
                _nt = _normalize_text(_t)
                _keys.append((_nt, [w for w in _nt.split() if len(w) >= 4]))
        toc_like: set[int] = set()
        if len(_keys) >= 4:
            for pno in range(lo, hi + 1):
                ptxt, _pl = _page(pno)
                hits = 0
                for _nt, _ws in _keys:
                    if _nt in ptxt or (len(_ws) >= 2 and sum(1 for w in _ws if w in ptxt) / len(_ws) >= 0.8):
                        hits += 1
                        if hits >= 4:
                            toc_like.add(pno)
                            break
        if toc_like:
            print(f"   ✂️ Pomijam {len(toc_like)} stron(y) ze spisem treści części: {sorted(toc_like)[:8]}{' …' if len(toc_like) > 8 else ''}", flush=True)
        cur = lo
        n_found = 0
        before = [toc[x][2] for x in range(i, j)]
        fixed_before = fixed
        for x in range(i, j):
            it = toc[x]
            title = _strip_existing_toc_number(str((it[3] if len(it) > 3 and it[3] else it[1]) or ""))
            sk = _short_key(title)
            if not sk:
                continue
            short = len(sk) <= 6
            nt = _normalize_text(title)
            words = [w for w in nt.split() if len(w) >= 4]
            hit = False
            for pno in range(cur, hi + 1):
                if pno in skip_pages or pno in toc_like:
                    continue
                ptxt, plines = _page(pno)
                ok = (sk in plines) if short else (nt in ptxt or (len(words) >= 2 and sum(1 for w in words if w in ptxt) / len(words) >= 0.8))
                if ok:
                    if it[2] != pno:
                        it[2] = pno
                        fixed += 1
                    cur = pno
                    n_found += 1
                    hit = True
                    break
            if not hit and it[2] != cur:
                it[2] = cur  # nie znaleziono — zostaje przy poprzednim znalezionym rozdziale (zamiast na złej stronie)
                fixed += 1
        if n_found < 0.3 * (j - i):
            for x, old in zip(range(i, j), before):
                toc[x][2] = old
            fixed = fixed_before
            print(f"   ✗ Znaleziono tylko {n_found} z {j - i} — zostawiam strony bez zmian.", flush=True)
        else:
            print(f"   ✅ Znaleziono {n_found} z {j - i} (pozostałe ustawiono przy poprzednim znalezionym rozdziale).", flush=True)
        i = j
    return fixed


def relocate_stacked_toc_headings(chunk_sections: list[str], toc_translated: list[list]) -> tuple[list[str], int, int]:
    """v1.7.9v/zb (Etap 4.5): nagłówki rozdziałów wstawione „na ślepo” jeden pod drugim bez treści (błędne strony
    spisu/zakładek oryginału) — szuka prawdziwego miejsca tytułu w tekście, W PRZÓD I WSTECZ, między sąsiednimi
    poprawnie umieszczonymi zakładkami, i przenosi tam kotwicę. Krótkie tytuły (np. listy „IV”, „XL”) — tylko
    dokładne dopasowanie. Zwraca (sekcje, przeniesione, w stosach)."""
    if not chunk_sections or not toc_translated:
        return chunk_sections, 0, 0
    anc_re = re.compile(r"^toc-anchor-(\d+)$")

    def _anc_idx(el) -> int | None:
        m = anc_re.match(str(el.get("id") or ""))
        return int(m.group(1)) if m else None

    def _short_key(t: str) -> str:
        return re.sub(r"[\s.\-–—:;,()\[\]]+", "", (t or "").lower())

    if not any("toc-recovered-heading" in sec for sec in chunk_sections):
        return chunk_sections, 0, 0
    soups = [BeautifulSoup(sec, "html.parser") for sec in chunk_sections]
    run_members: set[int] = set()
    cands: list = []
    for sp in soups:
        anchored = [h for h in sp.find_all(["h1", "h2", "h3", "h4"]) if _anc_idx(h) is not None]
        if len(anchored) < 4:
            continue
        anc_ids = {id(h) for h in anchored}
        run: list = []

        def _flush(r):
            if len(r) >= 4:
                for h in r:
                    run_members.add(id(h))
                    if "toc-recovered-heading" in (h.get("class") or []):
                        cands.append(h)

        for h in anchored:
            gap = 0
            for el in h.next_elements:
                if getattr(el, "name", None) in ("h1", "h2", "h3", "h4") and id(el) in anc_ids:
                    break
                if isinstance(el, str) and not any(par is h for par in el.parents):
                    gap += len(el.strip())
                    if gap >= 40:
                        break
            run.append(h)
            if gap >= 40:
                _flush(run)
                run = []
        _flush(run)
    if not cands:
        return chunk_sections, 0, 0

    flat: list[list] = []  # [si, el, used]
    for si, sp in enumerate(soups):
        for el in sp.find_all(["h1", "h2", "h3", "h4", "p"]):
            flat.append([si, el, False])
    pos_of = {id(r[1]): k for k, r in enumerate(flat)}
    # zakładki „pewne”: poza stosami (granice okna szukania)
    placed: dict[int, int] = {}
    for k, (si, el, _u) in enumerate(flat):
        ai = _anc_idx(el)
        if ai is not None and id(el) not in run_members:
            placed[ai] = k
    changed: set[int] = set()
    moved = 0
    for h in sorted(cands, key=lambda x: _anc_idx(x)):
        k = _anc_idx(h)
        tr_title = h.get_text(" ", strip=True)
        item = toc_translated[k] if 0 <= k < len(toc_translated) else None
        orig = str(item[3]) if item and len(item) > 3 and item[3] else tr_title
        tr_core = _strip_existing_toc_number(tr_title)
        or_core = _strip_existing_toc_number(orig)
        n_tr, n_or = _normalize_text(tr_core), _normalize_text(or_core)
        short = len(_short_key(tr_core)) <= 6
        if not short and len(n_tr) < 3:
            continue
        lo = max((p for i2, p in placed.items() if i2 < k), default=-1)
        hi = min((p for i2, p in placed.items() if i2 > k), default=len(flat))
        if hi <= lo:
            continue
        best = None
        for j in range(lo + 1, hi):
            si, el, used = flat[j]
            if used or id(el) in run_members or _anc_idx(el) is not None or el.get("id"):
                continue
            if el.find_parent(["nav", "table"]) is not None or el.find(["img", "svg", "math"]):
                continue
            raw = el.get_text(" ", strip=True)
            if not raw or len(raw) > 120:
                continue
            if short:
                rk = _short_key(raw)
                if rk and (rk == _short_key(tr_core) or rk == _short_key(or_core)):
                    best = j
                    break
                continue
            if len(raw) < 3 or _foreign_chapter_number(raw, tr_title):
                continue
            sc = _heading_match_score(_normalize_text(_strip_existing_toc_number(raw)), n_tr, n_or)
            need = 0.6 if el.name != "p" else (0.84 if raw.endswith(".") else 0.66)
            if sc >= need:
                best = j
                break
        if best is None:
            continue
        si, el, _u = flat[best]
        sp = soups[si]
        new_h = sp.new_tag("h2", id=h.get("id"))
        new_h.string = tr_title
        _add_heading_class(new_h)
        el.replace_with(new_h)
        flat[best] = [si, new_h, True]
        hp = pos_of.get(id(h))
        if hp is not None:
            changed.add(flat[hp][0])
            flat[hp][2] = True
        h.decompose()
        changed.add(si)
        placed[k] = best
        moved += 1
    out = list(chunk_sections)
    for si in changed:
        out[si] = str(soups[si])
    return out, moved, len(cands)



def audit_and_repair_toc(
    input_pdf: str,
    toc_translated: list[list],
    progress: dict,
    progress_file: str,
    target_lang: str,
    target_lang_name: str,
    expert_chain: list[dict],
    glossary_dict: dict | None,
    skipped_toc_pages: set[int] | None,
    allow_llm: bool = True,
) -> tuple[list[list], set[int]]:
    """Kontrola kompletności i stron spisu treści względem oryginału. Zwraca (spis, strony spisu do pominięcia)."""
    toc = [list(it) for it in (toc_translated or [])]
    skip = set(skipped_toc_pages or ())
    if not input_pdf or input_pdf.lower().endswith(".epub"):
        return toc, skip
    n_printed = _count_printed_toc_entries(input_pdf)
    toc_pages = set(toc_extract._TEXT_TOC_PAGES)
    chap_starts = scan_source_chapter_starts(input_pdf, skip | toc_pages)
    n_body = len(chap_starts)
    expected = max(n_printed, n_body)
    print(
        f"📑 Kontrola spisu treści: w spisie tłumaczenia {len(toc)} poz. | drukowany spis oryginału: {n_printed} poz."
        + (f" (str. {min(toc_pages)}–{max(toc_pages)})" if toc_pages else "")
        + f" | rozdziały w tekście oryginału: {n_body}",
        flush=True,
    )
    if toc_pages - skip:
        skip |= toc_pages
        print(f"   ✂️ Strony drukowanego spisu treści do usunięcia z książki: {sorted(toc_pages)}", flush=True)

    # v1.8.1: rozdział, którego tytuł jest też żywą paginą (drukowany u góry jego stron), wypadał ze spisu
    # w starszych wersjach — spis zapisany w progress.json trzeba wtedy odczytać ponownie.
    rh_missing: list[str] = []
    if toc_pages and allow_llm:
        try:
            _rd = PdfReader(input_pdf)
            _total_p = len(_rd.pages)
            _toc_entry_lines_norm: list[str] = []
            for _p in sorted(toc_pages):
                if not (1 <= _p <= _total_p):
                    continue
                for _ln in (_rd.pages[_p - 1].extract_text() or "").splitlines():
                    _s = _ln.strip()
                    if not _is_toc_entry_line(_s, max_page=_total_p, allow_single_space=True):
                        continue
                    _m_pg = re.search(r"(\d{1,4})\s*$", _s)
                    if _m_pg and int(_m_pg.group(1)) > _total_p + 25:
                        continue
                    _toc_entry_lines_norm.append(_normalize_text(_strip_running_header_digits(_s)))
            _have = [_normalize_text(_strip_running_header_digits(str(it[3] if len(it) > 3 and it[3] else it[1]))) for it in toc]
            rh_missing = [
                h for h in detect_running_headers(input_pdf)
                if len(h) >= 8
                and any(h == tl or (len(tl) <= len(h) + 12 and h in tl) for tl in _toc_entry_lines_norm)
                and not any(x and (h in x or x in h) for x in _have)
            ]
        except Exception:
            rh_missing = []
    # 1) spis niekompletny → odczyt wszystkich stron spisu + tłumaczenie tytułów
    if (expected >= 3 and len(toc) < int(expected * 0.85)) or rh_missing:
        if rh_missing:
            print(f"   ⚠️ W spisie treści brakuje rozdziałów, których tytuł jest też żywą paginą (np. „{rh_missing[0]}”) — odczytuję ponownie strony spisu...", flush=True)
        else:
            print(f"   ⚠️ Spis treści NIEKOMPLETNY ({len(toc)} z ~{expected}) — odczytuję ponownie wszystkie strony spisu...", flush=True)
        try:
            raw = extract_text_toc_via_llm(input_pdf, expert_chain) if allow_llm else []
        except Exception as e:
            raw = []
            print(f"   ✗ Ponowny odczyt spisu nie powiódł się: {e}", flush=True)
        if raw and len(raw) > len(toc):
            tmp_prog = dict(progress)
            tmp_prog.pop("toc_translated", None)
            new_toc = extract_and_translate_toc(
                input_pdf, tmp_prog, progress_file, target_lang, target_lang_name, expert_chain,
                glossary_dict, preextracted_toc=raw, allow_llm=allow_llm,
            )
            if new_toc and len(new_toc) > len(toc):
                print(f"   ✅ Spis treści uzupełniony: {len(toc)} → {len(new_toc)} pozycji.", flush=True)
                toc = [list(it) for it in new_toc]
                if runtime.NUMBER_TOC:
                    try:
                        # v1.8.1: numery rozdziałów z oryginału (nie kolejno od noty wydawcy)
                        _on = detect_original_chapter_numbers(input_pdf, toc)
                        toc = apply_toc_numbering(toc, orig_numbers=_on)
                        if _on:
                            runtime._TOC_NUMBERS_FROM_ORIGINAL = True
                    except Exception:
                        logger.debug("Original chapter numbering detection failed", exc_info=True)
        if len(toc) < int(expected * 0.85):
            print(f"   ⚠️ Nadal {len(toc)} z ~{expected} — sprawdź książkę w Analizatorze.", flush=True)

    # 2) korekta stron wg prawdziwych początków rozdziałów w tekście oryginału
    fixed = 0
    # v1.7.9c: spis z zakładek PDF (outline) ma prawdziwe strony — nie poprawiamy go „po numerach rozdziałów”
    _outline_n = 0
    try:
        def _cnt_outline(lst):
            c = 0
            for it in lst:
                c += _cnt_outline(it) if isinstance(it, list) else 1
            return c
        _outline_n = _cnt_outline(PdfReader(input_pdf).outline or [])
    except Exception:
        _outline_n = 0
    if _outline_n and _outline_n >= 0.8 * max(1, len(toc)):
        chap_starts = {}
    if chap_starts:
        # v1.7.9c: numer rozdziału tylko z TYTUŁU ORYGINAŁU (nie z numeracji „2.3.” nadanej przez TOC No.)
        # i tylko gdy dokładnie jeden wpis spisu ma ten numer — Calculus/Vivekananda: dziesiątki podrozdziałów
        # „2.x” przestawiono na stronę rozdziału 2.
        nums_of = []
        for it in toc:
            orig_t = it[3] if len(it) > 3 and it[3] else ""
            if re.match(r"^\s*\d+\.\d+", orig_t):
                nums_of.append(None)
                continue
            nums_of.append(_toc_entry_chapter_num(orig_t) if orig_t else None)
        cnt_num: dict[int, int] = {}
        for n in nums_of:
            if n is not None:
                cnt_num[n] = cnt_num.get(n, 0) + 1
        for it, num in zip(toc, nums_of):
            if num is None or cnt_num.get(num, 0) != 1:
                continue
            real_pg = chap_starts.get(num)
            if real_pg and abs(int(it[2]) - real_pg) >= 2:
                print(f"   📌 Rozdział {num}: w spisie str. {it[2]} → w tekście oryginału str. {real_pg}.", flush=True)
                it[2] = real_pg
                fixed += 1
    # 2b) v1.7.9zb: grupy wpisów na jednej stronie (zepsute zakładki oryginału) → strony z tekstu
    try:
        n_cl = fix_toc_page_clusters(input_pdf, toc, skip | toc_pages)
        if n_cl:
            print(f"   📌 Poprawiono strony {n_cl} wpisów spisu skupionych na jednej stronie.", flush=True)
            fixed += n_cl
    except Exception as e_cl2:
        print(f"   ⚠️ Kontrola grup wpisów na jednej stronie pominięta: {e_cl2}", flush=True)
    # 3) v1.7.9v: zakładki skupione na kilku stronach (np. 69 rozdziałów na str. 5–15) → strony z tekstu oryginału
    try:
        _tot_pg = len(PdfReader(input_pdf).pages)
        _pgs = [int(it[2]) for it in toc if len(it) > 2 and str(it[2]).lstrip("-").isdigit()]
        if _toc_pages_clustered(_pgs, _tot_pg):
            print(f"   ⚠️ Strony spisu treści skupione w jednym miejscu (str. {min(_pgs)}–{max(_pgs)} z {_tot_pg}) "
                  "— szukam rozdziałów w tekście oryginału...", flush=True)
            new_pgs = _relocate_toc_pages_by_text(input_pdf, toc, skip | toc_pages)
            if new_pgs and not _toc_pages_clustered(new_pgs, _tot_pg):
                n_ch = 0
                for it, npg in zip(toc, new_pgs):
                    if int(it[2]) != npg:
                        it[2] = npg
                        n_ch += 1
                fixed += n_ch
                print(f"   ✅ Poprawiono strony {n_ch} wpisów spisu (str. {min(new_pgs)}–{max(new_pgs)}).", flush=True)
            else:
                print("   ✗ Nie udało się ustalić stron z tekstu — sprawdź książkę w Analizatorze.", flush=True)
    except Exception as e_cl:
        print(f"   ⚠️ Kontrola rozkładu stron spisu pominięta: {e_cl}", flush=True)
    if fixed or toc != [list(it) for it in (toc_translated or [])]:
        progress["toc_translated"] = toc
        if toc_pages:
            progress["text_toc_pages"] = sorted(toc_pages)
        save_progress(progress_file, progress)
    return toc, skip


