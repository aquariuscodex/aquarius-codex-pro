"""Director (Reżyser): book stage plan generator, syringe Markdown I/O, stage gates & reports."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Callable, Sequence

logger = logging.getLogger(__name__)

PLAN_SCHEMA_VERSION = 1
VALID_STAGE_STATUSES = (" ", ">", "x", "!")

_KIND_PL = {
    "fiction": "beletrystyka",
    "nonfiction": "literatura faktu / poradnik",
    "scientific": "naukowa / techniczna",
    "manual": "instrukcja / podręcznik praktyczny",
    "unknown": "nieokreślony",
}

_STAGE_HEADER_RE = re.compile(
    r"^##\s*\[([ >x!\-])\]\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*(.+?)\s*$"
)


def _atomic_write_text(path: str, content: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = path + ".tmp"
    normalized = content.replace("\r\n", "\n")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(normalized)
    for attempt in range(6):
        try:
            os.replace(tmp_path, path)
            return
        except PermissionError:
            time.sleep(0.25 * (attempt + 1))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(normalized)
    try:
        os.remove(tmp_path)
    except OSError:
        pass


def _stage_2_id(index_0based: int) -> str:
    letters = ""
    n = index_0based
    while True:
        letters = chr(ord("A") + (n % 26)) + letters
        n = n // 26 - 1
        if n < 0:
            break
    return f"2{letters}"


def _normalize_chunk_ranges(chunk_page_ranges: dict | None) -> dict[int, tuple[int, int]]:
    out: dict[int, tuple[int, int]] = {}
    for k, val in (chunk_page_ranges or {}).items():
        if not str(k).isdigit():
            continue
        if isinstance(val, (list, tuple)) and len(val) >= 2:
            out[int(k)] = (int(val[0]), int(val[1]))
    return dict(sorted(out.items()))


def _extract_chapters_from_toc(toc_meta: Sequence[Any] | None, max_page: int) -> list[dict[str, Any]]:
    raw_entries: list[tuple[int, str, int]] = []
    for item in toc_meta or []:
        lvl, title, pg = 1, "", 0
        if isinstance(item, dict):
            lvl = int(item.get("level") or 1)
            title = str(item.get("title") or "").strip()
            raw_pg = item.get("page")
            pg = int(raw_pg) if isinstance(raw_pg, int) or (isinstance(raw_pg, str) and raw_pg.isdigit()) else 0
        elif isinstance(item, (list, tuple)) and len(item) >= 3:
            try:
                lvl = int(item[0] or 1)
            except (TypeError, ValueError):
                lvl = 1
            title = str(item[1] or "").strip()
            raw_pg = item[2]
            if isinstance(raw_pg, int):
                pg = raw_pg
            elif isinstance(raw_pg, str) and raw_pg.strip().isdigit():
                pg = int(raw_pg.strip())
        if title and pg > 0:
            raw_entries.append((max(1, lvl), title, pg))

    if not raw_entries:
        return []

    min_lvl = min(e[0] for e in raw_entries)
    top_entries = [e for e in raw_entries if e[0] == min_lvl]
    top_entries.sort(key=lambda e: e[2])

    deduped: list[tuple[int, str, int]] = []
    for lvl, title, pg in top_entries:
        if deduped and deduped[-1][2] == pg:
            continue
        deduped.append((lvl, title, pg))

    chapters: list[dict[str, Any]] = []
    for idx, (_lvl, title, pg) in enumerate(deduped):
        next_pg = deduped[idx + 1][2] - 1 if idx + 1 < len(deduped) else max(pg, max_page)
        chapters.append({
            "index": idx + 1,
            "title": title,
            "start_page": pg,
            "end_page": max(pg, next_pg),
        })
    return chapters


def _extract_zakresy_and_pages(book_profile: dict | None, page_audit: Any) -> tuple[list[dict], dict[int, dict], dict[int, dict]]:
    prof = book_profile or {}
    zakresy: list[dict] = []
    pages_scan: dict[int, dict] = {}
    pages_vis: dict[int, dict] = {}

    if isinstance(page_audit, dict):
        zakresy = list(page_audit.get("zakresy") or [])
        for k, v in (page_audit.get("pages") or {}).items():
            if str(k).isdigit() and isinstance(v, dict):
                pages_scan[int(k)] = v
        for k, v in (page_audit.get("vision") or {}).items():
            if str(k).isdigit() and isinstance(v, dict):
                pages_vis[int(k)] = v
    elif isinstance(page_audit, list):
        for item in page_audit:
            if isinstance(item, dict) and str(item.get("page") or "").isdigit():
                pages_scan[int(item["page"])] = item

    if not zakresy and isinstance(prof.get("zakresy"), list):
        zakresy = list(prof["zakresy"])

    return zakresy, pages_scan, pages_vis


def _dominant_zakres(p_start: int, p_end: int, zakresy: Sequence[dict]) -> dict | None:
    best = None
    best_ov = -1
    for z in zakresy:
        zs = int(z.get("start_page") or 0)
        ze = int(z.get("end_page") or 0)
        ov = max(0, min(p_end, ze) - max(p_start, zs) + 1)
        if ov > best_ov:
            best_ov = ov
            best = z
    return best


def _accepted_rec_set(book_profile: dict | None, recs: Any) -> set[str]:
    if isinstance(recs, (list, tuple, set)):
        return {str(x).strip() for x in recs if str(x).strip()}
    if isinstance(recs, dict):
        return {str(k).strip() for k, v in recs.items() if v}
    prof_acc = (book_profile or {}).get("accepted")
    if isinstance(prof_acc, list):
        return {str(x).strip() for x in prof_acc if str(x).strip()}
    return set()


def _build_translator_note(
    p_start: int,
    p_end: int,
    kind: str,
    scientific: bool,
    formulas_pages: int,
    tables_pages: int,
    figures_count: int,
    scanned_pages: int,
    chapter_title: str = "",
) -> str:
    span = f"s. {p_start}" if p_start == p_end else f"s. {p_start}–{p_end}"
    prefix = f"{span} ({chapter_title[:48]})" if chapter_title else span

    if formulas_pages > 0 and tables_pages > 0:
        body = "tabele i wzory — nie łącz komórek tabel, zachowaj strukturę kolumn oraz dokładną notację matematyczną/chemiczną."
    elif scientific or formulas_pages > 0:
        body = "wzory i obliczenia — zachowaj zapis matematyczny/chemiczny, symbole, indeksy i numerację równań bez skrótów."
    elif tables_pages > 0:
        body = "tabele i zestawienia — zachowaj układ wierszy oraz komórek, nie łącz sąsiednich kolumn."
    elif kind in ("index", "bibliography"):
        body = "indeks/bibliografia — zachowaj układ haseł, nazwiska i tytuły źródeł; nie scalaj odrębnych pozycji."
    elif scanned_pages > 0:
        body = "skany stron — uważaj na artefakty OCR, dbaj o kompletność zdań i poprawne znaki diakrytyczne."
    elif figures_count > 0:
        body = f"tekst z ilustracjami ({figures_count} szt.) — zachowaj podpisy rysunków (Rys./Fig.) w osobnych akapitach i spójne odwołania."
    else:
        body = "ciągły tekst — dbaj o naturalną polszczyznę, ciągłość akapitów oraz ścisłą zgodność z glosariuszem książki."

    note = f"{prefix}: {body}"
    return note[:297] + "..." if len(note) > 300 else note


def _format_chunks_compact(chunks: Sequence[int]) -> str:
    if not chunks:
        return "—"
    ordered = sorted(int(c) for c in chunks)
    if ordered == list(range(ordered[0], ordered[-1] + 1)):
        return str(ordered[0]) if len(ordered) == 1 else f"{ordered[0]}–{ordered[-1]}"
    return ", ".join(str(c) for c in ordered)


def _parse_chunks_spec(raw: str) -> list[int]:
    txt = (raw or "").strip()
    if not txt or txt in ("—", "-"):
        return []
    out: list[int] = []
    for part in re.split(r"[,;]+", txt):
        part = part.strip()
        m_rng = re.match(r"^(\d+)\s*[–\-]\s*(\d+)$", part)
        if m_rng:
            a, b = int(m_rng.group(1)), int(m_rng.group(2))
            if a <= b:
                out.extend(range(a, b + 1))
        elif part.isdigit():
            out.append(int(part))
    return sorted(set(out))


def _summarize_stage_stats(
    chunks: Sequence[int],
    chunk_ranges: dict[int, tuple[int, int]],
    zakresy: Sequence[dict],
    pages_scan: dict[int, dict],
    pages_vis: dict[int, dict],
    global_scientific: bool,
    global_careful: bool,
    book_kind: str = "unknown",
    tool_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from acx_core.extractors.vision_audit import compute_tools_matrix

    p_start = min(chunk_ranges[c][0] for c in chunks)
    p_end = max(chunk_ranges[c][1] for c in chunks)

    formulas_p = 0
    tables_p = 0
    figures_cnt = 0
    scanned_p = 0
    col2_p = 0
    lists_p = 0

    if pages_scan or pages_vis:
        for pg in range(p_start, p_end + 1):
            sc = pages_scan.get(pg) or {}
            vi = pages_vis.get(pg) or {}
            if bool(vi.get("formulas")) or bool(sc.get("has_formula_chars")):
                formulas_p += 1
            if bool(vi.get("tables")) or int(sc.get("table_count") or 0) > 0:
                tables_p += 1
            v_fig = int(vi.get("figures") or 0)
            s_fig = int(sc.get("image_count") or 0) if not sc.get("is_scan") else 0
            figures_cnt += max(v_fig, s_fig) if pg in pages_vis else s_fig
            if bool(sc.get("is_scan")):
                scanned_p += 1
            if int(vi.get("columns") or 1) == 2:
                col2_p += 1
            if bool(vi.get("numbered_lists")):
                lists_p += 1
    else:
        for z in zakresy:
            zs = int(z.get("start_page") or 0)
            ze = int(z.get("end_page") or 0)
            ov = max(0, min(p_end, ze) - max(p_start, zs) + 1)
            if ov <= 0:
                continue
            z_len = max(1, ze - zs + 1)
            ratio = ov / z_len
            formulas_p += int(round(int(z.get("formulas_pages") or 0) * ratio))
            tables_p += int(round(int(z.get("tables_pages") or 0) * ratio))
            figures_cnt += int(round(int(z.get("figures") or 0) * ratio))
            scanned_p += int(round(int(z.get("scanned_pages") or 0) * ratio))
            lists_p += int(round(int(z.get("numbered_list_pages") or 0) * ratio))

    dom_z = _dominant_zakres(p_start, p_end, zakresy)
    dom_kind = str((dom_z or {}).get("kind") or "plain_text")
    dom_desc = str((dom_z or {}).get("description") or "tekst")
    span_pages = max(1, p_end - p_start + 1)

    sci = bool(
        global_scientific
        or (dom_z and dom_z.get("scientific"))
        or (formulas_p >= 2 and formulas_p / span_pages >= 0.20)
    )
    careful = bool(
        global_careful
        or sci
        or (dom_z and dom_z.get("careful_filters"))
        or tables_p > 0
    )
    tools = compute_tools_matrix(
        span_pages=span_pages,
        formulas_pages=formulas_p,
        tables_pages=tables_p,
        figures=figures_cnt,
        scanned_pages=scanned_p,
        lists_pages=lists_p,
        regime=dom_kind,
        book_kind=book_kind,
        scientific=sci,
        careful_filters=careful,
        overrides=tool_overrides,
    )
    if isinstance(tool_overrides, dict) and "careful_filters" in tool_overrides:
        careful = bool(tools["careful_filters"])
    return {
        "start_page": p_start,
        "end_page": p_end,
        "kind": dom_kind,
        "range_desc": dom_desc,
        "scientific": sci or bool(tools.get("vision_direct_latex")),
        "careful_filters": careful,
        "formulas_pages": formulas_p,
        "tables_pages": tables_p,
        "figures": figures_cnt,
        "scanned_pages": scanned_p,
        "two_column_pages": col2_p,
        "tools": tools,
    }


def _group_chunks_into_2x_stages(
    chunk_ranges: dict[int, tuple[int, int]],
    chapters: list[dict[str, Any]],
    zakresy: list[dict],
    max_chunks_per_stage: int = 8,
) -> list[dict[str, Any]]:
    if not chunk_ranges:
        return []
    max_c = max(1, int(max_chunks_per_stage or 8))
    all_chunks = sorted(chunk_ranges.keys())

    def _split_large_group(c_list: list[int], title: str) -> list[dict[str, Any]]:
        if len(c_list) <= max_c:
            return [{"chunks": c_list, "title": title}]
        parts: list[dict[str, Any]] = []
        total_parts = (len(c_list) + max_c - 1) // max_c
        for p_idx, i in enumerate(range(0, len(c_list), max_c), start=1):
            sub = c_list[i:i + max_c]
            sub_title = f"{title} (cz. {p_idx}/{total_parts})" if title else ""
            parts.append({"chunks": sub, "title": sub_title})
        return parts

    if chapters:
        # Map each chunk to its best matching chapter (or 0 for front-matter before chapter 1)
        by_chap: list[tuple[int, str, list[int]]] = []
        chap_buckets: dict[int, list[int]] = {0: []}
        for ch in chapters:
            chap_buckets[ch["index"]] = []

        first_ch_page = chapters[0]["start_page"]
        for c_idx in all_chunks:
            ps, pe = chunk_ranges[c_idx]
            if pe < first_ch_page:
                chap_buckets[0].append(c_idx)
                continue
            # If a chapter starts inside this chunk, assign to the earliest chapter starting here (or overlapping most)
            starting_here = [ch for ch in chapters if ps <= ch["start_page"] <= pe]
            if starting_here:
                chosen = starting_here[0]["index"]
            else:
                best_idx = chapters[0]["index"]
                best_ov = -1
                for ch in chapters:
                    ov = max(0, min(pe, ch["end_page"]) - max(ps, ch["start_page"]) + 1)
                    if ov > best_ov:
                        best_ov = ov
                        best_idx = ch["index"]
                chosen = best_idx
            chap_buckets[chosen].append(c_idx)

        # Merge tiny pre-chapter front-matter (1-2 chunks) into Chapter 1 if combined <= max_c
        if chap_buckets[0]:
            if len(chap_buckets[0]) <= 2 and chap_buckets.get(1) and (len(chap_buckets[0]) + len(chap_buckets[1]) <= max_c):
                chap_buckets[1] = chap_buckets[0] + chap_buckets[1]
                chap_buckets[0] = []
            else:
                by_chap.append((0, "Wstęp / strony początkowe", chap_buckets[0]))

        for ch in chapters:
            c_list = chap_buckets.get(ch["index"]) or []
            if c_list:
                by_chap.append((ch["index"], ch["title"], c_list))

        # When chapter count is moderate (<= 12), keep 1 stage per chapter (split at max_c if huge);
        # when > 12 tiny chapters, merge adjacent chapters of the same homogeneous regime up to max_c.
        raw_groups: list[dict[str, Any]] = []
        if len(by_chap) <= 12:
            for _c_num, c_title, c_list in by_chap:
                raw_groups.extend(_split_large_group(c_list, c_title))
        else:
            cur_chunks: list[int] = []
            cur_titles: list[str] = []
            cur_regime = ""
            for _c_num, c_title, c_list in by_chap:
                ps = chunk_ranges[c_list[0]][0]
                pe = chunk_ranges[c_list[-1]][1]
                dom = _dominant_zakres(ps, pe, zakresy)
                reg = str((dom or {}).get("kind") or "plain_text")
                if cur_chunks and (len(cur_chunks) + len(c_list) > max_c or (reg != cur_regime)):
                    lbl = cur_titles[0] if len(cur_titles) == 1 else f"{cur_titles[0]} … {cur_titles[-1]}"
                    raw_groups.extend(_split_large_group(cur_chunks, lbl))
                    cur_chunks = []
                    cur_titles = []
                cur_chunks.extend(c_list)
                cur_titles.append(c_title)
                cur_regime = reg
            if cur_chunks:
                lbl = cur_titles[0] if len(cur_titles) == 1 else f"{cur_titles[0]} … {cur_titles[-1]}"
                raw_groups.extend(_split_large_group(cur_chunks, lbl))
        return raw_groups

    # No TOC chapters: group directly by homogeneous ranges (zakresy)
    if zakresy:
        z_groups: list[tuple[str, list[int]]] = []
        for c_idx in all_chunks:
            ps, pe = chunk_ranges[c_idx]
            dom = _dominant_zakres(ps, pe, zakresy)
            z_key = f"{(dom or {}).get('start_page', 0)}:{(dom or {}).get('kind', 'plain')}"
            z_desc = str((dom or {}).get("description") or "Tekst książki")
            if z_groups and z_groups[-1][0] == f"{z_key}|{z_desc}":
                z_groups[-1][1].append(c_idx)
            else:
                z_groups.append((f"{z_key}|{z_desc}", [c_idx]))
        out_no_toc: list[dict[str, Any]] = []
        for key_desc, c_list in z_groups:
            desc_title = key_desc.split("|", 1)[1].capitalize()
            out_no_toc.extend(_split_large_group(c_list, desc_title))
        return out_no_toc

    # Fallback when neither TOC nor zakresy exist: slice evenly every max_c chunks
    return _split_large_group(all_chunks, "Treść książki")


def _build_images_stage_info(
    book_profile: dict | None,
    accepted_recs: set[str],
    images_audit: Any,
    sum_stage_figures: int,
) -> dict[str, Any]:
    prof_figs = int((book_profile or {}).get("figures") or 0)
    total_figs = max(prof_figs, sum_stage_figures)
    to_translate = 0
    to_skip = 0
    skip_reasons: dict[str, int] = {}
    has_detailed_audit = False

    if isinstance(images_audit, dict) and ("to_translate" in images_audit or "audits" in images_audit):
        total_figs = int(images_audit.get("total") or len(images_audit.get("audits") or []) or total_figs)
        to_translate = int(images_audit.get("to_translate") or 0)
        to_skip = int(images_audit.get("to_skip") or 0)
        skip_reasons = dict(images_audit.get("skip_reasons") or {})
        has_detailed_audit = total_figs > 0
    elif isinstance(images_audit, list) and images_audit:
        from acx_core.builders.aiocr_adapter import summarize_images_audit

        s = summarize_images_audit(images_audit)
        total_figs = s["total"]
        to_translate = s["to_translate"]
        to_skip = s["to_skip"]
        skip_reasons = s["skip_reasons"]
        has_detailed_audit = True

    if total_figs <= 0:
        return {
            "id": "3",
            "status": "x",
            "skipped": True,
            "weight": "niska",
            "title": "Ilustracje (pominięty — brak obrazków)",
            "scope_text": "0 ilustracji",
            "chunks": [],
            "page_range": [],
            "recipe": {"engine": "aiocr", "total_images": 0, "to_translate": 0, "to_skip": 0, "skipped": True},
            "recipe_text": "pominięty — brak ilustracji w książce",
            "translator_note": "",
            "result_line": "pominięty (0 ilustracji)",
        }

    labels_enabled = ("translate_image_labels" in accepted_recs) or bool(images_audit)
    if not labels_enabled and accepted_recs and "translate_image_labels" not in accepted_recs and prof_figs > 0:
        # User explicitly unchecked illustration label translation, or left default off
        pass

    if has_detailed_audit:
        reasons_str = ", ".join(f"{k}: {v}" for k, v in list(skip_reasons.items())[:4])
        skip_detail = f"{to_skip} ({reasons_str})" if reasons_str else str(to_skip)
        recipe_txt = f"AIOCR (jedna passa VRAM) | łącznie: {total_figs} | do tłumaczenia: {to_translate} | pominięte: {skip_detail}"
    else:
        to_translate = total_figs
        recipe_txt = f"AIOCR (jedna passa VRAM) | wykryte ilustracje do sprawdzenia i tłumaczenia: {total_figs} szt."

    return {
        "id": "3",
        "status": " ",
        "skipped": False,
        "weight": "wysoka",
        "title": "Ilustracje (AIOCR)",
        "scope_text": f"{total_figs} ilustracji książki",
        "chunks": [],
        "page_range": [],
        "recipe": {
            "engine": "aiocr",
            "single_vram_pass": True,
            "total_images": total_figs,
            "to_translate": to_translate,
            "to_skip": to_skip,
            "skip_reasons": skip_reasons,
            "skipped": False,
        },
        "recipe_text": recipe_txt,
        "translator_note": "",
        "result_line": "—",
    }


def build_book_plan(
    book_profile: dict | None,
    page_audit: Any,
    recs: Any,
    toc_meta: Sequence[Any] | None,
    chunk_page_ranges: dict | None,
    images_audit: Any = None,
    book_title: str = "",
    max_chunks_per_stage: int = 8,
) -> dict[str, Any]:
    """Generate structured Director book stage plan (stages 0, 1, 2A..2N, 3, 4, 5)."""
    prof = book_profile or {}
    norm_chunks = _normalize_chunk_ranges(chunk_page_ranges)
    zakresy, pages_scan, pages_vis = _extract_zakresy_and_pages(prof, page_audit)
    accepted = _accepted_rec_set(prof, recs)

    max_page = 0
    if norm_chunks:
        max_page = max(r[1] for r in norm_chunks.values())
    elif pages_scan:
        max_page = max(pages_scan.keys())
    elif prof.get("pages_seen"):
        max_page = max(int(p) for p in prof["pages_seen"])

    min_page = min((r[0] for r in norm_chunks.values()), default=1)
    chapters = _extract_chapters_from_toc(toc_meta, max_page=max(1, max_page))

    kind_code = str(prof.get("kind") or "unknown").lower()
    kind_pl = _KIND_PL.get(kind_code, kind_code)
    global_sci = "scientific" in accepted or kind_code == "scientific"
    global_careful = "careful_filters" in accepted or kind_code in ("scientific", "manual")
    global_tool_overrides = dict(prof.get("tool_overrides") or {}) if isinstance(prof.get("tool_overrides"), dict) else {}
    if accepted and "translate_image_labels" not in accepted and "aiocr_labels" not in global_tool_overrides:
        global_tool_overrides["aiocr_labels"] = False

    stages: list[dict[str, Any]] = []

    # Stage 0: Audyt
    acc_str = ", ".join(sorted(accepted)) if accepted else "domyślne ustawienia"
    audit_mode = str(prof.get("audit_mode") or "full")
    seen_cnt = len(prof.get("pages_seen") or pages_scan)
    stages.append({
        "id": "0",
        "status": "x",
        "skipped": False,
        "weight": "wysoka",
        "title": "Audyt książki",
        "scope_text": f"s. 1–{max(1, max_page)} (sprawdzono: {seen_cnt} str., tryb: {audit_mode})",
        "chunks": [],
        "page_range": [1, max(1, max_page)] if max_page else [],
        "recipe": {
            "kind": kind_code,
            "audit_mode": audit_mode,
            "accepted_recommendations": sorted(accepted),
            "ranges_count": len(zakresy),
        },
        "recipe_text": f"rodzaj: {kind_pl} | zakresy: {len(zakresy)} | przyjęte rekomendacje: {acc_str}",
        "translator_note": "",
        "result_line": f"profil gotowy ({kind_pl}, wzory: {int(round(100 * float(prof.get('formula_share') or 0)))}%, rysunki: {int(prof.get('figures') or 0)})",
    })

    # Stage 1: Przygotowanie
    total_c = len(norm_chunks)
    stages.append({
        "id": "1",
        "status": " ",
        "skipped": False,
        "weight": "wysoka",
        "title": "Przygotowanie (spis treści, glosariusz, grafiki, paczki)",
        "scope_text": f"s. {min_page}–{max(min_page, max_page)} | paczki: {total_c}",
        "chunks": [],
        "page_range": [min_page, max(min_page, max_page)] if max_page else [],
        "recipe": {
            "toc_chapters": len(chapters),
            "total_chunks": total_c,
        },
        "recipe_text": f"rozdziały spisu: {len(chapters)} | paczki: {total_c} | ekstrakcja grafik i glosariusza",
        "translator_note": "",
        "result_line": "—",
    })

    # Stages 2A, 2B, ...: Translation groups
    groups_2x = _group_chunks_into_2x_stages(
        chunk_ranges=norm_chunks,
        chapters=chapters,
        zakresy=zakresy,
        max_chunks_per_stage=max_chunks_per_stage,
    )
    sum_stage_figs = 0
    for g_idx, grp in enumerate(groups_2x):
        sid = _stage_2_id(g_idx)
        c_list = grp["chunks"]
        g_title = str(grp.get("title") or "").strip()
        st = _summarize_stage_stats(
            chunks=c_list,
            chunk_ranges=norm_chunks,
            zakresy=zakresy,
            pages_scan=pages_scan,
            pages_vis=pages_vis,
            global_scientific=global_sci,
            global_careful=global_careful,
            book_kind=kind_code,
            tool_overrides=global_tool_overrides,
        )
        sum_stage_figs += st["figures"]
        ps, pe = st["start_page"], st["end_page"]
        p_span = f"s. {ps}" if ps == pe else f"s. {ps}–{pe}"
        c_span = _format_chunks_compact(c_list)
        full_title = f"Tłumaczenie: {g_title} ({p_span})" if g_title else f"Tłumaczenie ({p_span})"
        st_tools = st["tools"]
        extr_lbl = "Vision+LaTeX" if st_tools.get("vision_direct_latex") else ("Docling OCR" if st_tools.get("docling_ocr") else "Docling")
        rec_txt = (
            f"ekstrakcja: {extr_lbl} | "
            f"tryb naukowy: {'TAK' if st['scientific'] else 'NIE'} | "
            f"ostrożne filtry: {'TAK' if st['careful_filters'] else 'NIE'} | "
            f"wzory/tabele: {st['formulas_pages']}/{st['tables_pages']} str. | "
            f"ilustracje: {st['figures']}"
        )
        tools_line = (
            f"ON=[{', '.join(st_tools.get('tools_on') or []) or '—'}] | "
            f"OFF=[{', '.join(st_tools.get('tools_off') or []) or '—'}] | "
            f"QG={st_tools.get('qg_profile', 'prose')}"
        )
        note = _build_translator_note(
            p_start=ps,
            p_end=pe,
            kind=st["kind"],
            scientific=st["scientific"],
            formulas_pages=st["formulas_pages"],
            tables_pages=st["tables_pages"],
            figures_count=st["figures"],
            scanned_pages=st["scanned_pages"],
            chapter_title=g_title,
        )
        stages.append({
            "id": sid,
            "status": " ",
            "skipped": False,
            "weight": "wysoka",
            "title": full_title,
            "scope_text": f"{p_span} | paczki {c_span}",
            "chunks": c_list,
            "page_range": [ps, pe],
            "recipe": {
                "scientific": st["scientific"],
                "careful_filters": st["careful_filters"],
                "formulas_pages": st["formulas_pages"],
                "tables_pages": st["tables_pages"],
                "figures": st["figures"],
                "scanned_pages": st["scanned_pages"],
                "kind": st["kind"],
                "tools": st_tools,
            },
            "recipe_text": rec_txt,
            "tools_text": tools_line,
            "translator_note": note,
            "result_line": "—",
            "retries": 0,
            "score": None,
            "duration_sec": 0.0,
        })

    # Stage 3: Ilustracje (AIOCR)
    stages.append(_build_images_stage_info(prof, accepted, images_audit, sum_stage_figs))

    # Stage 4: Składanie
    stages.append({
        "id": "4",
        "status": " ",
        "skipped": False,
        "weight": "wysoka",
        "title": "Składanie książki (HTML, EPUB, PDF)",
        "scope_text": f"cała książka ({total_c} paczek)",
        "chunks": [],
        "page_range": [min_page, max(min_page, max_page)] if max_page else [],
        "recipe": {"formats": ["html", "epub", "pdf"], "careful_filters": global_careful},
        "recipe_text": f"synchronizacja spisu treści, wzory, grafiki, eksport HTML/EPUB/PDF (ostrożne filtry: {'TAK' if global_careful else 'NIE'})",
        "translator_note": "",
        "result_line": "—",
    })

    # Stage 5: Wyniki i analiza (Backup Analyzer)
    stages.append({
        "id": "5",
        "status": " ",
        "skipped": False,
        "weight": "średnia",
        "title": "Wyniki i analiza (Backup Analyzer)",
        "scope_text": "kopia zapasowa książki i raport końcowy",
        "chunks": [],
        "page_range": [],
        "recipe": {"analyzer": True, "plan_report": True},
        "recipe_text": "ocena 0–100 etapów, archiwizacja paczek i grafik, raport plan_ksiazki_raport.md",
        "translator_note": "",
        "result_line": "—",
    })

    resolved_title = (book_title or str(prof.get("book_title") or "") or "Książka").strip()
    return {
        "version": PLAN_SCHEMA_VERSION,
        "book_title": resolved_title,
        "kind": kind_code,
        "total_pages": max_page,
        "total_chunks": total_c,
        "stages": stages,
    }


def render_plan_md(plan: dict[str, Any]) -> str:
    """Serialize book plan dict into AC Alex syringe-compatible Polish Markdown."""
    title = str(plan.get("book_title") or "Książka").strip()
    lines: list[str] = [
        f"# Plan książki: {title}",
        "",
        f"Rodzaj: {_KIND_PL.get(str(plan.get('kind') or 'unknown'), str(plan.get('kind') or 'unknown'))} | "
        f"Strony: {int(plan.get('total_pages') or 0)} | Paczki: {int(plan.get('total_chunks') or 0)}",
    ]
    for st in plan.get("stages") or []:
        raw_st = str(st.get("status") or " ")
        if raw_st not in VALID_STAGE_STATUSES:
            raw_st = "x" if st.get("skipped") else " "
        sid = str(st.get("id") or "?").strip()
        weight = str(st.get("weight") or "wysoka").strip()
        st_title = str(st.get("title") or sid).strip()

        lines.extend(["", "---", "", f"## [{raw_st}] {sid} | {weight} | {st_title}"])
        if st.get("scope_text"):
            lines.append(f"ZAKRES: {st['scope_text']}")
        if st.get("chunks"):
            lines.append(f"PACZKI: {_format_chunks_compact(st['chunks'])}")
        if st.get("recipe_text"):
            lines.append(f"RECEPTURA: {st['recipe_text']}")
        if st.get("tools_text"):
            lines.append(f"NARZĘDZIA: {st['tools_text']}")
        if st.get("translator_note"):
            lines.append(f"NOTATKA: {st['translator_note']}")
        res_line = str(st.get("result_line") or "—").strip() or "—"
        lines.append(f"WYNIK: {res_line}")

    lines.append("")
    return "\n".join(lines)


def write_plan_md(plan: dict[str, Any], path: str) -> str:
    """Atomically write plan_ksiazki_etapy.md in syringe format."""
    _atomic_write_text(path, render_plan_md(plan))
    return path


def load_plan_md(path: str) -> dict[str, Any]:
    """Parse plan_ksiazki_etapy.md preserving statuses, scope, chunks, recipes, notes & WYNIK lines."""
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()

    book_title = "Książka"
    total_pages = 0
    total_chunks = 0
    stages: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None

    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if ln.startswith("# Plan książki:"):
            book_title = ln.split(":", 1)[1].strip() or book_title
            continue
        m_meta = re.search(r"Strony:\s*(\d+)\s*\|\s*Paczki:\s*(\d+)", ln)
        if m_meta and cur is None:
            total_pages = int(m_meta.group(1))
            total_chunks = int(m_meta.group(2))
            continue

        m_hdr = _STAGE_HEADER_RE.match(ln)
        if m_hdr:
            if cur is not None:
                stages.append(cur)
            raw_s, sid, weight, st_title = m_hdr.groups()
            norm_s = "x" if raw_s == "-" else raw_s
            is_skip = raw_s == "-" or "pominięty" in st_title.lower()
            cur = {
                "id": sid.strip(),
                "status": norm_s,
                "skipped": is_skip,
                "weight": weight.strip(),
                "title": st_title.strip(),
                "scope_text": "",
                "chunks": [],
                "page_range": [],
                "recipe": {},
                "recipe_text": "",
                "translator_note": "",
                "result_line": "—",
            }
            continue

        if cur is None or not ln or ln == "---":
            continue
        if ln.startswith("ZAKRES:"):
            cur["scope_text"] = ln.split(":", 1)[1].strip()
            m_pg = re.search(r"s\.\s*(\d+)(?:\s*[–\-]\s*(\d+))?", cur["scope_text"])
            if m_pg:
                p1 = int(m_pg.group(1))
                p2 = int(m_pg.group(2) or p1)
                cur["page_range"] = [p1, p2]
            if not cur["chunks"]:
                m_ch = re.search(r"paczki\s+([0-9,\s–\-]+)$", cur["scope_text"])
                if m_ch:
                    cur["chunks"] = _parse_chunks_spec(m_ch.group(1))
        elif ln.startswith("PACZKI:"):
            cur["chunks"] = _parse_chunks_spec(ln.split(":", 1)[1])
        elif ln.startswith("RECEPTURA:"):
            cur["recipe_text"] = ln.split(":", 1)[1].strip()
            if "pominięty" in cur["recipe_text"].lower():
                cur["skipped"] = True
        elif ln.startswith("NARZĘDZIA:"):
            cur["tools_text"] = ln.split(":", 1)[1].strip()
        elif ln.startswith("NOTATKA:"):
            cur["translator_note"] = ln.split(":", 1)[1].strip()[:300]
        elif ln.startswith("WYNIK:"):
            cur["result_line"] = ln.split(":", 1)[1].strip() or "—"

    if cur is not None:
        stages.append(cur)

    return {
        "version": PLAN_SCHEMA_VERSION,
        "book_title": book_title,
        "total_pages": total_pages,
        "total_chunks": total_chunks,
        "stages": stages,
    }


def save_book_plan_pair(plan: dict[str, Any], md_path: str, json_path: str = "") -> tuple[str, str]:
    """Atomically write both plan_ksiazki_etapy.md and plan_ksiazki.json."""
    if not json_path:
        base_dir = os.path.dirname(os.path.abspath(md_path))
        json_path = os.path.join(base_dir, "plan_ksiazki.json")
    write_plan_md(plan, md_path)
    _atomic_write_text(json_path, json.dumps(plan, indent=2, ensure_ascii=False) + "\n")
    return md_path, json_path


def load_book_plan_pair(md_path: str, json_path: str = "") -> dict[str, Any] | None:
    """Load book plan from plan_ksiazki.json + plan_ksiazki_etapy.md, overlaying statuses/results from .md."""
    if not json_path and md_path:
        json_path = os.path.join(os.path.dirname(os.path.abspath(md_path)), "plan_ksiazki.json")
    md_exists = bool(md_path and os.path.isfile(md_path))
    js_exists = bool(json_path and os.path.isfile(json_path))
    if not md_exists and not js_exists:
        return None

    js_plan: dict[str, Any] | None = None
    if js_exists:
        try:
            with open(json_path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict) and isinstance(loaded.get("stages"), list):
                js_plan = loaded
        except Exception as exc:
            logger.warning("Nie udało się wczytać plan_ksiazki.json (%s): %s", json_path, exc)

    md_plan: dict[str, Any] | None = None
    if md_exists:
        try:
            md_plan = load_plan_md(md_path)
        except Exception as exc:
            logger.warning("Nie udało się wczytać plan_ksiazki_etapy.md (%s): %s", md_path, exc)

    if js_plan and md_plan:
        md_by_id = {str(s["id"]): s for s in (md_plan.get("stages") or [])}
        for st in js_plan.get("stages") or []:
            m_st = md_by_id.get(str(st.get("id")))
            if m_st:
                st["status"] = m_st["status"]
                if m_st.get("result_line") and m_st["result_line"] != "—":
                    st["result_line"] = m_st["result_line"]
                if m_st.get("translator_note"):
                    st["translator_note"] = m_st["translator_note"]
        return js_plan
    return js_plan or md_plan


def get_translation_stages(plan: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return ordered translation group stages (2A, 2B, ...) that carry chunk indices."""
    if not isinstance(plan, dict):
        return []
    return [
        st
        for st in (plan.get("stages") or [])
        if str(st.get("id") or "").startswith("2") and isinstance(st.get("chunks"), list) and st["chunks"]
    ]


def get_chunk_translator_notes(plan: dict[str, Any] | None) -> dict[int, str]:
    """Map chunk_idx -> stage translator_note (<= 300 chars) for all 2X stages."""
    notes: dict[int, str] = {}
    for st in get_translation_stages(plan):
        note = str(st.get("translator_note") or "").strip()
        if not note:
            continue
        for c_idx in st.get("chunks") or []:
            if str(c_idx).isdigit():
                notes[int(c_idx)] = note[:300]
    return notes


def set_stage_tool_override(
    plan: dict[str, Any] | None,
    stage_id: str,
    tool_key: str,
    enabled: bool,
    md_path: str = "",
    json_path: str = "",
) -> dict[str, Any] | None:
    """Toggle an individual tool ON/OFF on a 2X stage (or all 2X stages when stage_id == 'all') in MANUAL mode."""
    from acx_core.extractors.vision_audit import STAGE_TOOL_KEYS

    if not isinstance(plan, dict) or tool_key not in STAGE_TOOL_KEYS:
        return plan
    target_all = str(stage_id).strip().lower() in ("", "all", "*")
    for st in plan.get("stages") or []:
        sid = str(st.get("id") or "")
        if not sid.startswith("2"):
            continue
        if not target_all and sid != str(stage_id).strip():
            continue
        rec = st.setdefault("recipe", {})
        tools = dict(rec.get("tools") or {})
        tools[tool_key] = bool(enabled)
        if tool_key == "vision_direct_latex" and enabled:
            tools["docling_formula_enrichment"] = False
            rec["scientific"] = True
        elif tool_key == "careful_filters":
            rec["careful_filters"] = bool(enabled)
        t_on = [k for k in STAGE_TOOL_KEYS if tools.get(k)]
        t_off = [k for k in STAGE_TOOL_KEYS if not tools.get(k)]
        if tools.get("vision_direct_latex"):
            t_off.insert(0, "docling_formula_enrichment")
        tools["tools_on"] = t_on
        tools["tools_off"] = t_off
        rec["tools"] = tools
        st["tools_text"] = (
            f"ON=[{', '.join(t_on) or '—'}] | "
            f"OFF=[{', '.join(t_off) or '—'}] | "
            f"QG={tools.get('qg_profile', 'prose')}"
        )
        extr_lbl = "Vision+LaTeX" if tools.get("vision_direct_latex") else ("Docling OCR" if tools.get("docling_ocr") else "Docling")
        rec_txt = str(st.get("recipe_text") or "")
        if rec_txt.startswith("ekstrakcja:"):
            parts = [p.strip() for p in rec_txt.split("|")]
            parts[0] = f"ekstrakcja: {extr_lbl}"
            for idx_p, part in enumerate(parts):
                if part.startswith("tryb naukowy:"):
                    parts[idx_p] = f"tryb naukowy: {'TAK' if rec.get('scientific') else 'NIE'}"
                elif part.startswith("ostrożne filtry:"):
                    parts[idx_p] = f"ostrożne filtry: {'TAK' if rec.get('careful_filters') else 'NIE'}"
            st["recipe_text"] = " | ".join(parts)
    if md_path:
        save_book_plan_pair(plan, md_path=md_path, json_path=json_path)
    return plan


def update_stage_status(
    plan: dict[str, Any] | None,
    stage_id: str,
    status: str,
    result_line: str | None = None,
    md_path: str = "",
    json_path: str = "",
    extra_fields: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Update status/result of a single stage in memory and atomically save md + json if paths provided."""
    if not isinstance(plan, dict):
        return plan
    if status not in VALID_STAGE_STATUSES:
        raise ValueError(f"Nieprawidłowy status etapu: {status!r}")
    for st in plan.get("stages") or []:
        if str(st.get("id")) == str(stage_id):
            st["status"] = status
            if result_line is not None:
                st["result_line"] = result_line
            if extra_fields:
                st.update(extra_fields)
            break
    if md_path:
        save_book_plan_pair(plan, md_path=md_path, json_path=json_path)
    return plan


def first_unfinished_translation_stage(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return first 2X translation stage whose status is not '[x]' (for resume)."""
    for st in get_translation_stages(plan):
        if str(st.get("status") or " ") != "x" and not st.get("skipped"):
            return st
    return None


def decide_stage_gate_action(
    critical_chunks: Sequence[int],
    retries_done: int,
    max_retries: int = 1,
) -> str:
    """Pure stage-gate decision function (4B): returns 'ok', 'retry', or 'stop'."""
    if not list(critical_chunks or []):
        return "ok"
    if int(retries_done or 0) < int(max_retries or 0):
        return "retry"
    return "stop"


def create_stage_checkpoint(
    stage: dict[str, Any],
    html_files: dict[int, str],
    progress: dict[str, Any] | None,
) -> dict[str, Any]:
    """Snapshot stage chunk list and current file mapping before executing a stage (4B)."""
    chunks = [int(c) for c in (stage.get("chunks") or []) if str(c).isdigit()]
    comp = (progress or {}).get("completed") or {}
    files_map: dict[int, str] = {}
    for c in chunks:
        p = html_files.get(c) or comp.get(str(c)) or ""
        files_map[c] = str(p)
    return {
        "stage_id": str(stage.get("id") or ""),
        "chunks": chunks,
        "files": files_map,
        "created_at": time.time(),
    }


def _fmt_duration(seconds: float) -> str:
    sec = max(0, int(round(float(seconds or 0.0))))
    if sec < 60:
        return f"{sec} s"
    mins, rem = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {rem:02d}s"
    hrs, mins_rem = divmod(mins, 60)
    return f"{hrs}h {mins_rem:02d}m"


def format_stage_result_line(
    score: int,
    grade: str,
    retries: int,
    duration_sec: float,
    notes: str = "",
) -> str:
    """Format WYNIK: line for a completed or failed stage (4C)."""
    base = f"ocena {int(score)}/100 ({grade}) | ponowienia: {int(retries)} | czas: {_fmt_duration(duration_sec)}"
    if notes:
        return f"{base} | {notes}"
    return base


def evaluate_stage_quality_gate(
    stage: dict[str, Any],
    html_files: dict[int, str],
    progress: dict[str, Any] | None,
    source_text_getter: Callable[[int], str] | None = None,
    target_lang: str = "pl",
    proofread_only: bool = False,
    chunk_auditor_fn: Callable[..., dict] | None = None,
) -> dict[str, Any]:
    """Zero-token stage quality gate aggregating quality_gate results & 0-100 scorer average (4B, 4C)."""
    from bs4 import BeautifulSoup
    from acx_analyzer.scorer import compute_book_quality_score
    from acx_core.quality.quality_gate import _qg_audit_single_chunk

    auditor = chunk_auditor_fn or _qg_audit_single_chunk
    chunks = [int(c) for c in (stage.get("chunks") or []) if str(c).isdigit()]
    if not chunks:
        return {
            "stage_id": str(stage.get("id") or ""),
            "status": "ok",
            "critical_chunks": [],
            "warning_chunks": [],
            "missing_chunks": [],
            "reasons": {},
            "score": 100,
            "grade": "A+",
        }

    comp = (progress or {}).get("completed") or {}
    failed_set = {int(x) for x in ((progress or {}).get("failed") or []) if str(x).isdigit()}

    critical_chunks: list[int] = []
    warning_chunks: list[int] = []
    missing_chunks: list[int] = []
    reasons: dict[int, list[str]] = {}
    per_chunk_scores: list[int] = []

    for c_idx in chunks:
        h_path = html_files.get(c_idx) or comp.get(str(c_idx)) or ""
        src_txt = ""
        if source_text_getter is not None:
            try:
                src_txt = source_text_getter(c_idx) or ""
            except Exception:
                src_txt = ""

        res = auditor(
            h_path,
            src_txt,
            target_lang,
            proofread_only=proofread_only,
        )
        crits = list(res.get("crit") or [])
        warns = list(res.get("warn") or [])

        if c_idx in failed_set and not crits:
            crits.append("NIEUDANE TŁUMACZENIE PACZKI")

        # Additional zero-token paragraph structure check ("brak akapitów")
        if (
            not crits
            and h_path
            and os.path.isfile(h_path)
            and not h_path.lower().endswith("_toc_skipped.html")
            and len((src_txt or "").strip()) >= 250
        ):
            try:
                with open(h_path, "r", encoding="utf-8", errors="replace") as fh:
                    raw_h = fh.read()
                soup = BeautifulSoup(raw_h, "html.parser")
                block_tags = soup.find_all(["p", "li", "td", "blockquote", "pre", "h1", "h2", "h3", "h4"])
                if not block_tags:
                    crits.append("BRAK AKAPITÓW")
            except Exception:
                pass

        is_missing = any("BRAK PLIKU" in c for c in crits)
        if is_missing:
            missing_chunks.append(c_idx)
        if crits:
            critical_chunks.append(c_idx)
            reasons[c_idx] = crits
        elif warns:
            warning_chunks.append(c_idx)
            reasons[c_idx] = warns

        c_score, _, _ = compute_book_quality_score(
            total_chunks=1,
            critical_count=1 if (crits and not is_missing) else 0,
            warning_count=1 if (warns and not crits) else 0,
            final_audit={},
            glossary_human_violations=0,
            sqlite_outdated_count=0,
            missing_count=1 if is_missing else 0,
        )
        per_chunk_scores.append(c_score)

    avg_score = int(round(sum(per_chunk_scores) / max(1, len(per_chunk_scores))))
    _, stage_grade, _ = compute_book_quality_score(
        total_chunks=len(chunks),
        critical_count=len([c for c in critical_chunks if c not in missing_chunks]),
        warning_count=len(warning_chunks),
        final_audit={},
        glossary_human_violations=0,
        sqlite_outdated_count=0,
        missing_count=len(missing_chunks),
    )
    if avg_score >= 95:
        grade = "A+"
    elif avg_score >= 88:
        grade = "A"
    elif avg_score >= 75:
        grade = "B"
    elif avg_score >= 60:
        grade = "C"
    else:
        grade = "D"

    return {
        "stage_id": str(stage.get("id") or ""),
        "status": "critical" if critical_chunks else ("warning" if warning_chunks else "ok"),
        "critical_chunks": critical_chunks,
        "warning_chunks": warning_chunks,
        "missing_chunks": missing_chunks,
        "reasons": reasons,
        "score": avg_score,
        "grade": grade or stage_grade,
    }


def reset_stage_critical_chunks(
    stage: dict[str, Any],
    critical_chunks: Sequence[int],
    html_files: dict[int, str],
    progress: dict[str, Any],
    progress_file: str = "",
    save_progress_fn: Callable | None = None,
    backup_dir: str = "",
) -> dict[str, Any]:
    """Reset ONLY critical chunks belonging to `stage` (same non-destructive archive pattern as --reset-bad)."""
    from datetime import datetime
    import shutil

    allowed = {int(c) for c in (stage.get("chunks") or []) if str(c).isdigit()}
    to_reset = sorted({int(c) for c in (critical_chunks or []) if int(c) in allowed})
    if not to_reset:
        return {"reset_chunks": [], "archived_files": 0}

    comp = progress.setdefault("completed", {})
    pr_map = progress.setdefault("proofread", {})
    failed_list = progress.setdefault("failed", [])

    archive_dir = ""
    if backup_dir:
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        sid = re.sub(r"[^A-Za-z0-9_-]", "_", str(stage.get("id") or "stage"))
        archive_dir = os.path.join(backup_dir, "_ACX_analizy", f"reset_{sid}_{ts}")

    archived_files = 0
    for c_idx in to_reset:
        h_path = html_files.pop(c_idx, "") or comp.get(str(c_idx), "")
        comp.pop(str(c_idx), None)
        pr_map.pop(str(c_idx), None)
        while c_idx in failed_list:
            failed_list.remove(c_idx)
        if h_path and os.path.isfile(h_path):
            try:
                if archive_dir:
                    os.makedirs(archive_dir, exist_ok=True)
                    shutil.move(h_path, os.path.join(archive_dir, os.path.basename(h_path)))
                else:
                    os.remove(h_path)
                archived_files += 1
            except OSError:
                pass

    if progress_file and save_progress_fn:
        save_progress_fn(progress_file, progress)
    return {"reset_chunks": to_reset, "archived_files": archived_files, "archive_dir": archive_dir}


def wait_for_manual_stage_continue(
    stage_id: str,
    pause_dir: str = "",
    md_path: str = "",
    manual_confirm_fn: Callable[[str], bool] | None = None,
    poll_timeout_sec: float = 3600.0,
) -> bool:
    """Pause in manual mode (AUTOPILOT=0) and wait for GUI button / callback / stdin confirmation."""
    msg_txt = f"Etap {stage_id} gotowy — kontynuować?"
    print(f"⏸️ {msg_txt}", flush=True)

    if manual_confirm_fn is not None:
        return bool(manual_confirm_fn(stage_id))

    if pause_dir:
        os.makedirs(pause_dir, exist_ok=True)
        ans_file = os.path.join(pause_dir, "plan_stage_continue.json")
        try:
            if os.path.exists(ans_file):
                os.remove(ans_file)
        except OSError:
            pass
        payload = {"stage_id": stage_id, "message": msg_txt, "answer": ans_file, "plan_md": md_path}
        print("@@PLAN_STAGE_PAUSE:" + json.dumps(payload, ensure_ascii=False) + "@@", flush=True)
        t_deadline = time.time() + max(0.5, float(poll_timeout_sec))
        while time.time() < t_deadline:
            if os.path.isfile(ans_file):
                time.sleep(0.1)
                action = "continue"
                try:
                    with open(ans_file, "r", encoding="utf-8") as fh:
                        data = json.load(fh)
                    action = str(data.get("action") or "continue").strip().lower()
                except Exception:
                    action = "continue"
                try:
                    os.remove(ans_file)
                except OSError:
                    pass
                return action not in ("stop", "abort", "no", "0", "false")
            time.sleep(0.3)
    return True


def execute_translation_plan_stages(
    plan: dict[str, Any],
    translate_chunks_fn: Callable[[list[int]], None],
    html_files: dict[int, str],
    progress: dict[str, Any],
    progress_file: str = "",
    save_progress_fn: Callable | None = None,
    md_path: str = "",
    json_path: str = "",
    backup_dir: str = "",
    autopilot: bool = True,
    max_retries: int = 1,
    wait_proofread_fn: Callable[[], None] | None = None,
    source_text_getter: Callable[[int], str] | None = None,
    target_lang: str = "pl",
    proofread_only: bool = False,
    chunk_auditor_fn: Callable[..., dict] | None = None,
    manual_confirm_fn: Callable[[str], bool] | None = None,
    pause_dir: str = "",
    notify_fn: Callable[..., Any] | None = None,
    book_name: str = "",
    lang_upper: str = "PL",
    log_path: str = "",
    on_stage_recipe_fn: Callable[[dict[str, Any]], Any] | None = None,
    restore_recipe_fn: Callable[[Any], None] | None = None,
) -> dict[str, Any]:
    """Execute 2A..2N translation stages in plan order with resume, gate, checkpoint, 1 retry, score & manual pause."""
    tr_stages = get_translation_stages(plan)
    if not tr_stages:
        return {"ok": True, "stopped": False, "paused": False, "executed_stages": []}

    first_unfinished = first_unfinished_translation_stage(plan)
    first_unfinished_id = str(first_unfinished["id"]) if first_unfinished else ""
    reached_active = first_unfinished is None

    executed: list[str] = []

    for idx_s, st in enumerate(tr_stages):
        sid = str(st["id"])
        chunks = [int(c) for c in (st.get("chunks") or []) if str(c).isdigit()]
        if not reached_active:
            if sid == first_unfinished_id:
                reached_active = True
            else:
                # Already '[x]' before resume: hydrate html_files from cache without resetting stage status
                translate_chunks_fn(chunks)
                continue

        if str(st.get("status") or " ") == "x" and st.get("skipped"):
            continue

        print(f"\n🎬 [Reżyser | Etap {sid}] Start: {st.get('title', sid)} ({st.get('scope_text', '')})", flush=True)
        update_stage_status(plan, sid, ">", md_path=md_path, json_path=json_path)
        print("@@PLAN_UPDATE:" + json.dumps({"stage_id": sid, "status": ">", "plan_md": md_path}, ensure_ascii=False) + "@@", flush=True)

        checkpoint = create_stage_checkpoint(st, html_files, progress)
        t0 = time.time()
        saved_recipe_token = on_stage_recipe_fn(st.get("recipe") or {}) if on_stage_recipe_fn else None
        try:
            translate_chunks_fn(chunks)
            if wait_proofread_fn:
                wait_proofread_fn()

            gate = evaluate_stage_quality_gate(
                stage=st,
                html_files=html_files,
                progress=progress,
                source_text_getter=source_text_getter,
                target_lang=target_lang,
                proofread_only=proofread_only,
                chunk_auditor_fn=chunk_auditor_fn,
            )
            retries_used = 0
            action = decide_stage_gate_action(gate["critical_chunks"], retries_done=0, max_retries=max_retries)

            if action == "retry":
                retries_used = 1
                bad_list = gate["critical_chunks"]
                print(
                    f"🔁 [Bramka etapu {sid}] Wykryto błędy krytyczne w paczkach {bad_list} — "
                    "resetuję tylko te paczki i ponawiam raz…",
                    flush=True,
                )
                reset_stage_critical_chunks(
                    stage=st,
                    critical_chunks=bad_list,
                    html_files=html_files,
                    progress=progress,
                    progress_file=progress_file,
                    save_progress_fn=save_progress_fn,
                    backup_dir=backup_dir,
                )
                translate_chunks_fn(bad_list)
                if wait_proofread_fn:
                    wait_proofread_fn()
                gate = evaluate_stage_quality_gate(
                    stage=st,
                    html_files=html_files,
                    progress=progress,
                    source_text_getter=source_text_getter,
                    target_lang=target_lang,
                    proofread_only=proofread_only,
                    chunk_auditor_fn=chunk_auditor_fn,
                )
                action = decide_stage_gate_action(gate["critical_chunks"], retries_done=retries_used, max_retries=max_retries)
        finally:
            if restore_recipe_fn is not None:
                restore_recipe_fn(saved_recipe_token)

        dur = time.time() - t0
        executed.append(sid)

        if action == "stop":
            bad_chunks = gate["critical_chunks"]
            flat_reasons: list[str] = []
            for c_id in bad_chunks[:3]:
                r_list = gate["reasons"].get(c_id) or []
                if r_list:
                    flat_reasons.append(f"#{c_id}: {r_list[0]}")
            reason_summary = "; ".join(flat_reasons) or f"błędy krytyczne w paczkach {bad_chunks}"
            res_line = format_stage_result_line(
                score=gate["score"],
                grade=gate["grade"],
                retries=retries_used,
                duration_sec=dur,
                notes=f"STOP — krytyczne paczki: {bad_chunks} ({reason_summary})",
            )
            update_stage_status(
                plan,
                sid,
                "!",
                result_line=res_line,
                md_path=md_path,
                json_path=json_path,
                extra_fields={
                    "score": gate["score"],
                    "grade": gate["grade"],
                    "retries": retries_used,
                    "duration_sec": round(dur, 2),
                    "critical_chunks": bad_chunks,
                    "checkpoint_chunks": checkpoint["chunks"],
                },
            )
            print("@@PLAN_UPDATE:" + json.dumps({"stage_id": sid, "status": "!", "score": gate["score"], "plan_md": md_path}, ensure_ascii=False) + "@@", flush=True)
            print(f"🛑 [Autopilot STOP | Etap {sid}] {res_line}", flush=True)
            rep_path = ""
            if backup_dir:
                rep_path = write_plan_report_md(plan, os.path.join(backup_dir, "plan_ksiazki_raport.md"), book_backup_dir=backup_dir)
            if notify_fn is not None:
                notify_fn(
                    category="utknelo",
                    book_name=book_name or str(plan.get("book_title") or "Książka"),
                    lang_upper=lang_upper,
                    stage_id=sid,
                    reason=reason_summary,
                    report_path=rep_path,
                    log_path=log_path,
                )
            return {
                "ok": False,
                "stopped": True,
                "paused": False,
                "stopped_stage": sid,
                "critical_chunks": bad_chunks,
                "reason": reason_summary,
                "executed_stages": executed,
            }

        warn_note = f"ostrzeżenia: {len(gate['warning_chunks'])}" if gate["warning_chunks"] else "czysto"
        res_line = format_stage_result_line(
            score=gate["score"],
            grade=gate["grade"],
            retries=retries_used,
            duration_sec=dur,
            notes=warn_note,
        )
        update_stage_status(
            plan,
            sid,
            "x",
            result_line=res_line,
            md_path=md_path,
            json_path=json_path,
            extra_fields={
                "score": gate["score"],
                "grade": gate["grade"],
                "retries": retries_used,
                "duration_sec": round(dur, 2),
                "critical_chunks": [],
            },
        )
        print("@@PLAN_UPDATE:" + json.dumps({"stage_id": sid, "status": "x", "score": gate["score"], "plan_md": md_path}, ensure_ascii=False) + "@@", flush=True)
        print(f"✅ [Reżyser | Etap {sid}] {res_line}", flush=True)

        has_more_stages = idx_s + 1 < len(tr_stages)
        if not autopilot and has_more_stages:
            cont = wait_for_manual_stage_continue(
                stage_id=sid,
                pause_dir=pause_dir or backup_dir,
                md_path=md_path,
                manual_confirm_fn=manual_confirm_fn,
            )
            if not cont:
                print(f"⏸️ Zatrzymano po etapie {sid} na życzenie użytkownika (tryb ręczny).", flush=True)
                return {
                    "ok": True,
                    "stopped": False,
                    "paused": True,
                    "paused_after_stage": sid,
                    "executed_stages": executed,
                }

    return {"ok": True, "stopped": False, "paused": False, "executed_stages": executed}


def generate_plan_report_md(plan: dict[str, Any], book_backup_dir: str = "") -> str:
    """Build final plan_ksiazki_raport.md with per-stage table, book average & --reset-bad commands for stages < 60 (4C)."""
    title = str(plan.get("book_title") or "Książka").strip()
    stages = list(plan.get("stages") or [])

    scored_vals = [int(st["score"]) for st in stages if isinstance(st.get("score"), (int, float))]
    avg_score = int(round(sum(scored_vals) / len(scored_vals))) if scored_vals else 100
    total_retries = sum(int(st.get("retries") or 0) for st in stages)
    total_dur = sum(float(st.get("duration_sec") or 0.0) for st in stages)

    lines: list[str] = [
        f"# Raport wykonania planu książki: {title}",
        "",
        f"- **Średnia ocena książki:** **{avg_score}/100**",
        f"- **Łączna liczba ponowień etapów:** {total_retries}",
        f"- **Łączny czas etapów tłumaczenia:** {_fmt_duration(total_dur)}",
        "",
        "## Tabela etapów",
        "",
        "| Etap | Status | Zakres | Ocena | Ponowienia | Czas | Uwagi |",
        "|---|---|---|---|---|---|---|",
    ]

    low_stages: list[dict[str, Any]] = []
    status_icons = {"x": "✅ [x]", ">": "▶️ [>]", "!": "❌ [!]", " ": "⏳ [ ]"}

    for st in stages:
        sid = str(st.get("id") or "?")
        raw_st = str(st.get("status") or " ")
        st_ico = "⏭️ pominięty" if st.get("skipped") else status_icons.get(raw_st, f"[{raw_st}]")
        scope = str(st.get("scope_text") or "—").replace("|", "·")
        sc_val = st.get("score")
        st_grade = str(st.get("grade") or "").strip()
        if isinstance(sc_val, (int, float)):
            sc_txt = f"{int(sc_val)}/100 ({st_grade})" if st_grade else f"{int(sc_val)}/100"
        else:
            sc_txt = "—"
        retries = int(st.get("retries") or 0)
        dur_txt = _fmt_duration(float(st.get("duration_sec") or 0.0)) if st.get("duration_sec") else "—"
        notes = str(st.get("result_line") or "—").replace("|", "·")
        lines.append(f"| **{sid}** ({st.get('title', '')}) | {st_ico} | {scope} | {sc_txt} | {retries} | {dur_txt} | {notes} |")

        if (isinstance(sc_val, (int, float)) and int(sc_val) < 60) or raw_st == "!":
            low_stages.append(st)

    lines.extend(["", "## Etapy poniżej 60 pkt do poprawy", ""])
    if not low_stages:
        lines.append("Brak etapów wymagających poprawy (wszystkie ocenione etapy uzyskały ≥ 60/100 pkt).")
    else:
        target_dir = book_backup_dir or "<sciezka_do_backupu_ksiazki>"
        lines.append(f"Ogólna komenda naprawy krytycznych paczek całej książki (`--reset-bad`):")
        lines.append(f"```powershell\npython analiza_backup.py \"{target_dir}\" --reset-bad\n```")
        lines.append("")
        for st in low_stages:
            sid = str(st.get("id") or "?")
            sc_val = st.get("score")
            sc_lbl = f"{int(sc_val)}/100" if isinstance(sc_val, (int, float)) else "STOP [!]"
            c_list = [int(c) for c in (st.get("chunks") or []) if str(c).isdigit()]
            bad_c = [int(c) for c in (st.get("critical_chunks") or []) if str(c).isdigit()] or c_list
            csv_chunks = ",".join(str(c) for c in bad_c)
            lines.append(f"- **Etap {sid}** ({st.get('title', '')}) — ocena: **{sc_lbl}**, paczki do resetu: `{csv_chunks or 'brak'}`:")
            if csv_chunks:
                lines.append(
                    f"  `python analiza_backup.py \"{target_dir}\" --reset-bad` "
                    f"lub dokładnie ten etap: `python analiza_backup.py \"{target_dir}\" --reset-chunks {csv_chunks}`"
                )

    lines.append("")
    return "\n".join(lines)


def write_plan_report_md(plan: dict[str, Any], path: str, book_backup_dir: str = "") -> str:
    """Atomically write plan_ksiazki_raport.md."""
    _atomic_write_text(path, generate_plan_report_md(plan, book_backup_dir=book_backup_dir))
    return path
