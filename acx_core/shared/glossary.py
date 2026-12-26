"""Shared 4-column glossary parser, priority resolver (col 3 > col 4 > col 2) and atomic I/O."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import os
import shutil
import threading
import time
from datetime import datetime

if os.name == "nt":
    import msvcrt
else:
    import fcntl

logger = logging.getLogger(__name__)

_GLOSSARY_IO_LOCK = threading.RLock()
_THREAD_FILE_LOCKS = threading.local()


def _lock_file_path(glossary_path: str) -> str:
    return f"{glossary_path}.lock" if glossary_path else ""


@contextmanager
def _glossary_lock(glossary_path: str, timeout_sec: float = 10.0):
    """Thread-safe (RLock) and cross-process file lock for glossary read/modify/write."""
    with _GLOSSARY_IO_LOCK:
        if not glossary_path:
            yield
            return
        lock_path = os.path.abspath(_lock_file_path(glossary_path))
        held: dict[str, int] = getattr(_THREAD_FILE_LOCKS, "held", None)
        if held is None:
            held = {}
            _THREAD_FILE_LOCKS.held = held
        if held.get(lock_path, 0) > 0:
            held[lock_path] += 1
            try:
                yield
            finally:
                held[lock_path] -= 1
            return

        os.makedirs(os.path.dirname(lock_path) or ".", exist_ok=True)
        fh = None
        locked = False
        try:
            fh = open(lock_path, "a+b")
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"0")
                fh.flush()
            deadline = time.monotonic() + max(0.1, float(timeout_sec))
            while True:
                try:
                    fh.seek(0)
                    if os.name == "nt":
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        logger.warning(
                            "Przekroczono czas oczekiwania (%.1fs) na blokadę glosariusza %s — kontynuuję bez blokady.",
                            timeout_sec,
                            os.path.basename(lock_path),
                        )
                        break
                    time.sleep(0.02)
            held[lock_path] = 1
            yield
        finally:
            if lock_path in held:
                held[lock_path] = max(0, held[lock_path] - 1)
                if held[lock_path] == 0:
                    held.pop(lock_path, None)
            if fh is not None:
                if locked:
                    try:
                        fh.seek(0)
                        if os.name == "nt":
                            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                try:
                    fh.close()
                except OSError:
                    pass


def _backup_if_corrupted(file_path: str, *, is_json: bool) -> str | None:
    """If an existing glossary file is corrupted, preserve a copy as <name>.uszkodzony_<stamp>."""
    if not file_path or not os.path.isfile(file_path):
        return None
    corrupted = False
    try:
        if is_json:
            with open(file_path, "r", encoding="utf-8") as fh:
                parsed = json.load(fh)
            if not isinstance(parsed, (dict, list)):
                corrupted = True
        else:
            with open(file_path, "r", encoding="utf-8") as fh:
                lines = [ln.strip() for ln in fh if ln.strip() and not ln.strip().startswith("#")]
            if lines and not any(_parse_glossary_txt_line(ln) for ln in lines):
                corrupted = True
    except Exception:
        corrupted = True

    if not corrupted:
        return None

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = f"{file_path}.uszkodzony_{stamp}"
    idx = 1
    while os.path.exists(backup_path):
        backup_path = f"{file_path}.uszkodzony_{stamp}_{idx}"
        idx += 1
    try:
        shutil.copy2(file_path, backup_path)
        logger.warning("Zachowano uszkodzony plik glosariusza jako %s", os.path.basename(backup_path))
        return backup_path
    except OSError as err:
        logger.warning("Nie udało się skopiować uszkodzonego pliku glosariusza %s: %s", file_path, err)
        return None


def _replace_with_retry(src: str, dst: str, retries: int = 8) -> None:
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(0.03 * (attempt + 1))


def _parse_glossary_txt_line(raw_line: str) -> dict | None:
    """Parses 4-column glossary text line: 'orig = trans => human_edit | AI: ai_edit'."""
    ln = (raw_line or "").strip()
    if not ln or ln.startswith("#") or "=" not in ln:
        return None
    ai_edit = ""
    if "| AI:" in ln:
        ln, ai_part = ln.split("| AI:", 1)
        ai_edit = ai_part.strip()
        ln = ln.strip()
    orig, rest = ln.split("=", 1)
    orig = orig.strip()
    rest = rest.strip()
    if "=>" in rest:
        tr, he = rest.split("=>", 1)
        tr, he = tr.strip(), he.strip()
    else:
        tr, he = rest, ""
    if (len(orig) >= 2 and (tr or he or ai_edit)) or (tr and (he or ai_edit)):
        return {"original": orig, "translation": tr, "human_edit": he, "ai_edit": ai_edit}
    return None


def _entry_dedupe_key(entry: dict) -> tuple[str, str]:
    orig = (entry.get("original") or "").strip().lower()
    tr = (entry.get("translation") or "").strip().lower()
    return ("o", orig) if len(orig) >= 2 else ("t", tr)


def active_glossary_value(entry: dict) -> str:
    """Returns effective translation according to priority: human_edit (col 3) > ai_edit (col 4) > translation (col 2)."""
    return (entry.get("human_edit") or entry.get("ai_edit") or entry.get("translation") or "").strip()


def compute_glossary_hash(entries: list[dict]) -> str:
    """Computes canonical 8-char SHA-1 hash of active glossary mappings."""
    active_dict: dict[str, str] = {}
    for e in entries or []:
        orig = (e.get("original") or "").strip()
        val = active_glossary_value(e)
        if len(orig) >= 2 and val:
            active_dict[orig] = val
    if not active_dict:
        return ""
    canon = json.dumps(active_dict, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(canon.encode("utf-8")).hexdigest()[:8]


def get_glossary_json_path(glossary_path: str) -> str:
    if not glossary_path:
        return ""
    if glossary_path.lower().endswith(".txt"):
        return glossary_path[:-4] + ".json"
    if glossary_path.lower().endswith(".json"):
        return glossary_path
    return glossary_path + ".json"


def get_glossary_editor_path(glossary_path: str) -> str:
    if not glossary_path:
        return ""
    if glossary_path.lower().endswith(".txt"):
        return glossary_path[:-4] + "_editor.json"
    if glossary_path.lower().endswith(".json"):
        return glossary_path[:-5] + "_editor.json"
    return glossary_path + "_editor.json"


def _parse_json_glossary_file(json_path: str) -> list[dict]:
    """Parses 4-column {'entries': [...]}, list of entry dicts, or flat {'term': 'translation'} JSON."""
    if not json_path or not os.path.isfile(json_path):
        return []
    out: list[dict] = []
    try:
        with open(json_path, "r", encoding="utf-8", errors="replace") as f:
            raw = json.load(f)
    except Exception:
        return []

    if isinstance(raw, dict):
        if isinstance(raw.get("entries"), list):
            items = raw["entries"]
        else:
            for k, v in raw.items():
                if str(k).startswith("_") or str(k).lower() in ("version", "updated_at", "profile"):
                    continue
                orig = str(k).strip()
                if isinstance(v, dict):
                    tr = str(v.get("translation") or "").strip()
                    he = str(v.get("human_edit") or "").strip()
                    ae = str(v.get("ai_edit") or "").strip()
                    src = str(v.get("source") or "").strip()
                else:
                    tr = str(v or "").strip()
                    he = ""
                    ae = ""
                    src = "manual_json"
                if len(orig) >= 2 and (tr or he or ae):
                    out.append({"original": orig, "translation": tr or he or ae, "human_edit": he, "ai_edit": ae, "source": src})
            return out
    elif isinstance(raw, list):
        items = raw
    else:
        return []

    for it in items:
        if not isinstance(it, dict):
            continue
        orig = str(it.get("original") or "").strip()
        tr = str(it.get("translation") or "").strip()
        he = str(it.get("human_edit") or "").strip()
        ae = str(it.get("ai_edit") or "").strip()
        src = str(it.get("source") or "").strip()
        if (len(orig) >= 2 and (tr or he or ae)) or (tr and (he or ae)):
            out.append({"original": orig, "translation": tr, "human_edit": he, "ai_edit": ae, "source": src})
    return out


def _merge_entry_lists(base_entries: list[dict], extra_entries: list[dict], extra_wins: bool = False) -> list[dict]:
    merged: list[dict] = []
    seen: dict[tuple[str, str], int] = {}

    def _absorb(lst: list[dict], override: bool):
        for it in lst:
            entry = {
                "original": str(it.get("original") or "").strip(),
                "translation": str(it.get("translation") or "").strip(),
                "human_edit": str(it.get("human_edit") or "").strip(),
                "ai_edit": str(it.get("ai_edit") or "").strip(),
                "source": str(it.get("source") or "").strip(),
            }
            if not (
                (len(entry["original"]) >= 2 and (entry["translation"] or entry["human_edit"] or entry["ai_edit"]))
                or (entry["translation"] and (entry["human_edit"] or entry["ai_edit"]))
            ):
                continue
            key = _entry_dedupe_key(entry)
            if key in seen:
                cur = merged[seen[key]]
                for fld in ("human_edit", "ai_edit", "translation", "source"):
                    if entry[fld] and (override or not cur[fld]):
                        cur[fld] = entry[fld]
            else:
                seen[key] = len(merged)
                merged.append(entry)

    _absorb(base_entries, override=False)
    _absorb(extra_entries, override=extra_wins)
    return merged


def _read_txt_glossary_file(txt_path: str) -> list[dict]:
    rows: list[dict] = []
    try:
        with open(txt_path, "r", encoding="utf-8", errors="replace") as f:
            for raw_ln in f:
                parsed = _parse_glossary_txt_line(raw_ln)
                if parsed:
                    rows.append(parsed)
    except Exception as err:
        logger.warning("Nie udało się wczytać glosariusza TXT: %s", err)
    return rows


def load_glossary_entries(glossary_path: str) -> list[dict]:
    """Loads 4-column glossary (original | translation | human_edit | ai_edit) from *.json, *_editor.json and *.txt."""
    with _glossary_lock(glossary_path):
        json_path = get_glossary_json_path(glossary_path)
        ed_path = get_glossary_editor_path(glossary_path)

        sources: list[tuple[float, list[dict]]] = []
        if ed_path and os.path.isfile(ed_path):
            sources.append((os.path.getmtime(ed_path), _parse_json_glossary_file(ed_path)))
        if json_path and json_path != ed_path and os.path.isfile(json_path):
            sources.append((os.path.getmtime(json_path), _parse_json_glossary_file(json_path)))
        if glossary_path and glossary_path.lower().endswith(".txt") and os.path.isfile(glossary_path):
            sources.append((os.path.getmtime(glossary_path), _read_txt_glossary_file(glossary_path)))

        sources.sort(key=lambda x: x[0])
        merged: list[dict] = []
        for _, lst in sources:
            merged = _merge_entry_lists(merged, lst, extra_wins=True)
        return merged


def load_glossary_dict(glossary_path: str) -> dict[str, str]:
    """Returns active glossary mapping with priority: human_edit > ai_edit > translation."""
    glossary: dict[str, str] = {}
    for e in load_glossary_entries(glossary_path):
        orig = e["original"].strip()
        active_val = active_glossary_value(e)
        if len(orig) >= 2 and active_val:
            glossary[orig] = active_val
    return glossary


def load_book_glossary_entries(book_dir: str) -> tuple[list[dict], list[str]]:
    """Loads and merges all glossary files inside a book backup directory (*_glossary.json, *_editor.json, *_glossary.txt)."""
    if not os.path.isdir(book_dir):
        return [], []
    sources: list[tuple[float, str, list[dict]]] = []
    for fn in os.listdir(book_dir):
        full_p = os.path.join(book_dir, fn)
        if not os.path.isfile(full_p):
            continue
        low = fn.lower()
        if low.endswith(("_glossary.json", "_editor.json")):
            sources.append((os.path.getmtime(full_p), fn, _parse_json_glossary_file(full_p)))
        elif low.endswith("_glossary.txt"):
            sources.append((os.path.getmtime(full_p), fn, _read_txt_glossary_file(full_p)))

    sources.sort(key=lambda x: x[0])
    merged: list[dict] = []
    seen: dict[tuple[str, str], int] = {}
    used_files: list[str] = []

    for _, fn, lst in sources:
        used_files.append(fn)
        for it in lst:
            orig = it["original"].strip()
            tr = it["translation"].strip()
            he = it["human_edit"].strip()
            ae = it["ai_edit"].strip()
            key = ("o", orig.lower()) if len(orig) >= 2 else ("t", tr.lower())
            if key in seen:
                cur = merged[seen[key]]
                if he:
                    cur["human_edit"] = he
                if ae:
                    cur["ai_edit"] = ae
                if tr and not cur["translation"]:
                    cur["translation"] = tr
            else:
                seen[key] = len(merged)
                merged.append({"original": orig, "translation": tr, "human_edit": he, "ai_edit": ae})

    return merged, used_files


def save_glossary_entries(glossary_path: str, entries: list[dict]) -> None:
    """Atomically writes 4-column glossary to *_glossary.json, *_editor.json and *_glossary.txt."""
    if not glossary_path:
        return
    with _glossary_lock(glossary_path):
        os.makedirs(os.path.dirname(glossary_path) or ".", exist_ok=True)
        cleaned: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for it in entries or []:
            if not isinstance(it, dict):
                continue
            orig = str(it.get("original") or "").strip()
            tr = str(it.get("translation") or "").strip()
            he = str(it.get("human_edit") or "").strip()
            ae = str(it.get("ai_edit") or "").strip()
            src = str(it.get("source") or "").strip()
            if not ((len(orig) >= 2 and (tr or he or ae)) or (tr and (he or ae))):
                continue
            entry = {
                "original": orig,
                "translation": tr or ae or he,
                "human_edit": he,
                "ai_edit": ae,
            }
            if src:
                entry["source"] = src
            key = _entry_dedupe_key(entry)
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(entry)

        payload_json = {
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "entries": cleaned,
        }

        for target_j in (get_glossary_json_path(glossary_path), get_glossary_editor_path(glossary_path)):
            if not target_j:
                continue
            _backup_if_corrupted(target_j, is_json=True)
            tmp_j = target_j + ".tmp"
            with open(tmp_j, "w", encoding="utf-8") as f:
                json.dump(payload_json, f, indent=2, ensure_ascii=False)
            _replace_with_retry(tmp_j, target_j)

        if glossary_path.lower().endswith(".txt"):
            _backup_if_corrupted(glossary_path, is_json=False)
            tmp_txt = glossary_path + ".tmp"
            with open(tmp_txt, "w", encoding="utf-8") as f:
                for it in cleaned:
                    ai_part = f" | AI: {it['ai_edit']}" if it.get("ai_edit") else ""
                    if it["human_edit"]:
                        f.write(f"{it['original']} = {it['translation']} => {it['human_edit']}{ai_part}\n")
                    else:
                        f.write(f"{it['original']} = {it['translation']}{ai_part}\n")
            _replace_with_retry(tmp_txt, glossary_path)


def save_glossary_dict(glossary_path: str, glossary: dict[str, str]) -> None:
    """Writes glossary dict while preserving existing col-3 (human_edit) and col-4 (ai_edit) values."""
    with _glossary_lock(glossary_path):
        existing_entries = load_glossary_entries(glossary_path)
        by_key = {_entry_dedupe_key(e): e for e in existing_entries}
        merged: list[dict] = []
        used: set[tuple[str, str]] = set()
        for orig, trans in glossary.items():
            key = ("o", orig.strip().lower())
            used.add(key)
            if key in by_key:
                old = by_key[key]
                merged.append({
                    "original": orig,
                    "translation": old["translation"] or trans,
                    "human_edit": old.get("human_edit", ""),
                    "ai_edit": old.get("ai_edit", ""),
                    "source": old.get("source", ""),
                })
            else:
                merged.append({"original": orig, "translation": trans, "human_edit": "", "ai_edit": "", "source": "scanner"})
        for e in existing_entries:
            if _entry_dedupe_key(e) not in used and (e.get("human_edit") or e.get("ai_edit")):
                merged.append(e)
        save_glossary_entries(glossary_path, merged)


def merge_ai_glossary_updates(
    glossary_path: str,
    updates: dict[str, str],
    source: str = "ai_teacher",
) -> list[tuple[str, str]]:
    """Appends/updates AI-suggested terms in col 4 (ai_edit), NEVER overwriting col 3 (human_edit)."""
    if not glossary_path or not updates:
        return []
    with _glossary_lock(glossary_path):
        entries = load_glossary_entries(glossary_path)
        by_key = {_entry_dedupe_key(e): e for e in entries}
        added_or_updated: list[tuple[str, str]] = []

        for raw_k, raw_v in updates.items():
            orig = str(raw_k or "").strip()
            val = str(raw_v or "").strip()
            if len(orig) < 2 or len(orig) > 80 or not val or len(val) > 120:
                continue
            key = ("o", orig.lower())
            if key in by_key:
                cur = by_key[key]
                if cur.get("human_edit"):
                    continue
                if cur.get("ai_edit", "").lower() != val.lower() and cur.get("translation", "").lower() != val.lower():
                    cur["ai_edit"] = val
                    cur["source"] = source
                    added_or_updated.append((orig, val))
            else:
                new_e = {
                    "original": orig,
                    "translation": val,
                    "human_edit": "",
                    "ai_edit": val,
                    "source": source,
                }
                entries.append(new_e)
                by_key[key] = new_e
                added_or_updated.append((orig, val))

        if added_or_updated:
            save_glossary_entries(glossary_path, entries)
        return added_or_updated
