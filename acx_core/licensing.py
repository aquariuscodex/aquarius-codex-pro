"""Licensing, Non-Commercial activation key verification and LICENSE reader (zero GUI dependency)."""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request

from acx_core.paths import APP_DIR
from acx_core.version import APP_VERSION

logger = logging.getLogger(__name__)

try:
    import acx_online
except Exception:  # pragma: no cover
    acx_online = None

ACTIVATION_API_URL = (acx_online.ACX_API_BASE if acx_online else "https://aquarius-codex-api.aquariuscodex.workers.dev") + "/verify-key"
ACTIVATION_FREE_KEY_URL = "https://www.aquariuscodex.com/#free-key"
ACTIVATION_REQUIRED = True
ACTIVATION_GRACE_DAYS = 14
ACTIVATION_TIMEOUT_S = 10
ACTIVATION_KEY_RE = re.compile(r"^ACP-[A-Z0-9]{2,8}(?:-[A-Z0-9]{4}){2,4}$")

def normalize_activation_key(key: str) -> str:
    return re.sub(r"\s+", "", str(key or "")).upper()


def verify_activation_key_online(key: str) -> dict:
    """Jedno zapytanie POST {"key": "..."} do Workera. Zwraca
    {"ok": bool, "code": "ok|format|invalid|rate|network|server", "info": {...}}."""
    key = normalize_activation_key(key)
    if not ACTIVATION_KEY_RE.match(key):
        return {"ok": False, "code": "format", "info": {}}
    body = json.dumps({"key": key}).encode("utf-8")
    req = urllib.request.Request(
        ACTIVATION_API_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"AquariusCodexPro/{APP_VERSION}",
        },
    )
    raw = b""
    status = 0
    try:
        with urllib.request.urlopen(req, timeout=ACTIVATION_TIMEOUT_S) as resp:
            status = resp.status
            raw = resp.read(65536)
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            raw = e.read(65536)
        except Exception:
            raw = b""
    except Exception:
        return {"ok": False, "code": "network", "info": {}}
    try:
        data = json.loads(raw.decode("utf-8", "replace") or "{}")
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    if data.get("valid") is True:
        return {"ok": True, "code": "ok", "info": data}
    if status == 429:
        return {"ok": False, "code": "rate", "info": data}
    if data.get("valid") is False:
        return {"ok": False, "code": "invalid", "info": data}
    return {"ok": False, "code": "server", "info": {"status": status}}



def load_license_text():
    for fname in ("LICENSE", "LICENSE.txt"):
        fpath = os.path.join(APP_DIR, fname)
        if os.path.exists(fpath):
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    return f.read()
            except Exception:
                logger.debug("Failed to read license file", exc_info=True)
    return (
        "Aquarius Codex Pro — Non-Commercial License\n"
        "Copyright (c) 2026 Michał Chałupczak (@jogin87)."
    )


LICENSE_TIERS = ("free", "non_commercial", "pro")
PRO_KEY_TYPES = ("pro", "commercial")  # pole "type" rekordu klucza w Workerze


def get_license_tier(cfg: dict | None = None) -> str:
    """Determines active license tier ('free', 'non_commercial', or 'pro') from saved config.

    O poziomie decyduje wynik potwierdzony przez serwer (cfg["activation"] z activate_license),
    nigdy sam wygląd klucza. ``license_tier`` może poziom tylko obniżyć.
    """
    c = cfg if isinstance(cfg, dict) else {}
    act = c.get("activation") if isinstance(c.get("activation"), dict) else {}
    tier = "free"
    if act.get("activated") is True and ACTIVATION_KEY_RE.match(normalize_activation_key(act.get("key") or "")):
        kind = str(act.get("type") or "").strip().lower()
        tier = "pro" if kind in PRO_KEY_TYPES else "non_commercial"
    elif c.get("activation_ok") is True:
        tier = "non_commercial"
    explicit = str(c.get("license_tier") or "").strip().lower()
    if explicit in LICENSE_TIERS:
        return min(tier, explicit, key=LICENSE_TIERS.index)
    return tier


def get_feature_flags(cfg: dict | None = None) -> dict:
    """Central Free / Pro feature-flag matrix (keeps all v2.0 Non-Commercial features enabled)."""
    tier = get_license_tier(cfg)
    is_pro = tier == "pro"
    return {
        "tier": tier,
        "is_pro": is_pro,
        "commercial_use": is_pro,
        "remove_watermark": is_pro,
        "batch_queue": True,
        "vision_audit": True,
        "quality_gate": True,
        "image_translate_beta": True,
        "backup_analyzer": True,
    }


