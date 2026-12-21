"""Unified logging, live GUI queue tee, automatic API-key masking and log rotation."""

from __future__ import annotations

import atexit
import os
import queue
import re
import threading
import time
from typing import Callable

_SECRET_PATTERNS = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{12,}", re.IGNORECASE), r"\1***"),
    (re.compile(r"([?&]key=)[A-Za-z0-9._\-]{12,}", re.IGNORECASE), r"\1***"),
    (re.compile(r"\b(sk-(?:proj-|or-v1-)?|gsk_|AIza)[A-Za-z0-9._\-]{10,}"), r"\1***"),
]


def mask_secrets(text: str) -> str:
    """Masks API keys and bearer tokens before writing logs or bug reports."""
    if not text:
        return text
    out = text
    for rx, repl in _SECRET_PATTERNS:
        if rx.search(out):
            out = rx.sub(repl, out)
    return out


class TeeLogger:
    """Writes log output to both a UTF-8 log file and a non-blocking terminal/GUI queue."""

    def __init__(
        self,
        log_path: str,
        original_stream,
        localize_fn: Callable[[str], str] | None = None,
        mask_api_keys: bool = True,
    ):
        self.terminal = original_stream
        self.log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        self._localize_fn = localize_fn
        self._mask_api_keys = mask_api_keys
        self._lock = threading.Lock()
        self._tls = threading.local()
        self._term_q: queue.Queue = queue.Queue()
        self._term_dead = False
        self._term_thread = threading.Thread(target=self._term_writer, daemon=True)
        self._term_thread.start()
        try:
            atexit.register(self._drain_quick)
        except Exception:  # intentionally silent: logger internals; atexit registration is best-effort
            pass

    def _drain_quick(self) -> None:
        t_end = time.time() + 3
        while self._term_q.unfinished_tasks and time.time() < t_end and not self._term_dead:
            time.sleep(0.05)

    def _term_writer(self) -> None:
        while True:
            item = self._term_q.get()
            if item is None:
                self._term_q.task_done()
                break
            if not self._term_dead:
                try:
                    self.terminal.write(item)
                    self.terminal.flush()
                except Exception:
                    self._term_dead = True
            self._term_q.task_done()

    def _emit_locked(self, text: str) -> None:
        if not text:
            return
        if self._mask_api_keys:
            text = mask_secrets(text)
        if self._localize_fn is not None:
            text = self._localize_fn(text)
        if not self.log_file.closed:
            self.log_file.write(text)
            self.log_file.flush()
        self._term_q.put(text)

    def write(self, message: str) -> None:
        if not message:
            return
        buf = getattr(self._tls, "buf", "") + message
        if "\n" in buf:
            idx = buf.rfind("\n") + 1
            to_emit, self._tls.buf = buf[:idx], buf[idx:]
            with self._lock:
                self._emit_locked(to_emit)
        else:
            self._tls.buf = buf

    def flush(self) -> None:
        rem = getattr(self._tls, "buf", "")
        if rem:
            self._tls.buf = ""
            with self._lock:
                self._emit_locked(rem)
        with self._lock:
            if not self.log_file.closed:
                self.log_file.flush()

    def close(self) -> None:
        self.flush()
        t_end = time.time() + 5
        while self._term_q.unfinished_tasks and time.time() < t_end and not self._term_dead:
            time.sleep(0.05)
        with self._lock:
            try:
                if not self.log_file.closed:
                    self.log_file.flush()
                    self.log_file.close()
            except Exception:  # intentionally silent: closing log file at shutdown (logging from logger risks recursion)
                pass


def emit_progress(percent: int, stage: str = "") -> None:
    pct = max(0, min(100, int(percent)))
    print(f"@@PROGRESS:{pct}|{stage}@@", flush=True)


def cleanup_old_logs(logs_dir: str, retention_days: int = 7, keep_min: int = 5) -> int:
    if not retention_days or retention_days <= 0 or not os.path.isdir(logs_dir):
        return 0
    cutoff = time.time() - (retention_days * 86400)
    files = []
    for name in os.listdir(logs_dir):
        full_path = os.path.join(logs_dir, name)
        if os.path.isfile(full_path) and name.lower().endswith((".txt", ".log")):
            try:
                files.append((os.path.getmtime(full_path), full_path))
            except OSError:
                pass
    files.sort(key=lambda x: x[0], reverse=True)
    removed = 0
    for _, path in [item for item in files[keep_min:] if item[0] < cutoff]:
        try:
            os.remove(path)
            removed += 1
        except OSError:
            pass
    return removed
