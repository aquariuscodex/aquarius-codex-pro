"""LLM routing cascades, health supervisor, cooldown state and error classifiers."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime

from acx_core.paths import model_cooldown_state_path, quota_state_path

logger = logging.getLogger(__name__)

_DEAD_API_KEYS: set[tuple[str, str]] = set()
_DEAD_MODELS: set[tuple[str, str]] = set()
_QUOTA_STATE_FILE = quota_state_path()
_DEAD_KEY_HASHES: set[tuple[str, str]] = set()
_QUOTA_EXHAUSTED_UNTIL: dict[tuple[str, str], float] = {}
_TEMP_DISABLED_MODELS_UNTIL: dict[tuple[str, str], float] = {}

# RLock: _order_engines_by_health trzyma blokadę i woła _has_valid_api_key, które bierze ją drugi raz.
_COOLDOWN_LOCK = threading.RLock()
_STATE_IO_LOCK = threading.Lock()
_MODEL_COOLDOWN_UNTIL: dict[tuple[str, str], float] = {}
_MODEL_REJECT_STREAK: dict[tuple[str, str], int] = {}
_ENGINE_IN_FLIGHT: dict[tuple[str, str], int] = {}
_ENGINE_EWMA_SEC: dict[tuple[str, str], float] = {}
_ENGINE_TIMEOUT_STREAK: dict[tuple[str, str], int] = {}
_MODEL_COOLDOWN_FILE = model_cooldown_state_path()


def _atomic_write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.02 * (attempt + 1))


def _is_google_translate_engine(eng: dict) -> bool:
    m = (eng.get("model_id") or "").strip().lower()
    u = (eng.get("api_url") or "").strip().lower()
    return m in ("google-translate", "google_translate", "gtranslate") or "translate.googleapis.com" in u


def _key_hash(api_key: str) -> str:
    return hashlib.sha256((api_key or "").strip().encode("utf-8")).hexdigest()[:16]


def _eng_sig(api_url: str, model_id: str) -> tuple[str, str]:
    return (
        (api_url or "").strip().rstrip("/").lower(),
        (model_id or "").strip().lower(),
    )


def _has_valid_api_key(api_url: str, api_key: str, model_id: str = "") -> bool:
    u = (api_url or "").strip().rstrip("/").lower()
    k = (api_key or "").strip()
    m = (model_id or "").strip().lower()
    if not u:
        return False
    if (u, k) in _DEAD_API_KEYS:
        return False
    kh = _key_hash(k)
    now_wall = time.time()
    now_mono = time.monotonic()
    with _COOLDOWN_LOCK:
        q_until = _QUOTA_EXHAUSTED_UNTIL.get((u, kh))
        if q_until is not None:
            if q_until > now_wall:
                return False
            _QUOTA_EXHAUSTED_UNTIL.pop((u, kh), None)
            _DEAD_KEY_HASHES.discard((u, kh))
        elif _DEAD_KEY_HASHES and (u, kh) in _DEAD_KEY_HASHES:
            return False
        if m:
            if (u, m) in _DEAD_MODELS:
                return False
            m_until = _TEMP_DISABLED_MODELS_UNTIL.get((u, m))
            if m_until is not None:
                if m_until > now_mono:
                    return False
                _TEMP_DISABLED_MODELS_UNTIL.pop((u, m), None)
                _ENGINE_TIMEOUT_STREAK[(u, m)] = 0
                _MODEL_COOLDOWN_UNTIL.pop((u, m), None)
    if u.startswith("http://") or "translate.googleapis.com" in u:
        return True
    return bool(k and k.lower() not in ("local", "none", "changeme"))


def _mark_provider_dead(api_url: str, api_key: str, reason: str = "HTTP 401/402/403") -> None:
    u = (api_url or "").strip().rstrip("/").lower()
    k = (api_key or "").strip()
    if not u or "translate.googleapis.com" in u:
        return
    if (u, k) not in _DEAD_API_KEYS:
        _DEAD_API_KEYS.add((u, k))
        print(f"🚫 Dostawca ({u}) wyłączony na resztę sesji ({reason}) — pomijam w kolejnych krokach.", flush=True)


def _remember_quota_exhausted(api_url: str, api_key: str, err_body: str) -> None:
    u = (api_url or "").strip().rstrip("/").lower()
    if not u or u.startswith("http://"):
        return
    wait_s = 0
    m_w = re.search(r"try again in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:([\d.]+)s)?", str(err_body or ""), flags=re.IGNORECASE)
    if m_w and any(m_w.groups()):
        wait_s = int(m_w.group(1) or 0) * 3600 + int(m_w.group(2) or 0) * 60 + int(float(m_w.group(3) or 0))
    low = str(err_body or "").lower()
    floor_s = 6 * 3600 if ("month" in low or "trial" in low) else 3600
    until = time.time() + max(wait_s, floor_s)
    kh = _key_hash(api_key)
    with _COOLDOWN_LOCK:
        _QUOTA_EXHAUSTED_UNTIL[(u, kh)] = until
        _DEAD_KEY_HASHES.add((u, kh))
    print(
        f"⏳ Dostawca ({u}) wstrzymany z powodu wyczerpanego limitu do {datetime.fromtimestamp(until).strftime('%H:%M')} — po tym czasie wróci automatycznie.",
        flush=True,
    )
    try:
        with _STATE_IO_LOCK:
            try:
                with open(_QUOTA_STATE_FILE, "r", encoding="utf-8") as f:
                    st = json.load(f)
                if not isinstance(st, dict):
                    st = {}
            except Exception:
                st = {}
            now = time.time()
            st = {k: v for k, v in st.items() if isinstance(v, (int, float)) and v > now}
            st[f"{u}|{kh}"] = until
            _atomic_write_json(_QUOTA_STATE_FILE, st)
    except Exception as err:
        logger.warning("Nie udało się zapisać stanu limitów API: %s", err)


def _load_quota_state() -> None:
    try:
        with _STATE_IO_LOCK:
            with open(_QUOTA_STATE_FILE, "r", encoding="utf-8") as f:
                st = json.load(f)
    except Exception:
        return
    now = time.time()
    for k, until in (st or {}).items():
        if not isinstance(until, (int, float)) or until <= now or "|" not in k:
            continue
        u, kh = k.rsplit("|", 1)
        with _COOLDOWN_LOCK:
            already = (u, kh) in _QUOTA_EXHAUSTED_UNTIL
            _QUOTA_EXHAUSTED_UNTIL[(u, kh)] = max(_QUOTA_EXHAUSTED_UNTIL.get((u, kh), 0.0), float(until))
            _DEAD_KEY_HASHES.add((u, kh))
        if not already:
            print(
                f"⏭️ Dostawca ({u}) pominięty — limit dzienny/miesięczny wyczerpany przy poprzedniej książce "
                f"(ponowna próba po {datetime.fromtimestamp(until).strftime('%H:%M')}).",
                flush=True,
            )


def _mark_model_dead(api_url: str, model_id: str, reason: str = "HTTP 404 model_not_found") -> None:
    u = (api_url or "").strip().rstrip("/").lower()
    m = (model_id or "").strip().lower()
    if not u or not m or "translate.googleapis.com" in u:
        return
    if (u, m) not in _DEAD_MODELS:
        _DEAD_MODELS.add((u, m))
        print(f"🚫 Model '{model_id}' ({u}) wyłączony na resztę sesji ({reason}) — pomijam w kolejnych krokach.", flush=True)


def _save_model_cooldown_state(sig: tuple[str, str], cooldown_sec: int, streak: int, reason: str) -> None:
    if not sig[0] or not sig[1] or sig[0].startswith("http://") or "translate.googleapis.com" in sig[0]:
        return
    try:
        with _STATE_IO_LOCK:
            try:
                with open(_MODEL_COOLDOWN_FILE, "r", encoding="utf-8") as fh:
                    st = json.load(fh)
                if not isinstance(st, dict):
                    st = {}
            except Exception:
                st = {}
            now = time.time()
            st = {k: v for k, v in st.items() if isinstance(v, dict) and float(v.get("until_ts", 0) or 0) > now}
            st[f"{sig[0]}|{sig[1]}"] = {
                "until_ts": now + max(60, int(cooldown_sec)),
                "streak": int(streak),
                "reason": str(reason or "timeout")[:120],
            }
            _atomic_write_json(_MODEL_COOLDOWN_FILE, st)
    except Exception as err:
        logger.warning("Nie udało się zapisać stanu wstrzymania modelu: %s", err)


def _clear_model_cooldown_state(sig: tuple[str, str]) -> None:
    if not sig[0] or not sig[1] or sig[0].startswith("http://"):
        return
    key = f"{sig[0]}|{sig[1]}"
    try:
        with _STATE_IO_LOCK:
            if not os.path.isfile(_MODEL_COOLDOWN_FILE):
                return
            with open(_MODEL_COOLDOWN_FILE, "r", encoding="utf-8") as fh:
                st = json.load(fh)
            if not isinstance(st, dict) or key not in st:
                return
            st.pop(key, None)
            now = time.time()
            st = {k: v for k, v in st.items() if isinstance(v, dict) and float(v.get("until_ts", 0) or 0) > now}
            _atomic_write_json(_MODEL_COOLDOWN_FILE, st)
    except Exception as err:
        logger.warning("Nie udało się zaktualizować stanu wstrzymania modelu: %s", err)


def _load_model_cooldown_state() -> None:
    try:
        with _STATE_IO_LOCK:
            with open(_MODEL_COOLDOWN_FILE, "r", encoding="utf-8") as fh:
                st = json.load(fh)
    except Exception:
        return
    if not isinstance(st, dict):
        return
    now_wall = time.time()
    now_mono = time.monotonic()
    for k, info in st.items():
        if not isinstance(info, dict) or "|" not in k:
            continue
        until_ts = float(info.get("until_ts", 0) or 0)
        rem = until_ts - now_wall
        if rem <= 5:
            continue
        u, m = k.split("|", 1)
        sig = (u, m)
        streak = max(1, int(info.get("streak", 1) or 1))
        reason = str(info.get("reason") or "timeout")
        with _COOLDOWN_LOCK:
            _MODEL_COOLDOWN_UNTIL[sig] = max(_MODEL_COOLDOWN_UNTIL.get(sig, 0.0), now_mono + rem)
            _ENGINE_TIMEOUT_STREAK[sig] = max(_ENGINE_TIMEOUT_STREAK.get(sig, 0), streak)
            if streak >= 3:
                _TEMP_DISABLED_MODELS_UNTIL[sig] = max(_TEMP_DISABLED_MODELS_UNTIL.get(sig, 0.0), now_mono + rem)
        mins = max(1, int(round(rem / 60.0)))
        print(
            f"🧊 Nadzorca (pamięć kolejki): model '{m}' nadal w cooldownie przez ~{mins} min "
            f"({reason}; ponowna próba po {datetime.fromtimestamp(until_ts).strftime('%H:%M')}).",
            flush=True,
        )


def _mark_model_cooldown(api_url: str, model_id: str, cooldown_sec: int = 300, reason: str = "timeout") -> None:
    sig = _eng_sig(api_url, model_id)
    if not sig[0] or not sig[1] or sig[0].startswith("http://") or "translate.googleapis.com" in sig[0]:
        return
    with _COOLDOWN_LOCK:
        _MODEL_COOLDOWN_UNTIL[sig] = time.monotonic() + cooldown_sec
        cur_streak = max(1, _ENGINE_TIMEOUT_STREAK.get(sig, 1))
    _save_model_cooldown_state(sig, cooldown_sec, cur_streak, reason)
    mins = max(1, cooldown_sec // 60)
    print(
        f"🧊 Nadzorca: '{model_id}' w cooldownie na {mins} min ({reason}) — wolny silnik przejmuje zadanie.",
        flush=True,
    )


def _is_engine_cooling(api_url: str, model_id: str) -> float:
    sig = _eng_sig(api_url, model_id)
    with _COOLDOWN_LOCK:
        until = _MODEL_COOLDOWN_UNTIL.get(sig, 0.0)
    rem = until - time.monotonic()
    return rem if rem > 0 else 0.0


def _order_draft_chain_by_cooldown(chain: list[dict]) -> list[dict]:
    ready: list[dict] = []
    cooling: list[tuple[float, dict]] = []
    for eng in chain:
        if _is_google_translate_engine(eng):
            ready.append(eng)
            continue
        rem = _is_engine_cooling(eng.get("api_url", ""), eng.get("model_id", ""))
        if rem > 0:
            cooling.append((rem, eng))
        else:
            ready.append(eng)
    cooling.sort(key=lambda x: x[0])
    return ready + [e for _, e in cooling]


def _supervisor_record_timeout(api_url: str, model_id: str, reason: str = "timeout 90s") -> None:
    sig = _eng_sig(api_url, model_id)
    if not sig[0] or not sig[1] or sig[0].startswith("http://") or "translate.googleapis.com" in sig[0]:
        return
    with _COOLDOWN_LOCK:
        streak = _ENGINE_TIMEOUT_STREAK.get(sig, 0) + 1
        _ENGINE_TIMEOUT_STREAK[sig] = streak
    low_r = (reason or "").lower()
    is_heavy = any(k in low_r for k in ("glosariusz", "tytuł", "docutranslate"))
    if streak >= 3:
        cooldown_sec = 3600
        with _COOLDOWN_LOCK:
            until_mono = time.monotonic() + cooldown_sec
            _MODEL_COOLDOWN_UNTIL[sig] = until_mono
            _TEMP_DISABLED_MODELS_UNTIL[sig] = until_mono
        _save_model_cooldown_state(sig, cooldown_sec, streak, f"3x z rzędu {reason}")
        print(
            f"🧊 Nadzorca: model '{model_id}' ({api_url}) wstrzymany na 60 min (3x z rzędu {reason}) — wróci automatycznie po upływie czasu.",
            flush=True,
        )
    elif streak == 2:
        _mark_model_cooldown(api_url, model_id, cooldown_sec=(2700 if is_heavy else 900), reason=f"2x z rzędu {reason}")
    else:
        _mark_model_cooldown(api_url, model_id, cooldown_sec=(900 if is_heavy else 300), reason=reason)


def _supervisor_acquire(api_url: str, model_id: str) -> None:
    sig = _eng_sig(api_url, model_id)
    with _COOLDOWN_LOCK:
        _ENGINE_IN_FLIGHT[sig] = _ENGINE_IN_FLIGHT.get(sig, 0) + 1


def _supervisor_release(api_url: str, model_id: str) -> None:
    sig = _eng_sig(api_url, model_id)
    with _COOLDOWN_LOCK:
        cur = _ENGINE_IN_FLIGHT.get(sig, 0)
        _ENGINE_IN_FLIGHT[sig] = max(0, cur - 1)


def _supervisor_record_success(api_url: str, model_id: str, elapsed_sec: float) -> None:
    sig = _eng_sig(api_url, model_id)
    with _COOLDOWN_LOCK:
        was_recovering = _ENGINE_TIMEOUT_STREAK.get(sig, 0) > 0 or _MODEL_COOLDOWN_UNTIL.get(sig, 0.0) > 0.0
        _ENGINE_TIMEOUT_STREAK[sig] = 0
        _MODEL_REJECT_STREAK[sig] = 0
        _MODEL_COOLDOWN_UNTIL.pop(sig, None)
        prev = _ENGINE_EWMA_SEC.get(sig)
        _ENGINE_EWMA_SEC[sig] = elapsed_sec if prev is None else (0.35 * elapsed_sec + 0.65 * prev)
    if was_recovering:
        _clear_model_cooldown_state(sig)
        print(f"🟢 Nadzorca: model '{model_id}' wrócił do pełnej sprawności ({elapsed_sec:.1f} s).", flush=True)


def _order_engines_by_health(chain: list[dict]) -> list[dict]:
    healthy: list[tuple[tuple, dict]] = []
    cooling: list[tuple[float, dict]] = []
    now = time.monotonic()

    with _COOLDOWN_LOCK:
        for idx, eng in enumerate(chain):
            u = eng.get("api_url", "")
            k = eng.get("api_key", "")
            m = eng.get("model_id", "")
            if _is_google_translate_engine(eng) or not _has_valid_api_key(u, k, m):
                continue
            sig = _eng_sig(u, m)
            until = _MODEL_COOLDOWN_UNTIL.get(sig, 0.0)
            in_fl = _ENGINE_IN_FLIGHT.get(sig, 0)
            streak = _ENGINE_TIMEOUT_STREAK.get(sig, 0)
            default_lat = 40.0 if sig[0].startswith("http://") else 22.0
            ewma = _ENGINE_EWMA_SEC.get(sig, default_lat)

            if until > now:
                cooling.append((until, eng))
            elif streak > 0 and in_fl > 0:
                cooling.append((now + 1.0, eng))
            else:
                score = (1 if in_fl > 0 else 0, 1 if streak > 0 else 0, in_fl, ewma, idx)
                healthy.append((score, eng))

    healthy.sort(key=lambda x: x[0])
    cooling.sort(key=lambda x: x[0])
    return [e for _, e in healthy] + [e for _, e in cooling]


def is_fatal_auth_or_billing_error(err_text: str) -> bool:
    low = str(err_text).lower()
    if any(ign in low for ign in ("loading weights", "converted to markdown", "token usage", "it/s")):
        return False
    if re.search(r"(?:http(?:\s+error)?|status(?:\s+error)?|raw_status_code)[^\d]{0,16}(?:401|402|403)\b", low):
        return True
    markers = (
        "payment required",
        "billing_no_api_budget",
        "need a subscription to access this api",
        "invalid_api_key",
        "incorrect api key",
        "insufficient_quota",
        "account_deactivated",
    )
    return any(m in low for m in markers)


def is_model_not_found_error(err_text: str) -> bool:
    low = str(err_text).lower()
    if any(ign in low for ign in ("loading weights", "converted to markdown", "token usage", "it/s")):
        return False
    if re.search(r"(?:http(?:\s+error)?|status(?:\s+error)?|raw_status_code)[^\d]{0,16}404\b", low):
        return True
    markers = (
        "model_not_found",
        "does not exist or you do not have access",
        "model not found",
        "unknown model",
        "decommissioned",
    )
    return any(m in low for m in markers)


def is_hard_quota_exhausted(err_text: str) -> bool:
    low = str(err_text or "").lower()
    has_day_or_month = any(
        w in low
        for w in (
            "per day",
            "perday",
            "daily",
            "month",
            "trial key",
            "credit balance",
            "billing",
            "insufficient_quota",
        )
    )
    has_per_minute = any(w in low for w in ("per minute", "perminute", "/min"))
    if has_per_minute and not has_day_or_month:
        return False
    if "resource has been exhausted" in low and not has_day_or_month:
        return False
    markers = (
        "calls / month",
        "calls/month",
        "monthly limit",
        "trial key",
        "daily limit",
        "requests per day",
        "tokens per day",
        "perday",
        "exceeded your current quota",
        "insufficient_quota",
        "credit balance is too low",
        "quota exhausted",
        "credits exhausted",
        "limit exhausted",
    )
    return any(m in low for m in markers)


def is_rate_limit_error(err_text: str) -> bool:
    low = str(err_text).lower()
    if any(ign in low for ign in ("loading weights", "converted to markdown", "token usage", "it/s")):
        return False
    if re.search(r"(?<!\.)\b(?:429|503)\b(?!\.)", low):
        return True
    markers = (
        "service unavailable",
        "overloaded",
        "too many requests",
        "rate limit",
        "rate_limit",
        "resource_exhausted",
        "resource has been exhausted",
        "quota exceeded",
        "tokens per minute",
        "requests per minute",
        "perminute",
    )
    return any(m in low for m in markers)


def wait_for_rate_limit(attempt: int, retry_after=None, context: str = "API", delays: list[int] | None = None) -> None:
    default_delays = delays or [20, 40, 60]
    if retry_after is not None:
        try:
            delay = min(max(int(float(retry_after)) + 2, 5), 90)
        except Exception:
            delay = default_delays[min(attempt - 1, len(default_delays) - 1)]
    else:
        delay = default_delays[min(attempt - 1, len(default_delays) - 1)]

    reason_txt = (
        "Serwer API chwilowo przeciążony (HTTP 503)"
        if "503" in str(context)
        else "Limit zapytań API (HTTP 429)"
    )
    print(
        f"⏳ [{context}] {reason_txt}. Bezpiecznik aktywny — czekam {delay} s (próba {attempt})...",
        flush=True,
    )
    for _ in range(delay):
        time.sleep(1)


def _dedupe_engines(engines: list[dict]) -> list[dict]:
    """Removes duplicate engines (same api_url + model_id), preserving priority order."""
    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for eng in engines:
        if not eng:
            continue
        key = (
            (eng.get("api_url") or "").strip().rstrip("/").lower(),
            (eng.get("model_id") or "").strip().lower(),
        )
        if not key[0] or not key[1] or key in seen:
            continue
        seen.add(key)
        unique.append(eng)
    return unique
