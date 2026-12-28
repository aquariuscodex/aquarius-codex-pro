"""AQUARIUS CODEX PRO — AIOCR · RAMKI, TŁO I TYPOGRAFIA (v2.7.0).

Ramki, wypełnianie tła, dobór czcionki, mozaiki OCR i raport HTML.
Wyodrebnione 1:1 z monolitu aiocr_translate.py v2.6.0.
"""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFilter, ImageFont
import html
import math
import numpy as np
import os
import re

from aiocr_filters import (
    _RE_CJK,
    _RE_RTL,
)

def fit_stack(text: str, fw: int, fh: int, path: str, start_size: int):
    # v2.8.0: pomijamy spacje w słupku pionowym (spójnie z testem pogrubienia w vplans i bez pustych warstw 1x1)
    chars = [c for c in text if not c.isspace()] or list(text)
    for size in range(max(5, start_size), 4, -1):
        lay = render_lines(chars, path, size, "center", (0, 0, 0))
        if lay.width <= fw and lay.height <= fh:
            return chars, size
    return chars, 5



def frame_of(block: dict, W: int, H: int, others: list | None = None) -> list[int]:
    """v2.4.9: `others` = boxy INNYCH blokow; margines ramki nie moze wejsc na ich prostokat.
    ZASADA: przycinamy WYLACZNIE margines `pad` — fy0 nigdy nizej niz y0, fy1 nigdy wyzej niz y1.
    (v2.4.8 cofala fy1 ponizej y1 i zjadala wlasny napis; `len(ob) < 4` na slowniku liczyl KLUCZE.)"""
    x0, y0, x1, y1 = block["box"]
    pad = max(2, int(round(0.12 * max(l["h"] for l in block["lines"]))))
    fx0, fy0, fx1, fy1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    if others:
        for ob in others:
            if ob is block:
                continue
            box = ob.get("box") if isinstance(ob, dict) else ob
            if not box or len(box) < 4:
                continue
            ox0, oy0, ox1, oy1 = box[:4]
            if ox1 <= fx0 or ox0 >= fx1:  # brak wspolnego pasu poziomego -> pion nie ma znaczenia
                continue
            if oy0 >= y1 - 2 and fy1 > oy0:    # sasiad POD naja: cofamy dolna krawedz MARGINESU
                fy1 = min(fy1, max(y1, oy0))
            elif oy1 <= y0 + 2 and fy0 < oy1:  # sasiad NAD naja: podnosimy gorna krawedz MARGINESU
                fy0 = max(fy0, min(y0, oy1))
            # v2.4.13 (B1): to samo dla BOKOW — sasiad w tym samym pasie pionowym (oy1 > fy0 and oy0 < fy1)
            #          przycina lewy/prawy margines. NIGDY nie wchodzimy do wnetrza [x0,y0,x1,y1]:
            #          fx1 nie moze byc mniejsze niz x1, fx0 nie moze byc wieksze niz x0.
            if oy1 > fy0 and oy0 < fy1:
                if ox0 >= x1 - 2 and fx1 > ox0:      # sasiad PRAWO: cofamy prawa krawedz MARGINESU
                    fx1 = min(fx1, max(x1, ox0))
                elif ox1 <= x0 + 2 and fx0 < ox1:    # sasiad LEWO: cofamy lewa krawedz MARGINESU
                    fx0 = max(fx0, min(x0, ox1))
    return [fx0, fy0, fx1, fy1]



def background_of(arr: np.ndarray, ink: np.ndarray, frame: list[int], ring: int = 3, dark: bool = False):
    """Kolor tła = dominujący kolor paska wokół ramki. Zwraca (kolor, udział pikseli bliskich tłu)."""
    H, W = ink.shape
    x0, y0, x1, y1 = frame
    # v2.6.0: frame po przeskalowaniu (detect_angled) może wyjść poza obraz — clamp + kontrola,
    #         żeby nie alokować tablicy o ujemnym wymiarze (jak w _dark_bg_ok).
    x0, y0 = int(max(0, min(x0, W))), int(max(0, min(y0, H)))
    x1, y1 = int(max(0, min(x1, W))), int(max(0, min(y1, H)))
    if x1 <= x0 or y1 <= y0:
        return (255, 255, 255), 0.0
    X0, Y0, X1, Y1 = max(0, x0 - ring), max(0, y0 - ring), min(W, x1 + ring), min(H, y1 + ring)
    sel = np.zeros((Y1 - Y0, X1 - X0), bool)
    sel[:, :] = True
    sel[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0] = False
    ring_px = arr[Y0:Y1, X0:X1][sel & ~ink[Y0:Y1, X0:X1]]
    if dark:
        # v2.4.2: na ciemnym tle bierzemy WYŁĄCZNIE pierścień zewnętrzny (środek grubych białych liter nie fałszuje tła)
        px = ring_px if len(ring_px) else arr[Y0:Y1, X0:X1][sel]
    else:
        inner = ~ink[y0:y1, x0:x1]
        px = np.concatenate([arr[Y0:Y1, X0:X1][sel], arr[y0:y1, x0:x1][inner]])
    if len(px) == 0:
        return (255, 255, 255), 0.0
    q = (px >> 4).astype(np.int32)
    key = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    k = np.bincount(key).argmax()
    near = px[key == k]
    bg = tuple(int(v) for v in near.mean(axis=0))
    close = float((np.abs(ring_px.astype(int) - bg).max(axis=1) <= 28).mean()) if len(ring_px) else 0.0
    return bg, close



PHOTO_TEXTURE_RESID_THR = 14.0  # v2.9.5 (4E.1): prog reszty OLS odrozniajacy gladki gradient od tekstury/zdjecia


def _has_cv2_inpaint() -> bool:
    """v2.9.5 (4E.1): sprawdza dostepnosc cv2 przez aiocr_detect (bez cyklicznego importu na poziomie modulu)."""
    try:
        import aiocr_detect as _det
        return getattr(_det, "cv2", None) is not None
    except Exception:
        return False


def gradient_ring_residual(arr: np.ndarray, ink: np.ndarray, frame: list[int],
                           ring: int = 8) -> tuple[float, float]:
    """v2.9.5 (4E.1): zwraca (srednia_reszta, udzial_bliskich) dopasowania plaszczyzny OLS w pierscieniu wokol ramki."""
    H, W = ink.shape
    x0, y0 = int(max(0, min(frame[0], W))), int(max(0, min(frame[1], H)))
    x1, y1 = int(max(0, min(frame[2], W))), int(max(0, min(frame[3], H)))
    if x1 <= x0 or y1 <= y0:
        return 999.0, 0.0
    X0, Y0 = max(0, x0 - ring), max(0, y0 - ring)
    X1, Y1 = min(W, x1 + ring), min(H, y1 + ring)
    sel = np.ones((Y1 - Y0, X1 - X0), dtype=bool)
    sel[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0] = False
    valid = sel & ~ink[Y0:Y1, X0:X1]
    ys, xs = np.where(valid)
    if ys.size < 16:
        return 999.0, 0.0
    if ys.size > 1500:
        step = max(1, ys.size // 1500)
        ys, xs = ys[::step], xs[::step]
    px = arr[Y0 + ys, X0 + xs].astype(np.float32)
    xn = xs.astype(np.float32) / max(1.0, float(X1 - X0))
    yn = ys.astype(np.float32) / max(1.0, float(Y1 - Y0))
    A = np.stack([xn, yn, np.ones_like(xn)], axis=1)
    try:
        coef, *_ = np.linalg.lstsq(A, px, rcond=None)
    except Exception:
        return 999.0, 0.0
    err = np.abs(px - (A @ coef)).max(axis=1)
    return float(err.mean()), float(np.percentile(err, 82))


def is_photo_texture_bg(arr: np.ndarray, ink: np.ndarray, frame: list[int],
                        thr: float = PHOTO_TEXTURE_RESID_THR) -> bool:
    """v2.9.5 (4E.1): True, gdy reszta dopasowania gradientu OLS w pierscieniu przekracza prog 'tekstura'."""
    mean_err, _ = gradient_ring_residual(arr, ink, frame, ring=8)
    return mean_err > thr


def is_linear_gradient_bg(arr: np.ndarray, ink: np.ndarray, frame: list[int],
                          ring: int = 8, max_resid: float = 16.0) -> bool:
    """v2.8.5 (3B): ocena tla w oknie (pierscien 6-10 px z wylaczeniem atramentu) przez dopasowanie
    plaszczyzny liniowej RGB (OLS: c(x,y) = a*x + b*y + d).
    Plynny gradient liniowy daje mala reszte (< max_resid) -> akceptowalny; tekstura/zdjecie
    daje duza reszte -> odrzucane (zasada: lepiej oryginal niz plama).
    """
    H, W = ink.shape
    x0, y0 = int(max(0, min(frame[0], W))), int(max(0, min(frame[1], H)))
    x1, y1 = int(max(0, min(frame[2], W))), int(max(0, min(frame[3], H)))
    if x1 <= x0 or y1 <= y0:
        return False
    X0, Y0 = max(0, x0 - ring), max(0, y0 - ring)
    X1, Y1 = min(W, x1 + ring), min(H, y1 + ring)
    sel = np.ones((Y1 - Y0, X1 - X0), dtype=bool)
    sel[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0] = False
    valid = sel & ~ink[Y0:Y1, X0:X1]
    ys, xs = np.where(valid)
    if ys.size < 16:
        return False
    if ys.size > 1500:
        step = max(1, ys.size // 1500)
        ys, xs = ys[::step], xs[::step]
    px = arr[Y0 + ys, X0 + xs].astype(np.float32)
    xn = xs.astype(np.float32) / max(1.0, float(X1 - X0))
    yn = ys.astype(np.float32) / max(1.0, float(Y1 - Y0))
    A = np.stack([xn, yn, np.ones_like(xn)], axis=1)
    try:
        coef, *_ = np.linalg.lstsq(A, px, rcond=None)
    except Exception:
        return False
    pred = A @ coef
    err = np.abs(px - pred).max(axis=1)
    return float(err.mean()) <= max_resid and float((err <= max_resid * 1.65).mean()) >= 0.82


def angled_bg_of(img: Image.Image, block: dict, ring: int = 6) -> tuple[tuple[int, int, int], float, bool, tuple[int, int, int] | None]:
    """v2.8.5: dla bloku skosnego liczy tlo, bg_close, is_dark i kolor tekstu w ukladzie obroconym (rbox),
    zamiast prostokatnego AABB (ktory na skosnej szarfie 40° wchodzi w czarny rog i portret).
    """
    ang = float(block.get("angle", 0.0)) % 360.0
    rbox = block.get("rbox")
    if not rbox or len(rbox) < 4:
        return (255, 255, 255), 0.0, bool(block.get("dark")), None
    rimg = img.rotate(ang, expand=True)
    Wr, Hr = rimg.size
    rarr = np.asarray(rimg)
    u0, v0 = int(max(0, min(rbox[0], Wr))), int(max(0, min(rbox[1], Hr)))
    u1, v1 = int(max(0, min(rbox[2], Wr))), int(max(0, min(rbox[3], Hr)))
    if u1 <= u0 or v1 <= v0:
        return (255, 255, 255), 0.0, bool(block.get("dark")), None
    X0, Y0 = max(0, u0 - ring), max(0, v0 - ring)
    X1, Y1 = min(Wr, u1 + ring), min(Hr, v1 + ring)
    sel = np.ones((Y1 - Y0, X1 - X0), dtype=bool)
    sel[v0 - Y0:v1 - Y0, u0 - X0:u1 - X0] = False
    ring_px = rarr[Y0:Y1, X0:X1][sel]
    inner_px = rarr[v0:v1, u0:u1].reshape(-1, 3)
    if ring_px.size == 0 or inner_px.size == 0:
        return (255, 255, 255), 0.0, bool(block.get("dark")), None
    bg_arr = np.median(ring_px, axis=0)
    bg = (int(bg_arr[0]), int(bg_arr[1]), int(bg_arr[2]))
    close = float((np.abs(ring_px.astype(np.int32) - bg_arr).max(axis=1) <= 32).mean())
    bg_luma = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    in_luma = 0.299 * inner_px[:, 0] + 0.587 * inner_px[:, 1] + 0.114 * inner_px[:, 2]
    is_dark = bool(block.get("dark") or (bg_luma < 135.0 and (float(np.percentile(in_luma, 90)) - bg_luma) >= 40.0))
    dist = np.abs(inner_px.astype(np.int32) - bg_arr).sum(axis=1)
    fg = inner_px[dist >= 90]
    tcol = None
    if len(fg) >= 4:
        med_fg = np.median(fg, axis=0)
        tcol = (int(med_fg[0]), int(med_fg[1]), int(med_fg[2]))
    elif is_dark:
        tcol = (255, 255, 255)
    return bg, close, is_dark, tcol


def is_gradient_bg(arr: np.ndarray, ink: np.ndarray, frame: list[int], ring: int = 3, allow_soft: bool = False) -> bool:
    """v2.4.3 / v2.8.5 (3B): płynny gradient (i miękkie tło okładek przy allow_soft=True dla dużych tytułów)."""
    H, W = ink.shape
    x0, y0, x1, y1 = int(frame[0]), int(frame[1]), int(frame[2]), int(frame[3])
    strips = {
        "t": (max(0, y0 - ring), y0, x0, x1),
        "b": (y1, min(H, y1 + ring), x0, x1),
        "l": (y0, y1, max(0, x0 - ring), x0),
        "r": (y0, y1, x1, min(W, x1 + ring)),
    }
    stds = {}
    for k, (sy0, sy1, sx0, sx1) in strips.items():
        if sy1 <= sy0 or sx1 <= sx0:
            continue
        px = arr[sy0:sy1, sx0:sx1][~ink[sy0:sy1, sx0:sx1]]
        if len(px) >= 4:
            stds[k] = float(px.std(axis=0).max())
    # v2.9.5 (4E.1): brak cv2 na tle teksturowym/zdjeciowym (reszta OLS > prog 'tekstura') -> odrzucamy
    #                zgodnie z zasada 'lepiej oryginal niz plama'.
    is_tex = is_photo_texture_bg(arr, ink, frame)
    if is_tex and not _has_cv2_inpaint():
        return False
    max_lim = 34 if allow_soft else 26
    pair_lim = 24 if allow_soft else 15
    mean_lim = 25 if allow_soft else 16
    if len(stds) >= 2 and max(stds.values()) < max_lim:
        if "t" in stds and "b" in stds and stds["t"] < pair_lim and stds["b"] < pair_lim:
            return True
        if "l" in stds and "r" in stds and stds["l"] < pair_lim and stds["r"] < pair_lim:
            return True
        # v2.4.8: LIVING (max std 32.4 < 34, mean 25.2) — przy allow_soft podnosimy limit sredniej do 29
        if allow_soft and max(stds.values()) < 34:
            mean_lim = max(mean_lim, 29)
        if float(np.mean(list(stds.values()))) < mean_lim:
            return True
    # v2.8.5 (3B): dopasowanie plaszczyzny gradientu liniowego w pierscieniu 8 px (z wylaczeniem atramentu)
    return is_linear_gradient_bg(arr, ink, frame, ring=8, max_resid=20.0 if (allow_soft and _has_cv2_inpaint()) else 14.0)



def _clean_edge(strip: np.ndarray, mask: np.ndarray, axis: int, bg: tuple) -> np.ndarray:
    """1D profil RGB krawędzi ramki bez pikseli atramentu, lekko wygładzony."""
    n = strip.shape[1 - axis]
    out = np.empty((n, 3), dtype=np.float32)
    valid_all = strip[~mask]
    fallback = np.median(valid_all, axis=0) if len(valid_all) else np.array(bg, dtype=np.float32)
    for i in range(n):
        sl = strip[:, i] if axis == 0 else strip[i, :]
        ml = mask[:, i] if axis == 0 else mask[i, :]
        v = sl[~ml]
        out[i] = np.median(v, axis=0) if len(v) else fallback
    if n >= 5:
        k = 5
        pad = np.pad(out, ((k // 2, k // 2), (0, 0)), mode="edge")
        out = sum(pad[j:j + n] for j in range(k)) / k
    return out



def fill_frame_bg(out: Image.Image, arr: np.ndarray, ink: np.ndarray, frame: list[int],
                  bg: tuple, gradient: bool = False, poly: list | None = None,
                  inpaint_radius: int = 4) -> None:
    """v2.4 / v2.9.5 (4E.1): wypełnienie ramki jednym kolorem, płynnym gradientem (Coons patch) albo —
    gdy reszta dopasowania gradientu w pierścieniu przekracza próg 'tekstura' i cv2 jest dostępne —
    zamalowanie TYLKO pikseli atramentu poszerzonych o 2-3 px przez cv2.inpaint (INPAINT_TELEA)."""
    fx0, fy0, fx1, fy1 = int(frame[0]), int(frame[1]), int(frame[2]), int(frame[3])
    fw, fh = fx1 - fx0, fy1 - fy0
    if fw <= 0 or fh <= 0:
        return
    if not gradient:
        d = ImageDraw.Draw(out)
        if poly:
            d.polygon(poly, fill=bg)
        else:
            d.rectangle((fx0, fy0, fx1 - 1, fy1 - 1), fill=bg)
        return
    if is_photo_texture_bg(arr, ink, [fx0, fy0, fx1, fy1]):
        try:
            import aiocr_detect as _det
            _cv2 = getattr(_det, "cv2", None)
        except Exception:
            _cv2 = None
        if _cv2 is None:
            return  # 4E.1: brak cv2 -> dotychczasowa zasada (lepiej oryginal niz plama)
        cur_arr = np.asarray(out)
        got = _det.photo_text_mask(cur_arr, ink, [fx0, fy0, fx1, fy1], pad=10, dilate_px=3)
        if got is not None:
            mask_u8, (X0, Y0, X1, Y1) = got
            if mask_u8.any():
                rad = max(3, min(5, int(inpaint_radius)))
                inp = _cv2.inpaint(cur_arr[Y0:Y1, X0:X1].copy(), mask_u8, rad, _cv2.INPAINT_TELEA)
                sub_inp = inp[fy0 - Y0:fy1 - Y0, fx0 - X0:fx1 - X0]
                patch_img = Image.fromarray(sub_inp)
                if poly:
                    m = Image.new("L", (fw, fh), 0)
                    ImageDraw.Draw(m).polygon([(p[0] - fx0, p[1] - fy0) for p in poly], fill=255)
                    out.paste(patch_img, (fx0, fy0), m)
                else:
                    out.paste(patch_img, (fx0, fy0))
        return
    H, W = ink.shape
    r = 3
    top = _clean_edge(arr[max(0, fy0 - r):max(1, fy0), fx0:fx1], ink[max(0, fy0 - r):max(1, fy0), fx0:fx1], 0, bg)
    bot = _clean_edge(arr[min(H - 1, fy1):min(H, fy1 + r), fx0:fx1], ink[min(H - 1, fy1):min(H, fy1 + r), fx0:fx1], 0, bg)
    lft = _clean_edge(arr[fy0:fy1, max(0, fx0 - r):max(1, fx0)], ink[fy0:fy1, max(0, fx0 - r):max(1, fx0)], 1, bg)
    rgt = _clean_edge(arr[fy0:fy1, min(W - 1, fx1):min(W, fx1 + r)], ink[fy0:fy1, min(W - 1, fx1):min(W, fx1 + r)], 1, bg)
    u = np.linspace(0.0, 1.0, fw, dtype=np.float32)[None, :, None]
    v = np.linspace(0.0, 1.0, fh, dtype=np.float32)[:, None, None]
    c00, c10 = 0.5 * (top[0] + lft[0]), 0.5 * (top[-1] + rgt[0])
    c01, c11 = 0.5 * (bot[0] + lft[-1]), 0.5 * (bot[-1] + rgt[-1])
    patch = ((1 - v) * top[None, :, :] + v * bot[None, :, :]
             + (1 - u) * lft[:, None, :] + u * rgt[:, None, :]
             - ((1 - u) * (1 - v) * c00 + u * (1 - v) * c10 + (1 - u) * v * c01 + u * v * c11))
    patch_img = Image.fromarray(np.clip(patch, 0, 255).astype(np.uint8))
    if poly:
        m = Image.new("L", (fw, fh), 0)
        ImageDraw.Draw(m).polygon([(p[0] - fx0, p[1] - fy0) for p in poly], fill=255)
        out.paste(patch_img, (fx0, fy0), m)
    else:
        out.paste(patch_img, (fx0, fy0))



class _PhotoColor(tuple):
    """v2.9.5 (4E.2): 3-krotka RGB niosaca kolor tla zdjecia dla 1-pikselowej rozmytej obwodki w render_lines."""
    photo_bg: tuple | None = None


def _rel_luminance(rgb) -> float:
    """v2.9.4 (4D.1): wzgledna luminancja WCAG 2.0 dla koloru RGB (0..255)."""
    vals = []
    for c in rgb[:3]:
        u = max(0.0, min(255.0, float(c))) / 255.0
        vals.append(u / 12.92 if u <= 0.04045 else ((u + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def contrast_ratio(rgb1, rgb2) -> float:
    """v2.9.4 (4D.1): wspolczynnik kontrastu WCAG (1.0 .. 21.0)."""
    l1, l2 = _rel_luminance(rgb1), _rel_luminance(rgb2)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def text_color_of(arr: np.ndarray, ink: np.ndarray, block: dict, bg) -> tuple:
    """v2.9.4 (4D.1): kolor tekstu z mediany pikseli atramentu w ramce (na ciemnym/srednim tle z jasnym
    napisem — jasna grupa pikseli), z gwarancja kontrastu z tlem >= 3:1 (inaczej bialy/czarny)."""
    H, W = arr.shape[:2]
    bx = block["box"]
    x0, y0 = int(max(0, min(bx[0], W))), int(max(0, min(bx[1], H)))
    x1, y1 = int(max(0, min(bx[2], W))), int(max(0, min(bx[3], H)))
    bg_rgb = (int(bg[0]), int(bg[1]), int(bg[2]))
    is_dark_flag = bool(block.get("dark") or any(l.get("dark") for l in block.get("lines", [])))
    if x1 <= x0 or y1 <= y0:
        return (255, 255, 255) if is_dark_flag else (0, 0, 0)
    bg_arr = np.array(bg_rgb, dtype=np.float32)
    bg_luma = 0.299 * bg_arr[0] + 0.587 * bg_arr[1] + 0.114 * bg_arr[2]
    sub = arr[y0:y1, x0:x1].reshape(-1, 3).astype(np.int32)
    sub_ink = ink[y0:y1, x0:x1].reshape(-1)
    luma = 0.299 * sub[:, 0] + 0.587 * sub[:, 1] + 0.114 * sub[:, 2]
    light_delta = float(np.percentile(luma, 92)) - bg_luma
    dark_delta = bg_luma - float(np.percentile(luma, 8))
    # Jasna grupa: jawnie ciemne tlo LUB jasne litery na srednim tle (np. bialy napis na niebie cover_comics_mix
    # bg=(108,137,181) lub na fali cover_scgauverger bg=(131,168,170), gdzie black-hat lapal tylko szary cien).
    use_light = bool(
        is_dark_flag
        or (bg_luma < 185.0 and light_delta >= 50.0 and light_delta > 1.35 * max(1.0, dark_delta))
    )
    if use_light:
        bright_ink = sub[sub_ink & (luma > bg_luma + 25.0)]
        if len(bright_ink) >= max(8, int(0.03 * len(sub))):
            px = bright_ink
        else:
            thr_l = bg_luma + max(35.0, 0.45 * max(0.0, light_delta))
            px = sub[luma >= thr_l]
            if len(px) == 0:
                dist0 = np.abs(sub - bg_arr.astype(np.int32)).sum(axis=1)
                px = sub[dist0 >= 75]
        if len(px) > 0:
            px_l = 0.299 * px[:, 0] + 0.587 * px[:, 1] + 0.114 * px[:, 2]
            core = px[px_l >= np.percentile(px_l, 50)]
            col = tuple(int(round(v)) for v in np.median(core, axis=0))
        else:
            col = (255, 255, 255)
    else:
        dark_ink = sub[sub_ink & (luma < bg_luma - 15.0)]
        px = dark_ink if len(dark_ink) >= 4 else sub[sub_ink]
        if len(px) > 0:
            dist = np.abs(px - bg_arr.astype(np.int32)).sum(axis=1)
            core = px[dist >= np.percentile(dist, 55)]
            col = tuple(int(round(v)) for v in np.median(core, axis=0))
        else:
            col = (0, 0, 0)
    if contrast_ratio(col, bg_rgb) < 3.0:
        cr_w = contrast_ratio((255, 255, 255), bg_rgb)
        cr_b = contrast_ratio((0, 0, 0), bg_rgb)
        if use_light and cr_w >= 2.2:
            col = (255, 255, 255)
        else:
            col = (255, 255, 255) if cr_w >= cr_b else (0, 0, 0)
    if block.get("bg_gradient") and is_photo_texture_bg(arr, ink, block.get("frame") or block["box"]):
        pc = _PhotoColor(col)
        pc.photo_bg = bg_rgb
        return pc
    return col



# ===========================================================================
# KROK 4 — wpisanie napisu w ramkę (czcionka zawsze mieści się w ramce)
# ===========================================================================
_SUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋", "0123456789+-")



_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")



def font_candidates() -> dict[str, str]:
    dirs = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
            "/usr/share/fonts/truetype/liberation", "/usr/share/fonts/truetype/liberation2",
            "/usr/share/fonts/truetype/dejavu", "/Library/Fonts", "/System/Library/Fonts/Supplemental"]
    want = {
        "regular": ["arial.ttf", "Arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"],
        "bold": ["arialbd.ttf", "Arial Bold.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf"],
        # v2.9.4 (4D.2): rodzina szeryfowa dla duzych tytulow okladek (h >= 24 px)
        "serif": ["times.ttf", "Times New Roman.ttf", "georgia.ttf", "Georgia.ttf",
                  "DejaVuSerif.ttf", "LiberationSerif-Regular.ttf"],
        "serif_bold": ["timesbd.ttf", "Times New Roman Bold.ttf", "georgiab.ttf", "Georgia Bold.ttf",
                       "DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf"],
    }
    out = {}
    for style, names in want.items():
        for nm in names:
            hit = next((os.path.join(d, nm) for d in dirs if d and os.path.isfile(os.path.join(d, nm))), None)
            if hit:
                out[style] = hit
                break
    if "regular" not in out:
        raise RuntimeError("Nie znaleziono czcionki (Arial / Liberation Sans / DejaVu Sans).")
    out.setdefault("bold", out["regular"])
    out.setdefault("serif", out["regular"])
    out.setdefault("serif_bold", out["serif"])
    return out



_FONT_CACHE: dict = {}
_SCRIPT_FONT_CACHE: dict[tuple[str, bool], str | None] = {}

_RE_HANGUL_FONT = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
_RE_KANA_FONT = re.compile(r"[\u3040-\u30ff]")
_RE_HAN_FONT = re.compile(r"[\u3400-\u9fff]")
_RE_DEVA_FONT = re.compile(r"[\u0900-\u097f]")
_RE_THAI_FONT = re.compile(r"[\u0e00-\u0e7f]")
_RE_ARAB_HEB_FONT = re.compile(r"[\u0590-\u06ff]")

_SCRIPT_FONT_NAMES: dict[tuple[str, bool], list[str]] = {
    ("ko", False): ["malgun.ttf", "NanumGothic.ttf", "NotoSansCJK-Regular.ttc", "AppleSDGothicNeo.ttc", "ARIALUNI.ttf"],
    ("ko", True): ["malgunbd.ttf", "malgun.ttf", "NanumGothicBold.ttf", "NotoSansCJK-Bold.ttc", "AppleSDGothicNeo.ttc", "ARIALUNI.ttf"],
    ("ja", False): ["YuGothM.ttc", "YuGothR.ttc", "msgothic.ttc", "meiryo.ttc", "NotoSansCJK-Regular.ttc", "ARIALUNI.ttf"],
    ("ja", True): ["YuGothB.ttc", "meiryob.ttc", "msgothic.ttc", "YuGothM.ttc", "NotoSansCJK-Bold.ttc", "ARIALUNI.ttf"],
    ("zh", False): ["msyh.ttc", "simsun.ttc", "NotoSansCJK-Regular.ttc", "ARIALUNI.ttf"],
    ("zh", True): ["msyhbd.ttc", "msyh.ttc", "simsun.ttc", "NotoSansCJK-Bold.ttc", "ARIALUNI.ttf"],
    ("hi", False): ["Nirmala.ttc", "mangal.ttf", "NotoSansDevanagari-Regular.ttf", "ARIALUNI.ttf"],
    ("hi", True): ["NirmalaB.ttf", "Nirmala.ttc", "mangalb.ttf", "mangal.ttf", "NotoSansDevanagari-Bold.ttf", "ARIALUNI.ttf"],
    ("th", False): ["LeelawUI.ttf", "tahoma.ttf", "NotoSansThai-Regular.ttf", "ARIALUNI.ttf"],
    ("th", True): ["LeelaUIb.ttf", "LeelawUI.ttf", "tahomabd.ttf", "tahoma.ttf", "NotoSansThai-Bold.ttf", "ARIALUNI.ttf"],
    ("ar", False): ["tahoma.ttf", "arial.ttf", "NotoSansArabic-Regular.ttf", "ARIALUNI.ttf"],
    ("ar", True): ["tahomabd.ttf", "arialbd.ttf", "tahoma.ttf", "NotoSansArabic-Bold.ttf", "ARIALUNI.ttf"],
}


def _find_script_font(script_key: str, bold: bool) -> str | None:
    ck = (script_key, bold)
    if ck in _SCRIPT_FONT_CACHE:
        return _SCRIPT_FONT_CACHE[ck]
    dirs = [
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
        "/usr/share/fonts/opentype/noto",
        "/usr/share/fonts/truetype/noto",
        "/usr/share/fonts/truetype/nanum",
        "/Library/Fonts",
        "/System/Library/Fonts",
        "/System/Library/Fonts/Supplemental",
    ]
    found = None
    for nm in _SCRIPT_FONT_NAMES.get(ck, []):
        hit = next((os.path.join(d, nm) for d in dirs if d and os.path.isfile(os.path.join(d, nm))), None)
        if hit:
            found = hit
            break
    _SCRIPT_FONT_CACHE[ck] = found
    return found


def _font_path_for_text(text: str, base_path: str) -> str:
    """Dobiera czcionkę systemową z glifami dla pism spoza łaciny (KO/JA/ZH/HI/TH/AR), aby uniknąć kwadratów tofu."""
    if not text:
        return base_path
    script_key = ""
    if _RE_HANGUL_FONT.search(text):
        script_key = "ko"
    elif _RE_KANA_FONT.search(text):
        script_key = "ja"
    elif _RE_HAN_FONT.search(text):
        script_key = "zh"
    elif _RE_DEVA_FONT.search(text):
        script_key = "hi"
    elif _RE_THAI_FONT.search(text):
        script_key = "th"
    elif _RE_ARAB_HEB_FONT.search(text):
        script_key = "ar"
    if not script_key:
        return base_path
    bn = os.path.basename(base_path or "").lower()
    is_bold = ("bold" in bn) or bn.endswith(("bd.ttf", "bd.ttc", "b.ttf", "b.ttc"))
    alt = _find_script_font(script_key, is_bold)
    return alt or base_path


def _font(path: str, size: int):
    key = (path, size)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(path, max(4, size))
    return _FONT_CACHE[key]



def _runs(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for ch in text:
        kind = "sub" if ch in "₀₁₂₃₄₅₆₇₈₉₊₋" else "sup" if ch in "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻" else "n"
        base = ch.translate(_SUB if kind == "sub" else _SUP if kind == "sup" else {})
        if out and out[-1][1] == kind:
            out[-1] = (out[-1][0] + base, kind)
        else:
            out.append((base, kind))
    return out



def _width(text: str, path: str, size: int) -> float:
    eff_path = _font_path_for_text(text, path)
    w = 0.0
    for s, kind in _runs(text):
        w += _font(eff_path, size if kind == "n" else max(4, int(size * 0.62))).getlength(s)
    return w



def render_lines(lines: list[str], path: str, size: int, align: str, color,
                 outline_bg: tuple | None = None) -> Image.Image:
    """Napis (kilka linii) jako warstwa RGBA przycięta do pikseli.
    v2.9.5 (4E.2): na tle zdjęciowym (outline_bg / color.photo_bg) dodaje miękką obwódkę/cień 1 px w kolorze tła."""
    eff_path = _font_path_for_text(" ".join(lines), path)
    halo_bg = outline_bg if outline_bg is not None else getattr(color, "photo_bg", None)
    pad = 4 if halo_bg is not None else 2
    f = _font(eff_path, size)
    asc, desc = f.getmetrics()
    pitch = int(round(size * 1.18))
    widths = [_width(t, eff_path, size) for t in lines]
    mw = int(max(widths) + size)
    hh = asc + desc + pitch * (len(lines) - 1) + size
    layer = Image.new("L", (mw + 2 * pad, hh + 2 * pad), 0)
    d = ImageDraw.Draw(layer)
    for i, (t, w) in enumerate(zip(lines, widths)):
        x = pad + (0 if align == "left" else (mw - w) / 2 if align == "center" else mw - w)
        base = pad + asc + i * pitch
        for s, kind in _runs(t):
            if kind == "n":
                d.text((x, base), s, font=f, fill=255, anchor="ls")
                x += f.getlength(s)
            else:
                fs = _font(eff_path, max(4, int(size * 0.62)))
                d.text((x, base + (0.18 * size if kind == "sub" else -0.38 * size)), s, font=fs, fill=255, anchor="ls")
                x += fs.getlength(s)
    bb = layer.getbbox()
    if not bb:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    if halo_bg is not None:
        bb = (max(0, bb[0] - 2), max(0, bb[1] - 2), min(layer.width, bb[2] + 2), min(layer.height, bb[3] + 2))
    alpha = layer.crop(bb)
    rgb_col = (int(color[0]), int(color[1]), int(color[2]))
    fg = Image.new("RGBA", alpha.size, rgb_col + (0,))
    fg.putalpha(alpha)
    if halo_bg is None:
        return fg
    halo_rgb = (int(halo_bg[0]), int(halo_bg[1]), int(halo_bg[2]))
    if contrast_ratio(rgb_col, halo_rgb) < 2.6:
        if _rel_luminance(rgb_col) >= 0.5:
            halo_rgb = (int(halo_rgb[0] * 0.35), int(halo_rgb[1] * 0.35), int(halo_rgb[2] * 0.35))
        else:
            halo_rgb = (min(255, halo_rgb[0] + 130), min(255, halo_rgb[1] + 130), min(255, halo_rgb[2] + 130))
    halo_a = alpha.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(0.85))
    halo_a = halo_a.point(lambda v: int(v * 0.82))
    bg_lay = Image.new("RGBA", alpha.size, halo_rgb + (0,))
    bg_lay.putalpha(halo_a)
    return Image.alpha_composite(bg_lay, fg)



def _wrap(words: list[str], n: int, path: str, size: int) -> list[str]:
    """Podział słów na n linii o możliwie równej szerokości (DP)."""
    if n <= 1 or len(words) <= 1:
        return [" ".join(words)]
    n = min(n, len(words))
    W = [_width(w, path, size) for w in words]
    sp = _width(" ", path, size)

    def wid(i, j):
        return sum(W[i:j]) + sp * (j - i - 1)

    INF = 1e18
    best = [[INF] * (len(words) + 1) for _ in range(n + 1)]
    cut = [[0] * (len(words) + 1) for _ in range(n + 1)]
    best[0][0] = 0
    for k in range(1, n + 1):
        for j in range(1, len(words) + 1):
            for i in range(k - 1, j):
                v = max(best[k - 1][i], wid(i, j))
                if v < best[k][j]:
                    best[k][j], cut[k][j] = v, i
    res, j = [], len(words)
    for k in range(n, 0, -1):
        i = cut[k][j]
        res.append(" ".join(words[i:j]))
        j = i
    return res[::-1]



def block_align(b: dict, ink: np.ndarray) -> str:
    """Wyrównanie: wielowierszowy — wg krawędzi linii; jednowierszowy — od strony linii odnośnika
    („Nad obojczykiem ——” → do prawej), bez odnośnika — środek."""
    xs0 = [l["box"][0] for l in b["lines"]]
    xs1 = [l["box"][2] for l in b["lines"]]
    if len(b["lines"]) > 1:
        spread = {"left": np.ptp(xs0), "center": np.ptp([(a + c) / 2 for a, c in zip(xs0, xs1)]), "right": np.ptp(xs1)}
        return min(spread, key=spread.get)
    fx0, fy0, fx1, fy1 = b["frame"]
    reach = int(1.5 * (b["box"][3] - b["box"][1]))
    left = ink[fy0:fy1, max(0, fx0 - reach):fx0].any()
    right = ink[fy0:fy1, fx1:fx1 + reach].any()
    return "right" if right and not left else "left" if left and not right else "center"



def grow_frame(b: dict, occ: np.ndarray, arr: np.ndarray, align: str) -> list[int]:
    """Ramka może urosnąć w bok — tylko w puste tło tego samego koloru (bez atramentu i cudzych ramek),
    najwyżej o szerokość napisu + 2 wysokości; zostawiamy odstęp od przeszkody."""
    x0, y0, x1, y1 = b["frame"]
    W = occ.shape[1]
    h = max(l["h"] for l in b["lines"])
    if b.get("bg_gradient"):
        return [x0, y0, x1, y1]  # v2.4: na gradiencie/zdjęciu ramka nie rozrasta się w bok
    ty0, ty1 = b["box"][1], b["box"][3]
    bg = np.array(b["bg"], dtype=int)
    maxgrow, gap = int((x1 - x0) + 2 * h), max(2, int(0.4 * h))
    if b.get("_list_col_x1"):
        maxgrow = max(maxgrow, int(b["_list_col_x1"]) - x1 + h)
    # v2.4.5: prostokąty innych bloków tekstu — ramka nie może na nie nachodzić
    #         (chroni czubki liter, np. „CASTLE” pod ramką „W”)
    # v2.4.5: _other_boxes to juz lista prostokatow [x0,y0,x1,y1] (zapis w petli todo),
    #         wiec NIE mapujemy o['box'] — wczesniej to rzucalo TypeError w grow_frame.
    others = b.get("_other_boxes") or []

    def free(c):
        # v2.4: pełna wysokość ramki (y0:y1) chroni zaokrąglone krawędzie dymków komiksowych, ramek tabel i kolorowych obiektów (np. atom tlenu)
        if not (0 <= c < W) or occ[y0:y1, c].any():
            return False
        if not (np.abs(arr[y0:y1, c].astype(int) - bg).max(axis=-1) <= 28).all():
            return False
        # v2.4.5: kolumna c nie może wchodzić w prostokąt innego bloku tekstu
        for ox0, oy0, ox1, oy1 in others:
            if ox0 <= c < ox1 and oy0 < y1 and oy1 > y0:
                return False
        return True

    def run(start, step):
        k = 0
        while k < maxgrow + gap and free(start + step * k):
            k += 1
        return max(0, k - gap) if k < maxgrow + gap else maxgrow

    if align in ("left", "center"):
        x1 += run(x1, 1)
    if align in ("right", "center"):
        x0 -= run(x0 - 1, -1)
    return [x0, y0, x1, y1]



def grow_frame_y(frame: list[int], b: dict, occ: np.ndarray, arr: np.ndarray,
                 max_factor: float = 0.65) -> list[int]:
    """v2.4.13 (B2): PIONOWE rozszerzanie ciasnej ramki — ratunek dla czcionek 6–7 px.

    Długie polskie tłumaczenie łamie się na >= 2 wiersze i wpada do ramki o wysokości oryginalnego
    (krótkiego) angielskiego napisu; `grow_frame` pomaga tylko w BOK. Ta funkcja pozwala urosnąć
    `fy0` w górę i `fy1` w dół maksymalnie o `int(max_factor * h)` w każdą stronę, WYŁĄCZNIE przez wiersze:
      - wolne w `occ[r, fx0:fx1]` (żadnego atramentu ani cudzych ramek),
      - nienachodzące na `b["_other_boxes"]` (odstęp min. 2 px),
      - o kolorze zgodnym z tłem bloku `b["bg"]` (odchyłka <= 28) — czyli jednolite tło, nie rysunek.
    Na gradiencie/zdjęciu zwraca ramkę bez zmian (tak jak `grow_frame`)."""
    fx0, fy0, fx1, fy1 = (int(v) for v in frame)
    H = occ.shape[0]
    if b.get("bg_gradient"):
        return [fx0, fy0, fx1, fy1]
    h = max(l["h"] for l in b["lines"])
    bg = np.array(b["bg"], dtype=int)
    others = b.get("_other_boxes") or []
    maxgrow, gap = max(1, int(float(max_factor) * h)), 2

    def row_free(r: int) -> bool:
        if not (0 <= r < H):
            return False
        if occ[r, fx0:fx1].any():  # atrament lub już wyznaczona ramka
            return False
        if not (np.abs(arr[r, fx0:fx1].astype(int) - bg).max(axis=-1) <= 28).all():
            return False  # nie jednolite tło tego samego koloru
        for ob in others:
            ox0, oy0, ox1, oy1 = (int(v) for v in ob[:4])
            if ox0 < fx1 + gap and ox1 > fx0 - gap and oy0 < r + gap + 1 and oy1 > r - gap:
                return False  # wchodzimy w prostokąt innego bloku (lub w jego odstęp 2 px)
        return True

    up = 0
    while up < maxgrow and row_free(fy0 - 1 - up):
        up += 1
    down = 0
    while down < maxgrow and row_free(fy1 + down):
        down += 1
    return [fx0, fy0 - up, fx1, fy1 + down]



def fit_in_frame(text: str, frame_w: int, frame_h: int, path: str, start_size: int, align: str):
    """Największy rozmiar (≤ oryginału), przy którym napis — w 1..N liniach — mieści się w ramce."""
    words = text.split()
    for size in range(max(5, start_size), 4, -1):
        for n in range(1, min(len(words), 6) + 1):
            lines = _wrap(words, n, path, size)
            lay = render_lines(lines, path, size, align, (0, 0, 0))
            if lay.width <= frame_w and lay.height <= frame_h:
                return lines, size
    return _wrap(words, 1, path, 5), 5


SMALL_FONT_STATUS = "za mała czcionka — oryginał"


def min_readable_font_size(b: dict, orig_size: int) -> int:
    """v2.11.1 (5J): twardy próg czytelnej czcionki 8 px; wyjątek 6 px gdy sam oryginał ma < 9 px."""
    lines = b.get("lines") or []
    orig_px_h = max((int(l["box"][3]) - int(l["box"][1]) for l in lines if l.get("box")), default=int(orig_size))
    if int(orig_size) < 9 or orig_px_h < 9:
        return 6
    return 8


def rescue_small_font_frame(
    frame: list[int],
    b: dict,
    tr: str,
    fpath: str,
    orig_size: int,
    align: str,
    occ: np.ndarray | None = None,
    arr: np.ndarray | None = None,
    g_low: dict | None = None,
) -> tuple[str, list[int], list[str], int]:
    """v2.11.1 (5J): ratunek dla napisu, który po standardowym `fit_in_frame` + B2 ma `< min_sz` (8 px / 6 px).

    Kolejno próbuje:
      (a) podziału na 2 linie w ramce poszerzonej w pionie o wolne jednolite tło (`max_factor=1.45`),
          a gdy ramka była zablokowana w poziomie wyłącznie przez 1–2 px styk marginesu z sąsiadem nad/pod
          (np. `FRONT` nad `VIEW`), przycina styk marginesu do wysokości liter i poszerza w bok po wolnym tle,
      (b) skrótu TYLKO jeśli glosariusz (`g_low`) zna krótszy wariant dla źródła lub tłumaczenia.

    Zwraca `(wybrany_tekst, nowa_ramka, linie_renderu, rozmiar_czcionki)`.
    """
    min_sz = min_readable_font_size(b, orig_size)
    cur_frame = [int(v) for v in frame]
    fx0, fy0, fx1, fy1 = cur_frame
    lines_out, best_sz = fit_in_frame(tr, max(1, fx1 - fx0), max(1, fy1 - fy0), fpath, orig_size, align)
    if best_sz >= min_sz:
        return tr, cur_frame, lines_out, best_sz

    # (a) Podział na 2 linie w ramce poszerzonej o wolne jednolite tło
    if occ is not None and arr is not None and not b.get("bg_gradient"):
        words = tr.split()
        # (a1) szersze poszerzenie w pionie (do 1.45 * h) dla 2 linii
        if len(words) >= 2:
            fy_ext = grow_frame_y(cur_frame, b, occ, arr, max_factor=1.45)
            if fy_ext != cur_frame:
                ew, eh = max(1, fy_ext[2] - fy_ext[0]), max(1, fy_ext[3] - fy_ext[1])
                for sz in range(max(min_sz, orig_size), min_sz - 1, -1):
                    l2 = _wrap(words, 2, fpath, sz)
                    lay2 = render_lines(l2, fpath, sz, align, (0, 0, 0))
                    if lay2.width <= ew and lay2.height <= eh:
                        return tr, fy_ext, l2, sz
                l_any, sz_any = fit_in_frame(tr, ew, eh, fpath, orig_size, align)
                if sz_any > best_sz:
                    cur_frame, lines_out, best_sz = fy_ext, l_any, sz_any
                    if best_sz >= min_sz:
                        return tr, cur_frame, lines_out, best_sz

        # (a2) odblokowanie 1-2 px styku pionowego marginesu z sąsiadem nad/pod (bez wchodzenia w cudze ramki!)
        bx0, by0, bx1, by1 = (int(v) for v in b["box"])
        others = b.get("_other_boxes") or []
        ty0, ty1 = cur_frame[1], cur_frame[3]
        for ob in others:
            ox0, oy0, ox1, oy1 = (int(v) for v in ob[:4])
            if ox1 <= cur_frame[0] - 64 or ox0 >= cur_frame[2] + 64:
                continue
            if oy0 < ty0 <= oy1 + 1 and oy1 <= by0:
                ty0 = max(ty0, oy1)
            if oy0 - 1 <= ty1 < oy1 and oy0 >= by1:
                ty1 = min(ty1, oy0)
        if ty1 - ty0 >= max(8, by1 - by0) and (ty0 > cur_frame[1] or ty1 < cur_frame[3]):
            b_tmp = dict(b, frame=[cur_frame[0], ty0, cur_frame[2], ty1])
            fg_x = grow_frame(b_tmp, occ, arr, align)
            if len(words) >= 2:
                fg_x = grow_frame_y(fg_x, b_tmp, occ, arr, max_factor=1.45)
            l_x, sz_x = fit_in_frame(tr, max(1, fg_x[2] - fg_x[0]), max(1, fg_x[3] - fg_x[1]), fpath, orig_size, align)
            if sz_x > best_sz:
                cur_frame, lines_out, best_sz = fg_x, l_x, sz_x
                if best_sz >= min_sz:
                    return tr, cur_frame, lines_out, best_sz

    # (b) Skrót TYLKO jeśli glosariusz go zna
    if g_low:
        src_key = (b.get("text") or "").strip().lower()
        tr_key = tr.strip().lower()
        for cand in (g_low.get(src_key), g_low.get(tr_key)):
            if not cand or len(cand.strip()) >= len(tr.strip()):
                continue
            c_txt = cand.strip()
            if (b.get("text") or "").isupper():
                c_txt = c_txt.upper()
            fx0, fy0, fx1, fy1 = cur_frame
            lc, szc = fit_in_frame(c_txt, max(1, fx1 - fx0), max(1, fy1 - fy0), fpath, orig_size, align)
            if szc >= min_sz:
                return c_txt, cur_frame, lc, szc

    return tr, cur_frame, lines_out, best_sz


# v2.9.2 (4B): rozklad wieloliniowego tytulu okladki jako jednej calosci
_TITLE_STOP = frozenset({"THE", "OF", "A", "AN", "AND"})


def split_title_lines(tr_text: str, orig_lines: list[str], font_path: str, ref_size: int = 48) -> list[str]:
    """v2.9.2 (4B.2): dzieli przetlumaczony tytul na n linii docelowych (liczba linii 'tresciowych'
    oryginalu bez samych THE/OF/A/AN/AND, maks. tyle ile bylo) o mozliwie wyrownanych szerokosciach."""
    cleaned = (tr_text or "").strip()
    # usun ewentualne separatory ' / ' lub ' / - / ' jesli model wstawil je w stylu starego formatu
    cleaned = None if not cleaned else " ".join(
        tok for tok in cleaned.replace("/", " ").split() if tok not in ("-", "–", "—")
    )
    words = [w for w in (cleaned or "").split() if w]
    if not words:
        return []
    n_content = sum(1 for s in orig_lines if (s or "").strip() and (s or "").strip().upper() not in _TITLE_STOP)
    n_target = max(1, min(len(orig_lines) or 1, n_content if n_content > 0 else (len(orig_lines) or 1)))
    n_target = min(n_target, len(words))
    if n_target <= 1 or len(words) <= 1:
        return [" ".join(words)]
    w_arr = [_width(w, font_path, ref_size) for w in words]
    sp = _width(" ", font_path, ref_size)

    def wid(i: int, j: int) -> float:
        return sum(w_arr[i:j]) + sp * max(0, j - i - 1)

    total_w = sum(w_arr) + sp * max(0, len(words) - n_target)
    mean_w = total_w / float(n_target)
    m = len(words)
    INF = 1e30
    best = [[(INF, INF)] * (m + 1) for _ in range(n_target + 1)]
    cut = [[0] * (m + 1) for _ in range(n_target + 1)]
    best[0][0] = (0.0, 0.0)
    for k in range(1, n_target + 1):
        for j in range(k, m - (n_target - k) + 1):
            for i in range(k - 1, j):
                prev_var, prev_max = best[k - 1][i]
                if prev_var >= INF:
                    continue
                seg_w = wid(i, j)
                cand = (prev_var + (seg_w - mean_w) ** 2, max(prev_max, seg_w))
                if cand < best[k][j]:
                    best[k][j] = cand
                    cut[k][j] = i
    res: list[str] = []
    j = m
    for k in range(n_target, 0, -1):
        i = cut[k][j]
        res.append(" ".join(words[i:j]))
        j = i
    return res[::-1]


def title_chain_align(chain_blocks: list[dict], W_img: int = 0) -> str:
    """v2.9.2 (4B.2): wyrownanie poziome lancucha tytulu (srodki linii w +-5% szerokosci -> 'center')."""
    if not chain_blocks:
        return "center"
    xs0 = [float(b["box"][0]) for b in chain_blocks]
    xs1 = [float(b["box"][2]) for b in chain_blocks]
    cxs = [(a + c) / 2.0 for a, c in zip(xs0, xs1)]
    ref_w = float(W_img) if W_img > 0 else max(1.0, max(xs1) - min(xs0))
    mean_cx = float(np.mean(cxs))
    if max(abs(c - mean_cx) for c in cxs) <= 0.05 * ref_w:
        return "center"
    mean_x0 = float(np.mean(xs0))
    if max(abs(x - mean_x0) for x in xs0) <= 0.05 * ref_w:
        return "left"
    mean_x1 = float(np.mean(xs1))
    if max(abs(x - mean_x1) for x in xs1) <= 0.05 * ref_w and (max(xs0) - min(xs0)) <= 0.20 * ref_w:
        return "right"
    return "staggered"


def fit_title_chain(lines_txt: list[str], slot_widths: list[int], total_h: int,
                    font_path: str, start_size: int) -> int:
    """v2.9.2 (4B.2): JEDNA wspolna wielkosc czcionki dla calego lancucha — najwieksza mieszczaca sie
    jednoczesnie we wszystkich liniach docelowych i w wysokosci przydzielonych pasow."""
    if not lines_txt:
        return max(5, start_size)
    n = len(lines_txt)
    slot_h = float(max(1, total_h)) / float(n)
    max_line_h = max(6, int(0.95 * slot_h)) if n > 1 else max(6, int(total_h))
    widths = [max(8, int(w)) for w in (slot_widths or [100] * n)]
    if len(widths) < n:
        widths += [widths[-1]] * (n - len(widths))
    for size in range(max(5, int(start_size)), 4, -1):
        ok = True
        for t, w_lim in zip(lines_txt, widths):
            lay = render_lines([t], font_path, size, "center", (0, 0, 0))
            if lay.width > w_lim or lay.height > max_line_h:
                ok = False
                break
        if ok:
            return size
    return 5


def layout_title_chain(tr_text: str, chain_blocks: list[dict], font_path: str, W_img: int = 0,
                       other_frames: list | None = None, occ: np.ndarray | None = None,
                       arr: np.ndarray | None = None) -> dict:
    """v2.9.2 (4B.2): wyznacza podzial linii, wspolny rozmiar czcionki i pozycje (px, py) w SUMIE obszaru lancucha."""
    orig_lines = [b.get("text", "") for b in chain_blocks]
    content_blocks = [b for b in chain_blocks if (b.get("text") or "").strip().upper() not in _TITLE_STOP]
    if not content_blocks:
        content_blocks = list(chain_blocks)
    orig_sizes = [
        calibrate_size(l.get("text") or b.get("text", ""), l["box"][3] - l["box"][1], font_path)
        for b in content_blocks for l in b.get("lines", []) if (l.get("text") or b.get("text"))
    ]
    orig_size = int(round(float(np.median(orig_sizes)))) if orig_sizes else 36
    lines_txt = split_title_lines(tr_text, orig_lines, font_path, ref_size=orig_size)
    align = title_chain_align(chain_blocks, W_img)
    frames = [b.get("frame") or b["box"] for b in chain_blocks]
    ux0, uy0 = int(min(f[0] for f in frames)), int(min(f[1] for f in frames))
    ux1, uy1 = int(max(f[2] for f in frames)), int(max(f[3] for f in frames))
    total_h = max(1, uy1 - uy0)
    n = max(1, len(lines_txt))
    slot_h = float(total_h) / float(n)
    axis_cx = float(np.median([(b["box"][0] + b["box"][2]) / 2.0 for b in chain_blocks]))
    axis_x0 = int(round(float(np.median([b["box"][0] for b in chain_blocks]))))
    axis_x1 = int(round(float(np.median([b["box"][2] for b in chain_blocks]))))
    others = [ob[:4] for ob in (other_frames or []) if ob and len(ob) >= 4]
    can_grow = (occ is not None and arr is not None and align != "staggered"
                and not any(b.get("bg_gradient") for b in chain_blocks))
    bg = np.array(content_blocks[0].get("bg", (0, 0, 0)), dtype=int)
    W_arr = occ.shape[1] if occ is not None else (W_img or ux1)
    H_arr = occ.shape[0] if occ is not None else uy1

    max_cb_h = max((cb["box"][3] - cb["box"][1] for cb in content_blocks), default=int(slot_h))
    slot_spans: list[tuple[int, int, float]] = []
    for k in range(n):
        cy = uy0 + (k + 0.5) * slot_h
        half_b = max(6, min(int(0.36 * slot_h), int(0.50 * max_cb_h)))
        by0 = max(0, min(H_arr - 1, int(round(cy - half_b))))
        by1 = max(by0 + 1, min(H_arr, int(round(cy + half_b))))
        if align == "staggered":
            cb = content_blocks[min(k, len(content_blocks) - 1)]
            cf = cb.get("frame") or cb["box"]
            sx0, sx1 = int(cf[0]), int(cf[2])
        else:
            sx0, sx1 = ux0, ux1
            if can_grow:
                maxgrow = int(0.55 * (ux1 - ux0))
                gap = 4
                gl = 0
                while gl < maxgrow and sx0 - 1 - gl >= 0:
                    c = sx0 - 1 - gl
                    if occ[by0:by1, c].any():
                        break
                    if not (np.abs(arr[by0:by1, c].astype(int) - bg).max(axis=-1) <= 28).all():
                        break
                    if any(ox0 <= c < ox1 and oy0 < by1 and oy1 > by0 for ox0, oy0, ox1, oy1 in others):
                        break
                    gl += 1
                gr = 0
                while gr < maxgrow and sx1 + gr < W_arr:
                    c = sx1 + gr
                    if occ[by0:by1, c].any():
                        break
                    if not (np.abs(arr[by0:by1, c].astype(int) - bg).max(axis=-1) <= 28).all():
                        break
                    if any(ox0 <= c < ox1 and oy0 < by1 and oy1 > by0 for ox0, oy0, ox1, oy1 in others):
                        break
                    gr += 1
                sx0 -= max(0, gl - gap)
                sx1 += max(0, gr - gap)
        for ox0, oy0, ox1, oy1 in others:
            if oy1 <= by0 or oy0 >= by1:
                continue
            if ox1 <= axis_cx and ox1 > sx0:
                sx0 = min(ux0, max(sx0, int(ox1) + 2)) if ox1 <= ux0 else max(sx0, int(ox1) + 2)
            elif ox0 >= axis_cx and ox0 < sx1:
                sx1 = max(ux1, min(sx1, int(ox0) - 2)) if ox0 >= ux1 else min(sx1, int(ox0) - 2)
        if align == "center":
            half_w = max(8.0, min(axis_cx - sx0, sx1 - axis_cx))
            sx0, sx1 = int(round(axis_cx - half_w)), int(round(axis_cx + half_w))
        slot_spans.append((sx0, max(sx0 + 10, sx1), cy))

    common_size = fit_title_chain(lines_txt, [sx1 - sx0 for sx0, sx1, _ in slot_spans],
                                  total_h, font_path, orig_size)
    placements: list[dict] = []
    for k, (t, (sx0, sx1, cy)) in enumerate(zip(lines_txt, slot_spans)):
        w_est, h_est = render_lines([t], font_path, common_size, "center", (0, 0, 0)).size
        py = max(uy0, min(int(round(cy - h_est / 2.0)), max(uy0, uy1 - h_est)))
        if align == "left":
            px = axis_x0
        elif align == "right":
            px = axis_x1 - w_est
        elif align == "staggered":
            cb = content_blocks[min(k, len(content_blocks) - 1)]
            px = (cb["box"][0] + cb["box"][2] - w_est) // 2
        else:
            px = int(round(axis_cx - w_est / 2.0))
        px = max(sx0, min(px, max(sx0, sx1 - w_est)))
        placements.append({"text": t, "px": int(px), "py": int(py), "slot": (sx0, sx1)})
    return {
        "lines": lines_txt,
        "size": common_size,
        "orig_size": orig_size,
        "align": align,
        "union_frame": [ux0, uy0, ux1, uy1],
        "placements": placements,
        "content_blocks": content_blocks,
    }



def calibrate_size(text: str, ink_h: int, path: str) -> int:
    """Rozmiar czcionki, przy którym oryginalny napis ma taką wysokość pikseli jak na obrazku."""
    lay = render_lines([text], path, 100, "left", (0, 0, 0))
    # v2.8.0: gdy warstwa jest pusta (1x1), nie zwracaj 100*ink_h (chroni przed serią gigantycznych bitmap)
    if lay.height <= 2:
        return max(6, int(ink_h))
    return max(6, min(int(max(6, ink_h) * 3), int(round(100 * ink_h / lay.height))))



def font_mask_iou(mask_crop: np.ndarray, text: str, font_path: str) -> float:
    """v2.9.4 (4D.2): wyrenderuj odczytany oryginal dana rodzina czcionki i oblicz IoU z maska atramentu
    po ciasnym dopasowaniu prostokatow ograniczajacych (bbox)."""
    t = (text or "").strip()
    if not t or _RE_CJK.search(t) or _RE_RTL.search(t):
        return 0.0
    if mask_crop is None or mask_crop.ndim != 2 or not mask_crop.any():
        return 0.0
    ys, xs = np.where(mask_crop)
    m = mask_crop[int(ys.min()):int(ys.max()) + 1, int(xs.min()):int(xs.max()) + 1]
    mh, mw = m.shape
    if mh < 6 or mw < 6:
        return 0.0
    lay_a = render_lines([t], font_path, max(24, min(240, mh)), "left", (0, 0, 0)).getchannel("A")
    bb = lay_a.getbbox()
    if not bb:
        return 0.0
    g = lay_a.crop(bb).resize((mw, mh), Image.Resampling.BILINEAR)
    gm = np.asarray(g) > 96
    union = int((m | gm).sum())
    return float(int((m & gm).sum())) / float(max(1, union))


def pick_bold(text: str, line: dict, fonts: dict, size_cache: dict,
              ink_arr: np.ndarray | None = None) -> str:
    """Pogrubienie i rodzina kroju (v2.9.4 4D.2: dla blokow h >= 24 px wybor miedzy bezszeryfowa
    a szeryfowa rodzina przez IoU wyrenderowanego oryginalu z maska atramentu; mniejsze -> bezszeryfowe)."""
    x0, y0, x1, y1 = line["box"]
    lh = y1 - y0
    ink_dens = sum(c["n"] for c in line.get("comps", [])) / max(1, (x1 - x0) * lh)
    p_reg = fonts["regular"]
    p_bold = fonts.get("bold", p_reg)
    s_ = calibrate_size(text, lh, p_reg)
    lay = np.asarray(render_lines([text], p_reg, s_, "left", (0, 0, 0)).getchannel("A")) > 45
    ref = lay.mean() if lay.size else 0
    size_cache[p_reg] = s_
    is_bold = bool(ref and ink_dens > 1.15 * ref)
    chosen = p_bold if is_bold else p_reg
    if is_bold:
        size_cache[p_bold] = calibrate_size(text, lh, p_bold)

    p_ser = fonts.get("serif", p_reg)
    p_ser_b = fonts.get("serif_bold", p_ser)
    if lh >= 24 and ink_arr is not None and p_ser != p_reg and text and not (_RE_CJK.search(text) or _RE_RTL.search(text)):
        H_m, W_m = ink_arr.shape[:2]
        mc = ink_arr[max(0, int(y0)):min(H_m, int(y1)), max(0, int(x0)):min(W_m, int(x1))]
        if mc.size > 0 and mc.any():
            iou_sr = font_mask_iou(mc, text, p_reg)
            iou_sb = font_mask_iou(mc, text, p_bold) if p_bold != p_reg else iou_sr
            iou_tr = font_mask_iou(mc, text, p_ser)
            iou_tb = font_mask_iou(mc, text, p_ser_b) if p_ser_b != p_ser else iou_tr
            if max(iou_tr, iou_tb) > max(iou_sr, iou_sb) + 0.04:
                chosen = p_ser_b if (is_bold or iou_tb > iou_tr + 0.02) else p_ser
                size_cache[chosen] = calibrate_size(text, lh, chosen)
    return chosen



def upscale(im: Image.Image, target_h: int = 48) -> Image.Image:
    if im.height < target_h:
        sc = target_h / max(1, im.height)
        im = im.resize((max(1, int(im.width * sc)), target_h), Image.Resampling.LANCZOS)
    return im



def build_mosaic(crops: list[Image.Image], start: int) -> Image.Image:
    rows = []
    for c in crops:
        c = upscale(c.convert("RGB"), 44)
        if c.height > 72:
            c = c.resize((max(1, int(c.width * 72 / c.height)), 72), Image.Resampling.LANCZOS)
        # v2.8.0: pojedynczy bardzo szeroki wycinek nie może przeskalować całej mozaiki powyżej max_side=1600
        if c.width > 1480:
            c = c.resize((1480, max(1, int(c.height * 1480 / c.width))), Image.Resampling.LANCZOS)
        rows.append(c)
    tag_w, gap = 80, 14
    W = tag_w + max(r.width for r in rows) + 20
    H = sum(r.height for r in rows) + gap * (len(rows) + 1)
    m = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(m)
    f = _font(font_candidates()["bold"], 22)
    y = gap
    for k, r in enumerate(rows):
        d.text((6, y + r.height / 2), f"[{start + k + 1}]", font=f, fill=(0, 70, 200), anchor="lm")
        m.paste(r, (tag_w, y))
        y += r.height + gap
        d.line((0, y - gap // 2, W, y - gap // 2), fill=(210, 210, 210))
    return m



def reading_fits(b: dict, font_path: str) -> bool:
    """Zabezpieczenie przed zmyślonym odczytem (fala, cząsteczka, skośny napis): odczytany tekst
    wyrenderowany w wysokości linii musi mieć podobną szerokość jak linia na obrazku."""
    for l in b["lines"]:
        t = l.get("text", "")
        if not t or _RE_CJK.search(t) or _RE_RTL.search(t):
            continue  # v2.4: Arial nie ma glifów CJK/AR — pomijamy porównanie szerokości
        x0, y0, x1, y1 = l["box"]
        size = calibrate_size(t, y1 - y0, font_path)
        w = render_lines([t], font_path, size, "left", (0, 0, 0)).width
        r = w / max(1, x1 - x0)
        if r < 0.35 or r > 2.8:
            return False
    return True



# ===========================================================================
# Raport, podgląd wykrywania
# ===========================================================================
INCOMPLETE_INSTR_STATUS = "niepełna instrukcja — oryginał"

STATUS_COL = {"przetłumaczono": (0, 170, 60), "do tłumaczenia": (0, 120, 255), "bez zmian": (140, 140, 140),
              "część nieprzetłumaczonego tytułu": (255, 60, 160),
              "niepełna instrukcja — oryginał": (235, 95, 55),
              "za mała czcionka — oryginał": (190, 130, 40),
              "tło niejednolite": (220, 30, 30), "brak tekstu": (255, 140, 0), "brak tłumaczenia": (255, 140, 0)}



def draw_overlay(img: Image.Image, rec: dict, path: str) -> None:
    im = img.copy()
    d = ImageDraw.Draw(im)
    for n, b in enumerate(rec["blocks"], 1):
        col = STATUS_COL.get(b["status"], (140, 140, 140))
        d.rectangle(tuple(b["frame"]), outline=col, width=2)
        d.text((b["frame"][0], max(0, b["frame"][1] - 11)), str(n), fill=col)
        ang = b.get("angle")
        if ang is None and b.get("vmode") in ("cw", "ccw"):
            ang = 90 if b["vmode"] == "cw" else 270
        if ang is not None:
            import math
            fx0, fy0, fx1, fy1 = b["frame"]
            cx, cy = (fx0 + fx1) / 2, (fy0 + fy1) / 2
            L = max(14, 0.6 * max(fx1 - fx0, fy1 - fy0))
            rad = math.radians(-ang)
            dx, dy = math.cos(rad), -math.sin(rad)
            ex, ey = cx + L * dx, cy + L * dy
            vio = (160, 60, 220)
            if b.get("poly"):
                d.polygon(b["poly"], outline=vio, width=2)
            d.line((cx, cy, ex, ey), fill=vio, width=2)
            head = max(5, min(10, L * 0.25))
            for sgn in (-1, 1):
                a_h = rad + math.pi + sgn * 0.5
                d.line((ex, ey, ex + head * math.cos(a_h), ey - head * math.sin(a_h)), fill=vio, width=2)
            d.text((int(ex) + 3, int(ey) - 6), f"{ang}°", fill=vio)
    im.thumbnail((1400, 1400))
    im.save(path, quality=88)



def write_report(out_dir: str, results: list[dict], meta: dict) -> str:
    esc = html.escape
    secs = []
    for r in results:
        rows = "".join(
            f"<tr><td>{n}</td><td>{esc(b.get('text', ''))}</td><td>{esc(b.get('translation', '') or '')}</td>"
            f"<td style='color:rgb{STATUS_COL.get(b['status'], (140, 140, 140))}'>{esc(b['status'])}</td>"
            f"<td>{(str(b['size']) + ' / ' + str(b['orig_size']) + ' px') if b.get('size') else ''}</td></tr>"
            for n, b in enumerate(r["blocks"], 1))
        imgs = "".join(f"<figure><img src='{esc(r[k])}'><figcaption>{c}</figcaption></figure>"
                       for k, c in (("thumb_in", "oryginał + ramki"), ("thumb_out", "po tłumaczeniu")) if r.get(k))
        secs.append(f"<section><h3>{esc(r['file'])}</h3>{'<p class=err>' + esc(r['error']) + '</p>' if r['error'] else ''}"
                    f"<div class=row>{imgs}</div><table><tr><th>#</th><th>oryginał</th><th>tłumaczenie</th>"
                    f"<th>status</th><th>czcionka / oryg.</th></tr>{rows}</table></section>")
    s = meta["summary"]
    page = ("<!DOCTYPE html><html lang=pl><head><meta charset=utf-8><title>AIOCR raport</title><style>"
            "body{background:#0b1526;color:#e0e0e0;font-family:Segoe UI,Arial,sans-serif;margin:20px}"
            "h1{color:#00e5ff}section{background:#122542;border:1px solid #1e3a5f;border-radius:8px;padding:12px;margin:14px 0}"
            ".row{display:flex;gap:12px}figure{margin:0;flex:1}img{max-width:100%;background:#fff;border:1px solid #1e3a5f}"
            "figcaption{font-size:12px;color:#8ab4d0}table{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px}"
            "td,th{border:1px solid #1e3a5f;padding:3px 6px;text-align:left}.err{color:#ff5555}</style></head><body>"
            f"<h1>{esc(meta.get('app', ''))} v{meta.get('version', '')}</h1><p>Odczyt: <b>{esc(meta['vision_model'])}</b> · tłumacz: "
            f"<b>{esc(meta['translate_model'])}</b> · język: <b>{esc(meta['target_lang'])}</b> · {esc(meta['started'])}</p>"
            f"<p>Ilustracji: <b>{s['images']}</b> · zmienionych: <b>{s['changed']}</b> · napisów przetłumaczonych: "
            f"<b>{s['translated']}</b> z {s['blocks']} wykrytych · czas: {s['seconds']:.0f} s</p>"
            + "".join(secs) + "</body></html>")
    p = os.path.join(out_dir, "raport.html")
    with open(p, "w", encoding="utf-8") as f:
        f.write(page)
    return p
