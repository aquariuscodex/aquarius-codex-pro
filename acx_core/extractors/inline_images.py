"""Images placed on PDF pages: their real orientation, and digits/marks that a scan left as tiny pictures inside text.

Some OCR-made PDFs keep every number (years, quantities) as a small bitmap between the words. Text extraction then
loses the number ("w roku … p.n.e.") and the bitmap lands between paragraphs as an illustration. `build_text_pdf`
writes a working copy of the PDF in which those bitmaps are replaced by real text (read by the local OCR, no tokens)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject, ByteStringObject, ContentStream, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject,
)

logger = logging.getLogger(__name__)

_CACHE_VERSION = 2
_FONT = "/ACXInline"
_MAX_W_PT, _MIN_H_PT, _MAX_H_PT = 70.0, 4.5, 18.0
_READABLE = re.compile(r"^[0-9A-Za-z%.,:;/+\-–—~()（）《》「」『』、。，·“”]{1,14}$")
_ID = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mul(m, n):
    return (m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2], m[2] * n[1] + m[3] * n[3],
            m[4] * n[0] + m[5] * n[2] + n[4], m[4] * n[1] + m[5] * n[3] + n[5])


def _inv(m):
    d = m[0] * m[3] - m[1] * m[2]
    if abs(d) < 1e-9:
        return None
    a, b, c, e = m[3] / d, -m[1] / d, -m[2] / d, m[0] / d
    return (a, b, c, e, -(m[4] * a + m[5] * c), -(m[4] * b + m[5] * e))


def _placements(operations) -> list[tuple[int, str, tuple]]:
    """[(operation index, XObject name, matrix)] for every `Do` of the page's own content stream."""
    ctm, stack, out = _ID, [], []
    for i, (operands, op) in enumerate(operations):
        if op == b"q":
            stack.append(ctm)
        elif op == b"Q":
            ctm = stack.pop() if stack else _ID
        elif op == b"cm" and len(operands) == 6:
            ctm = _mul(tuple(float(v) for v in operands), ctm)
        elif op == b"Do" and operands:
            out.append((i, str(operands[0]), ctm))
    return out


def page_image_matrices(page, reader) -> dict[str, tuple]:
    """XObject name -> matrix of its first placement on the page ({} when the page cannot be parsed)."""
    try:
        contents = page.get_contents()
        if contents is None:
            return {}
        res: dict[str, tuple] = {}
        for _i, name, m in _placements(ContentStream(contents, reader).operations):
            res.setdefault(name, m)
        return res
    except Exception:
        logger.debug("Reading image placements failed", exc_info=True)
        return {}


def orient_image(img, matrix, page_rotate: int = 0):
    """The bitmap as the reader sees it on the page: applies mirroring and quarter turns of its placement."""
    from PIL import Image

    if not matrix:
        return img
    a, b, c, d = matrix[:4]
    for _ in range((int(page_rotate or 0) // 90) % 4):  # /Rotate turns the page clockwise
        a, b, c, d = b, -a, d, -c
    T = Image.Transpose
    if abs(a) + abs(d) >= abs(b) + abs(c):
        if a < 0 and d < 0:
            return img.transpose(T.ROTATE_180)
        if d < 0:
            return img.transpose(T.FLIP_TOP_BOTTOM)
        return img.transpose(T.FLIP_LEFT_RIGHT) if a < 0 else img
    if b > 0 and c < 0:
        return img.transpose(T.ROTATE_90)
    if b < 0 and c > 0:
        return img.transpose(T.ROTATE_270)
    return img.transpose(T.TRANSVERSE if b > 0 else T.TRANSPOSE)


def is_blank_image(img) -> bool:
    """Practically nothing drawn (an empty scan with a few specks)."""
    g = img.convert("L")
    n = max(1, g.width * g.height)
    lo, hi = g.getextrema()
    if hi - lo < 12:
        return True
    if n < 20000:
        return False
    bg = max(range(256), key=g.histogram().__getitem__)
    marked = sum(v for i, v in enumerate(g.histogram()) if abs(i - bg) > 40)
    return marked / n < 0.0003


def _default_ocr(img) -> tuple[str, float]:
    """The picture is one short piece of text, so only the recogniser runs (the detector misses such small crops)."""
    import numpy as np

    from acx_core.builders.image_translate import _get_rapidocr

    eng = _get_rapidocr()
    if eng is None:
        return "", 0.0
    out = eng(np.asarray(img.convert("RGB"))[:, :, ::-1].copy(), use_det=False, use_cls=False, use_rec=True)
    if hasattr(out, "txts"):  # rapidocr 2.x / 3.x
        txts, scores = list(out.txts or []), list(out.scores or [])
        return (str(txts[0]), float(scores[0])) if txts and scores else ("", 0.0)
    rows = out[0] if isinstance(out, tuple) else out
    return (str(rows[0][-2]), float(rows[0][-1])) if rows else ("", 0.0)


def read_inline_image(img, ocr=None) -> str:
    """Text of a tiny picture, or "" when the reading is not certain."""
    from PIL import Image, ImageOps

    g = ImageOps.autocontrast(img.convert("L"))
    k = max(1, round(48 / max(1, g.height)))
    if k > 1:
        g = g.resize((g.width * k, g.height * k), Image.Resampling.LANCZOS)
    raw = img.convert("L")
    for src, px, py in ((g, 12, 6), (g, 4, 0), (g, 40, 20), (raw, 0, 0)):  # so short a text is sensitive to margins
        pad = Image.new("L", (src.width + 2 * px, src.height + 2 * py), 255)
        pad.paste(src, (px, py))
        text, score = (ocr or _default_ocr)(pad.convert("RGB"))
        text = re.sub(r"\s+", "", text or "")
        if not _READABLE.match(text):
            continue
        if re.search(r"\d", text):  # O/o and l/I next to digits are misread digits
            text = re.sub(r"[lI]", "1", re.sub(r"[Oo]", "0", text))
        limit = 0.8 if re.search(r"\d", text) else (0.55 if not re.search(r"[A-Za-z]", text) else 0.9)
        if score >= limit:
            return text
    return ""


def _codes(chars) -> dict[str, int]:
    """ASCII keeps its own codes (readable even without ToUnicode), other marks get codes from 161 up."""
    other = [c for c in chars if not c.isascii()]
    return {c: (ord(c) if c.isascii() else 161 + other.index(c)) for c in chars}


def _font_object(writer: PdfWriter, chars: list[str]):
    """Helvetica whose codes mean `chars` for every text extractor (ToUnicode)."""
    codes = _codes(chars)
    rows = "\n".join(f"<{codes[ch]:02X}> <{ord(ch):04X}>" for ch in chars)
    cmap = DecodedStreamObject()
    cmap.set_data((
        "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapName /ACX def\n/CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        f"{len(chars)} beginbfchar\n{rows}\nendbfchar\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend"
    ).encode("ascii"))
    names = {"%": "percent", ".": "period", ",": "comma", ":": "colon", ";": "semicolon", "/": "slash", "+": "plus",
             "-": "hyphen", "–": "endash", "—": "emdash", "~": "asciitilde", "(": "parenleft", ")": "parenright",
             "（": "parenleft", "）": "parenright", "《": "guillemotleft", "》": "guillemotright", "、": "comma",
             "，": "comma", "。": "period", "·": "periodcentered", "“": "quotedblleft", "”": "quotedblright"}
    digits = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
    diff = []
    for c in chars:
        glyph = digits[int(c)] if c in "0123456789" else names.get(c, c if c.isascii() and c.isalpha() else "bullet")
        diff += [NumberObject(codes[c]), NameObject("/" + glyph)]
    enc = DictionaryObject({NameObject("/Type"): NameObject("/Encoding"), NameObject("/BaseEncoding"): NameObject("/WinAnsiEncoding"), NameObject("/Differences"): ArrayObject(diff)})
    return writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): enc,
        NameObject("/ToUnicode"): writer._add_object(cmap),
    }))


def _inline_candidates(page, reader) -> list[tuple[int, str, tuple]]:
    ops = ContentStream(page.get_contents(), reader).operations
    found = []
    for i, name, m in _placements(ops):
        w, h = abs(m[0]), abs(m[3])
        if abs(m[1]) + abs(m[2]) < 0.05 * (w + h) and 2.0 <= w <= _MAX_W_PT and _MIN_H_PT <= h <= _MAX_H_PT:
            found.append((i, name, m))
    return found


def _text_shows(operations) -> list[dict]:
    """Every text-showing operation with the position of its line start: {i, x, y, tlm, fresh, last}.
    `fresh`: directly after a positioning operator; `last`: the next text operator positions again."""
    ctm, stack, tlm, lead, fresh, out = _ID, [], _ID, 0.0, False, []
    for i, (a, op) in enumerate(operations):
        if op == b"q":
            stack.append((ctm, lead))
        elif op == b"Q":
            ctm, lead = stack.pop() if stack else (_ID, 0.0)
        elif op == b"cm" and len(a) == 6:
            ctm = _mul(tuple(float(v) for v in a), ctm)
        elif op in (b"BT", b"Td", b"TD", b"Tm", b"T*", b"ET"):
            if out:
                out[-1]["last"] = True
            if op == b"BT":
                tlm = _ID
            elif op == b"Tm":
                tlm = tuple(float(v) for v in a)
            elif op == b"T*":
                tlm = _mul((1, 0, 0, 1, 0, -lead), tlm)
            elif op in (b"Td", b"TD"):
                if op == b"TD":
                    lead = -float(a[1])
                tlm = _mul((1, 0, 0, 1, float(a[0]), float(a[1])), tlm)
            fresh = op != b"ET"
        elif op == b"TL":
            lead = float(a[0])
        elif op in (b"Tj", b"TJ", b"'", b'"'):
            if op in (b"'", b'"'):
                tlm = _mul((1, 0, 0, 1, 0, -lead), tlm)
            m = _mul(tlm, ctm)
            out.append({"i": i, "x": m[4], "y": m[5], "tlm": tlm, "ctm": ctm, "fresh": fresh and op in (b"Tj", b"TJ"), "last": False})
            fresh = False
    return out


def _anchor(shows: list[dict], x: float, y: float, h: float) -> tuple[int, dict] | None:
    """Where in the stream the picture belongs: (index to insert at, neighbouring text operation)."""
    line = [s for s in shows if -0.35 * h - 1 <= s["y"] - y <= 0.6 * h + 1]
    left = [s for s in line if s["x"] < x and s["last"]]
    if left:
        s = max(left, key=lambda v: (v["x"], v["i"]))
        return s["i"] + 1, s
    right = [s for s in line if s["x"] >= x and s["fresh"]]
    if right:
        s = min(right, key=lambda v: (v["x"], v["i"]))
        return s["i"], s
    return None


def build_text_pdf(input_pdf: str, out_path: str, ocr=None) -> dict:
    """Writes `out_path` when at least one tiny picture was read. Returns {'path', 'replaced', 'pages', 'unread'}."""
    res = {"path": "", "replaced": 0, "pages": 0, "unread": 0, "unread_pages": [], "replaced_pages": []}
    reader = PdfReader(input_pdf)
    if reader.is_encrypted:
        return res
    todo: dict[int, list[tuple[int, tuple, str, str]]] = {}
    memo: dict[str, str] = {}
    for pi, page in enumerate(reader.pages):
        try:
            xo = (page.get("/Resources") or {}).get("/XObject")
            if not xo or page.get_contents() is None:
                continue
            cands = _inline_candidates(page, reader)
            if not cands or len((page.extract_text() or "").strip()) < 40:
                continue
            for i, name, m in cands:
                obj = xo.get_object().get(name)
                if obj is None or obj.get_object().get("/Subtype") != "/Image":
                    continue
                img = page.images[name].image
                if img is None:
                    continue
                img = orient_image(img.convert("RGB"), m)
                sig = hashlib.md5(img.tobytes() + repr(img.size).encode()).hexdigest()
                if sig not in memo:
                    memo[sig] = read_inline_image(img, ocr)
                if memo[sig]:
                    todo.setdefault(pi, []).append((i, m, memo[sig], name))
                else:
                    res["unread"] += 1
                    if pi + 1 not in res["unread_pages"]:
                        res["unread_pages"].append(pi + 1)
        except Exception:
            logger.debug("Inline pictures of page %s skipped", pi + 1, exc_info=True)
    if not todo:
        return res

    chars = sorted({c for rows in todo.values() for _i, _m, t, _n in rows for c in t})
    codes = _codes(chars)
    writer = PdfWriter(clone_from=reader)
    font = _font_object(writer, chars)
    for pi, rows in todo.items():
        page = writer.pages[pi]
        stream = ContentStream(page.get_contents(), writer)
        ops = list(stream.operations)
        shows = _text_shows(ops)
        f = FloatObject
        inserts: dict[int, list] = {}
        for i, m, text, _name in sorted(rows, key=lambda r: r[1][4]):
            x, y = m[4] + min(0.0, m[0]), m[5] + min(0.0, m[3])
            w, h = abs(m[0]), abs(m[3])
            at = _anchor(shows, x, y, h)
            inv = _inv(at[1]["ctm"] if at else m)
            if inv is None:
                continue
            size = h / 0.72 if re.search(r"[0-9A-Za-z]", text) else h
            hscale = max(20.0, min(300.0, 100.0 * w / max(0.1, 0.556 * size * len(text))))
            block = [
                ([], b"q"), ([f(0)], b"g"), ([], b"BT"), ([NameObject(_FONT), f(size)], b"Tf"), ([f(hscale)], b"Tz"),
                ([f(v) for v in _mul((1, 0, 0, 1, x, y), inv)], b"Tm"),
                ([ByteStringObject(bytes(codes[c] for c in text))], b"Tj"), ([], b"ET"), ([], b"Q"),
            ]
            if at:  # reading order for extractors that follow the stream: next to the neighbouring words
                block = [([], b"ET")] + block + [([], b"BT"), ([f(v) for v in at[1]["tlm"]], b"Tm")]
                ops[i] = ([], b"n")
            inserts.setdefault(at[0] if at else i, []).extend(block)
            if not at:
                ops[i] = ([], b"n")
            res["replaced"] += 1
        ops = [o for k in range(len(ops) + 1) for o in inserts.get(k, []) + ops[k:k + 1]]
        stream.operations = ops
        page[NameObject("/Contents")] = writer._add_object(stream)
        old = page["/Resources"].get_object()
        new = DictionaryObject(old)
        fonts = DictionaryObject((old.get("/Font") or DictionaryObject()).get_object())
        fonts[NameObject(_FONT)] = font
        new[NameObject("/Font")] = fonts
        still = {n for _i, n, _m in _placements(ops)}
        gone = {n for _i, _m, _t, n in rows} - still
        new[NameObject("/XObject")] = DictionaryObject(
            {k: v for k, v in old["/XObject"].get_object().items() if k not in gone})
        page[NameObject("/Resources")] = new
        res["pages"] += 1
        res["replaced_pages"].append(pi + 1)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmp = out_path + ".tmp"
    with open(tmp, "wb") as fh:
        writer.write(fh)
    if len(PdfReader(tmp).pages) != len(reader.pages):
        os.remove(tmp)
        return {**res, "path": "", "replaced": 0, "pages": 0, "replaced_pages": []}
    os.replace(tmp, out_path)
    res["path"] = out_path
    return res


def cached_text_pdf(input_pdf: str) -> tuple[str, dict]:
    """(path of the working copy or "", info). The copy keeps the file name and lives in _cache/inline/<hash>/."""
    from acx_core.builders.image_translate import rapidocr_available
    from acx_core.paths import page_cache_path

    if not rapidocr_available():
        return "", {}
    h = hashlib.sha256(f"v{_CACHE_VERSION}".encode())
    with open(input_pdf, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    root = os.path.join(os.path.dirname(os.path.dirname(page_cache_path("x"))), "inline", h.hexdigest()[:16])
    out, meta = os.path.join(root, os.path.basename(input_pdf)), os.path.join(root, "info.json")
    if os.path.isfile(meta):
        try:
            with open(meta, encoding="utf-8") as fh:
                info = json.load(fh)
            if not info["replaced"] or os.path.isfile(out):
                return (out if info["replaced"] else ""), info
        except Exception:
            logger.debug("Inline text cache is unreadable, rebuilding", exc_info=True)
    info = build_text_pdf(input_pdf, out)
    os.makedirs(root, exist_ok=True)
    with open(meta, "w", encoding="utf-8") as fh:
        json.dump(info, fh)
    return info["path"], info


def saved_images_are_stale(pdf_path: str, page_images_map: dict) -> bool:
    """True when pictures saved by an older version are mirrored/turned against the page (looks only at their pages)."""
    from PIL import Image

    probe = Image.new("L", (2, 3))
    probe.putdata([0, 40, 80, 120, 160, 200])
    try:
        reader = PdfReader(pdf_path)
        for p_no in sorted(int(k) for k in page_images_map):
            if not 1 <= p_no <= len(reader.pages):
                continue
            page = reader.pages[p_no - 1]
            for m in page_image_matrices(page, reader).values():
                turned = orient_image(probe, m, int(page.rotation or 0))
                if turned.size != probe.size or turned.tobytes() != probe.tobytes():
                    return True
    except Exception:
        logger.debug("Checking saved pictures failed", exc_info=True)
    return False


def set_aside_chunks(progress: dict, output_dir: str, prefix: str, pages: list[int], start_page: int, chunk_size: int,
                     aside_dir: str = "") -> list[int]:
    """Chunks translated before the numbers were readable go back to the queue; their files are renamed, not deleted.
    `progress["retranslate_pending"]` keeps the list, so an interrupted run does not pick the old files up again."""
    done = progress.setdefault("completed", {})
    pending = {int(n) for n in progress.get("retranslate_pending") or [] if str(n) not in done}
    if not progress.get("inline_text_v"):
        new = {(p - 1 - start_page) // chunk_size + 1 for p in pages if p - 1 >= start_page}
        pending |= {n for n in new if str(n) in done}
        progress["inline_text_v"] = 1
    for n in sorted(pending):
        for key in ("completed", "proofread", "chunk_versions"):
            if isinstance(progress.get(key), dict):
                progress[key].pop(str(n), None)
        for fn in os.listdir(output_dir):
            if re.match(rf"^{re.escape(prefix)}_chunk_{n}(?:[._]|$)", fn) and not fn.endswith(".przed_poprawka"):
                dest = aside_dir or output_dir
                os.makedirs(dest, exist_ok=True)
                shutil.move(os.path.join(output_dir, fn), os.path.join(dest, fn + ".przed_poprawka"))
    progress["retranslate_pending"] = sorted(pending)
    return sorted(pending)
