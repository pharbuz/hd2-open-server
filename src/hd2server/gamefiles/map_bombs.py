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
from dataclasses import dataclass, field, replace
from itertools import count
from math import hypot, inf
from struct import unpack, unpack_from
from typing import TYPE_CHECKING

from hd2server.gamefiles.game_map import GameMap, MapModels
from hd2server.gamefiles.obstacles import BARREL, Materials, Shapes, Skin
from hd2server.gamefiles.scene import Node, Place, SceneObject, Vector, chunks, text
from hd2server.gamefiles.script_language import Call, Code, Name
from hd2server.gamefiles.scripts import without_comments

if TYPE_CHECKING:
    from hd2server.gamefiles.map_objects import Actor

ANIMATION, _DOOR, _BARRIER = 25, 6, 28  # Kinds of things.
_WRECK_MODEL, _ANIMATION_HEALTH = 0, 1  # The fields of an animation that hold them.
_BARREL_FIELDS, _BARREL_HEALTH = 12345, 9000  # A barrel has its fields inside another one.
# The nodes that an explosion looks for are numbered from 0; what follows a gap is not found
# [CONFIRMED: static, 0x5C5500; experiment].
_BODY = "bodycolb{:02}"
_ANIMATION_MARK, _FRAMES = b"5DS\0", 20  # Of a ``.5ds`` file, and the place of its length.
_FRAMES_PER_SECOND = 25  # [CONFIRMED: experiment]
_SCRIPT = re.compile(
    r"\bOnDeath\s*\(\s*\)\s*\{[^}]*?\bMakeExplosion\s*\(\s*\w+\s*,\s*(\d+)\s*,\s*(\d+)\s*\)"
)
_CHANGES = ("setactorstate", "setobjectivestatus", "sendsignal")
_THOUSANDTHS = 1000


@dataclass(frozen=True, slots=True)
class Part:
    """A box in the coordinates of one node of a model."""

    places: tuple[Place, ...]  # The steps from the node to the map.
    low: Vector
    high: Vector
    in_metres: bool  # Otherwise the distance is in the units of the node, as in the program.
    armour: float = 0.0  # What its material takes from every explosion.
    owner: str = ""  # The door that it is around, in lower case.
    cost: float = 0.0  # What a bullet loses to that door.
    hinge: Vector = (0.0, 0.0, 0.0)  # Where on the map that door turns,
    is_upside_down: bool = False  # and whether its node stands on its head there.

    def opens_to(self, place: Vector, axis: float) -> bool:
        """Tell whether the closed door opens to the side of a place.

        [CONFIRMED: experiment, four doors of Burgundy3] Which way each axis turns. The axis is of
        the node: turned the other way, half the doors of Sicily1 would run into walls.
        """
        x, z = self.middle[0] - self.hinge[0], self.middle[2] - self.hinge[2]
        side = (place[2] - self.hinge[2]) * x - (place[0] - self.hinge[0]) * z
        return side * (-axis if self.is_upside_down else axis) > 0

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

    @property
    def origin(self) -> Vector:
        """Where the node itself is: the line to an explosion begins there [CONFIRMED: static, 0x727640]."""
        point = (0.0, 0.0, 0.0)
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
class Wreck:
    """What lies there once a thing has fallen apart: boxes that stop grenades, but no bullets."""

    parts: tuple[Part, ...] = ()
    after: float = 0.0  # Seconds from the end of the thing until its pieces lie still.
    body: GameMap = field(default_factory=GameMap)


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
    body: GameMap = field(default_factory=GameMap)  # What grenades meet.
    wreck: Wreck = field(default_factory=Wreck)


def explosion(script: str) -> tuple[float, float] | None:
    """Return the power and the radius with which a thing explodes when it is destroyed."""
    found = _SCRIPT.search(without_comments(script))
    if found is None:
        return None
    return int(found[1]) / _THOUSANDTHS, int(found[2]) / _THOUSANDTHS


def load_bombs(
    models: MapModels,
    shapes: Shapes,
    actors: Sequence[Actor],
    objects: dict[str, SceneObject],
    sources: Mapping[str, str],
    programs: Mapping[str, Code],
) -> Iterator[MapBomb]:
    """Yield the things that explosions destroy.

    A barrel is only one of them when a script says what follows or asks for it.
    """
    in_scripts = _with_states(programs)
    for index, actor in enumerate(actors):
        name, thing = actor.name.lower(), objects.get(actor.name)
        if actor.kind not in (ANIMATION, BARREL) or thing is None:
            continue
        blast = explosion(sources[name]) if name in sources else None
        code = programs.get(name)
        matters = code is not None and _tells_its_end(code)
        is_needed = actor.kind == ANIMATION or blast is not None or matters
        if not is_needed and name not in in_scripts:
            continue
        if parts := tuple(_parts(models, actor.kind, thing, shapes.materials)):
            if actor.kind == ANIMATION:
                body, wreck = _body(parts), _wreck(models, actor, thing, shapes.materials)
            else:
                body, wreck = shapes.body(actor.kind, thing), Wreck()
            place, blast = thing.place.position, blast or (0.0, 0.0)
            skins = shapes.skins(actor.kind, thing)
            health = _health(actor)
            yield MapBomb(index, actor.kind, place, health, *blast, parts, skins, body, wreck)


def _tells_its_end(code: Code) -> bool:
    """Tell whether the end of a thing matters for the charges or the objectives."""
    has_end = any(handler.name == "ondeath" for handler in code.handlers)
    return has_end and any(call.name in _CHANGES for call in code.calls())


def _with_states(programs: Mapping[str, Code]) -> frozenset[str]:
    """Return the things whose state a script asks for or sets."""
    found = set()
    for thing, code in programs.items():
        frames: dict[str, str] = {}
        for call in code.calls():
            match call:
                case Call("frm_findframe", (Name(name), str() as place)):
                    frames[name] = place.lower()
                case Call("frm_getmyframe", (Name(name),)):
                    frames[name] = thing
                case Call("setactorstate" | "_actor_getstate", (Name(name), *_)):
                    found.add(frames.get(name, name))
    return frozenset(found)


def _body(parts: Sequence[Part]) -> GameMap:
    body = GameMap()
    for part in parts:
        body.add_box(part.places, part.low, part.high)
    return body


def _wreck(models: MapModels, actor: Actor, thing: SceneObject, materials: Materials) -> Wreck:
    """Read the model that takes the place of a destroyed thing when its animation is over."""
    name = text(actor.fields().get(_WRECK_MODEL, b"")).lower().removesuffix(".i3d")
    parts = tuple(_parts(models, ANIMATION, replace(thing, model=name), materials)) if name else ()
    if not parts:
        return Wreck()
    try:
        animation = models.files.read(f"models\\{name}.5ds")
    except FileNotFoundError:  # [UNKNOWN] What the original does then.
        return Wreck()
    if not animation.startswith(_ANIMATION_MARK):
        raise ValueError(f"{name}.5ds is not an animation of this game")
    (frames,) = unpack_from("<H", animation, _FRAMES)
    return Wreck(parts, frames / _FRAMES_PER_SECOND, _body(parts))


def load_doors(
    models: MapModels,
    materials: Materials,
    actors: Sequence[Actor],
    objects: dict[str, SceneObject],
) -> Iterator[Part]:
    """Yield the boxes around the doors; most are nodes of the scene, some have a model."""
    names = {actor.name.lower() for actor in actors if actor.kind == _DOOR}
    for node in models.scene.nodes:
        if node.vertices and node.name.lower() in names:
            part = around(node, tuple(models.scene.places(node)), in_metres=False)
            part = replace(part, owner=node.name.lower(), cost=materials.of_door(node))
            yield _hang(part, part.places)
    for name, thing in objects.items():
        if name.lower() in names and (model := models.model(thing.model.removesuffix(".i3d"))):
            for node in model.nodes:
                if node.vertices:
                    part = around(node, (*model.places(node), thing.place), in_metres=False)
                    cost = materials.of_door(node)
                    part = replace(part, owner=name.lower(), cost=cost)
                    yield _hang(part, (thing.place,))


def _hang(door: Part, places: tuple[Place, ...]) -> Part:
    """Say where on the map the frame is that a door turns with."""
    hinge, above = (0.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    for place in places:
        hinge, above = place.apply(hinge), place.apply(above)
    return replace(door, hinge=hinge, is_upside_down=above[1] < hinge[1])


def load_barriers(
    models: MapModels, actors: Sequence[Actor], objects: dict[str, SceneObject]
) -> Iterator[Part]:
    """Yield the boxes around the arms of the barriers as the map has them, which is down.

    An arm is a node of a model and is called by both names, as in ``la_zavora_.zavora``.
    """
    for actor in actors:
        name, _, arm = actor.name.partition(".")
        if actor.kind != _BARRIER or (thing := objects.get(name)) is None:
            continue
        if (model := models.model(thing.model.removesuffix(".i3d"))) is None:
            continue
        for node in model.nodes:
            if node.vertices and node.name.lower() == arm.lower():
                part = around(node, (*model.places(node), thing.place), in_metres=False)
                yield replace(part, owner=actor.name.lower())


def around(node: Node, places: tuple[Place, ...], *, in_metres: bool) -> Part:
    xs, ys, zs = zip(*node.vertices, strict=True)
    return Part(places, (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)), in_metres)


def _health(actor: Actor) -> float:
    fields = actor.fields()
    if actor.kind == ANIMATION:
        health = float(unpack("<f", fields[_ANIMATION_HEALTH])[0])
        return health if health > 0 else inf  # [CONFIRMED: static, 0x5C8120]
    inner = fields[_BARREL_FIELDS]
    values = {number: inner[a:b] for number, a, b in chunks(inner, 0, len(inner))}
    # [CONFIRMED: static, 0x630D50] Nothing destroys one without health.
    return float(unpack("<I", values[_BARREL_HEALTH])[0]) or inf


def _parts(
    models: MapModels, kind: int, thing: SceneObject, materials: Materials
) -> Iterator[Part]:
    model = models.model(thing.model.removesuffix(".i3d"))
    if model is None:
        return
    if kind == ANIMATION:
        named = {node.name.lower(): node for node in reversed(model.nodes)}
        for number in count():
            node = named.get(_BODY.format(number))
            if node is None:
                return
            if node.box:
                places = (*model.places(node), thing.place)
                yield Part(places, *node.box, in_metres=False, armour=materials.of(node)[0])
    for node in model.nodes:
        if node.vertices:
            places = (*model.places(node), thing.place)
            armour = materials.of(node)[0]
            yield replace(around(node, places, in_metres=True), armour=armour)
