"""Atomic progress.json persistence, resume helpers and source-file lock validation."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)

_PROGRESS_LOCK = threading.Lock()


def _backup_corrupted_progress(progress_file: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = f"{progress_file}.uszkodzony_{stamp}"
    idx = 1
    while os.path.exists(backup_path):
        backup_path = f"{progress_file}.uszkodzony_{stamp}_{idx}"
        idx += 1
    try:
        shutil.copy2(progress_file, backup_path)
    except OSError as err:
        logger.warning("Nie udało się skopiować uszkodzonego pliku postępu %s: %s", progress_file, err)
        return ""
    return backup_path


def load_progress(progress_file: str) -> dict[str, Any]:
    """Loads progress.json safely; backs up corrupted files, recovers from .tmp, and raises on persistent lock."""
    if not progress_file or not os.path.exists(progress_file):
        return {"completed": {}, "failed": []}

    raw_text: str | None = None
    for attempt in range(5):
        try:
            with open(progress_file, "r", encoding="utf-8") as f:
                raw_text = f.read()
            break
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.2 * (attempt + 1))
        except UnicodeDecodeError as err:
            logger.warning("Uszkodzone kodowanie pliku postępu (%s): %s", progress_file, err)
            raw_text = None
            break

    if raw_text is not None:
        try:
            data = json.loads(raw_text)
            if isinstance(data, dict):
                return data
        except ValueError as err:
            logger.warning("Uszkodzony JSON w pliku postępu (%s): %s", progress_file, err)

    backup_path = _backup_corrupted_progress(progress_file)
    backup_note = f" (kopia: {os.path.basename(backup_path)})" if backup_path else ""

    tmp_path = progress_file + ".tmp"
    if os.path.isfile(tmp_path):
        try:
            with open(tmp_path, "r", encoding="utf-8") as f_tmp:
                tmp_data = json.load(f_tmp)
            if isinstance(tmp_data, dict):
                print(
                    f"⚠️ Plik postępu ({os.path.basename(progress_file)}) był uszkodzony{backup_note} — "
                    f"odzyskano postęp z {os.path.basename(tmp_path)}.",
                    flush=True,
                )
                return tmp_data
        except Exception as err:
            logger.warning("Nie udało się odzyskać postępu z %s: %s", tmp_path, err)

    print(
        f"⚠️ Plik postępu ({os.path.basename(progress_file)}) jest uszkodzony{backup_note} — używam pustego stanu.",
        flush=True,
    )
    return {"completed": {}, "failed": []}


def save_progress(progress_file: str, progress: dict[str, Any]) -> None:
    """Atomically writes progress.json with Windows file-lock retries and safe fallback."""
    with _PROGRESS_LOCK:
        parent = os.path.dirname(progress_file)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = progress_file + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(progress, f, indent=2, ensure_ascii=False)
        last_err: Exception | None = None
        for attempt in range(8):
            try:
                os.replace(tmp_path, progress_file)
                return
            except PermissionError as e:
                last_err = e
                time.sleep(0.5 * (attempt + 1))
        try:
            with open(progress_file, "w", encoding="utf-8") as f:
                json.dump(progress, f, indent=2, ensure_ascii=False)
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            print(
                f"⚠️ Plik postępu był zablokowany przez inny program — zapisano bezpośrednio ({os.path.basename(progress_file)}).",
                flush=True,
            )
        except Exception:
            print(
                f"⚠️ Nie udało się zapisać postępu (plik zablokowany: {last_err}) — kopia w {os.path.basename(tmp_path)}; tłumaczenie trwa dalej.",
                flush=True,
            )


def find_chunk_html(output_dir: str, chunk_prefix: str) -> str | None:
    """Finds an existing chunk HTML file matching chunk_prefix inside output_dir."""
    pattern = re.compile(rf"^{re.escape(chunk_prefix)}(?:[._]|$)")
    for root, _dirs, files in os.walk(output_dir):
        for file in files:
            if file.endswith(".html") and pattern.match(file) and "cover" not in file:
                return os.path.join(root, file)
    return None


def compute_file_fingerprint(file_path: str, sample_bytes: int = 65536) -> str:
    """Fast deterministic fingerprint (size + SHA-256 of head and tail) to prevent resuming a wrong file."""
    if not file_path or not os.path.isfile(file_path):
        return ""
    size = os.path.getsize(file_path)
    h = hashlib.sha256()
    h.update(str(size).encode("ascii"))
    with open(file_path, "rb") as fh:
        head = fh.read(sample_bytes)
        h.update(head)
        if size > sample_bytes:
            fh.seek(max(0, size - sample_bytes))
            h.update(fh.read(sample_bytes))
    return f"{size}:{h.hexdigest()[:16]}"


def validate_source_file_lock(progress: dict[str, Any], source_path: str) -> tuple[bool, str]:
    """Checks whether source_path matches the fingerprint recorded in progress.json (if any)."""
    recorded = str(progress.get("source_fingerprint") or "").strip()
    if not recorded:
        return True, ""
    current = compute_file_fingerprint(source_path)
    if not current:
        return False, f"Nie znaleziono pliku źródłowego: {source_path}"
    if current != recorded:
        recorded_name = progress.get("source_filename") or "?"
        return (
            False,
            f"Wybrany plik ({os.path.basename(source_path)}) różni się od zapisanego w progress.json ({recorded_name}).",
        )
    return True, ""
