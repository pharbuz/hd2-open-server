"""The shape of a soldier: which part of the body a bullet meets, in every stance.

[CONFIRMED: static, experiment] The original server keeps ten boxes (``humanzones.4ds``). Each hangs on the
bone of its name in the soldier's model, which the animations move. A shot counts for the first box of a
fixed order that its line enters, not for the nearest one; after the trunk comes the helmet, if one is worn.
The pose is the one of the stance; what is in the hands decides how the arms are held. How this was found, and
the layouts of the files: docs/reverse-engineering.md, 10.3.

A resting soldier sways a little. This server keeps the frame in the middle of that, at most 2 cm away.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from math import inf, isfinite
from struct import unpack_from
from typing import NamedTuple

from hd2server.gamefiles.game_map import GameFiles, crossing, damage_reported
from hd2server.gamefiles.items import Item, Kind
from hd2server.gamefiles.scene import (
    Model,
    Place,
    Quaternion,
    Vector,
    combined,
    rotate,
    stored_quaternion,
)

STANDING, LYING, CROUCHING = 0, 1, 2  # As in player states.
HELMET = 11  # The number of the helmet in the hit record; the other parts are 0 to 9.
_ORDER = "cflmhistop"  # The bones of parts 0 to 9: trunk, head, two for each arm, two for each leg.
_HEAD_BONE, _ROOT = "f", "a"
# The bones that soldiers look at, in this order: breast, head, both arms, a leg. [CONFIRMED: static, 0x48A580]
_SEEN = "dzimq"
# At which bones a soldier of the map aims when he sees one of these, in the same order; far away more of
# the legs than near by. [CONFIRMED: static, 0x5B0800] Which bones the numbers in the program mean follows
# from their order there [HYPOTHESIS]: hips, shoulders and breast, head, elbows, then hip, knee and foot.
_AIMED_AT = ("bdgk", "z", "i", "m", "os")
_AT_LEGS = {10.0: "pt", 15.0: "qu"}  # These too beyond so many metres.
_WHOLE: Vector = (1.0, 1.0, 1.0)
_UNTURNED: Quaternion = (0.0, 0.0, 0.0, 1.0)
# Where the program puts the helmet in the coordinates of the head's bone [CONFIRMED: static].
_ON_HEAD = Place((0.0167346, 0.138342, -0.0175083), _UNTURNED, _WHOLE)
# The animation of a soldier who does nothing, and the frame that is taken. The program's table names another
# one for lying that the game does not have; the first frame of this one is what was recorded.
_REST = {
    STANDING: ("!static02NEW", 35),
    CROUCHING: ("!drep1", 24),
    LYING: ("!leh_vyklL1b", 0),
}

# ``anim.sav``: after two other tables, one for each class of weapons with 91 rows of three stances.
_CLASS_TABLES, _CLASS_SIZE, _CLASSES = 44016, 8736, 7
_ENTRY, _ENTRY_NAME, _NAME_SIZE = 32, 4, 20
_HOLD_ROW = 30  # Of a soldier who only holds the weapon.
_COLUMN = {STANDING: 0, CROUCHING: 1, LYING: 2}

# ``.5ds``: offsets count from the end of the header.
_ANIMATION, _HEADER = b"5DS\0", 18
_POSITIONS, _ROTATIONS, _SCALES = 2, 4, 8

Triangles = Sequence[tuple[Vector, Vector, Vector]]


class Bone(NamedTuple):
    """What an animation says about one bone at one moment; None: as in the model."""

    rotation: Quaternion | None = None
    position: Vector | None = None


class Zone(NamedTuple):
    """A box around a part of the body."""

    part: int
    place: Place  # From the box's coordinates to the soldier's, who looks along the z axis.
    low: Vector
    high: Vector


class Met(NamedTuple):
    part: int
    enters: float  # Along the ray, in lengths of its direction.
    leaves: float


@dataclass(frozen=True, slots=True)
class Figures:
    """Soldiers in every stance, with every way to hold a weapon."""

    # By the stance and the class of the weapon; None is a hand that does not change the arms.
    zones: Mapping[tuple[int, int | None], Sequence[Zone]]
    holds: Mapping[int, int] = field(default_factory=dict)  # The class of a weapon, by item.
    helmets: Mapping[int, Triangles] = field(default_factory=dict)  # By item.
    # The five points that others look at, in the soldier's coordinates.
    points: Mapping[tuple[int, int | None], Sequence[Vector]] = field(default_factory=dict)
    # Every bone at which somebody can aim, in the same way.
    bones: Mapping[tuple[int, int | None], Mapping[str, Vector]] = field(default_factory=dict)

    def seen_at(self, stance: int, item: int | None = None) -> Sequence[Vector]:
        """Return the points that others look at; the second one is the head."""
        hold = None if item is None else self.holds.get(item)
        return self.points.get((stance, hold)) or self.points[stance, None]

    def aims(
        self, stance: int, item: int | None, seen: Collection[int], away: float
    ) -> Sequence[Vector]:
        """Return at what a soldier aims who sees these of the five points so many metres away."""
        hold = None if item is None else self.holds.get(item)
        bones = self.bones.get((stance, hold)) or self.bones[stance, None]
        wanted = "".join(_AIMED_AT[point] for point in seen)
        if _SEEN.index("q") in seen:
            wanted += "".join(more for limit, more in _AT_LEGS.items() if away > limit)
        return [bones[name] for name in wanted if name in bones]

    def meet(
        self,
        origin: Vector,
        direction: Vector,
        stance: int,
        item: int | None = None,
        helmet: int | None = None,
    ) -> Met | None:
        """Return which part a ray in the soldier's coordinates counts for."""
        hold = None if item is None else self.holds.get(item)
        zones = self.zones.get((stance, hold)) or self.zones.get((stance, None), ())
        for zone in zones:
            start = zone.place.undo(origin)
            way = rotate(_inverse(zone.place.rotation), direction)
            if zone.part == 1 and helmet is not None and helmet in self.helmets:
                met = _through_mesh(self.helmets[helmet], _ON_HEAD.undo(start), way)
                if met is not None:
                    return Met(HELMET, *met)
            crossed = _through_box(zone, start, way)
            if crossed is not None:
                return Met(zone.part, *crossed)
        return None


def _inverse(rotation: Quaternion) -> Quaternion:
    x, y, z, w = rotation
    return -x, -y, -z, w


def _through_box(zone: Zone, origin: Vector, direction: Vector) -> tuple[float, float] | None:
    near, far = 0.0, inf
    for low, high, at, way in zip(zone.low, zone.high, origin, direction, strict=True):
        if abs(way) > 1e-9:
            one, other = (low - at) / way, (high - at) / way
            near, far = max(near, min(one, other)), min(far, max(one, other))
        elif not low <= at <= high:
            return None
    return (near, far) if near <= far else None


def _through_mesh(
    faces: Triangles, origin: Vector, direction: Vector
) -> tuple[float, float] | None:
    found = [way for face in faces if (way := crossing(face, origin, direction)) < inf]
    return (min(found), max(found)) if found else None


# --- Files -------------------------------------------------------------------


def read_animation(data: bytes, frame: int) -> dict[str, Bone]:
    """Return how the bones are at one frame of a ``.5ds`` animation; keys are not mixed."""
    if data[:4] != _ANIMATION:
        raise ValueError("not a 5DS animation")
    bones = {}
    with damage_reported("animation"):
        for number in range(unpack_from("<H", data, _HEADER)[0]):
            name_at, at = (
                _HEADER + offset for offset in unpack_from("<2I", data, _HEADER + 4 + 8 * number)
            )
            name = data[name_at : data.index(b"\0", name_at)].decode("cp1250", "replace")
            kinds = unpack_from("<I", data, at)[0]
            at += 4
            values: dict[int, tuple[float, ...]] = {}
            for kind, count, aligned in ((_ROTATIONS, 4, 16), (_POSITIONS, 3, 4), (_SCALES, 3, 4)):
                if kinds & kind:
                    keys = unpack_from("<H", data, at)[0]
                    frames = unpack_from(f"<{keys}H", data, at + 2)
                    at += 2 + 2 * keys
                    at += (_HEADER - at) % aligned
                    key = max((n for n, one in enumerate(frames) if one <= frame), default=0)
                    if keys:
                        values[kind] = unpack_from(f"<{count}f", data, at + 4 * count * key)
                    at += 4 * count * keys
            rotation = position = None
            if _ROTATIONS in values:
                x, y, z, w = values[_ROTATIONS]
                rotation = stored_quaternion(w, x, y, z)
            if _POSITIONS in values:
                a, b, c = values[_POSITIONS]
                position = a, b, c
            bones[name] = Bone(rotation, position)
    return bones


def read_holds(data: bytes) -> dict[tuple[int, int], str]:
    """Return the animations of the arms from ``anim.sav``, by the stance and the class of the weapon."""
    if len(data) < _CLASS_TABLES + _CLASSES * _CLASS_SIZE:
        raise ValueError("invalid table of animations")
    names = {}
    for number in range(_CLASSES):
        for stance, column in _COLUMN.items():
            at = _CLASS_TABLES + number * _CLASS_SIZE + _ENTRY * (3 * _HOLD_ROW + column)
            raw = data[at + _ENTRY_NAME : at + _ENTRY_NAME + _NAME_SIZE]
            if name := raw.split(b"\0")[0].decode("cp1250", "replace"):
                names[stance, number] = name
    return names


def pose(skeleton: Model, layers: Sequence[Mapping[str, Bone]]) -> dict[str, Place]:
    """Return where the bones are when animations move them; a later one wins."""
    places: list[Place] = []
    named = {}
    for node in skeleton.nodes:
        position, rotation = node.place.position, node.place.rotation
        for layer in layers:
            bone = layer.get(node.name, Bone())
            rotation = bone.rotation or rotation
            if node.name == _ROOT:  # The others stay at the length of the model's bones.
                position = bone.position or position
        if not 0 <= node.parent <= len(places):
            raise ValueError("the skeleton's bones are not in order")
        place = Place(position, rotation, _WHOLE)
        if node.parent:
            outer = places[node.parent - 1]
            place = Place(outer.apply(position), combined(outer.rotation, rotation), _WHOLE)
        places.append(place)
        named[node.name] = place
    return named


def _boxes(model: Model) -> dict[str, tuple[Vector, Vector]]:
    boxes = {node.name: node.bounds for node in model.nodes if node.bounds is not None}
    if missing := set(_ORDER) - set(boxes):
        raise ValueError(f"no boxes of {sorted(missing)}")
    return boxes


def _zones(places: Mapping[str, Place], boxes: Mapping[str, tuple[Vector, Vector]]) -> list[Zone]:
    zones = [Zone(part, places[bone], *boxes[bone]) for part, bone in enumerate(_ORDER)]
    for zone in zones:
        numbers = *zone.place.position, *zone.place.rotation, *zone.low, *zone.high
        if not all(map(isfinite, numbers)):
            raise ValueError("a bone without a place")
    return zones


def _helmet(files: GameFiles, name: str) -> Triangles:
    mesh = Model(files.read(f"models\\{name}.4ds"), with_faces=True).nodes[0]
    return [(mesh.vertices[a], mesh.vertices[b], mesh.vertices[c]) for a, b, c in mesh.faces]


def load_figures(files: GameFiles, items: Mapping[int, Item], helmets: frozenset[int]) -> Figures:
    """Read soldiers from the game copy; ``helmets`` are the items that stop a shot."""
    with damage_reported("soldiers"):

        def animation(name: str, frame: int = 0) -> dict[str, Bone]:
            return read_animation(files.read(f"models\\{name}.5ds"), frame)

        skeleton = Model(files.read("models\\en01.4ds"))  # All soldiers have the same bones.
        if missing := {*_ORDER, *_SEEN} - {node.name for node in skeleton.nodes}:
            raise ValueError(f"no bones {sorted(missing)}")
        boxes = _boxes(Model(files.read("models\\humanzones.4ds"), with_faces=True))
        rest = {stance: animation(*which) for stance, which in _REST.items()}
        if any(_ROOT not in layer for layer in rest.values()):
            raise ValueError("an animation without a body")
        poses: dict[tuple[int, int | None], dict[str, Place]] = {
            (stance, None): pose(skeleton, [layer]) for stance, layer in rest.items()
        }
        # Only of weapons: how a grenade is held was not observed.
        holds = {n: it.hold for n, it in items.items() if it.kind == Kind.WEAPON and it.hold}
        for (stance, number), name in read_holds(files.read("tables\\anim.sav")).items():
            if number in holds.values():
                layers = [rest[stance], animation(name)]
                poses[stance, number] = pose(skeleton, layers)
        meshes = {n: _helmet(files, items[n].model) for n in helmets if n in items}
        return Figures(
            {how: _zones(places, boxes) for how, places in poses.items()},
            holds,
            meshes,
            {how: [places[bone].position for bone in _SEEN] for how, places in poses.items()},
            {how: {name: one.position for name, one in p.items()} for how, p in poses.items()},
        )
