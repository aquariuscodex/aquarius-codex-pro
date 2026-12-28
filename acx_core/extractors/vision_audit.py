"""Vision 0.5 book audit (~20 sample pages) and Vision page-image formula transcription with loop guards."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import difflib
import io
import json
import logging
import os
import re
from typing import Any, Callable

from bs4 import BeautifulSoup

from acx_core.extractors.media_extractor import _NON_VISION_ENGINES, _is_likely_vision_engine
from acx_core.extractors.page_scan import (
    layout_hash_distance,
    load_page_audit_json,
    save_page_audit_json,
    scan_all_pages,
)
from acx_core.llm.client import safe_chat_completion
from acx_core.logger import emit_progress

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

_FORMULA_VISION_CHAIN: list[dict] = []

_AUDIT_PROFILE_VERSION = 1
_AUDIT_KINDS = ("fiction", "nonfiction", "scientific", "manual")
_AUDIT_PAGE_TYPES = ("cover", "title", "imprint", "toc", "body", "index", "notes", "bibliography", "blank", "other")
_AUDIT_KIND_PL = {
    "fiction": "beletrystyka",
    "nonfiction": "literatura faktu / poradnik",
    "scientific": "naukowa / techniczna",
    "manual": "instrukcja / podręcznik praktyczny",
    "unknown": "nieokreślony",
}

STAGE_TOOL_KEYS = (
    "vision_direct_latex",
    "docling_ocr",
    "pdf_script_restore",
    "careful_filters",
    "vector_crop",
    "aiocr_labels",
    "skip_dense_charts",
)


def compute_tools_matrix(
    *,
    span_pages: int,
    formulas_pages: int = 0,
    tables_pages: int = 0,
    figures: int = 0,
    scanned_pages: int = 0,
    lists_pages: int = 0,
    regime: str = "plain_text",
    book_kind: str = "unknown",
    scientific: bool = False,
    careful_filters: bool = False,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Decide which pipeline tools to activate (ON) and extinguish (OFF) for a page span or stage."""
    n_pages = max(1, int(span_pages or 1))
    f_cnt = max(0, int(formulas_pages or 0))
    t_cnt = max(0, int(tables_pages or 0))
    fig_cnt = max(0, int(figures or 0))
    sc_cnt = max(0, int(scanned_pages or 0))
    lst_cnt = max(0, int(lists_pages or 0))

    f_ratio = f_cnt / n_pages
    t_ratio = t_cnt / n_pages
    sc_ratio = sc_cnt / n_pages
    reg = (regime or "plain_text").strip().lower()
    bkind = (book_kind or "unknown").strip().lower()

    # >=50% pages with formulas -> direct Vision + LaTeX transcription, extinguishing slow Docling formula_enrichment
    vision_direct_latex = bool(f_ratio >= 0.50)
    docling_ocr = bool(sc_ratio >= 0.50 and not vision_direct_latex)
    sci_on = bool(scientific or vision_direct_latex or f_ratio >= 0.25 or (reg == "formulas_tables" and f_cnt > 0))
    pdf_script_restore = bool((sci_on or f_cnt > 0 or t_cnt > 0) and sc_ratio < 0.80)
    careful_on = bool(
        careful_filters
        or sci_on
        or f_cnt > 0
        or t_cnt > 0
        or t_ratio >= 0.20
        or (lst_cnt / n_pages) >= 0.35
        or bkind in ("scientific", "manual")
    )
    vector_crop = bool(sc_ratio < 0.70 and (fig_cnt > 0 or f_cnt > 0 or bkind == "scientific"))
    aiocr_labels = bool(fig_cnt > 0 and sc_ratio < 0.85)
    skip_dense_charts = True

    if reg in ("index", "bibliography", "notes") or (sc_ratio >= 0.50 and bkind in ("nonfiction", "unknown") and f_cnt == 0):
        qg_profile = "catalog_citations"
    elif sci_on or f_cnt > 0:
        qg_profile = "scientific_calc"
    elif t_cnt > 0 or bkind == "manual":
        qg_profile = "manual_steps"
    else:
        qg_profile = "prose"

    flags: dict[str, bool] = {
        "vision_direct_latex": vision_direct_latex,
        "docling_ocr": docling_ocr,
        "pdf_script_restore": pdf_script_restore,
        "careful_filters": careful_on,
        "vector_crop": vector_crop,
        "aiocr_labels": aiocr_labels,
        "skip_dense_charts": skip_dense_charts,
    }
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if k in flags and isinstance(v, bool):
                flags[k] = v
            elif k == "qg_profile" and str(v).strip() in ("prose", "scientific_calc", "manual_steps", "catalog_citations"):
                qg_profile = str(v).strip()

    tools_on = [k for k in STAGE_TOOL_KEYS if flags.get(k)]
    tools_off = [k for k in STAGE_TOOL_KEYS if not flags.get(k)]
    if flags["vision_direct_latex"]:
        tools_off.insert(0, "docling_formula_enrichment")

    return {
        **flags,
        "docling_formula_enrichment": bool(sci_on and not flags["vision_direct_latex"]),
        "qg_profile": qg_profile,
        "tools_on": tools_on,
        "tools_off": tools_off,
    }

_AUDIT_PROMPT = (
    "You are auditing a book before machine translation. You see several of its pages.\n"
    "Answer in plain text lines only. Do NOT use JSON, lists or code blocks, no explanations. For EACH page write one line:\n"
    "P<page>|<type>|<formulas 0/1>|<tables 0/1>|<number of pictures>|<captions 0/1>|<columns 1/2>|<numbered lists 0/1>\n"
    "type is one of: cover, title, imprint, toc, body, index, notes, bibliography, blank, other.\n"
    "After the page lines write two lines:\n"
    "KIND|fiction or nonfiction or scientific or manual\n"
    "NUMBERING|word or digits or none\n"
    "Example:\nP1|cover|0|0|1|0|1|0\nP2|toc|0|0|0|0|1|0\nKIND|nonfiction\nNUMBERING|digits\n"
    "Definitions: cover = book cover artwork; imprint = copyright/publisher page; toc = table of contents; "
    "formulas = mathematical/chemical formulas (not just numbers); scientific = mathematics, physics, chemistry, "
    "engineering textbook; manual = instructions, procedures, field manual, how-to with numbered steps; "
    "NUMBERING = how chapters are numbered in headings or the table of contents: word = 'Chapter IX', 'Part II', "
    "'I. Title'; digits = '1.', '2.'; none = no numbers."
)
_AUDIT_ANY_RE = re.compile(r"\bP\s*(\d{1,4})\s*\|\s*([A-Za-z]+)((?:\s*\|\s*\d+){0,6})")
_AUDIT_LINE_RE = re.compile(r"^\W*P\s*(\d{1,4})\s*[|;:,]\s*([a-z]+)\s*(?:[|;:,]\s*(.*))?$", re.I)

_LOST_FORMULA_RE = re.compile(
    r"<!--\s*formula-not-decoded\s*-->|\[\s*(?:formula|wzór|formuła)\s*\]|"
    r"(?:formula|formuła|formule|formel|fórmula|wz[oó]r|формула)[\s-]+(?:not|nie|no|non|nicht|não|не)[\s-]+"
    r"(?:(?:jest|została|został|został[ao]?|est|ist|é)[\s-]+)?"
    r"(?:decoded|de-?coded|dekodowan\w*|zdekodowan\w*|odkodowan\w*|rozkodowan\w*|decodificad\w*|décodée?s?|"
    r"decodificat\w*|dekodiert\w*|декодирован\w*)",
    flags=re.IGNORECASE,
)

_VISION_MD_CACHE: dict[tuple, str] = {}
_ZW_SIG_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


def _audit_sample_pages(total: int) -> list[int]:
    if total <= 0:
        return []
    pages = list(range(1, min(8, total) + 1))
    body_from, body_to = 9, max(9, total - 3)
    if body_to > body_from:
        k = 10
        for i in range(k):
            pages.append(body_from + round(i * (body_to - body_from) / max(1, k - 1)))
    pages += list(range(max(1, total - 2), total + 1))
    return sorted({pg for pg in pages if 1 <= pg <= total})


def _audit_render_pages(pdf_path: str, pages: list[int], max_side: int = 900) -> dict[int, tuple[str, int]]:
    out: dict[int, tuple[str, int]] = {}
    if pdfium is None:
        return out
    try:
        doc = pdfium.PdfDocument(pdf_path)
    except Exception:
        return out
    try:
        for pg in pages:
            try:
                page = doc[pg - 1]
                pil = page.render(scale=1.3).to_pil().convert("RGB")
                pil.thumbnail((max_side, max_side))
                buf = io.BytesIO()
                pil.save(buf, format="JPEG", quality=70)
                txt_len = len(re.sub(r"\s+", " ", (page.get_textpage().get_text_range() or "")).strip())
                out[pg] = ("data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), txt_len)
            except Exception:
                continue
    finally:
        try:
            doc.close()
        except Exception:
            logger.debug("Closing pdfium document failed", exc_info=True)
    return out


def _audit_parse(raw: str) -> dict | None:
    raw = re.sub(r"<(?:think|thought)>.*?(?:</(?:think|thought)>|$)", "", raw or "", flags=re.DOTALL | re.IGNORECASE)
    raw = raw.replace("```", "\n")
    pages: list[dict] = []
    seen_p: set[int] = set()
    for m in _AUDIT_ANY_RE.finditer(raw):
        pg = int(m.group(1))
        if pg in seen_p:
            continue
        seen_p.add(pg)
        vals = re.findall(r"\d+", m.group(3) or "")

        def _iv(k: int, default: int = 0) -> int:
            try:
                return int(vals[k])
            except Exception:
                return default

        pages.append({
            "p": pg, "type": m.group(2).lower(), "formulas": _iv(0) == 1,
            "tables": _iv(1) == 1, "figures": _iv(2), "captions": _iv(3) == 1,
            "columns": _iv(4, 1) or 1, "numbered_lists": _iv(5) == 1,
        })
    mk = re.search(r"KIND\W{0,4}\|?\W{0,3}(fiction|nonfiction|non-fiction|scientific|manual)", raw, re.I)
    kind = mk.group(1).lower().replace("-", "") if mk else ""
    mn = re.search(r"NUMBERING\W{0,4}\|?\W{0,3}(word|digits|none)", raw, re.I)
    numbering = mn.group(1).lower() if mn else ""
    if not pages:
        mt = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if mt:
            try:
                data = json.loads(mt.group(0))
                if isinstance(data, dict) and isinstance(data.get("pages"), list) and data["pages"]:
                    return data
            except Exception:
                logger.debug("Parsing audit JSON failed", exc_info=True)
        return None
    return {"pages": pages, "kind": kind, "chapter_numbering": numbering}


def _audit_call_batch(chain: list[dict], items: list[tuple[int, str]]) -> dict | None:
    content = [{"type": "text", "text": _AUDIT_PROMPT + "\nPages in this batch: " + ", ".join(str(p) for p, _ in items)}]
    for p_num, uri in items:
        content.append({"type": "text", "text": f"Page {p_num}:"})
        content.append({"type": "image_url", "image_url": {"url": uri}})
    for eng in chain:
        u, k, m = eng["api_url"], eng["api_key"], eng["model_id"]
        if (u.rstrip("/").lower(), m.lower()) in _NON_VISION_ENGINES:
            continue
        is_local = u.lower().startswith("http://")
        payload = {"model": m, "messages": [{"role": "user", "content": content}], "max_tokens": 2500, "temperature": 0.0}
        try:
            raw = safe_chat_completion(
                u, k, payload,
                idle_timeout=180 if is_local else 90,
                total_timeout=420 if is_local else 180,
                max_retries=1, use_stream=False, apply_controls=True, apply_temperature=False,
            ) or ""
        except Exception as e:
            low_e = str(e).lower()
            if any(tok in low_e for tok in ("image", "vision", "multimodal", "content must be a string", "unsupported",
                                            "content.type", '"1210"', "404", "model_not_found", "does not exist")):
                _NON_VISION_ENGINES.add((u.rstrip("/").lower(), m.lower()))
            print(f"   ↪ Audyt: {m} — błąd: {str(e)[:90]}", flush=True)
            continue
        data = _audit_parse(raw)
        if data:
            data["_engine"] = m
            return data
        print(f"   ↪ Audyt: {m} — odpowiedź bez danych stron ({len(raw)} zn.: {re.sub(chr(10), ' ', raw)[:80]!r})", flush=True)
    return None


def vision_book_audit(
    pdf_path: str,
    total_pages: int,
    vision_chain: list[dict],
    audit_file: str = "",
    progress: dict | None = None,
    progress_file: str = "",
    save_progress_fn: Callable | None = None,
    mode: str = "",
    call_batch_fn: Callable | None = None,
) -> dict:
    """Audit book pages with Vision: 'full' mode (all pages via mosaic sheets + contradiction check + ranges)
    or 'fast' mode (~21 sampled pages)."""
    from acx_core import runtime

    resolved_mode = (mode or getattr(runtime, "VISION_AUDIT_MODE", "full") or "full").strip().lower()
    if resolved_mode not in ("full", "fast"):
        resolved_mode = "full"

    chain = [e for e in (vision_chain or []) if _is_likely_vision_engine(e)]
    if (not chain and call_batch_fn is None) or not pdf_path.lower().endswith(".pdf"):
        return {}

    if resolved_mode == "fast":
        return _vision_book_audit_fast(
            pdf_path=pdf_path,
            total_pages=total_pages,
            chain=chain,
            audit_file=audit_file,
            call_batch_fn=call_batch_fn,
        )

    return _vision_book_audit_full(
        pdf_path=pdf_path,
        total_pages=total_pages,
        chain=chain,
        audit_file=audit_file,
        progress=progress,
        progress_file=progress_file,
        save_progress_fn=save_progress_fn,
        call_batch_fn=call_batch_fn,
    )


def _vision_book_audit_fast(
    pdf_path: str,
    total_pages: int,
    chain: list[dict],
    audit_file: str = "",
    call_batch_fn: Callable | None = None,
) -> dict:
    batch_caller = call_batch_fn or _audit_call_batch
    pages = _audit_sample_pages(total_pages)
    rendered = _audit_render_pages(pdf_path, pages, max_side=768)
    if not rendered:
        return {}
    page_info: dict[int, dict] = {}
    kinds: list[str] = []
    numbering: list[str] = []
    notes: list[str] = []
    engine = ""
    order = sorted(rendered)
    step = 2 if (chain and (chain[0].get("api_url") or "").lower().startswith("http://")) else 4
    for i in range(0, len(order), step):
        batch = [(pg, rendered[pg][0]) for pg in order[i:i + step]]
        data = batch_caller(chain, batch)
        if not data:
            continue
        engine = engine or data.get("_engine", "")
        for it in data.get("pages") or []:
            try:
                pg = int(it.get("p"))
            except Exception:
                continue
            if pg in rendered:
                page_info[pg] = it
        k = str(data.get("kind") or "").strip().lower()
        if k in _AUDIT_KINDS:
            kinds.append(k)
        cn = str(data.get("chapter_numbering") or "").strip().lower()
        if cn in ("word", "digits", "none"):
            numbering.append(cn)
        if data.get("notes"):
            notes.append(str(data["notes"])[:200])
    if not page_info:
        return {}

    scan_stub = [
        {
            "page": pg,
            "char_count": rendered.get(pg, ("", 100))[1],
            "image_count": int((page_info.get(pg) or {}).get("figures") or 0),
            "image_area_share": 0.8 if rendered.get(pg, ("", 100))[1] < 40 else 0.0,
            "vector_count": 0,
            "is_scan": rendered.get(pg, ("", 100))[1] < 40 and pg > 1,
            "text_density": 10.0,
            "layout_hash": "0000000000000000",
            "formula_char_count": 2 if (page_info.get(pg) or {}).get("formulas") else 0,
            "has_formula_chars": bool((page_info.get(pg) or {}).get("formulas")),
            "table_count": 1 if (page_info.get(pg) or {}).get("tables") else 0,
        }
        for pg in sorted(page_info)
    ]
    prof = build_book_profile_from_audit(
        total_pages=total_pages,
        scan_pages=scan_stub,
        vision_pages=page_info,
        kinds=kinds,
        numbering=numbering,
        notes=notes,
        engine=engine,
        audit_mode="fast",
    )
    if audit_file:
        ad = load_page_audit_json(audit_file)
        for pg, info in page_info.items():
            ad.setdefault("vision", {})[str(pg)] = info
        ad["zakresy"] = prof.get("zakresy") or []
        save_page_audit_json(audit_file, ad)
    return prof


def is_complex_scan_page(scan_entry: dict) -> bool:
    """True when page has images, formulas, dense vectors, tables, scan, or front-matter pages 1..4."""
    pg = int(scan_entry.get("page") or 0)
    if 1 <= pg <= 4:
        return True
    if scan_entry.get("is_scan"):
        return True
    if int(scan_entry.get("image_count") or 0) > 0 or float(scan_entry.get("image_area_share") or 0.0) >= 0.06:
        return True
    if bool(scan_entry.get("has_formula_chars")) or int(scan_entry.get("formula_char_count") or 0) >= 2:
        return True
    if int(scan_entry.get("table_count") or 0) > 0:
        return True
    if int(scan_entry.get("vector_count") or 0) >= 18:
        return True
    return False


def plan_audit_sheets(
    scan_pages: list[dict],
    done_pages: set[int] | None = None,
    text_per_sheet: int = 8,
    complex_per_sheet: int = 2,
    max_hash_dist: int = 22,
) -> list[dict]:
    """Group unaudited pages into mosaic sheets:
    - plain-text pages of similar layout_hash: 6-8 per sheet (4 cols)
    - complex pages (images/formulas/tables/scans/front-matter): 2 per sheet at higher resolution (2 cols)
    """
    done = done_pages or set()
    text_cap = max(6, min(8, int(text_per_sheet or 8)))
    comp_cap = max(1, min(2, int(complex_per_sheet or 2)))

    complex_pages: list[int] = []
    plain_entries: list[dict] = []
    for entry in sorted(scan_pages, key=lambda x: int(x.get("page") or 0)):
        pg = int(entry.get("page") or 0)
        if pg <= 0 or pg in done:
            continue
        if is_complex_scan_page(entry):
            complex_pages.append(pg)
        else:
            plain_entries.append(entry)

    sheets: list[dict] = []
    for i in range(0, len(complex_pages), comp_cap):
        chunk = complex_pages[i:i + comp_cap]
        sheets.append({
            "pages": chunk,
            "mode": "complex",
            "cols": min(2, len(chunk)),
            "tile_side": 880,
        })

    # Cluster plain-text pages by similar layout_hash while preserving page locality
    plain_buckets: list[list[dict]] = []
    for entry in plain_entries:
        h = str(entry.get("layout_hash") or "0000000000000000")
        placed = False
        for bucket in plain_buckets:
            if len(bucket) >= text_cap:
                continue
            ref_h = str(bucket[0].get("layout_hash") or "0000000000000000")
            if layout_hash_distance(h, ref_h) <= max_hash_dist:
                bucket.append(entry)
                placed = True
                break
        if not placed:
            plain_buckets.append([entry])

    # Merge tiny leftover plain buckets (< 4 pages) together so we do not waste Vision calls on 1-page text sheets
    full_buckets: list[list[int]] = []
    small_tail: list[int] = []
    for bucket in plain_buckets:
        pgs = [int(e["page"]) for e in bucket]
        if len(pgs) >= 6:
            full_buckets.append(pgs)
        else:
            small_tail.extend(pgs)
            while len(small_tail) >= text_cap:
                full_buckets.append(sorted(small_tail[:text_cap]))
                small_tail = small_tail[text_cap:]
    if small_tail:
        full_buckets.append(sorted(small_tail))

    for pgs in full_buckets:
        sheets.append({
            "pages": pgs,
            "mode": "text",
            "cols": min(4, max(1, len(pgs))),
            "tile_side": 480,
        })

    sheets.sort(key=lambda s: s["pages"][0] if s["pages"] else 0)
    return sheets


def estimate_full_audit_time(
    sheets: list[dict],
    is_local: bool = False,
    avg_sheet_sec: float | None = None,
) -> dict:
    """Estimate duration of full Vision mosaic audit before start."""
    sec_per_sheet = avg_sheet_sec if avg_sheet_sec is not None else (9.0 if is_local else 3.5)
    total_sheets = len(sheets)
    total_pages = sum(len(s.get("pages") or []) for s in sheets)
    est_sec = int(round(total_sheets * sec_per_sheet))
    if est_sec < 60:
        human = f"ok. {max(1, est_sec)} s ({total_sheets} arkuszy Vision)"
    else:
        mins = max(1, int(round(est_sec / 60.0)))
        human = f"ok. {mins} min ({total_sheets} arkuszy Vision)"
    return {
        "sheets": total_sheets,
        "pages": total_pages,
        "seconds": est_sec,
        "summary": human,
    }


def render_audit_sheet_uri(pdf_path: str, sheet: dict, doc=None) -> str:
    """Render a numbered mosaic sheet image (JPEG base64 data URI) for a list of page numbers."""
    if pdfium is None:
        return ""
    from PIL import Image, ImageDraw

    pages = [int(p) for p in (sheet.get("pages") or []) if int(p) > 0]
    if not pages:
        return ""
    is_complex = sheet.get("mode") == "complex"
    tile_side = int(sheet.get("tile_side") or (880 if is_complex else 480))
    cols = max(1, int(sheet.get("cols") or (2 if is_complex else 4)))
    scale = 1.65 if is_complex else 0.95
    header_h = 28
    pad = 10

    own_doc = False
    if doc is None:
        try:
            doc = pdfium.PdfDocument(pdf_path)
            own_doc = True
        except Exception:
            return ""

    tiles: list[tuple[int, Any]] = []
    try:
        for pg in pages:
            if pg - 1 >= len(doc):
                continue
            try:
                pil = doc[pg - 1].render(scale=scale).to_pil().convert("RGB")
                pil.thumbnail((tile_side, tile_side))
                tiles.append((pg, pil))
            except Exception:
                continue
    finally:
        if own_doc:
            try:
                doc.close()
            except Exception:
                pass

    if not tiles:
        return ""

    cell_w = max(im.width for _, im in tiles) + 4
    cell_h = max(im.height for _, im in tiles) + header_h + 4
    rows = (len(tiles) + cols - 1) // cols
    canvas_w = pad + cols * (cell_w + pad)
    canvas_h = pad + rows * (cell_h + pad)

    canvas = Image.new("RGB", (canvas_w, canvas_h), (226, 232, 240))
    draw = ImageDraw.Draw(canvas)

    for idx, (pg, im) in enumerate(tiles):
        r = idx // cols
        c = idx % cols
        x0 = pad + c * (cell_w + pad)
        y0 = pad + r * (cell_h + pad)
        draw.rectangle([x0, y0, x0 + cell_w, y0 + cell_h], fill=(255, 255, 255), outline=(51, 65, 85), width=2)
        draw.rectangle([x0, y0, x0 + cell_w, y0 + header_h], fill=(15, 23, 42))
        draw.text((x0 + 8, y0 + 6), f"PAGE P{pg}", fill=(255, 255, 255))
        img_x = x0 + (cell_w - im.width) // 2
        img_y = y0 + header_h + 2
        canvas.paste(im, (img_x, img_y))

    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=80 if is_complex else 72)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


_AUDIT_FAILS: dict[tuple[str, str], int] = {}
_AUDIT_MAX_FAILS = 3
_AUDIT_FATAL = ("unexpected endpoint", "10061", "refused", "failed to establish", "401", "402", "403")


def _audit_engine_key(eng: dict) -> tuple[str, str]:
    return str(eng.get("api_url") or "").rstrip("/").lower(), str(eng.get("model_id") or "").lower()


def _audit_chain_usable(chain: list[dict]) -> bool:
    """False, gdy żaden silnik nie ma szans: bez tego 33 arkusze kończyły się 33 razy tym samym błędem."""
    return any(_audit_engine_key(e) not in _NON_VISION_ENGINES and _AUDIT_FAILS.get(_audit_engine_key(e), 0) < _AUDIT_MAX_FAILS for e in chain or [])


def _audit_call_sheet(chain: list[dict], pages: list[int], sheet_uri: str) -> dict | None:
    """Call Vision chain with a single mosaic sheet containing numbered tiles P<page>."""
    pages_csv = ", ".join(f"P{p}" for p in pages)
    prompt_text = (
        _AUDIT_PROMPT
        + f"\nThis image is a mosaic grid of {len(pages)} numbered book page tiles ({pages_csv}). "
        "Each tile has a dark top bar labeled 'PAGE P<number>'. "
        f"Write exactly one P<page>|... line for EVERY tile shown: {', '.join(str(p) for p in pages)}."
    )
    content = [
        {"type": "text", "text": prompt_text},
        {"type": "image_url", "image_url": {"url": sheet_uri}},
    ]
    for eng in chain:
        u, k, m = eng["api_url"], eng["api_key"], eng["model_id"]
        ek = _audit_engine_key(eng)
        if ek in _NON_VISION_ENGINES or _AUDIT_FAILS.get(ek, 0) >= _AUDIT_MAX_FAILS:
            continue
        is_local = u.lower().startswith("http://")
        payload = {"model": m, "messages": [{"role": "user", "content": content}], "max_tokens": 2500, "temperature": 0.0}
        try:
            raw = safe_chat_completion(
                u, k, payload,
                idle_timeout=180 if is_local else 90,
                total_timeout=420 if is_local else 180,
                max_retries=1, use_stream=False, apply_controls=True, apply_temperature=False,
            ) or ""
        except Exception as exc:
            low_e = str(exc).lower()
            if any(tok in low_e for tok in ("image", "vision", "multimodal", "content must be a string", "unsupported",
                                            "content.type", '"1210"', "404", "model_not_found", "does not exist")):
                _NON_VISION_ENGINES.add((u.rstrip("/").lower(), m.lower()))
            _AUDIT_FAILS[ek] = _AUDIT_MAX_FAILS if any(t in low_e for t in _AUDIT_FATAL) else _AUDIT_FAILS.get(ek, 0) + 1
            print(f"   ↪ Audyt (arkusz): {m} — błąd: {str(exc)[:90]}", flush=True)
            if _AUDIT_FAILS[ek] >= _AUDIT_MAX_FAILS:
                print(f"   ⛔ {m} nie działa pod adresem {u} — pomijam go do końca audytu. Sprawdź adres i model w ustawieniach.", flush=True)
            continue
        data = _audit_parse(raw)
        if data:
            _AUDIT_FAILS.pop(ek, None)
            data["_engine"] = m
            return data
    return None


def find_audit_contradictions(scan_pages: list[dict], vision_pages: dict[int, dict]) -> list[dict]:
    """Compare fast scan (2A) vs Vision results (2B) without AI to select pages needing single high-res re-read (2C)."""
    contradictions: list[dict] = []
    for scan in sorted(scan_pages, key=lambda s: int(s.get("page") or 0)):
        pg = int(scan.get("page") or 0)
        if pg <= 0:
            continue
        vis = vision_pages.get(pg)
        if not isinstance(vis, dict):
            contradictions.append({"page": pg, "reasons": ["missing_vision"]})
            continue

        reasons: list[str] = []
        v_type = str(vis.get("type") or "").strip().lower()
        v_figs = int(vis.get("figures") or 0)
        v_formulas = bool(vis.get("formulas"))

        img_share = float(scan.get("image_area_share") or 0.0)
        char_count = int(scan.get("char_count") or 0)
        is_scan = bool(scan.get("is_scan"))
        has_f_chars = bool(scan.get("has_formula_chars")) or int(scan.get("formula_char_count") or 0) >= 3

        # 1. Vision says 0 pictures, while non-scan page has an image covering > 10% of page area
        if v_figs == 0 and img_share > 0.10 and not is_scan and v_type not in ("cover", "blank"):
            reasons.append("image_over_10pct_but_vision_0_figures")

        # 2. Vision says 'body', while page has neither text nor scan/image
        if v_type == "body" and char_count < 20 and not is_scan and img_share < 0.10:
            reasons.append("vision_body_on_empty_page")

        # 3. Text layer has clear formula symbols, while Vision says 0 formulas
        if has_f_chars and not v_formulas and v_type in ("body", "notes", "other", ""):
            reasons.append("formula_chars_in_text_but_vision_0_formulas")

        # 4. Page is a full-page scan, while Vision classified it as 'blank'
        if is_scan and v_type == "blank":
            reasons.append("scanned_page_marked_blank")

        if reasons:
            contradictions.append({"page": pg, "reasons": reasons})
    return contradictions


def build_homogeneous_ranges(scan_pages: list[dict], vision_pages: dict[int, dict]) -> list[dict]:
    """Segment the book into homogeneous page ranges based on page types, formula/table/image density, columns & scans (2D)."""
    if not scan_pages:
        return []
    ordered_scans = sorted(scan_pages, key=lambda s: int(s.get("page") or 0))
    total = len(ordered_scans)

    page_rows: list[dict] = []
    for idx, sc in enumerate(ordered_scans):
        pg = int(sc.get("page") or (idx + 1))
        vis = vision_pages.get(pg) or {}
        ptype = str(vis.get("type") or "").strip().lower()
        if ptype not in _AUDIT_PAGE_TYPES:
            if pg == 1 and (sc.get("is_scan") or float(sc.get("image_area_share") or 0) > 0.5):
                ptype = "cover"
            elif int(sc.get("char_count") or 0) < 15 and not sc.get("is_scan") and float(sc.get("image_area_share") or 0) < 0.05:
                ptype = "blank"
            else:
                ptype = "body"
        has_form = bool(vis.get("formulas")) or bool(sc.get("has_formula_chars"))
        has_tab = bool(vis.get("tables")) or int(sc.get("table_count") or 0) > 0
        figs = max(int(vis.get("figures") or 0), 1 if (not sc.get("is_scan") and float(sc.get("image_area_share") or 0) > 0.10) else 0)
        cols = int(vis.get("columns") or 1) or 1
        lists = bool(vis.get("numbered_lists"))
        is_scan = bool(sc.get("is_scan"))
        page_rows.append({
            "page": pg,
            "type": ptype,
            "formulas": has_form,
            "tables": has_tab,
            "figures": figs,
            "columns": cols,
            "numbered_lists": lists,
            "is_scan": is_scan,
        })

    # Determine page regimes with local density smoothing for body pages
    regimes: list[str] = []
    front_cutoff = min(total, max(8, int(total * 0.12)))
    in_leading_front = True
    for i, row in enumerate(page_rows):
        pt = row["type"]
        if in_leading_front and i < front_cutoff and pt in ("cover", "title", "imprint", "toc", "blank"):
            regimes.append("front_matter")
            continue
        if pt in ("body", "index", "bibliography", "notes"):
            in_leading_front = False

        if pt == "toc" and i < front_cutoff:
            regimes.append("front_matter")
        elif pt == "index":
            regimes.append("index")
        elif pt == "bibliography":
            regimes.append("bibliography")
        elif pt == "notes":
            regimes.append("notes")
        else:
            w_lo = max(0, i - 3)
            w_hi = min(total, i + 4)
            win = [r for r in page_rows[w_lo:w_hi] if r["type"] not in ("cover", "title", "imprint", "toc", "index", "bibliography")]
            w_len = max(1, len(win))
            ft_rate = sum(1 for r in win if r["formulas"] or r["tables"]) / w_len
            fig_rate = sum(1 for r in win if r["figures"] > 0) / w_len
            scan_rate = sum(1 for r in win if r["is_scan"]) / w_len
            col2_rate = sum(1 for r in win if r["columns"] == 2) / w_len

            if scan_rate >= 0.6:
                regimes.append("scanned")
            elif ft_rate >= 0.45:
                regimes.append("formulas_tables")
            elif col2_rate >= 0.6:
                regimes.append("two_column")
            elif fig_rate >= 0.14:
                regimes.append("illustrated_text")
            else:
                regimes.append("plain_text")

    # Smooth isolated 1-2 page body regime blips between identical neighbors
    for _ in range(2):
        i = 1
        while i < len(regimes) - 1:
            if regimes[i] not in ("front_matter", "index", "bibliography", "notes"):
                if regimes[i - 1] == regimes[i + 1] and regimes[i] != regimes[i - 1]:
                    regimes[i] = regimes[i - 1]
                elif (
                    i + 2 < len(regimes)
                    and regimes[i] == regimes[i + 1]
                    and regimes[i - 1] == regimes[i + 2]
                    and regimes[i] != regimes[i - 1]
                    and regimes[i + 1] not in ("front_matter", "index", "bibliography", "notes")
                ):
                    regimes[i] = regimes[i - 1]
                    regimes[i + 1] = regimes[i - 1]
            i += 1

    raw_spans: list[tuple[str, list[dict]]] = []
    for reg, row in zip(regimes, page_rows):
        if raw_spans and raw_spans[-1][0] == reg:
            raw_spans[-1][1].append(row)
        else:
            raw_spans.append((reg, [row]))

    zakresy: list[dict] = []
    for reg, rows in raw_spans:
        p_start = rows[0]["page"]
        p_end = rows[-1]["page"]
        span_len = max(1, len(rows))
        f_pages = sum(1 for r in rows if r["formulas"])
        t_pages = sum(1 for r in rows if r["tables"])
        figs_total = sum(int(r["figures"]) for r in rows)
        fig_pages = sum(1 for r in rows if r["figures"] > 0)
        scan_pages_cnt = sum(1 for r in rows if r["is_scan"])
        col2_cnt = sum(1 for r in rows if r["columns"] == 2)
        lists_cnt = sum(1 for r in rows if r["numbered_lists"])

        types_present = {r["type"] for r in rows}
        if reg == "front_matter":
            parts = []
            if "cover" in types_present or "title" in types_present:
                parts.append("okładka")
            if "imprint" in types_present:
                parts.append("metryka")
            if "toc" in types_present:
                parts.append("spis treści")
            desc = "+".join(parts) if parts else "strony wstępne"
        elif reg == "index":
            desc = "indeks"
        elif reg == "bibliography":
            desc = "bibliografia"
        elif reg == "notes":
            desc = "przypisy"
        elif reg == "scanned":
            desc = "skany stron (OCR/Vision)"
        elif reg == "formulas_tables":
            if f_pages and t_pages:
                desc = "tabele i wzory"
            elif f_pages:
                desc = "tekst ze wzorami"
            else:
                desc = "tabele i zestawienia"
        elif reg == "two_column":
            desc = "układ dwukolumnowy"
        elif reg == "illustrated_text":
            every_n = max(1, round(span_len / max(1, fig_pages)))
            desc = "tekst z ilustracjami" if every_n <= 1 else f"tekst z ilustracjami co ~{every_n} stron"
        else:
            desc = "tekst"

        sci_rec = bool(f_pages / span_len >= 0.25 or reg == "formulas_tables" and f_pages > 0)
        careful_rec = bool(sci_rec or t_pages / span_len >= 0.20 or lists_cnt / span_len >= 0.35)
        recs_local: list[str] = []
        if sci_rec:
            recs_local.append("scientific")
        if careful_rec:
            recs_local.append("careful_filters")
        if figs_total > 0:
            recs_local.append("translate_image_labels")

        p_lbl = f"s. {p_start}" if p_start == p_end else f"s. {p_start}–{p_end}"
        tools_local = compute_tools_matrix(
            span_pages=span_len,
            formulas_pages=f_pages,
            tables_pages=t_pages,
            figures=figs_total,
            scanned_pages=scan_pages_cnt,
            lists_pages=lists_cnt,
            regime=reg,
            scientific=sci_rec,
            careful_filters=careful_rec,
        )
        zakresy.append({
            "start_page": p_start,
            "end_page": p_end,
            "pages_count": span_len,
            "kind": reg,
            "description": desc,
            "label": f"{p_lbl} {desc}",
            "formulas_pages": f_pages,
            "tables_pages": t_pages,
            "figures": figs_total,
            "scanned_pages": scan_pages_cnt,
            "two_column_pages": col2_cnt,
            "numbered_list_pages": lists_cnt,
            "scientific": sci_rec,
            "careful_filters": careful_rec,
            "recommendations": recs_local,
            "tools": tools_local,
        })
    return zakresy


_P1_TOC_HEAD_RE = re.compile(
    r"(?:^|\n)\s*(?:table\s+of\s+contents|contents|spis\s+tre[śs]ci|inhaltsverzeichnis|sommaire|[íi]ndice)\s*(?:\n|$)",
    flags=re.IGNORECASE,
)
_P1_TOC_LINE_RE = re.compile(r"(?:\.{2,}\s*\d{1,4}|\s{2,}\d{1,4})\s*$")


def _pdf_page_looks_like_toc(pdf_path: str, page_num: int = 1) -> bool:
    """Detect printed Table of Contents on page 1 so Vision does not misclassify it as a cover."""
    if not pdf_path or not os.path.isfile(pdf_path):
        return False
    try:
        from pypdf import PdfReader

        reader = PdfReader(pdf_path)
        if page_num < 1 or page_num > len(reader.pages):
            return False
        txt = (reader.pages[page_num - 1].extract_text() or "").strip()
        if len(txt) < 80:
            return False
        lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
        numbered = sum(1 for ln in lines if _P1_TOC_LINE_RE.search(ln) or re.match(r"^\d+(?:\.\d+)+\s+\S+", ln))
        if _P1_TOC_HEAD_RE.search(txt) and numbered >= 2:
            return True
        return numbered >= 6 and (numbered / max(1, len(lines))) >= 0.35
    except Exception:
        return False


def build_book_profile_from_audit(
    total_pages: int,
    scan_pages: list[dict],
    vision_pages: dict[int, dict],
    kinds: list[str] | None = None,
    numbering: list[str] | None = None,
    notes: list[str] | None = None,
    engine: str = "",
    audit_mode: str = "full",
    contradictions_fixed: int = 0,
    audit_time_estimate: str = "",
    page1_is_toc: bool = False,
) -> dict:
    """Compute backward-compatible book_profile dict from full (or fast) page audit + homogeneous ranges (2D)."""
    scan_by_p = {int(s["page"]): s for s in (scan_pages or []) if int(s.get("page") or 0) > 0}
    all_seen = sorted(set(vision_pages.keys()) | (set(scan_by_p.keys()) if audit_mode == "full" else set()))

    def _ptype(pg: int) -> str:
        t = str((vision_pages.get(pg) or {}).get("type") or "").strip().lower()
        return t if t in _AUDIT_PAGE_TYPES else ("body" if pg in scan_by_p and pg > 1 else "")

    body = [pg for pg in all_seen if _ptype(pg) == "body"]
    formula_pages = [
        pg for pg in body
        if bool((vision_pages.get(pg) or {}).get("formulas")) or bool((scan_by_p.get(pg) or {}).get("has_formula_chars"))
    ]
    figures = 0
    for pg in all_seen:
        v_fig = (vision_pages.get(pg) or {}).get("figures")
        if str(v_fig or "0").isdigit() and int(v_fig or 0) > 0:
            figures += int(v_fig)
        elif pg not in vision_pages and pg in scan_by_p and not scan_by_p[pg].get("is_scan"):
            figures += int(scan_by_p[pg].get("image_count") or 0)

    captioned = sum(1 for pg in all_seen if (vision_pages.get(pg) or {}).get("captions"))
    two_cols = sum(1 for pg in body if int((vision_pages.get(pg) or {}).get("columns") or 1) == 2)
    lists = sum(1 for pg in body if (vision_pages.get(pg) or {}).get("numbered_lists"))
    scanned = sum(
        1 for pg in body
        if bool((scan_by_p.get(pg) or {}).get("is_scan"))
        or (pg not in scan_by_p and int((vision_pages.get(pg) or {}).get("_txt_len", 100)) < 40)
    )
    p1_scan = scan_by_p.get(1) or {}
    p1_chars = int(p1_scan.get("char_count", 100))
    p1_img_share = float(p1_scan.get("image_area_share", 0.0) or 0.0)
    p1_text_only_dense = p1_chars >= 350 and p1_img_share < 0.20 and not p1_scan.get("is_scan")
    p1_is_toc = bool(page1_is_toc) or _ptype(1) == "toc"
    has_cover = (
        not p1_is_toc
        and not p1_text_only_dense
        and (
            _ptype(1) == "cover"
            or (_ptype(1) in ("", "other", "title") and p1_chars < 40 and total_pages > 4)
        )
    )

    clean_kinds = [k for k in (kinds or []) if k in _AUDIT_KINDS]
    kind = max(set(clean_kinds), key=clean_kinds.count) if clean_kinds else "unknown"
    if formula_pages and len(formula_pages) >= max(2, int(len(body) * 0.25)):
        kind = "scientific"

    clean_num = [n for n in (numbering or []) if n in ("word", "digits", "none")]
    zakresy = build_homogeneous_ranges(list(scan_by_p.values()), vision_pages) if scan_by_p else []

    range_recs: list[str] = []
    sci_ranges = [z for z in zakresy if z.get("scientific")]
    if sci_ranges and kind != "scientific":
        spans_txt = ", ".join(f"s. {z['start_page']}–{z['end_page']}" for z in sci_ranges[:4])
        range_recs.append(f"tryb naukowy dla zakresów: {spans_txt}")

    tables_body = sum(
        1 for pg in body
        if bool((vision_pages.get(pg) or {}).get("tables")) or int((scan_by_p.get(pg) or {}).get("table_count") or 0) > 0
    )
    global_tools = compute_tools_matrix(
        span_pages=max(1, len(body) or len(all_seen) or total_pages),
        formulas_pages=len(formula_pages),
        tables_pages=tables_body,
        figures=figures,
        scanned_pages=scanned,
        lists_pages=lists,
        regime="formulas_tables" if (len(formula_pages) / max(1, len(body))) >= 0.45 else ("scanned" if (scanned / max(1, len(body))) >= 0.5 else "plain_text"),
        book_kind=kind,
        scientific=(kind == "scientific"),
        careful_filters=(kind in ("scientific", "manual")),
    )

    return {
        "version": _AUDIT_PROFILE_VERSION,
        "audit_mode": audit_mode,
        "engine": engine,
        "pages_seen": all_seen,
        "kind": kind,
        "has_cover": bool(has_cover),
        "imprint_pages": [pg for pg in all_seen if _ptype(pg) == "imprint"],
        "toc_pages": [pg for pg in all_seen if _ptype(pg) == "toc"],
        "formula_share": round(len(formula_pages) / max(1, len(body)), 2),
        "figures": figures,
        "captioned_pages": captioned,
        "two_column_pages": two_cols,
        "numbered_list_pages": lists,
        "scanned_pages": scanned,
        "body_pages_seen": len(body),
        "chapter_numbering": (max(set(clean_num), key=clean_num.count) if clean_num else ""),
        "notes": list(notes or [])[:3],
        "zakresy": zakresy,
        "tools": global_tools,
        "range_recommendations": range_recs,
        "contradictions_fixed": contradictions_fixed,
        "audit_time_estimate": audit_time_estimate,
    }


def _vision_book_audit_full(
    pdf_path: str,
    total_pages: int,
    chain: list[dict],
    audit_file: str = "",
    progress: dict | None = None,
    progress_file: str = "",
    save_progress_fn: Callable | None = None,
    call_batch_fn: Callable | None = None,
) -> dict:
    """4-step full book audit (2A scan -> 2B mosaic Vision -> 2C contradiction re-read -> 2D ranges & profile)."""
    audit_data = load_page_audit_json(audit_file) if audit_file else {
        "pages": {}, "vision": {}, "contradictions": {}, "reread_attempted": [], "reread_fixed_count": 0, "zakresy": []
    }

    # Step 2A: fast scan of ALL pages without AI (resumable every 50 pages)
    scan_pages = scan_all_pages(pdf_path, audit_file=audit_file, save_every=50)
    if not scan_pages:
        return {}
    audit_data = load_page_audit_json(audit_file) if audit_file else audit_data
    for sc in scan_pages:
        audit_data.setdefault("pages", {})[str(sc["page"])] = sc

    # Load previously completed Vision pages (resumable)
    vision_pages: dict[int, dict] = {}
    for k_str, v_item in (audit_data.get("vision") or {}).items():
        if str(k_str).isdigit() and isinstance(v_item, dict):
            vision_pages[int(k_str)] = v_item

    done_pages: set[int] = set(vision_pages.keys())
    if isinstance(progress, dict) and isinstance(progress.get("audit_done_pages"), list):
        # Only mark done if vision data is actually present in audit_data
        done_pages = {int(p) for p in progress["audit_done_pages"] if int(p) in vision_pages} | set(vision_pages.keys())

    sheets = plan_audit_sheets(scan_pages, done_pages=done_pages)
    is_local = bool(chain and (chain[0].get("api_url") or "").lower().startswith("http://"))
    est = estimate_full_audit_time(sheets, is_local=is_local)
    if sheets:
        print(
            f"   🗺️ Pełny audyt Vision: do sprawdzenia {est['pages']}/{total_pages} str. "
            f"na {est['sheets']} arkuszach ({est['summary']})…",
            flush=True,
        )

    kinds: list[str] = list(audit_data.get("kinds") or [])
    numbering: list[str] = list(audit_data.get("numbering") or [])
    notes: list[str] = list(audit_data.get("notes") or [])
    engine = str(audit_data.get("engine") or "")

    doc = None
    if sheets and call_batch_fn is None and pdfium is not None:
        try:
            doc = pdfium.PdfDocument(pdf_path)
        except Exception:
            doc = None

    try:
        for sheet in sheets:
            sheet_pages = sheet["pages"]
            if call_batch_fn is not None:
                # Test hook: passes [(pg, f"sheet:{mode}")] or rendered sheet URI
                data = call_batch_fn(chain, [(pg, f"sheet:{sheet['mode']}") for pg in sheet_pages])
            elif not _audit_chain_usable(chain):
                print("   ⛔ Audyt Vision przerwany: żaden silnik z obrazem nie odpowiada.", flush=True)
                break
            else:
                uri = render_audit_sheet_uri(pdf_path, sheet, doc=doc)
                if not uri:
                    continue
                data = _audit_call_sheet(chain, sheet_pages, uri)
            if not data:
                continue

            engine = engine or str(data.get("_engine") or "")
            for it in data.get("pages") or []:
                try:
                    pg = int(it.get("p"))
                except Exception:
                    continue
                if 1 <= pg <= total_pages:
                    vision_pages[pg] = it
                    audit_data.setdefault("vision", {})[str(pg)] = it
                    done_pages.add(pg)

            k = str(data.get("kind") or "").strip().lower()
            if k in _AUDIT_KINDS:
                kinds.append(k)
            cn = str(data.get("chapter_numbering") or "").strip().lower()
            if cn in ("word", "digits", "none"):
                numbering.append(cn)
            if data.get("notes"):
                notes.append(str(data["notes"])[:200])

            audit_data["engine"] = engine
            audit_data["kinds"] = kinds[-30:]
            audit_data["numbering"] = numbering[-30:]
            audit_data["notes"] = notes[:5]
            if audit_file:
                save_page_audit_json(audit_file, audit_data)
            if isinstance(progress, dict):
                progress["audit_done_pages"] = sorted(done_pages)
                if progress_file and save_progress_fn:
                    try:
                        save_progress_fn(progress_file, progress)
                    except Exception:
                        logger.debug("Zapis postępu audytu w progress.json nie powiódł się", exc_info=True)

            pct = min(5, max(2, int(2 + 3 * (len(done_pages) / max(1, total_pages)))))
            emit_progress(pct, f"Audyt: strony {len(done_pages)}/{total_pages}")
            print(f"   🔍 Audyt: strony {len(done_pages)}/{total_pages}", flush=True)
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass

    if not vision_pages:
        return {}

    # Step 2C: Contradiction check (scan vs Vision) and max 1 single-page high-res re-read
    contradictions = find_audit_contradictions(scan_pages, vision_pages)
    already_retried = {int(p) for p in (audit_data.get("reread_attempted") or []) if str(p).isdigit()}
    to_reread = [c for c in contradictions if c["page"] not in already_retried]
    fixed_count = int(audit_data.get("reread_fixed_count") or 0)

    if to_reread:
        reread_pages = [c["page"] for c in to_reread]
        hi_rendered = (
            {pg: (f"hires:{pg}", 100) for pg in reread_pages}
            if call_batch_fn is not None
            else _audit_render_pages(pdf_path, reread_pages, max_side=1350)
        )
        single_caller = call_batch_fn or _audit_call_batch
        newly_fixed = 0
        for item_c in to_reread:
            pg = item_c["page"]
            already_retried.add(pg)
            audit_data.setdefault("contradictions", {})[str(pg)] = item_c["reasons"]
            if pg not in hi_rendered:
                continue
            old_entry = dict(vision_pages.get(pg) or {})
            res_single = single_caller(chain, [(pg, hi_rendered[pg][0])])
            if res_single and res_single.get("pages"):
                matched = next(
                    (it for it in res_single["pages"] if str(it.get("p") or "").isdigit() and int(it["p"]) == pg),
                    res_single["pages"][0],
                )
                matched["p"] = pg
                vision_pages[pg] = matched
                audit_data.setdefault("vision", {})[str(pg)] = matched
                done_pages.add(pg)
                if matched != old_entry:
                    newly_fixed += 1

        fixed_count += newly_fixed
        audit_data["reread_attempted"] = sorted(already_retried)
        audit_data["reread_fixed_count"] = fixed_count
        print(
            f"   🔎 Kontrola sprzeczności audytu: doczytano pojedynczo {len(to_reread)} str., skorygowano {newly_fixed}.",
            flush=True,
        )

    # Step 2D: Homogeneous ranges and full-book profile
    _p1_toc = _pdf_page_looks_like_toc(pdf_path, 1)
    if _p1_toc and isinstance(vision_pages.get(1), dict) and str(vision_pages[1].get("type") or "").lower() == "cover":
        vision_pages[1] = {**vision_pages[1], "type": "toc"}
        audit_data.setdefault("vision", {})["1"] = vision_pages[1]
    prof = build_book_profile_from_audit(
        total_pages=total_pages,
        scan_pages=scan_pages,
        vision_pages=vision_pages,
        kinds=kinds,
        numbering=numbering,
        notes=notes,
        engine=engine,
        audit_mode="full",
        contradictions_fixed=fixed_count,
        audit_time_estimate=est["summary"],
        page1_is_toc=_p1_toc,
    )
    audit_data["zakresy"] = prof.get("zakresy") or []
    if audit_file:
        save_page_audit_json(audit_file, audit_data)
    if isinstance(progress, dict):
        progress["audit_done_pages"] = sorted(done_pages)
        if progress_file and save_progress_fn:
            try:
                save_progress_fn(progress_file, progress)
            except Exception:
                pass
    return prof


def _vision_block_sig(b: str) -> tuple[list[str], set[str], str]:
    nums = [x.replace(",", ".") for x in re.findall(r"\d+(?:[.,]\d+)?", b)]
    txt = re.sub(r"\$\$.*?\$\$|\$[^$]*\$", " ", b, flags=re.S)
    words = {w.lower() for w in re.findall(r"[^\W\d_]{3,}", txt)}
    return nums, words, re.sub(r"\s+", " ", txt.lower()).strip()


def _vision_blocks_match(a: tuple, b: tuple) -> bool:
    na, wa, ta = a
    nb, wb, tb = b
    if (na or nb) and sorted(na) != sorted(nb):
        return False
    jac = len(wa & wb) / max(1, len(wa | wb))
    if min(len(ta), len(tb)) < 60:
        return bool(na) and jac >= 0.15
    if min(len(ta), len(tb)) / max(len(ta), len(tb)) < 0.5:
        return False
    return jac >= 0.45 or (jac >= 0.28 and difflib.SequenceMatcher(None, ta[:400], tb[:400]).ratio() >= 0.45) \
        or (bool(na) and len(na) >= 2 and jac >= 0.2)


def _vision_strip_structure_arrays(md: str) -> tuple[str, int]:
    if not md or "array" not in md:
        return md, 0
    removed = 0

    def _is_structure(block: str) -> bool:
        if "\\begin{array}" not in block:
            return False
        n_atoms = len(re.findall(r"\\text\{\s*[A-Z][a-z]?\d*\s*\}", block))
        if n_atoms < 4:
            return False
        rest = re.sub(r"\\text\{[^{}]*\}|\\(?:begin|end)\{array\}(?:\{[lcr|]*\})?|\\(?:quad|qquad|equiv|longrightarrow|rightarrow|,|;|!)", "", block)
        rest = re.sub(r"[\s|\\{}()\-=≡+.:,$]|\b[A-Z][a-z]?\d*\b", "", rest)
        return len(rest) <= 12

    def _sub(m: re.Match) -> str:
        nonlocal removed
        if _is_structure(m.group(0)):
            removed += 1
            return "\n"
        return m.group(0)

    md2 = re.sub(r"\$\$.*?\$\$", _sub, md, flags=re.DOTALL)
    md2 = re.sub(r"\\begin\{array\}.*?\\end\{array\}", _sub, md2, flags=re.DOTALL)
    md2 = re.sub(r"(?:\$\$\s*)?\\begin\{array\}(?:(?!\\end\{array\}).)*\Z", _sub, md2, flags=re.DOTALL)
    md2 = re.sub(r"(?m)^\s*\$\$\s*\$\$\s*$", "", md2)
    md2 = re.sub(r"\n{3,}", "\n\n", md2)
    return md2, removed


def _vision_collapse_loops(md: str) -> tuple[str, int]:
    if not md:
        return md, 0
    removed = 0
    out_lines: list[str] = []
    seen: dict[str, int] = {}
    prev_norm = None
    for ln in md.split("\n"):
        norm = re.sub(r"\s+", " ", ln).strip().lower()
        if norm and norm == prev_norm:
            removed += 1
            continue
        if len(norm) >= 20:
            seen[norm] = seen.get(norm, 0) + 1
            if seen[norm] > 3:
                removed += 1
                continue
        out_lines.append(ln)
        if norm:
            prev_norm = norm
    md2 = "\n".join(out_lines)
    md3, n_runs = re.subn(r"(.{2,40}?)\1{19,}", r"\1\1", md2)
    return md3, removed + n_runs


def _find_paraphrased_repeat(blocks: list[str]) -> tuple[int, int] | None:
    n = len(blocks)
    if n < 6:
        return None
    sig = [_vision_block_sig(b) for b in blocks]
    for i in range(n - 5):
        for j in range(i + 3, n - 2):
            if not all(_vision_blocks_match(sig[i + t], sig[j + t]) for t in range(3)):
                continue
            if sum(1 for t in range(3) if len(sig[j + t][2]) >= 80) < 2:
                continue
            span = j - i
            last = -1
            hits = 0
            for r in range(j, min(n, j + span)):
                if any(_vision_blocks_match(sig[r], sig[q]) for q in range(i, j)):
                    hits += 1
                    last = r
            if last >= 0 and hits >= max(3, int(0.6 * span)) \
                    and sum(len(blocks[r]) for r in range(j, last + 1)) >= 300:
                return j, last
    return None


def _vision_trim_self_repeat(md: str) -> tuple[str, int]:
    blocks = [b for b in re.split(r"\n\s*\n", md or "") if b.strip()]
    rng = _find_paraphrased_repeat(blocks)
    if not rng:
        return md, 0
    j, last = rng
    return "\n\n".join(blocks[:j] + blocks[last + 1:]), last + 1 - j


def remove_paraphrased_repeats_html(body_html: str, max_runs: int = 4) -> tuple[str, int]:
    soup = BeautifulSoup(body_html or "", "html.parser")
    removed = 0
    for _ in range(max_runs):
        els = [e for e in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "table", "blockquote"])
               if e.get_text(strip=True) and not e.find_parent(["p", "li", "table", "blockquote"])]
        rng = _find_paraphrased_repeat([e.get_text(" ", strip=True) for e in els])
        if not rng:
            break
        j, last = rng
        victims = els[j:last + 1]
        if any(_ZW_SIG_RE.search(str(v)) for v in victims):
            break
        for v in victims:
            v.decompose()
        removed += len(victims)
    return (str(soup), removed) if removed else (body_html, 0)


def vision_translate_pdf_pages(
    pdf_path: str,
    start_page_1based: int,
    end_page_1based: int,
    target_lang_name: str,
    skip_pages: set[int] | None = None,
    vision_chain: list[dict] | None = None,
    salvage_json_fn: Callable[[str], str] | None = None,
) -> str:
    chain = [e for e in (vision_chain if vision_chain is not None else _FORMULA_VISION_CHAIN) if _is_likely_vision_engine(e)]
    if not chain or pdfium is None:
        return ""
    try:
        doc = pdfium.PdfDocument(pdf_path)
    except Exception:
        return ""
    skip = skip_pages or set()
    prompt = (
        f"This is one page of a printed book (mathematics/science). Transcribe it and translate it into {target_lang_name}.\n"
        "RULES:\n"
        "1. Output clean Markdown only — no comments, no code fences, no explanations.\n"
        "2. Write EVERY mathematical expression in LaTeX: inline as $...$, displayed equations on their own line as $$...$$. "
        "Fractions as \\frac{a}{b}, powers as x^{n}, roots as \\sqrt{x}. Copy numbers and symbols exactly.\n"
        "3. Translate all prose into natural " + target_lang_name + ". Keep paragraph breaks; each displayed equation on its own line.\n"
        "4. Section headings as '## Heading'. Short labels like 'Case 2.' / 'Example.' as their own line in *italics*.\n"
        "5. SKIP: the running header and page number at the top/bottom, and text labels INSIDE diagrams/graphs (axis numbers, x, y). "
        "Keep figure captions (e.g. 'Fig. 3.') translated (e.g. 'Rys. 3.') on their own line.\n"
        "6. Exercise/answer numbers like (1), (2) stay as they are, each item on its own line.\n"
        "7. Output plain Markdown text only — never JSON, never wrap the answer in quotes or code blocks.\n"
        "8. Chemical STRUCTURAL formulas, skeletal/Lewis structures and molecule drawings are pictures — SKIP them "
        "completely (they are kept as images). Never draw them with \\begin{array}, \\text{H}, | or bond dashes. "
        "Molecular formulas and reaction equations in the text (e.g. $\\text{HNO}_3$, $2H_2 + O_2 \\longrightarrow 2H_2O$) stay in LaTeX."
    )
    pages_md: list[str] = []
    try:
        for p_num in range(start_page_1based, end_page_1based + 1):
            if p_num in skip or p_num - 1 >= len(doc):
                continue
            try:
                page = doc[p_num - 1]
                pil = page.render(scale=2.2).to_pil().convert("RGB")
                pil.thumbnail((1700, 1700))
                buf = io.BytesIO()
                pil.save(buf, format="JPEG", quality=82)
                data_uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
                ref_len = len(re.sub(r"\s+", " ", (page.get_textpage().get_text_range() or "")).strip())
            except Exception:
                return ""
            page_md = ""
            for eng in chain:
                u, k, m = eng["api_url"], eng["api_key"], eng["model_id"]
                is_local = u.lower().startswith("http://")
                payload = {
                    "model": m,
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ]}],
                    "max_tokens": 6000,
                    "temperature": 0.1,
                }
                try:
                    raw = safe_chat_completion(
                        u, k, payload,
                        idle_timeout=180 if is_local else 90,
                        total_timeout=600 if is_local else 240,
                        max_retries=1, use_stream=False, apply_controls=True, apply_temperature=False,
                    ) or ""
                except Exception as e:
                    low_e = str(e).lower()
                    if any(tok in low_e for tok in ("image", "vision", "multimodal", "content must be a string", "unsupported")):
                        _NON_VISION_ENGINES.add((u.rstrip("/").lower(), m.lower()))
                    continue
                raw = re.sub(r"<(?:think|thought)>.*?</(?:think|thought)>", "", raw, flags=re.DOTALL | re.IGNORECASE)
                raw = re.sub(r"^\s*```(?:markdown|md)?\s*|\s*```\s*$", "", raw.strip())
                if '"output"' in raw and salvage_json_fn is not None:
                    raw = salvage_json_fn(raw)
                raw, _struct_n = _vision_strip_structure_arrays(raw)
                if _struct_n:
                    print(f"  ↪ Vision: str. {p_num} — pominięto {_struct_n} wzorów strukturalnych narysowanych w LaTeX "
                          f"(zostają jako obrazki).", flush=True)
                raw, _loop_n = _vision_collapse_loops(raw)
                if _loop_n:
                    print(f"  ↪ Vision: str. {p_num} — model się zapętlił; usunięto {_loop_n} powtórzeń.", flush=True)
                out_len = len(re.sub(r"\s+", " ", re.sub(r"\$[^$]*\$", "M", raw)).strip())
                if ref_len >= 150 and out_len > max(2500, 3.0 * ref_len):
                    print(f"  ↪ Vision: str. {p_num} — odpowiedź {m} za długa ({out_len} zn. przy {ref_len} zn. strony) "
                          f"— odrzucam ją.", flush=True)
                    continue
                if raw and (ref_len < 150 or out_len >= 0.45 * ref_len) and not re.search(
                        r"(?i)\b(I can(?:not|'t)|I'm unable|as an AI|nie mogę)\b", raw[:200]):
                    page_md = raw
                    break
            if not page_md:
                return ""
            page_md, _rep_n = _vision_trim_self_repeat(page_md)
            if _rep_n:
                print(f"  ↪ Vision: str. {p_num} — model przetłumaczył ją dwa razy; usunięto powtórkę ({_rep_n} akap.)")
            pages_md.append(page_md)
    finally:
        try:
            doc.close()
        except Exception:
            logger.debug("Closing pdfium document failed", exc_info=True)
    return "\n\n".join(pages_md).strip()


def is_deepseek_peak_utc(now_utc: datetime | None = None) -> bool:
    """DeepSeek peak pricing windows: Mon-Fri 01:00-04:00 UTC and 06:00-10:00 UTC (2x price)."""
    dt = now_utc if now_utc is not None else datetime.now(timezone.utc)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    # Python weekday(): 0=Mon .. 4=Fri, 5=Sat, 6=Sun
    if dt.weekday() > 4:
        return False
    h = dt.hour + dt.minute / 60.0
    return (1.0 <= h < 4.0) or (6.0 <= h < 10.0)


def get_engine_pricing(engine: dict | None) -> dict:
    """Returns per-1M-token USD pricing metadata and free-tier/peak flags for an engine spec."""
    if not isinstance(engine, dict):
        return {
            "tier": "paid_flat",
            "label": "cloud",
            "has_free_tier": False,
            "in_miss_off": 0.25,
            "in_hit_off": 0.05,
            "out_off": 1.00,
            "in_miss_peak": 0.25,
            "in_hit_peak": 0.05,
            "out_peak": 1.00,
        }
    u = str(engine.get("api_url") or "").strip().lower()
    m = str(engine.get("model_id") or "").strip().lower()

    if u.startswith("http://"):
        return {"tier": "free_local", "label": m or "local", "has_free_tier": True,
                "in_miss_off": 0.0, "in_hit_off": 0.0, "out_off": 0.0,
                "in_miss_peak": 0.0, "in_hit_peak": 0.0, "out_peak": 0.0}
    if "translate.googleapis.com" in u or m in ("google-translate", "google_translate", "gtranslate"):
        return {"tier": "free_tier", "label": "Google Translate", "has_free_tier": True,
                "in_miss_off": 0.0, "in_hit_off": 0.0, "out_off": 0.0,
                "in_miss_peak": 0.0, "in_hit_peak": 0.0, "out_peak": 0.0}
    if (
        (":free" in m or m == "openrouter/free")
        or "api.groq.com" in u
        or "api.cerebras.ai" in u
        or "integrate.api.nvidia.com" in u
        or "api.z.ai" in u
        or "bigmodel.cn" in u
        or "api.cohere.ai" in u
    ):
        return {"tier": "free_tier", "label": m or "free-api", "has_free_tier": True,
                "in_miss_off": 0.0, "in_hit_off": 0.0, "out_off": 0.0,
                "in_miss_peak": 0.0, "in_hit_peak": 0.0, "out_peak": 0.0}

    if "api.deepseek.com" in u or m.startswith("deepseek-"):
        if "v4-pro" in m:
            return {"tier": "paid_peak_aware", "label": "deepseek-v4-pro", "has_free_tier": False,
                    "in_miss_off": 0.66, "in_hit_off": 0.022, "out_off": 1.98,
                    "in_miss_peak": 1.32, "in_hit_peak": 0.044, "out_peak": 3.96}
        if "flash" in m:
            return {"tier": "paid_peak_aware", "label": "deepseek-flash", "has_free_tier": False,
                    "in_miss_off": 0.15, "in_hit_off": 0.003, "out_off": 0.60,
                    "in_miss_peak": 0.30, "in_hit_peak": 0.006, "out_peak": 1.20}
        return {"tier": "paid_peak_aware", "label": m or "deepseek", "has_free_tier": False,
                "in_miss_off": 0.27, "in_hit_off": 0.07, "out_off": 1.10,
                "in_miss_peak": 0.54, "in_hit_peak": 0.14, "out_peak": 2.20}

    if "generativelanguage.googleapis.com" in u or "gemini" in m:
        return {"tier": "paid_flat", "label": m or "gemini", "has_free_tier": True,
                "in_miss_off": 0.75, "in_hit_off": 0.19, "out_off": 3.75,
                "in_miss_peak": 0.75, "in_hit_peak": 0.19, "out_peak": 3.75}

    if "api.mistral.ai" in u or "mistral" in m:
        if "medium" in m or "large" in m:
            return {"tier": "paid_flat", "label": m or "mistral", "has_free_tier": True,
                    "in_miss_off": 0.40, "in_hit_off": 0.40, "out_off": 2.00,
                    "in_miss_peak": 0.40, "in_hit_peak": 0.40, "out_peak": 2.00}
        return {"tier": "paid_flat", "label": m or "mistral-small", "has_free_tier": True,
                "in_miss_off": 0.10, "in_hit_off": 0.10, "out_off": 0.30,
                "in_miss_peak": 0.10, "in_hit_peak": 0.10, "out_peak": 0.30}

    return {"tier": "paid_flat", "label": m or "cloud", "has_free_tier": False,
            "in_miss_off": 0.25, "in_hit_off": 0.05, "out_off": 1.00,
            "in_miss_peak": 0.25, "in_hit_peak": 0.05, "out_peak": 1.00}


def estimate_book_run(
    total_pages: int,
    chunk_size: int,
    profile: dict | None = None,
    ai_mode: str = "hybrid",
    run_profile: str = "std",
    draft_engine: dict | None = None,
    proofread_engine: dict | None = None,
    now_utc: datetime | None = None,
) -> dict:
    """Estymator czasu i kosztów (teraz vs poza szczytem vs darmowe limity) dla Hybrydy, Chmury i trybu Lokalnego."""
    prof = profile or {}
    pages = max(1, int(total_pages or 1))
    csize = max(1, int(chunk_size or 5))
    chunks = max(1, (pages + csize - 1) // csize)

    formula_share = max(0.0, min(1.0, float(prof.get("formula_share") or 0.0)))
    figures = max(0, int(prof.get("figures") or 0))
    scanned = max(0, int(prof.get("scanned_pages") or 0))
    body_seen = max(1, int(prof.get("body_pages_seen") or 1))
    scan_ratio = min(1.0, scanned / body_seen)

    complexity = 1.0 + 0.45 * formula_share + min(0.25, figures * 0.015) + 0.40 * scan_ratio
    prof_mult = {"eco": 0.75, "std": 1.0, "premium": 1.35}.get(str(run_profile or "std").lower(), 1.0)
    mode_l = str(ai_mode or "hybrid").lower()

    loc_min = max(1, int(round(chunks * 0.85 * complexity * prof_mult)))
    loc_max = max(loc_min + 1, int(round(chunks * 1.45 * complexity * prof_mult)))
    cld_min = max(1, int(round(chunks * 0.22 * complexity * prof_mult)))
    cld_max = max(cld_min + 1, int(round(chunks * 0.45 * complexity * prof_mult)))

    # Szacunkowe tokeny na książkę (skalowane liczbą stron i złożonością)
    scale_tok = (pages / 5.0) * complexity * prof_mult
    draft_in_m = (scale_tok * 2600.0) / 1_000_000.0
    draft_out_m = (scale_tok * 2500.0) / 1_000_000.0
    pr_in_miss_m = (scale_tok * 3600.0) / 1_000_000.0
    pr_in_hit_m = (scale_tok * 1900.0) / 1_000_000.0
    pr_out_m = (scale_tok * 2600.0) / 1_000_000.0

    peak_now = is_deepseek_peak_utc(now_utc)

    def _stage_cost(pr: dict, in_miss: float, in_hit: float, out_m: float, peak: bool) -> float:
        if pr["tier"] in ("free_local", "free_tier"):
            return 0.0
        if peak:
            return in_miss * pr["in_miss_peak"] + in_hit * pr["in_hit_peak"] + out_m * pr["out_peak"]
        return in_miss * pr["in_miss_off"] + in_hit * pr["in_hit_off"] + out_m * pr["out_off"]

    # Jeśli caller nie podał konkretnych silników (wywołania legacy), używamy lekkiej stawki domyślnej
    if mode_l == "local":
        d_pr = get_engine_pricing(draft_engine or {"api_url": "http://127.0.0.1:1234/v1", "model_id": "local"})
        p_pr = get_engine_pricing(proofread_engine) if proofread_engine else d_pr
    elif draft_engine is not None or proofread_engine is not None:
        d_pr = get_engine_pricing(draft_engine) if draft_engine else get_engine_pricing({"api_url": "http://127.0.0.1", "model_id": "local"})
        p_pr = get_engine_pricing(proofread_engine) if proofread_engine else None
    else:
        d_pr = {"tier": "paid_flat", "label": "cloud", "has_free_tier": False,
                "in_miss_off": 0.15, "in_hit_off": 0.003, "out_off": 0.60,
                "in_miss_peak": 0.15, "in_hit_peak": 0.003, "out_peak": 0.60}
        p_pr = d_pr

    cost_off = _stage_cost(d_pr, draft_in_m, 0.0, draft_out_m, peak=False)
    cost_peak = _stage_cost(d_pr, draft_in_m, 0.0, draft_out_m, peak=True)
    if p_pr is not None:
        cost_off += _stage_cost(p_pr, pr_in_miss_m, pr_in_hit_m, pr_out_m, peak=False)
        cost_peak += _stage_cost(p_pr, pr_in_miss_m, pr_in_hit_m, pr_out_m, peak=True)

    active_prs = [p for p in (d_pr, p_pr) if p is not None]
    has_peak = any(p["tier"] == "paid_peak_aware" for p in active_prs)
    all_free = all(p["tier"] in ("free_local", "free_tier") for p in active_prs)
    any_free_quota = any(p.get("has_free_tier") and p["tier"] == "paid_flat" for p in active_prs)

    cost_now = cost_peak if peak_now else cost_off
    cost_min = round(cost_off, 2)
    cost_max = round(max(cost_min + (0.0 if all_free else 0.01), cost_peak * 1.25), 2)

    if mode_l == "local" and all_free:
        summary = f"~{chunks} paczek · ok. {loc_min}–{loc_max} min lokalnie · 🆓 $0.00 API (lokalny GPU)"
    elif all_free:
        time_txt = f"ok. {cld_min}–{cld_max} min" if mode_l == "cloud" else f"ok. {loc_min}–{loc_max} min lokalnie / {cld_min}–{cld_max} min"
        summary = f"~{chunks} paczek · {time_txt} · 🆓 korzystasz teraz z darmowych limitów ($0.00)"
    elif has_peak:
        time_txt = f"ok. {cld_min}–{cld_max} min w chmurze" if mode_l == "cloud" else f"ok. {loc_min}–{loc_max} min / {cld_min}–{cld_max} min (hybryda)"
        if peak_now:
            summary = (
                f"~{chunks} paczek · {time_txt} · "
                f"🔴 TERAZ (szczyt 2×): ~${cost_peak:.2f} | 🟢 poza szczytem (½ ceny): ~${cost_off:.2f}"
            )
        else:
            summary = (
                f"~{chunks} paczek · {time_txt} · "
                f"🟢 TERAZ (poza szczytem, ½ ceny): ~${cost_off:.2f} | 🔴 w szczycie: ~${cost_peak:.2f}"
            )
    elif any_free_quota:
        time_txt = f"ok. {cld_min}–{cld_max} min" if mode_l == "cloud" else f"ok. {loc_min}–{loc_max} min / {cld_min}–{cld_max} min"
        summary = f"~{chunks} paczek · {time_txt} · 🆓 darmowe limity (Free Tier) lub ~${cost_now:.2f} poza darmową pulą"
    else:
        time_txt = f"ok. {cld_min}–{cld_max} min w chmurze" if mode_l == "cloud" else f"ok. {loc_min}–{loc_max} min lokalnie / ~{cld_min}–{cld_max} min w chmurze"
        summary = f"~{chunks} paczek · {time_txt} · ~${cost_min:.2f}–${cost_max:.2f} (stała stawka bez godzin szczytu)"

    return {
        "chunks": chunks,
        "local_minutes_min": loc_min,
        "local_minutes_max": loc_max,
        "cloud_minutes_min": cld_min,
        "cloud_minutes_max": cld_max,
        "cloud_cost_usd_min": cost_min,
        "cloud_cost_usd_max": cost_max,
        "cost_now_usd": round(cost_now, 2),
        "cost_offpeak_usd": round(cost_off, 2),
        "cost_peak_usd": round(cost_peak, 2),
        "is_peak_now": peak_now,
        "has_peak_pricing": has_peak,
        "using_free_limits": all_free or any_free_quota,
        "summary": summary,
    }
