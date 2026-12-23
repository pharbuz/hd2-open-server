"""What a map holds besides its walls, read from the operator's own copy of the game.

* The size of the map gives the scale of the positions in all messages. It is the box around the
  boxes of all models, the sky excepted (docs/reference/map-objects.md).
* ``scene2.bin`` and then ``actors.bin`` list the things that take part in the game: doors, guns,
  start positions. Their place in the list is their number in the messages.
* ``items.dat`` holds the items that lie on the map or in its guns.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import IntEnum
from itertools import product
from math import atan2
from struct import Struct, unpack, unpack_from

from hd2server.gamefiles.armour import read_armour
from hd2server.gamefiles.cars import CarModel, read_car, read_seats
from hd2server.gamefiles.game_map import (
    CHUNK_HEADER,
    NAME,
    POSITION,
    MapModels,
    Model,
    Node,
    Place,
    SceneObject,
    Vector,
    chunks,
    damage_reported,
    floats,
    read_scene,
    rotate,
    scene_records,
    text,
)
from hd2server.gamefiles.map_bombs import MapBomb, Part, load_bombs, load_doors

_ACTORS, _ACTOR, _ACTOR_TYPE, _ACTOR_NAME, _ACTOR_DATA = 0xAE20, 0xAE21, 0xAE22, 0xAE23, 0xAE24
_SKY = "backdrop"  # Start of the name of the sector that holds the sky.
_START_KIND, _START_TEAM = 1, 2  # Fields of a start position.
_MULTIPLAYER = 1
_ANY_TEAM = (0, 2)
_GLOW_SIZE = 0.05  # Metres; half the side of the box around any lamp's glow. [CONFIRMED: static]
# [CONFIRMED: experiment] What reaches so far on this map is [UNKNOWN]; the positions in the
# messages of the original server fit only a border between 14.9776 and 14.9786.
_MEASURED_LOW_Z = {"missions\\arctic2_mp": 14.978}
_AHEAD: Vector = (0.0, 0.0, 1.0)  # Where a thing that is not turned looks.
_ITEM = Struct("<IBII12x")  # [UNKNOWN], [UNKNOWN], item number, object number.


class ActorType(IntEnum):
    """The kinds of things on the maps, by the game's own numbers."""

    CAR = 4
    BARREL = 5
    DOOR = 6
    LADDER = 8
    SUPPLY_BOX = 9
    START = 10
    SWITCH = 13
    GUN = 21
    ANIMATION = 25
    BIRDS = 29
    FISH = 32
    SPECTATOR = 33


@dataclass(frozen=True, slots=True)
class Actor:
    kind: int
    name: str
    data: bytes

    def fields(self) -> dict[int, bytes]:
        """Return the numbered fields, for the kinds of things that have them."""
        return {n: self.data[a:b] for n, a, b in chunks(self.data, 0, len(self.data))}


@dataclass(frozen=True, slots=True)
class MapItem:
    owner: str  # The actor that holds it.
    item: int
    number: int  # Its object number in the messages.


@dataclass(frozen=True, slots=True)
class Start:
    """Where players appear in a deathmatch."""

    position: Vector
    heading: float  # Radians, -pi to pi, like atan2(z, x) of the direction.


@dataclass(frozen=True, slots=True)
class MapObjects:
    low: Vector
    high: Vector
    actors: tuple[Actor, ...]
    items: tuple[MapItem, ...]
    starts: tuple[Start, ...]
    places: dict[str, SceneObject]  # Of the things that have a model, by name.
    groups: int  # Objects with parts that can be exchanged.
    can_fall: bool  # Whether there are objects that fall over.
    wires: int  # Wires that can be cut.
    bombs: tuple[MapBomb, ...] = ()  # What explodes when it is destroyed.
    doors: tuple[Part, ...] = ()
    cars: dict[str, CarModel] = field(default_factory=dict)  # By the name of the thing.
    # The seats behind the mounted guns, by the name of the gun, in map coordinates.
    gunners: dict[str, tuple[tuple[int, Vector], ...]] = field(default_factory=dict)


def load_objects(models: MapModels) -> MapObjects:
    """Read the size, the things and the start positions of a map."""
    with damage_reported(models.folder):
        placed = models.files.read(f"{models.folder}\\actors.bin")
        actors = (*read_actors(models.scenery), *read_actors(placed))
        low, high = _bounds(models, placed)
        starts = tuple(_starts(models, placed, actors))
        places = models.objects | read_scene(placed, models.turned)
        return MapObjects(
            low,
            high,
            actors,
            _items(models),
            starts,
            places,
            *_physics(models, places),
            tuple(load_bombs(models, actors, places)),
            tuple(load_doors(models, actors, places)),
            dict(_cars(models, actors, places)),
            dict(_gunners(models, actors, places)),
        )


def read_actors(data: bytes) -> tuple[Actor, ...]:
    """Return the things listed in ``scene2.bin`` or ``actors.bin`` in the order of the numbers."""
    return tuple(
        actor
        for number, start, end in chunks(data, CHUNK_HEADER, len(data))
        if number == _ACTORS
        for kind, first, last in chunks(data, start, end)
        if kind == _ACTOR
        for actor in _actor(data, first, last)
    )


def _actor(data: bytes, start: int, end: int) -> Iterator[Actor]:
    """Yield a thing, then those that belong to it."""
    parts = list(chunks(data, start, end))
    fields = {number: data[a:b] for number, a, b in parts if number != _ACTOR}
    kind = _number(fields[_ACTOR_TYPE])
    yield Actor(kind, text(fields[_ACTOR_NAME]), fields.get(_ACTOR_DATA, b""))
    for number, a, b in parts:
        if number == _ACTOR:
            yield from _actor(data, a, b)


def _physics(models: MapModels, places: dict[str, SceneObject]) -> tuple[int, bool, int]:
    """Count what the properties of the nodes tell: groups, whether objects can fall, wires."""
    groups = 0
    texts = [node.properties.lower() for node in models.scene.nodes]
    for thing in places.values():
        if model := models.model(thing.model.removesuffix(".i3d")):
            own = [node.properties.lower() for node in model.nodes]
            groups += any("version" in properties for properties in own)
            texts += own
    falling = [properties for properties in texts if "phobj" in properties]
    wires = sum("break" in properties and "plotdir" in properties for properties in falling)
    return groups, bool(falling), wires


def _cars(
    models: MapModels, actors: tuple[Actor, ...], places: dict[str, SceneObject]
) -> Iterator[tuple[str, CarModel]]:
    for actor in actors:
        if actor.kind == ActorType.CAR and actor.name in places:
            name = places[actor.name].model.removesuffix(".i3d")
            model = models.model(name)
            if model is not None:
                yield actor.name, read_car(actor.data, model.nodes, read_armour(models, name))


def _gunners(
    models: MapModels, actors: tuple[Actor, ...], places: dict[str, SceneObject]
) -> Iterator[tuple[str, tuple[tuple[int, Vector], ...]]]:
    for actor in actors:
        if actor.kind == ActorType.GUN and actor.name in places:
            gun = places[actor.name]
            model = models.model(gun.model.removesuffix(".i3d"))
            if model is not None:
                seats = read_seats(model.nodes)
                yield actor.name, tuple((n, gun.place.apply(place)) for n, place in seats)


def _number(raw: bytes) -> int:
    return int(unpack("<I", raw)[0])


def _starts(models: MapModels, placed: bytes, actors: tuple[Actor, ...]) -> Iterator[Start]:
    frames = {text(fields.get(NAME, b"")): fields for fields in scene_records(placed)}
    for actor in actors:
        if actor.kind != ActorType.START:
            continue
        data = actor.fields()
        if (
            _number(data[_START_KIND]) != _MULTIPLAYER
            or _number(data[_START_TEAM]) not in _ANY_TEAM
        ):
            continue
        frame = frames[actor.name]
        x, y, z = floats(frame, POSITION, (0.0, 0.0, 0.0))
        ahead = rotate(models.turned[actor.name], _AHEAD)
        yield Start((x, y, z), atan2(ahead[2], ahead[0]))


def _items(models: MapModels) -> tuple[MapItem, ...]:
    try:
        data = models.files.read(f"{models.folder}\\items.dat")
    except FileNotFoundError:  # A map without items.
        return ()
    return read_items(data)


def read_items(data: bytes) -> tuple[MapItem, ...]:
    """Read ``items.dat``: a number [UNKNOWN], then the items with the names of their owners."""
    found = []
    at = 4
    while at < len(data):
        (size,) = unpack_from("<I", data, at)
        owner = data[at + 4 : at + 4 + size]
        at += 4 + size
        _, _, item, number = _ITEM.unpack_from(data, at)
        at += _ITEM.size
        found.append(MapItem(text(owner), item, number))
    return tuple(found)


def _corners(low: Vector, high: Vector) -> list[Vector]:
    return [(x, y, z) for x, y, z in product(*zip(low, high, strict=True))]


def _box(points: list[Vector]) -> tuple[Vector, Vector]:
    xs, ys, zs = zip(*points, strict=True)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _node_box(node: Node) -> list[Vector]:
    """Return the corners of the box around a node in its own coordinates."""
    if node.vertices:
        return _corners(*_box(list(node.vertices)))
    if node.is_glow:
        return _corners((-_GLOW_SIZE,) * 3, (_GLOW_SIZE,) * 3)
    return []


def _model_boxes(model: Model, outer: Place | None) -> Iterator[Vector]:
    for node in model.nodes:
        corners = _node_box(node)
        for place in (*model.places(node), *((outer,) if outer else ())):
            corners = [place.apply(corner) for corner in corners]
        yield from corners


def _bounds(models: MapModels, placed: bytes) -> tuple[Vector, Vector]:
    """Return the corners of the box around everything that is drawn, except the sky.

    Boxes are put around the turned boxes of the models, not around their vertices. That makes
    the map larger, and the original server and client do the same [CONFIRMED: experiment].
    """
    ends = list(_model_boxes(models.scene, None))
    for thing in (*models.objects.values(), *read_scene(placed, models.turned).values()):
        if thing.parent.startswith(_SKY):
            continue
        model = models.model(thing.model.removesuffix(".i3d"))
        if model is not None:
            ends += (
                _box(list(corners)) if (corners := list(_model_boxes(model, thing.place))) else ()
            )
    low, high = _box(ends)
    return (low[0], low[1], _MEASURED_LOW_Z.get(models.folder, low[2])), high
