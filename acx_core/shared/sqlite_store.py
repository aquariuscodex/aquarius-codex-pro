"""Shared SQLite terminology & chunk-version history store for Translator and Backup Analyzer."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from collections import Counter
from datetime import datetime

from acx_core.shared.glossary import compute_glossary_hash


class TerminologyVersionStore:
    """Lightweight SQLite store tracking per-chunk glossary, rules and prompt hashes."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self) -> None:
        if not self.db_path:
            return
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        with self._lock:
            conn = sqlite3.connect(self.db_path)
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS chunk_versions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        chunk_idx INTEGER NOT NULL,
                        stage TEXT NOT NULL,
                        engine_model TEXT,
                        bundle_version TEXT NOT NULL,
                        glossary_hash TEXT NOT NULL,
                        rules_hash TEXT NOT NULL,
                        prompt_hash TEXT NOT NULL,
                        glossary_count INTEGER DEFAULT 0,
                        matched_terms_json TEXT,
                        rules_snapshot TEXT,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_cv_chunk_stage ON chunk_versions(chunk_idx, stage)")
                conn.commit()
            finally:
                conn.close()

    def record(
        self,
        chunk_idx: int,
        stage: str,
        engine_model: str,
        bundle: dict,
        matched_terms: dict[str, str] | None = None,
    ) -> None:
        if not self.db_path or not bundle:
            return
        with self._lock:
            try:
                conn = sqlite3.connect(self.db_path)
                try:
                    conn.execute(
                        """
                        INSERT INTO chunk_versions (
                            chunk_idx, stage, engine_model, bundle_version,
                            glossary_hash, rules_hash, prompt_hash, glossary_count,
                            matched_terms_json, rules_snapshot, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            int(chunk_idx),
                            str(stage),
                            str(engine_model or ""),
                            str(bundle.get("bundle_version") or ""),
                            str(bundle.get("glossary_hash") or ""),
                            str(bundle.get("rules_hash") or ""),
                            str(bundle.get("prompt_hash") or ""),
                            len(bundle.get("glossary_dict") or {}),
                            json.dumps(matched_terms or {}, ensure_ascii=False),
                            (bundle.get("rules_text") or "")[:2000],
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        ),
                    )
                    conn.commit()
                finally:
                    conn.close()
            except Exception as e:
                print(f"  [!] Ostrzeżenie zapisu historii wersji SQLite: {e}")

    def get_latest_by_chunk(self, stage: str = "") -> dict[int, dict]:
        if not self.db_path or not os.path.isfile(self.db_path):
            return {}
        with self._lock:
            out: dict[int, dict] = {}
            try:
                conn = sqlite3.connect(self.db_path)
                try:
                    if stage:
                        rows = conn.execute(
                            "SELECT chunk_idx, stage, engine_model, bundle_version, glossary_hash, rules_hash, prompt_hash, glossary_count, matched_terms_json, created_at "
                            "FROM chunk_versions WHERE stage = ? ORDER BY id ASC",
                            (stage,),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT chunk_idx, stage, engine_model, bundle_version, glossary_hash, rules_hash, prompt_hash, glossary_count, matched_terms_json, created_at "
                            "FROM chunk_versions ORDER BY id ASC"
                        ).fetchall()
                    for r in rows:
                        out[int(r[0])] = {
                            "chunk_idx": int(r[0]),
                            "stage": r[1],
                            "engine_model": r[2],
                            "bundle_version": r[3],
                            "glossary_hash": r[4],
                            "rules_hash": r[5],
                            "prompt_hash": r[6],
                            "glossary_count": r[7],
                            "matched_terms": json.loads(r[8]) if r[8] else {},
                            "created_at": r[9],
                        }
                finally:
                    conn.close()
            except Exception:
                return {}
            return out

    def find_outdated_chunks(self, current_bundle: dict, stage: str = "") -> list[dict]:
        """Returns chunks processed on an older glossary or rules.txt version."""
        latest = self.get_latest_by_chunk(stage=stage)
        cur_g = current_bundle.get("glossary_hash", "")
        cur_r = current_bundle.get("rules_hash", "")
        outdated: list[dict] = []
        for c_idx in sorted(latest.keys()):
            rec = latest[c_idx]
            reasons = []
            if cur_g and rec.get("glossary_hash") != cur_g:
                reasons.append(f"glosariusz ({rec.get('glossary_hash')} → {cur_g})")
            if cur_r and rec.get("rules_hash") != cur_r:
                reasons.append(f"rules.txt ({rec.get('rules_hash')} → {cur_r})")
            if reasons:
                rec_copy = dict(rec)
                rec_copy["reasons"] = reasons
                outdated.append(rec_copy)
        return outdated


def audit_sqlite_versions(book_dir: str, glossary_entries: list[dict]) -> dict:
    """Reads *_terminology_history.sqlite in a book backup directory and reports outdated chunks & models used."""
    out = {
        "has_db": False,
        "db_file": "",
        "tracked_chunks": 0,
        "outdated_chunks": [],
        "models_used": {},
        "versions_seen": [],
        "current_glossary_hash": "",
    }
    if not os.path.isdir(book_dir):
        return out

    db_path = ""
    for fn in os.listdir(book_dir):
        if fn.lower().endswith("_terminology_history.sqlite") and os.path.isfile(os.path.join(book_dir, fn)):
            db_path = os.path.join(book_dir, fn)
            out["db_file"] = fn
            break
    if not db_path:
        return out

    cur_g_hash = compute_glossary_hash(glossary_entries)
    out["current_glossary_hash"] = cur_g_hash

    try:
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT chunk_idx, stage, engine_model, bundle_version, glossary_hash, rules_hash, created_at "
                "FROM chunk_versions ORDER BY id ASC"
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        return out

    out["has_db"] = True
    latest: dict[int, dict] = {}
    models_cnt: Counter = Counter()
    versions_set: set[str] = set()

    for r in rows:
        c_idx = int(r[0])
        latest[c_idx] = {
            "chunk_idx": c_idx,
            "stage": r[1],
            "engine_model": r[2] or "",
            "bundle_version": r[3] or "",
            "glossary_hash": r[4] or "",
            "rules_hash": r[5] or "",
            "created_at": r[6] or "",
        }
        if r[2]:
            models_cnt[f"{r[1]}:{r[2]}"] += 1
        if r[3]:
            versions_set.add(r[3])

    out["tracked_chunks"] = len(latest)
    out["models_used"] = dict(models_cnt.most_common(12))
    out["versions_seen"] = sorted(versions_set)

    db_hashes = {rec.get("glossary_hash") for rec in latest.values() if rec.get("glossary_hash")}
    if cur_g_hash and cur_g_hash not in db_hashes and db_hashes:
        newest = max(latest.values(), key=lambda rc: (rc.get("created_at") or "", rc.get("chunk_idx", 0)))
        cur_g_hash = newest.get("glossary_hash") or cur_g_hash
        out["current_glossary_hash"] = cur_g_hash
    if cur_g_hash:
        out["outdated_chunks"] = [
            c_idx for c_idx, rec in sorted(latest.items())
            if rec.get("glossary_hash") and rec["glossary_hash"] != cur_g_hash
        ]
    else:
        g_hashes = [rec["glossary_hash"] for rec in latest.values() if rec.get("glossary_hash")]
        if len(set(g_hashes)) > 1:
            newest_hash = g_hashes[-1]
            out["outdated_chunks"] = [
                c_idx for c_idx, rec in sorted(latest.items())
                if rec.get("glossary_hash") != newest_hash
            ]

    return out
