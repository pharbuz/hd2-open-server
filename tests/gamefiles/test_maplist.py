"""Tests for the ``mpmaplist.txt`` parser."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.maplist import parse_map_list

SAMPLE_XML = """\
<MAP_LIST>
    <GAMESTYLE type="deathmatch">
        <MAP name="Africa1" dir="Africa1_mp">
            <ALLOWEDITEMS version="0.1">
                <ITEM item_id="0" item_num="1" ammo_num="10"/>
                <ITEM item_id="9" item_num="1"/>
            </ALLOWEDITEMS>
            <ALLOWEDPRESETS>"Allied gunner" "Axis gunner"</ALLOWEDPRESETS>
            <BALANCED allied="50" axis="50"/>
            <OBJECTIVE type="VIP" allied_text="8001" axis_text="8011" value="03" vip_uniform_id="146"/>
            <AIRCRAFTATACK allied="0" axis="1"/>
        </MAP>
    </GAMESTYLE>
</MAP_LIST>
"""


def test_parse_sample() -> None:
    maplist = parse_map_list(SAMPLE_XML)
    assert len(maplist.styles) == 1
    style = maplist.styles[0]
    assert style.type == "deathmatch"
    assert len(style.maps) == 1
    m = style.maps[0]
    assert m.name == "Africa1"
    assert m.directory == "Africa1_mp"
    assert m.allowed_items is not None
    assert m.allowed_items.version == "0.1"
    assert len(m.allowed_items.items) == 2
    assert m.allowed_items.items[0].ammo_num == 10
    assert m.allowed_items.items[1].ammo_num is None
    assert m.allowed_presets == ("Allied gunner", "Axis gunner")
    assert m.balanced == (50, 50)
    assert m.objectives[0].type == "VIP"
    assert m.objectives[0].vip_uniform_id == 146
    assert m.aircraft_attack == (0, 1)


def test_parse_rejects_malformed() -> None:
    with pytest.raises(ET.ParseError):
        parse_map_list("<MAP_LIST><GAMESTYLE>")


@pytest.mark.skipif(not (GAME_DIR / "mpmaplist.txt").exists(), reason="game dir not present")
def test_real_maplist() -> None:
    maplist = parse_map_list(GAME_DIR / "mpmaplist.txt")
    style_types = {s.type for s in maplist.styles}
    assert style_types == {"deathmatch", "hd2multiplayer", "teamplay"}
    total = sum(len(s.maps) for s in maplist.styles)
    assert total == 30
    assert all(m.name and m.directory for m in maplist.maps())
