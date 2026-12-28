"""OpenAI-compatible HTTP/SSE client with RPM pacing, loop kill-switch and retry guard."""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from acx_core.llm.router import (
    _mark_model_dead,
    _mark_provider_dead,
    _remember_quota_exhausted,
    is_hard_quota_exhausted,
    is_rate_limit_error,
    wait_for_rate_limit,
)

logger = logging.getLogger(__name__)

_ORIG_URLOPEN = urllib.request.urlopen

_CLIENT_CFG = {
    "use_streaming": os.environ.get("AQUARIUS_STREAMING", "1").strip() != "0",
    "cloud_idle_timeout": max(20, min(300, int(os.environ.get("AQUARIUS_CLOUD_TIMEOUT", "60") or 60))),
    "ai_temperature": max(0.0, min(1.0, float(os.environ.get("AQUARIUS_TEMPERATURE", "0.2") or 0.2))),
    "disable_reasoning": os.environ.get("AQUARIUS_DISABLE_REASONING", "1").strip() == "1",
}


def configure_client(
    *,
    use_streaming: bool | None = None,
    cloud_idle_timeout: int | None = None,
    ai_temperature: float | None = None,
    disable_reasoning: bool | None = None,
) -> None:
    """Updates runtime client defaults (e.g. after Vision audit or profile switch)."""
    if use_streaming is not None:
        _CLIENT_CFG["use_streaming"] = bool(use_streaming)
    if cloud_idle_timeout is not None:
        _CLIENT_CFG["cloud_idle_timeout"] = max(20, min(300, int(cloud_idle_timeout)))
    if ai_temperature is not None:
        _CLIENT_CFG["ai_temperature"] = max(0.0, min(1.0, float(ai_temperature)))
    if disable_reasoning is not None:
        _CLIENT_CFG["disable_reasoning"] = bool(disable_reasoning)


def _apply_llm_controls(payload: dict, api_url: str, model_id: str, apply_temperature: bool = True) -> dict:
    """Applies temperature and disables hidden reasoning for supported engines."""
    if apply_temperature:
        payload["temperature"] = _CLIENT_CFG["ai_temperature"]
    if _CLIENT_CFG["disable_reasoning"]:
        u_low = (api_url or "").lower()
        m_low = (model_id or "").lower()
        if "api.z.ai" in u_low or "bigmodel.cn" in u_low:
            payload["thinking"] = {"type": "disabled"}
        elif "api.deepseek.com" in u_low and "flash" in m_low:
            # deepseek-flash domyślnie uruchamia thinking mode — wyłączamy przy DISABLE_REASONING (z fallbackiem HTTP 400)
            payload["thinking"] = {"type": "disabled"}
        elif u_low.startswith("http://") and any(
            k in m_low for k in ("gemma-4", "qwen3", "gpt-oss", "thinking", "reasoner", "-r1", "qwq")
        ):
            payload["reasoning_effort"] = "none"
        elif "generativelanguage.googleapis.com" in u_low and any(
            k in m_low for k in ("flash", "lite", "gemini-2.5", "gemini-3")
        ):
            payload["reasoning_effort"] = "none"
        elif "openrouter.ai" in u_low and any(
            k in m_low for k in ("gemini", "flash", "qwen3", "thinking", "reasoner", "-r1", "qwq")
        ):
            payload["reasoning"] = {"effort": "none", "exclude": True}
        elif "api.groq.com" in u_low and "gpt-oss" in m_low:
            payload["reasoning_effort"] = "low"
    return payload


class _SafeResponse:
    def __init__(self, raw_bytes: bytes):
        self._raw = raw_bytes

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


_RPM_META_LOCK = threading.Lock()
_RPM_KEY_LOCKS: dict[tuple[str, str], threading.Lock] = {}
_RPM_LAST_TS: dict[tuple[str, str], float] = {}


def _acquire_rpm_slot(req, min_gap_cloud: float = 1.6) -> None:
    """Enforces a minimum gap between concurrent requests sharing the same cloud API key."""
    if not isinstance(req, urllib.request.Request):
        return
    full_u = (req.full_url or "").strip()
    low_u = full_u.lower()
    if low_u.startswith("http://") or "translate.googleapis.com" in low_u:
        return
    parsed = urllib.parse.urlparse(full_u)
    host = (parsed.netloc or "").lower()
    auth = (req.get_header("Authorization") or req.headers.get("Authorization") or "").strip()
    slot_key = (host, auth)

    with _RPM_META_LOCK:
        lk = _RPM_KEY_LOCKS.get(slot_key)
        if lk is None:
            lk = threading.Lock()
            _RPM_KEY_LOCKS[slot_key] = lk

    with lk:
        now = time.monotonic()
        last = _RPM_LAST_TS.get(slot_key, 0.0)
        wait_s = min_gap_cloud - (now - last)
        if wait_s > 0:
            time.sleep(wait_s)
        _RPM_LAST_TS[slot_key] = time.monotonic()


def _is_transient_conn_error(exc: Exception, is_local: bool = False) -> bool:
    if isinstance(exc, (http.client.RemoteDisconnected, http.client.IncompleteRead, http.client.BadStatusLine, ConnectionResetError, BrokenPipeError)):
        return True
    if isinstance(exc, ssl.SSLError):
        return True
    if isinstance(exc, urllib.error.URLError):
        low = str(exc).lower()
        if is_local and ("refused" in low or "10061" in low):
            return False
        if isinstance(getattr(exc, "reason", None), (TimeoutError, socket.timeout)):
            return False
        return True
    return False


def _extract_choice_text(choice: dict, prefer_delta: bool = False) -> str:
    if not isinstance(choice, dict):
        return ""
    containers = (choice.get("delta"), choice.get("message")) if prefer_delta else (choice.get("message"), choice.get("delta"))
    for box in containers:
        if not isinstance(box, dict):
            continue
        content = box.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(part, dict) and part.get("type") in (None, "text", "output_text"):
                    t_val = part.get("text")
                    if isinstance(t_val, str):
                        parts.append(t_val)
            if parts:
                return "".join(parts)
    txt = choice.get("text")
    return txt if isinstance(txt, str) else ""


def _parse_chat_json_body(raw_bytes: bytes) -> str:
    data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    if isinstance(data, dict) and data.get("error"):
        err_obj = data["error"]
        err_msg = err_obj.get("message", str(err_obj)) if isinstance(err_obj, dict) else str(err_obj)
        raise RuntimeError(f"API error: {err_msg}")
    choices = data.get("choices") if isinstance(data, dict) else None
    if isinstance(choices, list) and choices:
        if choices[0].get("finish_reason") == "length":
            print("  ⚠️ Ostrzeżenie: odpowiedź modelu osiągnęła limit tokenów (finish_reason=length).", flush=True)
        return _extract_choice_text(choices[0], prefer_delta=False)
    return ""


class _StreamLoopAborted(RuntimeError):
    """Raised when an SSE stream is aborted mid-flight due to a repetition loop or length explosion."""


def _detect_tail_ngram_loop(buf_tail: str) -> bool:
    """Fast SSE tail loop detector (80-char n-grams repeating >=4x consecutively or >=6x in 2000 chars)."""
    norm = re.sub(r"\s+", " ", buf_tail[-2400:]).strip()
    n = len(norm)
    if n < 320:
        return False
    window = norm[-2000:]
    win = 80
    if len(window) < win * 4:
        return False
    checked: set[str] = set()
    for pos in range(0, len(window) - win + 1, 25):
        gram = window[pos:pos + win]
        if gram in checked:
            continue
        checked.add(gram)
        cnt = window.count(gram)
        if cnt >= 6:
            return True
        if cnt >= 4:
            positions: list[int] = []
            start = 0
            while True:
                idx_f = window.find(gram, start)
                if idx_f == -1:
                    break
                positions.append(idx_f)
                start = idx_f + win
            consec = 1
            for k in range(1, len(positions)):
                if positions[k] - positions[k - 1] <= 300:
                    consec += 1
                    if consec >= 4:
                        return True
                else:
                    consec = 1
    return False


def _read_sse_chat_response(
    resp,
    total_deadline: float,
    source_chars: int = 0,
    max_char_mult: float = 0.0,
) -> str:
    """Reads an SSE (or plain JSON) chat completion response with live loop and length kill-switches."""
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype and "text/event-stream" not in ctype:
        return _parse_chat_json_body(resp.read())

    chunks: list[str] = []
    non_sse_lines: list[bytes] = []
    saw_sse = "text/event-stream" in ctype
    finish_reason = ""
    hard_char_limit = max(4000, int(source_chars * max_char_mult)) if (source_chars > 0 and max_char_mult > 0) else 0
    total_chars = 0
    last_loop_check_chars = 0
    t_stream_start = time.monotonic()

    while True:
        if time.monotonic() > total_deadline:
            raise TimeoutError("timed out (przekroczony łączny limit czasu strumienia SSE)")
        raw_line = resp.readline()
        if not raw_line:
            break
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if line.startswith(":") or line.startswith("event:"):
            saw_sse = True
            continue
        if line.startswith("data:"):
            saw_sse = True
            data_str = line[5:].strip()
            if not data_str:
                continue
            if data_str == "[DONE]":
                break
            try:
                evt = json.loads(data_str)
            except json.JSONDecodeError:
                continue
            if isinstance(evt, dict) and evt.get("error"):
                err_obj = evt["error"]
                err_msg = err_obj.get("message", str(err_obj)) if isinstance(err_obj, dict) else str(err_obj)
                raise RuntimeError(f"SSE stream error: {err_msg}")
            choices = evt.get("choices") if isinstance(evt, dict) else None
            if isinstance(choices, list) and choices:
                ch0 = choices[0]
                piece = _extract_choice_text(ch0, prefer_delta=True)
                if piece:
                    chunks.append(piece)
                    total_chars += len(piece)
                    if hard_char_limit and total_chars > hard_char_limit:
                        elapsed_s = time.monotonic() - t_stream_start
                        try:
                            resp.close()
                        except Exception:  # intentionally silent: closing aborted stream
                            pass
                        print(
                            f"  🛑 Przerwano strumień SSE w locie: przekroczony limit ×{max_char_mult:.1f} "
                            f"({total_chars} / {hard_char_limit} zn.) po {elapsed_s:.0f} s",
                            flush=True,
                        )
                        raise _StreamLoopAborted(f"SSE limit ×{max_char_mult:.1f} ({total_chars} zn.)")
                    if source_chars > 0 and total_chars >= 1200 and (total_chars - last_loop_check_chars) >= 500:
                        last_loop_check_chars = total_chars
                        tail_buf = "".join(chunks[-120:])
                        if _detect_tail_ngram_loop(tail_buf):
                            elapsed_s = time.monotonic() - t_stream_start
                            try:
                                resp.close()
                            except Exception:  # intentionally silent: closing aborted stream
                                pass
                            print(
                                f"  🛑 Przerwano strumień SSE w locie: wykryto zapętlenie ({total_chars} zn.) po {elapsed_s:.0f} s",
                                flush=True,
                            )
                            raise _StreamLoopAborted(f"SSE zapętlenie po {elapsed_s:.0f} s ({total_chars} zn.)")
                fr = ch0.get("finish_reason")
                if fr:
                    finish_reason = str(fr)
        elif not saw_sse:
            non_sse_lines.append(raw_line)
            if line.startswith("{"):
                rest = resp.read()
                return _parse_chat_json_body(b"".join(non_sse_lines) + rest)

    if non_sse_lines and not saw_sse:
        return _parse_chat_json_body(b"".join(non_sse_lines))

    if finish_reason == "length":
        print("  ⚠️ Ostrzeżenie (SSE): odpowiedź modelu osiągnęła limit tokenów (finish_reason=length).", flush=True)
    return "".join(chunks)


def safe_urlopen(req, timeout: int = 180, max_retries: int = 4, retry_delays: list[int] | None = None):
    if isinstance(req, urllib.request.Request) and not req.has_header("User-agent"):
        req.add_header(
            "User-Agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
    is_local = isinstance(req, urllib.request.Request) and (req.full_url or "").lower().startswith("http://")
    conn_delays = [3, 7, 15]
    for attempt in range(1, max_retries + 1):
        try:
            _acquire_rpm_slot(req)
            with _ORIG_URLOPEN(req, timeout=timeout) as resp:
                return _SafeResponse(resp.read())
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="ignore")
            except Exception:
                logger.debug("Failed to read HTTP error body", exc_info=True)
            if err_body.lstrip().lower().startswith(("<!doctype", "<html")):
                _t = re.search(r"<title>(.*?)</title>", err_body, flags=re.IGNORECASE | re.DOTALL)
                err_body = re.sub(r"\s+", " ", _t.group(1)).strip() if _t else "HTML error page"
            if e.code == 429 and is_hard_quota_exhausted(err_body):
                auth_hdr = req.get_header("Authorization") or req.headers.get("Authorization") or ""
                tok_key = auth_hdr.replace("Bearer ", "").strip()
                base_u = re.sub(r"/chat/completions.*$", "", req.full_url, flags=re.IGNORECASE)
                _remember_quota_exhausted(base_u, tok_key, err_body)
                raise urllib.error.HTTPError(e.url, e.code, f"{e.reason} | {err_body[:240]}", e.headers, None)
            if e.code in (429, 502, 503, 504) and attempt < max_retries:
                retry_hdr = e.headers.get("Retry-After") if e.headers else None
                wait_for_rate_limit(attempt, retry_after=retry_hdr, context=f"HTTP {e.code}", delays=retry_delays)
                continue
            if e.code in (401, 402, 403):
                auth_hdr = req.get_header("Authorization") or req.headers.get("Authorization") or ""
                tok_key = auth_hdr.replace("Bearer ", "").strip()
                base_u = re.sub(r"/chat/completions.*$", "", req.full_url, flags=re.IGNORECASE)
                _mark_provider_dead(base_u, tok_key, f"HTTP {e.code}")
            elif e.code == 404:
                base_u = re.sub(r"/chat/completions.*$", "", req.full_url, flags=re.IGNORECASE)
                req_model = ""
                try:
                    if req.data:
                        req_model = str(json.loads(req.data.decode("utf-8")).get("model") or "")
                except Exception:
                    logger.debug("Failed to read model name from request", exc_info=True)
                if req_model:
                    _mark_model_dead(base_u, req_model, "HTTP 404 model_not_found")
            raise urllib.error.HTTPError(e.url, e.code, f"{e.reason} | {err_body[:240]}", e.headers, None)
        except Exception as e:
            if _is_transient_conn_error(e, is_local=is_local) and attempt < max_retries:
                wait_s = conn_delays[min(attempt - 1, len(conn_delays) - 1)]
                print(f"  ↻ Chwilowe zerwanie połączenia ({type(e).__name__}) — ponawiam za {wait_s} s (próba {attempt}/{max_retries})...", flush=True)
                time.sleep(wait_s)
                continue
            raise


def normalize_api_url(url: str) -> str:
    """Local server address without a path (``http://127.0.0.1:1234``) gets ``/v1``: LM Studio, Ollama and LiteRT need it."""
    u = str(url or "").strip().rstrip("/")
    return u + "/v1" if re.match(r"^http://[^/]+$", u, flags=re.IGNORECASE) else u


def safe_chat_completion(
    api_url: str,
    api_key: str,
    payload: dict,
    idle_timeout: int | None = None,
    total_timeout: int | None = None,
    max_retries: int = 2,
    retry_delays: list[int] | None = None,
    use_stream: bool | None = None,
    apply_controls: bool = True,
    apply_temperature: bool = False,
    source_chars: int = 0,
    max_char_mult: float = 0.0,
) -> str:
    """Sends /chat/completions with SSE streaming, HTTP 400 fallback and transient retry protection."""
    api_url = normalize_api_url(api_url)
    url = api_url + "/chat/completions"
    is_local = api_url.lower().startswith("http://")
    stream_on = _CLIENT_CFG["use_streaming"] if use_stream is None else bool(use_stream)
    sock_timeout = idle_timeout if idle_timeout is not None else (300 if is_local else _CLIENT_CFG["cloud_idle_timeout"])
    hard_total = total_timeout if total_timeout is not None else (900 if is_local else max(240, sock_timeout * 4))

    req_payload = dict(payload)
    if apply_controls:
        req_payload = _apply_llm_controls(
            req_payload,
            api_url,
            str(req_payload.get("model") or ""),
            apply_temperature=apply_temperature,
        )

    conn_delays = [3, 8, 15]
    fallback_stripped = False
    attempt = 1

    while attempt <= max_retries:
        cur_payload = dict(req_payload)
        if stream_on:
            cur_payload["stream"] = True
        else:
            cur_payload.pop("stream", None)

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        }
        if stream_on:
            headers["Accept"] = "text/event-stream, application/json"

        req = urllib.request.Request(
            url,
            data=json.dumps(cur_payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            _acquire_rpm_slot(req)
            deadline = time.monotonic() + hard_total
            with _ORIG_URLOPEN(req, timeout=sock_timeout) as resp:
                if stream_on:
                    return _read_sse_chat_response(
                        resp,
                        total_deadline=deadline,
                        source_chars=source_chars,
                        max_char_mult=max_char_mult,
                    )
                return _parse_chat_json_body(resp.read())
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="ignore")
            except Exception:
                logger.debug("Failed to read HTTP error body", exc_info=True)
            low_body = err_body.lower()

            if e.code == 400 and not fallback_stripped:
                changed = False
                for bad_key in ("reasoning_effort", "reasoning", "thinking"):
                    if bad_key in req_payload and (bad_key in low_body or "unknown" in low_body or "unsupported" in low_body or "invalid" in low_body):
                        req_payload.pop(bad_key, None)
                        changed = True
                if stream_on and ("stream" in low_body or not changed):
                    stream_on = False
                    changed = True
                if changed:
                    fallback_stripped = True
                    print("  ↻ Serwer zwrócił HTTP 400 dla parametrów rozszerzonych/SSE — ponawiam bez nich...", flush=True)
                    continue

            if e.code == 429 and is_hard_quota_exhausted(err_body):
                _remember_quota_exhausted(api_url, api_key, err_body)
                raise urllib.error.HTTPError(e.url, e.code, f"{e.reason} | {err_body[:240]}", e.headers, None)
            if e.code in (429, 502, 503, 504) and attempt < max_retries:
                retry_hdr = e.headers.get("Retry-After") if e.headers else None
                wait_for_rate_limit(attempt, retry_after=retry_hdr, context=f"HTTP {e.code}", delays=retry_delays)
                attempt += 1
                continue
            if e.code in (401, 402, 403):
                _mark_provider_dead(api_url, api_key, f"HTTP {e.code}")
            elif e.code == 404:
                req_model = str(req_payload.get("model") or "")
                if req_model:
                    _mark_model_dead(api_url, req_model, "HTTP 404 model_not_found")
            raise urllib.error.HTTPError(e.url, e.code, f"{e.reason} | {err_body[:240]}", e.headers, None)
        except _StreamLoopAborted:
            raise
        except Exception as e:
            low_err = str(e).lower()
            if is_hard_quota_exhausted(low_err):
                _remember_quota_exhausted(api_url, api_key, str(e))
                raise
            if is_rate_limit_error(low_err) and attempt < max_retries:
                wait_for_rate_limit(attempt, context="SSE 429/503", delays=retry_delays)
                attempt += 1
                continue
            if _is_transient_conn_error(e, is_local=is_local) and attempt < max_retries:
                wait_s = conn_delays[min(attempt - 1, len(conn_delays) - 1)]
                print(
                    f"  ↻ Zerwane połączenie w trakcie odpowiedzi ({type(e).__name__}) — odrzucam niepełny fragment i ponawiam za {wait_s} s (próba {attempt}/{max_retries})...",
                    flush=True,
                )
                time.sleep(wait_s)
                attempt += 1
                continue
            raise
    return ""
