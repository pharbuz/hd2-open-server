"""Record-0 builder: byte-exact against the capture."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.default_map import AFRICA1
from hd2server.gamefiles.maplist import AllowedItems, Item, Map, parse_map_list
from hd2server.session.datagram import Record, decode, encode_datagram, parse_records
from hd2server.session.messages import AXIS, settings
from hd2server.session.settings import (
    OBJECTIVES_SETTINGS,
    OCCUPATION_SETTINGS,
    MapSettings,
    SessionSettings,
    Style,
    build_settings,
)
from replay_records import RECORD_ZERO

SEED = 0x16522B62  # Of the captured run of the original server.


def _record_zero(map_settings: MapSettings) -> bytes:
    """Complete record 0 for the captured player."""
    return encode_datagram(-1, (Record(2, 8, 0, settings(map_settings, [(b"Test", 2, 0)])),))


def _fields(datagram: bytes) -> bytes:
    (record,) = parse_records(decode(datagram))
    assert (record.tag, record.record_class, record.sequence) == (2, 8, 0)
    return (int.from_bytes(record.body, "little") >> 5).to_bytes(len(record.body), "little")


def test_africa1_matches_capture() -> None:
    assert _record_zero(build_settings(AFRICA1, seed=SEED)) == RECORD_ZERO


def test_other_map_and_settings_change_only_their_fields() -> None:
    game_map = replace(AFRICA1, name="Normandy", directory="Normandy_mp")
    fields = build_settings(game_map, SessionSettings(max_clients=8, coop_lives=-2)).to_bytes()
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
    records = {m.name: _record_zero(build_settings(m, seed=SEED)) for m in styles["deathmatch"]}
    assert records["Africa1"] == RECORD_ZERO
    assert len(records) == 8
    for name, record in records.items():
        assert f"\0{name}\0".encode() in b"\0" + _fields(record)[64:]


@pytest.mark.skipif(not (GAME_DIR / "mpmaplist.txt").exists(), reason="game dir not present")
def test_occupation_maps_match_recordings() -> None:
    """The digests are those of records of the original server without its seed."""
    styles = {style.type: style.maps for style in parse_map_list(GAME_DIR / "mpmaplist.txt").styles}
    maps = {m.name: m for m in styles[Style.OCCUPATION.map_type]}
    assert len(maps) == 12
    assert [maps[name].front_line for name in ("Alps1", "Burma1")] == [True, False]
    for name, digest in (
        ("Alps1", "fa9f16dd488c2a47"),
        ("Burma1", "4b21205333b66f05"),
        ("Normandy2B", "f61e2f3c5152dcd5"),
    ):
        body = build_settings(maps[name], OCCUPATION_SETTINGS, style=Style.OCCUPATION).to_bytes()
        assert body[13] == 1
        assert sha256(body).hexdigest()[:16] == digest


@pytest.mark.skipif(not (GAME_DIR / "mpmaplist.txt").exists(), reason="game dir not present")
def test_maps_with_objectives_match_recordings() -> None:
    """The digests are those of records of the original server without its seed (2026-12-24)."""
    styles = {style.type: style.maps for style in parse_map_list(GAME_DIR / "mpmaplist.txt").styles}
    maps = {m.name: m for m in styles[Style.OBJECTIVES.map_type]}
    assert len(maps) == 10
    assert {o.side for o in maps["Africa4"].objectives} == {AXIS}
    for name, width, digest in (
        ("Czech1", 3996, "cf5d3447c7854b03"),
        ("Arctic1", 3850, "c3373850ecd8d17e"),
        ("Burma2", 3878, "fd64ff3105228b9c"),
        ("Czech2", 3964, "7941dacc7c2d8472"),  # With a VIP.
    ):
        body = build_settings(maps[name], OBJECTIVES_SETTINGS, style=Style.OBJECTIVES)
        assert body.width == width
        assert sha256(body.to_bytes()).hexdigest()[:16] == digest
    strange = replace(maps["Czech2"].objectives[1], type="TANK")
    with pytest.raises(ValueError, match="TANK"):
        build_settings(replace(maps["Czech2"], objectives=(strange,)), style=Style.OBJECTIVES)
