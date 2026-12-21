"""Windows: own taskbar identity and window icon for the pywebview windows (Translator, Backup Analyzer).

Without this the window belongs to pythonw.exe: the taskbar shows the Python icon (and groups both apps
under Python) and the title bar has no Aquarius icon.
"""

from __future__ import annotations

import inspect
import logging
import os
import sys

from acx_core.paths import APP_DIR

logger = logging.getLogger(__name__)

APP_USER_MODEL_IDS = {
    "translator": "AquariusCodex.Pro.Translator",
    "analyzer": "AquariusCodex.Pro.BackupAnalyzer",
}
ICON_FILES = {
    "translator": "aquarius.ico",
    "analyzer": "analyzer.ico",
}

_WM_SETICON = 0x0080
_ICON_SMALL, _ICON_BIG = 0, 1
_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_SM_CXICON, _SM_CXSMICON = 11, 49


def app_icon_path(app: str) -> str:
    """Absolute path of the .ico for 'translator' / 'analyzer' ('' when the file is missing)."""
    name = ICON_FILES.get(app, "aquarius.ico")
    for cand in (os.path.join(APP_DIR, "assets", name), os.path.join(APP_DIR, "assets", "aquarius.ico")):
        if os.path.isfile(cand):
            return cand
    return ""


def set_app_user_model_id(app: str) -> bool:
    """Own taskbar identity (call BEFORE the window is created): the taskbar uses the window icon instead of
    the Python icon, and Translator / Backup Analyzer are not grouped together under Python."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            ctypes.c_wchar_p(APP_USER_MODEL_IDS.get(app, "AquariusCodex.Pro"))
        )
        return True
    except Exception:
        logger.debug("SetCurrentProcessExplicitAppUserModelID failed", exc_info=True)
        return False


def webview_start_kwargs(icon: str) -> dict:
    """{'icon': path} when this pywebview version accepts webview.start(icon=...), otherwise {}."""
    if not icon:
        return {}
    try:
        import webview

        if "icon" in inspect.signature(webview.start).parameters:
            return {"icon": icon}
    except Exception:
        logger.debug("Cannot inspect webview.start signature", exc_info=True)
    return {}


def _window_handle(window, title: str) -> int:
    try:
        native = getattr(window, "native", None)
        if native is not None and hasattr(native, "Handle"):
            return int(native.Handle.ToInt64())
    except Exception:
        logger.debug("No native WinForms handle", exc_info=True)
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = ctypes.c_void_p
        return int(user32.FindWindowW(None, ctypes.c_wchar_p(title)) or 0)
    except Exception:
        logger.debug("FindWindowW failed", exc_info=True)
        return 0


def apply_window_icon(window, icon: str, title: str = "") -> bool:
    """Sets the small (title bar) and big (taskbar, Alt+Tab) icon of an open window via WM_SETICON.
    Works with every pywebview version; call from the window's 'shown' event."""
    if sys.platform != "win32" or not icon or not os.path.isfile(icon):
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        user32.SendMessageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
        hwnd = _window_handle(window, title)
        if not hwnd:
            return False
        ok = False
        for which, metric in ((_ICON_SMALL, _SM_CXSMICON), (_ICON_BIG, _SM_CXICON)):
            size = int(user32.GetSystemMetrics(metric) or (16 if which == _ICON_SMALL else 32))
            h_icon = user32.LoadImageW(None, icon, _IMAGE_ICON, size, size, _LR_LOADFROMFILE)
            if h_icon:
                user32.SendMessageW(hwnd, _WM_SETICON, which, h_icon)
                ok = True
        return ok
    except Exception:
        logger.debug("Setting the window icon failed", exc_info=True)
        return False


def prepare_app_window(app: str, window, title: str) -> dict:
    """One call for a launcher: taskbar identity now, icon after the window is shown.
    Returns kwargs for webview.start() (icon=... when supported)."""
    set_app_user_model_id(app)
    icon = app_icon_path(app)
    if icon:
        try:
            window.events.shown += lambda: apply_window_icon(window, icon, title)
        except Exception:
            logger.debug("Cannot bind 'shown' event for the window icon", exc_info=True)
    return webview_start_kwargs(icon)
