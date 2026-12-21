"""Vision 0.5 book audit (~20 sample pages) and Vision page-image formula transcription with loop guards."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import difflib
import io
import json
import logging
import re
from typing import Callable

from bs4 import BeautifulSoup

from acx_core.extractors.media_extractor import _NON_VISION_ENGINES, _is_likely_vision_engine
from acx_core.llm.client import safe_chat_completion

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


def vision_book_audit(pdf_path: str, total_pages: int, vision_chain: list[dict]) -> dict:
    chain = [e for e in (vision_chain or []) if _is_likely_vision_engine(e)]
    if not chain or not pdf_path.lower().endswith(".pdf"):
        return {}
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
    step = 2 if (chain[0].get("api_url") or "").lower().startswith("http://") else 4
    for i in range(0, len(order), step):
        batch = [(pg, rendered[pg][0]) for pg in order[i:i + step]]
        data = _audit_call_batch(chain, batch)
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

    def _ptype(pg: int) -> str:
        t = str((page_info.get(pg) or {}).get("type") or "").strip().lower()
        return t if t in _AUDIT_PAGE_TYPES else ""

    body = [pg for pg in page_info if _ptype(pg) == "body"]
    formula_pages = [pg for pg in body if bool((page_info[pg] or {}).get("formulas"))]
    figures = sum(int((page_info[pg] or {}).get("figures") or 0) for pg in page_info if str((page_info[pg] or {}).get("figures") or "0").isdigit())
    captioned = sum(1 for pg in page_info if (page_info[pg] or {}).get("captions"))
    two_cols = sum(1 for pg in body if int((page_info[pg] or {}).get("columns") or 1) == 2)
    lists = sum(1 for pg in body if (page_info[pg] or {}).get("numbered_lists"))
    scanned = sum(1 for pg in body if rendered.get(pg, ("", 0))[1] < 40)
    p1_text = rendered.get(1, ("", 0))[1]
    has_cover = _ptype(1) == "cover" or (_ptype(1) in ("", "other", "title") and p1_text < 40 and total_pages > 4)
    kind = max(set(kinds), key=kinds.count) if kinds else "unknown"
    if formula_pages and len(formula_pages) >= max(2, int(len(body) * 0.25)):
        kind = "scientific"
    return {
        "version": _AUDIT_PROFILE_VERSION,
        "engine": engine,
        "pages_seen": sorted(page_info),
        "kind": kind,
        "has_cover": bool(has_cover),
        "imprint_pages": [pg for pg in sorted(page_info) if _ptype(pg) == "imprint"],
        "toc_pages": [pg for pg in sorted(page_info) if _ptype(pg) == "toc"],
        "formula_share": round(len(formula_pages) / max(1, len(body)), 2),
        "figures": figures,
        "captioned_pages": captioned,
        "two_column_pages": two_cols,
        "numbered_list_pages": lists,
        "scanned_pages": scanned,
        "body_pages_seen": len(body),
        "chapter_numbering": (max(set(numbering), key=numbering.count) if numbering else ""),
        "notes": notes[:3],
    }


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
