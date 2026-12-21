"""Backup directory discovery, chunk reset, restore to pdf_out and cancellation helpers."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime

logger = logging.getLogger(__name__)

SNAPSHOT_DIR_NAME = "_ACX_analizy"


def is_book_backup_dir(folder_path: str) -> bool:
    if not folder_path or not os.path.isdir(folder_path):
        return False
    try:
        for fn in os.listdir(folder_path):
            if fn.lower().endswith(".html") and "_chunk_" in fn.lower():
                if os.path.isfile(os.path.join(folder_path, fn)):
                    return True
    except OSError:
        return False
    return False


def discover_book_dirs(target_path: str) -> list[str]:
    target = os.path.abspath(target_path)
    if not os.path.isdir(target):
        return []
    if is_book_backup_dir(target):
        return [target]
    dirs: list[str] = []
    for d in sorted(os.listdir(target), key=lambda s: s.lower()):
        full_d = os.path.join(target, d)
        if os.path.isdir(full_d) and is_book_backup_dir(full_d):
            dirs.append(full_d)
    if not dirs:
        dirs = sorted(
            (os.path.join(target, d) for d in os.listdir(target) if os.path.isdir(os.path.join(target, d))),
            key=lambda s: s.lower(),
        )
    return dirs


def _scan_dir_files(book_dir: str) -> tuple[dict[int, str], dict[int, str], str, dict | None]:
    chunk_htmls: dict[int, str] = {}
    chunk_pdfs: dict[int, str] = {}
    progress_path = ""

    for fname in os.listdir(book_dir):
        full_p = os.path.join(book_dir, fname)
        if not os.path.isfile(full_p):
            continue
        low = fname.lower()
        if low.endswith("_progress.json"):
            progress_path = full_p
            continue
        m_chk = re.search(r"_chunk_(\d+)(?:[._]|$)", fname, flags=re.IGNORECASE)
        if not m_chk:
            continue
        idx = int(m_chk.group(1))
        if low.endswith(".html") and "_toc_skipped" not in low and ".pr_tmp" not in low:
            chunk_htmls.setdefault(idx, full_p)
        elif low.endswith(".pdf"):
            chunk_pdfs[idx] = full_p

    prog_data = None
    if progress_path and os.path.exists(progress_path):
        try:
            with open(progress_path, "r", encoding="utf-8") as f:
                prog_data = json.load(f)
            for k, old_p in (prog_data.get("completed") or {}).items():
                if str(k).isdigit():
                    cand = os.path.join(book_dir, os.path.basename(old_p))
                    if os.path.isfile(cand) and "_toc_skipped" not in cand.lower():
                        chunk_htmls[int(k)] = cand
        except Exception:
            prog_data = None

    return chunk_htmls, chunk_pdfs, progress_path, prog_data


def _ensure_dir(d: str) -> str:
    os.makedirs(d, exist_ok=True)
    return d


def reset_chunks_in_book_dir(
    book_dir: str,
    chunk_indices: list[int],
    restore_to_out_dir: str = "",
) -> dict:
    book_dir = os.path.abspath(book_dir)
    chunk_htmls, _, progress_path, prog_data = _scan_dir_files(book_dir)
    to_reset = sorted(set(int(x) for x in (chunk_indices or [])))

    if not to_reset:
        return {"ok": True, "reset_count": 0, "removed_files": 0, "message": "Brak paczek do zresetowania."}

    if not progress_path or prog_data is None:
        return {
            "ok": False,
            "reset_count": 0,
            "removed_files": 0,
            "message": "Pominięto reset: brak pliku *_progress.json w tym folderze.",
        }

    bak_path = progress_path + ".bak"
    if not os.path.exists(bak_path):
        shutil.copy2(progress_path, bak_path)

    comp = prog_data.get("completed") or {}
    pr_map = prog_data.get("proofread") or {}
    removed_files = 0
    # v1.7.9y: paczki nie są kasowane — trafiają do _ACX_analizy/reset_<data>/ (można je przywrócić)
    keep_dir = os.path.join(book_dir, SNAPSHOT_DIR_NAME, "reset_" + datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
    try:
        shutil.copy2(progress_path, os.path.join(_ensure_dir(keep_dir), os.path.basename(progress_path)))
    except Exception as err:
        logger.warning("Nie udało się skopiować pliku postępu do kopii przed resetem: %s", err)
    for idx in to_reset:
        comp.pop(str(idx), None)
        pr_map.pop(str(idx), None)
        h_path = chunk_htmls.get(idx)
        if h_path and os.path.exists(h_path):
            try:
                shutil.move(h_path, os.path.join(_ensure_dir(keep_dir), os.path.basename(h_path)))
                removed_files += 1
            except OSError:
                pass

    prog_data["completed"] = comp
    prog_data["proofread"] = pr_map
    with open(progress_path, "w", encoding="utf-8") as f:
        json.dump(prog_data, f, indent=2, ensure_ascii=False)

    restored_msg = ""
    if restore_to_out_dir:
        res_cp = restore_backup_to_pdf_out(book_dir, restore_to_out_dir)
        if res_cp.get("ok"):
            restored_msg = f" Skopiowano {res_cp['copied_files']} plików do {restore_to_out_dir}."

    msg = (
        f"Wyczyszczono {len(to_reset)} paczek z progress.json "
        f"(przeniesiono {removed_files} plików HTML do {SNAPSHOT_DIR_NAME}/{os.path.basename(keep_dir)} — można je przywrócić).{restored_msg}"
    )
    return {
        "ok": True,
        "reset_count": len(to_reset),
        "removed_files": removed_files,
        "bak_file": os.path.basename(bak_path),
        "message": msg,
    }


def restore_backup_to_pdf_out(book_dir: str, pdf_out_dir: str) -> dict:
    """Kopiuje paczki robocze, progress.json, okładkę, 4-kol. glosariusz, SQLite i folder grafik z backup/ do pdf_out/."""
    book_dir = os.path.abspath(book_dir)
    pdf_out_dir = os.path.abspath(pdf_out_dir)
    if not os.path.isdir(book_dir):
        return {"ok": False, "copied_files": 0, "message": "Nie znaleziono folderu backupu."}

    os.makedirs(pdf_out_dir, exist_ok=True)
    copied_files = 0
    copied_dirs = 0
    prog_files_copied: list[str] = []

    for fname in os.listdir(book_dir):
        src_p = os.path.join(book_dir, fname)
        dst_p = os.path.join(pdf_out_dir, fname)
        if os.path.isfile(src_p):
            low = fname.lower()
            if (
                "_chunk_" in low
                or low.endswith((
                    "_progress.json",
                    "_cover.png",
                    "_glossary.txt",
                    "_glossary.json",
                    "_editor.json",
                    "_terminology_history.sqlite",
                ))
            ) and not low.endswith(".bak"):
                shutil.copy2(src_p, dst_p)
                copied_files += 1
                if low.endswith("_progress.json"):
                    prog_files_copied.append(dst_p)
        elif os.path.isdir(src_p):
            if fname == SNAPSHOT_DIR_NAME:
                continue  # v1.7.9b: zapisane analizy zostają w backupie
            if os.path.exists(dst_p):
                shutil.copytree(src_p, dst_p, dirs_exist_ok=True)
            else:
                shutil.copytree(src_p, dst_p)
            copied_dirs += 1

    for pf in prog_files_copied:
        try:
            with open(pf, "r", encoding="utf-8") as f:
                pdata = json.load(f)
            remapped = {}
            for k, old_p in (pdata.get("completed") or {}).items():
                new_p = os.path.join(pdf_out_dir, os.path.basename(old_p))
                if os.path.isfile(new_p):
                    remapped[str(k)] = new_p
            pdata["completed"] = remapped
            with open(pf, "w", encoding="utf-8") as f:
                json.dump(pdata, f, indent=2, ensure_ascii=False)
        except Exception as err:
            logger.warning("Nie udało się zaktualizować pliku postępu po przywróceniu kopii: %s", err)

    return {
        "ok": True,
        "copied_files": copied_files,
        "copied_dirs": copied_dirs,
        "message": f"Przywrócono {copied_files} plików (w tym glosariusz/SQLite) i {copied_dirs} folder(ów) grafik do {pdf_out_dir}.",
    }


class AnalysisCancelled(Exception):
    """v1.7.9: analiza przerwana przyciskiem STOP (GUI)."""


def _check_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise AnalysisCancelled()


