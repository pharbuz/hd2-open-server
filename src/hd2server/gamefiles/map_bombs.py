"""What explosions find on a map, read from the operator's own copy of the game.

Fuel tanks, barrels and a plane explode when they are destroyed, others only change something for the
objectives or nothing at all. Doors only count in the reach of an explosion.

The script of a thing tells what follows its end in ``OnDeath``. The explosion there is
``MakeExplosion(place, power, radius)``, both numbers in thousandths. How the original server
measures the distance to these things was read from the running program; evidence:
docs/reference/session-transport-31568.md, "Things that explode".
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from math import hypot, inf
from struct import unpack, unpack_from
from typing import TYPE_CHECKING

from hd2server.gamefiles.game_map import (
    MATERIAL_SIZE,
    GameMap,
    MapModels,
    Node,
    Place,
    SceneObject,
    Vector,
    chunks,
    read_costs,
)
from hd2server.gamefiles.scripts import Script, without_comments

if TYPE_CHECKING:
    from hd2server.gamefiles.map_objects import Actor

ANIMATION, BARREL, _DOOR = 25, 5, 6  # Kinds of things; scripts belong to the first two.
_ANIMATION_HEALTH = 1  # The field of an animation that holds it.
_BARREL_FIELDS, _BARREL_HEALTH = 12345, 9000  # A barrel has its fields inside another one.
_BODY = "bodycolb"  # Start of the names of the nodes that an explosion looks for.
_SCRIPT = re.compile(
    r"\bOnDeath\s*\(\s*\)\s*\{[^}]*?\bMakeExplosion\s*\(\s*\w+\s*,\s*(\d+)\s*,\s*(\d+)\s*\)"
)
_THOUSANDTHS = 1000
_MATERIAL = re.compile(r"matid\s*(\d+)", re.IGNORECASE)
_NO_MATERIAL = 11  # What counts for a part that names none [CONFIRMED: static, 0x5C81B0].
_ARMOUR = 0x28  # In a row of ``hdmaterials.def``.


@dataclass(frozen=True, slots=True)
class Part:
    """A box in the coordinates of one node of a model."""

    places: tuple[Place, ...]  # The steps from the node to the map.
    low: Vector
    high: Vector
    in_metres: bool  # Otherwise the distance is in the units of the node, as in the program.
    armour: float = 0.0  # What its material takes from every explosion.

    @property
    def middle(self) -> Vector:
        point = (
            (self.low[0] + self.high[0]) / 2,
            (self.low[1] + self.high[1]) / 2,
            (self.low[2] + self.high[2]) / 2,
        )
        for place in self.places:
            point = place.apply(point)
        return point

    def is_near(self, point: Vector, radius: float) -> bool:
        """Tell whether an explosion finds it: the program ignores the height here."""
        x, _, z = self.middle
        return hypot(point[0] - x, point[2] - z) <= radius

    def distance_squared(self, point: Vector) -> float:
        """Return the square of the distance from a point on the map to the box."""
        scale = [1.0, 1.0, 1.0]
        for place in reversed(self.places):
            point = place.undo(point)
            if self.in_metres:
                scale = [a * b for a, b in zip(scale, place.scale, strict=True)]
        return sum(
            (max(0.0, least - value, value - most) * size) ** 2
            for least, value, most, size in zip(self.low, point, self.high, scale, strict=True)
        )


@dataclass(frozen=True, slots=True)
class Skin:
    """What can be seen of a thing, as far as it is of one material; bullets look for it."""

    shape: GameMap
    armour: float  # What it takes from a bullet that hurts the thing.
    cost: float  # What a bullet loses that flies on; ``inf``: none does.


@dataclass(frozen=True, slots=True)
class MapBomb:
    index: int  # In the list of the map's things.
    kind: int
    position: Vector
    health: float
    power: float  # Of its own explosion; 0: none.
    radius: float
    parts: tuple[Part, ...]
    skins: tuple[Skin, ...] = ()
    body: GameMap = field(default_factory=GameMap)  # The parts, as grenades meet them.


def explosion(script: str) -> tuple[float, float] | None:
    """Return the power and the radius with which a thing explodes when it is destroyed."""
    found = _SCRIPT.search(without_comments(script))
    if found is None:
        return None
    return int(found[1]) / _THOUSANDTHS, int(found[2]) / _THOUSANDTHS


def load_bombs(
    models: MapModels,
    actors: Sequence[Actor],
    objects: dict[str, SceneObject],
    sources: Mapping[str, str],
    scripts: Mapping[str, Script],
) -> Iterator[MapBomb]:
    """Yield the things that explosions destroy.

    A barrel is only one of them when a script says what follows or asks for it.
    """
    materials: _Materials | None = None
    in_scripts = {name for script in scripts.values() for name in script.uses}
    for index, actor in enumerate(actors):
        name, thing = actor.name.lower(), objects.get(actor.name)
        if actor.kind not in (ANIMATION, BARREL) or thing is None:
            continue
        blast = explosion(sources[name]) if name in sources else None
        matters = name in scripts and scripts[name].changes_something
        is_needed = actor.kind == ANIMATION or blast is not None or matters
        if not is_needed and name not in in_scripts:
            continue
        if materials is None:
            materials = _Materials(models.files.read("tables\\hdmaterials.def"))
        if parts := tuple(_parts(models, actor.kind, thing, materials)):
            body, skins = GameMap(), list[Skin]()
            if actor.kind == ANIMATION:
                skins += _skins(models, thing, materials)
                for part in parts:
                    body.add_box(part.places, part.low, part.high)
            place, blast = thing.place.position, blast or (0.0, 0.0)
            yield MapBomb(
                index, actor.kind, place, _health(actor), *blast, parts, tuple(skins), body
            )


class _Materials:
    def __init__(self, data: bytes) -> None:
        self._costs = read_costs(data)
        self._armours = [
            unpack_from("<I", data, MATERIAL_SIZE * number + _ARMOUR)[0]
            for number in range(len(self._costs))
        ]

    def of(self, node: Node) -> tuple[float, float]:
        """Return what the material of a node takes from a hit, and what flying on costs."""
        found = _MATERIAL.search(node.properties)
        number = int(found[1]) if found else _NO_MATERIAL
        if number >= len(self._costs):
            raise ValueError(f"there is no material {number}")
        return float(self._armours[number]), self._costs[number]


def _skins(models: MapModels, thing: SceneObject, materials: _Materials) -> Iterator[Skin]:
    model = models.with_faces(thing.model.removesuffix(".i3d"))
    shapes: dict[tuple[float, float], GameMap] = {}
    for node in model.nodes if model else ():
        if not node.faces:
            continue
        points = list(node.vertices)
        for place in (*(model.places(node) if model else ()), thing.place):
            points = [place.apply(point) for point in points]
        shape = shapes.setdefault(materials.of(node), GameMap())
        for a, b, c in node.faces:
            shape.add_face((points[a], points[b], points[c]))
    for (armour, cost), shape in shapes.items():
        yield Skin(shape, armour, cost)


def load_doors(
    models: MapModels, actors: Sequence[Actor], objects: dict[str, SceneObject]
) -> Iterator[Part]:
    """Yield the boxes around the doors; most are nodes of the scene, some have a model."""
    names = {actor.name.lower() for actor in actors if actor.kind == _DOOR}
    for node in models.scene.nodes:
        if node.vertices and node.name.lower() in names:
            yield _around(node, tuple(models.scene.places(node)), in_metres=False)
    for name, thing in objects.items():
        if name.lower() in names and (model := models.model(thing.model.removesuffix(".i3d"))):
            for node in model.nodes:
                if node.vertices:
                    yield _around(node, (*model.places(node), thing.place), in_metres=False)


def _around(node: Node, places: tuple[Place, ...], *, in_metres: bool) -> Part:
    xs, ys, zs = zip(*node.vertices, strict=True)
    return Part(places, (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)), in_metres)


def _health(actor: Actor) -> float:
    fields = actor.fields()
    if actor.kind == ANIMATION:
        health = float(unpack("<f", fields[_ANIMATION_HEALTH])[0])
        return health if health > 0 else inf  # [CONFIRMED: static, 0x5C8120]
    inner = fields[_BARREL_FIELDS]
    values = {number: inner[a:b] for number, a, b in chunks(inner, 0, len(inner))}
    return float(unpack("<I", values[_BARREL_HEALTH])[0])


def _parts(
    models: MapModels, kind: int, thing: SceneObject, materials: _Materials
) -> Iterator[Part]:
    model = models.model(thing.model.removesuffix(".i3d"))
    for node in model.nodes if model else ():
        places = (*(model.places(node) if model else ()), thing.place)
        if kind == ANIMATION and node.box and node.name.lower().startswith(_BODY):
            yield Part(places, *node.box, in_metres=False, armour=materials.of(node)[0])
        elif kind == BARREL and node.vertices:
            yield _around(node, places, in_metres=True)
