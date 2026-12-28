"""Number check of the quality gate: real mistakes are reported, other ways of writing the same number are not."""
from __future__ import annotations

import pytest

from acx_core.quality import number_check as nc


def _cmp(src, tr):
    r = nc.compare_numbers(src, tr)
    return [t for t, _ in r["missing"]], [t for t, _ in r["extra"]]


def test_bledy_ze_sztuki_wojny():
    miss, extra = _cmp("日文本《孙子兵法》出现于公元1660年。著作已在100种以上。",
                       "Japońska wersja ukazała się w 760 roku. Opublikowano ponad tysiąc książek.")
    assert miss == ["1660", "100"] and extra == ["760"]


@pytest.mark.parametrize("src,tr", [
    ("It cost 1,250,000 dollars and 3.14 percent.", "Kosztowało to 1 250 000 dolarów i 3,14 procent."),
    ("早在公元前五百年，共十三篇，二十五人", "Już w 500 roku p.n.e., 13 rozdziałów, 25 ludzi"),
    ("He had twenty-five men and three hundred horses.", "Miał 25 ludzi i 300 koni."),
    ("In the 1950s, in the 19th century, in 1914-18.", "W latach 50. XX wieku (1950), w XIX wieku, w latach 1914–1918."),
    ("There were 12 men, 100 horses and 40 dogs.", "Było dwunastu ludzi, sto koni i czterdzieści psów."),
    ("water 10³ kg, x² and 6.02 × 10²³", "woda $10^{3}$ kg, $x^2$ i $6{,}02 \\times 10^{23}$"),
    ("Page text\n128\nmore text [131] see Figure 25 and page 77.\n 12. A question", "Tekst strony, dalszy tekst. Pytanie"),
    ("sulfate SO4 2- and peroxide O2 2-", "siarczan $SO_4^{2-}$ i nadtlenek $O_2^{2-}$"),
    ("about 5 000 000 people", "około 5 mln ludzi"),
])
def test_inny_zapis_tej_samej_liczby(src, tr):
    assert _cmp(src, tr) == ([], [])


def test_numery_stron_i_zywa_pagina_nie_sa_bledem():
    src, html, rng = {}, {}, {}
    for i in range(1, 13):
        src[i] = f"HISTORY OF CHINA {i * 5 + 21} text goes on here and on.\nFM 2176 MANUAL in {1800 + i}"
        year = 1800 + i if i != 7 else 1955
        html[i] = f"<html><body><h2>7.{i + 10} Tytuł</h2><p>tekst idzie dalej i dalej, a potem jest rok {year} i koniec</p></body></html>"
        rng[i] = (i * 5 - 4, i * 5)
    res = nc.check_book(src, html, rng)
    assert {i for i, r in res.items() if r["missing"] or r["extra"]} == {7}
    assert [t for t, _ in res[7]["missing"]] == ["1807"] and [t for t, _ in res[7]["extra"]] == ["1955"]


def test_raport_i_podsumowanie(tmp_path, capsys):
    f = tmp_path / "K_PL_chunk_1.html"
    f.write_text("<p>Bitwa odbyła się w 1411 roku pod Grunwaldem i była wielka.</p>", encoding="utf-8")
    line = nc.run_after_gate({1: str(f)}, {1: "The battle was fought in 1410 near Grunwald."}, {1: (1, 5)}, str(tmp_path / "b"), "K")
    assert "2 do sprawdzenia" in line and "1410" in capsys.readouterr().out
    text = (tmp_path / "b" / nc.REPORT_NAME).read_text(encoding="utf-8")
    assert "str. 1–5" in text and "**1411**" in text and "Grunwald" in text
    f.write_text("<p>Bitwa odbyła się w 1410 roku pod Grunwaldem i była wielka.</p>", encoding="utf-8")
    assert "✅" in nc.run_after_gate({1: str(f)}, {1: "The battle was fought in 1410 near Grunwald."}, {1: (1, 5)}, str(tmp_path / "b"))
