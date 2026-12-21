"""Window / taskbar icons of the GUI apps (acx_gui/win_icon.py)."""

from __future__ import annotations

import os
import sys

from PIL import Image

from acx_gui import win_icon


def test_icons_exist_with_all_sizes_and_analyzer_differs():
    tr, an = win_icon.app_icon_path("translator"), win_icon.app_icon_path("analyzer")
    assert tr.endswith("aquarius.ico") and an.endswith("analyzer.ico")
    for p in (tr, an):
        sizes = Image.open(p).info.get("sizes") or set()
        assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= set(sizes)
    assert open(tr, "rb").read() != open(an, "rb").read()


def test_separate_taskbar_ids_and_safe_off_windows():
    ids = win_icon.APP_USER_MODEL_IDS
    assert ids["translator"] != ids["analyzer"]
    if sys.platform != "win32":
        assert win_icon.set_app_user_model_id("translator") is False
        assert win_icon.apply_window_icon(object(), win_icon.app_icon_path("analyzer")) is False


def test_start_kwargs_and_shown_hook():
    class _Ev:
        def __init__(self):
            self.handlers = []

        def __iadd__(self, fn):
            self.handlers.append(fn)
            return self

    class _Events:
        shown = _Ev()

    class _Win:
        events = _Events()

    kw = win_icon.prepare_app_window("analyzer", _Win(), "Aquarius Codex Pro · Backup Analyzer v2.1.0")
    assert kw in ({}, {"icon": win_icon.app_icon_path("analyzer")})
    assert len(_Win.events.shown.handlers) == 1
    assert win_icon.webview_start_kwargs("") == {}
    assert os.path.isfile(win_icon.app_icon_path("translator"))
