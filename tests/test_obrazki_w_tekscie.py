"""Numbers kept as tiny pictures, mirrored pictures, empty bookmark pages, numerals in chapter titles."""
from __future__ import annotations

import os

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject,
)

from acx_core.builders.toc_extract import drop_absent_bookmarks
from acx_core.extractors import inline_images as ii
from acx_core.extractors.layout_cleaner import fix_toc_title_term_misspellings
from acx_core.extractors.media_extractor import extract_pdf_images


def _image(w, h, draw):
    im = Image.new("L", (w, h), 255)
    draw(ImageDraw.Draw(im), w, h)
    st = DecodedStreamObject()
    st.set_data(im.tobytes())
    st.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/Width"): NumberObject(w), NameObject("/Height"): NumberObject(h),
        NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8),
    })
    return st


def _pdf(path, stream: bytes, images: dict):
    w = PdfWriter()
    page = w.add_blank_page(width=300, height=400)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)}),
        NameObject("/XObject"): DictionaryObject({NameObject(k): w._add_object(v) for k, v in images.items()}),
    })
    c = DecodedStreamObject()
    c.set_data(stream)
    page[NameObject("/Contents")] = w._add_object(c)
    w.write(str(path))
    return str(path)


TEXT = (b"BT /F1 11 Tf 40 350 Td (In the year) Tj 85 0 Td (BC the king called the general to court.) Tj "
        b"-85 -14 Td (He came with thirteen chapters of his book.) Tj ET ")


def _digits(d, w, h):
    d.rectangle((4, 4, w // 3, h - 5), fill=0)


def _top_dark(d, w, h):
    d.rectangle((0, 0, w, h // 4), fill=0)


def test_liczba_obrazek_trafia_miedzy_slowa(tmp_path):
    src = _pdf(tmp_path / "a.pdf", TEXT + b"q 18 0 0 -8 102 358 cm /I1 Do Q", {"/I1": _image(76, 34, _digits)})
    out = str(tmp_path / "work" / "a.pdf")
    info = ii.build_text_pdf(src, out, ocr=lambda im: ("512", 0.99))
    assert (info["replaced"], info["pages"], info["unread"]) == (1, 1, 0)
    text = " ".join(PdfReader(out).pages[0].extract_text().split())
    assert "In the year 512 BC the king" in text.replace("year512", "year 512").replace("512BC", "512 BC")
    assert "He came with thirteen" in text
    assert not list(PdfReader(out).pages[0].images)
    import pypdfium2 as pdfium
    seen = pdfium.PdfDocument(out)[0].get_textpage().get_text_bounded()
    assert "512" in seen and "thirteen" in seen
    assert len(list(PdfReader(src).pages[0].images)) == 1  # the original is untouched


def test_niepewny_odczyt_zostaje_i_jest_zgloszony(tmp_path):
    src = _pdf(tmp_path / "a.pdf", TEXT + b"q 18 0 0 8 102 350 cm /I1 Do Q", {"/I1": _image(76, 34, _digits)})
    info = ii.build_text_pdf(src, str(tmp_path / "w.pdf"), ocr=lambda im: ("5I2", 0.3))
    assert info["path"] == "" and info["unread_pages"] == [1]


@pytest.mark.parametrize("cm,spot", [
    (b"200 0 0 100 50 100", "top"), (b"200 0 0 -100 50 200", "bottom"), (b"-200 0 0 -100 250 200", "bottom"),
    (b"0 200 -100 0 200 50", "left"), (b"0 -200 100 0 50 300", "right"),
])
def test_obrazek_taki_jak_na_stronie(tmp_path, cm, spot):
    src = _pdf(tmp_path / "a.pdf", b"q " + cm + b" cm /I1 Do Q", {"/I1": _image(200, 100, _top_dark)})
    n, mp = extract_pdf_images(src, str(tmp_path / "img"))
    assert n == 1
    im = Image.open(os.path.join(tmp_path, "img", mp[1][0])).convert("L")
    w, h = im.size
    pts = {"top": (w // 2, 3), "bottom": (w // 2, h - 4), "left": (3, h // 2), "right": (w - 4, h // 2)}
    assert {k for k, p in pts.items() if im.getpixel(p) < 100} >= {spot}
    opposite = {"top": "bottom", "bottom": "top", "left": "right", "right": "left"}[spot]
    assert im.getpixel(pts[opposite]) > 200


def test_pusty_skan_nie_jest_ilustracja(tmp_path):
    src = _pdf(tmp_path / "a.pdf", b"q 100 0 0 100 50 100 cm /I1 Do Q",
               {"/I1": _image(400, 400, lambda d, w, h: d.point((5, 5), fill=0))})
    assert extract_pdf_images(src, str(tmp_path / "img"))[0] == 0


def test_zakladki_bez_strony_w_pliku(tmp_path):
    src = _pdf(tmp_path / "a.pdf", TEXT.replace(b"In the year", b"Foreword"), {})
    toc = [[1, "Cover", 1], [1, "Copyright page", 1], [1, "Foreword", 1], [1, "Part", 1], [2, "Sub", 1], [1, "End", 7]]
    kept, gone = drop_absent_bookmarks(toc, src)
    assert [t[1] for t in kept] == ["Foreword", "Part", "Sub", "End"] and gone == ["Cover", "Copyright page"]
    two = [[1, "Cover", 1], [1, "Foreword", 1]]
    assert drop_absent_bookmarks(two, src) == (two, [])


def test_liczebnik_to_nie_literowka():
    toc = [[2, "Rozdział o dziewięciu zmianach", 92], [2, "Chwyty na Manikinie", 3]]
    ch = fix_toc_title_term_misspellings(toc, {"a": "Sunzi z komentarzami dziesięciu mistrzów", "b": "Manekin"})
    assert toc[0][1] == "Rozdział o dziewięciu zmianach"
    assert ch and toc[1][1].startswith("Chwyty na Manekin")


def test_do_ponowienia_ida_tylko_paczki_z_liczbami(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for n in (1, 2, 3, 11):
        (out / f"K_PL_chunk_{n}_fallback.html").write_text("x", encoding="utf-8")
    prog = {"completed": {str(n): "x" for n in (1, 2, 3, 11)}, "proofread": {"1": True, "2": True}}
    assert ii.set_aside_chunks(prog, str(out), "K_PL", [2, 11], 0, 5) == [1, 3]
    assert sorted(prog["completed"]) == ["11", "2"] and prog["proofread"] == {"2": True}
    assert sorted(f for f in os.listdir(out) if f.endswith(".html")) == ["K_PL_chunk_11_fallback.html", "K_PL_chunk_2_fallback.html"]
    # interrupted run: a restored old file of a pending chunk is set aside again; a finished chunk is left alone
    prog["completed"]["1"] = "new"
    (out / "K_PL_chunk_3_fallback.html").write_text("old", encoding="utf-8")
    assert ii.set_aside_chunks(prog, str(out), "K_PL", [2, 11], 0, 5) == [3]
    assert "1" in prog["completed"] and not (out / "K_PL_chunk_3_fallback.html").exists()


def test_stare_odwrocone_grafiki_sa_wykrywane(tmp_path):
    for k, cm, want in (("a", b"200 0 0 -100 50 200", True), ("b", b"200 0 0 100 50 100", False)):
        src = _pdf(tmp_path / f"{k}.pdf", b"q " + cm + b" cm /I1 Do Q", {"/I1": _image(200, 100, _top_dark)})
        assert ii.saved_images_are_stale(src, {"1": ["strona_001_img_1.png"]}) is want
