"""Centralized path helpers for app directories, state files and per-page SHA-256 caches."""

from __future__ import annotations

import hashlib
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS_DIR = os.path.join(APP_DIR, "logs")
BACKUP_DIR = os.path.join(APP_DIR, "backup")
PDF_OUT_DIR = os.path.join(APP_DIR, "pdf_out")
GLOSSARY_DIR = os.path.join(APP_DIR, "glossary")
CACHE_DIR = os.path.join(APP_DIR, "_cache")


def quota_state_path() -> str:
    return os.path.join(LOGS_DIR, "provider_quota_state.json")


def model_cooldown_state_path() -> str:
    return os.path.join(LOGS_DIR, "model_cooldown_state.json")


def gt_cooldown_state_path() -> str:
    return os.path.join(LOGS_DIR, "gt_cooldown_state.json")


def gct_usage_path() -> str:
    return os.path.join(LOGS_DIR, "gcloud_translate_usage.json")


def compute_page_sha256(page_bytes: bytes) -> str:
    """Returns deterministic 24-char SHA-256 prefix identifying a PDF page payload."""
    return hashlib.sha256(page_bytes).hexdigest()[:24]


def page_cache_dir(base_dir: str | None = None) -> str:
    root = base_dir if base_dir else CACHE_DIR
    return os.path.join(root, "pages")


def page_cache_path(page_hash: str, kind: str = "docling", base_dir: str | None = None) -> str:
    """Path to per-page extraction cache: _cache/pages/<hash>_<kind>.json."""
    safe_hash = "".join(ch for ch in (page_hash or "") if ch.isalnum() or ch in ("-", "_"))[:48]
    safe_kind = "".join(ch for ch in (kind or "docling") if ch.isalnum() or ch in ("-", "_"))[:24]
    return os.path.join(page_cache_dir(base_dir), f"{safe_hash}_{safe_kind}.json")
