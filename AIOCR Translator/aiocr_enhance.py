"""AQUARIUS CODEX PRO — AIOCR · POPRAWA JAKOŚCI PRZED DETEKCJĄ I AUDYT OBRAZKA (v2.10.1, Plan 5).

Czysta matematyka (Pillow, numpy, opcjonalnie OpenCV) — bez dodatkowego modelu AI i bez VRAM.
Detekcja i odczyt mogą pracować na ulepszonej kopii, natomiast wpisywanie tłumaczenia
zawsze odbywa się na oryginale (ze współrzędnymi przeliczonymi z powrotem).
Kolejność importów (acykliczna): filters -> render -> detect -> enhance -> main.
"""

from __future__ import annotations

from PIL import Image, ImageFilter, ImageOps
import colorsys
import math
import numpy as np
import os

try:
    import cv2
except Exception:  # pragma: no cover - srodowisko bez OpenCV
    cv2 = None

from aiocr_detect import (
    _angle_diff_180,
    _dark_bg_ok,
    _inter,
    _polys_overlap,
    _slide,
    ink_mask,
    label_components,
)
from aiocr_render import angled_bg_of, background_of, frame_of, is_gradient_bg

# ===========================================================================
# 5A.1 — POMIARY JAKOŚCI OBRAZKA (bez AI)
# ===========================================================================
MAX_UPSCALE_SIDE = 4000
_MEASURE_MAX_SIDE = 900


def _median_bg_rgb(arr: np.ndarray) -> tuple[int, int, int]:
    """Dominujący kolor tła jako mediana kanałów RGB."""
    med = np.median(arr.reshape(-1, 3), axis=0)
    return (int(round(float(med[0]))), int(round(float(med[1]))), int(round(float(med[2]))))


def _estimate_letter_height(rgb: Image.Image, dark_ratio: float) -> float:
    """Szybkie oszacowanie mediany wysokości liter (w px oryginału) przez ink_mask + label_components
    na pomniejszonej kopii (dłuższy bok <= 900 px)."""
    W, H = rgb.size
    long_side = max(W, H)
    if long_side <= 0:
        return 0.0
    scale = min(1.0, float(_MEASURE_MAX_SIDE) / float(long_side))
    if scale < 1.0:
        sw, sh = max(1, int(round(W * scale))), max(1, int(round(H * scale)))
        small = rgb.resize((sw, sh), Image.Resampling.BILINEAR)
    else:
        sw, sh = W, H
        small = rgb

    def _collect(im: Image.Image) -> list[int]:
        mask = ink_mask(im, k=15)
        _, comps = label_components(mask)
        hs: list[int] = []
        max_h = max(16.0, 0.25 * float(sh))
        for c in comps:
            h = c["y1"] - c["y0"]
            w = c["x1"] - c["x0"]
            if h < 3 or h > max_h or w < 1:
                continue
            dens = c["n"] / float(max(1, w * h))
            if 0.15 * h <= w <= 5.0 * h and 0.12 <= dens <= 0.85:
                hs.append(int(h))
        return hs

    hs_norm = _collect(small)
    hs_best = hs_norm
    if dark_ratio >= 0.45 or len(hs_norm) < 5:
        hs_inv = _collect(ImageOps.invert(small))
        if len(hs_inv) > len(hs_best):
            hs_best = hs_inv
    if not hs_best:
        return 0.0
    return float(np.median(hs_best)) / scale


def measure(img: Image.Image) -> dict:
    """v2.10.1 (5A): zestaw pomiarów jakości obrazka bez użycia modeli AI.

    Zwraca słownik:
      - width, height, short_side, long_side (px)
      - contrast: odchylenie standardowe jasności (0..128)
      - sharpness: wariancja dyskretnego Laplasjanu (numpy)
      - saturation: średnie nasycenie S z HSV w skali 0..1
      - bg_saturation: nasycenie S dominującego koloru tła w skali 0..1
      - dark_ratio: udział pikseli o jasności < 100 (0..1)
      - bg_rgb: dominujący kolor tła (mediana RGB)
      - letter_h_med: szacowana mediana wysokości liter w px oryginału
    """
    rgb = img.convert("RGB") if img.mode != "RGB" else img
    W, H = rgb.size
    arr = np.asarray(rgb, dtype=np.uint8)
    gray = np.asarray(rgb.convert("L"), dtype=np.float32)

    contrast = float(gray.std()) if gray.size else 0.0
    if H >= 3 and W >= 3:
        lap = (
            gray[:-2, 1:-1]
            + gray[2:, 1:-1]
            + gray[1:-1, :-2]
            + gray[1:-1, 2:]
            - 4.0 * gray[1:-1, 1:-1]
        )
        sharpness = float(lap.var())
    else:
        sharpness = 0.0

    hsv_s = np.asarray(rgb.convert("HSV"), dtype=np.float32)[:, :, 1]
    saturation = float(hsv_s.mean() / 255.0) if hsv_s.size else 0.0
    dark_ratio = float((gray < 100.0).mean()) if gray.size else 0.0
    bg_rgb = _median_bg_rgb(arr) if arr.size else (255, 255, 255)
    _, bg_s, _ = colorsys.rgb_to_hsv(bg_rgb[0] / 255.0, bg_rgb[1] / 255.0, bg_rgb[2] / 255.0)
    letter_h_med = _estimate_letter_height(rgb, dark_ratio)

    return {
        "width": int(W),
        "height": int(H),
        "short_side": int(min(W, H)),
        "long_side": int(max(W, H)),
        "contrast": round(contrast, 2),
        "sharpness": round(sharpness, 2),
        "saturation": round(saturation, 4),
        "bg_saturation": round(float(bg_s), 4),
        "dark_ratio": round(dark_ratio, 4),
        "bg_rgb": list(bg_rgb),
        "letter_h_med": round(letter_h_med, 2),
    }


# ===========================================================================
# 5A.2 — FILTRY (czyste operacje na kopii, oryginał nietknięty)
# ===========================================================================
_RESAMPLE_METHODS = {
    "lanczos": Image.Resampling.LANCZOS,
    "bicubic": Image.Resampling.BICUBIC,
    "bilinear": Image.Resampling.BILINEAR,
}


def upscale(img: Image.Image, factor: float, method: str = "lanczos",
            max_side: int = MAX_UPSCALE_SIDE) -> tuple[Image.Image, float]:
    """v2.10.1 (5A): powiększenie obrazu z limitem dłuższego boku (domyślnie 4000 px).
    Zwraca (nowy_obraz, rzeczywista_skala). Oryginał pozostaje nietknięty."""
    W, H = img.size
    long_side = max(W, H)
    f = float(factor)
    if long_side <= 0 or f <= 1.0 or long_side >= max_side:
        return img.copy(), 1.0
    eff = min(f, float(max_side) / float(long_side))
    if eff <= 1.0:
        return img.copy(), 1.0
    nw = max(1, int(round(W * eff)))
    nh = max(1, int(round(H * eff)))
    # twardy limit max_side po zaokrągleniu
    if max(nw, nh) > max_side:
        corr = float(max_side) / float(max(nw, nh))
        nw = max(1, int(round(nw * corr)))
        nh = max(1, int(round(nh * corr)))
    resamp = _RESAMPLE_METHODS.get(str(method or "lanczos").lower(), Image.Resampling.LANCZOS)
    out = img.resize((nw, nh), resamp)
    actual_scale = float(nw) / float(W)
    return out, actual_scale


def clahe_l(img: Image.Image, clip: float = 2.0, tiles: int = 8, log=None) -> Image.Image:
    """v2.10.1 (5A): lokalne wyrównanie histogramu CLAHE na kanale L w przestrzeni LAB.
    Gdy cv2 niedostępne — bezpieczny fallback na ImageOps.autocontrast + komunikat w logu."""
    if cv2 is not None:
        t = max(1, int(tiles))
        clahe = cv2.createCLAHE(clipLimit=float(clip), tileGridSize=(t, t))
        if img.mode == "L":
            arr_l = np.asarray(img, dtype=np.uint8)
            return Image.fromarray(clahe.apply(arr_l), mode="L")
        rgb = img.convert("RGB") if img.mode != "RGB" else img
        arr = np.asarray(rgb, dtype=np.uint8)
        lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        l2 = clahe.apply(l_ch)
        rgb2 = cv2.cvtColor(cv2.merge([l2, a_ch, b_ch]), cv2.COLOR_LAB2RGB)
        return Image.fromarray(rgb2, mode="RGB")
    if callable(log):
        log("   [enhance] brak cv2 — CLAHE zastąpione przez ImageOps.autocontrast")
    src = img.copy() if img.mode in ("L", "RGB") else img.convert("RGB")
    return ImageOps.autocontrast(src)


def unsharp(img: Image.Image, radius: float = 2, percent: int = 120, threshold: int = 3) -> Image.Image:
    """v2.10.1 (5A): wyostrzenie krawędzi liter (Pillow UnsharpMask). Zwraca nowy obraz."""
    src = img.copy() if img.mode in ("L", "RGB") else img.convert("RGB")
    return src.filter(ImageFilter.UnsharpMask(radius=float(radius), percent=int(percent), threshold=int(threshold)))


def color_distance(img: Image.Image, bg_rgb: tuple[int, int, int] | list[int] | None = None) -> Image.Image:
    """v2.10.1 (5A): obraz w skali szarości (mode 'L') = odległość euklidesowa koloru od tła `bg_rgb`.
    Tło ma wartość ~0, a biały lub kolorowy napis (także z szarą obwódką) wyraźnie odstaje (> 50)."""
    rgb = img.convert("RGB") if img.mode != "RGB" else img
    arr = np.asarray(rgb, dtype=np.float32)
    if bg_rgb is None:
        bg_rgb = _median_bg_rgb(np.asarray(rgb, dtype=np.uint8))
    bg = np.asarray(bg_rgb, dtype=np.float32).reshape(1, 1, 3)
    dist = np.linalg.norm(arr - bg, axis=-1)
    out_u8 = np.clip(np.rint(dist), 0, 255).astype(np.uint8)
    return Image.fromarray(out_u8, mode="L")


def close_gaps(mask: np.ndarray, k: int = 2) -> np.ndarray:
    """v2.10.1 (5A): domknięcie morfologiczne drobnych przerw w masce binarnej (bool).
    Zwraca nową tablicę bool; oryginał pozostaje nietknięty."""
    m = np.asarray(mask, dtype=bool)
    kk = int(k)
    if kk <= 0 or m.size == 0:
        return m.copy()
    # okno o szerokości >= kk + 1 (nieparzyste), żeby domykało przerwy do kk pikseli
    kw = (kk + 1) | 1
    if cv2 is not None:
        kern = np.ones((kw, kw), dtype=np.uint8)
        closed = cv2.morphologyEx(np.ascontiguousarray(m, dtype=np.uint8), cv2.MORPH_CLOSE, kern,
                                  borderType=cv2.BORDER_REPLICATE)
        return closed.astype(bool)
    u = m.astype(np.int16)
    dil = _slide(_slide(u, kw, 0, np.maximum), kw, 1, np.maximum)
    ero = _slide(_slide(dil, kw, 0, np.minimum), kw, 1, np.minimum)
    return ero > 0


# ===========================================================================
# 7C — NOWE NARZĘDZIA POPRAWY OBRAZU (odszum, odszum_krawedzie, wyrownaj_tlo, dejpeg, prostuj, gamma)
# ===========================================================================
MAX_WHOLE_UPSCALE_FACTOR = 2.0
MAX_CROP_UPSCALE_FACTOR = 3.0


def odszum(img: Image.Image, h: float = 10.0, log=None) -> Image.Image:
    """v2.11.2 (7C): odszumianie na kanale jasności (`cv2.fastNlMeansDenoising`, siła h np. 5/10/15).
    Oryginał nietknięty; bez cv2 bezpieczny fallback na filtr medianowy 3x3."""
    strength = float(max(1.0, min(30.0, float(h))))
    if cv2 is not None:
        if img.mode == "L":
            arr_l = np.asarray(img, dtype=np.uint8)
            dn = cv2.fastNlMeansDenoising(arr_l, None, strength, 7, 21)
            return Image.fromarray(dn, mode="L")
        rgb = img.convert("RGB") if img.mode != "RGB" else img
        arr = np.asarray(rgb, dtype=np.uint8)
        lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        l_dn = cv2.fastNlMeansDenoising(l_ch, None, strength, 7, 21)
        out = cv2.cvtColor(cv2.merge([l_dn, a_ch, b_ch]), cv2.COLOR_LAB2RGB)
        return Image.fromarray(out, mode="RGB")
    if callable(log):
        log("   [enhance] brak cv2 — odszum zastąpione przez MedianFilter(3)")
    src = img.copy() if img.mode in ("L", "RGB") else img.convert("RGB")
    return src.filter(ImageFilter.MedianFilter(size=3))


def odszum_krawedzie(img: Image.Image, d: int = 7, sigma_color: float = 45.0,
                     sigma_space: float = 45.0, log=None) -> Image.Image:
    """v2.11.2 (7C): filtr bilateralny wygładzający szum tłowy z zachowaniem ostrych krawędzi liter (kolorowe okładki).
    Oryginał nietknięty; bez cv2 bezpieczny fallback na MedianFilter(3)."""
    dd = max(3, min(15, int(d)))
    sc = float(max(5.0, min(150.0, float(sigma_color))))
    ss = float(max(5.0, min(150.0, float(sigma_space))))
    if cv2 is not None:
        if img.mode == "L":
            arr_l = np.asarray(img, dtype=np.uint8)
            bf = cv2.bilateralFilter(arr_l, dd, sc, ss)
            return Image.fromarray(bf, mode="L")
        rgb = img.convert("RGB") if img.mode != "RGB" else img
        arr = np.asarray(rgb, dtype=np.uint8)
        bf = cv2.bilateralFilter(arr, dd, sc, ss)
        return Image.fromarray(bf, mode="RGB")
    if callable(log):
        log("   [enhance] brak cv2 — odszum_krawedzie zastąpione przez MedianFilter(3)")
    src = img.copy() if img.mode in ("L", "RGB") else img.convert("RGB")
    return src.filter(ImageFilter.MedianFilter(size=3))


def wyrownaj_tlo(img: Image.Image, kernel_frac: float = 0.08, typ: str = "",
                 allow_photo: bool = False, log=None) -> Image.Image:
    """v2.11.2 (7C): wyrównanie oświetlenia i pożółkłego papieru przez dzielenie jasności przez oszacowane tło.
    Domyślnie NIE wykonuje się dla typu `zdjecie` (zwraca nienaruszoną kopię)."""
    if str(typ or "").strip().lower() == "zdjecie" and not allow_photo:
        if callable(log):
            log("   [enhance] wyrownaj_tlo pominięte dla typu 'zdjecie'")
        return img.copy()
    W, H = img.size
    if W <= 0 or H <= 0:
        return img.copy()
    kf = float(max(0.03, min(0.25, float(kernel_frac))))

    def _estimate_bg_luma(l_u8: np.ndarray) -> np.ndarray:
        kw = max(25, int(round(min(W, H) * kf)) | 1)
        if cv2 is not None:
            # Szybkie oszacowanie tła w skali 1/2 dla większych obrazów
            if min(W, H) >= 240:
                sw, sh = max(1, W // 2), max(1, H // 2)
                small = cv2.resize(l_u8, (sw, sh), interpolation=cv2.INTER_AREA)
                ks = max(13, (kw // 2) | 1)
                kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ks, ks))
                closed_s = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kern, borderType=cv2.BORDER_REPLICATE)
                blur_s = cv2.GaussianBlur(closed_s, (ks, ks), 0)
                return cv2.resize(blur_s, (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32)
            kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kw, kw))
            closed = cv2.morphologyEx(l_u8, cv2.MORPH_CLOSE, kern, borderType=cv2.BORDER_REPLICATE)
            return cv2.GaussianBlur(closed, (kw, kw), 0).astype(np.float32)
        if callable(log):
            log("   [enhance] brak cv2 — wyrownaj_tlo przez MaxFilter+GaussianBlur")
        div = max(4, min(16, kw // 5))
        sw, sh = max(1, W // div), max(1, H // div)
        im_s = Image.fromarray(l_u8, mode="L").resize((sw, sh), Image.Resampling.BILINEAR)
        im_s = im_s.filter(ImageFilter.MaxFilter(size=5)).filter(ImageFilter.GaussianBlur(radius=2))
        return np.asarray(im_s.resize((W, H), Image.Resampling.BILINEAR), dtype=np.float32)

    if img.mode == "L":
        l_u8 = np.asarray(img, dtype=np.uint8)
        bg = _estimate_bg_luma(l_u8)
        norm = np.clip(np.rint(255.0 * l_u8.astype(np.float32) / np.maximum(bg, 25.0)), 0, 255).astype(np.uint8)
        return Image.fromarray(norm, mode="L")

    rgb = img.convert("RGB") if img.mode != "RGB" else img
    if cv2 is not None:
        arr = np.asarray(rgb, dtype=np.uint8)
        lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        bg = _estimate_bg_luma(l_ch)
        l_norm = np.clip(np.rint(255.0 * l_ch.astype(np.float32) / np.maximum(bg, 25.0)), 0, 255).astype(np.uint8)
        # Osłab również żółty zafarb tła (kanały a,b bliżej neutralnego 128 proporcjonalnie do jasności tła)
        a_clean = np.clip(np.rint(128.0 + (a_ch.astype(np.float32) - 128.0) * 0.85), 0, 255).astype(np.uint8)
        b_clean = np.clip(np.rint(128.0 + (b_ch.astype(np.float32) - 128.0) * 0.70), 0, 255).astype(np.uint8)
        out = cv2.cvtColor(cv2.merge([l_norm, a_clean, b_clean]), cv2.COLOR_LAB2RGB)
        return Image.fromarray(out, mode="RGB")

    arr_f = np.asarray(rgb, dtype=np.float32)
    gray_u8 = np.asarray(rgb.convert("L"), dtype=np.uint8)
    bg = _estimate_bg_luma(gray_u8)[:, :, None]
    out_arr = np.clip(np.rint(255.0 * arr_f / np.maximum(bg, 25.0)), 0, 255).astype(np.uint8)
    return Image.fromarray(out_arr, mode="RGB")


def _is_jpeg_source(img: Image.Image, is_jpeg: bool | None = None, path: str = "") -> bool:
    if is_jpeg is not None:
        return bool(is_jpeg)
    if path:
        return str(path).strip().lower().endswith((".jpg", ".jpeg"))
    fmt = str(getattr(img, "format", "") or "").upper()
    if fmt:
        return fmt in ("JPEG", "JPG")
    # Obraz utworzony w pamięci bez ścieżki i formatu (np. test syntetyczny `dejpeg(im)`) -> wykonaj filtr
    return True


def dejpeg(img: Image.Image, strength: float = 6.0, is_jpeg: bool | None = None,
           path: str = "", log=None) -> Image.Image:
    """v2.11.2 (7C): lekkie wygładzenie granic bloków DCT 8x8 wyłącznie dla obrazów JPG/JPEG.
    Dla plików PNG/innych zwraca nienaruszoną kopię piksel w piksel."""
    if not _is_jpeg_source(img, is_jpeg=is_jpeg, path=path):
        return img.copy()
    W, H = img.size
    if W < 9 or H < 9:
        return img.copy()
    thr = float(max(4.0, min(40.0, float(strength) * 3.5)))
    src_mode = "L" if img.mode == "L" else "RGB"
    work = img.copy() if img.mode == src_mode else img.convert("RGB")
    arr = np.asarray(work, dtype=np.float32).copy()

    # Wygładzenie małych skoków na siatce bloków 8x8 (nie rusza ostrych krawędzi liter > thr)
    if W > 8:
        left = arr[:, 7:-1:8].copy()
        right = arr[:, 8::8].copy()
        n_seams_x = min(left.shape[1], right.shape[1])
        if n_seams_x > 0:
            l_s, r_s = left[:, :n_seams_x], right[:, :n_seams_x]
            diff_x = np.abs(l_s - r_s) if arr.ndim == 2 else np.max(np.abs(l_s - r_s), axis=-1, keepdims=True)
            m_x = diff_x <= thr
            arr[:, 7:7 + 8 * n_seams_x:8] = np.where(m_x, 0.72 * l_s + 0.28 * r_s, l_s)
            arr[:, 8:8 + 8 * n_seams_x:8] = np.where(m_x, 0.28 * l_s + 0.72 * r_s, r_s)
    if H > 8:
        top = arr[7:-1:8, :].copy()
        bot = arr[8::8, :].copy()
        n_seams_y = min(top.shape[0], bot.shape[0])
        if n_seams_y > 0:
            t_s, b_s = top[:n_seams_y, :], bot[:n_seams_y, :]
            diff_y = np.abs(t_s - b_s) if arr.ndim == 2 else np.max(np.abs(t_s - b_s), axis=-1, keepdims=True)
            m_y = diff_y <= thr
            arr[7:7 + 8 * n_seams_y:8, :] = np.where(m_y, 0.72 * t_s + 0.28 * b_s, t_s)
            arr[8:8 + 8 * n_seams_y:8, :] = np.where(m_y, 0.28 * t_s + 0.72 * b_s, b_s)

    out_u8 = np.clip(np.rint(arr), 0, 255).astype(np.uint8)
    if src_mode == "RGB" and cv2 is not None:
        # Lekkie wygładzenie szumu podpróbkowania chrominancji 4:2:0 (kanały a,b w LAB) bez rozmywania jasności L
        lab = cv2.cvtColor(out_u8, cv2.COLOR_RGB2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        a_ch = cv2.GaussianBlur(a_ch, (3, 3), 0.6)
        b_ch = cv2.GaussianBlur(b_ch, (3, 3), 0.6)
        out_u8 = cv2.cvtColor(cv2.merge([l_ch, a_ch, b_ch]), cv2.COLOR_LAB2RGB)
    elif src_mode == "RGB" and callable(log):
        log("   [enhance] brak cv2 — dejpeg wykonano tylko na granicach bloków 8x8")
    return Image.fromarray(out_u8, mode=src_mode)


def gamma(img: Image.Image, g: float = 1.0) -> Image.Image:
    """v2.11.2 (7C): korekcja gamma w zakresie 0.6..1.6 (< 1.0 rozjaśnia, > 1.0 przyciemnia, 1.0 = bez zmian)."""
    gv = float(max(0.6, min(1.6, float(g))))
    src = img.copy() if img.mode in ("L", "RGB") else img.convert("RGB")
    if abs(gv - 1.0) < 1e-6:
        return src
    lut = [int(np.clip(round(255.0 * ((i / 255.0) ** gv)), 0, 255)) for i in range(256)]
    if src.mode == "RGB":
        lut = lut * 3
    return src.point(lut)


def identity_affine_2x3() -> np.ndarray:
    """Jednostkowa macierz afiniczna 2x3."""
    return np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float64)


def invert_affine_2x3(M: np.ndarray) -> np.ndarray:
    """Dokładna odwrotność macierzy afinicznej 2x3."""
    M64 = np.asarray(M, dtype=np.float64)
    A = M64[:, :2]
    t = M64[:, 2:3]
    A_inv = np.linalg.inv(A)
    t_inv = -A_inv @ t
    return np.hstack([A_inv, t_inv])


def compose_affine_2x3(M_second: np.ndarray, M_first: np.ndarray) -> np.ndarray:
    """Składa dwie macierze afiniczne 2x3: najpierw `M_first`, potem `M_second`."""
    M1 = np.vstack([np.asarray(M_first, dtype=np.float64), [0.0, 0.0, 1.0]])
    M2 = np.vstack([np.asarray(M_second, dtype=np.float64), [0.0, 0.0, 1.0]])
    return (M2 @ M1)[:2, :]


def transform_point(x: float, y: float, M: np.ndarray) -> tuple[float, float]:
    """Przekształca punkt `(x, y)` macierzą afiniczną 2x3."""
    M64 = np.asarray(M, dtype=np.float64)
    nx = float(M64[0, 0] * x + M64[0, 1] * y + M64[0, 2])
    ny = float(M64[1, 0] * x + M64[1, 1] * y + M64[1, 2])
    return nx, ny


def estimate_skew_angle(img: Image.Image, max_angle: float = 5.0) -> float:
    """v2.11.2 (7C): szacuje kąt przechyłu całego skanu w zakresie `[-max_angle, +max_angle]` stopni
    przez maksymalizację wariancji rzutu poziomego maski atramentu. Zwraca kąt korekcji (w stopniach),
    o który należy obrócić obraz, aby wyprostować wiersze."""
    lim = float(max(0.5, min(5.0, abs(float(max_angle)))))
    rgb = img.convert("RGB") if img.mode != "RGB" else img
    W, H = rgb.size
    long_side = max(W, H)
    if long_side < 32:
        return 0.0
    sc = min(1.0, 720.0 / float(long_side))
    work = rgb.resize((max(16, int(round(W * sc))), max(16, int(round(H * sc)))), Image.Resampling.BILINEAR) if sc < 1.0 else rgb
    mask_u8 = (ink_mask(work, k=15).astype(np.uint8)) * 255
    if int((mask_u8 > 0).sum()) < 40:
        return 0.0

    mh, mw = mask_u8.shape
    cx, cy = (mw - 1) / 2.0, (mh - 1) / 2.0

    def _score(ang_deg: float) -> float:
        rad = math.radians(ang_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        # obrót o +ang_deg (CCW) wokół środka
        M_inv = np.array([
            [ca, -sa, cx - ca * cx + sa * cy],
            [sa, ca, cy - sa * cx - ca * cy],
        ], dtype=np.float64)
        if cv2 is not None:
            rot = cv2.warpAffine(mask_u8, M_inv, (mw, mh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        else:
            rot = np.asarray(
                Image.fromarray(mask_u8, mode="L").transform(
                    (mw, mh), Image.Transform.AFFINE, tuple(M_inv.reshape(-1)),
                    resample=Image.Resampling.BILINEAR, fillcolor=0
                ),
                dtype=np.uint8,
            )
        proj = rot.astype(np.float32).sum(axis=1)
        # Różniczkowy profil wierszy mocniej nagradza ostre przerwy między liniami tekstu
        diff = np.diff(proj)
        return float(np.var(proj) + 2.0 * np.mean(diff * diff))

    base_sc = _score(0.0)
    best_a = 0.0
    best_sc = base_sc
    for step_i in range(-int(round(lim * 2)), int(round(lim * 2)) + 1):
        a = 0.5 * step_i
        if abs(a) < 1e-6:
            continue
        s = _score(a)
        if s > best_sc:
            best_sc = s
            best_a = a

    # Dogrywka z krokiem 0.1° wokół najlepszego kandydata
    lo = max(-lim, best_a - 0.5)
    hi = min(lim, best_a + 0.5)
    n_fine = int(round((hi - lo) / 0.1))
    for k in range(n_fine + 1):
        a = round(lo + 0.1 * k, 2)
        s = _score(a)
        if s > best_sc:
            best_sc = s
            best_a = a

    if abs(best_a) < 0.25 or best_sc <= base_sc * 1.04:
        return 0.0
    return float(best_a)


def prostuj(img: Image.Image, max_angle: float = 5.0, angle: float | None = None,
            bg_rgb: tuple[int, int, int] | list[int] | None = None,
            expand: bool = True, log=None) -> tuple[Image.Image, np.ndarray]:
    """v2.11.2 (7C): wykrywa i koryguje przechył całego skanu w granicach +-5°.

    Zwraca `(wyprostowany_obraz, M_inv)`, gdzie `M_inv` to macierz 2x3 przeliczająca współrzędne
    `(x_prost, y_prost)` z wyprostowanego obrazu z powrotem na `(x_orig, y_orig)` oryginału
    z dokładnością subpikselową (<= 1 px po zaokrągleniu).
    """
    lim = float(max(0.5, min(5.0, abs(float(max_angle)))))
    ang = float(estimate_skew_angle(img, max_angle=lim)) if angle is None else float(max(-lim, min(lim, float(angle))))
    src_mode = "L" if img.mode == "L" else "RGB"
    work = img.copy() if img.mode == src_mode else img.convert("RGB")
    if abs(ang) < 1e-6:
        return work, identity_affine_2x3()

    W, H = work.size
    rad = math.radians(ang)
    ca, sa = math.cos(rad), math.sin(rad)
    if expand:
        nw = max(1, int(math.ceil(W * abs(ca) + H * abs(sa))))
        nh = max(1, int(math.ceil(W * abs(sa) + H * abs(ca))))
    else:
        nw, nh = W, H

    cx_src, cy_src = (W - 1) / 2.0, (H - 1) / 2.0
    cx_dst, cy_dst = (nw - 1) / 2.0, (nh - 1) / 2.0

    # Macierz prosta (orig -> prostuj, obrót o +ang stopni CCW):
    # x_dst - cx_dst =  ca * (x_src - cx_src) + sa * (y_src - cy_src)
    # y_dst - cy_dst = -sa * (x_src - cx_src) + ca * (y_src - cy_src)
    M_fwd = np.array([
        [ca, sa, cx_dst - ca * cx_src - sa * cy_src],
        [-sa, ca, cy_dst + sa * cx_src - ca * cy_src],
    ], dtype=np.float64)
    M_inv = invert_affine_2x3(M_fwd)

    if src_mode == "L":
        fill_val = int(np.median(np.asarray(work, dtype=np.uint8))) if bg_rgb is None else int(bg_rgb[0])
    else:
        fill_rgb = tuple(int(v) for v in (bg_rgb if bg_rgb is not None else _median_bg_rgb(np.asarray(work, dtype=np.uint8))))
        fill_val = fill_rgb

    if cv2 is not None:
        arr = np.asarray(work, dtype=np.uint8)
        warped = cv2.warpAffine(
            arr, M_inv, (nw, nh),
            flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
            borderMode=cv2.BORDER_CONSTANT, borderValue=fill_val,
        )
        return Image.fromarray(warped, mode=src_mode), M_inv

    if callable(log):
        log("   [enhance] brak cv2 — prostuj przez Image.Transform.AFFINE")
    out = work.transform(
        (nw, nh), Image.Transform.AFFINE, tuple(M_inv.reshape(-1)),
        resample=Image.Resampling.BICUBIC, fillcolor=fill_val,
    )
    return out, M_inv


def map_blocks_with_matrix(blocks: list[dict], M_inv: np.ndarray, W_orig: int, H_orig: int) -> None:
    """Przelicza bloki wykryte na obrazie po transformacji afinicznej (`M_inv`: enh -> orig) z powrotem na oryginał."""
    M64 = np.asarray(M_inv, dtype=np.float64)
    if np.allclose(M64, identity_affine_2x3(), atol=1e-6):
        return
    scale_est = math.hypot(float(M64[0, 0]), float(M64[1, 0]))

    def _map_box(box: list[int]) -> list[int]:
        x0, y0, x1, y1 = float(box[0]), float(box[1]), float(box[2]), float(box[3])
        pts = [transform_point(px, py, M64) for px, py in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bx0 = max(0, min(W_orig - 1, int(round(min(xs)))))
        by0 = max(0, min(H_orig - 1, int(round(min(ys)))))
        bx1 = max(bx0 + 1, min(W_orig, int(round(max(xs)))))
        by1 = max(by0 + 1, min(H_orig, int(round(max(ys)))))
        return [bx0, by0, bx1, by1]

    for b in blocks:
        if "box" in b:
            b["box"] = _map_box(b["box"])
        if b.get("frame"):
            b["frame"] = _map_box(b["frame"])
        if b.get("poly"):
            b["poly"] = [transform_point(float(px), float(py), M64) for px, py in b["poly"]]
        for l in b.get("lines", []):
            if "box" in l:
                l["box"] = _map_box(l["box"])
            if "h" in l:
                l["h"] = max(1, int(round(float(l["h"]) * scale_est)))
            for c in l.get("comps", []):
                cb = _map_box([c["x0"], c["y0"], c["x1"], c["y1"]])
                c["x0"], c["y0"], c["x1"], c["y1"] = cb
                c["w"], c["h"] = max(1, cb[2] - cb[0]), max(1, cb[3] - cb[1])
                if "n" in c:
                    c["n"] = max(1, int(round(float(c["n"]) * scale_est * scale_est)))
            if "glyphs" in l:
                l["glyphs"] = [_map_box(g) for g in l["glyphs"]]


# ===========================================================================
# 5A.3 + 7C — WYKONANIE RECEPTURY
# Kolejność: prostuj -> dejpeg -> odszum -> wyrownaj_tlo/kanał -> gamma -> clahe -> unsharp -> upscale
# Odszumianie ZAWSZE przed wyostrzaniem. `upscale` x3 tylko na wycinku (`is_crop=True`), nie na całym obrazku.
# ===========================================================================
_OP_ORDER = {
    "prostuj": 0,
    "dejpeg": 1,
    "odszum": 2,
    "odszum_krawedzie": 2,
    "wyrownaj_tlo": 3,
    "color_distance": 4,
    "gamma": 5,
    "clahe": 6,
    "unsharp": 7,
    "upscale": 8,
}


def _normalize_step(step) -> dict | None:
    """Zamienia krok receptury (string lub dict) na jednolity słownik {'op': ...}."""
    if isinstance(step, str):
        s = step.strip().lower()
        if not s:
            return None
        if s in ("prostuj", "deskew"):
            return {"op": "prostuj"}
        if s == "dejpeg":
            return {"op": "dejpeg"}
        if s in ("odszum", "denoise"):
            return {"op": "odszum", "h": 10.0}
        if s.startswith("odszum_"):
            suf = s.split("_", 1)[1]
            if suf == "krawedzie":
                return {"op": "odszum_krawedzie"}
            try:
                return {"op": "odszum", "h": float(suf.lstrip("h"))}
            except ValueError:
                return None
        if s in ("odszum_krawedzie", "bilateral"):
            return {"op": "odszum_krawedzie"}
        if s in ("wyrownaj_tlo", "bg_div", "flatten_bg"):
            return {"op": "wyrownaj_tlo"}
        if s in ("color_distance", "colordist", "kanal"):
            return {"op": "color_distance"}
        if s == "gamma":
            return {"op": "gamma", "g": 1.0}
        if s.startswith("gamma_"):
            try:
                return {"op": "gamma", "g": float(s.split("_", 1)[1])}
            except ValueError:
                return None
        if s in ("clahe", "clahe_l"):
            return {"op": "clahe"}
        if s == "unsharp":
            return {"op": "unsharp"}
        if s == "upscale" or s == "upscale_2x":
            return {"op": "upscale", "factor": 2.0}
        if s == "upscale_3x":
            return {"op": "upscale", "factor": 3.0}
        if s.startswith("upscale_"):
            try:
                fac = float(s.split("_", 1)[1].rstrip("x"))
                return {"op": "upscale", "factor": fac}
            except ValueError:
                return None
        return None
    if isinstance(step, dict):
        op = str(step.get("op") or step.get("name") or "").strip().lower()
        if op in ("clahe_l",):
            op = "clahe"
        elif op in ("denoise",):
            op = "odszum"
        elif op in ("bilateral",):
            op = "odszum_krawedzie"
        elif op in ("deskew",):
            op = "prostuj"
        if op not in _OP_ORDER:
            return None
        out = dict(step)
        out["op"] = op
        return out
    return None


def apply_recipe(
    img: Image.Image,
    recipe: list | tuple | None,
    bg_rgb: tuple[int, int, int] | list[int] | None = None,
    log=None,
    typ: str = "",
    path: str = "",
    is_crop: bool = False,
    return_matrix: bool = False,
):
    """v2.10.1 (5A) / v2.11.2 (7C): stosuje recepturę w stałej kolejności `_OP_ORDER`:
    prostuj -> dejpeg -> odszum -> wyrownaj_tlo/kanał -> gamma -> clahe -> unsharp -> upscale.
    Odszumianie zawsze przed wyostrzaniem; `upscale` x3 dozwolone tylko na wycinku (`is_crop=True`).
    Pusta receptura zwraca (kopia_identyczna_piksel_w_piksel, 1.0) [lub + M_inv gdy `return_matrix=True`]."""
    if not recipe:
        if return_matrix:
            return img.copy(), 1.0, identity_affine_2x3()
        return img.copy(), 1.0
    steps = [s for s in (_normalize_step(item) for item in recipe) if s is not None]
    if not steps:
        if return_matrix:
            return img.copy(), 1.0, identity_affine_2x3()
        return img.copy(), 1.0
    steps.sort(key=lambda s: _OP_ORDER[s["op"]])

    cur = img.copy()
    if getattr(img, "format", None) and not getattr(cur, "format", None):
        cur.format = img.format
    total_scale = 1.0
    # M_inv_total mapuje współrzędne z bieżącego `cur` z powrotem na oryginał `img`
    M_inv_total = identity_affine_2x3()

    for st in steps:
        op = st["op"]
        if op == "prostuj":
            cur, m_inv_p = prostuj(
                cur,
                max_angle=float(st.get("max_angle", 5.0)),
                angle=st.get("angle", None),
                bg_rgb=st.get("bg_rgb", bg_rgb),
                expand=bool(st.get("expand", True)),
                log=log,
            )
            M_inv_total = compose_affine_2x3(M_inv_total, m_inv_p)
        elif op == "dejpeg":
            cur = dejpeg(
                cur,
                strength=float(st.get("strength", 6.0)),
                is_jpeg=st.get("is_jpeg", None),
                path=str(st.get("path", path) or ""),
                log=log,
            )
        elif op == "odszum":
            cur = odszum(cur, h=float(st.get("h", 10.0)), log=log)
        elif op == "odszum_krawedzie":
            cur = odszum_krawedzie(
                cur,
                d=int(st.get("d", 7)),
                sigma_color=float(st.get("sigma_color", 45.0)),
                sigma_space=float(st.get("sigma_space", 45.0)),
                log=log,
            )
        elif op == "wyrownaj_tlo":
            cur = wyrownaj_tlo(
                cur,
                kernel_frac=float(st.get("kernel_frac", 0.08)),
                typ=str(st.get("typ", typ) or ""),
                allow_photo=bool(st.get("allow_photo", False)),
                log=log,
            )
        elif op == "color_distance":
            cur = color_distance(cur, bg_rgb=st.get("bg_rgb", bg_rgb))
        elif op == "gamma":
            cur = gamma(cur, g=float(st.get("g", st.get("gamma", 1.0))))
        elif op == "clahe":
            cur = clahe_l(cur, clip=float(st.get("clip", 2.0)), tiles=int(st.get("tiles", 8)), log=log)
        elif op == "unsharp":
            cur = unsharp(
                cur,
                radius=float(st.get("radius", 2)),
                percent=int(st.get("percent", 120)),
                threshold=int(st.get("threshold", 3)),
            )
        elif op == "upscale":
            w_prev, h_prev = cur.size
            req_factor = float(st.get("factor", 2.0))
            max_fac = MAX_CROP_UPSCALE_FACTOR if is_crop else MAX_WHOLE_UPSCALE_FACTOR
            eff_req = min(req_factor, max_fac)
            cur, sc = upscale(
                cur,
                factor=eff_req,
                method=str(st.get("method", "lanczos")),
                max_side=int(st.get("max_side", MAX_UPSCALE_SIDE)),
            )
            total_scale *= sc
            if abs(sc - 1.0) >= 1e-9:
                sx = float(w_prev) / float(max(1, cur.width))
                sy = float(h_prev) / float(max(1, cur.height))
                m_inv_s = np.array([[sx, 0.0, 0.0], [0.0, sy, 0.0]], dtype=np.float64)
                M_inv_total = compose_affine_2x3(M_inv_total, m_inv_s)

    if return_matrix:
        return cur, total_scale, M_inv_total
    return cur, total_scale


# ===========================================================================
# 5B + 7E — AUDYT OBRAZKA: PROSTE REGUŁY Z WYNIKÓW 7D (bez AI, < 0,5 s/obrazek)
# Maks. 2 operacje + ewentualne powiększenie (`upscale_2x`, nigdy `upscale_3x` na całym obrazie).
# ===========================================================================
AUDIT_THRESHOLDS = {
    "letter_h_tiny": 7.0,        # v2.11.2 (7E): < 7 px -> odszum_5 + upscale_2x (nigdy x3 na całym obrazku)
    "letter_h_small": 10.0,      # v2.11.2 (7E): < 10 px -> drobne litery (lekki odszum_5 wg 7D)
    "letter_h_clean": 10.0,      # v2.11.2 (7E): >= 10 px na czystym białym schemacie -> standard (bez 2. przebiegu)
    "short_side_small": 610,     # miękki mały skan (short_side < 610 i sharpness < 600) -> upscale_2x
    "contrast_low": 35.0,        # std jasności < 35 -> clahe
    "sharpness_low": 55.0,       # wariancja Laplasjanu < 55 -> unsharp
    "sharpness_schema": 80.0,    # próg ostrości czystego schematu
    "sharpness_crisp": 600.0,    # powyżej tego progu mały diagram wektorowy nie wymaga upscale_2x
    "sat_high": 0.45,            # średnie S >= 0.45 -> color_distance
    "bg_sat_high": 0.30,         # nasycenie dominującego tła >= 0.30 (np. różowe 0.33) -> color_distance
    "color_bg_min_luma": 50.0,   # bardzo ciemne/czarne tło (< 50) obsługuje przebieg ciemny (inwersja)
    "white_bg_luma": 220.0,      # jasność białego tła dla czystego schematu
}


def split_recipe(recipe: list | tuple | None) -> tuple[list, bool]:
    """Rozdziela recepturę na operacje głównej kopii RGB i flagę dodatkowego przebiegu `color_distance`."""
    main_steps: list = []
    use_cd = False
    for item in (recipe or []):
        st = _normalize_step(item)
        if st is None:
            continue
        if st["op"] == "color_distance":
            use_cd = True
        else:
            main_steps.append(item)
    return main_steps, use_cd


def _classify_image_type(m: dict) -> tuple[str, float]:
    """Klasyfikuje obrazek do jednej z kategorii: schemat|okladka|zdjecie|komiks|tekst."""
    bg = m.get("bg_rgb") or [255, 255, 255]
    bg_luma = 0.299 * float(bg[0]) + 0.587 * float(bg[1]) + 0.114 * float(bg[2])
    sat = float(m.get("saturation", 0.0))
    bg_sat = float(m.get("bg_saturation", 0.0))
    contrast = float(m.get("contrast", 0.0))
    sharp = float(m.get("sharpness", 0.0))
    dark_ratio = float(m.get("dark_ratio", 0.0))
    lh = float(m.get("letter_h_med", 0.0))
    w = int(m.get("width", 0) or m.get("short_side", 0))
    h = int(m.get("height", 0) or m.get("short_side", 0))

    if bg_luma >= 220.0 and bg_sat < 0.12 and sat < 0.20 and dark_ratio < 0.35:
        if sat < 0.03 and h > w * 1.15 and 0.0 < lh < 18.0 and dark_ratio < 0.18:
            return "tekst", 0.80
        return "schemat", 0.85
    if sat >= 0.22 or bg_sat >= 0.25:
        if dark_ratio >= 0.35 or (bg_sat >= 0.25 and contrast >= 45.0):
            return "okladka", 0.78
        if sharp >= 300.0 and contrast >= 40.0:
            return "komiks", 0.72
        return "okladka", 0.70
    if dark_ratio >= 0.45:
        return "okladka", 0.75
    if bg_luma < 210.0 and contrast >= 25.0:
        return "zdjecie", 0.68
    return "tekst", 0.62


def audit_from_measurements(m: dict, path: str = "") -> dict:
    """v2.10.1 (5B) / v2.11.2 (7E): proste reguły doboru receptury z pomiarów `m` (na podstawie wyników 7D Etap 1–2).
    Maksymalnie 2 operacje + ewentualne powiększenie `upscale_2x` (nigdy `upscale_3x` na całym obrazie)."""
    th = AUDIT_THRESHOLDS
    short_side = int(m.get("short_side", 0))
    contrast = float(m.get("contrast", 0.0))
    sharpness = float(m.get("sharpness", 0.0))
    saturation = float(m.get("saturation", 0.0))
    bg = m.get("bg_rgb") or [255, 255, 255]
    if "bg_saturation" in m:
        bg_sat = float(m["bg_saturation"])
    else:
        _, bg_sat, _ = colorsys.rgb_to_hsv(float(bg[0]) / 255.0, float(bg[1]) / 255.0, float(bg[2]) / 255.0)
    bg_luma = 0.299 * float(bg[0]) + 0.587 * float(bg[1]) + 0.114 * float(bg[2])
    letter_h = float(m.get("letter_h_med", 0.0))

    typ, pewnosc = _classify_image_type(m)
    ops: list[str] = []
    powody: list[str] = []
    need_upscale = False

    is_soft_small_scan = (
        0 < short_side < th["short_side_small"]
        and sharpness < th["sharpness_crisp"]
        and (0.0 < letter_h < 14.0)
    )
    is_clean_schema = (
        typ == "schemat"
        and bg_luma >= th["white_bg_luma"]
        and bg_sat < 0.12
        and saturation < 0.20
        and contrast >= th["contrast_low"]
        and sharpness >= th["sharpness_schema"]
        and (letter_h >= th["letter_h_clean"] or letter_h <= 0.0)
        and not is_soft_small_scan
    )

    if is_clean_schema:
        powody.append("czysty schemat (standard)")
    else:
        # 1. Silnie rozmyty i mało kontrastowy obraz dowolnego typu -> clahe + unsharp
        if contrast < th["contrast_low"] and sharpness < th["sharpness_low"]:
            ops = ["clahe", "unsharp"]
            powody.append(
                f"niski kontrast (std={contrast:.1f} < {th['contrast_low']:.0f}) "
                f"i niska ostrość (lap={sharpness:.1f} < {th['sharpness_low']:.0f})"
            )
        elif typ == "schemat":
            if contrast < th["contrast_low"]:
                ops.append("clahe")
                powody.append(f"niski kontrast schematu (std={contrast:.1f})")
            if sharpness < th["sharpness_schema"]:
                ops.append("unsharp")
                powody.append(f"niska ostrość schematu (lap={sharpness:.1f})")
            if 0.0 < letter_h < th["letter_h_small"] and len(ops) < 2:
                ops.insert(0, "odszum_5")
                if letter_h < th["letter_h_tiny"]:
                    need_upscale = True
                powody.append(f"drobne litery schematu ({letter_h:.1f} px < {th['letter_h_small']:.0f})")
        elif typ == "tekst":
            if bg_luma < 225.0:
                ops.append("wyrownaj_tlo")
                powody.append(f"niebiałe tło strony (luma={bg_luma:.0f})")
            if contrast < 40.0 and len(ops) < 2:
                ops.append("clahe")
                powody.append(f"niski kontrast tekstu (std={contrast:.1f})")
            if 0.0 < letter_h < th["letter_h_tiny"]:
                if not ops:
                    ops.append("odszum_5")
                need_upscale = True
                powody.append(f"bardzo drobne litery ({letter_h:.1f} px < {th['letter_h_tiny']:.0f})")
            elif 0.0 < letter_h < th["letter_h_small"] and not ops:
                ops.append("odszum_5")
                powody.append(f"drobny druk ({letter_h:.1f} px < {th['letter_h_small']:.0f})")
        elif typ == "okladka":
            if bg_luma >= th["color_bg_min_luma"] and (saturation >= th["sat_high"] or bg_sat >= th["bg_sat_high"]):
                ops = ["odszum_krawedzie", "color_distance"]
                powody.append(f"kolorowe tło (S={saturation:.2f}, tło={bg_sat:.2f})")
            elif 50.0 <= bg_luma < 215.0 and (0.0 < letter_h < th["letter_h_small"] or contrast < 52.0):
                ops.append("wyrownaj_tlo")
                if contrast < 42.0:
                    ops.append("clahe")
                powody.append(f"tonowane tło okładki (luma={bg_luma:.0f}, h={letter_h:.1f} px)")
            elif contrast < 42.0 or sharpness < 110.0:
                ops = ["odszum_krawedzie", "clahe"]
                powody.append(f"ciemna/miękka okładka (std={contrast:.1f}, lap={sharpness:.0f})")
        elif typ == "komiks":
            ops = ["odszum_5", "unsharp"]
            if (0.0 < letter_h < th["letter_h_small"]) or (0 < short_side <= 550):
                need_upscale = True
            powody.append(f"ilustracja komiksowa (bok={short_side} px, h={letter_h:.1f} px)")
        elif typ == "zdjecie":
            # wyrownaj_tlo zakazane dla zdjęć; w 7D Etap 1 na ciemnych skanach/zdjęciach wygrało gamma_0.75
            if bg_luma < 215.0 and contrast < 60.0:
                ops = ["gamma_0.75"]
                powody.append(f"ciemne/tonowane zdjęcie lub rękopis (luma={bg_luma:.0f}, std={contrast:.1f})")
            elif contrast < 38.0:
                ops = ["odszum_krawedzie", "clahe"]
                powody.append(f"niski kontrast zdjęcia (std={contrast:.1f})")

        # Opcjonalne powiększenie x2 dla bardzo drobnych liter (< 7 px) lub miękkiego małego skanu (< 610 px)
        if not need_upscale:
            if 0.0 < letter_h < th["letter_h_tiny"]:
                need_upscale = True
                powody.append(f"bardzo drobne litery ({letter_h:.1f} px < {th['letter_h_tiny']:.0f})")
            elif is_soft_small_scan:
                need_upscale = True
                powody.append(f"mały skan (krótszy bok={short_side} px < {th['short_side_small']})")

    # Twardy limit 7E pkt 1: maks. 2 operacje + ewentualne powiększenie (upscale_2x)
    ops = ops[:2]
    receptura = list(ops)
    if need_upscale:
        receptura.append("upscale_2x")

    if not powody:
        powody.append("standard")

    return {
        "plik": os.path.basename(path) if path else "",
        "pomiary": m,
        "receptura": receptura,
        "powody": powody,
        "typ": typ,
        "pewnosc": round(float(pewnosc), 2),
    }


def audit_image(img: Image.Image, path: str = "") -> dict:
    """v2.10.1 (5B): pełny audyt obrazka (bez AI, < 0,5 s/obrazek) -> słownik z recepturą."""
    m = measure(img)
    return audit_from_measurements(m, path=path)


def format_audit_log(audit: dict) -> str:
    """v2.10.1 (5B): jedna linia logu audytu na obrazek."""
    rec_txt = ", ".join(str(x) for x in (audit.get("receptura") or [])) or "standard"
    why_txt = "; ".join(str(x) for x in (audit.get("powody") or [])) or "standard"
    return f"   Audyt: {audit.get('typ', '?')}, receptura: {rec_txt}, bo: {why_txt}"


def filter_additive_blocks(
    existing_blocks: list[dict],
    cand_blocks: list[dict],
    arr_orig: np.ndarray | None = None,
    ink_orig: np.ndarray | None = None,
    img_orig: Image.Image | None = None,
    max_overlap: float = 0.30,
) -> list[dict]:
    """v2.11.1 (5H): filtr przebiegu DODATKOWEGO (jak dla przebiegu ciemnego).

    Zostawia wyłącznie te nowe bloki z ulepszonej kopii (już po `_rescale_blocks` do oryginału), które:
      1) nie są zdegenerowane ani pojedynczym glifem (`single_glyph`),
      2) nie nachodzą na żaden istniejący blok oryginału ani wcześniej przyjęty nowy blok
         (`część wspólna < 30% mniejszego` oraz brak kolizji wielokątów SAT dla zbliżonych kątów),
      3) gdy podano `arr_orig`/`ink_orig`/`img_orig` — przechodzą te same filtry tła co przebieg ciemny/hybrydowy
         (`_dark_bg_ok` dla bloków ciemnych oraz spójność tła/gradientu na oryginale).
    Oryginalna lista `existing_blocks` pozostaje w 100% nietknięta.
    """
    if not cand_blocks:
        return []
    arr_gray = None
    W = H = 0
    if img_orig is not None:
        W, H = img_orig.size
        arr_gray = np.asarray(img_orig.convert("L"))
    elif arr_orig is not None:
        H, W = arr_orig.shape[:2]

    accepted: list[dict] = []
    pool: list[dict] = list(existing_blocks)

    for cb in cand_blocks:
        if cb.get("single_glyph"):
            continue
        box = cb.get("box")
        if not box or len(box) < 4:
            continue
        cx0, cy0, cx1, cy1 = int(box[0]), int(box[1]), int(box[2]), int(box[3])
        cw, ch = cx1 - cx0, cy1 - cy0
        if cw < 4 or ch < 4:
            continue
        c_area = max(1, cw * ch)

        is_horiz_strip = (
            not cb.get("vertical")
            and not cb.get("angled")
            and 1 <= len(cb.get("lines", [])) <= 3
            and cw >= 2.5 * ch
            and ch <= 72
        )

        clash = False
        horiz_inter_sum = 0
        for eb in pool:
            ebox = eb.get("box")
            if not ebox or len(ebox) < 4:
                continue
            ew = int(ebox[2]) - int(ebox[0])
            eh = int(ebox[3]) - int(ebox[1])
            e_area = max(1, ew * eh)
            if cb.get("angled") and eb.get("angled") and cb.get("poly") and eb.get("poly"):
                if _angle_diff_180(cb.get("angle", 0.0), eb.get("angle", 0.0)) <= 15.0:
                    if _polys_overlap(cb["poly"], eb["poly"]):
                        clash = True
                        break
            inter = _inter([cx0, cy0, cx1, cy1], ebox)
            if inter <= 0:
                continue
            # Prostopadłe przecięcie szerokiego paska poziomego z długim wąskim blokiem pionowym nie jest duplikatem
            if is_horiz_strip and eb.get("vertical") and eh >= 2.5 * ch and ew <= 0.60 * cw:
                continue
            if not eb.get("angled") and not eb.get("vertical"):
                horiz_inter_sum += inter
            if inter >= float(max_overlap) * float(min(c_area, e_area)):
                # v2.11.2 (7E): pełny pasek poziomy uzupełniający drobne okruchy (<18% pola i <40% szerokości)
                # przechodzi, gdy łączne pokrycie przez poziome okruchy < 45% (drop_fragment_blocks usuwa potem okruchy).
                is_tiny_crumb = (
                    is_horiz_strip
                    and e_area < 0.18 * c_area
                    and (eb.get("angled") or eb.get("vertical") or ew < 0.40 * cw)
                    and horiz_inter_sum < 0.45 * c_area
                )
                if not is_tiny_crumb:
                    clash = True
                    break
        if clash or (is_horiz_strip and horiz_inter_sum >= 0.45 * c_area):
            continue

        is_dark = bool(cb.get("dark") or any(l.get("dark") for l in cb.get("lines", [])))
        if arr_gray is not None and is_dark:
            if not _dark_bg_ok(arr_gray, cx0, cy0, cx1, cy1):
                continue

        if arr_orig is not None and ink_orig is not None and W > 0 and H > 0:
            if cb.get("angled") and cb.get("rbox") and img_orig is not None:
                _, bg_close, is_d_ang, _ = angled_bg_of(img_orig, cb)
                bg_min = 0.84 if (not cb.get("dbnet") and not is_d_ang) else 0.75
                if bg_close < bg_min and not (is_d_ang and cb.get("dbnet")):
                    continue
            else:
                fr = frame_of(cb, W, H, others=pool)
                try:
                    _, bg_close = background_of(arr_orig, ink_orig, fr, dark=is_dark)
                except Exception:
                    bg_close = 0.0
                big_t = max((l.get("h", 0) for l in cb.get("lines", [])), default=0) >= 36
                allow_soft = big_t or (is_dark and bool(cb.get("vertical") or cb.get("angled")))
                grad = False
                if bg_close < 0.75:
                    try:
                        grad = is_gradient_bg(arr_orig, ink_orig, fr, allow_soft=allow_soft)
                    except Exception:
                        grad = False
                if bg_close < 0.75 and not grad:
                    continue

        nb = dict(cb)
        nb["_from_enhance"] = True
        for ln in nb.get("lines", []):
            ln["_from_enhance"] = True
        accepted.append(nb)
        pool.append(nb)

    return accepted


