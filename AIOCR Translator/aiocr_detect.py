"""AQUARIUS CODEX PRO — AIOCR · DETEKCJA PIKSELOWA I HYBRYDOWA ONNX (v2.7.0).

Maski atramentu, składowe, linie, bloki, DBNet i przebiegi hybrydowe.
Wyodrebnione 1:1 z monolitu aiocr_translate.py v2.6.0.
"""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont
import difflib
import math
import numpy as np
import re
try:
    import cv2
except Exception:  # pragma: no cover - srodowisko bez OpenCV
    cv2 = None

from aiocr_filters import (
    _ARTICLE_ONLY,
    _RE_RTL,
    _join_lines,
    _new_label,
    _plain,
    no_translate_reason,
    normalize_ocr,
    plausible_text,
)

from aiocr_render import (
    background_of,
    frame_of,
    is_gradient_bg,
)

# ===========================================================================
# KROK 1a — wykrywanie linii tekstu z pikseli (bez AI)
# ===========================================================================
def _slide(a: np.ndarray, k: int, axis: int, fn) -> np.ndarray:
    out = a.copy()
    for d in range(1, k // 2 + 1):
        if axis == 0:
            out[d:] = fn(out[d:], a[:-d]); out[:-d] = fn(out[:-d], a[d:])
        else:
            out[:, d:] = fn(out[:, d:], a[:, :-d]); out[:, :-d] = fn(out[:, :-d], a[:, d:])
    return out



def ink_mask(img: Image.Image, k: int = 15, thr: int = 45) -> np.ndarray:
    """Ciemne, cienkie kreski na jaśniejszym tle (black-hat): litery tak, duże plamy koloru nie.
    v2.5.0: gdy jest cv2 — morfologia C++ (dokładnie to samo okno 2*(k//2)+1, BORDER_REPLICATE);
            bez cv2 — dotychczasowy fallback _slide (czterokrotne przesuwanie w numpy)."""
    gray_im = img.convert("L")
    g = np.asarray(gray_im, dtype=np.int16)
    if cv2 is not None:
        if k > 25 and min(g.shape) >= 200:
            # v2.4.3: szybkie domknięcie w zmniejszonej skali dla bardzo grubych tytułów okładek (k do 65 px)
            s = 2 if k <= 45 else 4
            ks = max(9, (k // s) | 1)
            small_im = gray_im.resize((max(1, gray_im.width // s), max(1, gray_im.height // s)),
                                      Image.Resampling.BILINEAR)
            small_u8 = np.asarray(small_im, dtype=np.uint8)
            kern = np.ones((ks, ks), np.uint8)
            # _slide(max) x2 + _slide(min) x2 == domkniecie (dilate, potem erode) — dokladnie ta sama okna ks
            cl_s = cv2.morphologyEx(cv2.morphologyEx(small_u8, cv2.MORPH_DILATE, kern,
                                                     borderType=cv2.BORDER_REPLICATE),
                                    cv2.MORPH_ERODE, kern, borderType=cv2.BORDER_REPLICATE)
            closed = np.asarray(Image.fromarray(cl_s).resize(gray_im.size, Image.Resampling.BILINEAR),
                                dtype=np.int16)
        else:
            kw = 2 * (k // 2) + 1
            g_u8 = np.clip(g, 0, 255).astype(np.uint8)
            bh = cv2.morphologyEx(g_u8, cv2.MORPH_BLACKHAT, np.ones((kw, kw), np.uint8),
                                  borderType=cv2.BORDER_REPLICATE)
            return bh > thr
        return (closed - g) > thr
    if k > 25 and min(g.shape) >= 200:
        # v2.4.3: szybkie domknięcie w zmniejszonej skali dla bardzo grubych tytułów okładek (k do 65 px)
        s = 2 if k <= 45 else 4
        ks = max(9, (k // s) | 1)
        small = np.asarray(gray_im.resize((max(1, gray_im.width // s), max(1, gray_im.height // s)),
                                          Image.Resampling.BILINEAR), dtype=np.int16)
        cl_s = _slide(_slide(_slide(_slide(small, ks, 0, np.maximum), ks, 1, np.maximum), ks, 0, np.minimum), ks, 1, np.minimum)
        closed = np.asarray(Image.fromarray(np.clip(cl_s, 0, 255).astype(np.uint8)).resize(
            gray_im.size, Image.Resampling.BILINEAR), dtype=np.int16)
    else:
        closed = _slide(_slide(_slide(_slide(g, k, 0, np.maximum), k, 1, np.maximum), k, 0, np.minimum), k, 1, np.minimum)
    return (closed - g) > thr


def photo_text_mask(arr: np.ndarray, ink: np.ndarray, frame: list[int],
                    pad: int = 10, dilate_px: int = 3) -> tuple[np.ndarray, tuple[int, int, int, int]] | None:
    """v2.9.5 (4E.1): odczyt maski atramentu liter (jasnych lub ciemnych) na tle zdjeciowym/teksturowym,
    poszerzonej o 2-3 px pod cv2.inpaint (INPAINT_TELEA). Kalibracja progu do lokalnego szumu pierscienia
    chroni teksture tla poza literami przed rozmyciem w prostokat. Brak cv2 -> None."""
    if cv2 is None:
        return None
    H, W = arr.shape[:2]
    fx0, fy0 = int(max(0, min(frame[0], W))), int(max(0, min(frame[1], H)))
    fx1, fy1 = int(max(0, min(frame[2], W))), int(max(0, min(frame[3], H)))
    if fx1 <= fx0 or fy1 <= fy0:
        return None
    X0, Y0 = max(0, fx0 - pad), max(0, fy0 - pad)
    X1, Y1 = min(W, fx1 + pad), min(H, fy1 + pad)
    patch = arr[Y0:Y1, X0:X1]
    g = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY).astype(np.float32)
    iy0, iy1 = fy0 - Y0, fy1 - Y0
    ix0, ix1 = fx0 - X0, fx1 - X0
    inner_g = g[iy0:iy1, ix0:ix1]
    if inner_g.size == 0:
        return None
    kw = min(45, max(15, (min(fy1 - fy0, fx1 - fx0) // 2) | 1))
    blur = cv2.GaussianBlur(g, (kw, kw), 0)
    diff = g - blur
    ring_sel = np.ones(g.shape, dtype=bool)
    ring_sel[iy0:iy1, ix0:ix1] = False
    ring_diff = diff[ring_sel] if ring_sel.any() else diff.reshape(-1)
    inner_diff = diff[iy0:iy1, ix0:ix1]
    pos_peak = float(np.percentile(inner_diff, 95))
    neg_peak = float(np.percentile(-inner_diff, 95))
    use_bright = pos_peak >= neg_peak
    if use_bright:
        noise_p = float(np.percentile(ring_diff, 95)) if ring_diff.size else 20.0
        thr = max(28.0, min(pos_peak * 0.65, noise_p + 12.0)) if pos_peak > noise_p + 12.0 else max(28.0, noise_p + 8.0)
        raw_m = (inner_diff >= thr).astype(np.uint8)
    else:
        noise_n = float(np.percentile(-ring_diff, 95)) if ring_diff.size else 20.0
        thr = max(28.0, min(neg_peak * 0.65, noise_n + 12.0)) if neg_peak > noise_n + 12.0 else max(28.0, noise_n + 8.0)
        raw_m = ((-inner_diff) >= thr).astype(np.uint8)
    # odrzuc pojedyncze 1-3-pikselowe ziarenka szumu tla, zostaw litery i znaki interpunkcyjne
    n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(raw_m, connectivity=8)
    stroke = np.zeros_like(raw_m, dtype=np.uint8)
    for ci in range(1, n_cc):
        if int(stats[ci, cv2.CC_STAT_AREA]) >= 4:
            stroke[labels == ci] = 255
    mask_u8 = np.zeros(g.shape, dtype=np.uint8)
    mask_u8[iy0:iy1, ix0:ix1] = stroke
    if dilate_px > 0 and mask_u8.any():
        dk = 2 * int(dilate_px) + 1
        mask_u8 = cv2.dilate(mask_u8, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dk, dk)), iterations=1)
        clip = np.zeros_like(mask_u8)
        cy0 = max(0, iy0 - dilate_px)
        cy1 = min(Y1 - Y0, iy1 + dilate_px)
        cx0 = max(0, ix0 - dilate_px)
        cx1 = min(X1 - X0, ix1 + dilate_px)
        clip[cy0:cy1, cx0:cx1] = mask_u8[cy0:cy1, cx0:cx1]
        mask_u8 = clip
    return mask_u8, (X0, Y0, X1, Y1)



def label_components(mask: np.ndarray):
    """Spójne składowe (8-sąsiedztwo). Zwraca (runs, comps).
    v2.5.0: gdy jest cv2 — connectedComponentsWithStats (C++); bez cv2 — odcinki wierszy + union-find.
    Pierwszy element krotki (runs) nie jest nigdzie używany (patrz detect_lines: `runs, comps = ...`)."""
    if cv2 is not None:
        num, _, stats, _ = cv2.connectedComponentsWithStats(np.ascontiguousarray(mask).astype(np.uint8),
                                                            connectivity=8)
        comps = [{"x0": int(stats[i, cv2.CC_STAT_LEFT]), "y0": int(stats[i, cv2.CC_STAT_TOP]),
                  "x1": int(stats[i, cv2.CC_STAT_LEFT]) + int(stats[i, cv2.CC_STAT_WIDTH]),
                  "y1": int(stats[i, cv2.CC_STAT_TOP]) + int(stats[i, cv2.CC_STAT_HEIGHT]),
                  "n": int(stats[i, cv2.CC_STAT_AREA])} for i in range(1, num)]
        return None, comps
    H, W = mask.shape
    p = np.zeros((H, W + 2), np.int8)
    p[:, 1:-1] = mask
    d = np.diff(p, axis=1)
    st, en = np.argwhere(d == 1), np.argwhere(d == -1)
    rows, s, e = st[:, 0], st[:, 1], en[:, 1]  # e wyłącznie
    n = len(rows)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    row_start = np.searchsorted(rows, np.arange(H + 1))
    for y in range(1, H):
        a0, a1 = row_start[y - 1], row_start[y]
        b0, b1 = row_start[y], row_start[y + 1]
        i, j = a0, b0
        while i < a1 and j < b1:
            if s[i] <= e[j] and s[j] <= e[i]:  # nakładanie z przekątną
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
            if e[i] < e[j]:
                i += 1
            else:
                j += 1
    lab = np.array([find(i) for i in range(n)], dtype=np.int64)
    comps: dict[int, dict] = {}
    for idx in range(n):
        r = lab[idx]
        c = comps.get(r)
        y, x0, x1 = int(rows[idx]), int(s[idx]), int(e[idx])
        if c is None:
            comps[r] = {"x0": x0, "y0": y, "x1": x1, "y1": y + 1, "n": x1 - x0, "runs": [idx]}
        else:
            c["x0"] = min(c["x0"], x0); c["x1"] = max(c["x1"], x1); c["y1"] = y + 1
            c["n"] += x1 - x0; c["runs"].append(idx)
    return (rows, s, e), list(comps.values())



def _title_chains(seeds: list[dict]) -> list[list[int]]:
    """v2.4.9: duze poziome lancuchy tytulowe — >= 4 komponenty o h >= 58 na wspolnej linii bazowej
    (odchyłka y0/y1 <= 0.18*h). CASTLE: litery C A S T L E nie moga zlać się z wieża po lewej.
    v2.4.9b: prog 70 -> 58 — mniejsze wielkie litery rowniez tworza lancuch tytulowy."""
    big = sorted((i for i, c in enumerate(seeds) if c["h"] >= 58), key=lambda i: seeds[i]["x0"])
    if len(big) < 4:
        return []
    chains, cur = [], [big[0]]
    for i in big[1:]:
        hb = float(np.mean([seeds[k]["h"] for k in cur]))
        y0c = float(np.median([seeds[k]["y0"] for k in cur]))
        y1c = float(np.median([seeds[k]["y1"] for k in cur]))
        c = seeds[i]
        if 0.7 * hb <= c["h"] <= 1.4 * hb and abs(c["y0"] - y0c) <= 0.18 * hb and abs(c["y1"] - y1c) <= 0.18 * hb:
            cur.append(i)
        else:
            chains.append(cur)
            cur = [i]
    chains.append(cur)
    return [ch for ch in chains if len(ch) >= 4]



def _chain_blocks(chain_of: dict, chains: list, seeds: list, i: int, j: int) -> bool:
    """v2.4.9: True gdy `i` jest w duzym lancuchu tytulowym, a `j` (poza lancuchem) ma mocno
    przesuniety poziom pionu (|y0-y0c| > 0.3*h lub |y1-y1c| > 0.3*h) — nie wluczaj go do tytułu."""
    ci = chain_of.get(i)
    if ci is None or chain_of.get(j) is not None:
        return False
    ch = chains[ci]
    hb = float(np.mean([seeds[k]["h"] for k in ch]))
    y0c = float(np.median([seeds[k]["y0"] for k in ch]))
    y1c = float(np.median([seeds[k]["y1"] for k in ch]))
    return abs(seeds[j]["y0"] - y0c) > 0.3 * hb or abs(seeds[j]["y1"] - y1c) > 0.3 * hb



def _split_title_chain(lines: list[dict]) -> list[dict]:
    """v2.4.9 (strażnik siatki): z klasteru OZNACZONEGO jako obrócony wyciagnij duzy poziomy podlacuch
    tytulowy (>= 4 komponenty h >= 70 na wspolnej bazie) zanim dostanie on `rotated=True`."""
    out = []
    for ln in lines:
        g = ln["comps"]
        big = [c for c in g if c["h"] >= 58]  # v2.4.9b: prog 70 -> 58
        # v2.4.9b: wydzielaj czysty poziomy lancuch liter takze z BARDZO SZEROKICH blokow "poziomych"
        #          o duzej rozpietosci pionowej (sklejony klaster [0, 196, 889, 433] na cover_comics_mix.jpg)
        wide_glued = (not ln["rotated"]) and (ln["box"][3] - ln["box"][1]) > 1.6 * ln["h"]
        if len(big) < 4 or not (ln["rotated"] or wide_glued):
            out.append(ln)
            continue
        big.sort(key=lambda c: c["x0"])
        best, cur = [], [big[0]]
        for c in big[1:]:
            hb = float(np.mean([q["h"] for q in cur]))
            y0c = float(np.median([q["y0"] for q in cur]))
            y1c = float(np.median([q["y1"] for q in cur]))
            if 0.7 * hb <= c["h"] <= 1.4 * hb and abs(c["y0"] - y0c) <= 0.18 * hb and abs(c["y1"] - y1c) <= 0.18 * hb:
                cur.append(c)
            else:
                cur = [c]
            if len(cur) > len(best):
                best = list(cur)
        if len(best) < 4:
            out.append(ln)
            continue
        bid = {id(c) for c in best}
        rest = [c for c in g if id(c) not in bid]

        def _mk(comps, rot):
            x0 = min(c["x0"] for c in comps); y0 = min(c["y0"] for c in comps)
            x1 = max(c["x1"] for c in comps); y1 = max(c["y1"] for c in comps)
            hs = sorted(c["h"] for c in comps)
            return {"box": [x0, y0, x1, y1], "comps": comps, "h": hs[len(hs) // 2],
                    "rotated": rot, "n_seeds": len(comps)}

        if rest:
            out.append(_mk(rest, ln["rotated"]))
        out.append(_mk(best, False))  # wydlonely lancuch = poziomy tytul
    return out



def detect_lines(img: Image.Image, k: int = 15) -> tuple[list[dict], np.ndarray]:
    """Litery → linie (poziome). Zwraca listę linii {box, comps, h} i maskę atramentu."""
    W, H = img.size
    mask = ink_mask(img, k=k)
    runs, comps = label_components(mask)
    maxh = int(max(150, 0.28 * H))  # v2.4.3: wielkie tytuły okładek (THE ART OF WAR, CASTLE, LIVING WATER)
    seeds, small = [], []
    for c in comps:
        h, w = c["y1"] - c["y0"], c["x1"] - c["x0"]
        dens = c["n"] / max(1, w * h)
        c["h"], c["w"] = h, w
        if h > maxh or (w > 8 * max(h, 4) and dens < 0.2):
            continue  # ramki, osie, długie linie, fale
        # v2.1: w skanach litery sklejają się w szerokie plamy („ITIONAL”) — gęste szerokie plamy to nadal tekst
        if 5 <= h and (w <= 6 * h or (dens >= 0.2 and h >= 7)) and not (w > 0.5 * h and dens > 0.82 and h >= 6) \
                and not (dens < 0.1 and h > 15):
            seeds.append(c)
        elif h < 12 and w < 24:
            small.append(c)  # kropki, przecinki, kreski, indeksy
    # łączenie liter w linie (union-find)
    seeds.sort(key=lambda c: c["x0"])
    par = list(range(len(seeds)))
    # v2.4.9: duzy poziomy lancuch tytulowy (CASTLE) — strażnik nie pozwoli przylaczyc bocznych
    #         komponentow rysunku (wieza) o mocno przesunietyim poziomie pionu.
    chains = _title_chains(seeds)
    chain_of: dict[int, int] = {}
    for _ci, _ch in enumerate(chains):
        for _i in _ch:
            chain_of[_i] = _ci

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i

    for i, a in enumerate(seeds):
        for j in range(i + 1, len(seeds)):
            b = seeds[j]
            hmax, hmin = max(a["h"], b["h"]), min(a["h"], b["h"])
            if b["x0"] - a["x1"] > 1.0 * hmax and b["x0"] > a["x1"] + 60:
                if b["x0"] - a["x1"] > 3 * maxh:
                    break
                continue
            if hmax > 2.5 * hmin:
                continue
            # v2.4.9: strażnik lancucha tytulowego — komponent spoza lancucha o innym poziomie pionu nie wchodzi
            if _chain_blocks(chain_of, chains, seeds, i, j) or _chain_blocks(chain_of, chains, seeds, j, i):
                continue
            ov = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
            gap = max(b["x0"] - a["x1"], a["x0"] - b["x1"])
            if ov >= 0.45 * hmin and gap <= 1.0 * hmax:
                par[f(i)] = f(j)
    groups: dict[int, list] = {}
    for i, c in enumerate(seeds):
        groups.setdefault(f(i), []).append(c)
    lines = []
    for g in groups.values():
        hs = sorted(c["h"] for c in g)
        hl = hs[len(hs) // 2]
        x0 = min(c["x0"] for c in g); y0 = min(c["y0"] for c in g)
        x1 = max(c["x1"] for c in g); y1 = max(c["y1"] for c in g)
        rotated = False
        if len(g) == 2:
            a_, b_ = sorted(g, key=lambda c: c["x0"])
            dx = (b_["x0"] + b_["x1"]) / 2 - (a_["x0"] + a_["x1"]) / 2
            dy = abs((b_["y0"] + b_["y1"]) / 2 - (a_["y0"] + a_["y1"]) / 2)
            if dx <= 0 or dy / dx > 0.35:
                rotated = True
        if len(g) >= 3:
            cx = np.array([(c["x0"] + c["x1"]) / 2 for c in g]); cy = np.array([(c["y0"] + c["y1"]) / 2 for c in g])
            if np.ptp(cx) > 0 and abs(np.polyfit(cx, cy, 1)[0]) > 0.25:
                rotated = True
            if (y1 - y0) > 2.2 * hl:
                rotated = True
        lines.append({"box": [x0, y0, x1, y1], "comps": list(g), "h": hl, "rotated": rotated, "n_seeds": len(g)})
    lines = _merge_broken_lines(lines, mask)
    lines = _merge_tracked_lines(lines, mask)
    lines = _split_title_chain(lines)  # v2.4.9: CASTLE — poziomy tytul wyciagniety z klasteru "obroconego"
    # dołączanie drobnych elementów (kropka nad i, przecinek, indeks)
    for c in small:
        cx, cy = (c["x0"] + c["x1"]) / 2, (c["y0"] + c["y1"]) / 2
        best, bd = None, 1e9
        for ln in lines:
            x0, y0, x1, y1 = ln["box"]; h = ln["h"]
            if x0 - 0.5 * h <= cx <= x1 + 0.5 * h and y0 - 0.6 * h <= cy <= y1 + 0.5 * h and c["w"] <= 1.5 * h:
                d = abs(cy - (y0 + y1) / 2)
                if d < bd:
                    best, bd = ln, d
        if best:
            best["comps"].append(c)
            b = best["box"]
            best["box"] = [min(b[0], c["x0"]), min(b[1], c["y0"]), max(b[2], c["x1"]), max(b[3], c["y1"])]
    _extend_edges(lines, mask)
    lines = _merge_overlapping(lines)
    # v2.1 / v2.4: „linia” wielokrotnie wyższa od typowej to fragment rysunku (strona 154: 120 px),
    # ale duży tytuł okładki ma ≥ 4 równomierne litery w poziomie (nie 1–2 plamy rysunku)
    hs = sorted(l["box"][3] - l["box"][1] for l in lines if l["n_seeds"] >= 3 and not l["rotated"])
    if hs:
        med = hs[len(hs) // 2]
        def _is_big_title(l):
            lh = l["box"][3] - l["box"][1]
            lw = l["box"][2] - l["box"][0]
            chs = [c["h"] for c in l["comps"] if c["h"] >= 5]
            if len(chs) < 2 or lh > 9.0 * med:
                return False
            uni = (np.std(chs) / max(1.0, float(np.mean(chs)))) < 0.35
            if l["n_seeds"] >= 3 and lw >= 1.5 * lh and uni:
                return True
            return l["n_seeds"] == 2 and lh >= 45 and 1.1 * lh <= lw <= 4.0 * lh and uni
        lines = [l for l in lines if (l["box"][3] - l["box"][1]) <= 3.5 * med or l["rotated"] or _is_big_title(l)]
    lines.sort(key=lambda l: (l["box"][1], l["box"][0]))
    return lines, mask



def _merge_overlapping(lines: list[dict]) -> list[dict]:
    """v2.1: dwie linie w tym samym wierszu, które na siebie zachodzą („for resc” + „scue plane?”) = jedna."""
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(lines):
            if a["rotated"]:
                continue
            for j in range(i + 1, len(lines)):
                b = lines[j]
                if b["rotated"] or bool(a.get("dark")) != bool(b.get("dark")):
                    continue
                ax0, ay0, ax1, ay1 = a["box"]
                bx0, by0, bx1, by1 = b["box"]
                hmin = min(ay1 - ay0, by1 - by0)
                ov_y = min(ay1, by1) - max(ay0, by0)
                gap_x = max(bx0 - ax1, ax0 - bx1)
                hmax = max(ay1 - ay0, by1 - by0)
                if ov_y >= 0.6 * hmin and gap_x <= 0 and hmax <= 1.6 * hmin:  # tylko linie podobnej wysokości
                    a["comps"] += b["comps"]
                    a["box"] = [min(ax0, bx0), min(ay0, by0), max(ax1, bx1), max(ay1, by1)]
                    a["n_seeds"] += b["n_seeds"]
                    a["h"] = max(a["h"], b["h"])
                    del lines[j]
                    changed = True
                    break
            if changed:
                break
    return lines



def _dedup_blocks(blocks: list[dict]) -> list[dict]:
    """v2.7.0 (1a): usuwa zduplikowane POZIOME bloki mocno nachodzące na inny poziomy blok.

    Źródło wybuchu duplikatów w v2.6.0: gdy jeden wielokąt DBNet obejmuje kilka osobnych słów
    w wierszu (np. 5 członów nazwiska na cover_dragon_en.png → 11 kolizji, sherlock_holmes_zh
    → 9 kolizji), każda z tych linii była poszerzana do tego samego pełnego prostokąta, więc
    po scalaniu powstawało N identycznych nakładających się ramek (nachodzące ramki: 34).

    Reguła: _inter(a, b) >= 0.65 * min(area_a, area_b) → to ten sam napis; zostaje WIĘKSZY,
    a przy równych polach ten z niepustym tekstem (albo wcześniejszy z brzegu). Bloki pionowe
    i skośne nie są z tym przebiegiem porównywane (mają własne filtry kolizji).
    """
    out: list[dict] = []
    for b in blocks:
        bx0, by0, bx1, by1 = b["box"]
        barea = max(1, (bx1 - bx0) * (by1 - by0))
        bhor = not (b.get("vertical") or b.get("angled"))
        repl = -1
        for k, o in enumerate(out):
            if not (bhor and not (o.get("vertical") or o.get("angled"))):
                continue
            ox0, oy0, ox1, oy1 = o["box"]
            oarea = max(1, (ox1 - ox0) * (oy1 - oy0))
            # v2.7.0 (1a-fix2): reguła 0.65*min(area) jest z definicji slepa na ZAWARCIE — gdy maly
            #   blok lezy wnetrz wiekszego, _inter == pole mniejszego, a min() to rowniez pole mniejszego,
            #   wiec iloraz ZAWSZE = 1.0 i regula kasowala KAŻDĄ zagniezdzona etykie ('OF', 'New Edi',
            #   'LIVING', 'WATER', 'ANNI', 'Energy (kJ)' na cover_banking_en.png). Guard proporcji (1.6x)
            #   tylko nadmiernie poluzowal dedup (cover_banking 20 -> 30 blokow, 6 -> 13 kolizji).
            #   WŁAŚCIWY duplikat z tego samego wielokata DBNet to PRAWIE IDENTYCZNY box (IoU ~ 1.0),
            #   a nie 'mocne nachodzenie'. Tu: duplikat tylko gdy IoU >= 0.80 (oba boxy praktycznie rowne).
            inter = _inter(b["box"], o["box"])
            union = barea + oarea - inter
            iou = inter / union if union > 0 else 0.0
            if iou < 0.80:
                continue
            if oarea > barea or (oarea == barea and (o.get("text") or not b.get("text"))):
                repl = -2  # v2.7.7: istniejacy wiekszy albo identyczny — odrzuc biezacy duplikat
                break
            if repl < 0:
                repl = k   # v2.7.7: biezacy wiekszy (lub rowny z tekstem) — podmien istniejacy
        if repl == -2:
            continue
        if repl >= 0:
            out[repl] = b
        else:
            out.append(b)
    return out



def _merge_broken_lines(lines: list[dict], mask: np.ndarray) -> list[dict]:
    """v2.1: linia przerwana, bo kilka liter dotyka rysunku („ADDITIONAL PRESSURE APP” + „LIED”):
    dwa kawałki na tej samej wysokości, odstęp ≤ 2,5 wysokości, a w odstępie jest atrament (ale nie pionowa
    kreska przez całą wysokość — to byłaby ramka tabeli) → jedna linia."""
    changed = True
    while changed:
        changed = False
        lines.sort(key=lambda l: l["box"][0])
        for i, a in enumerate(lines):
            if a["rotated"]:
                continue
            ax0, ay0, ax1, ay1 = a["box"]
            for j in range(i + 1, len(lines)):
                b = lines[j]
                if b["rotated"] or bool(a.get("dark")) != bool(b.get("dark")):
                    continue
                bx0, by0, bx1, by1 = b["box"]
                h = max(ay1 - ay0, by1 - by0)
                gap = bx0 - ax1
                if gap > 2.5 * h:
                    continue
                if gap <= 0 or max(a["h"], b["h"]) > 1.6 * min(a["h"], b["h"]):
                    continue
                # v2.8.5: nie sklejaj 1-ziarnowego paprocha/kreski obwodki dymka (np. comics_2 [320,249,321,255])
                #         ze zdaniem oddalonym o > 1.5*h lub gdy kawalek ma szerokosc <= 4 px / < 0.5*h.
                aw, bw = ax1 - ax0, bx1 - bx0
                if (a.get("n_seeds", 0) <= 1 and (aw <= 4 or aw < 0.5 * h or gap > 1.5 * h)) or \
                   (b.get("n_seeds", 0) <= 1 and (bw <= 4 or bw < 0.5 * h or gap > 1.5 * h)):
                    continue
                ov = min(ay1, by1) - max(ay0, by0)
                if ov < 0.6 * min(ay1 - ay0, by1 - by0):
                    continue
                band = mask[max(ay0, by0):min(ay1, by1), ax1:bx0]
                if band.size == 0 or band.mean() < 0.04:
                    continue
                if _has_vertical_rule(mask, max(ay0, by0), min(ay1, by1), ax1, bx0, h):
                    continue  # prosta pionowa kreska (ramka tabeli / pola) = osobne napisy
                a["comps"] += b["comps"]
                a["box"] = [min(ax0, bx0), min(ay0, by0), max(ax1, bx1), max(ay1, by1)]
                a["n_seeds"] += b["n_seeds"]
                del lines[j]
                changed = True
                break
            if changed:
                break
    return lines



def _extend_edges(lines: list[dict], mask: np.ndarray) -> None:
    """v2.1: litera sklejona z linią odnośnika („M” w „MIDWAY”, „BA” w „BANDAGES”) wypada z linii.
    Poszerzamy linię o sąsiednie kolumny gęsto pokryte atramentem w pasie napisu (litera), ale nie
    o cienką linię (2–3 px wysokości pasa)."""
    W = mask.shape[1]
    for l in lines:
        if l["rotated"]:
            continue
        x0, y0, x1, y1 = l["box"]
        lim, maxgap = int(2.0 * l["h"]), max(2, int(0.4 * l["h"]))
        for side in (-1, 1):
            edge = x0 if side < 0 else x1 - 1
            last, gaprun = edge, 0
            for k in range(1, lim + 1):
                c = edge + side * k
                if c < 0 or c >= W:
                    break
                cov = mask[y0:y1, c].mean()
                if cov >= 0.9 and mask[max(0, y0 - 4):y0, c].all() and mask[y1:y1 + 4, c].all():
                    break  # prosta kreska przechodząca nad i pod napisem = ramka pola, nie litera
                if cov >= 0.25:
                    last, gaprun = c, 0
                else:
                    gaprun += 1
                    if gaprun > maxgap:
                        break
            if side < 0:
                x0 = min(x0, last)
            else:
                x1 = max(x1, last + 1)
        l["box"] = [x0, y0, x1, y1]



def _has_vertical_rule(mask: np.ndarray, y0: int, y1: int, x0: int, x1: int, h: int) -> bool:
    """W odstępie stoi prosta pionowa kreska, która ciągnie się wyraźnie nad i pod napisem (ramka),
    a nie ukośna linia rysunku przecinająca napis."""
    H = mask.shape[0]
    reach = max(4, int(0.5 * h))  # v2.2: wystarczy, że kreska wystaje pół wysokości napisu (niskie pola z ramką)
    for x in range(max(0, x0), min(mask.shape[1], x1)):
        col = mask[:, max(0, x - 1):x + 2].any(axis=1)
        if col[y0:y1].mean() < 0.9:
            continue
        up = col[max(0, y0 - reach):y0]
        down = col[y1:min(H, y1 + reach)]
        if up.size and down.size and up.mean() > 0.9 and down.mean() > 0.9:
            return True
    return False



def _has_horizontal_rule(mask: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> bool:
    """v2.4.2: pozioma kreska ramki/kadru komiksu oddzielająca napis od rysunku poniżej."""
    if x1 - x0 < 12 or y1 <= y0:
        return False
    band = mask[max(0, y0):min(mask.shape[0], y1), max(0, x0):min(mask.shape[1], x1)]
    return bool(band.size and (band.mean(axis=1) >= 0.72).any())



def _merge_tracked_lines(lines: list[dict], mask: np.ndarray, mask_dark: np.ndarray | None = None) -> list[dict]:
    """v2.4.2: łączy rozstrzelone tytuły (O P E N I N G) oraz rozbite słowa w jednym wierszu (TRANSLATED FROM THE).

    v2.4.7: mask_dark — maska atramentu z przebiegu inwersji; używana do sprawdzania pionowej linii
    podziału wyłącznie dla linii ciemnych (jasny tekst na ciemnej wstędze), bo na zwykłej masce
    w takim obszarze jest same tło i test nigdy by nie zablokował scalania.
    """

    def _vrule(y0: int, y1: int, x_from: int, x_to: int, h: int, la: dict | None = None,
               lb: dict | None = None) -> bool:
        m = mask
        if mask_dark is not None and la is not None and lb is not None and la.get("dark") and lb.get("dark"):
            m = mask_dark
        if m is None:
            return False
        return _has_vertical_rule(m, y0, y1, x_from, x_to, h)

    # 1) łańcuchy ≥ 3 pojedynczych liter o równej wysokości i stałym odstępie (okładki)
    used: set[int] = set()
    singles = [i for i, l in enumerate(lines) if not l["rotated"] and l["n_seeds"] == 1
               and l["h"] >= 10 and 0.08 * l["h"] <= (l["box"][2] - l["box"][0]) <= 1.7 * l["h"]]
    singles.sort(key=lambda i: (lines[i]["box"][1], lines[i]["box"][0]))
    to_drop: set[int] = set()
    for idx in singles:
        if idx in used:
            continue
        chain = [idx]
        gaps = []
        cur = lines[idx]
        while True:
            cx0, cy0, cx1, cy1 = cur["box"]; ch = cur["h"]
            best_k, best_gap = None, 1e9
            for k in singles:
                if k in used or k in chain:
                    continue
                cand = lines[k]
                bx0, by0, bx1, by1 = cand["box"]; bh = cand["h"]
                gap = bx0 - cx1
                if not (0.4 * ch <= gap <= 4.8 * ch) or max(ch, bh) > 1.25 * min(ch, bh):
                    continue
                if min(cy1, by1) - max(cy0, by0) < 0.75 * min(cy1 - cy0, by1 - by0):
                    continue
                if gap < best_gap and not _vrule(max(cy0, by0), min(cy1, by1), cx1, bx0, max(ch, bh), cur, cand):
                    best_k, best_gap = k, gap
            if best_k is None:
                break
            if gaps and abs(best_gap - float(np.median(gaps))) > 0.55 * max(float(np.median(gaps)), ch):
                break
            chain.append(best_k); gaps.append(best_gap); cur = lines[best_k]
        if len(chain) >= 3 or (len(chain) == 2 and lines[chain[0]]["h"] >= 45):
            base = lines[chain[0]]
            for k in chain[1:]:
                b = lines[k]
                base["comps"] += b["comps"]
                base["n_seeds"] += b["n_seeds"]
                base["box"] = [min(base["box"][0], b["box"][0]), min(base["box"][1], b["box"][1]),
                               max(base["box"][2], b["box"][2]), max(base["box"][3], b["box"][3])]
                to_drop.add(k)
            used.update(chain)
    if to_drop:
        lines = [l for i, l in enumerate(lines) if i not in to_drop]
    # 2) słowa w jednym wierszu oddalone o 1.0–1.55× wysokości (np. TRANSLATED  FROM  THE  ORIGINAL)
    #    v2.4.7: dwa wąskie wyjątki, oba tylko przy zgodnej wysokości, wspólnej osi Y i bez pionowej linii podziału:
    #            (a) szeroki tracking wersalików „D R A G O N” (gap/h = 1.75, mało ziaren w segmencie),
    #            (b) jedno słowo zlane inwersją w pojedynczy długi segment („MANKIND”: n_seeds = 1, szerokość 5.1×h),
    #                które dotąd odpadało na warunku n_seeds >= 2 po obu stronach.
    changed = True
    while changed:
        changed = False
        lines.sort(key=lambda l: l["box"][0])
        for i, a in enumerate(lines):
            if a["rotated"] or a["n_seeds"] < 2:
                continue
            ax0, ay0, ax1, ay1 = a["box"]
            for j in range(i + 1, len(lines)):
                b = lines[j]
                if b["rotated"] or bool(a.get("dark")) != bool(b.get("dark")):
                    continue
                bx0, by0, bx1, by1 = b["box"]
                h = max(a["h"], b["h"])
                gap = bx0 - ax1
                if gap <= 0 or max(a["h"], b["h"]) > 1.2 * min(a["h"], b["h"]):
                    continue
                if min(ay1, by1) - max(ay0, by0) < 0.8 * min(ay1 - ay0, by1 - by0):
                    continue
                if _vrule(max(ay0, by0), min(ay1, by1), ax1, bx0, h, a, b):
                    continue
                same_row = (max(a["h"], b["h"]) <= 1.12 * min(a["h"], b["h"])
                            and min(ay1, by1) - max(ay0, by0) >= 0.9 * min(ay1 - ay0, by1 - by0))
                if a["n_seeds"] < 2 or b["n_seeds"] < 2:
                    # (b) jedno długi segment = jedno słowo; scalamy tylko do 2.2×h i tylko gdy druga strona ma litery
                    if max(a["n_seeds"], b["n_seeds"]) < 2 or gap > 2.2 * h or not same_row:
                        continue
                    one = a if a["n_seeds"] < 2 else b
                    if (one["box"][2] - one["box"][0]) < 2.0 * one["h"]:
                        continue
                elif gap > 1.55 * h:
                    # (a) szeroki tracking: kilka ziaren na literę, nigdy kolumny tekstu (te mają dużo ziaren)
                    if gap > 2.2 * h or max(a["n_seeds"], b["n_seeds"]) > 4 or not same_row:
                        continue
                a["comps"] += b["comps"]
                a["box"] = [min(ax0, bx0), min(ay0, by0), max(ax1, bx1), max(ay1, by1)]
                a["n_seeds"] += b["n_seeds"]
                del lines[j]
                changed = True
                break
            if changed:
                break
    return lines



def group_blocks(lines: list[dict], mask: np.ndarray | None = None) -> list[dict]:
    """Linie jedna pod drugą (podobna wysokość, mały odstęp, wspólne wyrównanie) = jeden napis wielowierszowy."""
    lines = [l for l in lines if not l["rotated"]]
    par = list(range(len(lines)))

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i

    for i, a in enumerate(lines):
        for j, b in enumerate(lines):
            if j == i or b["box"][1] < a["box"][1]:
                continue
            ha, hb = a["h"], b["h"]
            bha, bhb = a["box"][3] - a["box"][1], b["box"][3] - b["box"][1]
            # v2.4.2: kontrola obu wysokości (komponentów i ramek) odcina elementy rysunku pod dymkiem
            if max(ha, hb) > 1.6 * min(ha, hb) or max(bha, bhb) > 1.75 * min(bha, bhb):
                continue
            gap = b["box"][1] - a["box"][3]
            h = max(ha, hb)
            if not (-0.2 * h <= gap <= 0.9 * h):
                continue
            ax0, _, ax1, _ = a["box"]; bx0, _, bx1, _ = b["box"]
            ox0, ox1 = max(ax0, bx0), min(ax1, bx1)
            if ox1 - ox0 < 0.5 * min(ax1 - ax0, bx1 - bx0):
                continue
            if mask is not None and gap >= 0 and _has_horizontal_rule(mask, a["box"][3], b["box"][1] + 2, ox0, ox1):
                continue
            tol = 1.0 * h  # v2.1: wcięcie po „•” w drugim wierszu punktu listy
            if abs(ax0 - bx0) <= tol or abs((ax0 + ax1) - (bx0 + bx1)) / 2 <= tol or abs(ax1 - bx1) <= tol:
                par[f(i)] = f(j)
            if min(ax1, bx1) - max(ax0, bx0) < 0.5 * min(ax1 - ax0, bx1 - bx0):
                continue
            tol = 1.0 * h  # v2.1: wcięcie po „•” w drugim wierszu punktu listy
            if abs(ax0 - bx0) <= tol or abs((ax0 + ax1) - (bx0 + bx1)) / 2 <= tol or abs(ax1 - bx1) <= tol:
                par[f(i)] = f(j)
    groups: dict[int, list] = {}
    for i, l in enumerate(lines):
        groups.setdefault(f(i), []).append(l)
    blocks = []
    for g in groups.values():
        g.sort(key=lambda l: l["box"][1])
        box = [min(l["box"][0] for l in g), min(l["box"][1] for l in g),
               max(l["box"][2] for l in g), max(l["box"][3] for l in g)]
        # szum: każda linia ma najwyżej 2 litery (pionowe „Energy (kJ)”, kulki cząsteczek, kropki)
        # v2.1: liczba liter szacowana z szerokości plam (pogrubione litery w skanie zlewają się: „CONSCIOUS” = 1 plama)
        for l in g:
            l["n_chars"] = sum(max(1, int(round(c["w"] / max(1.0, 0.75 * c["h"])))) for c in l["comps"] if c["h"] >= 5)
        is_big_pair = any(l["n_seeds"] == 2 and l["h"] >= 28 for l in g)
        single_glyph = (max(l["n_chars"] for l in g) <= 2 and not is_big_pair) or all(l["n_seeds"] == 1 and (l["box"][2] - l["box"][0]) <= 1.3 * l["h"] for l in g)
        vertical = (len(g) >= 3 and (box[3] - box[1]) > 2 * (box[2] - box[0])
                    and np.mean([l["n_chars"] for l in g]) <= 2.0)
        blocks.append({"box": box, "lines": g, "single_glyph": single_glyph or vertical})
    blocks.sort(key=lambda b: (b["box"][1], b["box"][0]))
    return blocks



# ===========================================================================
# KROK 2 — ramka w kolorze tła
# ===========================================================================
# ===========================================================================
# KROK 1c — napisy pionowe (v2.2): obrócony tekst (oś „Energy (kJ)”) i litery jedna pod drugą
# ===========================================================================
def _inter(a, b) -> int:
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))



def _rot_map(u: float, v: float, a: float, W: int, H: int, Wr: int, Hr: int) -> tuple[float, float]:
    """Punkt (u,v) z obrazka obróconego `img.rotate(a, expand=True)` → punkt w oryginale (x,y)."""
    import math
    r = math.radians(a)
    du, dv = u - Wr / 2, v - Hr / 2
    return W / 2 + du * math.cos(r) - dv * math.sin(r), H / 2 + du * math.sin(r) + dv * math.cos(r)



def _poly_of(box, a, W, H, Wr, Hr) -> list[tuple[float, float]]:
    u0, v0, u1, v1 = box
    return [_rot_map(u, v, a, W, H, Wr, Hr) for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))]



def _dark_bg_ok(arr_gray: np.ndarray, x0: int, y0: int, x1: int, y1: int, ring: int = 4) -> bool:
    """v2.4.2: sprawdza jasność tła z pierścienia ZEWNĘTRZNEGO (grube białe litery nie zawyżają tła) + kontrast."""
    H, W = arr_gray.shape
    # v2.6.0: boxy po przeskalowaniu w detect_angled moga wyjsc poza obraz / byc zdeformowane —
    #         clamp do granic i twarda kontrola, zeby nie uprobowac alokacji o ujemnym wymiarze.
    x0, y0 = int(max(0, min(x0, W))), int(max(0, min(y0, H)))
    x1, y1 = int(max(0, min(x1, W))), int(max(0, min(y1, H)))
    if x1 <= x0 or y1 <= y0:
        return False
    X0, Y0, X1, Y1 = max(0, x0 - ring), max(0, y0 - ring), min(W, x1 + ring), min(H, y1 + ring)
    sel = np.ones((Y1 - Y0, X1 - X0), bool)
    sel[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0] = False
    ring_px = arr_gray[Y0:Y1, X0:X1][sel]
    inner_px = arr_gray[y0:y1, x0:x1]
    if ring_px.size == 0 or inner_px.size == 0:
        return False
    bg_med = float(np.median(ring_px))
    return bg_med < 128 and (float(np.percentile(inner_px, 90)) - bg_med) >= 50



def _detect_lines_with_dark(im: Image.Image) -> list[dict]:
    """v2.4.2: zwykłe detect_lines + opcjonalny przebieg na inwersji z adaptacyjnym jądrem dla ciemnych wstęg."""
    lines, mask = detect_lines(im)
    g = np.asarray(im.convert("L"))
    if (g < 125).mean() < 0.004:
        return lines
    from PIL import ImageOps
    W, H = im.size
    k_dark = min(65, max(19, int(min(W, H) * 0.055))) | 1
    lines_d, mask_dark = detect_lines(ImageOps.invert(im), k=k_dark)
    dark_ok = []
    for l in lines_d:
        x0, y0, x1, y1 = l["box"]
        if not _dark_bg_ok(g, x0, y0, x1, y1):
            continue
        l["dark"] = True
        dark_ok.append(l)
    if dark_ok:
        # v2.4.9b: nie blokuj czystej linii z dark_ok, gdy linia normalna jest ponad 1.8x szersza
        #          od klastra ciemnego — to wtedy klaster to tlo/rysunek, a nie sarfa z napisem.
        def _normal_wider(ln, ld) -> bool:
            return (ln["box"][2] - ln["box"][0]) > 1.8 * (ld["box"][2] - ld["box"][0])

        lines = [ln for ln in lines if not (
            _dark_bg_ok(g, *ln["box"]) and any(
                _inter(ln["box"], ld["box"]) >= 0.25 * max(1, (ln["box"][2] - ln["box"][0]) * (ln["box"][3] - ln["box"][1]))
                and not _normal_wider(ln, ld)
                for ld in dark_ok)
        )]
    for l in dark_ok:
        area = max(1, (l["box"][2] - l["box"][0]) * (l["box"][3] - l["box"][1]))
        if any(_inter(l["box"], ln["box"]) >= 0.6 * area for ln in lines):
            continue
        lines.append(l)
    # v2.4.7: linie z przebiegu ciemnego dokladaja sie PO scalaniu w detect_lines, wiec "MANKIND"
    # (zlane inwersja w jeden segment, n_seeds = 1) nigdy nie przechodzilo przez _merge_tracked_lines.
    # Ponowne wywolanie laczy je z reszta tego samego wiersza (AND THE ENSLAVEMENT OF MANKIND).
    if dark_ok:
        lines = _merge_tracked_lines(lines, mask, mask_dark)
    return lines



def _consistency_guard(blocks: list[dict]) -> int:
    """v2.4.9: strażnik „wszystko albo nic”. Jeśli w tym samym WYŚRODKOWANYM stosie tytułowym albo
    w rozbitym zdaniu tej samej skali stoi blok ODRZUCONY z powodu błędu (tło niejednolite,
    brak tekstu na dużej ramce, odczyt nie pasuje), wycofujemy tłumaczenie sąsiada —
    lepiej zostawić oryginał niż urywany fragment („A mysterious knight! [Dzień] reckoning!").
    NIE dotyka bloków celowo pominiętych (wzory, liczby, symbole, nazwy własne — mają własny powód)."""
    # v2.8.0: dodano "brak tłumaczenia", dzięki czemu 2. przebieg w process_image wycofuje urwane tytuły
    BAD = ("tło niejednolite", "odczyt nie pasuje do pikseli", "brak tłumaczenia")

    def _big_h(b):
        return max((l["box"][3] - l["box"][1] for l in b.get("lines", [])), default=0)

    def _is_bad(b):
        # v2.4.10: "brak tekstu" to NIE usterka — puste ramki na ilustracjach/wykresach/falach nie są napisami.
        # Wcześniejszy warunek wycofywał sąsiadów (Energy (kJ), A HISTORY OF CENTRAL BANKING, LIVING).
        # Strażnik wycofuje tylko realny, odczytany napis (>=3 litery) z błędem tła/odczytu/tłumaczenia.
        st = b.get("status", "")
        if st not in BAD:
            return False
        if b.get("vertical") or b.get("angled"):
            return False  # v2.4.10: bloków pionowych i skośnych nie wycofujemy
        if st == "brak tłumaczenia" and _RE_RTL.search(b.get("text", "")):
            return False  # v2.8.0: na stronach arabskich odrzucona transliteracja nie wygasza sąsiednich ramek
        return sum(c.isalpha() for c in b.get("text", "")) >= 3

    def _neighbour(a, b):
        ax0, ay0, ax1, ay1 = a["box"]
        bx0, by0, bx1, by1 = b["box"]
        ha, hb = _big_h(a), _big_h(b)
        if ha <= 0 or hb <= 0:
            return False
        gap_v = max(by0 - ay1, ay0 - by1)
        gap_h = max(bx0 - ax1, ax0 - bx1)
        ca, cb = (ax0 + ax1) / 2.0, (bx0 + bx1) / 2.0
        # v2.8.5 (3A/B3): samotny rodzajnik ('The' nad odrzuconym 'The Time Marbl' w comics_2_en.jpg)
        #                 lub krotki lacznik tytulu ('in a' wycentrowany miedzy '24 Hours' i 'CASTLE')
        at = (a.get("text") or "").strip()
        if (at.upper() in _ARTICLE_ONLY or at.lower() in _ARTICLE_ONLY) and gap_v <= 1.2 * max(ha, hb) and min(ax1, bx1) - max(ax0, bx0) > 0:
            return True
        if max(ha, hb) >= 36 and len(at.split()) <= 2 and len(at) <= 6 and gap_v <= 0.65 * max(ha, hb):
            if abs(ca - cb) <= 0.5 * max(ax1 - ax0, bx1 - bx0):
                return True
        if max(ha, hb) < 24:  # tylko tytuły/duże zdania — mały tekst bez zmian
            return False
        if abs(ha - hb) > 0.35 * max(ha, hb):  # inna skala = nie to samo zdanie
            return False
        if gap_v > 1.2 * max(ha, hb):
            return False
        if abs(ca - cb) <= 0.5 * min(ax1 - ax0, bx1 - bx0):
            return True  # wyśrodkowany stos tytułowy
        return gap_h <= 1.5 * max(ha, hb) and gap_v <= 0.6 * max(ha, hb)  # rozbite zdanie tej samej skali

    # v2.8.5 (3A/B3): propagacja na caly lancuch tytulu ("wszystko albo nic", np. 24 Hours / in a / CASTLE)
    n = 0
    changed = True
    while changed:
        changed = False
        for a in blocks:
            if a.get("status") != "do tłumaczenia":
                continue
            if a.get("vertical") or a.get("angled"):
                continue  # v2.4.10: podpisy pionowe i napisy na skośnych szarfach zostają zawsze
            if any(o is not a and (_is_bad(o) or o.get("status") == "część nieprzetłumaczonego tytułu")
                   and _neighbour(a, o) for o in blocks):
                a["status"] = "część nieprzetłumaczonego tytułu"
                n += 1
                changed = True
    return n



def _solid_taken(blocks: list[dict]) -> list[list[int]]:
    """v2.5.0 (3a): 'taken' dla kandydatów skośnych = wyłacznie PEWNE bloki.
    Pocięty śmieć z ukośnego napisu (num, gad, og, 'Al nu') nie może blokować napisu skośnego przed OCR.
    Pewny = blok pionowy LUB blok poziomy mający linię z >= 5 literami ORAZ stosunkiem
    szerokosc >= 2.8 * wysokosc (napis, nie plama). Krotkie prawdziwe napisy poziome ('watch')
    i tak sa chronione po OCR przez good_h/_valid_h, a smieci nie przejdza _valid_h."""
    out = []
    for b in blocks:
        if b.get("vertical"):
            out.append(b["box"])
            continue
        for l in b.get("lines", []):
            x0, y0, x1, y1 = l["box"]
            if l.get("n_seeds", 0) >= 5 and (x1 - x0) >= 2.8 * max(1, y1 - y0):
                out.append(b["box"])
                break
    return out



# ===========================================================================
# KROK 1d — HYBRYDOWY DETEKTOR (v2.6.0): DBNet (RapidOCR, ONNX) + silnik pikselowy
# ===========================================================================
_DBNET = None



_DBNET_TRIED = False



def _get_dbnet():
    """v2.6.0: leniwy singleton detektora DBNet (RapidOCR, TYLKO det). Zwraca obiekt lub None —
    gdy brak biblioteki/błędny init, process_image bezpiecznie przechodzi na tryb 'pixel'."""
    global _DBNET, _DBNET_TRIED
    if _DBNET_TRIED:
        return _DBNET
    _DBNET_TRIED = True
    try:
        from rapidocr_onnxruntime import RapidOCR
        _DBNET = RapidOCR()
    except Exception as e:  # brak pakietu / brak plików .onnx w buildzie
        print(f"   [hybrid] DBNet niedostępny ({e}) — przełączam na tryb 'pixel'")
        _DBNET = None
    return _DBNET



def _dbnet_angle(poly) -> float:
    """v2.6.0: kąt dłuższego boku wielokąta DBNet w stopniach (-90..90)."""
    import math
    pts = np.asarray(poly, dtype=np.float32)
    best, bl = 0.0, -1.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        L = math.hypot(x1 - x0, y1 - y0)
        if L > bl:
            bl = L
            best = math.degrees(math.atan2(y1 - y0, x1 - x0))
    if best > 90:
        best -= 180
    if best < -90:
        best += 180
    return best



def detect_dbnet_polys(img: Image.Image) -> list[dict]:
    """v2.6.0: wielokąty DBNet (tylko det, bez cls/rec). Zwraca listę dict:
    {poly (Nx2 float32), box [x0,y0,x1,y1], angle (deg, -90..90), h (grubość wiersza = y1-y0)}."""
    ocr = _get_dbnet()
    if ocr is None:
        return []
    W, H = img.size
    try:
        arr = np.asarray(img)
        res, _ = ocr(arr, use_det=True, use_cls=False, use_rec=False)
    except Exception:
        return []
    out = []
    for item in (res or []):
        poly = np.asarray(item, dtype=np.float32)
        if poly.ndim != 2 or len(poly) < 3:
            continue
        xs, ys = poly[:, 0], poly[:, 1]
        x0, y0 = int(max(0, min(float(xs.min()), W))), int(max(0, min(float(ys.min()), H)))
        x1, y1 = int(max(0, min(math.ceil(float(xs.max())), W))), int(max(0, min(math.ceil(float(ys.max())), H)))
        if x1 <= x0 or y1 <= y0:
            continue
        # v2.8.0: grubość wiersza z krótszych boków czworokąta (dla skosów y1-y0 to wysokość całego AABB)
        if len(poly) == 4:
            edges = sorted(math.hypot(float(poly[(i + 1) % 4][0] - poly[i][0]),
                                      float(poly[(i + 1) % 4][1] - poly[i][1])) for i in range(4))
            h_line = max(1.0, 0.5 * (edges[0] + edges[1]))
        else:
            h_line = float(y1 - y0)
        out.append({"poly": poly, "box": [x0, y0, x1, y1],
                    "angle": _dbnet_angle(poly), "h": h_line})
    return out



def _rot_map_inv(x: float, y: float, a: float, W: int, H: int, Wr: int, Hr: int) -> tuple[float, float]:
    """v2.6.0: odwrotność _rot_map — punkt (x,y) z oryginału → (u,v) w obrazie obróconym
    `img.rotate(a, expand=True)` (o rozmiarze Wr,Hr)."""
    import math
    r = math.radians(a)
    dx, dy = x - W / 2, y - H / 2
    du = dx * math.cos(r) + dy * math.sin(r)
    dv = -dx * math.sin(r) + dy * math.cos(r)
    return Wr / 2 + du, Hr / 2 + dv



def _hybrid_extend_lines(lines: list[dict], dbpolys: list[dict], ink: np.ndarray,
                         mask: np.ndarray, W: int, H: int) -> int:
    """v2.6.0 (a): poszerz poziome linie pikselowe zasięgiem DBNet, gdy DBNet wystaje w lewo/prawo
    (brakujące litery 'New Edi[tion]', 'Eloi Peop[le]'), ale nie przecina pionowej linii tabeli
    ani sąsiedniego osobnego wielokąta DBNet w tym samym wierszu. Zwraca liczbę poszerzeń."""
    horiz = [q for q in dbpolys if abs(q["angle"]) <= 10.0]
    if not horiz:
        return 0
    n_ext = 0
    for l in lines:
        if l.get("rotated"):
            continue
        lx0, ly0, lx1, ly1 = l["box"]
        lw, lh = max(1, lx1 - lx0), max(1, ly1 - ly0)
        n_seeds = l.get("n_seeds", 0)
        for q in horiz:
            qx0, qy0, qx1, qy1 = q["box"]
            qh = max(1, qy1 - qy0)
            # v2.7.7 (A1-v2): linia i wielokat DBNet musza miec zgodna wysokosc z uwzglednieniem marginesu
            # DBNet (+16 px dla drobnych czcionek) i lekkiego pochylenia 3-5° (qh <= 2.05*lh, np. A day of reckoning!).
            # Nadal blokuje czasteczki h=68 vs h=24 (strona_008) i plamki h=55 vs h=134 (cover_banking: 2.44x).
            if lh > 1.60 * qh or qh > max(2.05 * lh, lh + 16):
                continue
            # pokrycie w pionie >= 0.5 * min_h
            ov_y = min(ly1, qy1) - max(ly0, qy0)
            if ov_y < 0.5 * min(lh, qh):
                continue
            # musi wystawać w lewo lub prawo poza box linii
            if qx0 >= lx0 - 2 and qx1 <= lx1 + 2:
                continue
            # v2.7.7 (A1-v2): pokrycie poziome — pojedynczy znak/segment (n_seeds < 2, np. znak CJK lub cyfra '1')
            # moze byc poszerzony TYLKO gdy lezy wewnatrz wielokata DBNet (>= 50% szerokosci), co chroni przed
            # sklejaniem kija (strona_121, 46 px poza DBNet). Dla n_seeds >= 2 wymagamy pokrycia lub mikro-styku.
            inter_x = min(lx1, qx1) - max(lx0, qx0)
            gap_x = max(qx0 - lx1, lx0 - qx1, 0)
            if n_seeds < 2:
                if inter_x < 0.5 * lw:
                    continue
            elif inter_x <= 0 and gap_x > 0.35 * min(lh, qh):
                continue
            # nie przecina pionowej linii tabeli w pasmie poszerzenia
            if _has_vertical_rule(mask, ly0, ly1, min(lx0, qx0), max(lx1, qx1), lh):
                continue
            # nie koliduje z INNYM osobnym wielokątem DBNet w tym samym wierszu (poza tym, co poszerza)
            clash = False
            for q2 in horiz:
                if q2 is q:
                    continue
                qx2_0, qy2_0, qx2_1, qy2_1 = q2["box"]
                q2h = max(1, qy2_1 - qy2_0)
                if (min(ly1, qy2_1) - max(ly0, qy2_0)) < 0.5 * min(lh, q2h):
                    continue
                # sąsiedni poly DBNet nachodzi na docelowy zasięg poszerzenia
                if _inter([min(lx0, qx0), ly0, max(lx1, qx1), ly1], q2["box"]) > 0:
                    clash = True
                    break
            if clash:
                continue
            nx0, nx1 = min(lx0, qx0), max(lx1, qx1)
            # v2.6.0b: dociagnij do pikselow atramentu WYŁĄCZNIE w zasięgu poszerzenia [nx0, nx1]
            #          (wczesniejsza wersja brala cala szerokosc wiersza i przycinala do globalnego
            #           zasięgu atramentu — mogla zaciec w sasiada).
            ox0, ox1 = max(0, nx0), min(W, nx1)
            if ox1 > ox0:
                band = ink[max(0, ly0):min(H, ly1), ox0:ox1]
                cols = np.where(band.any(axis=0))[0]
                if cols.size:
                    nx0 = ox0 + int(cols.min())
                    nx1 = ox0 + int(cols.max()) + 1
            if nx1 - nx0 > lx1 - lx0:
                # v2.8.0: dopisz syntetyczne składowe z poszerzonych brzegów (dla n_chars/single_glyph i pick_bold)
                by0_, by1_ = max(0, ly0), min(H, ly1)
                for sx0, sx1 in ((nx0, min(lx0, nx1)), (max(lx1, nx0), nx1)):
                    if sx1 > sx0 and by1_ > by0_:
                        n_px = int(ink[by0_:by1_, max(0, sx0):min(W, sx1)].sum())
                        if n_px > 0:
                            l.setdefault("comps", []).append({"x0": sx0, "y0": ly0, "x1": sx1, "y1": ly1,
                                                              "h": lh, "w": sx1 - sx0, "n": n_px})
                            l["n_seeds"] = l.get("n_seeds", 0) + max(1, int(round((sx1 - sx0) / max(1.0, 0.75 * lh))))
                l["box"] = [nx0, ly0, nx1, ly1]
                n_ext += 1
                break
    return n_ext



def _poly_midline_pts(q: dict) -> list[tuple[float, float]]:
    """v2.9.6 (4F.1): 3 punkty kontrolne (0.2, 0.5, 0.8) wzdluz osi dluzszego boku wielokata DBNet."""
    poly = q.get("poly")
    qx0, qy0, qx1, qy1 = q["box"]
    if poly is not None and len(poly) == 4:
        imax = max(range(4), key=lambda i: math.hypot(float(poly[(i + 1) % 4][0] - poly[i][0]),
                                                      float(poly[(i + 1) % 4][1] - poly[i][1])))
        s1a, s1b = poly[(imax + 1) % 4], poly[(imax + 2) % 4]
        s2a, s2b = poly[(imax + 3) % 4], poly[imax]
        p_l = ((float(s1a[0]) + float(s1b[0])) / 2.0, (float(s1a[1]) + float(s1b[1])) / 2.0)
        p_r = ((float(s2a[0]) + float(s2b[0])) / 2.0, (float(s2a[1]) + float(s2b[1])) / 2.0)
        return [(p_l[0] + (p_r[0] - p_l[0]) * f, p_l[1] + (p_r[1] - p_l[1]) * f) for f in (0.2, 0.5, 0.8)]
    return [(qx0 + (qx1 - qx0) * f, qy0 + (qy1 - qy0) * f) for f in (0.2, 0.5, 0.8)]


def _shallow_angled_db_pairs(dbpolys: list[dict], blocks: list[dict]) -> list[dict]:
    """v2.9.6 (4F.1): wykrywa pary sasiednich rownoleglych podpisow DBNet pod lekkim skosem (3.5°..10°),
    gdy co najmniej jeden wiersz pary zgubil sie w poziomym detektorze pikselowym (hits < 2), np.
    'A mysterious knight!' (-5.0°) nad 'A day of reckoning!' (-4.0°) na cover_comics_mix.jpg."""
    if not dbpolys:
        return []
    taken = [b["box"] for b in blocks if not (b.get("vertical") or b.get("angled"))]
    cands = []
    for q in dbpolys:
        a = float(q.get("angle", 0.0))
        aa = abs(a)
        if not (3.5 <= aa <= 10.0):
            continue
        qx0, qy0, qx1, qy1 = q["box"]
        qw = max(1, qx1 - qx0)
        qh = max(1.0, float(q.get("h") or (qy1 - qy0)))
        if max(qw, qy1 - qy0) < 35 or qw < 3.5 * qh:
            continue
        pts = _poly_midline_pts(q)
        hits = sum(any(t[0] - 2 <= x <= t[2] + 2 and t[1] - 2 <= y <= t[3] + 2 for t in taken) for x, y in pts)
        cands.append((q, a, qw, qh, (qy0 + qy1) / 2.0, hits))
    chosen: dict[int, dict] = {}
    for i in range(len(cands)):
        q1, a1, w1, h1, cy1, hits1 = cands[i]
        for j in range(i + 1, len(cands)):
            q2, a2, w2, h2, cy2, hits2 = cands[j]
            if abs(a1 - a2) > 5.5 or max(h1, h2) > 1.55 * min(h1, h2):
                continue
            ov_x = min(q1["box"][2], q2["box"][2]) - max(q1["box"][0], q2["box"][0])
            if ov_x < 0.55 * min(w1, w2):
                continue
            dcy = abs(cy1 - cy2)
            h_ref = max(h1, h2)
            if not (0.50 * h_ref <= dcy <= 1.45 * h_ref):
                continue
            # oba wiersze pokryte w pelni przez poziome bloki (np. arabski skan strona_ar) -> zostaja poziome
            if hits1 >= 2 and hits2 >= 2:
                continue
            chosen[id(q1)] = q1
            chosen[id(q2)] = q2
    return list(chosen.values())


def _hybrid_add_blocks(blocks: list[dict], dbpolys: list[dict], ink: np.ndarray,
                       arr: np.ndarray, W: int, H: int) -> list[dict]:
    """v2.6.0 (a): poziomy wielokąt DBNet (w>=14, h>=8) w miejscu bez pokrycia pikselowego
    (_inter < 0.15*area) → nowy blok poziomy (box dociągnięty do lokalnej maski kontrastu)."""
    shallow_ids = {id(q) for q in _shallow_angled_db_pairs(dbpolys, blocks)}
    horiz = [q for q in dbpolys if abs(q["angle"]) <= 10.0 and id(q) not in shallow_ids]
    if not horiz:
        return blocks
    gray = np.asarray(_PIL_from_arr(arr).convert("L"))
    added = []
    for q in horiz:
        qx0, qy0, qx1, qy1 = q["box"]
        w, h = qx1 - qx0, qy1 - qy0
        if w < 14 or h < 8:
            continue
        qarea = max(1, w * h)
        # dociągnij box do lokalnej maski kontrastu względem tła pierścienia
        ring = 4
        X0, Y0 = max(0, qx0 - ring), max(0, qy0 - ring)
        X1, Y1 = min(W, qx1 + ring), min(H, qy1 + ring)
        sel = np.ones((Y1 - Y0, X1 - X0), bool)
        sel[qy0 - Y0:qy1 - Y0, qx0 - X0:qx1 - X0] = False
        ring_px = gray[Y0:Y1, X0:X1][sel]
        inner = gray[qy0:qy1, qx0:qx1]
        if ring_px.size == 0 or inner.size == 0:
            continue
        bg = float(np.median(ring_px))
        # v2.8.0: kontrast liczony z percentyli skrajnych (10/90), a nie z mediany (w ramce dominuje tło)
        dark_c = bg - float(np.percentile(inner, 10))
        light_c = float(np.percentile(inner, 90)) - bg
        if max(dark_c, light_c) < 25:
            continue  # brak kontrastu — to nie tekst
        is_dark = bool(bg < 128 and light_c >= max(45.0, dark_c))
        # v2.7.7 (A2) + v2.9.6 (4F.2): dzielnik min(qarea, barea) chroni przed duplikatami wewnatrz akapitu,
        #   ale na ciemnym tle (is_dark, np. bruk pod 'Illustrated by Alicia Reyes') 1-2-nasienny ciemny
        #   mikro-szum (< 10% pola q, dark=False) nie moze zablokowac jasnego napisu DBNet.
        def _is_cov(b: dict) -> bool:
            ba = max(1, (b["box"][2] - b["box"][0]) * (b["box"][3] - b["box"][1]))
            if is_dark and not b.get("dark") and ba < 0.10 * qarea:
                ms = max((l.get("n_seeds", 0) for l in b.get("lines", [])), default=0)
                if ms <= 2:
                    return _inter(q["box"], b["box"]) >= 0.15 * qarea
            return _inter(q["box"], b["box"]) >= 0.15 * min(qarea, ba)

        if any(_is_cov(b) for b in blocks):
            continue
        sub = (inner.astype(np.float32) - bg > 35.0) if is_dark else ink[qy0:qy1, qx0:qx1]
        if sub.any():
            ys, xs = np.where(sub)
            bx0, bx1 = qx0 + int(xs.min()), qx0 + int(xs.max()) + 1
            by0, by1 = qy0 + int(ys.min()), qy0 + int(ys.max()) + 1
            n_px = max(1, int(sub.sum()))
        else:
            bx0, by0, bx1, by1, n_px = max(0, qx0), max(0, qy0), min(W, qx1), min(H, qy1), 1
            if bx1 <= bx0 or by1 <= by0:
                continue
        # v2.6.0: syntetyczny 'comps' — downstream (reading_fits, _split_bullet_cols, block_align,
        #         calibrate_size) zakłada, że linia MA jakiekolwiek komponenty.
        lh_ = max(1, by1 - by0)
        comp = {"x0": bx0, "y0": by0, "x1": bx1, "y1": by1, "h": lh_, "w": max(1, bx1 - bx0), "n": n_px}
        line = {"box": [bx0, by0, bx1, by1], "comps": [comp], "h": lh_,
                "rotated": False, "n_seeds": 1, "dark": is_dark,
                "n_chars": max(1, int(round((bx1 - bx0) / max(1.0, 0.75 * lh_))))}
        added.append({"box": [bx0, by0, bx1, by1], "lines": [line], "single_glyph": False,
                      "dark": is_dark, "dbnet": True})
    if added:
        blocks = blocks + added
        blocks.sort(key=lambda b: (b["box"][1], b["box"][0]))
    return blocks



def _hybrid_filter_empty(blocks: list[dict], dbpolys: list[dict], arr: np.ndarray,
                         ink: np.ndarray, W: int, H: int) -> list[dict]:
    """v2.6.0 (b): poziomy blok pikselowy bez żadnego pokrycia DBNet (_inter == 0) zachowuj tylko jako
    wyraźną etykietę schematu/tabeli (jednolite tło bg_close>=0.80 i >=2 nasion w linii); odrzucaj na
    niejednorodnym tle rysunku/okładki (bg_close<0.80 bez potwierdzenia DBNet). Zmniejsza dziesiątki
    pustych ramek 'brak tekstu' na okładkach bez utraty drobnych etykiet w chemia/przetrwanie."""
    if not dbpolys:
        return blocks
    out = []
    for b in blocks:
        if b.get("vertical") or b.get("angled") or b.get("dbnet"):
            out.append(b)
            continue
        bx0, by0, bx1, by1 = b["box"]
        barea = max(1, (bx1 - bx0) * (by1 - by0))
        hit = any(_inter(b["box"], q["box"]) > 0 for q in dbpolys)
        if hit:
            out.append(b)
            continue
        # Brak potwierdzenia DBNet — decyduj po tle i nasionach.
        # v2.6.0b: reguła BEZPIECZNA — blok na JEDNOROLNYM tle (bg_close >= 0.80) zawsze zostaje
        #          (to typowa drobna etykieta schematu w chemia/przetrwanie, nawet 1-nasiennna);
        #          odrzucamy WYŁĄCZNIE bloki leżące na niejednorodnym tle rysunku/okładki.
        # v2.7.0 (1b): NAPRAWA 'Drop of oil' / 'Ionic end' (chemia/strona_008_img_3.png).
        #   v2.6.0 wołał background_of(..., dark=False) i odrzucał wszystko poniżej 0.80, przez co
        #   wycinał napis leżący na żółtej kropli z PŁYNNYM GRADIENTEM (bg_close ~0.5-0.7, ale tło
        #   gładkie — to nie rysunek, tylko cieniowana bryła). Teraz:
        #     * tło liczone z uwzględnieniem ciemności bloku (jasny tekst na ciemnej szarfie),
        #     * blok ZAWSZE zostaje na tle gradientowym (is_gradient_bg), a dla dużych tytułów
        #       z allow_soft=True (miękkie tło okładek),
        #     * odrzucamy tylko tło FAKTYCZNIE niejednolite (duże odchylenia krawędzi), które i tak
        #       dostałoby status 'tło niejednolite'.
        frame = frame_of(b, W, H, others=[o for o in blocks if o is not b])
        is_dark = bool(b.get("dark") or any(l.get("dark") for l in b.get("lines", [])))
        big_title = max((l.get("h", 0) for l in b.get("lines", [])), default=0) >= 36
        try:
            _bg, bg_close = background_of(arr, ink, frame, dark=is_dark)
        except Exception:
            bg_close = 0.0
        n_seeds = max((l.get("n_seeds", 0) for l in b["lines"]), default=0)
        grad = False
        try:
            grad = is_gradient_bg(arr, ink, frame, allow_soft=big_title)
        except Exception:
            grad = False
        if bg_close >= 0.75 or grad:
            out.append(b)  # jednolite tło LUB gładki gradient — to etykieta, nie rysunek
        elif bg_close >= 0.58 and n_seeds >= 2:
            out.append(b)  # borderline, ale wielonasiennna — nie ryzykuj utraty napisu
        # inaczej: niejednorodne tło rysunku/okładki bez potwierdzenia DBNet → odrzuć (pusta ramka)
    return out



def _polys_overlap(poly_a: list, poly_b: list, shrink: float = 0.12) -> bool:
    """v2.7.7 (A3b): test przeciecia dwoch wypuklych wielokatow (SAT) z lekkim zmniejszeniem ku srodkowi.

    Pozwala odroznic dwie sasiednie rownolegle skosne linie (np. 'Avogadro's' + 'number' na strona_003
    albo 'New' + 'Edition' na cover_banking), ktorych AABB na siebie nachodza, od prawdziwego duplikatu.
    """
    if not poly_a or not poly_b or len(poly_a) < 3 or len(poly_b) < 3:
        return True
    def _sc(pts):
        cx = sum(float(p[0]) for p in pts) / len(pts)
        cy = sum(float(p[1]) for p in pts) / len(pts)
        f = 1.0 - shrink
        return [(cx + (float(p[0]) - cx) * f, cy + (float(p[1]) - cy) * f) for p in pts]
    a, b = _sc(poly_a), _sc(poly_b)
    for poly in (a, b):
        n = len(poly)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            ax, ay = -(y1 - y0), (x1 - x0)
            if ax == 0.0 and ay == 0.0:
                continue
            pa = [p[0] * ax + p[1] * ay for p in a]
            pb = [p[0] * ax + p[1] * ay for p in b]
            if max(pa) < min(pb) or max(pb) < min(pa):
                return False
    return True


def _angle_diff_180(a1: float, a2: float) -> float:
    """v2.7.7 (A3b): najmniejszy kat miedzy dwiema prostymi (w stopniach, 0..90)."""
    d = abs((float(a1) - float(a2)) % 180.0)
    return min(d, 180.0 - d)


def _hybrid_drop_angled_slices(blocks: list[dict], dbpolys: list[dict]) -> list[dict]:
    """v2.7.7 (A3): usuwa poziome skrawki pikselowe bedace poprzecznym pocieciem skosnego napisu DBNet.

    Przyklad: na strona_003_img_2.png detektor pikselowy tnie skosne 'Avogadro's number' na 5 malych
    poziomych ramek ('number', 'of per'), ktore potem blokuja _hybrid_angled/detect_angled; analogicznie
    'New Edi' na czerwonej skosnej szarfie cover_banking_en.png.
    Bezpiecznik: blok poziomy potwierdzony przez JAKIKOLWIEK poziomy wielokat DBNet nigdy nie jest usuwany.
    """
    if not dbpolys:
        return blocks
    shallow_db = _shallow_angled_db_pairs(dbpolys, blocks)
    shallow_ids = {id(q) for q in shallow_db}
    horiz_db = [q for q in dbpolys if abs(q["angle"]) <= 12.0 and id(q) not in shallow_ids]
    angled_db = list(shallow_db)
    for q in dbpolys:
        if id(q) in shallow_ids:
            continue
        aa = abs(q["angle"])
        if not ((15.0 <= aa <= 75.0) or (105.0 <= aa <= 165.0)):
            continue
        qx0, qy0, qx1, qy1 = q["box"]
        if max(qx1 - qx0, qy1 - qy0) < 35:
            continue
        qarea = max(1, (qx1 - qx0) * (qy1 - qy0))
        if any(_inter(q["box"], hq["box"]) >= 0.40 * min(qarea, max(1, (hq["box"][2] - hq["box"][0]) * (hq["box"][3] - hq["box"][1])))
               for hq in horiz_db):
            continue
        angled_db.append(q)
    if not angled_db:
        return blocks
    out: list[dict] = []
    for b in blocks:
        if b.get("vertical") or b.get("angled") or b.get("dbnet"):
            out.append(b)
            continue
        bx0, by0, bx1, by1 = b["box"]
        bw, bh = max(1, bx1 - bx0), max(1, by1 - by0)
        barea = bw * bh
        # jesli poziomy wielokat DBNet potwierdza ten blok -> to prawdziwy napis poziomy
        if any(_inter(b["box"], hq["box"]) >= 0.25 * barea for hq in horiz_db):
            out.append(b)
            continue
        if shallow_db and any(_inter(b["box"], sq["box"]) >= 0.65 * barea for sq in shallow_db):
            continue  # v2.9.6 (4F.1): pojedyncza linia z pary skosnej 3.5..10° przechodzi do _hybrid_angled
        max_seeds = max((l.get("n_seeds", 0) for l in b.get("lines", [])), default=0)
        if bw < 4.5 * bh or max_seeds <= 5:
            if any(_inter(b["box"], aq["box"]) >= 0.45 * barea for aq in angled_db):
                continue  # poziomy skrawek wewnatrz skosnego wielokata DBNet -> oddajemy skosnemu detektorowi
        out.append(b)
    return out


def _hybrid_angled(dbpolys: list[dict], blocks: list[dict], vblocks: list[dict],
                   img: Image.Image, W: int, H: int,
                   shallow_db: list[dict] | None = None) -> list[dict]:
    """v2.6.0 (c): skośne wielokąty DBNet (10<|angle|<80 lub pary 3.5..10° z 4F.1), niekolidujące z
    _solid_taken(blocks+vblocks) → kandydaci ablocks (z rbox w układzie obróconym o angle)."""
    taken = _solid_taken(blocks + vblocks)
    shallow_ids = {id(q) for q in (shallow_db if shallow_db is not None else _shallow_angled_db_pairs(dbpolys, blocks))}
    out = []
    dummy_1bit = Image.new("1", (W, H)) if dbpolys else None
    for q in dbpolys:
        a = q["angle"]
        aa = abs(a)
        is_shallow = id(q) in shallow_ids
        if not ((10.0 < aa < 80.0) or is_shallow):
            continue
        qx0, qy0, qx1, qy1 = q["box"]
        qarea = max(1, (qx1 - qx0) * (qy1 - qy0))
        poly = q["poly"]
        pts = _poly_midline_pts(q)
        hits = sum(any(t[0] - 4 <= x <= t[2] + 4 and t[1] - 4 <= y <= t[3] + 4 for t in taken) for x, y in pts)
        max_inter = 0.55 if is_shallow else 0.35
        if hits >= 2 or any(_inter(q["box"], t) > max_inter * qarea for t in taken):
            continue
        # rbox w układzie obróconym o angle (1-bitowy wzorzec daje identyczne Wr,Hr jak PIL bez obrotu pełnego RGB)
        ang = a % 360
        Wr, Hr = dummy_1bit.rotate(ang, expand=True).size
        us, vs = [], []
        for (px, py) in poly:
            u, v = _rot_map_inv(float(px), float(py), ang, W, H, Wr, Hr)
            us.append(u); vs.append(v)
        rbox = [int(max(0, min(us))), int(max(0, min(vs))), int(min(Wr, max(us))), int(min(Hr, max(vs)))]
        rw, rh = rbox[2] - rbox[0], rbox[3] - rbox[1]
        if rw < 8 or rh < 6:
            continue
        n_chars = max(1, int(round(rw / max(1.0, 0.75 * rh))))
        # v2.8.0: h = grubość wyprostowanego wiersza (rh), a nie wysokość całego AABB obróconego napisu
        line = {"box": q["box"], "h": rh, "comps": [], "glyphs": [], "n_seeds": 1,
                "n_chars": n_chars, "rotated": False}
        out.append({"box": q["box"], "lines": [line], "single_glyph": False, "angled": True,
                    "angle": a, "rbox": rbox, "poly": [(float(p[0]), float(p[1])) for p in poly],
                    "rsize": (Wr, Hr), "dark": False, "dbnet": True})
    return out



def _PIL_from_arr(arr: np.ndarray) -> Image.Image:
    return Image.fromarray(arr.astype(np.uint8))



def detect_angled(img: Image.Image, blocks: list[dict], step: int = 15) -> list[dict]:
    """v2.3 / v2.4.3: koło 360° — napisy pod kątem 15…165° (bez 90°, ten robi detect_vertical).

    v2.6.0 (c): OPTYMALIZACJA SKALI — gdy max(W, H) > 1000, cały 11-kątowy skan obrotów wykonujemy na
    obrazie pomniejszonym do max_side = 1000 (BILINEAR), a znalezione poly/box/rbox/rsize/h
    przeskalowujemy z powrotem mnożnikiem 1/scale. Wycinki do OCR w process_image i tak wycinane są
    z pełnej rozdzielczości oryginału (img / inv), więc precyzja odczytu się nie zmienia."""
    W, H = img.size
    # v2.7.0 (1c): prog 1450 zamiast 1000 — schematy podręcznikowe (1300x796) sa skanowane
    #   w pelni 1:1 (koniec z uciekajaca koncowka 'number V O'), a wielkie okladki i skany
    #   (> 1450 px, np. 2125x2750) nadal korzystaja z szybkiego skanu do max_side = 1200.
    if max(W, H) > 1450:
        scale = 1200.0 / float(max(W, H))
        work = img.resize((max(1, int(round(W * scale))), max(1, int(round(H * scale)))),
                          Image.Resampling.BILINEAR)
    else:
        scale, work = 1.0, img
    wW, wH = work.size
    bgc = tuple(int(v) for v in np.median(np.asarray(work).reshape(-1, 3), axis=0))
    # v2.6.0: 'taken' i max_thick w układzie POMNIEJSZONYM (skan dzieje się w tych współrzędnych)
    taken = [[t[0] * scale, t[1] * scale, t[2] * scale, t[3] * scale]
             for t in _solid_taken(blocks)]  # v2.5.0 (3a): tylko pewne bloki
    hs = sorted(l["box"][3] - l["box"][1] for b in blocks for l in b["lines"])
    max_thick = (max(4.0 * hs[len(hs) // 2], 80) if hs else 80) * scale
    cands = []
    for a in range(step, 180, step):
        if a == 90:
            continue
        rimg = work.rotate(a, expand=True, fillcolor=bgc)
        Wr, Hr = rimg.size
        rl = _detect_lines_with_dark(rimg)
        for l in rl:
            if l["rotated"]:
                continue
            n_chars = sum(max(1, int(round(c["w"] / max(1.0, 0.75 * c["h"])))) for c in l["comps"] if c["h"] >= 5)
            u0, v0, u1, v1 = l["box"]
            min_s = 3 if l.get("dark") else 4
            if l["n_seeds"] < min_s or n_chars < min_s or (v1 - v0) > max_thick or (u1 - u0) < 1.8 * (v1 - v0):
                continue
            poly = _poly_of(l["box"], a, wW, wH, Wr, Hr)
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            box = [int(max(0, min(xs))), int(max(0, min(ys))), int(min(wW, max(xs))), int(min(wH, max(ys)))]
            # v2.4.2: hits >= 4 i próg od r_area wpuszcza Avogadro's/number, ale nadal wycina duplikaty poziomych linii
            p_l = ((poly[0][0] + poly[3][0]) / 2, (poly[0][1] + poly[3][1]) / 2)
            p_r = ((poly[1][0] + poly[2][0]) / 2, (poly[1][1] + poly[2][1]) / 2)
            pts = [(p_l[0] + (p_r[0] - p_l[0]) * f, p_l[1] + (p_r[1] - p_l[1]) * f) for f in (0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9)]
            hits = sum(any(t[0] - 4 <= x <= t[2] + 4 and t[1] - 4 <= y <= t[3] + 4 for t in taken) for x, y in pts)
            r_area = max(1, (u1 - u0) * (v1 - v0))
            if hits >= 4 or any(_inter(box, t) > 0.35 * r_area for t in taken):
                continue
            # v2.6.0 (c): PRZESKALOWANIE Z POWROTEM do pełnej rozdzielczości (1/scale).
            #   box/poly  → układ oryginału (img),  rbox/rsize → układ obróconego oryginału.
            #   PO przeskalowaniu TWARDY clamp do [0,W]x[0,H] — inaczej box wychodzi poza obraz i
            #   frame_of/background_of dostają ujemny wymiar (ValueError: negative dimensions).
            inv_s = 1.0 / scale
            if scale != 1.0:
                box = [int(round(box[0] * inv_s)), int(round(box[1] * inv_s)),
                       int(round(box[2] * inv_s)), int(round(box[3] * inv_s))]
                box = [max(0, min(box[0], W)), max(0, min(box[1], H)),
                       max(0, min(box[2], W)), max(0, min(box[3], H))]
                if box[2] <= box[0] or box[3] <= box[1]:
                    continue  # zdegenerowany po clampie — pomiń
                poly = [(max(0.0, min(px * inv_s, float(W))), max(0.0, min(py * inv_s, float(H))))
                        for (px, py) in poly]
                Wr, Hr = int(round(Wr * inv_s)), int(round(Hr * inv_s))
                # rbox (l["box"]) = box w układzie obróconym — clamp do [0,Wr]x[0,Hr], żeby h było
                # zawsze dodatnie i crop w process_image nie wychodził poza obrócony obraz.
                l["box"] = [max(0, min(int(round(l["box"][0] * inv_s)), Wr)),
                            max(0, min(int(round(l["box"][1] * inv_s)), Hr)),
                            max(0, min(int(round(l["box"][2] * inv_s)), Wr)),
                            max(0, min(int(round(l["box"][3] * inv_s)), Hr))]
                if l["box"][2] <= l["box"][0] or l["box"][3] <= l["box"][1]:
                    continue  # zdegenerowany rbox — pomiń
            # h = grubość wiersza = wysokość rbox (zawsze spójna po ewentualnym przeskalowaniu)
            cands.append({"angle": a, "rbox": l["box"], "poly": poly, "box": box, "n_chars": n_chars,
                          "n_seeds": l["n_seeds"], "rsize": (Wr, Hr), "h": l["box"][3] - l["box"][1],
                          "dark": bool(l.get("dark"))})
    # ten sam napis widać pod sąsiednimi kątami — zostaje wariant z największą liczbą znaków (limit 12 na obrazek)
    cands.sort(key=lambda c: (-c["n_seeds"], -c["n_chars"]))
    out = []
    for c in cands:
        cx, cy = (c["box"][0] + c["box"][2]) / 2, (c["box"][1] + c["box"][3]) / 2
        dup = False
        for o in out:
            # v2.7.7 (A3b): dwie sasiednie rownolegle skosne linie (np. Avogadro's / number, New / Edition)
            # maja wspolne AABB, ale rozlaczne wielokaty (poly) — przy zblizonym kacie rozstrzyga SAT.
            if _angle_diff_180(c["angle"], o["angle"]) <= 15.0 and c.get("poly") and o.get("poly"):
                if _polys_overlap(c["poly"], o["poly"]):
                    dup = True
                    break
                continue
            if (abs(cx - (o["box"][0] + o["box"][2]) / 2) < 0.5 * (o["box"][2] - o["box"][0]) and
                    abs(cy - (o["box"][1] + o["box"][3]) / 2) < 0.5 * (o["box"][3] - o["box"][1])):
                dup = True
                break
            if _inter(c["box"], o["box"]) > 0.3 * min(max(1, (c["box"][2] - c["box"][0]) * (c["box"][3] - c["box"][1])),
                                                      max(1, (o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1]))):
                dup = True
                break
        if dup:
            continue
        line = {"box": c["box"], "h": c["h"], "comps": [], "glyphs": [], "n_seeds": c["n_seeds"],
                "n_chars": c["n_chars"], "rotated": False}
        out.append({"box": c["box"], "lines": [line], "single_glyph": False, "angled": True,
                    "angle": c["angle"], "rbox": c["rbox"], "poly": c["poly"], "rsize": c["rsize"],
                    "dark": c["dark"]})
        if len(out) >= 12:
            break
    return out



def detect_vertical(img: Image.Image, blocks: list[dict]) -> list[dict]:
    """Obrazek obrócony o 90° w prawo: pionowy napis staje się zwykłą poziomą linią i wykrywa się tak samo.
    Bierzemy linie z ≥ 3 literami, wyraźnie pionowe w oryginale i nienachodzące na wykryte napisy poziome."""
    W, H = img.size
    rlines = _detect_lines_with_dark(img.transpose(Image.Transpose.ROTATE_270))
    taken = [b["box"] for b in blocks]
    hs = sorted(l["box"][3] - l["box"][1] for b in blocks for l in b["lines"])
    # pionowy napis nie jest wyraźnie grubszy niż zwykłe napisy obrazka
    max_thick = max(2.5 * hs[len(hs) // 2], 1.5 * hs[-1], 30) if hs else 40
    out = []
    for l in rlines:
        if l["rotated"]:
            continue
        n_chars = sum(max(1, int(round(c["w"] / max(1.0, 0.75 * c["h"])))) for c in l["comps"] if c["h"] >= 5)
        if n_chars < 3:
            continue
        u0, v0, u1, v1 = l["box"]
        box = [v0, H - u1, v1, H - u0]  # współrzędne z obrazka obróconego → oryginał
        bw, bh = box[2] - box[0], box[3] - box[1]
        if bh < 1.5 * bw or bw > max_thick or n_chars < 4 or l["n_seeds"] < 3:
            continue
        if any(_inter(box, t) > 0.3 * bw * bh for t in taken) or any(_inter(box, o["box"]) > 0 for o in out):
            continue
        glyphs = sorted(([c["y0"], H - c["x1"], c["y1"], H - c["x0"]] for c in l["comps"] if c["h"] >= 3),
                        key=lambda g: g[1])
        line = {"box": box, "h": bw, "comps": [], "glyphs": glyphs, "n_seeds": l["n_seeds"], "n_chars": n_chars,
                "rotated": False}
        out.append({"box": box, "lines": [line], "single_glyph": False, "vertical": True, "dark": bool(l.get("dark"))})
    return out



def vertical_variants(img: Image.Image, b: dict) -> list[Image.Image]:
    """Trzy warianty do odczytu: obrót w prawo, obrót w lewo, litery wycięte i ułożone obok siebie."""
    W, H = img.size
    x0, y0, x1, y1 = b["box"]
    p = max(3, int(0.3 * (x1 - x0)))
    c = img.crop((max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p)))
    corners = [c.getpixel((0, 0)), c.getpixel((c.width - 1, 0)), c.getpixel((0, c.height - 1))]
    bg = tuple(int(np.median([k[i] for k in corners])) for i in range(3))
    glyphs = b["lines"][0]["glyphs"]
    gh = max((g[3] - g[1]) for g in glyphs) if glyphs else 10
    gap = max(2, int(0.3 * gh))
    total = sum(g[2] - g[0] + 2 for g in glyphs) + gap * (len(glyphs) + 1)
    stack = Image.new("RGB", (max(4, total), gh + 2 * gap), bg)
    x = gap
    for g in glyphs:
        piece = img.crop((max(0, g[0] - 1), max(0, g[1] - 1), min(W, g[2] + 1), min(H, g[3] + 1)))
        stack.paste(piece, (x, gap + gh - piece.height + 1))
        x += piece.width + gap
    return [c.transpose(Image.Transpose.ROTATE_270), c.transpose(Image.Transpose.ROTATE_90), stack]




def _vertical_dir_mismatch(raw_t: str, norm_t: str, mode: str, glyphs: list) -> float:
    """v2.11.2 (7F): kara orientacji (0.0 lub 2.5) rozstrzygająca `cw` vs `ccw`, gdy VLM odczytał również
    wycinek obrócony o 180° do góry nogami. Sprawdza położenie kropki końcowej i przerw międzywyrazowych."""
    if mode not in ("cw", "ccw") or len(glyphs) < 6:
        return 0.0
    y_top = float(glyphs[0][1])
    y_bot = float(glyphs[-1][3])
    span = y_bot - y_top
    if span < 40.0:
        return 0.0
    hs = [float(g[3] - g[1]) for g in glyphs]
    med_h = float(np.median(hs)) if hs else 10.0

    penalty = 0.0
    # 1. Jeśli surowy odczyt kończy się kropką '.', na końcu napisu stoi drobny glif kropki (u góry dla cw, u dołu dla ccw)
    if (raw_t or "").strip().endswith("."):
        first_h, last_h = hs[0], hs[-1]
        if mode == "cw" and last_h < 0.55 * first_h and last_h <= 0.65 * med_h:
            penalty += 1.5
        elif mode == "ccw" and first_h < 0.55 * last_h and first_h <= 0.65 * med_h:
            penalty += 1.5

    # 2. Dopasowanie pozycji spacji międzywyrazowych do rzeczywistych przerw między glifami wzdłuż osi Y
    words = [w for w in (norm_t or "").split() if w]
    if len(words) >= 2:
        total_c = sum(len(w) for w in words) + (len(words) - 1)
        gaps_y: list[tuple[float, float]] = []
        for i in range(len(glyphs) - 1):
            g_end = float(glyphs[i][3])
            g_nxt = float(glyphs[i + 1][1])
            if g_nxt - g_end >= 1.0:
                gaps_y.append(((g_end + g_nxt) / 2.0, g_nxt - g_end))
        if gaps_y and total_c >= 6:
            cum = 0
            miss_dist = 0.0
            for w in words[:-1]:
                cum += len(w)
                frac = (cum + 0.5) / float(total_c)
                cum += 1
                expected_y = (y_bot - frac * span) if mode == "cw" else (y_top + frac * span)
                # odległość do najbliższej wyraźnej przerwy między glifami (znormalizowana przez span)
                best_d = min(abs(gy - expected_y) / max(1.0, gw) for gy, gw in gaps_y)
                miss_dist += best_d / max(1.0, span)
            penalty += min(2.5, miss_dist * 4.0)
    return penalty


def pick_vertical_reading(texts: list[str], glyphs: list, log=None, box: list | None = None,
                          n_chars: int | None = None) -> tuple[str, str]:
    """Wybór wariantu: odczyt musi wyglądać na słowa; potem wygrywa najmniejsza różnica liczby znaków względem
    wykrytych liter + zgodność z kształtem liter (litery jedna pod drugą: równa wysokość, różna szerokość;
    tekst obrócony: odwrotnie). Remis: obrót w prawo, w lewo, litery obok siebie.

    v2.11.2 (7F): dla napisów obróconych (`cw`/`ccw`) sąsiednie litery szeryfowe często sklejają się w `ink_mask`
    (np. 52 znaki `Pythagoras-Kepler School...` tworzą `n=30` składowych przy `n_rot=46`), dlatego `cw`/`ccw`
    sprawdza `plausible_text` zarówno względem `n` (liczba glifów), jak i `n_rot` (liczba znaków z wymiarów glifów)."""
    n = len(glyphs)
    hv = wv = 0.0
    gap = 0.5
    if n >= 2:
        hs = np.array([g[3] - g[1] for g in glyphs], float)
        ws = np.array([g[2] - g[0] for g in glyphs], float)
        hv, wv = float(hs.std() / max(1.0, hs.mean())), float(ws.std() / max(1.0, ws.mean()))
        gap = float(np.median([glyphs[i + 1][1] - glyphs[i][3] for i in range(n - 1)])) / max(1.0, float(np.median(hs)))

    if n_chars is not None and int(n_chars) > 0:
        n_rot = int(n_chars)
    elif glyphs:
        n_rot = sum(
            max(1, int(round((g[3] - g[1]) / max(1.0, 0.75 * max(1, g[2] - g[0])))))
            for g in glyphs if (g[2] - g[0]) >= 3
        )
    else:
        n_rot = n
    n_rot = max(n, n_rot)

    looks_stack = hv < 0.8 * wv
    # v2.2 + v2.11.2 (7F): w długim napisie obróconym (>= 12 glifów, równa grubość wiersza wv <= 0.35, ciasny odstęp
    # gap <= 0.25) sklejone pary/trójki liter podnoszą hv powyżej 0.9 -> dopuszczamy hv <= 1.25.
    rot_hv_max = 1.25 if (n >= 12 and wv <= 0.35 and gap <= 0.25) else 0.9
    allow = {
        "stack": hv < 0.2 and gap >= 0.3,
        "cw": gap <= 0.35 and hv <= rot_hv_max,
        "ccw": gap <= 0.35 and hv <= rot_hv_max,
    }
    best, mode, bs = "", "", 1e9
    reasons: list[str] = []
    norm_cw = normalize_ocr(texts[0]) if len(texts) > 0 else ""
    norm_ccw = normalize_ocr(texts[1]) if len(texts) > 1 else ""
    both_rot_similar = bool(
        norm_cw and norm_ccw
        and difflib.SequenceMatcher(None, norm_cw.lower(), norm_ccw.lower()).ratio() >= 0.65
    )

    for order, (raw_t, m) in enumerate(zip(texts, ("cw", "ccw", "stack"))):
        t = normalize_ocr(raw_t)
        if not allow[m]:
            reasons.append(f"{m}: odrzucony przez kształt (allow[{m}]=False: hv={hv:.3f}, wv={wv:.3f}, gap={gap:.3f})")
            continue
        expected_ns = (n,) if m == "stack" else ((n, n_rot) if n_rot != n else (n,))
        no_sp = len(t.replace(" ", ""))
        valid_ns = [en for en in expected_ns if plausible_text(t, en)]
        if not valid_ns:
            en_best = min(expected_ns, key=lambda en: abs(no_sp - en))
            reasons.append(
                f"{m}: odrzucony przez plausible_text (len_nosp={no_sp} vs n={n}/n_rot={n_rot}, "
                f"diff={abs(no_sp - en_best)}, max_diff={max(2, int(0.35 * en_best))}, norm={t!r})"
            )
            continue
        n_ref = min(valid_ns, key=lambda en: abs(no_sp - en))
        dir_pen = _vertical_dir_mismatch(raw_t, t, m, glyphs) if (both_rot_similar and m in ("cw", "ccw")) else 0.0
        # Gdy VLM odczytał ten sam tekst również do góry nogami (ccw), lekka preferencja standardowego cw (+0.6 dla ccw)
        upside_tie_pen = 0.6 if (both_rot_similar and m == "ccw") else 0.0
        sc = abs(no_sp - n_ref) + (0 if (m == "stack") == looks_stack else 1) + dir_pen + upside_tie_pen + 0.01 * order
        reasons.append(f"{m}: OK (n_ref={n_ref}, dir_pen={dir_pen:.2f}, sc={sc:.2f}, norm={t!r})")
        if sc < bs:
            best, mode, bs = t, m, sc
    if callable(log):
        raw_map = {m: (texts[i] if i < len(texts) else "") for i, m in enumerate(("cw", "ccw", "stack"))}
        log(
            f"      [vertical{(' ' + str(box)) if box else ''}] n={n}, n_rot={n_rot}, hv={hv:.3f}, wv={wv:.3f}, gap={gap:.3f} | "
            f"raw cw={raw_map['cw']!r}, ccw={raw_map['ccw']!r}, stack={raw_map['stack']!r} | "
            f"{'; '.join(reasons)} -> wybrane=({best!r}, {mode!r})"
        )
    return best, mode


def drop_horiz_shreds_in_vertical(hblocks: list[dict], vblocks: list[dict], pad: int = 3) -> list[dict]:
    """v2.11.2 (7F): usuwa poziome strzępy (np. 'S I', 'i', 'y' na strona_127) leżące w całości wewnątrz
    długiego bloku pionowego (`wysokość >= 3 * szerokość`), jeśli blok pionowy ma poprawny niepusty odczyt."""
    good_long_v: list[list[int]] = []
    for vb in (vblocks or []):
        if not vb.get("vertical"):
            continue
        vt = (vb.get("text") or ((vb.get("lines") or [{}])[0].get("text")) or "").strip()
        if not vt:
            continue
        vx0, vy0, vx1, vy1 = [int(v) for v in vb["box"]]
        vw, vh = max(1, vx1 - vx0), max(1, vy1 - vy0)
        if vh >= 3 * vw:
            good_long_v.append([vx0, vy0, vx1, vy1])
    if not good_long_v:
        return list(hblocks)

    kept: list[dict] = []
    for hb in hblocks:
        if hb.get("vertical") or hb.get("angled"):
            kept.append(hb)
            continue
        hx0, hy0, hx1, hy1 = [int(v) for v in hb["box"]]
        inside_v = any(
            hx0 >= vx0 - pad and hy0 >= vy0 - pad and hx1 <= vx1 + pad and hy1 <= vy1 + pad
            for vx0, vy0, vx1, vy1 in good_long_v
        )
        if inside_v:
            continue
        kept.append(hb)
    return kept



def _split_bullet_cols(l: dict) -> list[dict]:
    """v2.5.0 (3c): dwie kolumny wypunktowania sklejone w jedna linie (strona_064_img_1.png #8/#15 —
    osierocony 'split' 5 px + kolizja ramek). Gdy w tekście jest drugi znacznik punktu listy i linia ma
    >= 4 składowe, szukamy NAJWIEKSZEJ przerwy pomiedzy comps w srodkowym przedziale [0.25..0.75]
    szerokosci linii; przy przerwie >= 0.6*h roznij linie na dwie (L/R) z wlasnym tekstem i boxem.
    Zwraca [l] gdy warunku nie ma (sciezka dotychczasowa)."""
    txt = (l.get("text") or "").strip()
    if len(re.split(r"\s+(?=[•·▪●]\s)", txt)) < 2 or len(l.get("comps", [])) < 4:
        return [l]
    cs = sorted(l["comps"], key=lambda c: c["x0"])
    x0, y0, x1, y1 = l["box"]
    lw = max(1, x1 - x0)
    mid = [c for c in cs if 0.25 * lw <= (c["x0"] + c["x1"]) / 2 - x0 <= 0.75 * lw]
    if len(mid) < 2:
        return [l]
    best_gap, bi = 0, -1
    for i in range(len(mid) - 1):
        gap = mid[i + 1]["x0"] - mid[i]["x1"]
        if gap > best_gap:
            best_gap, bi = gap, i
    if best_gap < 0.6 * max(1, l["h"]):
        return [l]
    cut = (mid[bi]["x1"] + mid[bi + 1]["x0"]) / 2.0
    left = [c for c in cs if (c["x0"] + c["x1"]) / 2 < cut]
    right = [c for c in cs if (c["x0"] + c["x1"]) / 2 >= cut]
    if not left or not right:
        return [l]
    parts = re.split(r"\s+(?=[•·▪●]\s)", txt)
    half = len(parts) // 2
    out = []
    for grp, sub, side in ((left, parts[:half], "L"), (right, parts[half:], "R")):
        if not grp or not sub:
            continue
        nx0 = min(c["x0"] for c in grp); ny0 = min(c["y0"] for c in grp)
        nx1 = max(c["x1"] for c in grp); ny1 = max(c["y1"] for c in grp)
        nl = dict(l)
        hs_g = sorted(c["h"] for c in grp if c.get("h", 0) > 0)
        nl["box"] = [nx0, ny0, nx1, ny1]
        nl["comps"] = grp
        nl["n_seeds"] = len(grp)
        nl["h"] = hs_g[len(hs_g) // 2] if hs_g else max(1, ny1 - ny0)
        nl["n_chars"] = sum(max(1, int(round(c["w"] / max(1.0, 0.75 * c["h"])))) for c in grp if c.get("h", 0) >= 5)
        nl["text"] = " ".join(sub).strip()
        nl["_col"] = side
        out.append(nl)
    return out if len(out) == 2 else [l]



def split_hard_breaks(blocks: list[dict]) -> list[dict]:
    """Dwa osobne napisy jeden pod drugim („Trailing” / „Captive”, „ethanol” / „No conductivity”):
    linia zaczynająca się od słowa z wielkiej litery = nowy napis."""
    out = []
    for b in blocks:
        cur = []
        for l in b["lines"]:
            t = l.get("text", "")
            prev = cur[-1].get("text", "") if cur else ""
            short = len(t.strip()) <= 2 or len(prev.strip()) <= 2
            if cur and (_new_label(prev, t) or (not short and bool(no_translate_reason(t)) != bool(no_translate_reason(prev)))):
                out.append(cur); cur = []
            cur.append(l)
        out.append(cur)
    res = []
    for g in out:
        # v2.9.0: jesli w bloku wieloliniowym sa linie z tekstem, odrzuc puste linie rysunku/portretu
        #         (cover_banking_en: portret Karola I y=385..658 podpiety do tytulu y=680..1082).
        non_empty = [l for l in g if (l.get("text") or "").strip()]
        if non_empty:
            g = non_empty
        box = [min(l["box"][0] for l in g), min(l["box"][1] for l in g),
               max(l["box"][2] for l in g), max(l["box"][3] for l in g)]
        res.append({"box": box, "lines": g, "single_glyph": False})
    return res


def _is_fragment_of(small_b: dict, big_b: dict) -> bool:
    """v2.9.6 (4F.2): True gdy `small_b` lezy w obszarze dluzszego bloku `big_b`, a jego odczyt
    jest podciagiem literowym (np. 'a Reyes' w 'Illustrated by Alicia Reyes') lub podzbiorem slow."""
    ts = (small_b.get("text") or _join_lines([l.get("text", "") for l in small_b.get("lines", [])])).strip()
    tb = (big_b.get("text") or _join_lines([l.get("text", "") for l in big_b.get("lines", [])])).strip()
    if not ts or not tb:
        return False
    cs = "".join(ch for ch in _plain(ts).lower() if ch.isalnum())
    cb = "".join(ch for ch in _plain(tb).lower() if ch.isalnum())
    if len(cs) < 3 or len(cb) < len(cs) + 3:
        return False
    sx0, sy0, sx1, sy1 = small_b["box"]
    bx0, by0, bx1, by1 = big_b["box"]
    sw, sh = max(1, sx1 - sx0), max(1, sy1 - sy0)
    bw, bh = max(1, bx1 - bx0), max(1, by1 - by0)
    if sw > bw + 16:
        return False
    ov_x = min(sx1, bx1) - max(sx0, bx0)
    ov_y = min(sy1, by1) - max(sy0, by0)
    if ov_x < 0.65 * sw or ov_y < 0.50 * min(sh, bh):
        return False
    if _inter(small_b["box"], big_b["box"]) < 0.30 * min(sw * sh, sw * bh):
        return False
    if cs in cb:
        return True
    ws = [w for w in re.findall(r"[^\W_]+", _plain(ts).lower(), re.UNICODE) if len(w) >= 3]
    return bool(ws and any(len(w) >= 4 for w in ws) and all(w in cb for w in ws))


def drop_fragment_blocks(blocks: list[dict]) -> int:
    """v2.9.6 (4F.2): oznacza jako 'duplikat ramki' bloki bedace fragmentem wewnatrz dluzszej linii
    (np. skosny lub poziomy 'a Reyes' w obszarze 'Illustrated by Alicia Reyes'). Zwraca liczbe duplikatow."""
    marked = 0
    for i, sb in enumerate(blocks):
        if sb.get("status") in ("brak tekstu", "duplikat ramki"):
            continue
        for j, bb in enumerate(blocks):
            if i == j or bb.get("status") in ("brak tekstu", "duplikat ramki"):
                continue
            if _is_fragment_of(sb, bb):
                sb["status"] = "duplikat ramki"
                marked += 1
                break
    return marked


def _angled_upright_rbox(b: dict, ang: float, W_img: int, H_img: int, Wr: int, Hr: int) -> list[float]:
    """v2.9.6 (4F.1): rzut wielokata `poly` (lub rogow `box`) do wspolnego ukladu obroconego o `ang`."""
    poly = b.get("poly")
    if not poly or len(poly) < 3:
        x0, y0, x1, y1 = b["box"]
        poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    uvs = [_rot_map_inv(float(px), float(py), ang, W_img, H_img, Wr, Hr) for px, py in poly]
    us = [p[0] for p in uvs]
    vs = [p[1] for p in uvs]
    return [min(us), min(vs), max(us), max(vs)]


def group_adjacent_angled(ablocks: list[dict], W_img: int, H_img: int) -> list[list[dict]]:
    """v2.9.6 (4F.1): laczy sasiednie skosne linie o tym samym kacie czytania (<= 10°) w grupy
    tlumaczone i renderowane razem jako jeden blok (np. 'A mysterious knight!' + 'A day of reckoning!')."""
    cands = [
        b for b in ablocks
        if b.get("angled")
        and (b.get("text") or "").strip()
        and b.get("status", "do tłumaczenia") == "do tłumaczenia"
        and not no_translate_reason((b.get("text") or "").strip())
    ]
    if len(cands) < 2 or W_img <= 0 or H_img <= 0:
        return []
    dummy = Image.new("1", (max(1, int(W_img)), max(1, int(H_img))))
    rsize_cache: dict[int, tuple[int, int]] = {}

    def _rsize(ang: float) -> tuple[int, int]:
        key = int(round((ang % 360.0) * 10))
        if key not in rsize_cache:
            rsize_cache[key] = dummy.rotate(ang % 360.0, expand=True).size
        return rsize_cache[key]

    def _ang_diff_360(a1: float, a2: float) -> float:
        return abs(((float(a1) - float(a2) + 180.0) % 360.0) - 180.0)

    def _pair_ok(ba: dict, bb: dict) -> bool:
        bga, bgb = ba.get("bg"), bb.get("bg")
        if bga and bgb and len(bga) == 3 and len(bgb) == 3:
            if max(abs(int(ca) - int(cb)) for ca, cb in zip(bga, bgb)) > 65:
                return False
        elif bool(ba.get("dark")) != bool(bb.get("dark")):
            return False
        a1 = float(ba.get("angle", 0.0)) % 360.0
        a2 = float(bb.get("angle", 0.0)) % 360.0
        if _ang_diff_360(a1, a2) > 10.0:
            return False
        r1, r2 = math.radians(a1), math.radians(a2)
        ma = math.degrees(math.atan2(math.sin(r1) + math.sin(r2), math.cos(r1) + math.cos(r2))) % 360.0
        Wr, Hr = _rsize(ma)
        u0a, v0a, u1a, v1a = _angled_upright_rbox(ba, ma, W_img, H_img, Wr, Hr)
        u0b, v0b, u1b, v1b = _angled_upright_rbox(bb, ma, W_img, H_img, Wr, Hr)
        rwa, rha = max(1.0, u1a - u0a), max(1.0, v1a - v0a)
        rwb, rhb = max(1.0, u1b - u0b), max(1.0, v1b - v0b)
        if max(rha, rhb) > 1.65 * min(rha, rhb):
            return False
        if (min(u1a, u1b) - max(u0a, u0b)) < 0.35 * min(rwa, rwb):
            return False
        vca, vcb = (v0a + v1a) / 2.0, (v0b + v1b) / 2.0
        if abs(vca - vcb) < 0.35 * min(rha, rhb):
            return False
        gap_v = (v0b - v1a) if vca <= vcb else (v0a - v1b)
        return (-0.55 * min(rha, rhb)) <= gap_v <= (1.15 * max(rha, rhb))

    n = len(cands)
    parent = list(range(n))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        for j in range(i + 1, n):
            if _pair_ok(cands[i], cands[j]):
                ri, rj = _find(i), _find(j)
                if ri != rj:
                    parent[rj] = ri

    buckets: dict[int, list[dict]] = {}
    for i, b in enumerate(cands):
        buckets.setdefault(_find(i), []).append(b)

    groups: list[list[dict]] = []
    for grp in buckets.values():
        if len(grp) < 2:
            continue
        sx = sum(math.cos(math.radians(float(b.get("angle", 0.0)))) for b in grp)
        sy = sum(math.sin(math.radians(float(b.get("angle", 0.0)))) for b in grp)
        ma = math.degrees(math.atan2(sy, sx)) % 360.0
        Wr, Hr = _rsize(ma)
        ordered = sorted(grp, key=lambda b: sum(_angled_upright_rbox(b, ma, W_img, H_img, Wr, Hr)[1::2]) / 2.0)
        groups.append(ordered)
    return groups


def _rescale_blocks(blocks: list[dict], scale: float, W: int, H: int) -> list[dict]:
    """v2.10.1 (5C): JEDNO wspólne miejsce przeliczania WSZYSTKICH współrzędnych (box, frame, frame_out,
    poly, rbox, rsize, lines, comps, glyphs) z powiększonej kopii detekcji (skala `scale`) z powrotem
    do układu oryginału (W x H) z twardym clampem do granic obrazu."""
    if not blocks or abs(float(scale) - 1.0) < 1e-6:
        return blocks
    inv_s = 1.0 / float(scale)
    Wi, Hi = max(1, int(W)), max(1, int(H))

    def _sc_box(box: list, mw: int, mh: int) -> list[int]:
        x0 = max(0, min(int(round(float(box[0]) * inv_s)), mw))
        y0 = max(0, min(int(round(float(box[1]) * inv_s)), mh))
        x1 = max(0, min(int(round(float(box[2]) * inv_s)), mw))
        y1 = max(0, min(int(round(float(box[3]) * inv_s)), mh))
        if x1 <= x0:
            x1 = min(mw, x0 + 1)
            if x1 <= x0:
                x0 = max(0, x1 - 1)
        if y1 <= y0:
            y1 = min(mh, y0 + 1)
            if y1 <= y0:
                y0 = max(0, y1 - 1)
        return [x0, y0, x1, y1]

    dummy = Image.new("1", (Wi, Hi))
    rsize_cache: dict[int, tuple[int, int]] = {}

    def _orig_rsize(ang: float) -> tuple[int, int]:
        key = int(round((float(ang) % 360.0) * 10))
        if key not in rsize_cache:
            rsize_cache[key] = dummy.rotate(float(ang) % 360.0, expand=True).size
        return rsize_cache[key]

    for b in blocks:
        if b.get("box"):
            b["box"] = _sc_box(b["box"], Wi, Hi)
        if b.get("frame"):
            b["frame"] = _sc_box(b["frame"], Wi, Hi)
        if b.get("frame_out"):
            b["frame_out"] = _sc_box(b["frame_out"], Wi, Hi)
        if b.get("poly"):
            b["poly"] = [
                (max(0.0, min(float(px) * inv_s, float(Wi))), max(0.0, min(float(py) * inv_s, float(Hi))))
                for px, py in b["poly"]
            ]
        if b.get("rbox"):
            if "angle" in b:
                Wr_o, Hr_o = _orig_rsize(float(b["angle"]))
            elif b.get("rsize"):
                Wr_o = max(1, int(round(float(b["rsize"][0]) * inv_s)))
                Hr_o = max(1, int(round(float(b["rsize"][1]) * inv_s)))
            else:
                Wr_o, Hr_o = Wi + Hi, Wi + Hi
            b["rbox"] = _sc_box(b["rbox"], Wr_o, Hr_o)
            if b.get("rsize") or "angle" in b:
                b["rsize"] = (Wr_o, Hr_o)
        for l in b.get("lines", []):
            if l.get("box"):
                l["box"] = _sc_box(l["box"], Wi, Hi)
            if "h" in l:
                l["h"] = max(1, int(round(float(l["h"]) * inv_s)))
            if l.get("comps"):
                new_comps = []
                for c in l["comps"]:
                    cx0, cy0, cx1, cy1 = _sc_box([c["x0"], c["y0"], c["x1"], c["y1"]], Wi, Hi)
                    nc = dict(c)
                    nc["x0"], nc["y0"], nc["x1"], nc["y1"] = cx0, cy0, cx1, cy1
                    nc["w"] = max(1, cx1 - cx0)
                    nc["h"] = max(1, cy1 - cy0)
                    if "n" in nc:
                        nc["n"] = max(1, int(round(float(nc["n"]) * inv_s * inv_s)))
                    new_comps.append(nc)
                l["comps"] = new_comps
            if l.get("glyphs"):
                l["glyphs"] = [_sc_box(g, Wi, Hi) for g in l["glyphs"]]
    return blocks

