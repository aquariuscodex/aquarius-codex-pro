"""Thin CLI entrypoint for Aquarius Codex PRO Backup Analyzer (delegates to acx_analyzer)."""

from __future__ import annotations

import os
import sys

_ACX_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ACX_ROOT not in sys.path:
    sys.path.insert(0, _ACX_ROOT)

# Preserve 100% backward-compatible module-level exports for GUI launchers and tests
from acx_analyzer._compat_exports import *  # noqa: E402, F401, F403
from acx_analyzer.comparator import main  # noqa: E402


if __name__ == "__main__":
    main()
