"""API keys at rest: Windows DPAPI (current user) through ctypes, no extra libraries.

protect("sk-...")      -> "dpapi:<base64>"   (Windows; other systems: the text unchanged)
unprotect("dpapi:...") -> "sk-..."           (plain text is returned as it is -> old configs keep working)

A blob that cannot be decrypted (other Windows user / other computer / damaged) gives "" and a warning
"klucz do ponownego wpisania" - the program never crashes and the key value never reaches logs or exceptions.
protect_config / unprotect_config apply this to the key fields of gui_config.json (explicit list below).
"""

from __future__ import annotations

import base64
import logging
import sys
from typing import Any

logger = logging.getLogger(__name__)

PREFIX = "dpapi:"
_ENTROPY = b"AquariusCodexPro/api-keys/v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01

# key fields of gui_config.json (explicit list - nothing is guessed from values)
SECRET_FIELDS: tuple[str, ...] = (
    "api_key",
    "expert_api_key",
    "expert2_api_key",
    "cloud_slot1_key",
    "cloud_slot2_key",
    "cloud_slot3_key",
    "gct_api_key",
    "local_pr_key",
    "hybrid_pr_key",
    "cloud_pr_key",
    "pr_only_key",
)
SECRET_DICT_FIELDS: tuple[str, ...] = ("provider_keys",)          # {preset: key}
SECRET_LIST_FIELDS: tuple[tuple[str, str], ...] = (("pr_only_engines", "key"),)  # [{..., "key": key}]
# placeholders that are not secrets and stay readable
PLAIN_VALUES = frozenset({"", "local", "free", "none"})


class SecretStoreError(Exception):
    """Raised by the low-level DPAPI calls; the message never contains the protected data."""


def dpapi_available() -> bool:
    return sys.platform == "win32"


def _crypt(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):  # noqa: N801 - Windows API name
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(DATA_BLOB), (wintypes.LPCWSTR if protect else ctypes.c_void_p),
                   ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                   ctypes.POINTER(DATA_BLOB)]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    in_buf = ctypes.create_string_buffer(data, len(data))
    ent_buf = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    blob_in = DATA_BLOB(len(data), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    blob_ent = DATA_BLOB(len(_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    ok = fn(ctypes.byref(blob_in), ("Aquarius Codex Pro" if protect else None), ctypes.byref(blob_ent), None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise SecretStoreError(f"DPAPI {'protect' if protect else 'unprotect'} failed (winerror {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def is_protected(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def protect(text: str) -> str:
    """'sk-…' -> 'dpapi:<base64>' (Windows). Placeholders ('', 'local', 'free'), already protected values and
    non-strings are returned unchanged; on other systems or when DPAPI fails the text stays as it was."""
    if not isinstance(text, str) or text.strip().lower() in PLAIN_VALUES or is_protected(text):
        return text
    if not dpapi_available():
        return text
    try:
        return PREFIX + base64.b64encode(_crypt(text.encode("utf-8"), True)).decode("ascii")
    except Exception as err:  # never let a key-protection problem stop saving the settings
        logger.warning("Nie udało się zaszyfrować klucza API (zapisany bez szyfrowania): %s", type(err).__name__)
        return text


def unprotect(value: str, field: str = "") -> str:
    """'dpapi:<base64>' -> plain key. Plain text is returned unchanged (old gui_config.json). A blob that cannot be
    decrypted gives '' and a warning (the key has to be entered again)."""
    if not is_protected(value):
        return value
    try:
        if not dpapi_available():
            raise SecretStoreError("DPAPI is only available on Windows")
        return _crypt(base64.b64decode(value[len(PREFIX):], validate=True), False).decode("utf-8")
    except Exception as err:
        logger.warning("Klucz API%s nie daje się odszyfrować (inny użytkownik Windows lub komputer?) — "
                       "klucz do ponownego wpisania. (%s)", f" „{field}”" if field else "", type(err).__name__)
        return ""


def _map_config(cfg: dict, fn) -> dict:
    out = dict(cfg)
    for k in SECRET_FIELDS:
        if isinstance(out.get(k), str):
            out[k] = fn(out[k], k)
    for k in SECRET_DICT_FIELDS:
        d = out.get(k)
        if isinstance(d, dict):
            out[k] = {pk: (fn(pv, f"{k}.{pk}") if isinstance(pv, str) else pv) for pk, pv in d.items()}
    for k, sub in SECRET_LIST_FIELDS:
        lst = out.get(k)
        if isinstance(lst, list):
            out[k] = [({**it, sub: fn(it[sub], f"{k}[{i}].{sub}")} if isinstance(it, dict) and isinstance(it.get(sub), str)
                       else it) for i, it in enumerate(lst)]
    return out


def protect_config(cfg: dict) -> dict:
    """Copy of cfg with the key fields protected (the dict passed in stays plain - it is used in memory)."""
    return _map_config(cfg, lambda v, _f: protect(v))


def unprotect_config(cfg: dict) -> dict:
    """Copy of cfg with the key fields decrypted; plain values pass unchanged, broken blobs become ''."""
    return _map_config(cfg, unprotect)
