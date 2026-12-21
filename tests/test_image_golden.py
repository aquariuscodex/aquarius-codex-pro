"""Golden set of real illustrations (OpenStax Chemistry 2e, K7 sample): regression of the label pipeline without RapidOCR.

Each fixture tests/fixtures/image_labels/<name>.json holds the raw RapidOCR lines stored in progress.json (key …|v6|ocr),
fixed translations of the labels and the written labels the real OCR read-back rejected in that rebuild. A fake
RapidOCR engine returns those lines, so detection, grouping, rendering and the all-or-nothing rule run on the real
picture. Checked: status of the illustration and reason, number of labels, per-label status, and that the written PNG
differs from the original only inside the label frames (erase box + written text rect).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageOps

from acx_core.builders import image_translate as it

FIXTURES = Path(__file__).parent / "fixtures" / "image_labels"
CASES = sorted(FIXTURES.glob("*.json"))


class FakeRapid:
    """rapidocr_onnxruntime 1.x shape: engine(arr) -> ([[poly, text, score], ...], elapse).
    A call on the whole picture returns the cached lines; calls on crops (direction check of vertical labels)
    replay the recorded real RapidOCR reads ('crop_reads', in call order)."""

    def __init__(self, lines, size, crop_reads=None):
        self.size = size
        self.crop_reads = list(crop_reads or [])
        self.res = []
        for ln in lines:
            l, t, r, b = ln["box"]
            self.res.append([[[l, t], [r, t], [r, b], [l, b]], ln["text"], ln["score"]])

    def __call__(self, arr, **kwargs):
        if (arr.shape[1], arr.shape[0]) == self.size:
            return (self.res, 0.0)
        read = self.crop_reads.pop(0) if self.crop_reads else []
        w, h = arr.shape[1], arr.shape[0]
        return ([[[[0, 0], [w, 0], [w, h], [0, h]], t, s] for t, s in read], 0.0)


def _allowed_mask(size, labels):
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    for lb in labels:
        for key in ("rect", "erase_box"):
            box = lb.info.get(key)
            if box:
                d.rectangle(tuple(box), fill=255)
    return mask


def test_golden_set_is_present():
    assert len(CASES) >= 6
    assert any("rotations" in json.loads(p.read_text(encoding="utf-8"))["expected"] for p in CASES)  # vertical label case
    for fx in CASES:
        assert (FIXTURES / json.loads(fx.read_text(encoding="utf-8"))["image"]).is_file()
    assert (FIXTURES / "ATTRIBUTION.txt").is_file()


@pytest.mark.parametrize("fx_path", CASES, ids=[p.stem for p in CASES])
def test_golden_illustration(fx_path, tmp_path):
    fx = json.loads(fx_path.read_text(encoding="utf-8"))
    src = FIXTURES / fx["image"]
    exp = fx["expected"]
    with Image.open(src) as im:
        orig = im.convert("RGB")
    labels, model, status = it.detect_image_labels_ocr(orig, FakeRapid(fx["ocr_lines"], orig.size, fx.get("crop_reads")))
    assert model == "rapidocr" and status == ("ok" if exp["labels"] else "none")
    assert len(labels) == exp["labels"]
    if "rotations" in exp:  # vertical labels: direction chosen from the two rotated reads
        assert [lb.info.get("rotate", 0) for lb in labels] == exp["rotations"]
    for lb in labels:
        lb.translation = fx["translations"].get(lb.text, "")
    reject = set(fx.get("readback_reject") or [])
    out = tmp_path / fx["image"]
    res = it.replace_image_labels_safe(str(src), str(out), labels, target_lang="pl",
                                       verify_fn=lambda im, rect, tr: tr not in reject)
    assert ("applied" if res.get("applied") else "kept_original") == exp["status"]
    assert res.get("reason", "") == exp["reason"]
    assert [lb.status for lb in labels] == exp["statuses"]
    with Image.open(out) as im:
        new = im.convert("RGB")
    assert new.size == orig.size
    if not res.get("applied"):
        assert out.read_bytes() == src.read_bytes()  # all or nothing: the original, byte for byte
        return
    diff = ImageChops.difference(orig, new).convert("L").point(lambda v: 255 if v else 0)
    assert diff.getbbox() is not None  # something was written
    outside = ImageChops.multiply(diff, ImageOps.invert(_allowed_mask(orig.size, labels)))
    assert outside.getbbox() is None, f"pixels changed outside the label frames: {outside.getbbox()}"
