"""Tests for the server command-line parser."""

from __future__ import annotations

import pytest

from hd2server.cli import parse_args


def test_readme_example() -> None:
    cfg = parse_args(
        [
            "-cmd",
            "-sessionname",
            "testgame",
            "-style",
            "deathmatch",
            "-mapname",
            "normandy3",
            "-dedicated",
            "1",
            "-server",
        ]
    )
    assert cfg.console is True
    assert cfg.server_mode is True
    assert cfg.session_name == "testgame"
    assert cfg.style == "deathmatch"
    assert cfg.maps == ["normandy3"]
    assert cfg.dedicated is True


def test_repeated_mapname() -> None:
    cfg = parse_args(["-style", "occupation", "-mapname", "a", "-mapname", "b"])
    assert cfg.maps == ["a", "b"]


def test_boolean_values() -> None:
    assert parse_args(["-voicechat", "0"]).voice_chat is False
    assert parse_args(["-friendlyfire", "1"]).friendly_fire is True


def test_port_and_join() -> None:
    cfg = parse_args(["-port", "11007", "-join", "198.235.12.65"])
    assert cfg.port == 11007
    assert cfg.join_address == "198.235.12.65"


def test_unknown_style_rejected() -> None:
    with pytest.raises(ValueError, match="style"):
        parse_args(["-style", "bogus"])


def test_missing_value_rejected() -> None:
    with pytest.raises(ValueError, match="missing value"):
        parse_args(["-sessionname"])


def test_unknown_flag_rejected() -> None:
    with pytest.raises(ValueError, match="unknown argument"):
        parse_args(["-bogusflag"])


@pytest.mark.parametrize("value", ["0", "65533", "-1", "abc", ""])
def test_invalid_port_rejected(value: str) -> None:
    with pytest.raises(ValueError, match="-port"):
        parse_args(["-port", value])
