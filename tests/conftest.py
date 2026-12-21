"""Shared test fixtures."""

from __future__ import annotations

import os
from pathlib import Path

# Location of the original (read-only) game installation: HD2_GAME_DIR, else the
# git-ignored repo-local ``game/``. Real-file tests are skipped when neither exists (e.g. CI).
_REPO_GAME_DIR = Path(__file__).resolve().parents[1] / "game"
GAME_DIR = Path(os.environ.get("HD2_GAME_DIR") or _REPO_GAME_DIR)
