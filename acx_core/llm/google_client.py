"""Google Translate (free gtx POST/GET with exponential cooldown) and Google Cloud Translation v2 fallback."""

from __future__ import annotations

import html as html_lib
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from acx_core.llm.client import _ORIG_URLOPEN, safe_urlopen
from acx_core.paths import gct_usage_path, gt_cooldown_state_path
from acx_core.shared.latex import _protect_latex_tokens, _restore_latex_tokens

logger = logging.getLogger(__name__)

_GT_URL = "https://translate.googleapis.com/translate_a/single"
_GT_POST_OK: bool | None = None
_GT_POST_BATCH = 4500
_GT_GET_BATCH = 1800
_GT_MIN_SPLIT = 160
_GT_STATE_LOCK = threading.Lock()

_GT_STATE = {
    "gentle": False,
    "blocked": False,
    "force_long_wait": False,
    "last_ts": 0.0,
    "cooldown_until": 0.0,
    "streak_429": 0,
    "skip_log_count": 0,
}
_GT_COOLDOWN_FILE = gt_cooldown_state_path()
_GT_COOLDOWN_STEPS = (900, 1800, 3600)

_GT_CFG = {
    "run_profile": os.environ.get("AQUARIUS_PROFILE", "std").strip().lower(),
    "scientific_mode": os.environ.get("AQUARIUS_SCIENTIFIC_MODE", "0").strip() == "1",
}

_GT_GENTLE_GAP_S = 3.0
_GT_FIRST_WAITS = [20, 60]
_GT_LONG_WAITS = [120, 240, 360] if _GT_CFG["run_profile"] == "eco" else [60, 120, 180]
_GT_429_DELAYS = [5, 15, 45]

_GCT_URL = "https://translation.googleapis.com/language/translate/v2"
_GCT_KEY = os.environ.get("AQUARIUS_GCT_API_KEY", "").strip()
try:
    _GCT_LIMIT = max(0, int(float(os.environ.get("AQUARIUS_GCT_MONTH_LIMIT", "480000") or 480000)))
except (TypeError, ValueError):
    _GCT_LIMIT = 480000
_GCT_STATE = {"disabled": "", "announced": False, "next_probe_ts": 0.0, "last_report": 0}
_GCT_ALLOW = os.environ.get("AQUARIUS_GCT_ALLOW", "1").strip() != "0"
if _GCT_KEY and not _GCT_ALLOW:
    _GCT_STATE["disabled"] = "profile"
_GCT_LOCK = threading.Lock()
_GCT_PROBE_EVERY_S = 300
_GCT_USAGE_FILE = gct_usage_path()


def configure_google_client(*, run_profile: str | None = None, scientific_mode: bool | None = None) -> None:
    global _GT_LONG_WAITS
    if run_profile is not None:
        _GT_CFG["run_profile"] = run_profile.strip().lower()
        _GT_LONG_WAITS = [120, 240, 360] if _GT_CFG["run_profile"] == "eco" else [60, 120, 180]
    if scientific_mode is not None:
        _GT_CFG["scientific_mode"] = bool(scientific_mode)


def _gt_parse(raw_bytes: bytes) -> str:
    raw = json.loads(raw_bytes.decode("utf-8"))
    if isinstance(raw, list) and raw and isinstance(raw[0], list):
        return "".join(part[0] for part in raw[0] if isinstance(part, list) and part and part[0])
    return ""


def _gt_load_cooldown() -> None:
    try:
        with open(_GT_COOLDOWN_FILE, "r", encoding="utf-8") as fh:
            d = json.load(fh) or {}
        until = float(d.get("cooldown_until", 0.0) or 0.0)
        streak = int(d.get("streak_429", 0) or 0)
        if until > time.time():
            with _GT_STATE_LOCK:
                _GT_STATE["cooldown_until"] = until
                _GT_STATE["streak_429"] = max(1, streak)
                _GT_STATE["blocked"] = True
                _GT_STATE["gentle"] = True
    except Exception:
        logger.debug("Failed to load Google Translate cooldown state", exc_info=True)


def _gt_save_cooldown() -> None:
    try:
        os.makedirs(os.path.dirname(_GT_COOLDOWN_FILE), exist_ok=True)
        with open(_GT_COOLDOWN_FILE, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "cooldown_until": _GT_STATE["cooldown_until"],
                    "streak_429": _GT_STATE["streak_429"],
                },
                fh,
            )
    except Exception as err:
        logger.warning("Nie udało się zapisać stanu blokady Google Translate: %s", err)


def _gt_cooldown_remaining() -> float:
    with _GT_STATE_LOCK:
        rem = _GT_STATE["cooldown_until"] - time.time()
    return rem if rem > 0 else 0.0


_gt_load_cooldown()


def _gt_current_waits() -> list[int]:
    if _GT_STATE["force_long_wait"]:
        return list(_GT_LONG_WAITS)
    if _GT_STATE["blocked"]:
        return []
    return list(_GT_FIRST_WAITS)


def _gt_pace() -> None:
    with _GT_STATE_LOCK:
        gap = _GT_GENTLE_GAP_S if _GT_STATE["gentle"] else 0.0
        wait = _GT_STATE["last_ts"] + gap - time.time()
        _GT_STATE["last_ts"] = max(time.time(), _GT_STATE["last_ts"] + gap)
    if wait > 0:
        time.sleep(wait)


def _gt_on_rate_limited() -> None:
    with _GT_STATE_LOCK:
        if not _GT_STATE["gentle"]:
            _GT_STATE["gentle"] = True
            print(f"🐢 Google Translate: limit zapytań — przechodzę w tryb łagodny (≥{_GT_GENTLE_GAP_S:.0f} s między zapytaniami).", flush=True)


def _gt_on_blocked() -> None:
    with _GT_STATE_LOCK:
        _GT_STATE["blocked"] = True
        _GT_STATE["streak_429"] = int(_GT_STATE.get("streak_429", 0)) + 1
        streak = _GT_STATE["streak_429"]
        cd_sec = _GT_COOLDOWN_STEPS[min(streak - 1, len(_GT_COOLDOWN_STEPS) - 1)]
        _GT_STATE["cooldown_until"] = time.time() + cd_sec
        _GT_STATE["skip_log_count"] = 0
    _gt_save_cooldown()
    mins = max(1, cd_sec // 60)
    if gct_available():
        print(f"🚫 Google Translate zablokowany (HTTP 429, seria #{streak}) — cooldown {mins} min; szkic przejmuje Google Cloud Translation (Twój klucz).", flush=True)
    else:
        print(f"🚫 Google Translate zablokowany (HTTP 429, seria #{streak}) — globalny cooldown {mins} min (bez marnowania prób na kolejne paczki/książki); szkic przejmuje kolejny silnik.", flush=True)


def _gt_on_success() -> None:
    with _GT_STATE_LOCK:
        was = _GT_STATE["blocked"] or _GT_STATE["streak_429"] > 0 or _GT_STATE["cooldown_until"] > 0
        _GT_STATE["blocked"] = False
        _GT_STATE["streak_429"] = 0
        _GT_STATE["cooldown_until"] = 0.0
        _GT_STATE["skip_log_count"] = 0
    if was:
        _gt_save_cooldown()
        print("✅ Google Translate znowu odpowiada — reset cooldownu i powrót do darmowego szkicu.", flush=True)


def _gt_request_get(text: str, target_lang: str) -> str:
    params = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": target_lang, "dt": "t", "q": text})
    req = urllib.request.Request(f"{_GT_URL}?{params}", headers={"User-Agent": "Mozilla/5.0"})
    waits = _gt_current_waits()
    _gt_pace()
    with safe_urlopen(req, timeout=30, max_retries=len(waits) + 1, retry_delays=waits or [1]) as resp:
        return _gt_parse(resp.read())


class _GTRateLimited(Exception):
    """Google Translate returned HTTP 429 (temporary rate limit)."""


def _gct_month() -> str:
    return datetime.now().strftime("%Y-%m")


def gct_load_usage() -> dict:
    try:
        with open(_GCT_USAGE_FILE, "r", encoding="utf-8") as fh:
            d = json.load(fh) or {}
    except Exception:
        d = {}
    if d.get("month") != _gct_month():
        d = {"month": _gct_month(), "chars": 0, "requests": 0}
    return d


def _gct_save_usage(d: dict) -> None:
    try:
        os.makedirs(os.path.dirname(_GCT_USAGE_FILE), exist_ok=True)
        tmp = _GCT_USAGE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
        try:
            os.replace(tmp, _GCT_USAGE_FILE)
        except PermissionError:
            with open(_GCT_USAGE_FILE, "w", encoding="utf-8") as fh:
                json.dump(d, fh, ensure_ascii=False, indent=2)
    except Exception as err:
        logger.warning("Nie udało się zapisać licznika użycia Google Cloud Translate: %s", err)


def gct_available() -> bool:
    return bool(_GCT_KEY) and not _GCT_STATE["disabled"]


def _gct_translate(text: str, target_lang: str) -> str | None:
    if not gct_available() or not text or not text.strip():
        return None
    n_chars = len(text)
    with _GCT_LOCK:
        usage = gct_load_usage()
        if _GCT_LIMIT and usage.get("chars", 0) + n_chars > _GCT_LIMIT:
            if not _GCT_STATE["disabled"]:
                print(
                    f"💳 Google Cloud Translation: miesięczny próg programu osiągnięty ({usage.get('chars', 0):,} / {_GCT_LIMIT:,} zn.) "
                    "— wyłączam klucz do końca miesiąca (bez opłat).".replace(",", " "),
                    flush=True,
                )
            _GCT_STATE["disabled"] = "limit"
            return None
        usage["chars"] = int(usage.get("chars", 0)) + n_chars
        usage["requests"] = int(usage.get("requests", 0)) + 1
        _gct_save_usage(usage)
        used = usage["chars"]
    body = json.dumps({"q": [text], "target": target_lang, "format": "text"}).encode("utf-8")
    req = urllib.request.Request(
        f"{_GCT_URL}?key={urllib.parse.quote(_GCT_KEY)}", data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with _ORIG_URLOPEN(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        out = html_lib.unescape(((data.get("data") or {}).get("translations") or [{}])[0].get("translatedText", ""))
        if not out:
            return None
    except urllib.error.HTTPError as e:
        try:
            msg = (json.loads(e.read().decode("utf-8", "replace")).get("error") or {}).get("message", "")
        except Exception:
            msg = ""
        msg_l = msg.lower()
        if e.code in (400, 401, 403):
            if "daily limit" in msg_l or "quota" in msg_l or "limit exceeded" in msg_l:
                why = "dzienny limit ustawiony w Google Cloud (Daily Limit) — wracam jutro"
            elif "api key not valid" in msg_l or "invalid" in msg_l or e.code == 401:
                why = "klucz nieprawidłowy"
            elif "billing" in msg_l:
                why = "brak aktywnych płatności w projekcie Google Cloud"
            elif "disabled" in msg_l or "not been used" in msg_l:
                why = "usługa Cloud Translation API nie jest włączona w projekcie"
            elif "blocked" in msg_l or "restrict" in msg_l:
                why = "klucz ma ograniczenia, które blokują Cloud Translation API"
            else:
                why = f"HTTP {e.code}: {msg[:120]}"
            with _GCT_LOCK:
                if not _GCT_STATE["disabled"]:
                    print(f"⚠️ Google Cloud Translation wyłączony do końca sesji — {why}.", flush=True)
                _GCT_STATE["disabled"] = "error"
        else:
            print(f"   ⚠️ Google Cloud Translation: chwilowy błąd HTTP {e.code} — ta porcja idzie zwykłą ścieżką.", flush=True)
        return None
    except Exception as e:
        print(f"   ⚠️ Google Cloud Translation: {type(e).__name__} — ta porcja idzie zwykłą ścieżką.", flush=True)
        return None
    with _GCT_LOCK:
        if not _GCT_STATE["announced"]:
            _GCT_STATE["announced"] = True
            _GCT_STATE["last_report"] = used
            print(
                f"☁️ Darmowy Google Translate zablokowany → szkic przez Google Cloud Translation (Twój klucz) | "
                f"zużycie w tym miesiącu: {used:,} / {_GCT_LIMIT:,} zn.".replace(",", " "),
                flush=True,
            )
        elif used - _GCT_STATE["last_report"] >= 50000:
            _GCT_STATE["last_report"] = used
            print(f"   ☁️ Google Cloud Translation: zużyto {used:,} / {_GCT_LIMIT:,} zn. w tym miesiącu.".replace(",", " "), flush=True)
    return out


def _gct_fallback(text: str, target_lang: str) -> str | None:
    if not gct_available():
        return None
    out = _gct_translate(text, target_lang)
    if out is not None:
        _GCT_STATE["next_probe_ts"] = time.time() + _GCT_PROBE_EVERY_S
    return out


def _gt_request_post(text: str, target_lang: str) -> str | None:
    global _GT_POST_OK
    params = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": target_lang, "dt": "t"})
    body = urllib.parse.urlencode({"q": text}).encode("utf-8")
    req = urllib.request.Request(
        f"{_GT_URL}?{params}", data=body, method="POST",
        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded;charset=utf-8"},
    )
    try:
        with _ORIG_URLOPEN(req, timeout=30) as resp:
            out = _gt_parse(resp.read())
        if out:
            with _GT_STATE_LOCK:
                if _GT_POST_OK is None:
                    print("  ⚡ Google Translate: tryb POST (większe porcje, mniej zapytań).", flush=True)
                _GT_POST_OK = True
            return out
    except urllib.error.HTTPError as e:
        if e.code == 429:
            if _GT_POST_OK:
                raise _GTRateLimited()
            return None
        if e.code == 400 and _GT_POST_OK:
            raise
    except Exception:
        return None
    with _GT_STATE_LOCK:
        if _GT_POST_OK is not False:
            print("  ℹ️ Google Translate: POST niedostępny — używam GET (mniejsze porcje).", flush=True)
        _GT_POST_OK = False
    return None


def _gt_split_half(text: str) -> tuple[str, str]:
    mid = len(text) // 2
    for pat in (r"\n\n", r"\n", r"(?<=[.!?…»”\"])\s+", r"[;:,]\s+", r"\s+"):
        cands = [m.end() for m in re.finditer(pat, text)]
        cands = [c for c in cands if 0 < c < len(text)]
        if cands:
            cut = min(cands, key=lambda c: abs(c - mid))
            return text[:cut], text[cut:]
    return text[:mid], text[mid:]


def _google_translate_segment(text: str, target_lang: str, _depth: int = 0) -> str:
    if not text or not text.strip():
        return text
    _cd_rem = _gt_cooldown_remaining()
    if _cd_rem > 0 and not _GT_STATE["force_long_wait"]:
        if gct_available():
            out_c = _gct_translate(text, target_lang)
            if out_c is not None:
                return out_c
        with _GT_STATE_LOCK:
            _GT_STATE["skip_log_count"] += 1
            _sc = _GT_STATE["skip_log_count"]
        if _sc == 1 or _sc % 10 == 0:
            print(
                f"⏭️ Google Translate w cooldownie jeszcze {max(1, int(_cd_rem // 60) + 1)} min "
                "— pomijam zapytanie, przechodzę do kolejnego silnika.",
                flush=True,
            )
        raise urllib.error.HTTPError(_GT_URL, 429, "Google Translate cooldown active", None, None)
    if _GT_STATE["blocked"] and gct_available() and time.time() < _GCT_STATE["next_probe_ts"]:
        out_c = _gct_translate(text, target_lang)
        if out_c is not None:
            return out_c
    try:
        if _GT_POST_OK is not False:
            out = None
            waits = _gt_current_waits()
            for attempt in range(len(waits) + 1):
                try:
                    _gt_pace()
                    out = _gt_request_post(text, target_lang)
                    break
                except _GTRateLimited:
                    _gt_on_rate_limited()
                    if attempt >= len(waits):
                        _gt_on_blocked()
                        out_c = _gct_fallback(text, target_lang)
                        if out_c is not None:
                            return out_c
                        raise urllib.error.HTTPError(_GT_URL, 429, "Too Many Requests (Google Translate)", None, None)
                    wait_s = waits[attempt]
                    print(f"⏳ Google Translate: limit zapytań (HTTP 429) — czekam {wait_s} s (próba {attempt + 1})...", flush=True)
                    time.sleep(wait_s)
            if out:
                _gt_on_success()
                return out
        if len(text) > _GT_GET_BATCH and _depth < 8:
            raise urllib.error.HTTPError(_GT_URL, 400, "segment too long for GET", None, None)
        try:
            out_get = _gt_request_get(text, target_lang)
        except urllib.error.HTTPError as e_get:
            if e_get.code == 429:
                _gt_on_rate_limited()
                _gt_on_blocked()
                out_c = _gct_fallback(text, target_lang)
                if out_c is not None:
                    return out_c
                raise urllib.error.HTTPError(_GT_URL, 429, "Too Many Requests (Google Translate)", None, None)
            raise
        _gt_on_success()
        return out_get
    except urllib.error.HTTPError as e:
        if e.code != 400 or len(text) < _GT_MIN_SPLIT * 2 or _depth >= 8:
            raise
        a, b = _gt_split_half(text)
        ws = a[len(a.rstrip()):] + b[: len(b) - len(b.lstrip())]
        ta = _google_translate_segment(a.rstrip(), target_lang, _depth + 1)
        time.sleep(0.3)
        tb = _google_translate_segment(b.strip(), target_lang, _depth + 1)
        sep = "\n\n" if "\n\n" in ws else ("\n" if "\n" in ws else " ")
        return f"{ta}{sep}{tb}"


def translate_text_google_free(text: str, target_lang: str, *, scientific_mode: bool | None = None) -> str:
    """Translates longer Markdown/text through Google Translate while protecting [[IMG:...]], Roman numerals and LaTeX."""
    if not text or not text.strip():
        return ""
    sci_on = _GT_CFG["scientific_mode"] if scientific_mode is None else bool(scientific_mode)

    img_tokens: dict[str, str] = {}

    def _protect_img(m):
        tok = f"ACXIMG{len(img_tokens):04d}END"
        img_tokens[tok] = m.group(0)
        return f"\n{tok}\n"

    protected = re.sub(r"\[\[IMG:[^\]]+\]\]", _protect_img, text)

    def _protect_roman(m):
        tok = f"ACXIMG{len(img_tokens):04d}END"
        img_tokens[tok] = m.group(0).strip()
        return tok

    protected = re.sub(
        r"(?m)^[ \t]*(?:(?:[IVXLCDM]{1,9}|\d{1,4})[.)]?[ \t]*){1,80}$",
        lambda m: _protect_roman(m) if m.group(0).strip() else m.group(0),
        protected,
    )
    protected, math_tokens = _protect_latex_tokens(protected, include_inline_dollar=sci_on)

    paragraphs = protected.split("\n\n")
    batch_limit = _GT_GET_BATCH if _GT_POST_OK is False else _GT_POST_BATCH
    batches: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for p in paragraphs:
        if cur and cur_len + len(p) > batch_limit:
            batches.append("\n\n".join(cur))
            cur = []
            cur_len = 0
        cur.append(p)
        cur_len += len(p) + 2
    if cur:
        batches.append("\n\n".join(cur))

    translated_batches: list[str] = []
    for idx, batch in enumerate(batches):
        if idx > 0:
            time.sleep(0.6)
        if _GT_POST_OK is False and len(batch) > _GT_GET_BATCH:
            parts, acc = [], ""
            for para in batch.split("\n\n"):
                if acc and len(acc) + len(para) + 2 > _GT_GET_BATCH:
                    parts.append(acc)
                    acc = para
                else:
                    acc = f"{acc}\n\n{para}" if acc else para
            if acc:
                parts.append(acc)
            outs = []
            for j, part in enumerate(parts):
                if j:
                    time.sleep(0.6)
                tr_p = _google_translate_segment(part, target_lang)
                outs.append(tr_p if tr_p else part)
            translated_batches.append("\n\n".join(outs))
            continue
        tr = _google_translate_segment(batch, target_lang)
        translated_batches.append(tr if tr else batch)

    merged = "\n\n".join(translated_batches)
    merged = _restore_latex_tokens(merged, math_tokens)
    for tok, orig_tag in img_tokens.items():
        merged = re.sub(re.escape(tok), lambda _, v=orig_tag: v, merged, flags=re.IGNORECASE)
    return merged.strip()
