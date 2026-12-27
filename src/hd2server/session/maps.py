"""Where players start on a map, the scale of its positions and the things on it."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from math import acos, atan2, cos, sin, sqrt
from struct import Struct, unpack_from

from hd2server.bits import BitWriter
from hd2server.gamefiles.game_map import damage_reported
from hd2server.gamefiles.map_bombs import MapBomb, Part
from hd2server.gamefiles.map_objects import Actor, ActorType, MapObjects
from hd2server.gamefiles.obstacles import Obstacle
from hd2server.gamefiles.scene import Place, chunks, rotate, text
from hd2server.gamefiles.scenery import Scenery
from hd2server.gamefiles.script_language import Call, Code
from hd2server.gamefiles.stands import Stand
from hd2server.gamefiles.voices import VoiceSets
from hd2server.gamefiles.ways import Ways
from hd2server.session import messages
from hd2server.session.loadout import IN_BACKPACK
from hd2server.session.map_soldiers import Carried, MapSoldier, Stationed
from hd2server.session.messages import ALLIES, AXIS, Spawn
from hd2server.session.script_calls import Weather
from hd2server.session.snapshot import Geometry
from hd2server.session.world import (
    FIRST_ENTITY,
    Animation,
    Barrier,
    Blast,
    Car,
    Charge,
    ChargeState,
    Delivery,
    Deposit,
    Door,
    Gun,
    Lying,
    Photo,
    SupplyBox,
    Switch,
    Thing,
    World,
    Zone,
    lying_angles,
    quantize_angle,
)

# Kinds of things about which the roster says nothing.
_WITHOUT_STATE = frozenset(
    {
        ActorType.BARREL,
        ActorType.LADDER,
        ActorType.START,
        ActorType.BIRDS,
        ActorType.FISH,
        ActorType.SPECTATOR,
    }
)
_DOOR_CHUNKS = 39  # Where they begin.
_DOOR_WING, _DOOR_CLOSES = 0x67, 0x68  # The other wing's name; 1 if it closes by itself.
_DOOR_STATE, _DOOR_KEY, _DOOR_LOCKED = 4, 28, 32  # Places in the data of a door,
_DOOR_ANGLE = 8  # Radians, then radians a second [CONFIRMED: static, 0x625AB0].
_OPEN_STATES = (1, 2)  # and the states that mean open.
_SWITCH_STATE = 0  # The field of a switch that holds its state.
# Fields of a place for a charge [CONFIRMED: static, 0x635800]; the fuse is in milliseconds.
_CHARGE_ITEM, _CHARGE_FUSE, _CHARGE_EFFECT, _CHARGE_LAID = 101, 102, 103, 104
# Fields of a place where something is brought [CONFIRMED: static, 0x633370, 0x633BD0]: a sound,
# an item or -1; the side, or 2 for both.
_DELIVERY_ITEM, _DELIVERY_SIDE, _BOTH_SIDES = 100, 101, 2
_DEPOSIT_ITEM = 100  # A text, then the item [CONFIRMED: experiment].
# The data of a box: whether it has lists of items, flags, unknown, supplies, seconds until the next
# box, and what the Axis and the Allies find there, -1 for nothing.
_BOX, _BOX_LIST = Struct("<x5I10i10i"), 10
# The data of an explosion: unknown, radius, power [CONFIRMED: experiment]; then what it looks like.
_BLAST = Struct("<13x2f")
# The data of a soldier: its party, 1, its health, eleven numbers and which one it is among those whom
# players can choose, -1 for none.
_SOLDIER = Struct("<x3I11II")
_REACTIONS, _SHOOTING, _SIGHT, _VOICES, _HEARING = 4, 5, 10, 11, 12  # After the party.
# [CONFIRMED: experiment] The sides of the parties in the rosters of the nine missions: the enemies,
# people who take no part, comrades and prisoners. The last two are as the table of soldiers says.
_SIDES = {2: AXIS, 3: AXIS, 4: ALLIES, 5: AXIS}
_FROM_THE_TABLE = frozenset({4, 5})
_BLAST_HEIGHT = 1.0  # Metres above its place [CONFIRMED: static, 0x639820].
_BOX_FLAGS = 0b110111  # [CONFIRMED: experiment] The original does not tell the fourth.


@dataclass(frozen=True, slots=True)
class _Scripted:
    """What the scripts of a map have set up before anybody comes."""

    weather: Weather | None = None
    sounds: tuple[str, ...] = ()


# [CONFIRMED: experiment] From the roster of the original server, in its order.
_SCRIPTED = {
    "burma1_mp": _Scripted(
        Weather(
            settings=(2, 4),
            inner_color=(37, 37, 37, 128),
            outer_color=(41, 48, 44, 0),
            speed=20.000002,
            size=(1.2, 0.040000003),
            space=(25.0, 12.0),
            count=2000,
            direction=(sin(0.2), -cos(0.2), 0.0),
        ),
        tuple(
            f"S_dorcon{number}"
            for number in (
                *("_16", "_15", "_05", "_14", "_13", "_12", "_11", "_10", "_09", "_08"),
                *("_07", "_04", "_06", "02", "_03", "_01", "_17"),
            )
        ),
    )
}
_SCRIPTED["burma1_mp_zone"] = _SCRIPTED["burma1_mp"]
_SCRIPTED["burma1_obj"] = _Scripted(_SCRIPTED["burma1_mp"].weather)


@dataclass(frozen=True, slots=True)
class SpawnPoints:
    geometry: Geometry
    spawns: tuple[Spawn, ...]
    world: World
    # Known only with the game's files: fuel tanks and the like, and the boxes around the doors.
    bombs: tuple[MapBomb, ...] = ()
    doors: tuple[Part, ...] = ()
    obstacles: tuple[Obstacle, ...] = ()
    posts: tuple[Stationed, ...] = ()  # The soldiers of the map.
    programs: Mapping[str, Code] = field(default_factory=dict)  # Its scripts.
    stands: Mapping[str, Stand] = field(default_factory=dict)  # What a program can name,
    entities: Mapping[str, int] = field(default_factory=dict)  # and which of that are things.
    speeches: Mapping[int, float] = field(default_factory=dict)  # Seconds of the spoken lines.
    voices: VoiceSets = ()  # How far each line of each voice is heard.
    ways: Ways = field(default_factory=Ways)  # Where the soldiers walk
    roads: Ways = field(default_factory=Ways)  # and drive.
    scenery: tuple[Scenery, ...] = ()  # What breaks.

    @property
    def objectives(self) -> frozenset[int]:
        """The objectives that something on the map can fulfil: a script, or taking a zone."""
        areas = (zone.area.objective for zone in self.world.zones)
        reached = set()
        for code in self.programs.values():
            for call in code.calls():
                match call:
                    case Call("setobjectivestatus", (int() as number, messages.DONE)):
                        reached.add(number)
        return frozenset(reached | {number for number in areas if number is not None})


def playable(objects: MapObjects, directory: str = "") -> SpawnPoints:
    """Prepare a map for the messages. ``ValueError`` when it has things with unknown states."""
    with damage_reported(directory):
        geometry = Geometry.of_map(objects.low, objects.high)
        # A place outside the map, or the same place twice, is of no use.
        spawns = tuple(
            dict.fromkeys(
                Spawn(x, y, z, quantize_angle(start.heading))
                for start in objects.starts
                for x, y, z in (geometry.quantize(start.position),)
                if geometry.holds(x, y, z)
            )
        )
        if not spawns and not any(area.starts for area in objects.zones):
            raise ValueError("the map has no start positions")
        first_start = next(
            entity
            for entity, actor in enumerate(objects.actors, FIRST_ENTITY)
            if actor.kind == ActorType.START
        )
        scripted = _SCRIPTED.get(directory.lower(), _Scripted())
        world = World(
            tuple(_things(objects, geometry)),
            first_start,
            len(objects.scenery),
            objects.can_fall,
            objects.wires,
            scripted.weather,
            scripted.sounds,
            tuple(_lying(objects)),
            object_count=len(objects.items),
        )
        # Numbers that do not fit the messages show here, not when somebody joins.
        world.write(BitWriter(), ())
        world.reset()
        entities = {
            actor.name.lower(): entity for entity, actor in enumerate(objects.actors, FIRST_ENTITY)
        }
    return SpawnPoints(
        geometry,
        spawns,
        world,
        objects.bombs,
        objects.doors,
        objects.obstacles,
        tuple(_posts(objects, world)),
        objects.programs,
        objects.stands,
        entities,
        objects.speeches,
        objects.voices,
        objects.ways,
        objects.roads,
        objects.scenery,
    )


def _posts(objects: MapObjects, world: World) -> Iterator[Stationed]:
    """Yield the soldiers with their places [CONFIRMED: experiment, 359 on four maps]."""
    places = {name.lower(): thing.place for name, thing in objects.places.items()}
    for thing in world.things:
        if isinstance(thing, MapSoldier):
            name = objects.actors[thing.entity - FIRST_ENTITY].name.lower()
            if name not in places:
                raise ValueError(f"the soldier {name} has no place")
            x, _, z = rotate(places[name].rotation, (0.0, 0.0, 1.0))
            party, *numbers = _SOLDIER.unpack_from(objects.actors[thing.entity - FIRST_ENTITY].data)
            sight, hearing = float(numbers[_SIGHT]), float(numbers[_HEARING])
            place = places[name].position
            yield Stationed(
                name,
                thing,
                place,
                atan2(z, x),
                party,
                sight,
                hearing,
                numbers[_SHOOTING],
                numbers[_REACTIONS],
                numbers[_VOICES],
            )


def _lying(objects: MapObjects) -> Iterator[Lying]:
    """[CONFIRMED: experiment] The six on four maps of the original server's rosters."""
    on_the_map = [item for item in objects.items if item.place is not None]
    for number, item in enumerate(on_the_map, objects.wires):
        assert item.place is not None
        yaw, pitch = lying_angles(rotate(item.place.rotation, (0.0, 0.0, 1.0)))
        yield Lying(number, item.item, item.number, item.place.position, yaw, pitch)


def _of_door(data: bytes, wanted: int) -> bytes:
    """Return what a chunk of a door's data holds, or nothing."""
    for number, start, end in chunks(data, min(_DOOR_CHUNKS, len(data)), len(data)):
        if number == wanted:
            return data[start:end]
    return b""


def _things(objects: MapObjects, geometry: Geometry) -> Iterator[Thing]:
    zones = {zone.name: zone for zone in objects.zones}
    doors = {
        actor.name.lower(): entity
        for entity, actor in enumerate(objects.actors, FIRST_ENTITY)
        if actor.kind == ActorType.DOOR
    }
    for entity, actor in enumerate(objects.actors, FIRST_ENTITY):
        if actor.kind == ActorType.DOOR:
            (state,) = unpack_from("<I", actor.data, _DOOR_STATE)
            (key,) = unpack_from("<i", actor.data, _DOOR_KEY)
            wing = doors.get(text(_of_door(actor.data, _DOOR_WING)).lower())
            angle, speed = unpack_from("<2f", actor.data, _DOOR_ANGLE)
            yield Door(
                entity,
                bool(actor.data[_DOOR_LOCKED]),
                state in _OPEN_STATES,
                None if wing == entity else wing,
                key,
                angle / speed if speed > 0 else 0.0,
                any(_of_door(actor.data, _DOOR_CLOSES)),
            )
        elif actor.kind == ActorType.SWITCH:
            (state,) = unpack_from("<I", actor.fields()[_SWITCH_STATE])
            yield Switch(entity, state, objects.switches.get(actor.name, 0))
        elif actor.kind == ActorType.SOLDIER:
            yield _soldier(entity, actor, objects)
        elif actor.kind == ActorType.DEPOSIT:
            (item,) = unpack_from("<I", actor.fields()[_DEPOSIT_ITEM], 4)
            yield Deposit(entity, item)
        elif actor.kind == ActorType.CAR:
            yield _car(entity, actor, objects)
        elif actor.kind == ActorType.GUN:
            own = [item for item in objects.items if item.owner == actor.name]
            numbers = tuple(item.number for item in own)
            seats = objects.gunners.get(actor.name, ())
            posture = objects.postures.get(actor.name)
            weapon = objects.weapons.get(actor.name)
            item = own[0].item if own else 0
            mount = objects.mounts.get(actor.name)
            yield Gun(entity, item, numbers, seats, posture=posture, weapon=weapon, mount=mount)
        elif actor.kind == ActorType.ANIMATION:
            yield Animation(entity)
        elif actor.kind == ActorType.BLAST:
            yield _blast(entity, actor, objects)
        elif actor.kind == ActorType.BARRIER:
            yield Barrier(entity)
        elif actor.kind == ActorType.SUPPLY_BOX:
            yield _supply_box(entity, actor, objects, geometry)
        elif actor.kind == ActorType.CHARGE:
            yield _charge(entity, actor, objects)
        elif actor.kind == ActorType.PLACE:
            yield _delivery(entity, actor)
        elif actor.kind == ActorType.PHOTO:
            yield Photo(entity)
        elif actor.kind == ActorType.ZONE:
            area = zones[actor.name]
            yield Zone(entity, area.owner, area)
        elif actor.kind not in _WITHOUT_STATE:
            raise ValueError(f"the state of {actor.name} (kind {actor.kind}) is not known")


def _soldier(entity: int, actor: Actor, objects: MapObjects) -> MapSoldier:
    party, _, health, *_, number = _SOLDIER.unpack_from(actor.data)
    if party not in _SIDES:
        raise ValueError(f"the side of the soldier {actor.name} ({party}) is not known")
    face = ""
    if party in _FROM_THE_TABLE:
        person = objects.people[number]
        health, face = person.health, person.face
    if not health:  # The roster would have to tell where the body lies.
        raise ValueError(f"the soldier {actor.name} is dead when the map begins")
    own = tuple(
        Carried(item.kept, item.number, item.item)
        for item in objects.items
        if item.owner == actor.name
    )
    if any(thing.place > IN_BACKPACK for thing in own):
        raise ValueError(f"the place of something that {actor.name} has is not known")
    return MapSoldier(entity, _SIDES[party], number & 0xFF, health, own, face)


def _supply_box(entity: int, actor: Actor, objects: MapObjects, geometry: Geometry) -> SupplyBox:
    has_items, flags, _, supplies, seconds, *items = _BOX.unpack_from(actor.data)
    place = objects.places[actor.name].place.position
    lists = (tuple(items[:_BOX_LIST]), tuple(items[_BOX_LIST:])) if has_items else None
    return SupplyBox(
        entity, flags & _BOX_FLAGS, supplies, place, geometry, seconds=seconds, items=lists
    )


def _blast(entity: int, actor: Actor, objects: MapObjects) -> Blast:
    radius, power = _BLAST.unpack_from(actor.data)
    x, y, z = objects.stands[actor.name.lower()].position
    return Blast(entity, (x, y + _BLAST_HEIGHT, z), power, radius)


def _charge(entity: int, actor: Actor, objects: MapObjects) -> Charge:
    fields = actor.fields()
    (item,), (fuse,) = (unpack_from("<I", fields[n]) for n in (_CHARGE_ITEM, _CHARGE_FUSE))
    _, _, power, radius = unpack_from("<4i", fields[_CHARGE_EFFECT])
    laid = bool(fields[_CHARGE_LAID][0])
    return Charge(
        entity,
        objects.places[actor.name].place.position,
        item,
        fuse / 1000,
        power,
        radius,
        ChargeState.LAID if laid else ChargeState.FREE,
    )


def _delivery(entity: int, actor: Actor) -> Delivery:
    fields = actor.fields()
    _, item = unpack_from("<Ii", fields[_DELIVERY_ITEM])
    (side,) = unpack_from("<I", fields[_DELIVERY_SIDE])
    return Delivery(entity, None if item < 0 else item, None if side == _BOTH_SIDES else side)


def _car(entity: int, actor: Actor, objects: MapObjects) -> Car:
    thing = objects.places.get(actor.name)
    model = objects.cars.get(actor.name)
    if thing is None or model is None:
        raise ValueError(f"the state of the car {actor.name} is not known")
    items = tuple((item.number, item.item) for item in objects.items if item.owner == actor.name)
    return Car(entity, model, thing.place.position, *_axis_and_angle(thing.place), items)


def _axis_and_angle(place: Place) -> tuple[tuple[float, float, float], float]:
    x, y, z, w = place.rotation
    length = sqrt(x * x + y * y + z * z)
    if length == 0:
        return (0.0, 1.0, 0.0), 0.0
    # The rotation is stored as its inverse (see stored_quaternion).
    return (-x / length, -y / length, -z / length), 2 * acos(max(-1.0, min(1.0, w)))


_MG42_MAGAZINE = 216

# Africa1 is playable without the game's files. [CONFIRMED: experiment] The start positions are
# those that the original server chose in the recordings, half of the map's 32.
AFRICA1 = SpawnPoints(
    Geometry.of_map((-154.036011, -3.145683, -339.239136), (247.791779, 30.0, 229.104477)),
    (
        Spawn(25596, 3376, 49057, 33),
        Spawn(27529, 3685, 48811, 127),
        Spawn(16574, 2545, 39334, 164),
        Spawn(20708, 3363, 40898, 89),
        Spawn(20803, 3397, 39241, 89),
        Spawn(21034, 2357, 27887, 217),
        Spawn(21868, 3386, 43259, 185),
        Spawn(25928, 3346, 49667, 210),
        Spawn(26259, 3701, 47663, 96),
        Spawn(29540, 2283, 33905, 191),
        Spawn(31970, 3516, 48460, 128),
        Spawn(32935, 3390, 39186, 191),
        Spawn(34070, 3532, 50219, 31),
        Spawn(43054, 161, 24072, 157),
        Spawn(43072, 1980, 39277, 191),
        Spawn(43695, 3516, 47590, 2),
    ),
    World(
        things=(
            Door(32, locked=True, key=240),
            *(Door(entity) for entity in range(33, 41)),
            Gun(41, _MG42_MAGAZINE, tuple(range(7))),
            *(Animation(entity) for entity in (43, 45, 46, 48, 50, 54)),
            *(
                Gun(entity, _MG42_MAGAZINE, tuple(range(first, first + 6)))
                for entity, first in zip(range(81, 86), range(7, 37, 6), strict=True)
            ),
        ),
        first_start=42,
        groups=53,
        object_count=37,
    ),
)
