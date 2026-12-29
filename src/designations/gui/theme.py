"""Application constants and fonts."""
from __future__ import annotations

import sys


APP_VERSION = "6.0"
APP_TITLE = f"Regional Basketball Designations Finder v{APP_VERSION}"
AUTHOR_NAME = "Giulio Di Donato"
AUTHOR_CREDIT = f"Sviluppato da {AUTHOR_NAME}"


IS_MACOS = sys.platform == "darwin"
UI_FONT = "Helvetica Neue" if IS_MACOS else "Segoe UI"
UI_FONT_SEMIBOLD = "Helvetica Neue" if IS_MACOS else "Segoe UI Semibold"
UI_BASE_SIZE = 11 if IS_MACOS else 10
