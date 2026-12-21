"""Stage 7: illustration report of the Analyzer (read-only over progress.json + _orig_img + written pictures)."""

from __future__ import annotations

import json
import pathlib

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _book(tmp_path):
    book = tmp_path / "RE_HY_Book_PL"
    imgs = book / "Book"
    (imgs / "_orig_img").mkdir(parents=True)
    for name, col in (("strona_001_img_1.png", (200, 0, 0)), ("strona_002_img_1.png", (0, 200, 0)),
                      ("strona_003_img_1.png", (0, 0, 200)), ("strona_004_img_1.png", (90, 90, 90))):
        Image.new("RGB", (160, 90), col).save(imgs / name)
    Image.new("RGB", (160, 90), (255, 255, 255)).save(imgs / "_orig_img" / "strona_001_img_1.png")
    Image.new("RGB", (160, 90), (255, 255, 255)).save(imgs / "_orig_img" / "strona_002_img_1.png")
    ti = {
        # old rebuild (v5) is ignored when a newer version exists
        "strona_001_img_1.png|pl|v5|ocr": {"status": "kept_original", "labels": []},
        "strona_001_img_1.png|pl|v6|ocr": {
            "status": "applied", "engine": "rapidocr", "replaced": 2, "total": 3,
            "labels": [{"text": "Molar mass", "translation": "Masa molowa", "status": "replaced", "readback": "Masa molowa"},
                       {"text": "KCl", "translation": "KCl", "status": "same"},
                       {"text": "Gas <b>", "translation": "Gaz <b>", "status": "replaced"}]},
        "strona_002_img_1.png|pl|v6|ocr": {
            "status": "kept_original", "engine": "rapidocr", "replaced": 0, "total": 2,
            "labels": [{"text": "Drop of oil", "translation": "Kropla oleju", "status": "verify_failed", "readback": "Kropla"},
                       {"text": "Signal", "translation": "Sygnał", "status": "rolled_back"}]},
        "strona_003_img_1.png|pl|v6|ocr": {"status": "no_text", "engine": "rapidocr"},
    }
    (book / "Book_PL_progress.json").write_text(json.dumps({"translated_images": ti}), encoding="utf-8")
    return book


def test_image_report_summary_reasons_and_html(tmp_path):
    from acx_analyzer.image_report import build_image_report

    book = _book(tmp_path)
    out = tmp_path / "report.html"
    res = build_image_report(str(book), str(out))
    assert res["ok"] and res["path"] == str(out)
    s = res["summary"]
    assert (s["total"], s["applied"], s["labels"], s["kept_original"], s["no_text"], s["unchecked"]) == (3, 1, 2, 2, 1, 1)
    page = out.read_text(encoding="utf-8")
    assert "strona_004_img_1.png" in page  # picture without a cache entry is listed
    assert "Masa molowa" in page and "odczyt kontrolny niezgodny" in page and "„Drop of oil”" in page
    assert "Gas &lt;b&gt;" in page and "Gas <b>" not in page  # texts are escaped
    assert page.count("data:image/jpeg;base64,") >= 3  # before/after thumbnails embedded (standalone file)
    assert "v5|ocr" not in page
    # read-only: the book folder is unchanged except nothing (out_path was given)
    assert sorted(p.name for p in book.iterdir()) == ["Book", "Book_PL_progress.json"]


def test_image_report_default_location_and_errors(tmp_path):
    from acx_analyzer.image_report import build_image_report

    book = _book(tmp_path)
    res = build_image_report(str(book))
    assert res["ok"] and pathlib.Path(res["path"]).parent == book / "_ACX_analizy"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert build_image_report(str(empty))["ok"] is False
    (empty / "x_progress.json").write_text("{}", encoding="utf-8")
    r = build_image_report(str(empty))
    assert r["ok"] is False and "RapidOCR" in r["error"]


def test_analyzer_gui_exposes_image_report_button():
    import gui_analiza_launcher as ga

    assert hasattr(ga.AnalyzerGUIAPI, "build_image_report")
    html = (ROOT / "acx_gui/ui/analyzer/index.html").read_text(encoding="utf-8")
    js = (ROOT / "acx_gui/ui/analyzer/app.js").read_text(encoding="utf-8")
    assert 'id="btn-image-report"' in html and "openImageReport()" in html
    assert "async function openImageReport()" in js and "pywebview.api.build_image_report" in js
    for code in ("pl", "en", "ru", "zh"):
        d = json.loads((ROOT / f"acx_gui/i18n/analyzer_{code}.json").read_text(encoding="utf-8"))
        for k in ("btn_book_images", "tip_image_report_t", "tip_image_report_b", "img_report_t", "img_report_ok_b",
                  "img_report_err_t"):
            assert d.get(k), (code, k)
