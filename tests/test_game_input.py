"""Platform-independent parts of tools/game_input.py; the rest needs a running game."""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import game_input  # noqa: E402


def test_commands_are_parsed() -> None:
    assert game_input.pair("640,-3") == (640, -3)
    assert game_input.key_and("s,board.png") == (0x1F, "board.png")
    assert game_input.key_and("up") == (0x148, "")
    with pytest.raises(ValueError, match="unknown key"):
        game_input.key_and("nosuchkey")


def test_png_has_the_pixels_in_rgb_order() -> None:
    blue, red = bytes((255, 0, 0, 0)), bytes((0, 0, 255, 0))
    image = game_input.png(2, 1, blue + red)
    assert image.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack_from(">II", image, 16) == (2, 1)
    start = image.index(b"IDAT") + 4
    size = struct.unpack_from(">I", image, start - 8)[0]
    assert zlib.decompress(image[start : start + size]) == b"\0" + bytes((0, 0, 255, 255, 0, 0))
