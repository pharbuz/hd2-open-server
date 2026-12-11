"""Tests for the ``ServerLauncher.dat`` parser."""

from __future__ import annotations

import pytest

from conftest import GAME_DIR
from hd2server.config.launcher import parse_launcher_dat


def test_parse_synthetic() -> None:
    text = '; a comment line\r\n1001 "Error"\r\n1002 "About"\r\n'
    strings = parse_launcher_dat(text)
    assert len(strings.messages) == 2
    assert strings.by_id(1001) == "Error"
    assert strings.by_id(1002) == "About"
    assert strings.by_id(9999) is None


def test_parse_ignores_blank_and_comments() -> None:
    strings = parse_launcher_dat('; c\r\n\r\n   \r\n2000 "only"\r\n')
    assert [m.id for m in strings.messages] == [2000]


def test_parse_bad_id() -> None:
    with pytest.raises(ValueError):
        parse_launcher_dat('notanid "x"\r\n')


@pytest.mark.skipif(not (GAME_DIR / "ServerLauncher.dat").exists(), reason="game dir not present")
def test_real_launcher_dat() -> None:
    strings = parse_launcher_dat(GAME_DIR / "ServerLauncher.dat")
    assert len(strings.messages) > 50
    assert strings.by_id(1001) == "Error"
    assert strings.by_id(1002) == "About"
    # Message 1064 (port-not-free) must exist, confirming the id layout.
    assert strings.by_id(1064) is not None
