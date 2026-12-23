"""What explosions find on a map, read from the operator's own copy of the game.

Fuel tanks, barrels and a plane explode when they are destroyed. Doors only count in the reach of an
explosion.

``mpscripts.dta`` names the script of each thing. Such a script has only ``OnDeath`` with one call,
``MakeExplosion(place, power, radius)``, both numbers in thousandths. How the original server
measures the distance to these things was read from the running program; evidence:
docs/reference/session-transport-31568.md, "Things that explode".
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from math import hypot
from struct import unpack
from typing import TYPE_CHECKING

from hd2server.gamefiles.game_map import (
    CHUNK_HEADER,
    MapModels,
    Node,
    Place,
    SceneObject,
    Vector,
    chunks,
    text,
)

if TYPE_CHECKING:
    from hd2server.gamefiles.map_objects import Actor

ANIMATION, BARREL, _DOOR = 25, 5, 6  # Kinds of things; scripts belong to the first two.
_ANIMATION_HEALTH = 1  # The field of an animation that holds it.
_BARREL_FIELDS, _BARREL_HEALTH = 12345, 9000  # A barrel has its fields inside another one.
_BODY = "bodycolb"  # Start of the names of the nodes that an explosion looks for.
_SCRIPT = re.compile(
    r"\bOnDeath\s*\(\s*\)\s*\{[^}]*?\bMakeExplosion\s*\(\s*\w+\s*,\s*(\d+)\s*,\s*(\d+)\s*\)"
)
_COMMENT = re.compile(r"//.*")
_THOUSANDTHS = 1000


@dataclass(frozen=True, slots=True)
class Part:
    """A box in the coordinates of one node of a model."""

    places: tuple[Place, ...]  # The steps from the node to the map.
    low: Vector
    high: Vector
    in_metres: bool  # Otherwise the distance is in the units of the node, as in the program.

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
class MapBomb:
    index: int  # In the list of the map's things.
    kind: int
    position: Vector
    health: float
    power: float  # Of its own explosion.
    radius: float
    parts: tuple[Part, ...]


def read_scripts(data: bytes) -> dict[str, str]:
    """Return the script of each thing in ``mpscripts.dta``, both names in lower case."""
    names = [text(data[a:b]).lower() for _, a, b in chunks(data, CHUNK_HEADER, len(data))]
    return dict(zip(names[::2], names[1::2], strict=True))


def explosion(script: str) -> tuple[float, float] | None:
    """Return the power and the radius with which a thing explodes when it is destroyed."""
    found = _SCRIPT.search(_COMMENT.sub("", script))
    if found is None:
        return None
    return int(found[1]) / _THOUSANDTHS, int(found[2]) / _THOUSANDTHS


def load_bombs(
    models: MapModels, actors: Sequence[Actor], objects: dict[str, SceneObject]
) -> Iterator[MapBomb]:
    """Yield what can explode among the things on the map."""
    try:
        scripts = read_scripts(models.files.read(f"{models.folder}\\mpscripts.dta"))
    except FileNotFoundError:
        return
    folder = models.folder.partition("\\")[2]
    for index, actor in enumerate(actors):
        script, thing = scripts.get(actor.name.lower()), objects.get(actor.name)
        if actor.kind not in (ANIMATION, BARREL) or script is None or thing is None:
            continue
        try:
            source = models.files.read(f"scripts\\{folder}\\{script}").decode("cp1250", "replace")
        except FileNotFoundError:
            continue
        if (blast := explosion(source)) and (parts := tuple(_parts(models, actor.kind, thing))):
            yield MapBomb(index, actor.kind, thing.place.position, _health(actor), *blast, parts)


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
        return float(unpack("<f", fields[_ANIMATION_HEALTH])[0])
    inner = fields[_BARREL_FIELDS]
    values = {number: inner[a:b] for number, a, b in chunks(inner, 0, len(inner))}
    return float(unpack("<I", values[_BARREL_HEALTH])[0])


def _parts(models: MapModels, kind: int, thing: SceneObject) -> Iterator[Part]:
    model = models.model(thing.model.removesuffix(".i3d"))
    for node in model.nodes if model else ():
        places = (*(model.places(node) if model else ()), thing.place)
        if kind == ANIMATION and node.box and node.name.lower().startswith(_BODY):
            yield Part(places, *node.box, in_metres=False)
        elif kind == BARREL and node.vertices:
            yield _around(node, places, in_metres=True)
