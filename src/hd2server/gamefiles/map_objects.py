"""What a map holds besides its walls, read from the operator's own copy of the game.

* The size of the map gives the scale of the positions in all messages. It is the box around the
  boxes of all models, the sky excepted (docs/reference/map-objects.md).
* ``scene2.bin`` and then ``actors.bin`` list the things that take part in the game: doors, guns,
  start positions. Their place in the list is their number in the messages.
* ``items.dat`` holds the items that lie on the map or in its guns.
* The zones of occupation are things with a place but no model (docs/reference/occupation.md).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from enum import IntEnum
from itertools import count, product
from math import atan2
from struct import Struct, unpack, unpack_from

from hd2server.gamefiles.armour import read_armour
from hd2server.gamefiles.cars import CarModel, read_car, read_seats, read_weapons
from hd2server.gamefiles.figures import CROUCHING, STANDING
from hd2server.gamefiles.game_map import MapModels, damage_reported
from hd2server.gamefiles.human_store import PATH as PEOPLE
from hd2server.gamefiles.human_store import Person, read_people
from hd2server.gamefiles.map_bombs import MapBomb, Part, load_barriers, load_bombs, load_doors
from hd2server.gamefiles.obstacles import Obstacle, Shapes, load_obstacles
from hd2server.gamefiles.scene import (
    CHUNK_HEADER,
    NAME,
    POSITION,
    SCALE,
    Model,
    Node,
    Place,
    SceneObject,
    Vector,
    chunks,
    floats,
    parent_of,
    read_scene,
    rotate,
    scene_records,
    stored_quaternion,
    text,
)
from hd2server.gamefiles.scenery import Scenery, load_scenery
from hd2server.gamefiles.script_language import Code, read_code
from hd2server.gamefiles.scripts import load_sources
from hd2server.gamefiles.sounds import load_speech_lengths
from hd2server.gamefiles.stands import Stand, load_stands
from hd2server.gamefiles.turrets import Mount, read_mount
from hd2server.gamefiles.voices import PATH as VOICES
from hd2server.gamefiles.voices import VoiceSets, read_voices
from hd2server.gamefiles.ways import Ways, read_roads, read_ways

_ACTORS, _ACTOR, _ACTOR_TYPE, _ACTOR_NAME, _ACTOR_DATA = 0xAE20, 0xAE21, 0xAE22, 0xAE23, 0xAE24
_SKY = "backdrop"  # Start of the name of the sector that holds the sky.
_START_KIND, _START_TEAM = 1, 2  # Fields of a start position.
_MULTIPLAYER = 1
_ANY_TEAM = (0, 2)
_GLOW_SIZE = 0.05  # Metres; half the side of the box around any lamp's glow. [CONFIRMED: static]
# [CONFIRMED: experiment] What reaches so far on these maps is [UNKNOWN]; the positions in the
# messages of the original server fit only borders within 0.5 mm of these. None: as in the files.
_MEASURED: dict[str, tuple[tuple[float | None, ...], tuple[float | None, ...]]] = {
    "missions\\arctic2_mp": ((None, None, 14.978), (None, None, None)),
    "missions\\czech1_obj": ((None, -49.105167, None), (None, None, None)),
    "missions\\czech5_mp_zone": ((None, -0.00346, -357.777), (290.94855, None, None)),
    # Read from the running server, as were the other seven missions, which are as in the files.
    "missions\\co_burgundy1": ((None, -158.30293, None), (None, None, None)),
    "missions\\co_burgundy2": ((None, None, None), (None, 34.52779, None)),
}
_AHEAD: Vector = (0.0, 0.0, 1.0)  # Where a thing that is not turned looks.
# How a gunner sits is the first digit in the settings of the seat, such as SEAT38. Others were not observed.
_SEAT_POSTURE = re.compile(r"SEAT(\d)")
_POSTURES = {"2": STANDING, "3": CROUCHING}
# [UNKNOWN], where its owner has it, 3 bytes [UNKNOWN], item number, object number, whether it lies.
_ITEM = Struct("<BB3xIII")
_LYING = Struct("<8f")  # Position, 1.0 and the rotation, w last.
_ITEM_END = 8  # Bytes, always zero.
_ZONE = Struct("<4I")  # 0x8001, place in the front line, shape and first owner.
# Objective, seconds, and whether its owner keeps it by being there; behind the names of the flags.
_ZONE_TIME = Struct("<iIB")
_ZONE_TIME_AT = 68
_NO_OBJECTIVE = -1
_START_PLACES = "spawn"  # A zone's start positions belong to the object with this ending.


class ActorType(IntEnum):
    """The kinds of things on the maps, by the game's own numbers."""

    SOLDIER = 3
    CAR = 4
    BARREL = 5
    DOOR = 6
    PLACE = 7  # Where a script waits for something, such as documents.
    LADDER = 8
    SUPPLY_BOX = 9
    START = 10
    SWITCH = 13
    PHOTO = 15  # Something to take a picture of.
    GUN = 21
    CHARGE = 22  # A place for a charge.
    DEPOSIT = 23  # Only on Brest of the cooperative missions, where the radio belongs.
    ANIMATION = 25
    BARRIER = 28
    BIRDS = 29
    FISH = 32
    SPECTATOR = 33
    ZONE = 37
    BLAST = 38  # An explosion that only a script sets off.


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
    owner: str  # The actor that holds it; none when it lies on the map.
    item: int
    number: int  # Its object number in the messages.
    place: Place | None = None  # Where it lies.
    # The place on the owner: 0 head, 1 holsters, 2 shoulder, 3 hands, 4 uniform, 5 back,
    # 6 backpack.
    kept: int = 0


@dataclass(frozen=True, slots=True)
class Start:
    """Where players appear."""

    position: Vector
    heading: float  # Radians, -pi to pi, like atan2(z, x) of the direction.


@dataclass(frozen=True, slots=True)
class ZoneArea:
    """A part of the map that the sides fight for, or where one of them starts."""

    name: str
    order: int  # Its place in the front line; the Axis hold the low end.
    is_round: bool
    owner: int  # At the start of a round: 0 Axis, 1 Allied, 2 nobody.
    seconds: int  # To take it from its owner.
    place: Place  # Its coordinates reach from -0.5 to 0.5.
    starts: tuple[Start, ...]
    objective: int | None = None  # What its enemy reaches by taking it.
    is_defended: bool = True  # Nobody takes it while somebody of its owner is there.


@dataclass(frozen=True, slots=True)
class MapObjects:
    low: Vector
    high: Vector
    actors: tuple[Actor, ...]
    items: tuple[MapItem, ...]
    starts: tuple[Start, ...]
    places: dict[str, SceneObject]  # Of the things that have a model, by name.
    scenery: tuple[Scenery, ...]  # What breaks.
    falling: int  # Objects that can fall over, the wires among them.
    wires: int  # Wires that can be cut.
    bombs: tuple[MapBomb, ...] = ()  # What explodes when it is destroyed.
    doors: tuple[Part, ...] = ()
    cars: dict[str, CarModel] = field(default_factory=dict)  # By the name of the thing.
    # The seats behind the mounted guns, by the name of the gun, in map coordinates.
    gunners: dict[str, tuple[tuple[int, Vector], ...]] = field(default_factory=dict)
    postures: dict[str, tuple[int, float]] = field(default_factory=dict)  # Of those who sit there.
    zones: tuple[ZoneArea, ...] = ()
    obstacles: tuple[Obstacle, ...] = ()  # What else stops shots and grenades.
    people: tuple[Person, ...] = ()  # Whom players can choose; only on maps with soldiers.
    programs: dict[str, Code] = field(default_factory=dict)  # The scripts by their things,
    stands: dict[str, Stand] = field(default_factory=dict)  # where things are, and how many
    speeches: dict[int, float] = field(default_factory=dict)  # seconds the spoken lines take.
    voices: VoiceSets = ()  # How far each line is heard; only on maps with programs.
    switches: dict[str, int] = field(default_factory=dict)  # How many positions each one has.
    ways: Ways = field(default_factory=Ways)  # Where soldiers walk; only on maps that have some.
    roads: Ways = field(default_factory=Ways)  # Where they drive.
    weapons: dict[str, int] = field(default_factory=dict)  # Which item a mounted gun is, by name,
    mounts: dict[str, Mount] = field(default_factory=dict)  # and how it turns.
    barriers: tuple[Part, ...] = ()  # The arms, while they are down.


def load_objects(models: MapModels) -> MapObjects:
    """Read the size, the things and the start positions of a map."""
    with damage_reported(models.folder):
        placed = models.files.read(f"{models.folder}\\actors.bin")
        actors = (*read_actors(models.scenery), *read_actors(placed))
        low, high = _bounds(models, placed)
        starts = tuple(_starts(models, placed, actors))
        places = models.objects | read_scene(placed, models.turned, models.stretched)
        sources = load_sources(models)
        programs = {thing: read_code(source) for thing, source in sources.items()}
        shapes = Shapes(models)
        bombs = tuple(load_bombs(models, shapes, actors, places, sources, programs))
        others = frozenset(bomb.index for bomb in bombs)
        # An explosion of the map is not a thing with a model.
        has_places = bool(programs) or any(actor.kind == ActorType.BLAST for actor in actors)
        return MapObjects(
            low,
            high,
            actors,
            _items(models),
            starts,
            places,
            tuple(load_scenery(models, shapes, placed, places)),
            *_physics(models, places),
            bombs,
            tuple(load_doors(models, shapes.materials, actors, places)),
            dict(_cars(models, actors, places)),
            dict(_gunners(models, actors, places)),
            dict(_postures(models, actors, places)),
            tuple(_zones(models, placed, actors)),
            tuple(load_obstacles(shapes, actors, places, others)),
            _people(models, actors),
            programs,
            load_stands(models, placed, sources.values()) if has_places else {},
            load_speech_lengths(models.files) if programs else {},
            read_voices(models.files.read(VOICES)) if programs else (),
            dict(_switches(models, actors, places)),
            *_ways(models, actors),
            dict(_weapons(models, actors, places)),
            dict(_mounts(models, actors, places)),
            tuple(load_barriers(models, actors, places)),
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


def _people(models: MapModels, actors: tuple[Actor, ...]) -> tuple[Person, ...]:
    if any(actor.kind == ActorType.SOLDIER for actor in actors):
        return read_people(models.files.read(PEOPLE))
    return ()


def _ways(models: MapModels, actors: tuple[Actor, ...]) -> tuple[Ways, Ways]:
    """Return where the soldiers of the map walk and where they drive."""
    if any(actor.kind == ActorType.SOLDIER for actor in actors):
        with suppress(FileNotFoundError):  # Nobody walks there.
            data = models.files.read(f"{models.folder}\\check2.bin")
            return read_ways(data), read_roads(data)
    return Ways(), Ways()


def _physics(models: MapModels, places: dict[str, SceneObject]) -> tuple[int, int]:
    """Read from the properties of the nodes how many objects can fall, and how many are wires."""
    texts = [node.properties.lower() for node in models.scene.nodes]
    for thing in places.values():
        if model := models.model(thing.model.removesuffix(".i3d")):
            texts += (node.properties.lower() for node in model.nodes)
    falling = [properties for properties in texts if "phobj" in properties]
    wires = sum("break" in properties and "plotdir" in properties for properties in falling)
    return len(falling), wires


def _switches(
    models: MapModels, actors: tuple[Actor, ...], places: dict[str, SceneObject]
) -> Iterator[tuple[str, int]]:
    """[CONFIRMED: static, 0x63D8B7] The positions are the nodes 1, 2 and so on of the model."""
    for actor in actors:
        if actor.kind == ActorType.SWITCH and actor.name in places:
            model = models.model(places[actor.name].model.removesuffix(".i3d"))
            names = set() if model is None else {node.name for node in model.nodes}
            yield actor.name, next(n for n in count() if str(n + 1) not in names)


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


def _weapons(
    models: MapModels, actors: tuple[Actor, ...], places: dict[str, SceneObject]
) -> Iterator[tuple[str, int]]:
    for actor in actors:
        if actor.kind == ActorType.GUN and actor.name in places:
            model = models.model(places[actor.name].model.removesuffix(".i3d"))
            for weapon in read_weapons(model.nodes).values() if model is not None else ():
                yield actor.name, weapon


def _mounts(
    models: MapModels, actors: tuple[Actor, ...], places: dict[str, SceneObject]
) -> Iterator[tuple[str, Mount]]:
    for actor in actors:
        if actor.kind == ActorType.GUN and actor.name in places:
            gun = places[actor.name]
            model = models.model(gun.model.removesuffix(".i3d"))
            mount = None if model is None else read_mount(model, gun.place)
            if mount is not None:
                yield actor.name, mount


def _postures(
    models: MapModels, actors: tuple[Actor, ...], places: dict[str, SceneObject]
) -> Iterator[tuple[str, tuple[int, float]]]:
    """Say how the gunners sit: the stance, and that they face the gun, also when it turns.

    [CONFIRMED: experiment] At MG 42 and Type 97; that other guns with the same digit are alike is a
    [HYPOTHESIS].
    """
    for name, seats in _gunners(models, actors, places):
        gun = places[name]
        model = models.model(gun.model.removesuffix(".i3d"))
        settings = "" if model is None else " ".join(node.properties for node in model.nodes)
        found = _SEAT_POSTURE.search(settings)
        if found and seats and (stance := _POSTURES.get(found[1])) is not None:
            (x, _, z), (gun_x, _, gun_z) = seats[0][1], gun.place.position
            yield name, (stance, atan2(gun_z - z, gun_x - x))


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
        yield _start(models, actor.name, frames[actor.name])


def _start(models: MapModels, name: str, frame: dict[int, bytes]) -> Start:
    x, y, z = floats(frame, POSITION, (0.0, 0.0, 0.0))
    ahead = rotate(models.turned[name], _AHEAD)
    return Start((x, y, z), atan2(ahead[2], ahead[0]))


def _zones(models: MapModels, placed: bytes, actors: tuple[Actor, ...]) -> Iterator[ZoneArea]:
    records = [*scene_records(models.scenery), *scene_records(placed)]
    frames = [(text(fields.get(NAME, b"")), fields) for fields in records]
    by_name = dict(frames)
    for actor in actors:
        if actor.kind != ActorType.ZONE:
            continue
        _, order, shape, owner = _ZONE.unpack_from(actor.data)
        objective, seconds, is_defended = _ZONE_TIME.unpack_from(actor.data, _ZONE_TIME_AT)
        frame = by_name[actor.name]
        x, y, z = floats(frame, POSITION, (0.0, 0.0, 0.0))
        sx, sy, sz = floats(frame, SCALE, (1.0, 1.0, 1.0))
        if not sx * sy * sz:
            raise ValueError(f"zone {actor.name} has no size")
        place = Place((x, y, z), models.turned[actor.name], (sx, sy, sz))
        starts = tuple(
            _start(models, name, fields)
            for name, fields in frames
            if parent_of(fields) == actor.name + _START_PLACES
        )
        yield ZoneArea(
            actor.name,
            order,
            bool(shape),
            owner,
            seconds,
            place,
            starts,
            None if objective == _NO_OBJECTIVE else objective,
            bool(is_defended),
        )


def _items(models: MapModels) -> tuple[MapItem, ...]:
    try:
        data = models.files.read(f"{models.folder}\\items.dat")
    except FileNotFoundError:  # A map without items.
        return ()
    return read_items(data)


def read_items(data: bytes) -> tuple[MapItem, ...]:
    """Read ``items.dat``: a number [UNKNOWN], then the items with the names of their owners.

    [CONFIRMED: experiment] The original counts them itself; on two maps with zones the numbers
    in the file are others.
    """
    found: list[MapItem] = []
    at = 4
    while at < len(data):
        (size,) = unpack_from("<I", data, at)
        owner = data[at + 4 : at + 4 + size]
        at += 4 + size
        _, kept, item, _, lies = _ITEM.unpack_from(data, at)
        at += _ITEM.size
        place = None
        if lies:
            x, y, z, scale, *rotation = _LYING.unpack_from(data, at)
            at += _LYING.size
            a, b, c, w = rotation
            place = Place((x, y, z), stored_quaternion(w, a, b, c), (scale, scale, scale))
        at += _ITEM_END
        found.append(MapItem(text(owner), item, len(found), place, kept))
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
    for thing in (
        *models.objects.values(),
        *read_scene(placed, models.turned, models.stretched).values(),
    ):
        if thing.parent.startswith(_SKY):
            continue
        model = models.model(thing.model.removesuffix(".i3d"))
        if model is not None:
            ends += (
                _box(list(corners)) if (corners := list(_model_boxes(model, thing.place))) else ()
            )
    border = _box(ends)
    measured = _MEASURED.get(models.folder.lower(), ((None,) * 3,) * 2)
    low, high = (
        tuple(
            ours if theirs is None else theirs for ours, theirs in zip(corner, known, strict=True)
        )
        for corner, known in zip(border, measured, strict=True)
    )
    return (low[0], low[1], low[2]), (high[0], high[1], high[2])
