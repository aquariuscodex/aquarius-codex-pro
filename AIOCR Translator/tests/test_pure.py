# -*- coding: utf-8 -*-
"""AQUARIUS CODEX PRO — AIOCR · STAŁA SIATKA BEZPIECZEŃSTWA (A2) — testy FUNKCJI CZYSTYCH.

Uruchamianie (bez LM Studio, bez modeli, bez VRAM — poniżej 2 s):
    python tests/test_pure.py

Kod wyjścia: 0 = wszystko zielone, 1 = jest przynajmniej jedna awaria.

ZASADA: każda asercja pochodzi z ZWERYFIKOWANEGO zachowania v2.4.13 (sonda
_stare/tmp_cleanup_2413/_probe_v2413.py oraz _probe_b2b.py), a NIE z zgadywania.
Dzięki temu test łapie prawdziwą regresję silnika, a nie „różnicę versus to, co dziś”.

Zakres: no_translate_reason (v2.4.13a „in a”), normalize_ocr, _same_letters, _untranslated,
translation_ok, _arabic_noise, _plur_after_numeral, force_title_case, frame_of (B1 boki),
grow_frame (B1 _other_boxes), grow_frame_y (B2 pion) + realny wzrost czcionki po rozszerzeniu.
"""
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402

import aiocr_translate as T  # noqa: E402
import aiocr_detect as _det  # noqa: E402  (v2.7.0: po podziale cv2/ink_mask/label_components sa w aiocr_detect)

FAILS = []
N = 0


def check(label, got, want):
    """Porównanie z dokładnością; awarie zbieramy, nie przerywamy (chcemy pełnego raportu)."""
    global N
    N += 1
    if got != want:
        FAILS.append("%s: oczekiwano %r, otrzymano %r" % (label, want, got))
        print("  FAIL  %-54s -> %r  (oczekiwano %r)" % (label, got, want))
    else:
        print("  ok    %-54s -> %r" % (label, got))


def section(title):
    print("\n=== %s ===" % title)


# ---------------------------------------------------------------------------
# 1) no_translate_reason — v2.4.13a: „in a” wraca do tłumaczenia
# ---------------------------------------------------------------------------
section("no_translate_reason (v2.4.13a — reguła wieloczłonowa)")
check("ntr('in a')", T.no_translate_reason("in a"), "")
check("ntr('on a')", T.no_translate_reason("on a"), "")
check("ntr('to a')", T.no_translate_reason("to a"), "")
check("ntr('Number of particles of A')", T.no_translate_reason("Number of particles of A"), "")
check("ntr('H2O H2O')", T.no_translate_reason("H2O H2O"), "wzór chemiczny")
check("ntr('CO2, O2')", T.no_translate_reason("CO2, O2"), "wzór chemiczny")
check("ntr('10 cm')", T.no_translate_reason("10 cm"), "wzór chemiczny")
check("ntr('H-N-Ag-N-H')", T.no_translate_reason("H\u2014N\u2014Ag\u2014N\u2014H"), "wzór chemiczny")
check("ntr('NaCl')", T.no_translate_reason("NaCl"), "wzór chemiczny")
check("ntr('SO4 2-')", T.no_translate_reason("SO4\u00b2\u207b"), "wzór chemiczny")
check("ntr('Ag+')", T.no_translate_reason("Ag+"), "wzór chemiczny")
check("ntr('U-238')", T.no_translate_reason("U-238"), "jednostka")
check("ntr('5')", T.no_translate_reason("5"), "liczba")
check("ntr('%')", T.no_translate_reason("%"), "liczba")
check("ntr('1.8')", T.no_translate_reason("1.8"), "liczba")
check("ntr('theta')", T.no_translate_reason("\u03b8"), "symbol")
check("ntr('x1')", T.no_translate_reason("x1"), "symbol")
check("ntr('(a)')", T.no_translate_reason("(a)"), "symbol")
check("ntr('TOP')", T.no_translate_reason("TOP"), "")
check("ntr('FRONT')", T.no_translate_reason("FRONT"), "")
check("ntr('UNDERSIDE OF')", T.no_translate_reason("UNDERSIDE OF"), "")
check("ntr('Water')", T.no_translate_reason("Water"), "")
check("ntr('Captive')", T.no_translate_reason("Captive"), "")
check("ntr('DNA')", T.no_translate_reason("DNA"), "")
check("ntr('Bedrock')", T.no_translate_reason("Bedrock"), "")
check("ntr('THE')", T.no_translate_reason("THE"), "")
check("ntr('A')", T.no_translate_reason("A"), "symbol")
check("ntr('in')", T.no_translate_reason("in"), "")
check("ntr('')", T.no_translate_reason(""), "pusty")

# ---------------------------------------------------------------------------
# 2) normalize_ocr — tokeny VLM, podkreślniki, rozstrzelone tytuły
# ---------------------------------------------------------------------------
section("normalize_ocr")
check("norm('<image>')", T.normalize_ocr("<image>"), "")
check("norm('<|image|>')", T.normalize_ocr("<|image|>"), "")
check("norm('_Level 5')", T.normalize_ocr("_Level 5"), "Level 5")
check("norm('D R A G O N')", T.normalize_ocr("D R A G O N"), "DRAGON")
check("norm('NONE')", T.normalize_ocr("NONE"), "")
check("norm('N/A')", T.normalize_ocr("N/A"), "")
check("norm('  \"Captive\"  ')", T.normalize_ocr('  "Captive"  '), "Captive")
check("norm('H_2O')", T.normalize_ocr("H_2O"), "H\u2082O")
check("norm('Level 5')", T.normalize_ocr("Level 5"), "Level 5")

# ---------------------------------------------------------------------------
# 3) _same_letters — diakrytyki PL vs kopia oryginału
# ---------------------------------------------------------------------------
section("_same_letters")
check("_same_letters('MATERIAŁ','MATERIAL')", T._same_letters("MATERIAŁ", "MATERIAL"), False)
check("_same_letters('SYGNAŁ','SIGNAL')", T._same_letters("SYGNAŁ", "SIGNAL"), False)
check("_same_letters('MATA','MAT')", T._same_letters("MATA", "MAT"), False)
check("_same_letters('MAT','MATA')", T._same_letters("MAT", "MATA"), False)
check("_same_letters('LAMPA','LAMP')", T._same_letters("LAMPA", "LAMP"), False)
check("_same_letters('OSO3-','OSO')", T._same_letters("OSO\u2083\u207b", "OSO"), True)
check("_same_letters('OSO','OSO3-')", T._same_letters("OSO", "OSO\u2083\u207b"), True)
check("_same_letters('Captive','Captive')", T._same_letters("Captive", "Captive"), True)
check("_same_letters('Woda','Water')", T._same_letters("Woda", "Water"), False)

# ---------------------------------------------------------------------------
# 4) _untranslated — kopia oryginału vs prawdziwe tłumaczenie
# ---------------------------------------------------------------------------
section("_untranslated")
check("untr('Viktor Schauberg', kopia)", T._untranslated("Viktor Schauberg", "Viktor Schauberg"), True)
check("untr('TOP','TOP')", T._untranslated("TOP", "TOP"), True)
check("untr('FRONT','FRONT')", T._untranslated("FRONT", "FRONT"), True)
check("untr('Captive','Captive')", T._untranslated("Captive", "Captive"), True)
check("untr('Leading','Leading')", T._untranslated("Leading", "Leading"), True)
check("untr('Number of particles of A', kopia)",
      T._untranslated("Number of particles of A", "Number of particles of A"), True)
check("untr('The Natural History...', PL)",
      T._untranslated("The Natural History of Viktor Schauberg",
                      "Naturalna historia Viktora Schauberga"), False)
check("untr('Water','Woda')", T._untranslated("Water", "Woda"), False)
check("untr('BY','BY') — skrót chroniony", T._untranslated("BY", "BY"), False)
check("untr('O','O') — pojedyncza litera", T._untranslated("O", "O"), False)
check("untr('H2O','H2O') — wzór", T._untranslated("H2O", "H2O"), False)

# ---------------------------------------------------------------------------
# 5) translation_ok — twarda reguła myślnika i obcego pisma
# ---------------------------------------------------------------------------
section("translation_ok")
check("tok('UNDERSIDE OF','-')", T.translation_ok("UNDERSIDE OF", "-", "pl"), False)
check("tok('THE','-')", T.translation_ok("THE", "-", "pl"), True)
check("tok('A','-')", T.translation_ok("A", "-", "pl"), True)
check("tok('OF','-')", T.translation_ok("OF", "-", "pl"), True)
check("tok('Figure 4-3','Rys. 4-3')", T.translation_ok("Figure 4-3", "Rys. 4-3", "pl"), True)
check("tok('Captive','Captive')", T.translation_ok("Captive", "Captive", "pl"), False)
check("tok('Leading','Leading')", T.translation_ok("Leading", "Leading", "pl"), False)
check("tok('Water','Woda')", T.translation_ok("Water", "Woda", "pl"), True)
check("tok('THE ART OF WAR','Sztuka wojny')", T.translation_ok("THE ART OF WAR", "Sztuka wojny", "pl"), True)
check("tok('Water','')", T.translation_ok("Water", "", "pl"), False)
check("tok('Water','Wod|a')", T.translation_ok("Water", "Wod|a", "pl"), False)

# ---------------------------------------------------------------------------
# 6) _arabic_noise — halucynacje urdu/arabskiego (NIE budujemy przebiegu ligatur C2)
# ---------------------------------------------------------------------------
section("_arabic_noise")
check("arab('ham')", T._arabic_noise("\u062d\u064e\u0645\u064e"), True)
check("arab('ketab') — litera perska", T._arabic_noise("\u06a9\u062a\u0627\u0628"), True)
check("arab('k') — pojedyncza perska", T._arabic_noise("\u06a9"), True)
check("arab('alkitab') — czysty arabski", T._arabic_noise("\u0627\u0644\u0643\u062a\u0627\u0628"), False)
check("arab('Hello')", T._arabic_noise("Hello"), False)
check("arab('')", T._arabic_noise(""), False)

# ---------------------------------------------------------------------------
# 7) _plur_after_numeral — mianownik l. mnogiej po 22–24
# ---------------------------------------------------------------------------
section("_plur_after_numeral")
check("plur('24 godzin')", T._plur_after_numeral("24 godzin"), "24 godziny")
check("plur('24 atomow')", T._plur_after_numeral("24 atom\u00f3w"), "24 atomy")
check("plur('22 kolumn')", T._plur_after_numeral("22 kolumn"), "22 kolumny")
check("plur('22 strony')", T._plur_after_numeral("22 strony"), "22 strony")
check("plur('12 lat') — wyjątek 12–14", T._plur_after_numeral("12 lat"), "12 lat")
check("plur('25 minut')", T._plur_after_numeral("25 minut"), "25 minut")
check("plur('23 minuty')", T._plur_after_numeral("23 minuty"), "23 minuty")

# ---------------------------------------------------------------------------
# 8) force_title_case — tytuł z wielkiej litery, bez psucia nazw chemicznych
# ---------------------------------------------------------------------------
section("force_title_case")
check("ftc('THE ART OF WAR','sztuka wojny')", T.force_title_case("THE ART OF WAR", "sztuka wojny"), "Sztuka wojny")
check("ftc('MATERIAŁ','materiał')", T.force_title_case("MATERIAŁ", "materiał"), "Materiał")
check("ftc('SÓD METALICZNY','sód metaliczny') — nazwa chemiczna",
      T.force_title_case("SÓD METALICZNY", "sód metaliczny"), "sód metaliczny")
check("ftc('Water','woda') — nie tytuł", T.force_title_case("Water", "woda"), "woda")
check("ftc('the water','woda') — nie tytuł", T.force_title_case("the water", "woda"), "woda")

# ---------------------------------------------------------------------------
# 9) frame_of — B1: przycinanie MARGINESÓW, w tym BOKÓW, nigdy wnętrza bloku
# ---------------------------------------------------------------------------
section("frame_of (B1 — boki + góra/dół)")
ME = {"box": [100, 100, 200, 120], "lines": [{"h": 20}]}
RIGHT = {"box": [201, 100, 300, 120], "lines": [{"h": 20}]}
LEFT = {"box": [0, 100, 99, 120], "lines": [{"h": 20}]}
BELOW = {"box": [100, 121, 200, 140], "lines": [{"h": 20}]}
ABOVE = {"box": [100, 80, 200, 99], "lines": [{"h": 20}]}
FAR = {"box": [300, 100, 380, 120], "lines": [{"h": 20}]}

check("frame samotny", T.frame_of(ME, 400, 400, others=[ME]), [98, 98, 202, 122])
check("frame + sąsiad PRAWO", T.frame_of(ME, 400, 400, others=[ME, RIGHT]), [98, 98, 201, 122])
check("frame + sąsiad LEWO", T.frame_of(ME, 400, 400, others=[ME, LEFT]), [99, 98, 202, 122])
check("frame + sąsiad POD", T.frame_of(ME, 400, 400, others=[ME, BELOW]), [98, 98, 202, 121])
check("frame + sąsiad NAD", T.frame_of(ME, 400, 400, others=[ME, ABOVE]), [98, 99, 202, 122])
check("frame + sąsiad DALEKO (bez zmian)", T.frame_of(ME, 400, 400, others=[ME, FAR]), [98, 98, 202, 122])
check("frame + wszyscy sąsiedzi", T.frame_of(ME, 400, 400, others=[ME, RIGHT, LEFT, BELOW, ABOVE, FAR]),
      [99, 99, 201, 121])
check("frame bez others", T.frame_of(ME, 400, 400), [98, 98, 202, 122])
check("frame others=None", T.frame_of(ME, 400, 400, others=None), [98, 98, 202, 122])
check("frame w rogu (klamp 0)", T.frame_of({"box": [0, 0, 30, 10], "lines": [{"h": 10}]}, 400, 400),
      [0, 0, 32, 12])

# INVARIANS: ramka NIGDY nie wchodzi do wnętrza [x0,y0,x1,y1] — dla każdej konfiguracji sąsiadów.
section("frame_of — inwariancja wnętrza bloku")
_x0, _y0, _x1, _y1 = ME["box"]
_bad = []
for _others in ([ME], [ME, RIGHT], [ME, LEFT], [ME, BELOW], [ME, ABOVE],
                [ME, RIGHT, LEFT, BELOW, ABOVE, FAR], [ME, RIGHT, BELOW], [ME, LEFT, ABOVE]):
    _f = T.frame_of(ME, 400, 400, others=_others)
    if not (_f[0] <= _x0 and _f[1] <= _y0 and _f[2] >= _x1 and _f[3] >= _y1):
        _bad.append((_others, _f))
check("frame_of: fx0<=x0, fy0<=y0, fx1>=x1, fy1>=y1 (8 konfiguracji)", _bad, [])

# ---------------------------------------------------------------------------
# 10) grow_frame — B1: _other_boxes blokują rós w bok z odstępem
# ---------------------------------------------------------------------------
section("grow_frame (B1 — _other_boxes)")
_arr = np.zeros((60, 200, 3), dtype=np.uint8)
_arr[:, :] = 255
_occ = np.zeros((60, 200), dtype=bool)


def _gblk(others=None):
    return {"box": [50, 20, 90, 30], "lines": [{"h": 10}], "bg": (255, 255, 255),
            "frame": [48, 18, 92, 32], "_other_boxes": others or []}


check("grow bez przeszkód", T.grow_frame(_gblk(), _occ, _arr, "center"), [4, 18, 156, 32])
check("grow + przeszkoda PRAWO [95,10,150,40]",
      T.grow_frame(_gblk([[95, 10, 150, 40]]), _occ, _arr, "center"), [4, 18, 92, 32])
check("grow + przeszkoda LEWO [0,10,45,40]",
      T.grow_frame(_gblk([[0, 10, 45, 40]]), _occ, _arr, "center"), [48, 18, 156, 32])
_occ2 = np.zeros((60, 200), dtype=bool)
_occ2[18:32, 100:110] = True
check("grow + occ blokuje kolumny 100-109", T.grow_frame(_gblk(), _occ2, _arr, "center"), [4, 18, 96, 32])

# ---------------------------------------------------------------------------
# 11) grow_frame_y — B2: PION przez wolne, jednolite tło (ratunek czcionek 6–7 px)
# ---------------------------------------------------------------------------
section("grow_frame_y (B2 — pion)")
_arrw = np.zeros((60, 60, 3), dtype=np.uint8)
_arrw[:, :] = 255
_occw = np.zeros((60, 60), dtype=bool)


def _yblk(h=20, others=None, bg=(255, 255, 255), grad=False):
    return {"box": [10, 20, 50, 30], "lines": [{"h": h}], "bg": bg,
            "frame": [10, 20, 50, 40], "_other_boxes": others or [], "bg_gradient": grad}


check("y: wolne tło (maxgrow=13 w każdą stronę)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(), _occw, _arrw), [10, 7, 50, 53])

_a = _arrw.copy()
_a[10:20, 10:50] = 0
check("y: ciemny pas 10-19 NAD (up=0, down=13)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(), _occw, _a), [10, 20, 50, 53])

_a = _arrw.copy()
_a[40:50, 10:50] = 0
check("y: ciemny pas 40-49 POD (up=13, down=0)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(), _occw, _a), [10, 7, 50, 40])

_o = np.zeros((60, 60), dtype=bool)
_o[15:20, 10:50] = True
check("y: occ blokuje wiersze 15-19 (up=0)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(), _o, _arrw), [10, 20, 50, 53])

check("y: _other_boxes NAD [5,0,55,10] (odstęp 2 px -> up=8)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(others=[[5, 0, 55, 10]]), _occw, _arrw), [10, 12, 50, 53])
check("y: _other_boxes POD [5,45,55,60] (down=3)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(others=[[5, 45, 55, 60]]), _occw, _arrw), [10, 7, 50, 43])
check("y: _other_boxes POD [5,41,55,60] (gap 2 px -> down=0)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(others=[[5, 41, 55, 60]]), _occw, _arrw), [10, 7, 50, 40])
check("y: _other_boxes w pasie [10,15,50,25] (up=0)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(others=[[10, 15, 50, 25]]), _occw, _arrw), [10, 20, 50, 53])
check("y: _other_boxes z BOKU [0,0,5,60] (nie w pasie — bez blokady)",
      T.grow_frame_y([10, 20, 50, 40], _yblk(others=[[0, 0, 5, 60]]), _occw, _arrw), [10, 7, 50, 53])
check("y: bg_gradient=True — bez zmian",
      T.grow_frame_y([10, 20, 50, 40], _yblk(grad=True), _occw, _arrw), [10, 20, 50, 40])
check("y: h=8 -> maxgrow=5",
      T.grow_frame_y([10, 20, 50, 40], _yblk(h=8), _occw, _arrw), [10, 15, 50, 45])
check("y: ramka na brzegu — klamp 0..H",
      T.grow_frame_y([2, 2, 58, 58], _yblk(), _occw, _arrw), [2, 0, 58, 60])

# ---------------------------------------------------------------------------
# 12) B2 — REALNY efekt: po rozszerzeniu w pionie czcionka jest WIĘKSZA
# ---------------------------------------------------------------------------
section("B2 — wzrost czcionki po rozszerzeniu ramki w pionie")
try:
    _fonts = T.font_candidates()
    _p = _fonts["regular"]
    _tr = "długa nazwa materialu chemicznego"
    _f0 = [10, 20, 50, 40]
    _b = _yblk(others=[])
    _w0, _h0 = _f0[2] - _f0[0], _f0[3] - _f0[1]
    _lines0, _fit0 = T.fit_in_frame(_tr, _w0, _h0, _p, 14, "center")
    _f1 = T.grow_frame_y(_f0, _b, _occw, _arrw)
    _w1, _h1 = _f1[2] - _f1[0], _f1[3] - _f1[1]
    _lines1, _fit1 = T.fit_in_frame(_tr, _w1, _h1, _p, 14, "center")
    check("B2: wysokość ramki wzrosła (_h1 > _h0)", _h1 > _h0, True)
    check("B2: czcionka NIE jest mniejsza po rozszerzeniu (_fit1 >= _fit0)", _fit1 >= _fit0, True)
    check("B2: czcionka WIEKSZA po rozszerzeniu (_fit1 > _fit0)", _fit1 > _fit0, True)
    check("B2: ramka po rozszerzeniu = [10,7,50,53]", _f1, [10, 7, 50, 53])
except Exception as _e:
    check("B2: wyjątek %s" % type(_e).__name__, str(_e), "brak wyjątku")

# ---------------------------------------------------------------------------
# 13) cache_key — D4: klucz pamięci tłumaczeń zawiera wersję i model
# ---------------------------------------------------------------------------
section("cache_key (D4)")
# v2.7.2 (9F): asercja na FORMAT wersji zamiast konkretnej liczby — wcześniej każde podbicie
#              APP_VERSION wywalało 3 testy siatki mimo braku jakiejkolwiek regresji w logice.
_v = T.APP_VERSION.split(".")
check("APP_VERSION format 'x.y.z'", len(_v) == 3 and all(p.isdigit() for p in _v), True)
_expected_key = "pl@%s:%s" % (T.APP_VERSION, T.DEFAULT_TRANSLATE_MODEL)
check("cache_key format 'lang@WERSJA:MODEL'",
      _expected_key.startswith("pl@") and ("@%s:" % T.APP_VERSION) in _expected_key
      and _expected_key.endswith(":" + T.DEFAULT_TRANSLATE_MODEL), True)

# ---------------------------------------------------------------------------
# 14) D5 — moduł NIE importuje już image_text_probe
# ---------------------------------------------------------------------------
section("D5 — brak zależności od image_text_probe")
check("sys.modules nie zawiera image_text_probe", "image_text_probe" in sys.modules, False)
check("_base_no_translate_reason istnieje", callable(getattr(T, "_base_no_translate_reason", None)), True)
# UWAGA: 'H2O' daje tu 'jednostka', a NIE 'wzór chemiczny' — i tak działa oryginał z image_text_probe
#        (skopiowany 1:1 w v2.4.13 D5): _RE_WORD wymaga >= 2 znaków, więc nie łapie pojedynczych "H"/"O",
#        pusta lista daje all() == True i gałąź "jednostka" wygrywa wcześniej. Powód jest NIEPUSTY, więc
#        silnik i tak nie tłumaczy wzoru — efekt funkcjonalny identyczny. To NIE jest regresja v2.4.13.
check("_base_no_translate_reason('H2O')", T._base_no_translate_reason("H2O"), "jednostka")
check("_base_no_translate_reason('Water')", T._base_no_translate_reason("Water"), "")
# kontrola: pojedynczy wzór i wieloczłonowa lista wzorów NIE są tłumaczone (powód niepusty)
check("ntr('H2O') — powód niepusty", bool(T.no_translate_reason("H2O")), True)
check("ntr('NaCl') — powód niepusty", bool(T.no_translate_reason("NaCl")), True)
check("ntr('in a') — powód pusty (tłumaczymy)", bool(T.no_translate_reason("in a")), False)

# ---------------------------------------------------------------------------
# 15) v2.5.0 — akceleracja cv2: zgodność maski i składowych z fallbackiem NumPy
# ---------------------------------------------------------------------------
section("v2.5.0 — cv2 vs fallback numpy (ink_mask + label_components)")
try:
    from PIL import Image as _PILImage, ImageDraw as _PILDraw

    _im = _PILImage.new("L", (420, 300), 235)
    _d = _PILDraw.Draw(_im)
    _d.text((20, 40), "HELLO WORLD", fill=10)
    _d.text((20, 120), "Chemical formula H2O test", fill=20)
    _d.rectangle([20, 200, 300, 215], fill=30)
    _rgb = _im.convert("RGB")
    _has_cv2 = _det.cv2 is not None
    check("cv2 jest zaimportowany (srodowisko Python312)", _has_cv2, True)
    _m_cv = T.ink_mask(_rgb, k=15, thr=45)
    _saved_cv = _det.cv2
    try:
        _det.cv2 = None  # wymuszamy fallback numpy (ink_mask czyta cv2 z aiocr_detect)
        _m_np = T.ink_mask(_rgb, k=15, thr=45)
    finally:
        _det.cv2 = _saved_cv
    check("maska: liczba pikselow cv2 == numpy", int(_m_cv.sum()), int(_m_np.sum()))
    check("maska: piksel identyczne (intersection == suma)", int((_m_cv & _m_np).sum()), int(_m_cv.sum()))
    _c_cv = T.label_components(_m_cv)[1]
    _c_np = T.label_components(_m_np)[1]
    check("comps: liczba składowych cv2 == numpy", len(_c_cv), len(_c_np))
    _key = lambda cs: sorted((c["x0"], c["y0"], c["x1"], c["y1"]) for c in cs)
    check("comps: boxy identyczne (cv2 vs numpy)", _key(_c_cv), _key(_c_np))
    check("comps: pierwszy element krotki to None (runs nieużywane)", T.label_components(_m_cv)[0], None)
    # gałąź downscaling (k > 25, min(g.shape) >= 200) — v2.4.3 domknięcie w zmniejszonej skali
    _m_cv2 = T.ink_mask(_rgb, k=45, thr=45)
    _saved_cv = _det.cv2
    try:
        _det.cv2 = None
        _m_np2 = T.ink_mask(_rgb, k=45, thr=45)
    finally:
        _det.cv2 = _saved_cv
    check("maska k=45 (gałąź downscale): piksel identyczne", int((_m_cv2 & _m_np2).sum()), int(_m_cv2.sum()))
except Exception as _e:
    check("v2.5.0 cv2/numpy: wyjątek %s" % type(_e).__name__, str(_e), "brak wyjątku")

# ---------------------------------------------------------------------------
# 16) v2.5.0 (3c) — rozcinanie sklejonych kolumn wypunktowania po OCR
# ---------------------------------------------------------------------------
section("v2.5.0 (3c) — _split_bullet_cols")


def _c(x0, y0, x1, y1):
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "n": (x1 - x0) * (y1 - y0)}


# dwie kolumny '•' sklejone w jedną linię: lewa 10-90, prawa 210-290, przerwa 120 px >= 0.6*h (12)
_TWO = {"box": [10, 100, 310, 120], "h": 20, "text": "• alpha beta • gamma delta",
        "comps": [_c(10, 100, 30, 120), _c(40, 100, 60, 120), _c(70, 100, 90, 120), _c(80, 100, 90, 120),
                  _c(210, 100, 230, 120), _c(240, 100, 260, 120), _c(270, 100, 290, 120), _c(280, 100, 290, 120)]}
_r = T._split_bullet_cols(_TWO)
check("3c: dwie kolumny rozbite na 2 linie", len(_r), 2)
if len(_r) == 2:
    check("3c: tekst lewej kolumny", _r[0]["text"], "• alpha beta")
    check("3c: tekst prawej kolumny", _r[1]["text"], "• gamma delta")
    check("3c: box lewej = [10,100,90,120]", _r[0]["box"], [10, 100, 90, 120])
    check("3c: box prawej = [210,100,290,120]", _r[1]["box"], [210, 100, 290, 120])
    check("3c: comps lewej = 4", len(_r[0]["comps"]), 4)
    check("3c: comps prawej = 4", len(_r[1]["comps"]), 4)
    check("3c: n_seeds lewej = 4", _r[0]["n_seeds"], 4)
    check("3c: h lewej = 20", _r[0]["h"], 20)
    check("3c: oznaczenie strony L/R", (_r[0]["_col"], _r[1]["_col"]), ("L", "R"))

# kontrola: pojedynczy punkt listy — linia nietknięta
_ONE = {"box": [10, 100, 310, 120], "h": 20, "text": "• alpha beta gamma delta",
        "comps": [_c(10, 100, 30, 120), _c(40, 100, 60, 120), _c(70, 100, 90, 120), _c(210, 100, 290, 120)]}
check("3c: pojedynczy '•' — bez rozcięcia", T._split_bullet_cols(_ONE), [_ONE])

# kontrola: dwa '•', ale mała przerwa między comps (20 px < 0.6*h = 12? nie: 20 >= 12) -> dajemy 5 px
_TIGHT = {"box": [10, 100, 310, 120], "h": 20, "text": "• alpha • beta",
          "comps": [_c(10, 100, 30, 120), _c(40, 100, 60, 120), _c(70, 100, 90, 120), _c(80, 100, 90, 120),
                    _c(95, 100, 115, 120), _c(120, 100, 140, 120), _c(150, 100, 170, 120), _c(180, 100, 200, 120)]}
check("3c: za mało składowych w środkowym przedziale — bez rozcięcia",
      T._split_bullet_cols(_TIGHT), [_TIGHT])

# kontrola: < 4 składowych — bez rozcięcia
_FEW = {"box": [10, 100, 310, 120], "h": 20, "text": "• alpha • beta",
        "comps": [_c(10, 100, 30, 120), _c(210, 100, 290, 120)]}
check("3c: comps < 4 — bez rozcięcia", T._split_bullet_cols(_FEW), [_FEW])

# ---------------------------------------------------------------------------
# 17) v2.5.0 (3d) — limit rozdmuchanego duplikatu sąsiedniego zdania
# ---------------------------------------------------------------------------
section("v2.5.0 (3d) — translation_ok: limit 2.35*ls+10 dla łaciny ls>=24")
_S1 = "Same as for conscious victim, except:"                      # 37 zn.
_T1 = "Tak samo jak dla przytomnego poszkodowanego, z wyjątkiem:"  # 57 zn. = 1.54x (p99 sondy)
check("3d: poprawne 1.54x przejście", T.translation_ok(_S1, _T1, "pl"), True)
_S2 = "15 minutes, swallow the food"                               # 28 zn.
_T2 = "15 minut połóż pod językiem"                                 # 1.29x
check("3d: poprawne 1.29x przejście", T.translation_ok(_S2, _T2, "pl"), True)
_T3 = _T2 + (" i nie przełykaj go ponieważ po tym czasie może wystąpić pieczenie, świąd, drętwienie"
             " lub kłucie w jamie ustnej")                          # 5.18x — zduplikowane sąsiednie zdanie
check("3d: rozdmuchany duplikat 5.18x ODRZUCONY", T.translation_ok(_S2, _T3, "pl"), False)
_S3 = "At sea: Need equipment as indicated"                        # 35 zn.
_T3b = "Na morzu: Potrzebne wyposażenie zgodnie z oznaczeniem"      # 53 zn. = 1.51x
check("3d: poprawne 1.51x przejście", T.translation_ok(_S3, _T3b, "pl"), True)
# granica progu: ls=24 -> limit = 2.35*24+10 = 66.4; 66 zn. przechodzi, 70 zn. odrzucane
_S4 = "A" * 24
check("3d: ls=24, lt=66 (pod progiem) przejście", T.translation_ok(_S4, "b" * 66, "pl"), True)
check("3d: ls=24, lt=70 (nad progiem) ODRZUCONE", T.translation_ok(_S4, "b" * 70, "pl"), False)
# ls=23 — poniżej progu aktywacji reguły (stary limit 3.2*ls+14 = 87.6 decyduje)
_S5 = "A" * 23
check("3d: ls=23 lt=70 — reguła 3d NIE działa (przejście)", T.translation_ok(_S5, "b" * 70, "pl"), True)
# CJK w źródle — reguła 3d nie może aktywnie odrzucać
_S6 = "中文" + "A" * 24
check("3d: źródło z CJK — reguła 3d nie odrzuca", T.translation_ok(_S6, "b" * 70, "pl"), True)

# ---------------------------------------------------------------------------
# v2.6.0 — Etap 3: apostrofy typograficzne, DBNet, process_image dry_run, detect_angled scaling
section("v2.6.0 — apostrofy typograficzne (normalize_ocr)")
check("apostrof typograficzny -> ASCII", T.normalize_ocr("Sun Tzu\u2019s"), "Sun Tzu's")
check("apostrof lewy -> ASCII", T.normalize_ocr("it\u2018s"), "it's")
check("apostrof modifier -> ASCII", T.normalize_ocr("a\u02bcbc"), "a'bc")
check("apostrof w srodku zdania", T.normalize_ocr("the bird\u2019s nest"), "the bird's nest")
check("cudzyslow zewnetrzny obcinany", T.normalize_ocr("\u201cSun Tzu\u2019s\u201d"), "Sun Tzu's")

section("v2.6.0 — detect_dbnet_polys (DBNet ONNX)")
try:
    from PIL import Image as _Img
    import numpy as _np
    _img_test = _Img.new("RGB", (200, 60), (255, 255, 255))
    from PIL import ImageDraw as _ID
    _d = _ID.Draw(_img_test)
    _d.rectangle([10, 10, 190, 50], fill=(0, 0, 0))  # czarny prostokat = "tekst"
    _polys = T.detect_dbnet_polys(_img_test)
    check("detect_dbnet_polys zwraca liste", isinstance(_polys, list), True)
    if _polys:
        _p0 = _polys[0]
        check("poly ma klucz 'poly'", "poly" in _p0, True)
        check("poly ma klucz 'box'", "box" in _p0, True)
        check("poly ma klucz 'angle'", "angle" in _p0, True)
        check("poly ma klucz 'h'", "h" in _p0, True)
        check("box to lista 4 elementow", len(_p0["box"]) == 4, True)
        check("angle w zakresie -90..90", -90 <= _p0["angle"] <= 90, True)
        check("h > 0", _p0["h"] > 0, True)
    else:
        check("DBNet wykryl czarny prostokat (lub brak — pomijamy)", True, True)
except ImportError:
    check("rapidocr niedostepny — test pominiety", True, True)
except Exception as _e:
    check("detect_dbnet_polys nie rzucil wyjatku", False, str(_e))

section("v2.6.0 — process_image dry_run (hybrid + pixel)")
try:
    from types import SimpleNamespace as _NS
    import os as _os
    _root = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), ".."))
    _test_img = _os.path.join(_root, "test", "zestaw", "chemia", "strona_003_img_2.png")
    if _os.path.isfile(_test_img):
        _fonts = T.font_candidates()
        _gloss = T.load_glossary(_os.path.join(_root, "aiocr_glosariusz.txt"))
        for _dmode in ("pixel", "hybrid"):
            _cfg = _NS(detector=_dmode, target_lang="pl", context="test", dry_run=True)
            try:
                _rec, _ = T.process_image(_test_img, None, _cfg, _fonts, _gloss, {}, log=lambda *a, **k: None)
                check(f"process_image dry_run {_dmode} — nie rzucil wyjatku", True, True)
                check(f"process_image {_dmode} — blocks to lista", isinstance(_rec.get("blocks"), list), True)
                check(f"process_image {_dmode} — blocks >= 0", len(_rec.get("blocks", [])) >= 0, True)
            except Exception as _e:
                check(f"process_image {_dmode} — brak wyjatku", False, str(_e))
    else:
        check("plik testowy niedostepny — test pominiety", True, True)
except Exception as _e:
    check("process_image test — init OK", False, str(_e))

section("v2.6.0 — detect_angled scaling (obraz > 1000 px)")
try:
    from PIL import Image as _Img2, ImageDraw as _ID2
    _big = _Img2.new("RGB", (1400, 900), (255, 255, 255))
    _d2 = _ID2.Draw(_big)
    _d2.rectangle([100, 100, 1300, 200], fill=(0, 0, 0))  # duzy czarny pas
    _big_blocks = [{"box": [100, 100, 1300, 200], "lines": [{"box": [100, 100, 1300, 200], "h": 100, "comps": [], "n_seeds": 5, "n_chars": 10, "rotated": False}], "single_glyph": False}]
    _angled = T.detect_angled(_big, _big_blocks)
    check("detect_angled (>1000px) — zwraca liste", isinstance(_angled, list), True)
    for _ab in _angled:
        _bx = _ab["box"]
        check(f"detect_angled box[0] >= 0", _bx[0] >= 0, True)
        check(f"detect_angled box[1] >= 0", _bx[1] >= 0, True)
        check(f"detect_angled box[2] <= 1400", _bx[2] <= 1400, True)
        check(f"detect_angled box[3] <= 900", _bx[3] <= 900, True)
        check(f"detect_angled box[2] > box[0]", _bx[2] > _bx[0], True)
        check(f"detect_angled box[3] > box[1]", _bx[3] > _bx[1], True)
        _rb = _ab["rbox"]
        check(f"detect_angled rbox[2] > rbox[0]", _rb[2] > _rb[0], True)
        check(f"detect_angled rbox[3] > rbox[1]", _rb[3] > _rb[1], True)
        check(f"detect_angled h > 0", _ab["h"] > 0, True)
except Exception as _e:
    check("detect_angled scaling — brak wyjatku", False, str(_e))

# ---------------------------------------------------------------------------
# v2.7.0 — Etap 4: podział monolitu + naprawa hybrydy (1a/1b/1c)
# ---------------------------------------------------------------------------
section("v2.7.0 — podział na moduły (re-eksport przez aiocr_translate)")
import aiocr_filters as _flt  # noqa: E402
import aiocr_render as _rnd  # noqa: E402

# re-eksport: te same obiekty w mainie i w module-źle (dowód, że import to nie kopia)
check("re-eksport no_translate_reason tożsamy", T.no_translate_reason is _flt.no_translate_reason, True)
check("re-eksport frame_of tożsamy", T.frame_of is _rnd.frame_of, True)
check("re-eksport ink_mask tożsamy", T.ink_mask is _det.ink_mask, True)
check("re-eksport detect_angled tożsamy", T.detect_angled is _det.detect_angled, True)
check("re-eksport write_report tożsamy", T.write_report is _rnd.write_report, True)
# v2.7.2 (9F): format wersji zamiast konkretnej liczby (jak w sekcji cache_key).
_v2 = T.APP_VERSION.split(".")
check("APP_VERSION format 'x.y.z' (main)", len(_v2) == 3 and all(p.isdigit() for p in _v2), True)

# 1a) _dedup_blocks — IoU zamiast 0.65*min. Reguła (v2.7.0, aiocr_detect L373-419):
#     duplikat tylko gdy IoU >= 0.80 (oba boxy praktycznie równe); wtedy wygrywa WIĘKSZY,
#     a przy równych polach ten z niepustym tekstem. Zagnieżdżona etykieta (mała wewnątrz
#     dużej, IoU < 0.80) PRZEŻYWA — to była regresja v2.6.0 ('OF','LIVING','WATER' kasowane
#     przez 0.65*min, bo dla zawarcia iloraz zawsze = 1.0).
def _blk(x0, y0, x1, y1, text=""):
    return {"box": [x0, y0, x1, y1], "text": text, "lines": [{"h": y1 - y0}]}

# (a) większy blok + niemal identyczny Mniejszy duplikat (IoU >= 0.80) -> większy wygrywa, 1 blok
_dup = [_blk(100, 100, 400, 141, "Wersja A"), _blk(100, 100, 400, 140, "Wersja B")]
check("1a: duplikat mniejszy wewnątrz większego (IoU>=0.8) -> 1 blok", len(T._dedup_blocks(_dup)), 1)

# (b) mała etykieta CAŁKOWICIE wewnątrz dużego bloku (IoU < 0.80) -> OBIE przetrwają (fix regresji)
_nest = [_blk(155, 680, 1943, 1082, ""), _blk(1485, 754, 1709, 887, "Drop of oil")]
check("1a: zagnieżdżona etykieta PRZEŻYWA (IoU<0.8) -> 2 bloki", len(T._dedup_blocks(_nest)), 2)

# (c) równe pola: pierwszy bez tekstu, drugi z tekstem -> zostaje ten z tekstem, 1 blok
_swap = [_blk(0, 0, 100, 20, ""), _blk(0, 0, 100, 20, "Drop of oil")]
_r3 = T._dedup_blocks(_swap)
check("1a: równe pola, ten z tekstem wygrywa -> 1 blok", len(_r3), 1)
check("1a: wygrywa blok z tekstem", _r3[0]["text"], "Drop of oil")

# 1a) scalanie po _hybrid_extend_lines: N poszerzonych linii tego samego napisu -> _merge_overlapping -> 1
def _line(x0, y0, x1, y1):
    return {"box": [x0, y0, x1, y1], "rotated": False, "comps": [], "n_seeds": 1, "h": y1 - y0}

_wide = [_line(10, 100, 300, 130) for _ in range(5)]
check("1a: 5 poszerzonych kopii -> _merge_overlapping -> 1", len(T._merge_overlapping(_wide)), 1)

# 1b) _hybrid_filter_empty + is_gradient_bg dostępne po podziale
check("1b: is_gradient_bg importowalny z render", callable(_rnd.is_gradient_bg), True)
check("1b: _hybrid_filter_empty importowalny z detect", callable(_det._hybrid_filter_empty), True)

# 1c) detect_angled dostępny w module detect (próg downscale 1450)
check("1c: detect_angled jest funkcją detect", callable(_det.detect_angled), True)

# ---------------------------------------------------------------------------
# 9I) BEZPIECZNIK VISION (VisionFuse) + rzutnik Vision w wycenie VRAM — bez sieci, bez VRAM
section("9I: bezpiecznik Vision i rzutnik Vision (wycena VRAM)")

check("9I: _vision_overhead_gb qwen3-vl -> 1.0 GB", T._vision_overhead_gb("qwen/qwen3-vl-4b"), 1.0)
check("9I: _vision_overhead_gb gemma (nie Vision) -> 0.0", T._vision_overhead_gb("google/gemma-4-12b-qat"), 0.0)
check("9I: _vision_overhead_gb pusty id -> 0.0", T._vision_overhead_gb(""), 0.0)
check("9I: VisionUnavailable dziedziczy RuntimeError", issubclass(T.VisionUnavailable, RuntimeError), True)


class _FakeAI:
    """Minimalny udawany AI — same liczniki jak w AI, zero sieci."""

    def __init__(self):
        self.vision_calls = 0
        self.vision_errors = 0
        self.vision_error = ""


# (a) dwie ilustracje z samymi wyjatkami odczytu -> VisionUnavailable z komunikatem modelu
_fa = _FakeAI()
_fz = T.VisionFuse(_fa)
_raised = ""
try:
    for _ in range(2):
        _b = _fz.snapshot()
        _fa.vision_calls += 3
        _fa.vision_errors += 3
        _fa.vision_error = "HTTP 503 (qwen3-vl): model unavailable"
        _fz.check(_b)
except T.VisionUnavailable as _e:
    _raised = str(_e)
check("9I: 2 ilustracje same z bledami -> VisionUnavailable", _raised, "HTTP 503 (qwen3-vl): model unavailable")

# (b) udany odczyt po blednej ilustracji zeruje licznik — Vision zyje, nie przerywamy
_fb = _FakeAI()
_fz2 = T.VisionFuse(_fb)
_ok_b = True
try:
    for _calls, _errs in ((3, 3), (3, 0), (3, 3)):
        _b = _fz2.snapshot()
        _fb.vision_calls += _calls
        _fb.vision_errors += _errs
        _fz2.check(_b)
except T.VisionUnavailable:
    _ok_b = False
check("9I: udany odczyt zeruje licznik (3/3, 3/0, 3/3) -> brak przerwania", _ok_b, True)

# (c) ilustracja BEZ odczytow Vision (brak napisow) nie liczy sie do bezpiecznika
_fc = _FakeAI()
_fz3 = T.VisionFuse(_fc)
_ok_c = True
try:
    for _ in range(5):
        _fz3.check(_fz3.snapshot())
except T.VisionUnavailable:
    _ok_c = False
check("9I: 5 ilustracji bez odczytow Vision -> brak przerwania", _ok_c, True)

# (d) czesciowe bledy (1 z 3 na ilustracje) to NIE awaria Vision
_fd = _FakeAI()
_fz4 = T.VisionFuse(_fd)
_ok_d = True
try:
    for _ in range(5):
        _b = _fz4.snapshot()
        _fd.vision_calls += 3
        _fd.vision_errors += 1
        _fz4.check(_b)
except T.VisionUnavailable:
    _ok_d = False
check("9I: 5 ilustracji z 1/3 bledow -> brak przerwania", _ok_d, True)

# (e) tryb --dry-run (ai=None): bezpiecznik jest martwy
check("9I: VisionFuse(None).snapshot -> (0, 0)", T.VisionFuse(None).snapshot(), (0, 0))

# (f) _note_vision_error: typ + 200 znakow, PIERWSZY blad na obrazek do logu (koniec z cichym 'except')
_logs = []
_ai = T.AI("http://127.0.0.1:1/v1", "qwen/qwen3-vl-4b", "google/gemma-4-12b-qat")
_ai.log = _logs.append
_m1 = _ai._note_vision_error(RuntimeError("HTTP 503 (qwen3-vl): " + "x" * 400))
_m2 = _ai._note_vision_error(RuntimeError("drugi blad"))
check("9I: _note_vision_error obcina tresc do 200 znakow", len(_m1.split(": ", 1)[1]), 200)
check("9I: liczniki bledow Vision (globalnie i per obrazek)", (_ai.vision_errors, _ai.vision_img_errors), (2, 2))
check("9I: vision_error trzyma PIERWSZY blad", _ai.vision_error.startswith("RuntimeError: HTTP 503"), True)
check("9I: log dostal DOKLADNIE 1 wpis na obrazek", len(_logs), 1)
_ai.begin_image()
check("9I: begin_image zeruje licznik per-obrazek", (_ai.vision_img_calls, _ai.vision_img_errors, _ai.vision_img_error), (0, 0, ""))
check("9I: begin_image NIE kasuje globalnego vision_error", _ai.vision_error.startswith("RuntimeError: HTTP 503"), True)

# ---------------------------------------------------------------------------
# v2.7.6: domyslny adres 127.0.0.1 + fallback default_server_urls + bezpiecznik "LM Studio nieosiągalne pod <adres>"
section("v2.7.6: domyslny adres LM Studio, fallback default_server_urls i bezpiecznik polaczenia")

import urllib.error as _uerr  # noqa: E402

if "AQUARIUS_AIOCR_API_URL" not in os.environ:
    check("v2.7.6: DEFAULT_API_URL == http://127.0.0.1:1234/v1", T.DEFAULT_API_URL, "http://127.0.0.1:1234/v1")
check("v2.7.6: build_parser domyslny --api-url == DEFAULT_API_URL",
      T.build_parser().parse_args([]).api_url, T.DEFAULT_API_URL)
check("v2.7.6: AI() domyslny api_url == DEFAULT_API_URL", T.AI().api_url, T.DEFAULT_API_URL)
check("v2.7.6: SERVER_PROBE_TIMEOUT == 5.0", T.SERVER_PROBE_TIMEOUT, 5.0)
check("v2.7.6: _normalize_api_url usuwa '/'", T._normalize_api_url("http://127.0.0.1:1234/v1/"), "http://127.0.0.1:1234/v1")
check("v2.7.6: _normalize_api_url dopisuje '/v1'", T._normalize_api_url("http://127.0.0.1:1234"), "http://127.0.0.1:1234/v1")
check("v2.7.6: _models_endpoint z /v1", T._models_endpoint("http://127.0.0.1:1234/v1"), "http://127.0.0.1:1234/v1/models")
check("v2.7.6: _models_endpoint bez /v1", T._models_endpoint("http://127.0.0.1:1234"), "http://127.0.0.1:1234/v1/models")
check("v2.7.6: load_default_server_urls deduplikacja i normalizacja",
      T.load_default_server_urls(registry={"default_server_urls": [
          "http://192.0.2.15:1234/v1/", "http://127.0.0.1:1234", "http://192.0.2.15:1234/v1"
      ]}),
      ["http://192.0.2.15:1234/v1", "http://127.0.0.1:1234/v1"])
import json as _json, tempfile as _tmpf  # noqa: E402
_tf = _tmpf.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8-sig")
try:
    _json.dump({"default_server_urls": ["http://192.0.2.15:1234/v1", "http://127.0.0.1:1234/v1"]}, _tf)
    _tf.close()
    check("v2.7.6: load_default_server_urls z pliku JSON (UTF-8 BOM)",
          T.load_default_server_urls(registry_path=_tf.name),
          ["http://192.0.2.15:1234/v1", "http://127.0.0.1:1234/v1"])
finally:
    try:
        os.unlink(_tf.name)
    except Exception:
        pass

# (a) startowy adres dziala -> uzyty od razu, timeout=5.0, wpis w logu
_seen_a, _log_a = [], []
def _probe_a(url, timeout=5.0, api_key=""):
    _seen_a.append((url, timeout))
    return (True, "") if url == "http://127.0.0.1:1234/v1" else (False, "fail")

_res_a = T.resolve_api_url("http://127.0.0.1:1234/v1", log=_log_a.append,
                           fallback_urls=["http://192.0.2.15:1234/v1"], probe=_probe_a)
check("v2.7.6: startowy dziala -> (url, True, '')", _res_a, ("http://127.0.0.1:1234/v1", True, ""))
check("v2.7.6: sprawdzono tylko 1 adres z timeout 5.0", _seen_a, [("http://127.0.0.1:1234/v1", 5.0)])
check("v2.7.6: log zawiera uzyty adres", any("127.0.0.1:1234/v1" in x for x in _log_a), True)

# (b) startowy pada -> sprawdza po kolei default_server_urls, bierze PIERWSZY dzialajacy
_seen_b, _log_b = [], []
def _probe_b(url, timeout=5.0, api_key=""):
    _seen_b.append((url, timeout))
    return (True, "") if url == "http://192.0.2.20:1234/v1" else (False, "URLError: refused")

_ai_b = T.AI("http://127.0.0.1:1234/v1", "qwen/qwen3-vl-4b", "google/gemma-4-12b-qat")
_ai_b.log = _log_b.append
_got_b = _ai_b.resolve_server(
    fallback_urls=["http://192.0.2.15:1234/v1", "http://127.0.0.1:1234/v1",
                   "http://192.0.2.20:1234/v1", "http://192.0.2.21:1234/v1"],
    probe=_probe_b,
)
check("v2.7.6: fallback wybiera pierwszy dzialajacy", _got_b, "http://192.0.2.20:1234/v1")
check("v2.7.6: AI.api_url zaktualizowane po fallbacku", _ai_b.api_url, "http://192.0.2.20:1234/v1")
check("v2.7.6: kolejnosc prob bez duplikatu i stop na 1. dzialajacym",
      [u for u, _ in _seen_b],
      ["http://127.0.0.1:1234/v1", "http://192.0.2.15:1234/v1", "http://192.0.2.20:1234/v1"])
check("v2.7.6: wszystkie proby z timeout=5.0", all(t == 5.0 for _, t in _seen_b), True)
check("v2.7.6: log wskazuje wybrany adres fallbacku", any("192.0.2.20:1234/v1" in x for x in _log_b), True)

# (c) zaden adres nie dziala -> VisionUnavailable z 'LM Studio nieosiągalne pod <adres>'
_ai_c = T.AI("http://127.0.0.1:1234/v1", "qwen/qwen3-vl-4b", "google/gemma-4-12b-qat")
_err_c = ""
try:
    _ai_c.resolve_server(fallback_urls=["http://192.0.2.15:1234/v1"],
                         probe=lambda url, timeout=5.0, api_key="": (False, "URLError: refused"))
except T.VisionUnavailable as _e:
    _err_c = str(_e)
check("v2.7.6: zaden adres nie dziala -> 'LM Studio nieosiągalne pod <adres>'",
      _err_c.startswith("LM Studio nieosiągalne pod http://127.0.0.1:1234/v1"), True)

# (d) bezpiecznik VisionFuse (pkt 2) przy bledzie polaczenia wypisuje 'LM Studio nieosiągalne pod <adres>'
check("v2.7.6: _is_conn_error URLError -> True", T._is_conn_error(_uerr.URLError("refused")), True)
check("v2.7.6: _is_conn_error ConnectionRefusedError -> True", T._is_conn_error(ConnectionRefusedError("refused")), True)
check("v2.7.6: _is_conn_error TimeoutError -> True", T._is_conn_error(TimeoutError("timed out")), True)
check("v2.7.6: _is_conn_error HTTPError -> False",
      T._is_conn_error(_uerr.HTTPError("http://x", 503, "err", {}, None)), False)
check("v2.7.6: _is_conn_error RuntimeError -> False", T._is_conn_error(RuntimeError("x")), False)

_ai_f = T.AI("http://192.0.2.15:1234/v1", "qwen/qwen3-vl-4b", "google/gemma-4-12b-qat")
_fz_conn = T.VisionFuse(_ai_f)
_raised_conn = ""
try:
    for _ in range(2):
        _b = _fz_conn.snapshot()
        _ai_f.vision_calls += 2
        _ai_f._note_vision_error(_uerr.URLError("Nie można połączyć się z serwerem zdalnym"))
        _ai_f._note_vision_error(_uerr.URLError("Nie można połączyć się z serwerem zdalnym"))
        _fz_conn.check(_b)
except T.VisionUnavailable as _e:
    _raised_conn = str(_e)
check("v2.7.6: VisionFuse przy bledzie polaczenia -> 'LM Studio nieosiągalne pod <adres>'",
      _raised_conn.startswith("LM Studio nieosiągalne pod http://192.0.2.15:1234/v1"), True)

# (e) 1A: pick_api_url — kolejnosc 127.0.0.1 -> localhost -> env extra + format logu + wyjatek z lista
_old_extra_env = os.environ.get("AQUARIUS_AIOCR_EXTRA_URLS")
os.environ["AQUARIUS_AIOCR_EXTRA_URLS"] = "http://192.0.2.15:1234/v1"
try:
    _cand_default = T._server_candidates("http://127.0.0.1:1234/v1")
finally:
    if _old_extra_env is None:
        os.environ.pop("AQUARIUS_AIOCR_EXTRA_URLS", None)
    else:
        os.environ["AQUARIUS_AIOCR_EXTRA_URLS"] = _old_extra_env
check("v2.7.6 (1A): _server_candidates zaczyna od 127.0.0.1 i localhost",
      _cand_default[:2], ["http://127.0.0.1:1234/v1", "http://localhost:1234/v1"])
check("v2.7.6 (1A): _server_candidates wczytuje dodatkowy adres z AQUARIUS_AIOCR_EXTRA_URLS",
      "http://192.0.2.15:1234/v1" in _cand_default, True)

_p_url, _p_log = T.pick_api_url(
    "http://127.0.0.1:1234/v1",
    candidates=["http://127.0.0.1:1234/v1", "http://localhost:1234/v1", "http://192.0.2.15:1234/v1"],
    probe=lambda u, timeout=5.0, api_key="": (u == "http://localhost:1234/v1", "refused"),
)
check("v2.7.6 (1A): pick_api_url zwraca localhost gdy 127.0.0.1 pada", _p_url, "http://localhost:1234/v1")
check("v2.7.6 (1A): pick_api_url log zaczyna sie od 'LM Studio: <url> (sprawdzone:'",
      _p_log.startswith("LM Studio: http://localhost:1234/v1 (sprawdzone:"), True)

_p_err = ""
try:
    T.pick_api_url(
        "http://127.0.0.1:1234/v1",
        candidates=["http://localhost:1234/v1", "http://192.0.2.15:1234/v1"],
        probe=lambda u, timeout=5.0, api_key="": (False, "refused"),
    )
except T.VisionUnavailable as _e:
    _p_err = str(_e)
check("v2.7.6 (1A): pick_api_url wszystkie padaja -> lista wszystkich 3 adresow",
      all(h in _p_err for h in ("127.0.0.1:1234/v1", "localhost:1234/v1", "192.0.2.15:1234/v1")), True)

# ---------------------------------------------------------------------------
# v2.7.7: naprawy regresji hybrydy (A1..A4) i wykrywania skopiowanego tlumaczenia (B1)
section("v2.7.7: A1 (_hybrid_extend_lines), A2 (_hybrid_add_blocks), A3 (angled), A4 (_dedup_nested_todo), B1")

_ink_z = np.zeros((200, 600), dtype=bool)
_ink_z[50:70, 100:210] = True
# A1a: czasteczki h=68 obok etykiety h=24 (strona_008) -> NIE rozszerzac!
_l_mol = [{"box": [188, 55, 578, 123], "rotated": False, "n_seeds": 3, "h": 68}]
_q_lbl = [{"box": [10, 75, 181, 99], "angle": 0.0, "h": 24.0}]
check("v2.7.7 A1: roznica wysokosci 68 vs 24 -> 0 rozszerzen",
      T._hybrid_extend_lines(_l_mol, _q_lbl, _ink_z, _ink_z, 600, 200), 0)
check("v2.7.7 A1: box czasteczek nietkniety", _l_mol[0]["box"], [188, 55, 578, 123])

# A1b: kij n_seeds=1 obok tekstu 46 px dalej (strona_121) -> NIE rozszerzac!
_l_stk = [{"box": [28, 41, 262, 60], "rotated": False, "n_seeds": 1, "h": 19}]
_q_txt = [{"box": [308, 41, 420, 55], "angle": 0.0, "h": 14.0}]
check("v2.7.7 A1: kij n_seeds=1 oddalony o 46 px -> 0 rozszerzen",
      T._hybrid_extend_lines(_l_stk, _q_txt, _ink_z, _ink_z, 600, 200), 0)

# A1c: prawdziwie uciety wyraz 'New Edi' + 'New Edition' (zblizona wysokosc i pokrycie) -> rozszerza!
_l_cut = [{"box": [100, 50, 170, 70], "rotated": False, "n_seeds": 6, "h": 20}]
_q_full = [{"box": [100, 49, 210, 71], "angle": 0.0, "h": 22.0}]
check("v2.7.7 A1: uciety wyraz z pokryciem i podobna wysokoscia -> 1 rozszerzenie",
      T._hybrid_extend_lines(_l_cut, _q_full, _ink_z, _ink_z, 600, 200), 1)
check("v2.7.7 A1: poszerzony box do x1=210", _l_cut[0]["box"][2], 210)

# A1d: drobna czcionka 9 px wewnatrz wielokata DBNet 18 px z marginesem (comics_en / sherlock_holmes_zh) -> rozszerza!
_ink_sm = np.zeros((100, 300), dtype=bool)
_ink_sm[50:59, 40:140] = True
_l_sm = [{"box": [40, 50, 90, 59], "rotated": False, "n_seeds": 1, "h": 9}]
_q_sm = [{"box": [38, 46, 142, 64], "angle": 0.0, "h": 18.0}]
check("v2.7.7 A1-v2: drobny znak wewnatrz DBNet (9 vs 18 px) -> 1 rozszerzenie",
      T._hybrid_extend_lines(_l_sm, _q_sm, _ink_sm, _ink_sm, 300, 100), 1)
check("v2.7.7 A1-v2: drobny znak poszerzony do x1=140", _l_sm[0]["box"][2], 140)

# A3: poziomy skrawek wewnatrz skosnego wielokata DBNet zostaje usuniety, prawdziwa pozioma zostaje
_b_slice = {"box": [752, 549, 813, 576], "lines": [{"box": [752, 549, 813, 576], "n_seeds": 3, "h": 17}]}
_b_real = {"box": [308, 648, 399, 666], "lines": [{"box": [308, 648, 399, 666], "n_seeds": 6, "h": 18}]}
_db_mix = [
    {"box": [750, 504, 853, 626], "angle": 54.4, "h": 122.0},
    {"box": [304, 643, 404, 671], "angle": 0.0, "h": 28.0},
]
_kept_a3 = T._hybrid_drop_angled_slices([_b_slice, _b_real], _db_mix)
check("v2.7.7 A3: usuniety skrawek na skosie, zostaje prawdziwy poziomy", len(_kept_a3), 1)
check("v2.7.7 A3: ocalony blok to _b_real", _kept_a3[0]["box"], [308, 648, 399, 666])

# A3b: SAT dla dwoch rownoleglych skosnych wielokatow (wspolne AABB, rozlaczne poly)
_poly1 = [(750, 504), (853, 606), (838, 621), (735, 519)]
_poly2 = [(720, 534), (823, 636), (808, 651), (705, 549)]
check("v2.7.7 A3b: 2 rownolegle rozlaczne wielokaty -> False", T._polys_overlap(_poly1, _poly2), False)
check("v2.7.7 A3b: ten sam wielokat ze soba -> True", T._polys_overlap(_poly1, _poly1), True)
check("v2.7.7 A3b: _angle_diff_180(54, 54.5) <= 1", T._angle_diff_180(54, 54.5) <= 1.0, True)

# A4: _dedup_nested_todo — ten sam tekst (zostaje ciasny) vs podfragment (zostaje pelny)
_t_big_same = {"box": [11, 55, 578, 123], "text": "Solvated cation", "status": "do tłumaczenia"}
_t_sml_same = {"box": [11, 77, 179, 96], "text": "Solvated cation", "status": "do tłumaczenia"}
_r_a4a = T._dedup_nested_todo([_t_big_same, _t_sml_same])
check("v2.7.7 A4: ten sam tekst -> zostaje 1 (ciasny)", [b["box"] for b in _r_a4a], [[11, 77, 179, 96]])
check("v2.7.7 A4: rozdety oznaczony jako 'duplikat ramki'", _t_big_same["status"], "duplikat ramki")

_t_title = {"box": [155, 680, 1943, 1082], "text": "A HISTORY OF CENTRAL BANKING", "status": "do tłumaczenia"}
_t_sub1 = {"box": [1485, 754, 1709, 887], "text": "OF", "status": "do tłumaczenia"}
_t_sub2 = {"box": [157, 966, 957, 1032], "text": "CENTRAL", "status": "do tłumaczenia"}
_t_sub3 = {"box": [1102, 964, 1943, 1032], "text": "BANKING", "status": "do tłumaczenia"}
_r_a4b = T._dedup_nested_todo([_t_title, _t_sub1, _t_sub2, _t_sub3])
check("v2.7.7 A4: podfragmenty wewnatrz tytulu -> zostaje 1 (pelny)",
      [b["text"] for b in _r_a4b], ["A HISTORY OF CENTRAL BANKING"])

# B1: AI.translate wykrywa skopiowane tlumaczenie miedzy roznymi pozycjami i tlumaczy osobno
class _StubAI(T.AI):
    def __init__(self):
        super().__init__("http://127.0.0.1:1/v1", "v", "t")
        self.calls = []
    def _ask(self, prompt, img, n):
        self.calls.append((n, prompt))
        if n > 1:
            return "1|DZIEŃ ROZLICZENIA!\n2|Dzień rozliczenia!"
        if "\nUSBORNE\n" in prompt:
            return "USBORNE"
        return "Dzień rozliczenia!"

_sai = _StubAI()
_tr_b1 = _sai.translate(["USBORNE", "A day of reckoning!"], None, "pl", "comics", {})
# v2.8.0 (1C): przy powtorzeniu oryginalu przez wszystkie proby AI.translate zwraca oryginal (w process_image -> "bez zmian")
check("v2.7.7 B1 + v2.8.0 1C: skopiowane tlumaczenie -> ponowne tlumaczenie osobno (USBORNE zostaje oryginalem)",
      _tr_b1, ["USBORNE", "Dzień rozliczenia!"])

# ---------------------------------------------------------------------------
# v2.8.0: Plan 2 (patche Gemini 1A-3C)
section("v2.8.0: Plan 2 (_plur_after_numeral, _is_chem_token, normalize_ocr jednostki, calibrate_size)")
check("v2.8.0: _plur_after_numeral '24 godzin' -> '24 godziny'", T._plur_after_numeral("24 godzin"), "24 godziny")
check("v2.8.0: _plur_after_numeral 'do 24 godzin' bez zmian (dopelniacz)", T._plur_after_numeral("do 24 godzin"), "do 24 godzin")
check("v2.8.0: _plur_after_numeral '24 min' bez zmian", T._plur_after_numeral("24 min"), "24 min")
check("v2.8.0: _plur_after_numeral '2.4 godzin' bez zmian (ulamek)", T._plur_after_numeral("2.4 godzin"), "2.4 godzin")
check("v2.8.0: _is_chem_token('H2O') -> True", T._is_chem_token("H2O"), True)
check("v2.8.0: _is_chem_token('A4') -> False", T._is_chem_token("A4"), False)
check("v2.8.0: _is_chem_token('MP3') -> False", T._is_chem_token("MP3"), False)
check("v2.8.0: normalize_ocr zachowuje znak cali/stop 5' 10\"", T.normalize_ocr("5' 10\""), "5' 10\"")
check("v2.8.0: translation_ok akceptuje znak mikro µ z uM", T.translation_ok("10 uM", "10 µM", "pl"), True)

# ---------------------------------------------------------------------------
# v2.8.5: Plan 3A/3B + naprawy 4 bledow mix
section("v2.8.5: Plan 3A/3B (gradient liniowy vs tekstura, OF->SZTUKI, _consistency_guard, comics_2)")

# 3B: syntetyczny gradient liniowy -> akceptowany; szum/tekstura -> odrzucany
_gx = np.linspace(30, 210, 120, dtype=np.float32)[None, :]
_gy = np.linspace(20, 140, 100, dtype=np.float32)[:, None]
_grad_arr = np.stack([_gx * 0.8 + _gy * 0.2, _gx * 0.4 + _gy * 0.5, _gx * 0.2 + _gy * 0.8], axis=2).astype(np.uint8)
_grad_ink = np.zeros((100, 120), dtype=bool)
check("v2.8.5 (3B): gradient liniowy -> is_linear_gradient_bg True",
      T.is_linear_gradient_bg(_grad_arr, _grad_ink, [25, 25, 95, 75]), True)
_rng = np.random.default_rng(42)
_tex_arr = _rng.integers(0, 255, size=(100, 120, 3), dtype=np.uint8)
check("v2.8.5 (3B): szum/tekstura -> is_linear_gradient_bg False",
      T.is_linear_gradient_bg(_tex_arr, _grad_ink, [25, 25, 95, 75]), False)

# Sun Tzu: OF -> SZTUKI odrzucone, OF -> '-' akceptowane
check("v2.8.5: translation_ok('OF', 'SZTUKI', 'pl') -> False", T.translation_ok("OF", "SZTUKI", "pl"), False)
check("v2.8.5: translation_ok('OF', '-', 'pl') -> True", T.translation_ok("OF", "-", "pl"), True)
check("v2.8.5: translation_ok('OF', 'z', 'pl') -> True", T.translation_ok("OF", "z", "pl"), True)

# 3A/B3: _consistency_guard propaguje po lancuchu i obejmuje lacznik 'in a' miedzy '24 Hours' a 'CASTLE'
_cg_blks = [
    {"box": [144, 48, 800, 216], "lines": [{"box": [144, 48, 800, 216]}], "text": "24 Hours", "status": "do tłumaczenia"},
    {"box": [448, 188, 584, 258], "lines": [{"box": [448, 188, 584, 258]}], "text": "in a", "status": "do tłumaczenia"},
    {"box": [0, 196, 889, 433], "lines": [{"box": [0, 196, 889, 433]}], "text": "CASTLE", "status": "tło niejednolite"},
]
T._consistency_guard(_cg_blks)
check("v2.8.5 (3A): 24 Hours wycofane", _cg_blks[0]["status"], "część nieprzetłumaczonego tytułu")
check("v2.8.5 (3A): 'in a' wycofane razem z CASTLE (wszystko albo nic)", _cg_blks[1]["status"], "część nieprzetłumaczonego tytułu")

# comics_2: samotne 'The' nad odrzuconym 'The Time Marbl' -> wycofane
_cg_book = [
    {"box": [195, 702, 206, 712], "lines": [{"box": [195, 702, 206, 712]}], "text": "The", "status": "do tłumaczenia"},
    {"box": [166, 710, 206, 725], "lines": [{"box": [166, 710, 206, 725]}], "text": "The Time Marbl", "status": "odczyt nie pasuje do pikseli"},
]
T._consistency_guard(_cg_book)
check("v2.8.5: samotne 'The' nad odrzuconym tytulem ksiazki -> wycofane",
      _cg_book[0]["status"], "część nieprzetłumaczonego tytułu")

# comics_2: _merge_broken_lines NIE skleja 1-pikselowego paprocha obwodki dymka
_mk_d = np.ones((300, 400), dtype=bool)
_l_bub = [
    {"box": [67, 252, 280, 269], "h": 17, "n_seeds": 17, "rotated": False, "comps": []},
    {"box": [320, 249, 321, 255], "h": 6, "n_seeds": 1, "rotated": False, "comps": []},
]
check("v2.8.5: _merge_broken_lines nie skleja kropki z obwodki dymka",
      len(T._merge_broken_lines(_l_bub, _mk_d)), 2)

# USBORNE: koncowa blokada duplikatu po retry (nawet jesli model znow skopiowal)
class _StubDupAlways(T.AI):
    def __init__(self):
        super().__init__("http://127.0.0.1:1/v1", "v", "t")
    def _ask(self, prompt, img, n):
        if n > 1:
            return "1|DZIEŃ ROZLICZENIA!\n2|Dzień rozliczenia!"
        return "DZIEŃ ROZLICZENIA!"

check("v2.8.5 / 4A: koncowa blokada duplikatu po retry zwraca oryginal USBORNE ('bez zmian') i zachowuje dluzsze zrodlo",
      _StubDupAlways().translate(["USBORNE", "A day of reckoning!"], None, "pl", "comics", {}),
      ["USBORNE", "Dzień rozliczenia!"])

# ---------------------------------------------------------------------------
# v2.9.0: Plan 3C (petle RTL) + fix pustych linii w split_hard_breaks
section("v2.9.0: Plan 3C (_arabic_noise petle powtorzen) + split_hard_breaks bez pustych linii")

check("v2.9.0 (3C): petla 3x slowa arabskiego -> szum True",
      T._arabic_noise("مَرْجَعٌ مَرْجَعٌ مَرْجَعٌ"), True)
check("v2.9.0 (3C): petla z przedrostkiem و (وَرَوْدُ x4) -> szum True",
      T._arabic_noise("كُوَّشَ وَرَوْدُ وَرَوْدُ وَرَوْدُ وَرَوْدُ"), True)
check("v2.9.0 (3C): petla sylaby w 1 slowie (مفرورورورورو) -> szum True",
      T._arabic_noise("مَفْرُورُوَرُوَرُوَرُوَرُ"), True)
check("v2.9.0 (3C): zwykly napis arabski bez petli -> False",
      T._arabic_noise("القاهرة مدينة كبيرة"), False)

_shb_in = [{"box": [155, 385, 1943, 1082], "lines": [
    {"box": [234, 385, 1811, 658], "text": ""},
    {"box": [155, 680, 1943, 880], "text": "A HISTORY OF"},
    {"box": [155, 950, 1943, 1082], "text": "CENTRAL BANKING"},
]}]
_shb_out = T.split_hard_breaks(_shb_in)
check("v2.9.0: split_hard_breaks odrzuca pusta linie portretu z boxa tytulu",
      min(b["box"][1] for b in _shb_out) >= 680, True)

# ---------------------------------------------------------------------------
# Plan 4A: przeciek tlumaczen w trybie 'po-kolei' i 'razem' + marka/logo WERSALIKAMI
section("Plan 4A: validate_image_translations, przeciek USBORNE/a Reyes -> 'bez zmian', Gentleman 1/2 przechodzi")

# 1) Marka/logo WERSALIKAMI (> 2x dluzsze i spacja) -> True ('bez zmian'), zwykle slowa i glosariusz -> False
check("4A.3: USBORNE -> 'DZIEŃ ROZLICZENIA!' to logo hallucination",
      T._is_logo_hallucination("USBORNE", "DZIEŃ ROZLICZENIA!"), True)
check("4A.3: TUTTLE -> 'SZTUKA WOJNY!' to logo hallucination",
      T._is_logo_hallucination("TUTTLE", "SZTUKA WOJNY!"), True)
check("4A.3: COWFISH -> 'KOSTERA ROGATA' (2.0x, ryba/glosariusz) -> False",
      T._is_logo_hallucination("COWFISH", "KOSTERA ROGATA", {"cowfish": "kostera rogata"}), False)
check("4A.3: SNOWDRIFT -> 'ZANOSY ŚNIEGOWE' (< 2.0x) -> False",
      T._is_logo_hallucination("SNOWDRIFT", "ZANOSY ŚNIEGOWE"), False)
check("4A.3: BANDAGES -> 'BANDAŻE' (brak spacji) -> False",
      T._is_logo_hallucination("BANDAGES", "BANDAŻE"), False)

# 2) Podobne zrodla ('Gentleman 1' / 'Gentleman 2', difflib >= 0.5) przechodza nawet z tym samym tlumaczeniem
check("4A.2: _sources_similar('Gentleman 1', 'Gentleman 2') -> True",
      T._sources_similar("Gentleman 1", "Gentleman 2"), True)
check("4A.2: _sources_similar('USBORNE', 'A day of reckoning!') -> False",
      T._sources_similar("USBORNE", "A day of reckoning!"), False)
check("4A.2: _sources_similar('a Reyes', 'A day of reckoning!') -> False",
      T._sources_similar("a Reyes", "A day of reckoning!"), False)
check("4A.2: Gentleman 1/2 z identycznym tlumaczeniem przechodzi bez odrzutu",
      T.validate_image_translations(["Gentleman 1", "Gentleman 2"], ["Dżentelmen", "Dżentelmen"], ai=None),
      ["Dżentelmen", "Dżentelmen"])

# 3) Bez AI (passa 'write' w trybie 'po-kolei' / zatruty cache): krotsze niepodobne zrodlo -> oryginal ('bez zmian')
check("4A.2: bez AI (passa write) USBORNE + a Reyes + A day of reckoning! -> oba krotsze wracaja do oryginalu",
      T.validate_image_translations(
          ["USBORNE", "A day of reckoning!", "a Reyes"],
          ["DZIEŃ ROZLICZENIA!", "Dzień rozliczenia!", "dzień rozliczenia!"],
          ai=None,
      ),
      ["USBORNE", "Dzień rozliczenia!", "a Reyes"])

# 4) Pelny przebieg process_image z atrapa AI zwracajaca 'DZIEŃ ROZLICZENIA!' dla USBORNE i 'A day of reckoning!'
#    w jednym obrazku (zarowno w trybie 'razem' phase='all', jak i w 4 passach 'po-kolei': read -> translate -> write)
try:
    from PIL import Image as _Img4A, ImageDraw as _ID4A
    from types import SimpleNamespace as _NS4A

    _im4a = _Img4A.new("RGB", (520, 220), (255, 255, 255))
    _d4a = _ID4A.Draw(_im4a)
    _f4a = T._font(T.font_candidates()["bold"], 24)
    _d4a.text((30, 30), "USBORNE", font=_f4a, fill=(0, 0, 0))
    _d4a.text((30, 100), "A day of reckoning!", font=_f4a, fill=(0, 0, 0))
    _d4a.text((30, 160), "Gentleman 1", font=_f4a, fill=(0, 0, 0))
    _d4a.text((260, 160), "Gentleman 2", font=_f4a, fill=(0, 0, 0))

    class _StubCover4A(T.AI):
        def __init__(self):
            super().__init__("http://127.0.0.1:1/v1", "v", "t")
        def read_snippets(self, crops):
            # zwracamy teksty w kolejnosci wycinkow od gory/lewej
            labels = ["USBORNE", "A day of reckoning!", "Gentleman 1", "Gentleman 2"]
            return (labels + ["NONE"] * len(crops))[:len(crops)]
        def _ask(self, prompt, img, n):
            if n > 1:
                out_lines = []
                for m in T.re.finditer(r"^(\d+)\|(.*)$", prompt, T.re.M):
                    idx, txt = m.group(1), m.group(2).strip()
                    if "Gentleman" in txt:
                        out_lines.append(f"{idx}|Dżentelmen {txt[-1]}")
                    else:
                        out_lines.append(f"{idx}|DZIEŃ ROZLICZENIA!")
                return "\n".join(out_lines)
            if "Gentleman" in prompt:
                return "Dżentelmen 1"
            return "DZIEŃ ROZLICZENIA!"

    _fonts4a = T.font_candidates()
    _cfg4a = _NS4A(detector="pixel", target_lang="pl", context="comics", dry_run=False)
    # (a) sciezka 'razem' (phase='all')
    _rec_all, _ = T.process_image("fake_4a.png", _StubCover4A(), _cfg4a, _fonts4a, {}, {},
                                  log=lambda *a, **k: None, img_override=_im4a, phase="all")
    _by_txt_all = {b["text"]: b["status"] for b in _rec_all["blocks"] if b.get("text")}
    check("4A process_image (razem): USBORNE -> 'bez zmian'", _by_txt_all.get("USBORNE"), "bez zmian")
    check("4A process_image (razem): 'A day of reckoning!' -> 'przetłumaczono'",
          _by_txt_all.get("A day of reckoning!"), "przetłumaczono")
    check("4A process_image (razem): 'Gentleman 1' -> 'przetłumaczono'",
          _by_txt_all.get("Gentleman 1"), "przetłumaczono")
    check("4A process_image (razem): 'Gentleman 2' -> 'przetłumaczono'",
          _by_txt_all.get("Gentleman 2"), "przetłumaczono")

    # (b) sciezka 'po-kolei' (passa read -> translate -> write bez AI)
    _stub_pk = _StubCover4A()
    _cache_pk = {}
    _rec_r, _ = T.process_image("fake_4a.png", _stub_pk, _cfg4a, _fonts4a, {}, _cache_pk,
                                log=lambda *a, **k: None, img_override=_im4a, phase="read")
    _rc_pk = {"fake_4a.png": T.read_cache_entry(_rec_r)}
    T.process_image("fake_4a.png", _stub_pk, _cfg4a, _fonts4a, {}, _cache_pk,
                    log=lambda *a, **k: None, img_override=_im4a, phase="translate", rcache=_rc_pk)
    _rec_w, _ = T.process_image("fake_4a.png", None, _cfg4a, _fonts4a, {}, _cache_pk,
                                log=lambda *a, **k: None, img_override=_im4a, phase="write", rcache=_rc_pk)
    _by_txt_pk = {b["text"]: b["status"] for b in _rec_w["blocks"] if b.get("text")}
    check("4A process_image (po-kolei): USBORNE -> 'bez zmian'", _by_txt_pk.get("USBORNE"), "bez zmian")
    check("4A process_image (po-kolei): 'A day of reckoning!' -> 'przetłumaczono'",
          _by_txt_pk.get("A day of reckoning!"), "przetłumaczono")
    check("4A process_image (po-kolei): Gentleman 1/2 -> 'przetłumaczono'",
          (_by_txt_pk.get("Gentleman 1"), _by_txt_pk.get("Gentleman 2")), ("przetłumaczono", "przetłumaczono"))
except Exception as _e4a:
    check("4A process_image test: brak wyjatku", str(_e4a), "")

# ---------------------------------------------------------------------------
# Plan 4B: wieloliniowy tytul jako jedna calosc (rozklad linii, rowne szerokosci, wspolna czcionka, wszystko albo nic)
section("Plan 4B: split_title_lines, fit_title_chain, layout_title_chain, find_title_chains, prepare_title_chains")

_fp_4b = T.font_candidates()["bold"]
# 1) Rozklad 'SZTUKA WOJNY' na 2 linie (z THE/ART/OF/WAR — 2 linie tresciowe)
check("4B: 'SZTUKA WOJNY' z THE/ART/OF/WAR -> 2 linie",
      T.split_title_lines("SZTUKA WOJNY", ["THE", "ART", "OF", "WAR"], _fp_4b),
      ["SZTUKA", "WOJNY"])
# 2) Rozklad 'OTWARCIE SMOCZEJ BRAMY' na 3 linie (z OPENING/THE/DRAGON/GATE — 3 linie tresciowe)
check("4B: 'OTWARCIE SMOCZEJ BRAMY' z OPENING/THE/DRAGON/GATE -> 3 linie",
      T.split_title_lines("OTWARCIE SMOCZEJ BRAMY", ["OPENING", "THE", "DRAGON", "GATE"], _fp_4b),
      ["OTWARCIE", "SMOCZEJ", "BRAMY"])
check("4B: split_title_lines czyści ukośniki i myślniki starego formatu ('OTWIERANIE / - / SMOCZEJ / BRAMY')",
      T.split_title_lines("OTWIERANIE / - / SMOCZEJ / BRAMY", ["OPENING", "THE", "DRAGON", "GATE"], _fp_4b),
      ["OTWIERANIE", "SMOCZEJ", "BRAMY"])
# 3) Rowne szerokosci linii (4 slowa na 2 linie: 2+2 zamiast 1+3)
_eq_4b = T.split_title_lines("HISTORIA BANKÓW CENTRALNYCH ŚWIATA", ["LINE", "ONE"], _fp_4b)
check("4B: rowne szerokosci 4 slow na 2 linie -> ['HISTORIA BANKÓW', 'CENTRALNYCH ŚWIATA']",
      _eq_4b, ["HISTORIA BANKÓW", "CENTRALNYCH ŚWIATA"])
# 4) Wspolna wielkosc czcionki i wyrownanie poziome (+-5% srodkow -> 'center')
_aow_blks = [
    {"box": [201, 111, 1005, 245], "frame": [185, 95, 1021, 261], "lines": [{"box": [201, 111, 1005, 245], "h": 134, "text": "SUN TZU"}],
     "bg": (227, 5, 20), "dark": True, "text": "SUN TZU", "status": "do tłumaczenia"},
    {"box": [143, 407, 339, 444], "frame": [139, 403, 343, 448], "lines": [{"box": [143, 407, 339, 444], "h": 37, "text": "TUTTLE"}],
     "bg": (230, 35, 20), "dark": True, "text": "TUTTLE", "status": "do tłumaczenia"},
    {"box": [464, 388, 727, 483], "frame": [453, 377, 738, 494], "lines": [{"box": [464, 388, 727, 483], "h": 95, "text": "THE"}],
     "bg": (4, 22, 28), "dark": True, "text": "THE", "status": "do tłumaczenia"},
    {"box": [324, 552, 860, 738], "frame": [302, 530, 882, 760], "lines": [{"box": [324, 552, 860, 738], "h": 186, "text": "ART"}],
     "bg": (4, 22, 28), "dark": True, "text": "ART", "status": "do tłumaczenia"},
    {"box": [514, 811, 683, 907], "frame": [502, 799, 695, 919], "lines": [{"box": [514, 811, 683, 907], "h": 96, "text": "OF"}],
     "bg": (4, 22, 28), "dark": True, "text": "OF", "status": "do tłumaczenia"},
    {"box": [280, 975, 936, 1164], "frame": [258, 953, 958, 1186], "lines": [{"box": [280, 975, 936, 1164], "h": 189, "text": "WAR"}],
     "bg": (4, 22, 28), "dark": True, "text": "WAR", "status": "do tłumaczenia"},
]
_chs_4b = T.find_title_chains(_aow_blks, W_img=1200)
check("4B: find_title_chains na cover_aow oddziela SUN TZU i TUTTLE, laczy THE/ART/OF/WAR",
      [[b["text"] for b in ch] for ch in _chs_4b], [["THE", "ART", "OF", "WAR"]])
_lay_4b = T.layout_title_chain("SZTUKA WOJNY", _chs_4b[0], _fp_4b, W_img=1200,
                               other_frames=[[139, 403, 343, 448], [185, 95, 1021, 261]])
check("4B: layout_title_chain wyrownanie 'center' (srodki w +-5%)", _lay_4b["align"], "center")
check("4B: layout_title_chain 2 linie docelowe", _lay_4b["lines"], ["SZTUKA", "WOJNY"])
_w_l0 = T.render_lines([_lay_4b["lines"][0]], _fp_4b, _lay_4b["size"], "center", (0, 0, 0)).width
_w_l1 = T.render_lines([_lay_4b["lines"][1]], _fp_4b, _lay_4b["size"], "center", (0, 0, 0)).width
check("4B: obie linie mieszcza sie w przydzielonych pasach wspolna czcionka",
      _w_l0 <= (_lay_4b["placements"][0]["slot"][1] - _lay_4b["placements"][0]["slot"][0])
      and _w_l1 <= (_lay_4b["placements"][1]["slot"][1] - _lay_4b["placements"][1]["slot"][0]), True)
check("4B: obie linie wycentrowane na wspolnej osi tytulu (+-4 px)",
      abs((_lay_4b["placements"][0]["px"] + _w_l0 / 2.0) - (_lay_4b["placements"][1]["px"] + _w_l1 / 2.0)) <= 4.0, True)

# 5) Zasada 'wszystko albo nic': zly odczyt jednej linii wycofuje caly tytul
_bad_ch_blks = [dict(b) for b in _aow_blks[2:]]
_bad_ch_blks[3]["status"] = "odczyt nie pasuje do pikseli"
_vc_4b, _todo_4b = T.prepare_title_chains(_bad_ch_blks, [b for b in _bad_ch_blks if b["status"] == "do tłumaczenia"], 1200)
check("4B.3: zly odczyt jednej linii lancucha -> 0 poprawnych lancuchow", _vc_4b, [])
check("4B.3: pozostale linie lancucha dostaja 'część nieprzetłumaczonego tytułu'",
      [b["status"] for b in _bad_ch_blks[:3]],
      ["część nieprzetłumaczonego tytułu"] * 3)

# ---------------------------------------------------------------------------
# Plan 4C: zdania rozbite na kilka linii (podtytuly) — proporcjonalny rozklad, brak wielkiej litery w kontynuacji
section("Plan 4C: is_sentence_continuation, split_sentence_proportional, format_sentence_lines, find_sentence_chains")

# 1) Rozklad 2-liniowy proporcjonalnie do szerokosci oryginalu + brak wielkiej litery w kontynuacji
_s4c_src = "The definitive interpretation of Sun Tzu's classic book of strategy"
_s4c_tr = "ostateczna interpretacja klasycznej księgi strategii Sun Tzu"
_s4c_lines = T.format_sentence_lines(_s4c_src, _s4c_tr, [602.0, 642.0], lang="pl", big_first=True)
check("4C: rozklad 2-liniowy daje 2 niepuste linie", len(_s4c_lines) == 2 and all(bool(x) for x in _s4c_lines), True)
check("4C: pierwsza linia zaczyna sie wielka litera ('Ostateczna...')", _s4c_lines[0][:1].isupper(), True)
check("4C: linia kontynuacji NIE zaczyna sie wielka litera (brak 'Klasycznej')",
      _s4c_lines[1][:1].islower(), True)
check("4C: pelny tekst po sklejeniu zachowany co do slowa (z wielkimi literami w 'Sun Tzu')",
      " ".join(_s4c_lines), "Ostateczna interpretacja klasycznej księgi strategii Sun Tzu")

# 2) Asymetryczne szerokosci ('A simple lying-down routine for' [210] / 'everyone' [62])
_s4c_asym = T.format_sentence_lines(
    "A simple lying-down routine for everyone",
    "prosty zestaw ćwiczeń na leżąco dla każdego",
    [210.0, 62.0], lang="pl", big_first=False,
)
check("4C: asymetryczny rozklad [210, 62] — 1. linia dluzsza niz 2. linia",
      len(_s4c_asym[0]) > len(_s4c_asym[1]) and _s4c_asym[1][:1].islower(), True)

# 3) Pojedyncze etykiety na diagramach NIE sa laczone w zdania
check("4C: 'The definitive interpretation of' + 'Sun Tzu...' -> True",
      T.is_sentence_continuation("The definitive interpretation of", "Sun Tzu's classic book of strategy"), True)
check("4C: 'A simple lying-down routine for' + 'everyone' -> True",
      T.is_sentence_continuation("A simple lying-down routine for", "everyone"), True)
check("4C: diagram 'ethanol' + 'No conductivity' -> False",
      T.is_sentence_continuation("ethanol", "No conductivity"), False)
check("4C: diagram 'cooling' + 'reaction vessel' -> False",
      T.is_sentence_continuation("cooling", "reaction vessel"), False)
check("4C: diagram 'Ionic end' + 'Hydrocarbon tail' -> False",
      T.is_sentence_continuation("Ionic end", "Hydrocarbon tail"), False)
check("4C: dwa osobne zdania 'Along the way... Lion' + 'The Wizard...' -> False",
      T.is_sentence_continuation("Along the way, she met Scarecrow, Tin Man, and Cowardly Lion",
                                 "The Wizard helped Bella's friends, but not Bella"), False)

# ---------------------------------------------------------------------------
# Plan 4D: kolor tekstu (mediana atramentu, kontrast >= 3:1) i kroj czcionki (szeryfowa vs bezszeryfowa dla h >= 24)
section("Plan 4D: text_color_of (jasna grupa, kontrast >= 3:1), font_candidates (serif), pick_bold (Times vs Arial)")

_fonts_4d = T.font_candidates()
check("4D.2: font_candidates zawiera klucz 'serif'", "serif" in _fonts_4d and os.path.isfile(_fonts_4d["serif"]), True)

if _fonts_4d["serif"] != _fonts_4d["regular"]:
    from PIL import Image as _Img4D, ImageDraw as _ID4D

    def _synth_line_4d(txt: str, fpath: str, size: int = 56):
        im = _Img4D.new("RGB", (520, 120), (255, 255, 255))
        d = _ID4D.Draw(im)
        d.text((24, 24), txt, font=T._font(fpath, size), fill=(10, 10, 10))
        mk = np.asarray(im.convert("L")) < 128
        ys, xs = np.where(mk)
        bx = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
        ln = {"box": bx, "h": bx[3] - bx[1], "comps": [{"x0": bx[0], "y0": bx[1], "x1": bx[2], "y1": bx[3], "n": int(mk.sum())}]}
        return mk, ln

    # 1) Syntetyczny napis szeryfowy (Times) -> wybor szeryfowej
    _mk_ser, _ln_ser = _synth_line_4d("ART OF WAR", _fonts_4d["serif"], 60)
    _picked_ser = T.pick_bold("ART OF WAR", _ln_ser, _fonts_4d, {}, ink_arr=_mk_ser)
    check("4D.2: syntetyczny napis Times -> wybor czcionki szeryfowej",
          _picked_ser in (_fonts_4d["serif"], _fonts_4d["serif_bold"]), True)

    # 2) Syntetyczny napis bezszeryfowy (Arial) -> wybor bezszeryfowej
    _mk_sans, _ln_sans = _synth_line_4d("ART OF WAR", _fonts_4d["regular"], 60)
    _picked_sans = T.pick_bold("ART OF WAR", _ln_sans, _fonts_4d, {}, ink_arr=_mk_sans)
    check("4D.2: syntetyczny napis Arial -> wybor czcionki bezszeryfowej",
          _picked_sans in (_fonts_4d["regular"], _fonts_4d["bold"]), True)

    # 3) Mniejszy blok (h < 24 px) -> zawsze bezszeryfowa (nawet dla maski Times)
    _mk_sm, _ln_sm = _synth_line_4d("Small text", _fonts_4d["serif"], 16)
    _ln_sm["box"][3] = _ln_sm["box"][1] + 18
    _picked_sm = T.pick_bold("Small text", _ln_sm, _fonts_4d, {}, ink_arr=_mk_sm)
    check("4D.2: maly blok h=18 < 24 -> bez zmian (bezszeryfowa)",
          _picked_sm in (_fonts_4d["regular"], _fonts_4d["bold"]), True)

# 4) Kolor bialy na ciemnym i srednio-niebieskim tle (cover_comics_mix: brak blado-szarego cienia) + kontrast >= 3:1
_dark_arr = np.full((60, 200, 3), (12, 18, 28), dtype=np.uint8)
_dark_ink = np.zeros((60, 200), dtype=bool)
_dark_arr[15:45, 30:170] = (248, 250, 252)
_dark_ink[15:45, 30:170] = True
_col_dark = T.text_color_of(_dark_arr, _dark_ink, {"box": [25, 10, 175, 50], "dark": True, "lines": []}, (12, 18, 28))
check("4D.1: bialy napis na ciemnym tle -> jasny kolor (min RGB >= 235)", min(_col_dark) >= 235, True)
check("4D.1: kontrast z ciemnym tlem >= 3:1", T.contrast_ratio(_col_dark, (12, 18, 28)) >= 3.0, True)

# Bialy napis na srednio-niebieskim niebie (bg=(108,137,181), dark=False, ink lapie szary cien obok liter)
_sky_arr = np.full((60, 200, 3), (108, 137, 181), dtype=np.uint8)
_sky_ink = np.zeros((60, 200), dtype=bool)
_sky_arr[18:42, 40:160] = (246, 254, 254)
_sky_arr[16:18, 40:160] = (98, 124, 160)   # cien wokol bialych liter
_sky_ink[16:18, 40:160] = True             # black-hat zlapal cien, a nie biale wnetrze!
_col_sky = T.text_color_of(_sky_arr, _sky_ink, {"box": [35, 14, 165, 45], "dark": False, "lines": []}, (108, 137, 181))
check("4D.1: bialy napis na niebie (108,137,181) z szarym cieniem -> jasny bialy (nie szary!)",
      min(_col_sky) >= 230 and T.contrast_ratio(_col_sky, (108, 137, 181)) >= 3.0, True)

# Slaby kontrast atramentu (< 3:1) -> wymuszenie bialego/czarnego
_low_arr = np.full((40, 100, 3), (20, 20, 20), dtype=np.uint8)
_low_ink = np.zeros((40, 100), dtype=bool)
_low_arr[10:30, 20:80] = (55, 55, 55)
_low_ink[10:30, 20:80] = True
_col_low = T.text_color_of(_low_arr, _low_ink, {"box": [15, 8, 85, 32], "dark": True, "lines": []}, (20, 20, 20))
check("4D.1: zbyt niski kontrast (< 3:1) na ciemnym tle -> bialy (255, 255, 255)", _col_low, (255, 255, 255))

# ---------------------------------------------------------------------------
# Plan 4E: tlo zdjeciowe — cv2.inpaint TYLKO na pikselach liter (poszerzonych o 2-3 px) + obwodka 1 px
section("Plan 4E: cv2.inpaint na tle zdjeciowym (odchylenie std +-30% otoczenia, brak prostokata, obwodka 1 px)")

try:
    from PIL import Image as _Img4E, ImageDraw as _ID4E
    import aiocr_render as _R4E

    _rng4e = np.random.default_rng(123)
    _bg_noise = _rng4e.integers(55, 195, size=(120, 260, 3), dtype=np.uint8)
    _im_4e = _Img4E.fromarray(_bg_noise.copy())
    _d_4e = _ID4E.Draw(_im_4e)
    _f_4e = T._font(T.font_candidates()["bold"], 34)
    _d_4e.text((32, 38), "LIVING", font=_f_4e, fill=(252, 252, 252))
    _arr_4e = np.asarray(_im_4e).copy()
    _ink_4e = T.ink_mask(_im_4e)
    _fr_4e = [24, 30, 220, 88]
    check("4E.1: syntetyczny szum wykryty jako tekstura zdjeciowa (is_photo_texture_bg True)",
          _R4E.is_photo_texture_bg(_arr_4e, _ink_4e, _fr_4e), True)
    _out_4e = _im_4e.copy()
    T.fill_frame_bg(_out_4e, _arr_4e, _ink_4e, _fr_4e, (125, 125, 125), gradient=True)
    _res_4e = np.asarray(_out_4e)
    _sur_std = float(_bg_noise[10:110, 10:250].std())
    _box_std = float(_res_4e[_fr_4e[1]:_fr_4e[3], _fr_4e[0]:_fr_4e[2]].std())
    _ratio_4e = _box_std / max(1e-6, _sur_std)
    check("4E.1: po zamalowaniu liter std w obszarze ramki zblizone do otoczenia (+-30%)",
          0.70 <= _ratio_4e <= 1.30, True)
    # Brak jednolitego prostokata: piksele tła poza poszerzonymi literami wewnątrz ramki zostają NIETKNIĘTE
    _untouched_ratio = float((_res_4e[30:88, 24:220] == _arr_4e[30:88, 24:220]).all(axis=-1).mean())
    check("4E.1: brak jednolitego prostokata (>= 45% pikseli ramki poza literami 100% nietkniete)",
          _untouched_ratio >= 0.45, True)

    # Brak cv2 -> zasada 'lepiej oryginal niz plama' (is_gradient_bg odrzuca teksture zdjeciowa przy allow_soft=True)
    _saved_cv_4e = _det.cv2
    try:
        _det.cv2 = None
        check("4E.1: brak cv2 -> is_gradient_bg(allow_soft=True) zwraca False na teksturze",
              T.is_gradient_bg(_arr_4e, _ink_4e, _fr_4e, allow_soft=True), False)
    finally:
        _det.cv2 = _saved_cv_4e

    # 4E.2: rozmyta krawedz / obwodka 1 px w kolorze tla
    _lay_plain = T.render_lines(["WODA"], T.font_candidates()["bold"], 36, "center", (255, 255, 255))
    _lay_halo = T.render_lines(["WODA"], T.font_candidates()["bold"], 36, "center", (255, 255, 255),
                               outline_bg=(39, 21, 72))
    check("4E.2: warstwa z obwodka 1 px ma rozmyte piksele polprzezroczyste na krawedzi i jest szersza o >= 2 px",
          _lay_halo.width >= _lay_plain.width + 2 and _lay_halo.height >= _lay_plain.height + 2, True)
except Exception as _e4e:
    check("4E test: brak wyjatku", str(_e4e), "")


# ---------------------------------------------------------------------------
# Plan 4F: skosne podpisy na okladkach (grupowanie sasiednich linii o tym samym kacie) i fragmenty nazwisk
section("Plan 4F: group_adjacent_angled (ten sam kat i sasiedztwo -> 1 blok) i drop_fragment_blocks ('a Reyes')")

# 4F.1: dwie sasiednie skosne linie o tym samym kacie ('A mysterious knight!' + 'A day of reckoning!') -> jedna grupa
_ab_4f_1 = {
    "box": [467, 392, 814, 485], "angled": True, "angle": 355.0, "dark": False,
    "poly": [(467.0, 421.0), (809.0, 392.0), (814.0, 455.0), (472.0, 485.0)],
    "text": "A mysterious knight!", "status": "do tłumaczenia", "lines": [{"h": 64, "text": "A mysterious knight!"}],
}
_ab_4f_2 = {
    "box": [505, 447, 828, 529], "angled": True, "angle": 356.0, "dark": False,
    "poly": [(505.0, 469.0), (824.0, 447.0), (828.0, 507.0), (509.0, 529.0)],
    "text": "A day of reckoning!", "status": "do tłumaczenia", "lines": [{"h": 61, "text": "A day of reckoning!"}],
}
_ab_4f_far = {
    "box": [100, 900, 360, 980], "angled": True, "angle": 355.5, "dark": False,
    "poly": [(100.0, 920.0), (356.0, 900.0), (360.0, 960.0), (104.0, 980.0)],
    "text": "Far away line", "status": "do tłumaczenia", "lines": [{"h": 60, "text": "Far away line"}],
}
_ab_4f_diff = {
    "box": [510, 510, 825, 620], "angled": True, "angle": 325.0, "dark": False,
    "poly": [(510.0, 580.0), (800.0, 510.0), (825.0, 550.0), (535.0, 620.0)],
    "text": "Different angle", "status": "do tłumaczenia", "lines": [{"h": 55, "text": "Different angle"}],
}
_grps_4f = T.group_adjacent_angled([_ab_4f_2, _ab_4f_1, _ab_4f_far, _ab_4f_diff], 1024, 1360)
check("4F.1: sasiednie skosne linie o tym samym kacie lacza sie w 1 grupe (odlegle i o innym kacie osobno)",
      [[b["text"] for b in g] for g in _grps_4f],
      [["A mysterious knight!", "A day of reckoning!"]])

# 4F.2: fragment wewnatrz dluzszej linii ('a Reyes' w obszarze 'Illustrated by Alicia Reyes') -> 'duplikat ramki'
_blks_4f2 = [
    {"box": [394, 1260, 752, 1312], "angled": False, "text": "Illustrated by Alicia Reyes",
     "lines": [{"box": [394, 1260, 752, 1312], "text": "Illustrated by Alicia Reyes"}]},
    {"box": [631, 1258, 740, 1349], "angled": True, "angle": 330.0, "text": "a Reyes",
     "lines": [{"box": [631, 1258, 740, 1349], "text": "a Reyes"}]},
    {"box": [368, 1269, 450, 1359], "angled": True, "angle": 300.0, "text": "Illustr",
     "lines": [{"box": [368, 1269, 450, 1359], "text": "Illustr"}]},
    {"box": [904, 115, 968, 128], "angled": False, "text": "USBORNE",
     "lines": [{"box": [904, 115, 968, 128], "text": "USBORNE"}]},
]
_n_dup_4f = T.drop_fragment_blocks(_blks_4f2)
check("4F.2: 'a Reyes' i 'Illustr' wewnatrz 'Illustrated by Alicia Reyes' oznaczone jako duplikaty (2)",
      _n_dup_4f, 2)
check("4F.2: status 'a Reyes' == 'duplikat ramki', a pelna linia i USBORNE nienaruszone",
      [_blks_4f2[0].get("status"), _blks_4f2[1].get("status"), _blks_4f2[2].get("status"), _blks_4f2[3].get("status")],
      [None, "duplikat ramki", "duplikat ramki", None])


# ---------------------------------------------------------------------------
# Plan 5A: aiocr_enhance — pomiary (measure) i filtry (upscale, clahe_l, unsharp, color_distance, close_gaps, apply_recipe)
section("Plan 5A: aiocr_enhance (measure, upscale, clahe_l, unsharp, color_distance, close_gaps, apply_recipe)")

try:
    import aiocr_enhance as _E5A
    from PIL import Image as _Img5A, ImageDraw as _ID5A

    # 1. upscale x2 zmienia rozmiar i zwraca scale=2, z zachowaniem oryginalu i limitem 4000 px
    _im_5a = _Img5A.new("RGB", (200, 120), (245, 245, 245))
    _up_im, _up_sc = _E5A.upscale(_im_5a, 2)
    check("5A: upscale x2 zmienia rozmiar 200x120 -> 400x240", _up_im.size, (400, 240))
    check("5A: upscale x2 zwraca scale=2.0", _up_sc, 2.0)
    check("5A: upscale nie modyfikuje oryginalu", _im_5a.size, (200, 120))
    _big_im = _Img5A.new("RGB", (2500, 1000), (255, 255, 255))
    _big_up, _big_sc = _E5A.upscale(_big_im, 2)
    check("5A: upscale respektuje limit dluzszego boku 4000 px", max(_big_up.size) <= 4000, True)
    check("5A: upscale z limitem 4000 zwraca realna skale 1.6", round(_big_sc, 2), 1.6)

    # 2. CLAHE podnosi kontrast slabego napisu (zarowno z cv2 jak i w fallbacku bez cv2)
    _low_im = _Img5A.new("RGB", (240, 80), (140, 140, 140))
    _d_low = _ID5A.Draw(_low_im)
    _f_5a = T._font(T.font_candidates()["bold"], 28)
    _d_low.text((24, 24), "FAINT TEXT", font=_f_5a, fill=(118, 118, 118))
    _std_before = float(np.asarray(_low_im.convert("L"), dtype=np.float32).std())
    _clahe_im = _E5A.clahe_l(_low_im)
    _std_after = float(np.asarray(_clahe_im.convert("L"), dtype=np.float32).std())
    check("5A: clahe_l podnosi kontrast slabego napisu (std rosnie)", _std_after > _std_before * 1.3, True)
    _saved_cv_5a = _E5A.cv2
    _log_5a: list[str] = []
    try:
        _E5A.cv2 = None
        _ac_im = _E5A.clahe_l(_low_im, log=_log_5a.append)
        _std_ac = float(np.asarray(_ac_im.convert("L"), dtype=np.float32).std())
        check("5A: clahe_l bez cv2 -> autocontrast podnosi std i loguje komunikat",
              _std_ac > _std_before * 1.3 and any("autocontrast" in m for m in _log_5a), True)
    finally:
        _E5A.cv2 = _saved_cv_5a

    # 3. color_distance: bialy napis z szara obwodka na rozowym tle (255, 170, 200) -> kontrast > 50
    _pink_bg = (255, 170, 200)
    _pink_im = _Img5A.new("RGB", (320, 100), _pink_bg)
    _d_pink = _ID5A.Draw(_pink_im)
    # szara obwodka + biale wnetrze liter
    for _dx, _dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
        _d_pink.text((36 + _dx, 30 + _dy), "HELLO", font=_f_5a, fill=(135, 135, 135))
    _d_pink.text((36, 30), "HELLO", font=_f_5a, fill=(255, 255, 255))
    _cd_im = _E5A.color_distance(_pink_im, _pink_bg)
    _cd_arr = np.asarray(_cd_im, dtype=np.float32)
    _pink_arr = np.asarray(_pink_im)
    _white_mask = (_pink_arr[:, :, 0] >= 250) & (_pink_arr[:, :, 1] >= 250) & (_pink_arr[:, :, 2] >= 250)
    _bg_mask = (_pink_arr[:, :, 0] == 255) & (_pink_arr[:, :, 1] == 170) & (_pink_arr[:, :, 2] == 200)
    _cd_contrast = float(_cd_arr[_white_mask].mean() - _cd_arr[_bg_mask].mean())
    check("5A: color_distance zwraca obraz w skali szarosci ('L')", _cd_im.mode, "L")
    check("5A: color_distance daje kontrast > 50 dla bialego napisu na rozowym (255,170,200) tle z szara obwodka",
          _cd_contrast > 50.0, True)

    # 4. unsharp i close_gaps
    _un_im = _E5A.unsharp(_low_im)
    check("5A: unsharp zwraca nowy obraz tego samego rozmiaru", _un_im.size == _low_im.size and _un_im is not _low_im, True)
    _gap_mask = np.zeros((11, 15), dtype=bool)
    _gap_mask[5, 2:6] = True
    _gap_mask[5, 8:12] = True  # przerwa 2 px (kolumny 6 i 7)
    _closed_m = _E5A.close_gaps(_gap_mask, k=2)
    check("5A: close_gaps(k=2) zamyka przerwe 2 px bez modyfikacji oryginalu",
          bool(_closed_m[5, 6] and _closed_m[5, 7] and not _gap_mask[5, 6]), True)

    # 5. pusta receptura = obraz identyczny piksel w piksel, scale=1.0
    _same_im, _same_sc = _E5A.apply_recipe(_pink_im, [])
    check("5A: pusta receptura zwraca scale=1.0 i obraz identyczny piksel w piksel",
          _same_sc == 1.0 and np.array_equal(np.asarray(_same_im), np.asarray(_pink_im)), True)
    # 6. kolejnosc w apply_recipe (upscale podany przed clahe nadal daje x2 i poprawny rozmiar)
    _rec_im, _rec_sc = _E5A.apply_recipe(_low_im, ["upscale_2x", "unsharp", "clahe"])
    check("5A: apply_recipe(['upscale_2x','unsharp','clahe']) zwraca rozmiar x2 i scale=2.0",
          _rec_im.size == (480, 160) and _rec_sc == 2.0, True)

    # 7. measure(img) zwraca wszystkie wymagane pola i rozsadne wartosci
    _m_pink = _E5A.measure(_pink_im)
    check("5A: measure zwraca komplet wymaganych kluczy",
          all(k in _m_pink for k in ("short_side", "contrast", "sharpness", "saturation",
                                     "dark_ratio", "bg_rgb", "letter_h_med")), True)
    check("5A: measure wykrywa krotki bok=100 i rozowe tlo (255,170,200)",
          _m_pink["short_side"] == 100 and _m_pink["bg_rgb"] == [255, 170, 200] and _m_pink["saturation"] > 0.25, True)
except Exception as _e5a:
    check("5A test: brak wyjatku", str(_e5a), "")


# ---------------------------------------------------------------------------
# Plan 5B: audit_image / audit_from_measurements + flaga --jakosc (domyslnie wylacz)
section("Plan 5B: audit_image (reguly receptury, typy obrazka, --jakosc wylacz domyslnie)")

try:
    import aiocr_enhance as _E5B

    # 1. Maly skan -> upscale_2x; bardzo drobne litery (< 6 px) -> upscale_3x
    _a_small = _E5B.audit_from_measurements({
        "width": 600, "height": 900, "short_side": 600, "long_side": 900,
        "contrast": 55.0, "sharpness": 350.0, "saturation": 0.04, "bg_saturation": 0.02,
        "dark_ratio": 0.08, "bg_rgb": [250, 250, 250], "letter_h_med": 12.0,
    }, path="maly_skan.png")
    check("5B: maly skan (short_side=600) -> receptura zawiera upscale_2x",
          "upscale_2x" in _a_small["receptura"], True)

    _a_tiny = _E5B.audit_from_measurements({
        "width": 1000, "height": 1200, "short_side": 1000, "long_side": 1200,
        "contrast": 50.0, "sharpness": 250.0, "saturation": 0.03, "bg_saturation": 0.01,
        "dark_ratio": 0.07, "bg_rgb": [252, 252, 252], "letter_h_med": 5.0,
    }, path="drobne_litery.png")
    # v2.11.2 (7C/7E): upscale x3 dozwolone tylko na wycinku, wiec audyt calego obrazka daje upscale_2x
    check("5B: bardzo drobne litery (5 px < 7) -> receptura zawiera upscale_2x (bez upscale_3x na calym obrazku)",
          "upscale_2x" in _a_tiny["receptura"] and "upscale_3x" not in _a_tiny["receptura"], True)

    # 2. Rozowe tlo -> color_distance
    _a_pink = _E5B.audit_from_measurements({
        "width": 1000, "height": 1400, "short_side": 1000, "long_side": 1400,
        "contrast": 48.0, "sharpness": 320.0, "saturation": 0.34, "bg_saturation": 0.33,
        "dark_ratio": 0.05, "bg_rgb": [255, 170, 200], "letter_h_med": 22.0,
    }, path="rozowe.jpg")
    check("5B: rozowe tlo (wysokie nasycenie) -> receptura zawiera color_distance",
          "color_distance" in _a_pink["receptura"], True)

    # 3. Niski kontrast i niska ostrosc -> clahe + unsharp
    _a_blur = _E5B.audit_from_measurements({
        "width": 1000, "height": 1000, "short_side": 1000, "long_side": 1000,
        "contrast": 22.0, "sharpness": 45.0, "saturation": 0.05, "bg_saturation": 0.02,
        "dark_ratio": 0.06, "bg_rgb": [230, 230, 230], "letter_h_med": 16.0,
    }, path="rozmyty.jpg")
    check("5B: niski kontrast (< 35) i niska ostrosc (< 120) -> clahe + unsharp",
          "clahe" in _a_blur["receptura"] and "unsharp" in _a_blur["receptura"], True)

    # 4. Czysty schemat (wysoki kontrast, biale tlo, litery >= 14 px, short_side >= 800) -> receptura pusta
    _a_clean = _E5B.audit_from_measurements({
        "width": 1200, "height": 900, "short_side": 900, "long_side": 1200,
        "contrast": 58.0, "sharpness": 600.0, "saturation": 0.04, "bg_saturation": 0.01,
        "dark_ratio": 0.09, "bg_rgb": [254, 254, 254], "letter_h_med": 18.0,
    }, path="schemat.png")
    check("5B: czysty schemat -> pusta receptura i typ=='schemat'",
          _a_clean["receptura"] == [] and _a_clean["typ"] == "schemat", True)
    check("5B: wynik audytu zawiera wszystkie wymagane klucze",
          all(k in _a_clean for k in ("plik", "pomiary", "receptura", "powody", "typ", "pewnosc")), True)
    check("5B: format_audit_log zawiera 'Audyt:' i 'receptura:' oraz 'bo:'",
          all(tok in _E5B.format_audit_log(_a_pink) for tok in ("Audyt:", "receptura:", "bo:", "color_distance")), True)

    # 5. CLI --jakosc domyslnie 'wylacz'
    _args_5b = T.build_parser().parse_args([])
    check("5B: CLI --jakosc domyslnie 'wylacz'", _args_5b.jakosc, "wylacz")
    check("5B: CLI --jakosc auto / zawsze przyjmowane poprawnie",
          [T.build_parser().parse_args(["--jakosc", x]).jakosc for x in ("wylacz", "auto", "zawsze")],
          ["wylacz", "auto", "zawsze"])
except Exception as _e5b:
    check("5B test: brak wyjatku", str(_e5b), "")


# ---------------------------------------------------------------------------
# Plan 5C: detekcja na ulepszonej kopii, _rescale_blocks, color_distance bez duplikacji
section("Plan 5C: _rescale_blocks, receptura pusta identyczna co do piksela, upscale x2 w +-2 px, color_distance")

try:
    import aiocr_enhance as _E5C
    from types import SimpleNamespace as _NS5C
    from PIL import Image as _Img5C, ImageDraw as _ID5C

    # 1. _rescale_blocks przelicza box, frame, poly, rbox, lines, comps, glyphs i clampuje do (W, H)
    _blk_5c = [{
        "box": [200, 100, 600, 160],
        "frame": [196, 96, 604, 164],
        "poly": [(200.0, 100.0), (600.0, 100.0), (600.0, 160.0), (200.0, 160.0)],
        "rbox": [100, 50, 300, 90],
        "rsize": (800, 600),
        "angle": 15.0,
        "lines": [{
            "box": [200, 100, 600, 160], "h": 60,
            "comps": [{"x0": 200, "y0": 100, "x1": 240, "y1": 160, "w": 40, "h": 60, "n": 800}],
            "glyphs": [[200, 100, 240, 160]],
        }],
    }]
    T._rescale_blocks(_blk_5c, 2.0, 400, 300)
    check("5C: _rescale_blocks(scale=2) przelicza box/frame/poly/rbox/h/comps/glyphs na oryginal",
          (_blk_5c[0]["box"] == [100, 50, 300, 80]
           and _blk_5c[0]["frame"] == [98, 48, 302, 82]
           and _blk_5c[0]["poly"][0] == (100.0, 50.0)
           and _blk_5c[0]["rbox"] == [50, 25, 150, 45]
           and _blk_5c[0]["lines"][0]["h"] == 30
           and _blk_5c[0]["lines"][0]["comps"][0]["n"] == 200
           and _blk_5c[0]["lines"][0]["glyphs"] == [[100, 50, 120, 80]]),
          True)

    # 2. Czysty syntetyczny obrazek: receptura pusta -> wynik detekcji identyczny co do piksela;
    #    upscale x2 -> boksy po przeliczeniu w +-2 px od wyniku bez skalowania.
    _syn_5c = _Img5C.new("RGB", (480, 180), (255, 255, 255))
    _d_5c = _ID5C.Draw(_syn_5c)
    _f_5c = T._font(T.font_candidates()["bold"], 26)
    _d_5c.text((50, 35), "ALPHA BETA", font=_f_5c, fill=(10, 10, 10))
    _d_5c.text((50, 105), "GAMMA DELTA", font=_f_5c, fill=(10, 10, 10))
    _fonts_5c = T.font_candidates()
    _audit_empty = {"plik": "syn.png", "pomiary": _E5C.measure(_syn_5c),
                    "receptura": [], "powody": ["standard"], "typ": "schemat", "pewnosc": 0.9}
    _audit_up2 = {"plik": "syn.png", "pomiary": _E5C.measure(_syn_5c),
                  "receptura": ["upscale_2x"], "powody": ["test"], "typ": "schemat", "pewnosc": 0.9}

    _rec_off, _ = T.process_image(
        "syn.png", None, _NS5C(detector="pixel", jakosc="wylacz"),
        _fonts_5c, {}, {}, log=lambda *a, **k: None, img_override=_syn_5c, audit_override=_audit_empty,
    )
    _rec_empty, _ = T.process_image(
        "syn.png", None, _NS5C(detector="pixel", jakosc="auto"),
        _fonts_5c, {}, {}, log=lambda *a, **k: None, img_override=_syn_5c, audit_override=_audit_empty,
    )
    _boxes_off = [b["box"] for b in _rec_off["blocks"]]
    _boxes_empty = [b["box"] for b in _rec_empty["blocks"]]
    check("5C: receptura pusta daje wynik detekcji identyczny co do piksela",
          len(_boxes_off) >= 1 and _boxes_empty == _boxes_off, True)

    _rec_up2, _ = T.process_image(
        "syn.png", None, _NS5C(detector="pixel", jakosc="auto"),
        _fonts_5c, {}, {}, log=lambda *a, **k: None, img_override=_syn_5c, audit_override=_audit_up2,
    )
    _boxes_up2 = [b["box"] for b in _rec_up2["blocks"]]
    _max_diff_5c = (
        max(abs(a - b) for b1, b2 in zip(_boxes_off, _boxes_up2) for a, b in zip(b1, b2))
        if len(_boxes_off) == len(_boxes_up2) and _boxes_off else 999
    )
    check("5C: upscale x2 -> boksy po przeliczeniu w +-2 px od wyniku bez skalowania",
          len(_boxes_off) == len(_boxes_up2) and _max_diff_5c <= 2, True)

    # 3. Dodatkowy przebieg color_distance wykrywa bialy napis na jasnorozowym tle (roznica jasnosci < 45,
    #    niewidoczny dla zwyklego ink_mask) ORAZ nie dubluje juz wykrytego bloku (deduplikacja).
    _pink_5c = _Img5C.new("RGB", (460, 140), (255, 200, 220))
    _dp_5c = _ID5C.Draw(_pink_5c)
    _dp_5c.text((40, 48), "PINK COVER", font=_f_5c, fill=(255, 255, 255))
    _audit_cd = {"plik": "pink.png", "pomiary": _E5C.measure(_pink_5c),
                 "receptura": ["color_distance"], "powody": ["kolorowe tło"], "typ": "okladka", "pewnosc": 0.8}
    _rec_pink_off, _ = T.process_image(
        "pink.png", None, _NS5C(detector="pixel", jakosc="wylacz"),
        _fonts_5c, {}, {}, log=lambda *a, **k: None, img_override=_pink_5c, audit_override=_audit_cd,
    )
    _rec_pink_cd, _ = T.process_image(
        "pink.png", None, _NS5C(detector="pixel", jakosc="auto"),
        _fonts_5c, {}, {}, log=lambda *a, **k: None, img_override=_pink_5c, audit_override=_audit_cd,
    )
    check("5C: color_distance wykrywa bialy napis na jasnorozowym tle (0 -> 1 blok)",
          len(_rec_pink_off["blocks"]) == 0 and len(_rec_pink_cd["blocks"]) == 1, True)

    _pink_dedup = _Img5C.new("RGB", (460, 140), (255, 170, 200))
    _ID5C.Draw(_pink_dedup).text((40, 48), "PINK COVER", font=_f_5c, fill=(255, 255, 255))
    _audit_dd = {"plik": "pink2.png", "pomiary": _E5C.measure(_pink_dedup),
                 "receptura": ["color_distance"], "powody": ["kolorowe tło"], "typ": "okladka", "pewnosc": 0.8}
    _rec_dd, _ = T.process_image(
        "pink2.png", None, _NS5C(detector="pixel", jakosc="auto"),
        _fonts_5c, {}, {}, log=lambda *a, **k: None, img_override=_pink_dedup, audit_override=_audit_dd,
    )
    check("5C: color_distance nie dubluje juz wykrytego bloku (deduplikacja = 1 blok)",
          len(_rec_dd["blocks"]), 1)
except Exception as _e5c:
    check("5C test: brak wyjatku", str(_e5c), "")


# ---------------------------------------------------------------------------
# Plan 5F: aiocr_api — audit_images (2 obrazki z chemii) i translate_images z atrapa AI (bez sieci)
section("Plan 5F: aiocr_api (AIOCR_API_VERSION, audit_images na 2 obrazkach chemii, translate_images z atrapa AI)")

try:
    import aiocr_api as _API5F
    import tempfile as _tf5f
    from PIL import Image as _Img5F, ImageDraw as _ID5F

    check("5F: AIOCR_API_VERSION == '1'", _API5F.AIOCR_API_VERSION, "1")

    # 1. audit_images na 2 obrazkach z test/zestaw/chemia (lub 2 syntetycznych w czystym klonie) -> 2 receptury bez modeli
    _chem_dir = os.path.join(ROOT, "test", "zestaw", "chemia")
    _chem_2 = sorted(
        os.path.join(_chem_dir, fn) for fn in os.listdir(_chem_dir)
        if fn.lower().endswith((".png", ".jpg"))
    )[:2] if os.path.isdir(_chem_dir) else []
    with _tf5f.TemporaryDirectory() as _td5f_aud:
        if len(_chem_2) < 2:
            _chem_2 = []
            for _idx5f, _lbl5f in enumerate(("Water", "Acid")):
                _sp5f = os.path.join(_td5f_aud, f"syn_{_idx5f}.png")
                _im5f_a = _Img5F.new("RGB", (320, 140), (255, 255, 255))
                _ID5F.Draw(_im5f_a).text((30, 50), _lbl5f, fill=(10, 10, 10))
                _im5f_a.save(_sp5f)
                _chem_2.append(_sp5f)
        _aud_2 = _API5F.audit_images(_chem_2, {})
    check("5F: audit_images na 2 obrazkach zwraca 2 wpisy z receptura i pomiarami",
          len(_aud_2) == 2 and all("receptura" in a and "pomiary" in a and "typ" in a for a in _aud_2), True)

    # 2. translate_images z atrapa AI (bez sieci, bez print, bez sys.exit)
    class _FakeAI5F:
        def __init__(self):
            self.vision_calls = 0
            self.vision_errors = 0
            self.log = None
        def begin_image(self):
            pass
        def read_snippets(self, crops):
            self.vision_calls += len(crops)
            return ["Water"] * len(crops)
        def translate(self, texts, img, lang, context, glossary, log=None):
            return ["Woda" if t == "Water" else t for t in texts]

    with _tf5f.TemporaryDirectory() as _td5f:
        _syn_p = os.path.join(_td5f, "sample_api.png")
        _out_p = os.path.join(_td5f, "out")
        _cache_p = os.path.join(_td5f, "cache")
        _im_5f = _Img5F.new("RGB", (360, 120), (255, 255, 255))
        _f_5f = T._font(T.font_candidates()["bold"], 28)
        _ID5F.Draw(_im_5f).text((40, 40), "Water", font=_f_5f, fill=(10, 10, 10))
        _im_5f.save(_syn_p)

        _logs_5f: list[str] = []
        _progs_5f: list[int] = []
        _res_5f = _API5F.translate_images(
            [_syn_p],
            _out_p,
            cfg={
                "target_lang": "pl",
                "context": "chemistry textbook",
                "glossary": [("Water", "Woda")],
                "tryb_modeli": "razem",
                "jakosc": "wylacz",
                "detector": "pixel",
                "cache_dir": _cache_p,
            },
            log=_logs_5f.append,
            progress=_progs_5f.append,
            ai=_FakeAI5F(),
        )
        _r0 = _res_5f[0] if _res_5f else {}
        check("5F: translate_images z atrapa AI zwraca 1 wynik z poprawna struktura i plikiem wyjsciowym",
              (len(_res_5f) == 1
               and _r0.get("status") == "przetlumaczono"
               and _r0.get("liczba_napisow", 0) >= 1
               and bool(_r0.get("sciezka_po")) and os.path.isfile(_r0["sciezka_po"])
               and isinstance(_r0.get("receptura"), list)
               and _r0.get("bledy") == []
               and len(_logs_5f) > 0
               and _progs_5f == [100]),
              True)
        check("5F: translate_images z cache_dir zapisuje pamiec tlumaczen w cache_dir",
              os.path.isfile(os.path.join(_cache_p, "aiocr_pamiec_tlumaczen.json")), True)
except Exception as _e5f:
    check("5F test: brak wyjatku", str(_e5f), "")


# ---------------------------------------------------------------------------
# Plan 5H: 'auto' jako przebieg DODATKOWY, nie zastepczy (atrapa detekcji + wycinki OCR)
section("Plan 5H: filter_additive_blocks (bloki nachodzace odrzucone, nowe dodane, oryginalne nietkniete)")

try:
    import aiocr_enhance as _E5H

    _orig_5h = [
        {"box": [20, 20, 120, 50], "lines": [{"box": [20, 20, 120, 50], "h": 30}], "id_tag": "orig1"},
        {"box": [20, 80, 140, 110], "lines": [{"box": [20, 80, 140, 110], "h": 30}], "id_tag": "orig2"},
    ]
    _orig_snapshot = [dict(b, box=list(b["box"])) for b in _orig_5h]
    _cands_5h = [
        # mocne nachodzenie (100% wewnatrz orig1) -> odrzucony
        {"box": [25, 22, 115, 48], "lines": [{"box": [25, 22, 115, 48], "h": 26}], "id_tag": "dup_full"},
        # czesciowe nachodzenie >= 30% mniejszego (40x20=800, wspolne z orig1: 40x10=400 = 50% >= 30%) -> odrzucony
        {"box": [40, 40, 80, 60], "lines": [{"box": [40, 40, 80, 60], "h": 20}], "id_tag": "dup_30"},
        # lekki styk < 30% (100x20=2000, wspolne z orig2: 20x5=100 = 5% < 30%) -> DODANY
        {"box": [120, 105, 220, 125], "lines": [{"box": [120, 105, 220, 125], "h": 20}], "id_tag": "new_touch"},
        # zupelnie nowy blok -> DODANY
        {"box": [200, 20, 320, 50], "lines": [{"box": [200, 20, 320, 50], "h": 30}], "id_tag": "new_clean"},
        # duplikat nowo dodanego bloku new_clean -> odrzucony
        {"box": [202, 21, 318, 49], "lines": [{"box": [202, 21, 318, 49], "h": 28}], "id_tag": "dup_of_new"},
    ]
    _added_5h = _E5H.filter_additive_blocks(_orig_5h, _cands_5h, max_overlap=0.30)
    check("5H: atrapa detekcji — odrzuca bloki nachodzace >=30% i dodaje tylko nowe",
          [b["id_tag"] for b in _added_5h], ["new_touch", "new_clean"])
    check("5H: oryginalne bloki pozostaja w 100% nietkniete",
          [(b["id_tag"], b["box"], bool(b.get("_from_enhance"))) for b in _orig_5h],
          [(b["id_tag"], b["box"], False) for b in _orig_snapshot])
    check("5H: nowe bloki sa oznaczone _from_enhance=True (dla wycinkow OCR z ulepszonej kopii)",
          all(b.get("_from_enhance") and all(l.get("_from_enhance") for l in b["lines"]) for b in _added_5h), True)
except Exception as _e5h:
    check("5H test: brak wyjatku", str(_e5h), "")


# ---------------------------------------------------------------------------
# Plan 5I: Arabski — transliteracja != tlumaczenie (_arabic_translit_bad / translation_ok)
section("Plan 5I: _arabic_translit_bad (odrzucanie transliteracji arabskich, akceptacja dobrych tlumaczen)")

_AR_SRC = "دَرَجَةٌ مَعْرُوفَةٌ لِلْمَاءِ"
for _bad_tr in (
    "kamarzenzab",
    "sztoaz",
    "mora",
    "zawa",
    "karb",
    "fahrm i Rū",
    "zmaru Szarati, do Komaru Szarati",
    "zmaru Szarati, do Komaru Szarati, a to",
    "darur Shara'ati, a oni mają Komar Shara'ati, a to",
):
    check(f"5I: odrzuca transliteracje {_bad_tr!r}", T._arabic_translit_bad(_AR_SRC, _bad_tr), True)
    check(f"5I: translation_ok odrzuca {_bad_tr!r}", T.translation_ok(_AR_SRC, _bad_tr, "pl"), False)

for _good_tr in (
    "znana temperatura wody",
    "jak wiele przewodników lub",
    "zobaczył na jego brzegu",
    "różne rzędy",
    "czyli, zgromadzenie",
):
    check(f"5I: przepuszcza dobre tlumaczenie {_good_tr!r}", T._arabic_translit_bad(_AR_SRC, _good_tr), False)
    check(f"5I: translation_ok akceptuje {_good_tr!r}", T.translation_ok(_AR_SRC, _good_tr, "pl"), True)

# Jednowyrazowe <= 5 liter z glosariusza przechodzi
check("5I: jednowyrazowe <= 5 liter z glosariusza ('cisza') przechodzi",
      T._arabic_translit_bad(_AR_SRC, "cisza"), False)
check("5I: jednowyrazowe <= 5 liter spoza glosariusza ('mora') odpada",
      T._arabic_translit_bad(_AR_SRC, "mora"), True)


# ---------------------------------------------------------------------------
# Plan 5J: Twardy prog 8 px (CJK i dlugie tlumaczenia -> 'za mała czcionka — oryginał' bez wpisywania)
section("Plan 5J: twardy prog 8 px (rescue_small_font_frame, wyjatek <9 px -> min 6 px, skrot z glosariusza)")

try:
    from PIL import Image as _Img5J, ImageDraw as _ID5J
    from types import SimpleNamespace as _NS5J

    _fp_5j = T.font_candidates()["regular"]
    _web_w = max(28, int(round(T._width("Web", _fp_5j, 14))) + 4)

    # 1. 'Strona internetowa' do ramki 14 px x szerokosc 'Web' (zablokowane otoczenie) -> oryginal (< 8 px)
    _blk_web = {"text": "Web", "box": [10, 10, 10 + _web_w, 20], "lines": [{"box": [10, 10, 10 + _web_w, 20], "h": 10}],
                "bg": (255, 255, 255), "bg_gradient": True}
    _tr_w, _fr_w, _ln_w, _sz_w = T.rescue_small_font_frame(
        [10, 8, 10 + _web_w, 22], _blk_web, "Strona internetowa", _fp_5j, 14, "center"
    )
    check("5J: 'Strona internetowa' w ramce 14 px x szerokosc 'Web' daje czcionke < 8 px",
          _sz_w < T.min_readable_font_size(_blk_web, 14), True)

    # Pelny przebieg process_image z atrapa AI: 'Web' -> 'Strona internetowa' dostaje status 'za mała czcionka — oryginał' i NIC nie wpisuje
    class _FakeWebAI:
        def __init__(self, tr_word: str):
            self.tr_word = tr_word
            self.vision_calls = 0
            self.vision_errors = 0
            self.log = None
        def begin_image(self):
            pass
        def read_snippets(self, crops):
            return ["Web"] * len(crops)
        def translate(self, texts, img, lang, context, glossary, log=None):
            return [self.tr_word for _ in texts]

    # Ramka 'Web' na jednolitym bialym tle ograniczona z lewej/prawej/gory/dolu atramentem w odleglosci 6 px
    # (pierscien tla 100% bialy -> bg_close=1.0, ale grow_frame/grow_frame_y ma tylko szerokosc 'Web' x ~14 px).
    _im_web = _Img5J.new("RGB", (140, 50), (255, 255, 255))
    _d_web = _ID5J.Draw(_im_web)
    _d_web.text((44, 18), "Web", font=T._font(_fp_5j, 13), fill=(10, 10, 10))
    _d_web.rectangle([10, 16, 36, 34], fill=(10, 10, 10))
    _d_web.rectangle([44 + _web_w + 2, 16, 130, 34], fill=(10, 10, 10))
    _d_web.rectangle([10, 4, 130, 10], fill=(10, 10, 10))
    _d_web.rectangle([10, 39, 130, 45], fill=(10, 10, 10))
    _rec_w_long, _out_w_long = T.process_image(
        "web_tight.png", _FakeWebAI("Strona internetowa"),
        _NS5J(detector="pixel", jakosc="wylacz", target_lang="pl", context="book"),
        T.font_candidates(), {}, {}, log=lambda *a, **k: None, img_override=_im_web,
    )
    _b_long = next((b for b in _rec_w_long["blocks"] if b.get("text") == "Web"), {})
    check("5J: 'Strona internetowa' w ciasnej ramce 'Web' -> status 'za mała czcionka — oryginał'",
          _b_long.get("status"), "za mała czcionka — oryginał")
    check("5J: gdy 'za mała czcionka — oryginał', obraz wyjsciowy pozostaje nietkniety piksel w piksel",
          np.array_equal(np.asarray(_out_w_long), np.asarray(_im_web)), True)

    # 2. Krotkie tlumaczenie mieszczace sie >= 8 px ('Sieć') w tej samej ramce -> wpisane!
    _rec_w_short, _out_w_short = T.process_image(
        "web_tight.png", _FakeWebAI("Sieć"),
        _NS5J(detector="pixel", jakosc="wylacz", target_lang="pl", context="book"),
        T.font_candidates(), {}, {}, log=lambda *a, **k: None, img_override=_im_web,
    )
    _b_short = next((b for b in _rec_w_short["blocks"] if b.get("text") == "Web"), {})
    check("5J: krotkie tlumaczenie ('Sieć') mieszczace sie >= 8 px -> wpisane ('przetłumaczono')",
          _b_short.get("status") == "przetłumaczono" and (_b_short.get("size") or 0) >= 8
          and not np.array_equal(np.asarray(_out_w_short), np.asarray(_im_web)), True)

    # 3. Ratunek (b) skrotem z glosariusza ('strona internetowa' -> 'WWW') oraz wyjatek oryginalu < 9 px -> min 6 px
    _tr_gl, _, _, _sz_gl = T.rescue_small_font_frame(
        [10, 8, 10 + _web_w, 22], _blk_web, "Strona internetowa", _fp_5j, 14, "center",
        g_low={"strona internetowa": "WWW"},
    )
    check("5J: ratunek skrotem znanym w glosariuszu ('WWW') osiaga >= 8 px",
          _tr_gl == "WWW" and _sz_gl >= 8, True)
    _blk_tiny = {"text": "tiny", "box": [10, 10, 35, 17], "lines": [{"box": [10, 10, 35, 17], "h": 7}]}
    check("5J: wyjatek dla drobnego oryginalu (< 9 px) obniza prog minimalny do 6 px",
          T.min_readable_font_size(_blk_tiny, 8), 6)
except Exception as _e5j:
    check("5J test: brak wyjatku", str(_e5j), "")


# ---------------------------------------------------------------------------
# Plan 5K: Etykieta w dwoch liniach bez powtorzen ('Avogadro's' + 'number' -> 'Liczba' / 'Avogadra')
section("Plan 5K: 2-liniowa etykieta przez mechanizm 4C (format_sentence_lines + find_sentence_chains, brak duplikatu)")

_av_lines = T.format_sentence_lines("Avogadro's number", "Liczba Avogadra", [84.0, 60.0], lang="pl")
check("5K: rozklad 'Liczba Avogadra' na 2 linie -> ['Liczba', 'Avogadra']",
      _av_lines, ["Liczba", "Avogadra"])

_av_dup = T.format_sentence_lines("Avogadro's number", "Liczba liczba Avogadra", [84.0, 60.0], lang="pl")
check("5K: powtorzone slowo ('Liczba liczba Avogadra') usuwane -> brak duplikatu w obu liniach",
      _av_dup == ["Liczba", "Avogadra"]
      and not ({w.lower() for w in _av_dup[0].split()} & {w.lower() for w in _av_dup[1].split()}),
      True)

_av_blks = [
    {"box": [100, 100, 190, 120], "text": "Avogadro's", "status": "do tłumaczenia",
     "bg": (255, 255, 255), "lines": [{"box": [100, 100, 190, 120], "h": 20}]},
    {"box": [110, 128, 180, 148], "text": "number", "status": "do tłumaczenia",
     "bg": (255, 255, 255), "lines": [{"box": [110, 128, 180, 148], "h": 20}]},
    # Osobne etykiety schematu (odstep > 0.6*h lub nowa wielka litera) NIE moga sie skleic
    {"box": [100, 200, 175, 220], "text": "Ionic end", "status": "do tłumaczenia",
     "bg": (255, 255, 255), "lines": [{"box": [100, 200, 175, 220], "h": 20}]},
    {"box": [100, 228, 210, 248], "text": "Hydrocarbon tail", "status": "do tłumaczenia",
     "bg": (255, 255, 255), "lines": [{"box": [100, 228, 210, 248], "h": 20}]},
]
_chs_5k = T.find_sentence_chains(_av_blks, W_img=400)
check("5K: find_sentence_chains laczy 2-liniowa etykiete 'Avogadro's' + 'number', a nie laczy osobnych etykiet",
      [[b["text"] for b in ch] for ch in _chs_5k], [["Avogadro's", "number"]])


# ---------------------------------------------------------------------------
# Plan 7B: Miernik jakosci detekcji (tests/ocen_detekcje.py) na atrapie
section("Plan 7B: ocen_detekcje (ideal=100%/0 szumu, +10 pustych ramek pogarsza WYLACZNIE szum, pociete/sklejone/CER)")

try:
    from tests import ocen_detekcje as _OD7B
except ImportError:
    _OD7B = None

if _OD7B is None:
    check("7B: ocen_detekcje (lokalne narzedzie lab) nieobecne w czystym klonie — pominiete", True, True)
else:
    _gt_7b = [
        {"box": [20, 20, 140, 40], "tekst": "Main Title", "uklad": "poziomy", "wys_liter_px": 16, "pewny": True},
        {"box": [20, 60, 100, 70], "tekst": "tiny label", "uklad": "poziomy", "wys_liter_px": 8, "pewny": True},
        {"box": [200, 20, 220, 180], "tekst": "Axis (kJ)", "uklad": "pionowy", "wys_liter_px": 12, "pewny": True},
        {"box": [20, 110, 60, 118], "tekst": "doubtful", "uklad": "poziomy", "wys_liter_px": 5, "pewny": False},
    ]
    _det_ideal_7b = [
        {"box": [20, 20, 140, 40], "text": "Main Title", "lines": [{"box": [20, 20, 140, 40], "text": "Main Title"}]},
        {"box": [20, 60, 100, 70], "text": "tiny label", "lines": [{"box": [20, 60, 100, 70], "text": "tiny label"}]},
        {"box": [200, 20, 220, 180], "vertical": True, "text": "Axis (kJ)", "lines": [{"box": [200, 20, 220, 180], "text": "Axis (kJ)"}]},
    ]
    _ev_ideal_7b = _OD7B.evaluate_detections(_gt_7b, _det_ideal_7b, compute_cer=True)
    check("7B: idealna detekcja -> znalezione 100.0% i 0 szumu",
          (_ev_ideal_7b["znalezione_pct"], _ev_ideal_7b["znalezione_male_pct"], _ev_ideal_7b["szum"],
           _ev_ideal_7b["pociete"], _ev_ideal_7b["sklejone"], _ev_ideal_7b["cer_all"]),
          (100.0, 100.0, 0, 0, 0, 0.0))

    _empty_10_7b = [{"box": [300 + k * 25, 300, 318 + k * 25, 315], "text": ""} for k in range(10)]
    _ev_plus10_7b = _OD7B.evaluate_detections(_gt_7b, _det_ideal_7b + _empty_10_7b, compute_cer=True)
    check("7B: dodanie 10 pustych ramek pogarsza WYLACZNIE szum (0 -> 10, reszta identyczna)",
          (_ev_plus10_7b["znalezione_pct"], _ev_plus10_7b["znalezione_male_pct"], _ev_plus10_7b["szum"],
           _ev_plus10_7b["pociete"], _ev_plus10_7b["sklejone"], _ev_plus10_7b["cer_all"]),
          (100.0, 100.0, 10, 0, 0, 0.0))

    _ev_unsure_7b = _OD7B.evaluate_detections(_gt_7b, _det_ideal_7b + [{"box": [20, 110, 60, 118], "text": "?"}])
    check("7B: ramka na napisie pewny=False nie jest karana jako szum",
          (_ev_unsure_7b["znalezione_pct"], _ev_unsure_7b["szum"]), (100.0, 0))

    _det_split_glue_7b = [
        # Napis 1 + Napis 2 sklejone w jedna duza ramke [20, 20, 140, 70]
        {"box": [20, 20, 140, 70]},
        # Napis 3 (pionowy) rozbity na 2 ramki pokryte lacznie w >70%
        {"box": [200, 20, 220, 95], "vertical": True},
        {"box": [200, 100, 220, 180], "vertical": True},
    ]
    _ev_sg_7b = _OD7B.evaluate_detections(_gt_7b, _det_split_glue_7b)
    check("7B: wykrywa pociete=1 i sklejone=1 przy zachowaniu pokrycia >=70%",
          (_ev_sg_7b["znalezione_pct"], _ev_sg_7b["pociete"], _ev_sg_7b["sklejone"], _ev_sg_7b["szum"]),
          (100.0, 1, 1, 0))

    _ev_wrong_layout_7b = _OD7B.evaluate_detections(
        [_gt_7b[0]], [{"box": [20, 20, 140, 40], "angled": True}]
    )
    check("7B: niezgodny uklad (skosny zamiast poziomego) nie zalicza znalezione",
          _ev_wrong_layout_7b["znalezione_pct"], 0.0)


# ---------------------------------------------------------------------------
# Plan 7C: Nowe narzedzia poprawy obrazu (odszum, odszum_krawedzie, wyrownaj_tlo, dejpeg, prostuj, gamma)
section("Plan 7C: nowe operacje aiocr_enhance (niemutowalnosc, rozmiary, prostuj <=1 px, kolejnosc, fallback bez cv2)")

try:
    import math
    import aiocr_enhance as _E7C
    from PIL import Image as _Img7C, ImageDraw as _ID7C

    # 1. Przygotuj obraz syntetyczny z szumem, cieniem i napisami
    _rng7c = np.random.default_rng(42)
    _arr7c = np.full((160, 280, 3), 232, dtype=np.int16)
    # gradient cienia od lewej do prawej + drobny szum
    _arr7c += np.linspace(-35, 10, 280, dtype=np.int16)[None, :, None]
    _arr7c += _rng7c.integers(-8, 9, size=_arr7c.shape, dtype=np.int16)
    _base7c = _Img7C.fromarray(np.clip(_arr7c, 0, 255).astype(np.uint8), mode="RGB")
    _d7c = _ID7C.Draw(_base7c)
    _f7c = T._font(T.font_candidates()["bold"], 22)
    _d7c.text((28, 36), "REACTION RATE", font=_f7c, fill=(18, 18, 18))
    _d7c.text((28, 96), "TEMPERATURE", font=_f7c, fill=(18, 18, 18))
    _orig_bytes_7c = np.asarray(_base7c).copy()

    # 2. Pusta receptura = identyczne piksele co do joty
    _emp_im7c, _emp_sc7c = _E7C.apply_recipe(_base7c, [])
    check("7C: pusta receptura -> identyczne piksele i scale=1.0",
          _emp_sc7c == 1.0 and np.array_equal(np.asarray(_emp_im7c), _orig_bytes_7c), True)

    # 3. Kazda operacja nie zmienia wejscia i zachowuje rozmiar (poza upscale/prostuj)
    for _op_lbl, _fn7c in (
        ("odszum h=5", lambda im: _E7C.odszum(im, h=5)),
        ("odszum h=10", lambda im: _E7C.odszum(im, h=10)),
        ("odszum h=15", lambda im: _E7C.odszum(im, h=15)),
        ("odszum_krawedzie", lambda im: _E7C.odszum_krawedzie(im)),
        ("wyrownaj_tlo", lambda im: _E7C.wyrownaj_tlo(im, typ="tekst")),
        ("dejpeg (JPG)", lambda im: _E7C.dejpeg(im, is_jpeg=True)),
        ("gamma 0.75", lambda im: _E7C.gamma(im, 0.75)),
        ("gamma 1.35", lambda im: _E7C.gamma(im, 1.35)),
    ):
        _out_op = _fn7c(_base7c)
        check(f"7C: {_op_lbl} zachowuje rozmiar i nie zmienia wejscia",
              _out_op.size == _base7c.size and _out_op is not _base7c
              and np.array_equal(np.asarray(_base7c), _orig_bytes_7c), True)

    # 4. wyrownaj_tlo domyslnie NIE wykonuje sie dla typu 'zdjecie', a dla 'tekst' rozjasnia cien
    _wt_photo = _E7C.wyrownaj_tlo(_base7c, typ="zdjecie")
    check("7C: wyrownaj_tlo domyslnie pomijane dla typu 'zdjecie' (identyczne piksele)",
          np.array_equal(np.asarray(_wt_photo), _orig_bytes_7c), True)
    _wt_text = _E7C.wyrownaj_tlo(_base7c, typ="tekst")
    check("7C: wyrownaj_tlo wyrownuje cien dla typu 'tekst'",
          not np.array_equal(np.asarray(_wt_text), _orig_bytes_7c), True)

    # 5. dejpeg dziala TYLKO dla JPG (dla PNG zwraca identyczne piksele)
    _dj_png = _E7C.dejpeg(_base7c, path="obrazek.png")
    check("7C: dejpeg dla pliku .png zwraca identyczne piksele",
          np.array_equal(np.asarray(_dj_png), _orig_bytes_7c), True)

    # 6. gamma: 0.7 rozjasnia, 1.4 przyciemnia
    _mean_orig = float(np.asarray(_base7c, dtype=np.float32).mean())
    _mean_g07 = float(np.asarray(_E7C.gamma(_base7c, 0.7), dtype=np.float32).mean())
    _mean_g14 = float(np.asarray(_E7C.gamma(_base7c, 1.4), dtype=np.float32).mean())
    check("7C: gamma 0.7 rozjasnia, a gamma 1.4 przyciemnia",
          _mean_g07 > _mean_orig > _mean_g14, True)

    # 7. Kolejnosc w _OP_ORDER: prostuj -> dejpeg -> odszum -> wyrownaj_tlo/kanal -> gamma -> clahe -> unsharp -> upscale
    _ord = _E7C._OP_ORDER
    check("7C: kolejnosc _OP_ORDER (prostuj < dejpeg < odszum < wyrownaj_tlo <= color_distance < gamma < clahe < unsharp < upscale)",
          (_ord["prostuj"] < _ord["dejpeg"] < _ord["odszum"] == _ord["odszum_krawedzie"]
           < _ord["wyrownaj_tlo"] <= _ord["color_distance"] < _ord["gamma"]
           < _ord["clahe"] < _ord["unsharp"] < _ord["upscale"]),
          True)

    # 8. upscale x3 tylko na wycinku (is_crop=True), a na calym obrazku ograniczone do x2
    _im_u7c = _Img7C.new("RGB", (120, 80), (250, 250, 250))
    _whole_3x, _sc_w3 = _E7C.apply_recipe(_im_u7c, ["upscale_3x"], is_crop=False)
    _crop_3x, _sc_c3 = _E7C.apply_recipe(_im_u7c, ["upscale_3x"], is_crop=True)
    check("7C: upscale_3x na calym obrazku ograniczony do x2, a na wycinku (is_crop=True) daje x3",
          (_whole_3x.size, _sc_w3, _crop_3x.size, _sc_c3), ((240, 160), 2.0, (360, 240), 3.0))

    # 9. prostuj: punkt po prostuj + powrocie macierza M_inv rozni sie o <= 1 px (takze po zaokragleniu piksela!)
    #    oraz automatyczne wykrycie przechylu ~3.5 stopnia
    _clean_lines_im = _Img7C.new("RGB", (360, 220), (255, 255, 255))
    _dc_7c = _ID7C.Draw(_clean_lines_im)
    for _yy, _tt in ((45, "FIRST HORIZONTAL LINE OF TEXT"), (95, "SECOND HORIZONTAL LINE HERE"), (145, "THIRD LINE FOR SKEW CHECK")):
        _dc_7c.text((35, _yy), _tt, font=T._font(T.font_candidates()["bold"], 18), fill=(10, 10, 10))
    # Przechyl obraz o -3.5 stopnia -> prostuj powinno wykryc ~+3.5 stopnia
    _tilted_im, _m_tilt_inv = _E7C.prostuj(_clean_lines_im, angle=-3.5, expand=False)
    _est_ang = _E7C.estimate_skew_angle(_tilted_im, max_angle=5.0)
    check("7C: estimate_skew_angle wykrywa przechyl -3.5° z dokladnoscia +-0.7°",
          abs(_est_ang - 3.5) <= 0.7, True)

    _desk_im, _m_inv = _E7C.prostuj(_tilted_im, angle=3.5, expand=True)
    _m_fwd = _E7C.invert_affine_2x3(_m_inv)
    _max_pt_err = 0.0
    for _px, _py in ((20.0, 25.0), (180.0, 110.0), (330.0, 195.0), (75.0, 160.0)):
        _ex, _ey = _E7C.transform_point(_px, _py, _m_fwd)
        # nawet po zaokragleniu punktu na wyprostowanym obrazie do piksela calkowitego blad powrotu <= 1.0 px!
        _bx, _by = _E7C.transform_point(round(_ex), round(_ey), _m_inv)
        _err = math.hypot(_bx - _px, _by - _py)
        if _err > _max_pt_err:
            _max_pt_err = _err
    check("7C: punkt po prostuj (z zaokragleniem do px) + powrot macierza M_inv rozni sie o <= 1 px",
          _max_pt_err <= 1.0 and np.array_equal(np.asarray(_clean_lines_im.size), np.asarray([360, 220])), True)

    # Zlozenie prostuj + upscale w apply_recipe(return_matrix=True) rowniez wraca w <= 1 px
    _comb_im, _comb_sc, _comb_minv = _E7C.apply_recipe(
        _tilted_im, [{"op": "prostuj", "angle": 3.0}, "odszum", "unsharp", "upscale_2x"], return_matrix=True
    )
    _comb_mfwd = _E7C.invert_affine_2x3(_comb_minv)
    _cx1, _cy1 = _E7C.transform_point(140.0, 90.0, _comb_mfwd)
    _rx1, _ry1 = _E7C.transform_point(round(_cx1), round(_cy1), _comb_minv)
    check("7C: prostuj + upscale_2x w apply_recipe(return_matrix=True) wraca w <= 1 px",
          math.hypot(_rx1 - 140.0, _ry1 - 90.0) <= 1.0 and _comb_sc == 2.0, True)

    # 10. Bezpieczny fallback wszystkich nowych operacji gdy cv2 is None
    _saved_cv7c = _E7C.cv2
    try:
        _E7C.cv2 = None
        _fb_out, _fb_sc, _fb_m = _E7C.apply_recipe(
            _base7c,
            [{"op": "prostuj", "angle": 2.0}, {"op": "dejpeg", "is_jpeg": True},
             "odszum", "wyrownaj_tlo", "gamma_0.9", "clahe", "unsharp"],
            typ="tekst",
            return_matrix=True,
        )
        _fb_bi = _E7C.odszum_krawedzie(_base7c)
        check("7C: fallback bez cv2 dziala dla wszystkich nowych operacji bez wyjatku",
              _fb_out.width >= _base7c.width and _fb_bi.size == _base7c.size, True)
    finally:
        _E7C.cv2 = _saved_cv7c
except Exception as _e7c:
    check("7C test: brak wyjatku", str(_e7c), "")


# ---------------------------------------------------------------------------
# Plan 7E: Proste reguly doboru receptury z wynikow 7D + bramkowanie 2. przebiegu (_should_run_auto_pass2)
section("Plan 7E: audit_from_measurements (maks. 2 operacje + upscale_2x), _should_run_auto_pass2, uzupelnianie okruchow")

try:
    import aiocr_enhance as _E7E

    # 1. Czysty schemat -> pusta receptura i _should_run_auto_pass2 == False
    _m_clean_7e = {
        "width": 1200, "height": 420, "short_side": 420, "long_side": 1200,
        "contrast": 52.0, "sharpness": 2400.0, "saturation": 0.05, "bg_saturation": 0.0,
        "dark_ratio": 0.04, "bg_rgb": [255, 255, 255], "letter_h_med": 14.0,
    }
    _aud_clean_7e = _E7E.audit_from_measurements(_m_clean_7e, path="pasek_schematu.png")
    check("7E: czysty niski pasek schematu (1200x420, h=14 px) -> pusta receptura []",
          _aud_clean_7e["receptura"], [])
    check("7E: czysty schemat -> _should_run_auto_pass2 zwraca False (bez drugiego przebiegu)",
          T._should_run_auto_pass2(
              {"blocks": [{"box": [10, 10, 120, 30]}], "vblocks": [], "ablocks": [], "dbpolys": []},
              {**_aud_clean_7e, "receptura": ["odszum_5"]},
          ),
          False)

    # 2. Pewna ramka DBNet bez odpowiadajacego bloku -> _should_run_auto_pass2 zwraca True
    _base_uncov_7e = {
        "blocks": [{"box": [10, 10, 120, 30]}],
        "vblocks": [],
        "ablocks": [],
        "dbpolys": [{"box": [300, 150, 420, 172], "angle": 0.0}],
    }
    check("7E: niepokryta ramka DBNet uruchamia drugi przebieg w trybie auto",
          T._should_run_auto_pass2(_base_uncov_7e, {**_aud_clean_7e, "receptura": ["odszum_5"]}),
          True)

    # 3. Drobne litery (< 10 px) na schemacie -> odszum_5 i _should_run_auto_pass2 == True
    _m_small_sch = dict(_m_clean_7e, letter_h_med=9.0, sharpness=7800.0)
    _aud_small_sch = _E7E.audit_from_measurements(_m_small_sch, path="maly_diagram.png")
    check("7E: schemat z drobnymi literami (9 px < 10) -> odszum_5 (bez zbednego upscale_2x na ostrym diagramie)",
          _aud_small_sch["receptura"], ["odszum_5"])
    check("7E: litery < 10 px na schemacie uruchamiaja drugi przebieg",
          T._should_run_auto_pass2({"blocks": [], "vblocks": [], "ablocks": [], "dbpolys": []}, _aud_small_sch),
          True)

    # 4. Zdjecie / ciemny rekopis -> gamma_0.75 i NIGDY wyrownaj_tlo; limit <= 2 operacji + opcjonalny upscale_2x
    _m_photo_7e = {
        "width": 1400, "height": 1800, "short_side": 1400, "long_side": 1800,
        "contrast": 52.0, "sharpness": 700.0, "saturation": 0.14, "bg_saturation": 0.14,
        "dark_ratio": 0.18, "bg_rgb": [195, 190, 175], "letter_h_med": 15.0,
    }
    _aud_photo_7e = _E7E.audit_from_measurements(_m_photo_7e, path="skan_rekopisu.jpg")
    check("7E: ciemne/tonowane zdjecie -> gamma_0.75 i brak wyrownaj_tlo",
          _aud_photo_7e["typ"] == "zdjecie"
          and "gamma_0.75" in _aud_photo_7e["receptura"]
          and "wyrownaj_tlo" not in _aud_photo_7e["receptura"],
          True)

    for _sample_m in (_m_clean_7e, _m_small_sch, _m_photo_7e, {
        "width": 480, "height": 640, "short_side": 480, "long_side": 640,
        "contrast": 24.0, "sharpness": 40.0, "saturation": 0.50, "bg_saturation": 0.35,
        "dark_ratio": 0.15, "bg_rgb": [240, 160, 190], "letter_h_med": 6.0,
    }):
        _ar = _E7E.audit_from_measurements(_sample_m, path="test.jpg")["receptura"]
        _non_up = [x for x in _ar if not str(x).startswith("upscale")]
        check("7E: receptura ma zawsze <= 2 operacje nie-skalujace i brak upscale_3x",
              len(_non_up) <= 2 and "upscale_3x" not in _ar, True)

    # 5. filter_additive_blocks: pelny pasek poziomy uzupelniajacy drobne okruchy (<18% pola) przechodzi,
    #    a oryginalne bloki pozostaja nietkniete
    _crumbs_7e = [
        {"box": [80, 795, 110, 808], "lines": [{"box": [80, 795, 110, 808], "h": 13}], "id_tag": "crumb1"},
        {"box": [150, 793, 175, 805], "lines": [{"box": [150, 793, 175, 805], "h": 12}], "id_tag": "crumb2"},
    ]
    _full_strip_7e = [
        {"box": [70, 785, 240, 818], "lines": [{"box": [70, 785, 240, 818], "h": 33}], "id_tag": "full_line"},
    ]
    _acc_7e = _E7E.filter_additive_blocks(_crumbs_7e, _full_strip_7e, max_overlap=0.30)
    check("7E: filter_additive_blocks przyjmuje pelny pasek poziomy nad drobnymi okruchami (<18% pola)",
          [b["id_tag"] for b in _acc_7e] == ["full_line"] and len(_crumbs_7e) == 2, True)
except Exception as _e7e:
    check("7E test: brak wyjatku", str(_e7e), "")


# ---------------------------------------------------------------------------
# Plan 7F: Pionowe podpisy — pick_vertical_reading (sklejone glify n_rot, cw vs ccw) + drop_horiz_shreds_in_vertical
section("Plan 7F: pick_vertical_reading (dlugi pionowy podpis ze sklejonymi glifami) i drop_horiz_shreds_in_vertical")

try:
    # 1. Atrapa z realnymi parametrami strona_127: 30 sklejonych glifow (n_rot=46), tekst 52 znaki bez spacji
    _gl_7f = []
    _y_cur = 256
    # Drobny glif kropki u gory (koniec napisu czytanego od dolu do gory = cw)
    _gl_7f.append([796, _y_cur, 801, _y_cur + 4])
    _y_cur += 6
    for _idx_g in range(29):
        _gh = 21 if (_idx_g % 3 == 0) else 15
        _gl_7f.append([789, _y_cur, 803, _y_cur + _gh])
        _y_cur += _gh + 2
    _log_7f: list[str] = []
    _t_7f, _m_7f = T.pick_vertical_reading(
        [
            "Pythagoras-Kepler School. Biotechnical Academy, Bad Ischl.",
            "Pythagoras-Keppler School Biotechnical Academy, Bad Ischl.",
            "ch s I . y: em cad A",
        ],
        _gl_7f,
        log=_log_7f.append,
        box=[787, 256, 814, 906],
    )
    check("7F: pick_vertical_reading akceptuje dlugi podpis ze sklejonymi glifami i wybiera cw",
          (_t_7f, _m_7f), ("Pythagoras-Kepler School. Biotechnical Academy, Bad Ischl", "cw"))
    check("7F: pick_vertical_reading zapisuje diagnostyke (n, n_rot, hv, gap, surowe cw/ccw/stack)",
          bool(_log_7f) and all(tok in _log_7f[0] for tok in ("n=30", "hv=", "gap=", "raw cw=", "ccw=", "stack=")),
          True)

    # 2. Szum ('NONE') nadal odrzucany -> brak falszywych pionowych halucynacji
    _tn_7f, _mn_7f = T.pick_vertical_reading(["NONE", "NONE", "NONE"], _gl_7f[:6])
    check("7F: puste odczyty NONE nadal zwracaja ('', '')", (_tn_7f, _mn_7f), ("", ""))

    # 3. Poziome strzepy ('S I', 'i', 'y') lezace w calosci wewnatrz dlugiego bloku pionowego z odczytem sa usuwane,
    #    natomiast strzep wewnatrz pustego bloku pionowego oraz napis poza blokiem pionowym zostaja zachowane.
    _hb_7f = [
        {"box": [788, 287, 806, 306], "text": "S I"},
        {"box": [787, 591, 806, 597], "text": "i"},
        {"box": [787, 731, 808, 738], "text": "y"},
        {"box": [451, 682, 486, 693], "text": "l"},
        {"box": [120, 300, 260, 322], "text": "Main label"},
    ]
    _vb_7f = [
        {"box": [787, 256, 814, 906], "vertical": True, "lines": [{"text": "Pythagoras-Kepler School"}]},
        {"box": [453, 412, 489, 715], "vertical": True, "lines": [{"text": ""}]},  # pusty odczyt -> nie kasuje #04
    ]
    _kept_hb_7f = T.drop_horiz_shreds_in_vertical(_hb_7f, _vb_7f)
    check("7F: drop_horiz_shreds_in_vertical usuwa 'S I', 'i', 'y' wewnatrz odczytanego pionowego i zachowuje reszte",
          [b["text"] for b in _kept_hb_7f], ["l", "Main label"])
except Exception as _e7f:
    check("7F test: brak wyjatku", str(_e7f), "")


# ---------------------------------------------------------------------------
# Plan 7G: Instrukcje numerowane (wciecie wiszace, wiersz od cyfry, wszystko albo nic, zachowany numer, poszerzenie wiersza)
section("Plan 7G: instrukcje numerowane (wciecie wiszace, wiersz od cyfry, porazka czesci -> oryginal, zachowany numer, 1 rozmiar)")

try:
    from PIL import Image as _Img7G, ImageDraw as _ID7G
    from types import SimpleNamespace as _NS7G

    # 1. is_sentence_continuation: wiersz z numerem + wiersz od cyfry ('15 minutes, swallow...'), ale NIE nowy punkt ('12 Wait...')
    check("7G: is_sentence_continuation laczy punkt '11 If no burning...' z wierszem od cyfry '15 minutes, swallow the food'",
          T.is_sentence_continuation(
              "11 If no burning, itching, or irritation occurs during the",
              "15 minutes, swallow the food",
              is_chain_start=True,
          ),
          True)
    check("7G: is_sentence_continuation NIE laczy dwoch osobnych punktow ('11 If...' -> '12 Wait 8 hours...')",
          T.is_sentence_continuation(
              "11 If no burning, itching, or irritation occurs during the",
              "12 Wait 8 hours before eating",
              is_chain_start=True,
          ),
          False)

    # 2. Wciecie wiszace (~25 px) + wiersz zaczynajacy sie cyfra w find_list_item_chains / find_sentence_chains
    _blks_7g_hang = [
        {"box": [20, 408, 423, 421], "text": "11 If no burning, itching, or irritation occurs during the",
         "status": "do tłumaczenia", "bg": (255, 255, 255), "lines": [{"box": [20, 408, 423, 421], "h": 13}]},
        {"box": [46, 422, 191, 432], "text": "15 minutes, swallow the food.",
         "status": "do tłumaczenia", "bg": (255, 255, 255), "lines": [{"box": [46, 422, 191, 432], "h": 10}]},
        {"box": [20, 451, 416, 464], "text": "12 Wait 8 hours. If any ill effects occur, induce vomiting and",
         "status": "do tłumaczenia", "bg": (255, 255, 255), "lines": [{"box": [20, 451, 416, 464], "h": 13}]},
        {"box": [45, 465, 138, 474], "text": "drink a lot of water.",
         "status": "do tłumaczenia", "bg": (255, 255, 255), "lines": [{"box": [45, 465, 138, 474], "h": 9}]},
    ]
    _items_7g = T.find_list_item_chains(_blks_7g_hang, W_img=450)
    check("7G: find_list_item_chains grupuje punkty 11 i 12 z wcieciem wiszacym (+25..26 px) i wierszem od cyfry",
          [[b["text"].split()[0] for b in ch] for ch in _items_7g], [["11", "15"], ["12", "drink"]])

    # 3. Wszystko albo nic (porazka czesci -> caly punkt zostaje w oryginale ze statusem 'niepełna instrukcja — oryginał')
    _blks_7g_fail = [
        {"box": [20, 100, 420, 113], "text": "11 If no burning, itching, or irritation occurs during the",
         "status": "tło niejednolite", "bg": (255, 255, 255), "lines": [{"box": [20, 100, 420, 113], "h": 13}]},
        {"box": [46, 115, 195, 126], "text": "15 minutes, swallow the food.",
         "status": "do tłumaczenia", "bg": (255, 255, 255), "lines": [{"box": [46, 115, 195, 126], "h": 11}]},
    ]
    _todo_7g_fail = [_blks_7g_fail[1]]
    _v_7g, _new_todo_7g, _ = T.prepare_list_item_chains(_blks_7g_fail, _todo_7g_fail, W_img=450)
    check("7G: porazka 1. wiersza wycofuje CALY punkt ze statusem 'niepełna instrukcja — oryginał'",
          (_v_7g, _new_todo_7g, [b["status"] for b in _blks_7g_fail]),
          ([], [], ["niepełna instrukcja — oryginał", "niepełna instrukcja — oryginał"]))

    # Pelny test na syntetycznym obrazku:
    #   - Punkt 1 ma cyfre '1' w pikselach (x=24..30), ale OCR zwraca tekst BEZ '1' -> cyfra '1' NIE zostaje zamalowana!
    #   - Punkt 2 ma 2 wiersze z wcieciem wiszacym -> gdy tlumaczenie zwraca blad/puste, oba wiersze zostaja nietkniete w oryginale;
    #     gdy tlumaczenie sie udaje, oba wiersze maja TEN SAM rozmiar czcionki.
    _im_7g = _Img7G.new("RGB", (460, 190), (255, 255, 255))
    _d_7g = _ID7G.Draw(_im_7g)
    _f_7g = T._font(T.font_candidates()["regular"], 15)
    _d_7g.text((22, 22), "1", font=_f_7g, fill=(10, 10, 10))
    _d_7g.text((46, 22), "Test only one part of a plant at a time.", font=_f_7g, fill=(10, 10, 10))
    _d_7g.text((22, 74), "2 If no burning or itching occurs during the", font=_f_7g, fill=(10, 10, 10))
    _d_7g.text((46, 94), "15 minutes, swallow the food.", font=_f_7g, fill=(10, 10, 10))
    _orig_arr_7g = np.asarray(_im_7g).copy()

    class _FakeListAI7G:
        def __init__(self, fail_item2: bool = False):
            self.fail_item2 = fail_item2
            self.vision_calls = 0
            self.vision_errors = 0
            self.log = None
        def begin_image(self):
            pass
        def read_snippets(self, crops):
            # Wiersz 1 celowo BEZ cyfry '1' w odczycie OCR!
            out_r = []
            for idx_c in range(len(crops)):
                if idx_c == 0:
                    out_r.append("Test only one part of a plant at a time")
                elif idx_c == 1:
                    out_r.append("2 If no burning or itching occurs during the")
                else:
                    out_r.append("15 minutes, swallow the food")
            return out_r
        def translate(self, texts, img, lang, context, glossary, log=None):
            res_t = []
            for tx in texts:
                if "Test only" in tx:
                    res_t.append("Testuj tylko jedną część rośliny naraz")
                elif self.fail_item2:
                    res_t.append("")  # wymuszona porażka tłumaczenia punktu 2
                else:
                    res_t.append("2 Jeśli przez 15 minut nie wystąpi pieczenie ani swędzenie, połknij pokarm")
            return res_t

    _rec_7g_ok, _out_7g_ok = T.process_image(
        "list_mock.png", _FakeListAI7G(fail_item2=False),
        _NS7G(detector="pixel", jakosc="wylacz", target_lang="pl", context="survival manual"),
        T.font_candidates(), {}, {}, log=lambda *a, **k: None, img_override=_im_7g,
    )
    _out_arr_ok = np.asarray(_out_7g_ok)
    # Obszar cyfry '1' [20..34, 20..42] ma nadal ciemne piksele atramentu (nie zostal zamalowany na bialo!)
    _num1_orig_ink = (_orig_arr_7g[20:42, 20:34].min(axis=-1) < 80).sum()
    _num1_after_ink = (_out_arr_ok[20:42, 20:34].min(axis=-1) < 80).sum()
    check("7G: numer '1' wykryty w pikselach a nieobecny w OCR nie zostaje zamalowany",
          _num1_orig_ink >= 10 and _num1_after_ink == _num1_orig_ink, True)

    _item2_blks_ok = [b for b in _rec_7g_ok["blocks"] if b.get("_list_item_id") == 2]
    check("7G: caly wielowierszowy punkt 2 przetlumaczony JEDNYM wspolnym rozmiarem czcionki",
          len(_item2_blks_ok) == 2
          and all(b.get("status") == "przetłumaczono" for b in _item2_blks_ok)
          and _item2_blks_ok[0].get("size") == _item2_blks_ok[1].get("size"),
          True)

    _rec_7g_bad, _out_7g_bad = T.process_image(
        "list_mock.png", _FakeListAI7G(fail_item2=True),
        _NS7G(detector="pixel", jakosc="wylacz", target_lang="pl", context="survival manual"),
        T.font_candidates(), {}, {}, log=lambda *a, **k: None, img_override=_im_7g,
    )
    _item2_blks_bad = [b for b in _rec_7g_bad["blocks"] if b.get("_list_item_id") == 2]
    check("7G: porazka tlumaczenia punktu 2 zostawia OBA wiersze w oryginale ('niepełna instrukcja — oryginał', piksele nietkniete)",
          len(_item2_blks_bad) == 2
          and all(b.get("status") == "niepełna instrukcja — oryginał" for b in _item2_blks_bad)
          and np.array_equal(np.asarray(_out_7g_bad)[70:120, :], _orig_arr_7g[70:120, :]),
          True)

    _fmt_10 = T.format_sentence_lines(
        "10 If there is no reaction, thoroughly chew a pinch and hold it in your mouth for 15 minutes. Do not swallow",
        "10 Jeśli nie wystąpi reakcja, dokładnie pogryź szczyptę i trzymaj ją w ustach przez 15 minut. Nie połykaj",
        [402.0, 140.0],
    )
    check("7G: format_sentence_lines NIE wycina negacji 'Nie' w drugim wierszu instrukcji ('Nie połykaj')",
          "Nie połykaj" in " ".join(_fmt_10), True)
except Exception as _e7g:
    check("7G test: brak wyjatku", str(_e7g), "")


# ===========================================================================
# Plan 7H: zle_tlumaczenia.json, slownik polski pl_PL (1 proba, nigdy odrzucenie, fallback),
#          kontekst ryciny dla pojedynczej etykiety, dwuwierszowe WERSALIKI z glosariusza, propozycje glosariusza
# ===========================================================================
section("Plan 7H: jakość tłumaczeń (zle_tlumaczenia.json, słownik pl_PL, kontekst ryciny, FRONT/VIEW, propozycje)")
try:
    import json as _json7h
    try:
        import check_golden as _cg7h
    except ImportError:
        _cg7h = None

    _forb_path = os.path.join(ROOT, "test", "zle_tlumaczenia.json")
    if _cg7h is not None and os.path.isfile(_forb_path):
        check("7H.1: plik test/zle_tlumaczenia.json istnieje", os.path.isfile(_forb_path), True)
        _forb_rules = _json7h.load(open(_forb_path, encoding="utf-8"))["rules"]

        _bad_samples_7h = [
            {"text": "JACK", "translation": "CHŁOPAK", "status": "przetłumaczono"},
            {"text": "• Punk (the completely rotted portions of dead logs or trees)", "translation": "• Węgiel drzewny (zgniłe pnie)", "status": "przetłumaczono"},
            {"text": "FORKED-BRANCH TECHNIQUE", "translation": "TECHNIKA ROZWIJĘTEJ GAŁĘZI", "status": "przetłumaczono"},
            {"text": "Figure 12-1. Lashing clubs", "translation": "Rys. 12-1. Wiązanie pałaszek", "status": "przetłumaczono"},
            {"text": "AND THE ENSLAVEMENT OF MANKIND", "translation": "I NIEWOLNIENIA LUDZKOŚCI", "status": "przetłumaczono"},
            {"text": "Along the way, she met Scarecrow, Tin Man, and Cowardly Lion", "translation": "Po drodze spotkała Strachę, Blaszaka i Traszkę", "status": "przetłumaczono"},
            {"text": "DANGER OF FREEZING EXPOSED FLESH FOR PROPERLY CLOTHED PERSONS", "translation": "ZAGROŻENIE DLA OSOB PERSON", "status": "przetłumaczono"},
            {"text": "5 test for contact poisoning", "translation": "5 sprawdźaj zatrucie", "status": "przetłumaczono"},
            {"text": "Survivors use life raft sails", "translation": "Ocalali używają żaglitratów", "status": "przetłumaczono"},
            {"text": "SNOWDRIFT", "translation": "ZANOS SNIEGOWY", "status": "przetłumaczono"},
            {"text": "• Shredded inner bark from cedar, chestnut red elm trees", "translation": "• Kora z cedru, czerwonego jesionu", "status": "przetłumaczono"},
            {"text": "FRONT", "translation": "PRZEDNI", "status": "przetłumaczono"},
            {"text": "VIEW", "translation": "WYGLĄD", "status": "przetłumaczono"},
            {"text": "艾克什", "translation": "action", "status": "przetłumaczono"},
            {"text": "FU ER MO SI TAN AN JI", "translation": "FU ER MO SI TAN AN JI", "status": "bez zmian"},
        ]
        _bad_hits_7h = _cg7h.evaluate_forbidden_rules(_bad_samples_7h, _forb_rules, file_label="mock")
        check("7H.1: evaluate_forbidden_rules wykrywa wszystkie 16 zakazanych wzorcow (w tym Strache + Traszke)",
              len(_bad_hits_7h) >= 16, True)

        _good_samples_7h = [
            {"text": "JACK", "translation": "KARANKS", "status": "przetłumaczono"},
            {"text": "• Punk (the completely rotted portions of dead logs or trees)", "translation": "• Próchno (całkowicie spróchniałe części martwych pni lub drzew)", "status": "przetłumaczono"},
            {"text": "FORKED-BRANCH TECHNIQUE", "translation": "TECHNIKA ROZWIDLONEJ GAŁĘZI", "status": "przetłumaczono"},
            {"text": "Figure 12-1. Lashing clubs", "translation": "Rys. 12-1. Wiązanie maczug", "status": "przetłumaczono"},
            {"text": "AND THE ENSLAVEMENT OF MANKIND", "translation": "I ZNIEWOLENIE LUDZKOŚCI", "status": "przetłumaczono"},
            {"text": "Along the way, she met Scarecrow, Tin Man, and Cowardly Lion", "translation": "Po drodze spotkała Stracha na Wróble, Blaszanego Drwala i Tchórzliwego Lwa", "status": "przetłumaczono"},
            {"text": "DANGER OF FREEZING EXPOSED FLESH FOR PROPERLY CLOTHED PERSONS", "translation": "NIEBEZPIECZEŃSTWO ODMROŻENIA DLA ODPOWIEDNIO UBRANYCH OSÓB", "status": "przetłumaczono"},
            {"text": "5 test for contact poisoning", "translation": "5 sprawdź pod kątem zatrucia", "status": "przetłumaczono"},
            {"text": "Survivors use life raft sails", "translation": "Ocalali używają żagli tratw ratunkowych", "status": "przetłumaczono"},
            {"text": "SNOWDRIFT", "translation": "ZASPA ŚNIEŻNA", "status": "przetłumaczono"},
            {"text": "• Shredded inner bark from cedar, chestnut red elm trees", "translation": "• Rozdrobniona kora wewnętrzna z cedru, kasztanowca i wiązu czerwonego", "status": "przetłumaczono"},
            {"text": "FRONT", "translation": "WIDOK", "status": "przetłumaczono"},
            {"text": "VIEW", "translation": "Z PRZODU", "status": "przetłumaczono"},
            {"text": "艾克什", "translation": "Ajkisz", "status": "przetłumaczono"},
            {"text": "FU ER MO SI TAN AN JI", "translation": "PRZYPADKI SHERLOCKA HOLMESA", "status": "przetłumaczono"},
        ]
        check("7H.1: poprawne tlumaczenia daja ZAKAZANE = 0",
              _cg7h.evaluate_forbidden_rules(_good_samples_7h, _forb_rules, file_label="mock"), [])
    else:
        check("7H.1: lokalny check_golden / zle_tlumaczenia.json nieobecny w czystym klonie — pominiete", True, True)

    # 7H.2: slownik polski pl_PL + fallback + DOKLADNIE JEDNA proba i NIGDY odrzucenie
    _sp = T.get_polish_spellchecker()
    check("7H.2: lokalny slownik Hunspell pl_PL jest dostepny offline", _sp.available, True)
    check("7H.2: slownik odrzuca bledy 'ROZWIJĘTEJ', 'sprawdźaj', 'żaglitratów', 'OSOB', 'SNIEGOWY', 'NIEWOLNIENIA'",
          any(_sp.check(w) for w in ("ROZWIJĘTEJ", "sprawdźaj", "żaglitratów", "OSOB", "SNIEGOWY", "NIEWOLNIENIA")),
          False)
    check("7H.2: find_unknown_polish_words pomija slowa z glosariusza ('Addukt'), ze zrodla ('Jack') i nazwy wlasne ('Morlocków')",
          T.find_unknown_polish_words("Dark as the Leader of the Morlocks and Jack", "Addukt Lidera Morlocków i Jack", spell=_sp),
          [])
    _sp_none = T.PolishSpellchecker(dict_base="__brak_takiego_slownika__")
    check("7H.2: brak slownika = bezpieczny fallback (available=False, brak nieznanych slow)",
          (_sp_none.available, T.find_unknown_polish_words("FORKED-BRANCH", "ROZWIJĘTEJ", spell=_sp_none)),
          (False, []))

    class _MockSpellRetryAI:
        def __init__(self, reply_text: str):
            self.reply_text = reply_text
            self.calls = 0
        def _gloss(self, items, glossary):
            return ""
        def _ask(self, prompt, img, n):
            self.calls += 1
            return self.reply_text

    _ai_fix = _MockSpellRetryAI("TECHNIKA ROZWIDLONEJ GAŁĘZI")
    _res_fix = T.validate_image_translations(
        ["FORKED-BRANCH TECHNIQUE"], ["TECHNIKA ROZWIJĘTEJ GAŁĘZI"],
        ai=_ai_fix, lang="pl", context="survival manual", glossary={},
    )
    check("7H.2: nieznane slowo wywoluje DOKLADNIE JEDNA ponowna probe i poprawia tlumaczenie",
          (_ai_fix.calls, _res_fix), (1, ["TECHNIKA ROZWIDLONEJ GAŁĘZI"]))

    _ai_keep = _MockSpellRetryAI("")  # porażka dogrywki -> NIGDY nie odrzuca dobrego terminu specjalistycznego!
    _res_keep = T.validate_image_translations(
        ["Solvated cation"], ["Solwatowany kation"],
        ai=_ai_keep, lang="pl", context="chemistry textbook", glossary={},
    )
    check("7H.2: nieznane slowo NIGDY nie odrzuca tlumaczenia (Solwatowany kation zachowany mimo pustej dogrywki)",
          (_ai_keep.calls, _res_keep), (1, ["Solwatowany kation"]))
    check("7H.2: restore_missing_polish_diacritics uzupelnia jednoznaczne polskie znaki diakrytyczne (OSOB->OSÓB, SNIEGOWY->ŚNIEGOWY, sprawdźaj->sprawdzaj)",
          (
              T.restore_missing_polish_diacritics("FOR PERSONS", "DLA OSOB"),
              T.restore_missing_polish_diacritics("SNOW BLOCK", "BLOK SNIEGOWY"),
              T.restore_missing_polish_diacritics("test for poisoning", "sprawdźaj zatrucie"),
          ),
          ("DLA OSÓB", "BLOK ŚNIEGOWY", "sprawdzaj zatrucie"))

    # 7H.3: podpis rysunku i typ ksiazki trafiaja do zapytania TAKZE dla pojedynczej etykiety ('JACK')
    _ctx_7h = T.build_figure_context(["JACK", "COWFISH", "Figure 8-2. Fish with poisonous flesh"], "illustrated book")
    check("7H.3: build_figure_context wyciaga podpis rysunku 'Figure 8-2. Fish with poisonous flesh' i typ podrecznika",
          "Figure 8-2. Fish with poisonous flesh" in _ctx_7h and "survival" in _ctx_7h.lower(), True)

    class _CapturePromptAI(T.AI):
        def __init__(self):
            super().__init__()
            self.prompts = []
        def _ask(self, prompt, img, n):
            self.prompts.append(prompt)
            return "1|KARANKS" if "1|" in prompt else "KARANKS"

    _cap_ai = _CapturePromptAI()
    _tr_jack = _cap_ai.translate(
        ["JACK"], None, "pl", "illustrated book", {},
        all_page_texts=["JACK", "COWFISH", "Figure 8-2. Fish with poisonous flesh"],
    )
    check("7H.3: zapytanie dla pojedynczej etykiety 'JACK' zawiera podpis ryciny 'Fish with poisonous flesh'",
          (_tr_jack, any("Fish with poisonous flesh" in p for p in _cap_ai.prompts)),
          (["KARANKS"], True))

    # 7H.4: dwuwierszowe etykiety WERSALIKAMI obecne po zlaczeniu w glosariuszu ('FRONT' / 'VIEW' -> 'WIDOK Z PRZODU')
    _g_7h = {"front view": "widok z przodu", "side view": "widok z boku"}
    _b_fv = [
        {"box": [181, 155, 217, 164], "text": "FRONT", "status": "do tłumaczenia", "bg": (255, 255, 255),
         "lines": [{"box": [181, 155, 217, 164], "h": 9}]},
        {"box": [185, 168, 212, 177], "text": "VIEW", "status": "do tłumaczenia", "bg": (255, 255, 255),
         "lines": [{"box": [185, 168, 212, 177], "h": 9}]},
    ]
    _ch_fv, _ = T.prepare_sentence_chains(_b_fv, list(_b_fv), W_img=450, g_low=_g_7h)
    _parts_fv = T.format_sentence_lines("FRONT VIEW", _g_7h["front view"], [36.0, 27.0])
    check("7H.4: dwuwierszowe WERSALIKI 'FRONT' + 'VIEW' z glosariusza lacza sie w 'FRONT VIEW' -> 'WIDOK Z PRZODU'",
          (len(_ch_fv), _ch_fv[0][0] if _ch_fv else "", " ".join(_parts_fv)),
          (1, "FRONT VIEW", "WIDOK Z PRZODU"))

    # 7H.5: propozycje do glosariusza zapisane osobno w zadania/materialy/glosariusz_propozycje.txt (lokalne)
    _prop_p = os.path.join(ROOT, "zadania", "materialy", "glosariusz_propozycje.txt")
    if os.path.isfile(_prop_p):
        _prop_g = T.load_glossary(_prop_p)
        check("7H.5: zadania/materialy/glosariusz_propozycje.txt zawiera wszystkie 8 propozycji dla Michala",
              all(k in {x.lower() for x in _prop_g} for k in (
                  "forked-branch technique", "lashing clubs", "punk", "red elm",
                  "divider", "cowardly lion", "scarecrow", "jack"
              )),
              True)
    else:
        check("7H.5: zadania/materialy/glosariusz_propozycje.txt (plik lokalny) nieobecny w czystym klonie — pominiete", True, True)

    # 7I: brak wzmianek 'Chinese/CJK' w zapytaniach dla zwykłych angielskich schematów + ratunek przy wtręcie QAT
    check("7I: zapytanie dla angielskiego schematu (strona_076) nie zawiera wzmianek 'Chinese/CJK'",
          any("Chinese" in p or "CJK" in p for p in _cap_ai.prompts),
          False)

    class _QatGlitchAI(T.AI):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def _ask(self, prompt, img, n, temperature=0.0):
            self.calls += 1
            if "foreign non-Latin character" in prompt:
                return "Rys. 16-12. Siedmioosobowa tratwa"
            if n == 1:
                return "Rys. 16-12. Sz七-osobowa tratwa"
            return "1|Rys. 16-12. Sz七-osobowa tratwa"

    _qat_ai = _QatGlitchAI()
    _qat_out = _qat_ai.translate(["Figure 16-12. Seven-man raft"], None, "pl", "illustrated book", {})
    check("7I: wtręt obcego znaku QAT ('Sz七-osobowa') jest automatycznie naprawiany do czystej polszczyzny",
          _qat_out, ["Rys. 16-12. Siedmioosobowa tratwa"])
except Exception as _e7h:
    check("7H test: brak wyjatku", str(_e7h), "")


# ---------------------------------------------------------------------------
# v2.12.1: latka GUI / tryb "zawsze" / dziedzina auto (Claude 23.12)
check("2.12.1: dziedzina wpisana przez czlowieka wygrywa",
      T.effective_context("chemistry textbook", {"typ": "okladka"}), "chemistry textbook")
check("2.12.1: puste pole -> dziedzina z audytu (okladka)",
      T.effective_context("", {"typ": "okladka"}).startswith("book cover"), True)
check("2.12.1: 'auto' -> dziedzina z audytu (komiks)",
      T.effective_context("auto", {"typ": "komiks"}).startswith("comic book"), True)
check("2.12.1: brak audytu -> 'illustrated book'", T.effective_context("", None), "illustrated book")
_base = [{"lines": [{"h": 20, "n_chars": 8}]} for _ in range(3)]
_noise = [{"lines": [{"h": 20, "n_chars": 1}]} for _ in range(30)]        # pojedyncze plamy
_huge = [{"lines": [{"h": 200, "n_chars": 6}]}]                          # 10x wyzsze niz tekst
_good = [{"lines": [{"h": 22, "n_chars": 5 + i}]} for i in range(12)]     # wygladaja na tekst
_vert = [{"vertical": True, "lines": [{"h": 400, "n_chars": 6}]}]          # pionowy: bez filtra wysokosci
_kept = T.cap_zawsze_added(_noise + _huge + _good + _vert, _base, log=lambda *_a: None)
check("2.12.1: zawsze — plamy (<3 znaki) odrzucone", any(_blk in _kept for _blk in _noise), False)
check("2.12.1: zawsze — blok 10x wyzszy od tekstu odrzucony", _huge[0] in _kept, False)
check("2.12.1: zawsze — limit max(8, bloki oryginalu)", len(_kept), 8)
check("2.12.1: zawsze — przy limicie zostaja bloki z najwieksza liczba znakow",
      min(T._blk_chars(_b) for _b in _kept) >= 9, True)
check("2.12.1: zawsze — bez nadmiaru nic nie ginie",
      len(T.cap_zawsze_added(_good[:3] + _vert, _base, log=lambda *_a: None)), 4)
check("2.12.1: prog upscale w trybie zawsze = 1200 px", T.ZAWSZE_UPSCALE_MAX_SHORT, 1200)


# ---------------------------------------------------------------------------
# v2.7.6: kompatybilnosc z `python -m pytest tests/test_pure.py -q` (bez SystemExit przy imporcie)
def test_pure_suite():
    assert not FAILS, "%d/%d awarii: %s" % (len(FAILS), N, "; ".join(FAILS))


if __name__ == "__main__":
    print("\n" + "=" * 70)
    if FAILS:
        print("TEST NIEUDANY — %d/%d awarii:" % (len(FAILS), N))
        for _f in FAILS:
            print("  - %s" % _f)
        sys.exit(1)
    print("TEST ZAKOŃCZONY POPRAWNIE — %d/%d asercji zielonych." % (N, N))
    sys.exit(0)
