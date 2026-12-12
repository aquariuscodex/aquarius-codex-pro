"""Thin GUI entrypoint for Aquarius Codex PRO Backup Analyzer (delegates to acx_gui.analyzer_api)."""

from __future__ import annotations

import os
import sys

_ACX_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ACX_ROOT not in sys.path:
    sys.path.insert(0, _ACX_ROOT)

from acx_gui.analyzer_api import (  # noqa: E402, F401
    APP_NAME,
    APP_VERSION,
    AnalyzerGUIAPI,
    GUI_LANGUAGES,
    HTML_UI,
    I18N_DICT,
    bind_native_dnd,
    get_i18n_bundle,
    get_logo_html,
    launch_analyzer_gui,
    load_saved_gui_lang,
    save_gui_lang,
)


if __name__ == "__main__":
    arg_target = sys.argv[1] if len(sys.argv) >= 2 else ""
    launch_analyzer_gui(initial_target=arg_target)
