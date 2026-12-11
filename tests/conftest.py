"""Shared test fixtures."""

from __future__ import annotations

import os
from pathlib import Path

# Location of the original (read-only) game directory. Override with the
# HD2_GAME_DIR environment variable when the game is installed elsewhere.
GAME_DIR = Path(
    os.environ.get("HD2_GAME_DIR", r"C:/hd2_multi/Hidden & Dangerous 2/Hidden & Dangerous 2")
)
