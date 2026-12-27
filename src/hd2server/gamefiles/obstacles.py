"""What the things on a map put in the way of shots and grenades, read from their models.

A bullet looks for what can be seen of a thing and pays once for its material, however many parts it
meets. Each kind of thing has its own rule for the material; the rules were read from the original server
and tried on it. Evidence: docs/reference/session-transport-31568.md, "Things in the way".
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from struct import unpack_from
from typing import TYPE_CHECKING

from hd2server.gamefiles.game_map import MATERIAL_SIZE, GameMap, MapModels, read_costs
from hd2server.gamefiles.scene import Model, Node, SceneObject, Vector

if TYPE_CHECKING:
    from hd2server.gamefiles.map_objects import Actor

BARREL, _LADDER, _SUPPLY_BOX, _GUN, _CHARGE = 5, 8, 9, 21, 22  # Kinds of things.
_KINDS = (BARREL, _LADDER, _SUPPLY_BOX, _GUN, _CHARGE)
_MATERIAL = re.compile(r"matid\s*(\d+)", re.IGNORECASE)
_NO_MATERIAL = 11  # What counts for a part that names none [CONFIRMED: static, 0x5C81B0].
# [CONFIRMED: static, 0x5CB860, 0x61D630; experiment] Whatever their parts name.
_MATERIAL_OF_KIND = {_GUN: 11, _SUPPLY_BOX: 25}
_LADDER_WITHOUT_MATERIAL = 25  # [CONFIRMED: static, 0x60AFB4]
_ARMOUR = 0x28  # In a row of ``hdmaterials.def``.
# [CONFIRMED: experiment] What only the gunner sees stops nothing: these nodes and what hangs on them.
_ONLY_FOR_THE_GUNNER = ("fpv", "view")


@dataclass(frozen=True, slots=True)
class Skin:
    """What can be seen of a thing, as far as it is of one material; bullets look for it."""

    shape: GameMap
    armour: float  # What it takes from a bullet that hurts the thing.
    cost: float  # What a bullet loses that flies on; ``inf``: none does.


@dataclass(frozen=True, slots=True)
class Obstacle:
    """A thing that stands in the way and that nothing destroys."""

    index: int  # In the list of the map's things.
    skins: tuple[Skin, ...]
    body: GameMap = field(default_factory=GameMap)  # As grenades meet it; empty: they pass.


class Materials:
    def __init__(self, data: bytes) -> None:
        """Read ``hdmaterials.def``."""
        self._costs = read_costs(data)
        self._armours = [
            unpack_from("<I", data, MATERIAL_SIZE * number + _ARMOUR)[0]
            for number in range(len(self._costs))
        ]

    def of(self, node: Node) -> tuple[float, float]:
        """Return what the material of a node takes from a hit, and what flying on costs."""
        named = _named(node)
        return self.values(_NO_MATERIAL if named is None else named)

    def of_door(self, node: Node) -> float:
        """Return what a bullet loses to a door: nothing if it names no material.

        [CONFIRMED: experiment, three doors of Africa5]
        """
        named = _named(node)
        return 0.0 if named is None else self.values(named)[1]

    def values(self, number: int) -> tuple[float, float]:
        if number >= len(self._costs):
            raise ValueError(f"there is no material {number}")
        return float(self._armours[number]), self._costs[number]


def _named(node: Node) -> int | None:
    found = _MATERIAL.search(node.properties)
    return int(found[1]) if found else None


class Shapes:
    """Makes the shapes of things; many things on a map have the same model."""

    def __init__(self, models: MapModels) -> None:
        self._models = models
        self._read: dict[str, Model | None] = {}

    @cached_property
    def materials(self) -> Materials:
        return Materials(self._models.files.read("tables\\hdmaterials.def"))

    def skins(self, kind: int, thing: SceneObject) -> tuple[Skin, ...]:
        """Return what bullets meet, one entry for each material."""
        model = self._model(thing)
        if model is None:
            return ()
        nodes = [node for node in model.nodes if node.faces]
        if kind == _GUN:
            nodes = [node for node in nodes if not _is_for_the_gunner(model, node)]
        number = _MATERIAL_OF_KIND.get(kind)
        if kind == _LADDER:
            named = (_named(node) for node in model.nodes)
            number = next((it for it in named if it), _LADDER_WITHOUT_MATERIAL)
        shapes: dict[tuple[float, float], GameMap] = {}
        for node in nodes:
            points = [thing.place.apply(point) for point in _points(model, node)]
            of = self.materials.of(node) if number is None else self.materials.values(number)
            shape = shapes.setdefault(of, GameMap())
            for a, b, c in node.faces:
                shape.add_face((points[a], points[b], points[c]))
        return tuple(Skin(shape, armour, cost) for (armour, cost), shape in shapes.items())

    def body(self, kind: int, thing: SceneObject) -> GameMap:
        """Return the box around a whole thing, turned with it, at which grenades go off."""
        body = GameMap()
        model = self._model(thing)
        # [CONFIRMED: experiment] They pass the small parcel of a charge.
        if model is None or kind == _CHARGE:
            return body
        if points := [point for node in model.nodes for point in _points(model, node)]:
            xs, ys, zs = zip(*points, strict=True)
            low, high = (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
            body.add_box((thing.place,), low, high)
        return body

    def _model(self, thing: SceneObject) -> Model | None:
        name = thing.model.removesuffix(".i3d")
        if name not in self._read:
            self._read[name] = self._models.with_faces(name)
        return self._read[name]


def _is_for_the_gunner(model: Model, node: Node) -> bool:
    while not node.name.lower().startswith(_ONLY_FOR_THE_GUNNER):
        if not node.parent:
            return False
        node = model.nodes[node.parent - 1]
    return True


def _points(model: Model, node: Node) -> list[Vector]:
    """Return the corners of a node in the coordinates of its model."""
    points = list(node.vertices)
    for place in model.places(node):
        points = [place.apply(point) for point in points]
    return points


def load_obstacles(
    shapes: Shapes, actors: Sequence[Actor], objects: dict[str, SceneObject], but: frozenset[int]
) -> Iterator[Obstacle]:
    """Yield the things in the way, except those with the given places in the list."""
    for index, actor in enumerate(actors):
        thing = objects.get(actor.name)
        if actor.kind in _KINDS and index not in but and thing is not None:
            skins, body = shapes.skins(actor.kind, thing), shapes.body(actor.kind, thing)
            if skins:
                yield Obstacle(index, skins, body)
