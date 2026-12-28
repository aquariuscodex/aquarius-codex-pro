"""Recurring headings get one translation; pictures without print are not sent to AIOCR; numbering of a titled part."""
from __future__ import annotations

from PIL import Image, ImageDraw

from acx_core.builders import aiocr_adapter as ad
from acx_core.builders import image_translate as it
from acx_core.builders.toc_builder import apply_toc_numbering
from acx_core.quality import heading_labels as hl

LATIN = "The quick brown fox jumps over the lazy dog. " * 12


def _book(tmp_path, names):
    files, src = {}, {}
    for i, n in enumerate(names, 1):
        p = tmp_path / f"c{i}.html"
        p.write_text(f"<html><body><h2>Rozdział {i}</h2><p>tekst</p><h2>{n}</h2><p>opis</p></body></html>", encoding="utf-8")
        files[i], src[i] = str(p), f"Chapter title {i}\ntext of the chapter.\n大意\nmore text, here."
    toc = [[1, f"{i}. Rozdział {i}", i, f"Chapter title {i}"] for i in files]
    return files, src, toc


def test_jeden_naglowek_w_calej_ksiazce(tmp_path):
    files, src, toc = _book(tmp_path, ["Streszczenie", "Nieostrożny", "Streszczenie", "Główna myśl", "Streszczenie", "Ogólny sens"])
    assert hl.unify_headings(files, src, toc, {}) == ("大意", "Streszczenie", 3)
    text = "".join(open(p, encoding="utf-8").read() for p in files.values())
    assert text.count("<h2>Streszczenie</h2>") == 6 and all(f"<h2>Rozdział {i}</h2>" in text for i in files)
    assert hl.unify_headings(files, src, toc, {}) == ("大意", "", 0)
    files, src, toc = _book(tmp_path, ["Streszczenie", "Nieostrożny"] * 3)
    assert hl.unify_headings(files, src, toc, {"大意": "Główna myśl"})[1:] == ("Główna myśl", 6)


def test_zwykla_ksiazka_bez_zmian(tmp_path):
    files, src, toc = _book(tmp_path, ["Wstęp", "Bitwa", "Powrót", "Dom", "List"])
    src = {i: f"Chapter title {i}\nHeading number {i * 'x'}\ntext." for i in src}
    before = [open(p, encoding="utf-8").read() for p in files.values()]
    assert hl.unify_headings(files, src, toc, {}) == ("", "", 0)
    assert before == [open(p, encoding="utf-8").read() for p in files.values()]


def test_portret_i_kaligrafia_zostaja_w_oryginale(tmp_path, monkeypatch):
    imgs = tmp_path / "img"
    (imgs / "_orig_img").mkdir(parents=True)
    for n in ("portret.png", "schemat.png"):
        im = Image.new("RGB", (900, 400), "white")
        ImageDraw.Draw(im).rectangle((10, 10, 90, 90), fill="black" if n[0] == "p" else "red")
        im.save(imgs / "_orig_img" / n)
        Image.new("RGB", (900, 400), "blue").save(imgs / n)
    monkeypatch.setattr(it, "rapidocr_available", lambda: True)
    monkeypatch.setattr(it, "rapidocr_lines", lambda im, **k: [
        {"text": "弘描中华", "score": 0.68}] if im.getpixel((50, 50))[0] < 50 else [{"text": "Oxygen", "score": 0.99}])
    seen = []

    class Api:
        AIOCR_API_VERSION = "1"

        @staticmethod
        def audit_images(paths, cfg=None):
            return []

        @staticmethod
        def translate_images(paths, out, cfg=None, **k):
            seen.extend(p.replace("\\", "/").rsplit("/", 1)[-1] for p in paths)
            return [{"plik": seen[-1], "status": "bez_zmian", "liczba_napisow": 0}]

    prog = {"translated_images": {f"portret.png|pl|{ad.AIOCR_CACHE_VERSION}|ai": {"status": "applied", "replaced": 2}}}
    html = ['<img src="img/portret.png"/><img src="img/schemat.png"/>']
    eng = [{"name": "L", "api_url": "http://127.0.0.1:1/v1", "api_key": "x", "model_id": "m-vl"}]
    ad.translate_book_images_aiocr(html, str(imgs), "pl", "Polish", eng, progress=prog, api_module=Api, source_sample=LATIN)
    assert seen == ["schemat.png"]
    assert Image.open(imgs / "portret.png").getpixel((300, 300)) == (255, 255, 255)  # captions written earlier are gone


def test_bramka_nie_dziala_dla_pism_ktorych_ocr_nie_zna(monkeypatch):
    monkeypatch.setattr(it, "rapidocr_available", lambda: True)
    assert ad.printed_text_gate("Война и мир, том первый. " * 30) is None and ad.printed_text_gate("") is None
    assert ad.printed_text_gate(LATIN) is not None and ad.printed_text_gate("孙子兵法全集" * 60) is not None


def test_czesc_o_tytule_ksiazki_ma_numer():
    toc = [[1, "Wprowadzenie", 1, "a"], [1, "Sztuka wojny", 17, "b"], [2, "O planowaniu", 17, "c"], [1, "Ocena", 167, "d"]]
    assert [t[1] for t in apply_toc_numbering(toc, book_titles=["Sztuka wojny"])] == [
        "Wprowadzenie", "1. Sztuka wojny", "1.1. O planowaniu", "2. Ocena"]


# signatures of two different portraits (pages 169 and 170 of "The Art of War") that used to pass for one picture
PORTRAIT_169 = (3485892113137725538, 7016829121571906290, tuple(map(float, bytes.fromhex(
    "f7f8f8f8f7b35d84cee7f0f7f8f8f7f8f8f8f8f8f7ba7fe5f6f7f6f7f8f8f7f8f9f8f9f9e997a4f6f5f7f7f6f8f8f7f8f9f9f9f8bcc8d2f4eaf0f1f0f9f8f7f8f8f9f9e98de3f3f6f2f4f4f4f8f8f7f8f9f9f8c9b0f2f5f8f9f3f4f7f9f8f7f8f9f9f9f6f7e3e3f8f0d2e0f6f9f8f8f8f8f9f9f8edc2f4f7f5f1f3f7f8f7f7f8f9f9f8f2ba91f1f7f3afb6eef7f7f7f8f8f8f5e9a67ee6f7f5a38de0ecf7f7f8f8f7f7f4b768c8f5f09a9fe9e9f0f7f8f7f8f5eecd6e9aebd37ac3f0e5f2f4f8f4f7f3e9d88c63b29069d5f1e2f1f2f5f5f7f2e2d4c2626e688cecf6e7ebf4f4f5f6f1e2dde98b706dc7f7f8eee9f6f8f5f6f3e2e8e7915e9eebf8f8f5e9f4f8"))), 1.193782383419689, bytes.fromhex(
    "f5f5f7f7f7f8f7f7f6f3de6f433e424969b8c9bedff6f5f6f8f7f6f5f5f5f6f6f6f6f6f8f7f8f7f7f7f7ee7651474fa8f0f4f5f4f1f3f6f7f8f8f8f7f7f6f7f7f7f6f6f8f7f7f5f7f7f6f38f2765e5f4f4f6f6f5f5f3f4f6f8f7f7f5f6f6f8f6f7f6f6f7f7f8f5f8f6f6f27f37cbf4f5f5f7f6f6f6f6f5f6f8f7f7f6f6f6f6f6f8f8f7f7f8f8f9f9f7f6b53e49e8f8f7f7f7f7f7f7f6f6f7f7f8f7f6f5f7f6f8f8f8f8f7f7f9f8f7f8eb48be34d5f5f6f0e8f5f6f7f3ebf5f7f8f7f5f5f6f7f7f7f8f8f8f8f8f7f8f89785f5b4bef7f7f6f7f7f7f8f7f6f6f9f7f7f6f6f7f7f7f8f8f9f8f7f9f9f8f03fc4f8f3bff6f7d7c6c6f7f7d0c8f6f7f7f7f7f6f7f7f7f7f7f7f8f8f8f7f6ae2ce3f7f7e5f6f6f6f3eef7f7f2f3f6f7f9f7f6f6f7f8f6f7f7f6f9f8f8f7e95258f6f7f6f1f7f7f7f7f8f7f8f6f6f7f6f8f7f6f6f6f7f8f8f8f7f8f8f9f46c359ef6f6f7f6f8f8f9f8f8f6f8f5f7f7f7f8f6f6f5f7f6f6f8f8f9f9f7f9cabbcae9f7f4f7f8f6f8f8f8f8f4f9f4f7f7f8f8f8f6f7f7f7f7f8f7f9f9f8f8f8f7f8f8f7c7aff6f6f7f7f8b0a9c0dcf6f7f8f8f7f6f5f5f6f7f7f8f8f8f9f7f6f7f8f7f5cccaf6f7f6f7e1ade8ebd7f5f6f6f8f6f7f7f7f8f8f7f8f8f9f9f8f8f8f8f6b6ecf7f7f7f7f7f6f7f2f0f7f7f7f7f8f7f6f7f7f7f8f7f7f8f8f8f9f7f8f6f361bcf6f5f6f5f5f5f5f5f5f5f5f7f7f7f7f4f5f6f5f7f7f7f8f8f8f8f8f6f5bf49abf4f6f7f6f5f6d6a9adecf6f6f6f7f7f4f6f6f6f7f9f8f7f9f7f8f8f2b8623da1f5f6f6f7f7f4984369aac7f5f7f7f6f4f6f6f6f8f6f7f7f8f5f7debcec5c4daff1f4f6f6f7f6d36769a8e2d7f1f7f6f5f6f6f6f7f6f6f7f8f5f0f0f5eb4c3581d2f3f5f5f7f6d35d4f93e1e5c6edf6f7f5f6f6f7f8f6f7f5f6f7f4f3e9603b5cb8f1f1f5f6f6ce534acae7ebe6e8f1f5f6f6f7f7f7f6f7f5f5f5f5f4e18e495492e9f3f6f5f3ab5e60e5eae5e4efe2edf7f6f6f8f7f7f7f7f6eef5f0dcc3504f87c8f5f6f3d1865a76f4f4e4dedef6eaf2f7f7f8f6f5f7f7f6f0f2e8cfd555485299e3f4f39d524ea5f3f4ece9dcf7f4e9f6f8f8f4f0f5f6f3eff2e3bee08a423c549ff2ce633945bfe9f2f1cbd1f3f5f2eaf7f6eff5f6f6f4ecf3dfd7e9cf574b3e89c07f4d4258dce9f2f5dbe7e6f6f5e9f1f6eef5f7f6f4e7f4d1b9dee3784136525d5c494b7ce4f2f4f6e6e9dcf5f5f4e7f6f3f6f6f6f6e0f3d5a1ddeec24b5245695e4a51c6f1f6f5f6f4d0d6f3f4f5f4f7f4f3f5f6f3e4eed9b8eaefe671537166545175e8f6f6f6f7f6d4e5f0f5f6f6f7f4f3f4f6f7f3dde5bdf6f7f5c254724d4b53d9e9f9f8f7f7f8e1f0dff6f5f7f8f5f3f5f5f7f7d5f1c6f6f7f3a377494155b9def4f8f8f7f7f7f3e6dbf6f4f6f7f5f4f5f6f6f7ccefc9f5f6b6835d444388e7e5f5f8f6f8f8f7f5e7dff5f5f7f9"))
PORTRAIT_170 = (4066865263300888928, 8098717245006203304, tuple(map(float, bytes.fromhex(
    "fffffffffff1efccbdbbcce5ecfffffffffffffffff2b8adcfd1b6a6d9fffffffffffffffdd89cdaf6f9fdeeeafffffffffffffff5dcbfdeefdeeef1e9fdfffffffffffff1dfe9fafdedeae7e1f9fefffffffffff3d3e1f5fffaeef3eef6f2eefffffffffcddb0e7ffe0c1d8e3f6eff4fffffffffaf4cfdffcd2e4d8def7f1fbfffffcf8edf0f2e6f9e3d1bed5f7f4fefffefbfbeee8f7f9f8cc9291bffcfffffffffffbf2dfefeaece9b695a4daf7fffffffffaf5dfdcecfaf8eee8e8ecf2f8fffffff7ecf0f9fff9f3f6f2fdfffff7fffff8f4fafffef7f7fbe9f0fdfffffffffaf6fefffcf4f9fef1f2fffffffffffffefffffcf2fbfffaf5ffffffffffff"))), 0.9378723404255319, bytes.fromhex(
    "ffffffffffffffffffffffc3c7ff96dffef8fffcfffdf5ddc9ffffffffffffffffffffffffffffffffffffb4ffffc94511240b0b3676d1ff99f5feffffffffffffffffffffffffffffffffeac3760a1b316363480902033f9cfdffffffffffffffffffffffffffffffffffe5400b2ec1ffffffffe89d3b1428fffffffffffffffffffffffffffffffffffd91471ca5ffffffffffffffffd58ffffffffffffffffffffffffffffffffff6d563232471fffec9feffffffffffe0f3ffffffffffffffffffffffffffffffd4eb7b7b3d46feff6d68b6fefffbffffd8ffffffffffffffffffffffffffffffd5cacabd998dfffff9e3cacab3d4a2bb9bffffffffffffffffffffffffffffffd8d2bbb5d5efffffffd2b797dbffae8ceeffffffffffffffffffffffffffffffcc7cdec2eaffffffffe7d6ddf7ffaabbd7e9ffffffffffffffffffffffffffffc59bbefecdf5fffffffffff7f8ffdbddf4e3cacfd2f8fffffffffffffffffffff77391f282dcfffffffffab1d2fbd9fdc6fffffff2b3b2ffffffffffffffffffffb26d4b2bb5ffffffffd8a47bbeb3e1cfcffeffd9f0fffffffffffffffffdfffffbd26726b3fffffff253286ecf6e8fe9fcd9e3b0d0ffffffffffffffffffffffcdebe239a1ffffffa93be7c8c9d76ed2faffe8c4feffffffffffffffffffffdbfce2ff736ef9ffff94cdffbe7eb5d8d7d4faffdeffffffffffffffffffffeec4ffdcffed5dd8ffffdddaffe8c0957addffd8e9dcffffffffffffffefdbdbeeabeccbffe6f0e3eae5f394634d5150a991ffffebe7fffffffffff4e0edffffcfefd7cdffdffffefff7d9372a4e2b3542fbffffffffffffffffffffffffffffc3ffbabdffd7ffebfaf6e55708090e160bbcffffffffffffffffffffffffffffb9ffc8a2ffebfbfdbad3ecc62c06181b293fd6ffffffffffffffffffffffffffbeffcf9efcbfc688cce3caecf97b1b0e233a6b7cdaffffffffffffffffffffffc2ffe777abc1adcffffffffff2bde5b1b4c5bdd2b3d4ffffffffffffffffffffc5ffff8b98cbf2fffffffff1b4fffcfffffffffffff7d0ffffffffffffffffffb5ffd0b3f7fffffeffffebc0ffffc3fffffffffffffff7d7ffffffffffffffff95c9f6ffffffffffffd6d8ffffd9e9dcf0ffffffffffffe4ffffffffffffe2c5f5ffffffffffffffcbeefffff3cdbaceffffffffffffffffffffffffffcde0fffffffffffffff4c3faffffffbab4f0fffffffffffffffffffffffffac1f4ffffffffffffffdfceffffffffcfa1feffffffffffffffffffffffffffd4fdffffffffffffffcbe3fffffffff4bbfffffffffffffffffffffffffffffffffffffffffffff3c1f7ffffffffffc0ffffffffffffffffffffffffffffffffffffffffffffdfcfffffffffffffd5f3fffffffffffffffffffffeffff"))


def test_dwa_rozne_portrety_to_nie_duplikat(tmp_path):
    from acx_core.extractors.image_layout import _compute_image_sig, _is_duplicate_visual_sig

    assert _is_duplicate_visual_sig(PORTRAIT_170[:4], [PORTRAIT_169[:4]])  # the coarse signature alone is fooled
    assert not _is_duplicate_visual_sig(PORTRAIT_170, [PORTRAIT_169])
    im = Image.new("RGB", (900, 1130), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((250, 80, 650, 420), fill=(60, 60, 60))
    d.rectangle((100, 600, 500, 900), fill=(140, 140, 140))
    im.save(tmp_path / "a.png")
    im.crop((20, 20, 880, 1100)).resize((600, 750)).save(tmp_path / "kopia.jpg", quality=60)
    a, kopia = (_compute_image_sig(str(tmp_path / n)) for n in ("a.png", "kopia.jpg"))
    assert _is_duplicate_visual_sig(kopia, [a])


def test_qwen_czyta_gemma_tlumaczy(tmp_path, monkeypatch):
    (tmp_path / "aiocr_silniki.json").write_text(
        '{"domyslny": "z", "zestawy": {"z": {"oczy": "qwen/qwen3-vl-4b", "tlumacz": "g"}}}', encoding="utf-8")
    api_file, gemma = str(tmp_path / "aiocr_api.py"), "google/gemma-4-12b-qat"
    eng = [{"name": "Local", "api_url": "http://127.0.0.1:1234/v1", "api_key": "x", "model_id": gemma}]
    cfg = ad.build_aiocr_cfg(vision_chain=eng, text_chain=eng)
    monkeypatch.delenv("AQUARIUS_AIOCR_VISION_MODEL", raising=False)
    monkeypatch.setattr(ad, "_server_models", lambda *a: [gemma, "qwen/qwen3-vl-4b"])
    out = ad.split_eyes_and_translator(cfg, api_file)
    assert (out["vision_model"], out["translate_model"]) == ("qwen/qwen3-vl-4b", gemma)
    monkeypatch.setattr(ad, "_server_models", lambda *a: [gemma])
    assert ad.split_eyes_and_translator(cfg, api_file)["vision_model"] == gemma  # not installed: as before
    cloud = {**cfg, "api_url": "https://example.com/v1"}
    assert ad.split_eyes_and_translator(cloud, api_file) == cloud
