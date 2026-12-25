"""Parser for ``mpmaplist.txt`` — the multiplayer map list (XML).

Schema (confirmed against the shipped ``mpmaplist.txt``)::

    <MAP_LIST>
        <GAMESTYLE type="deathmatch|hd2multiplayer|teamplay">
            <MAP name="..." dir="..." mode="FRONTLINE">
                <ALLOWEDITEMS version="...">
                    <ITEM item_id=".." item_num=".." ammo_num=".."/>
                    ...
                </ALLOWEDITEMS>
                <ALLOWEDPRESETS>"Allied gunner" "Axis gunner" ...</ALLOWEDPRESETS>
                <BALANCED allied=".." axis=".."/>
                <OBJECTIVE type="VIP" side="AXIS" allied_text=".." axis_text=".."
                           value=".." vip_uniform_id=".."/>
                <AIRCRAFTATACK allied=".." axis=".."/>
            </MAP>
        </GAMESTYLE>
    </MAP_LIST>
"""

from __future__ import annotations

import shlex
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

_FRONT_LINE = "FRONTLINE"
AXIS, ALLIES = 0, 1  # The numbers of the sides in the messages.


@dataclass(frozen=True)
class Item:
    item_id: int
    item_num: int
    ammo_num: int | None


@dataclass(frozen=True)
class AllowedItems:
    version: str | None
    items: tuple[Item, ...]


VIP = "VIP"


@dataclass(frozen=True)
class Objective:
    type: str | None  # VIP when somebody has to live or die for it.
    allied_text: int
    axis_text: int
    value: int
    vip_uniform_id: int | None
    side: int = ALLIES  # Who has to reach it.


@dataclass(frozen=True)
class Map:
    name: str
    directory: str
    allowed_items: AllowedItems | None
    allowed_presets: tuple[str, ...]
    balanced: tuple[int, int] | None
    objectives: tuple[Objective, ...]
    aircraft_attack: tuple[int, int] | None
    front_line: bool = False  # The zones can only be taken one after the other.


@dataclass(frozen=True)
class GameStyle:
    type: str
    maps: tuple[Map, ...]


@dataclass(frozen=True)
class MapList:
    styles: tuple[GameStyle, ...]

    def maps(self) -> Iterable[Map]:
        for style in self.styles:
            yield from style.maps


def _int(value: str | None) -> int | None:
    return int(value) if value is not None else None


def _parse_item(elem: ET.Element) -> Item:
    return Item(
        item_id=int(elem.get("item_id", "0")),
        item_num=int(elem.get("item_num", "0")),
        ammo_num=_int(elem.get("ammo_num")),
    )


def _parse_allowed_items(elem: ET.Element | None) -> AllowedItems | None:
    if elem is None:
        return None
    return AllowedItems(
        version=elem.get("version"),
        items=tuple(_parse_item(i) for i in elem.findall("ITEM")),
    )


def _parse_presets(elem: ET.Element | None) -> tuple[str, ...]:
    if elem is None or elem.text is None:
        return ()
    return tuple(shlex.split(elem.text))


def _parse_balanced(elem: ET.Element | None) -> tuple[int, int] | None:
    if elem is None:
        return None
    return int(elem.get("allied", "0")), int(elem.get("axis", "0"))


def _parse_objective(elem: ET.Element) -> Objective:
    return Objective(
        type=elem.get("type"),
        allied_text=int(elem.get("allied_text", "0")),
        axis_text=int(elem.get("axis_text", "0")),
        value=int(elem.get("value", "0")),
        vip_uniform_id=_int(elem.get("vip_uniform_id")),
        side=AXIS if elem.get("side") == "AXIS" else ALLIES,
    )


def _parse_map(elem: ET.Element) -> Map:
    return Map(
        name=elem.get("name", ""),
        directory=elem.get("dir", ""),
        allowed_items=_parse_allowed_items(elem.find("ALLOWEDITEMS")),
        allowed_presets=_parse_presets(elem.find("ALLOWEDPRESETS")),
        balanced=_parse_balanced(elem.find("BALANCED")),
        objectives=tuple(_parse_objective(o) for o in elem.findall("OBJECTIVE")),
        aircraft_attack=_parse_balanced(elem.find("AIRCRAFTATACK")),
        front_line=elem.get("mode") == _FRONT_LINE,
    )


MAP_LIST = "gamedata\\mpmaplist.txt"  # Inside the archives.


def parse_map_list(source: str | Path) -> MapList:
    """Parse ``mpmaplist.txt`` from a ``Path`` or raw XML string."""
    if isinstance(source, Path):
        source = source.read_text(encoding="utf-8")
    root = ET.fromstring(source)
    styles = tuple(
        GameStyle(type=gs.get("type", ""), maps=tuple(_parse_map(m) for m in gs.findall("MAP")))
        for gs in root.findall("GAMESTYLE")
    )
    return MapList(styles=styles)
