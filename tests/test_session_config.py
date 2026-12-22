"""Record-0 builder: byte-exact against the capture."""

from __future__ import annotations

from dataclasses import replace

import pytest

from conftest import GAME_DIR
from hd2server.config.maplist import AllowedItems, Item, Map, parse_map_list
from hd2server.net.gamesession import Record, decode, encode_datagram, parse_records
from hd2server.net.messages import settings
from hd2server.net.replay_records import RECORD_ZERO
from hd2server.net.session_config import SessionSettings, build_settings, captured_settings

# (item_id, item_num, ammo_num) of the captured Africa1 deathmatch map.
_AMMO_10 = {0, 1, 3, 5, 23}
_GUNS = [*range(27), 28, 29, 31]
_GEAR = {53: 1, 54: 5, 56: 1, 57: 1, 60: 5, 61: 5, 62: 5, 63: 5, 70: 2, 97: 1, 99: 1}
_SINGLE = [114, 119, 124, 139, 140, 141, 143, 157]
AFRICA1 = Map(
    name="Africa1",
    directory="Africa1_mp",
    allowed_items=AllowedItems(
        "0.1",
        (
            *(Item(i, 1, None if i == 9 else 10 if i in _AMMO_10 else 20) for i in _GUNS),
            *(Item(i, count, None) for i, count in _GEAR.items()),
            *(Item(i, 1, 1) for i in _SINGLE),
            Item(228, 1, None),
        ),
    ),
    allowed_presets=tuple(
        f"{side} {role}"
        for role in ("gunner", "sniper", "rifleman", "heavy gunner", "assault gunner")
        for side in ("Allied", "Axis")
    ),
    balanced=None,
    objectives=(),
    aircraft_attack=None,
)


def _record_zero(map_settings: bytes) -> bytes:
    """Complete record 0 for the captured player."""
    return encode_datagram(-1, (Record(2, 8, 0, settings(map_settings, [(b"Test", False)])),))


def _fields(datagram: bytes) -> bytes:
    (record,) = parse_records(decode(datagram))
    assert (record.tag, record.record_class, record.sequence) == (2, 8, 0)
    return (int.from_bytes(record.body, "little") >> 5).to_bytes(len(record.body), "little")


def test_africa1_matches_capture() -> None:
    assert _record_zero(build_settings(AFRICA1)) == RECORD_ZERO
    assert captured_settings() == build_settings(AFRICA1)
    assert captured_settings(SessionSettings(round_limit=20)) == build_settings(
        AFRICA1, SessionSettings(round_limit=20)
    )


def test_other_map_and_settings_change_only_their_fields() -> None:
    game_map = replace(AFRICA1, name="Normandy", directory="Normandy_mp")
    fields = build_settings(game_map, SessionSettings(max_clients=8, coop_lives=-2))
    captured = _fields(RECORD_ZERO)
    assert fields[14:16] == b"\x08\0"
    assert fields[50:52] == b"\xfe\xff"
    assert fields[64:85] == b"Normandy\0Normandy_mp\0"
    assert fields[85:] == captured[83 : len(captured) - 9]


@pytest.mark.parametrize(
    "game_map",
    [
        replace(AFRICA1, name=""),
        replace(AFRICA1, directory="a\0b"),
        replace(AFRICA1, name="Łódź"),
        replace(AFRICA1, allowed_items=AllowedItems(None, (Item(1, 256, 1),))),
        replace(AFRICA1, allowed_items=AllowedItems(None, (Item(1, 1, 1),) * 256)),
    ],
)
def test_unrepresentable_map_is_rejected(game_map: Map) -> None:
    with pytest.raises(ValueError):
        build_settings(game_map)


@pytest.mark.skipif(not (GAME_DIR / "mpmaplist.txt").exists(), reason="game dir not present")
def test_real_deathmatch_maps() -> None:
    styles = {style.type: style.maps for style in parse_map_list(GAME_DIR / "mpmaplist.txt").styles}
    records = {m.name: _record_zero(build_settings(m)) for m in styles["deathmatch"]}
    assert records["Africa1"] == RECORD_ZERO
    assert len(records) == 8
    for name, record in records.items():
        assert f"\0{name}\0".encode() in b"\0" + _fields(record)[64:]
