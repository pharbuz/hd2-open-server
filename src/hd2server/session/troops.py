"""The soldiers of a map while a round runs: who is hidden, who lives, what their scripts do.

Their scripts (``map_scripts``) send them along the ways of the map (``walking``); what they see is in
``senses``, and how they fight in ``minds``. Evidence: docs/reference/cooperative.md.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import KW_ONLY, dataclass, field, replace
from enum import Enum
from functools import partial
from itertools import zip_longest
from math import atan2, dist, hypot
from struct import pack, unpack
from typing import Protocol

from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING
from hd2server.gamefiles.scene import Vector
from hd2server.gamefiles.script_language import Value
from hd2server.session import messages
from hd2server.session.bodies import Body
from hd2server.session.loadout import FIXED_PLACES, IN_BACKPACK
from hd2server.session.map_soldiers import NO_NUMBER, Carried, MapSoldier, Stationed
from hd2server.session.maps import SpawnPoints
from hd2server.session.messages import Animation
from hd2server.session.peer import Peer
from hd2server.session.script_machine import PASS
from hd2server.session.snapshot import (
    Deed,
    Geometry,
    Motion,
    encode_snapshots,
    lying_at,
    soldier_state,
    step_between,
)
from hd2server.session.walking import ASIDE, Doorway, Gait, Stretch, Walk, angle_between, speed
from hd2server.session.world import Door, World

# The part of the health that is left for ``coopdifficulty`` 1 and 2; 3 and 4 leave all of it.
_HEALTH = {1: 0.7, 2: 0.85}
_REACTIONS = {1: 0.9, 2: 0.95, 3: 1.0}  # [CONFIRMED: static, 0x5B6FC0] The same for these.
_SHOOTING = {1: 0.7, 2: 0.85, 3: 1.0}  # [CONFIRMED: static, 0x5B6FC0] With 4 everybody has 100.
# [CONFIRMED: experiment] About how many degrees between the way and the direction that was told last
# are left as they are: up to here only the velocity tells of a bend, and even the whole place
# repeats the old direction.
_STRAIGHT_ON = 45.0
_PLACE_INTERVAL = 20  # States between two with the place; local policy, about once a second.
_STANCES = {
    "human_setmode_stand": STANDING,
    "human_setmode_crouch": CROUCHING,
    "human_setmode_lie": LYING,
}

_LONGEST_TEXT = 63  # Local policy; the missions have at most 16 characters.
_GAITS = {
    "human_setmode_silence": Gait.SILENT,
    "human_setmode_walk": Gait.WALK,
    "human_setmode_guard": Gait.GUARD,
    "human_setmode_run": Gait.RUN,
}
_THERE = 0.1  # Metres from a place that are no way any more; local policy.
# [CONFIRMED: experiment on Burgundy3, 2026-12-28, ten doors] How far from a closed door somebody stops,
# and how long it takes until that opens.
_BEFORE_DOOR, _HAND_ON_DOOR = 0.6, 0.55
# How long after that and how far somebody steps back from a leaf that opens to his side.
_BEFORE_STEP, _STEP_BACK = 0.5, 0.55
_NEAR_BY = 2.0  # Metres in which he looks for others; local policy.
_CLOSES = 0.3  # Metres a second; who goes along with him is not in his way; local policy.
# Seconds that one of two stood when they met on one line [CONFIRMED: experiment on Burgundy3, once];
# that he does so for one who goes the same way is a [HYPOTHESIS].
_LETS_AHEAD = 0.5
_LONGEST_WAY = 1.0  # Seconds of walking at once when the server stood still; local policy.


class Temper(Enum):
    """How a soldier fights by himself, as scripts name it; without that it is the second one."""

    AGGRESSIVE = "human_setaimode_aggressive"
    DEFENSIVE = "human_setaimode_defensive"
    ZOMBIE = "human_setaimode_zombie"


_TEMPERS = {temper.value: temper for temper in Temper}


def _single(number: float) -> float:
    (rounded,) = unpack("<f", pack("<f", number))
    return float(rounded)


@dataclass(slots=True, eq=False)
class MapBody(Body):
    """A soldier of the map; the number is that of the thing."""

    _: KW_ONLY
    post: Stationed
    is_hidden: bool = False
    was_woken: bool = False
    mode: Gait = Gait.WALK  # What its script says [CONFIRMED: static, 0x5B3530; experiment],
    gait: Gait = Gait.RUN  # and what the clients are told: that comes with the first walk.
    walk: Walk | None = None
    face: str = ""  # Only who joins later is told.
    animation: tuple[str, int] = ("", 0)  # One that goes on.
    sight: float = 0.0  # Metres, and so is
    hearing: float = 0.0
    shooting: float = 0.0  # Per cent.
    reactions: int = 0  # What he bears in a fight.
    temper: Temper = Temper.DEFENSIVE
    deeds: list[Deed] = field(default_factory=list)  # Since the last state.
    ignores: int = 0  # The types of alarm that its script does not want.
    has_senses: bool = True  # Its script switches them, also of one who is hidden.
    alarm: int = 0  # The type of the last one.
    is_raised: bool = False  # His weapon.
    alarmed_by: tuple[Body, Vector] | None = None  # Whoever it was, and where.
    is_alarmed: bool = False  # Then nothing more alarms it until its script says so.
    told: Vector | None = None  # Where the clients see it; ``None``: tell them the whole place.

    def motion(self, geometry: Geometry) -> Motion | None:
        """Return what the next state tells of its way, and remember that it was told."""
        x, z = self.velocity
        velocity = (x, 0.0, z)
        if self.told is not None:
            if not x and not z:
                return None
            if (step := step_between(self.told, self.position)) is not None:
                self.told = step[1]
                return Motion(velocity, step[0])
        self.told = geometry.position(*geometry.nearest(self.position))
        return Motion(velocity, place=(geometry, self.position, self.yaw), pitch=self.pitch)

    @property
    def velocity(self) -> tuple[float, float]:
        if self.walk is None:
            return 0.0, 0.0
        return self.walk.velocity(self.position, self.yaw, speed(self.gait, self.stance))

    @property
    def side(self) -> int:
        return self.post.soldier.side

    @classmethod
    def at(cls, post: Stationed, difficulty: int) -> MapBody:
        soldier = post.soldier
        health = soldier.health
        # A 32-bit factor, as in the original. The two with a number in a recording kept all.
        if difficulty in _HEALTH and soldier.soldier == NO_NUMBER:
            health = int(health * _single(_HEALTH[difficulty]))
        return cls(
            soldier.entity,
            post=post,
            items={thing.object: thing.item for thing in soldier.items},
            worn={t.place: t.object for t in soldier.items if t.place in FIXED_PLACES},
            packed=frozenset(t.object for t in soldier.items if t.place == IN_BACKPACK),
            position=post.position,
            yaw=post.yaw,
            health=health,
            face=soldier.face,
            sight=post.sight,
            hearing=post.hearing,
            shooting=min(100, post.shooting) * _SHOOTING[difficulty] if difficulty < 4 else 100,
            reactions=int(post.reactions * _REACTIONS[difficulty]) if difficulty < 4 else 100,
        )


class Openable(Protocol):
    """The doors, for who walks."""  # Not ``Doors`` itself, which needs the whole fight.

    def is_in_the_way(self, entity: int) -> bool:
        """Tell whether a door is not open yet, or not any more."""

    def is_moving(self, entity: int) -> bool: ...

    def move(self, entity: int, *, opening: bool, by_soldier: bool = False) -> bool: ...


def _places_at_doors(
    points: SpawnPoints,
) -> Iterator[tuple[tuple[int, int], tuple[Vector, Doorway]]]:
    """Yield where to stop before each door on the way from one point to the next."""
    leaves = {door.owner: door for door in points.doors}
    doors = {thing.entity: thing for thing in points.world.things if isinstance(thing, Door)}
    ways = points.ways
    for (a, b), name in ways.doors.items():
        entity = points.entities.get(name)
        if entity is None or (leaf := leaves.get(name)) is None:
            continue
        start, end = ways.points[a], ways.points[b]
        x, z = end[0] - start[0], end[2] - start[2]
        whole = hypot(x, z)
        if not whole:
            continue
        middle = leaf.middle
        ahead = ((middle[0] - start[0]) * x + (middle[2] - start[2]) * z) / whole
        part = min(max(ahead - _BEFORE_DOOR, 0.0) / whole, 1.0)
        place = _between(start, end, part)
        back = None
        door = doors.get(entity)
        if door is not None and leaf.opens_to(place, door.axis):
            # Also past the first point, as recorded: there is room, since the leaf needs it.
            step = _STEP_BACK / whole
            back = (place[0] - x * step, place[1], place[2] - z * step)
        yield (a, b), (place, Doorway(entity, back))


def _between(start: Vector, end: Vector, part: float) -> Vector:
    x, y, z = (a + (b - a) * part for a, b in zip(start, end, strict=True))
    return x, y, z


def _check_text(text: str) -> None:
    """Stop the script that has it, and not the game when the text is sent."""
    if "\0" in text or len(text) > _LONGEST_TEXT:
        raise ValueError("a text of a script that no message can hold")


def _is_there_first(body: MapBody, other: MapBody) -> bool:
    """Tell whether both walk to the same place and the other one is nearer to it."""
    if not (body.walk and body.walk.route and other.walk and other.walk.route):
        return False
    (x, _, z), (its_x, _, its_z) = body.walk.route[-1][0], other.walk.route[-1][0]
    if hypot(its_x - x, its_z - z) >= ASIDE:
        return False
    mine, his = (hypot(one.position[0] - x, one.position[2] - z) for one in (body, other))
    return (his, other.number) < (mine, body.number)


def _in_the_way(body: MapBody, awake: list[MapBody]) -> tuple[list[Vector], list[Vector]]:
    """Return the places of those near him whom he comes nearer to: who stand, and who walk.

    Whoever will take his place before him counts as one who stands.
    """
    assert body.walk is not None
    x, _, z = body.position
    mine = body.velocity
    found: tuple[list[Vector], list[Vector]] = ([], [])
    for other in awake:
        a, b = other.position[0] - x, other.position[2] - z
        if other is body or abs(a) > _NEAR_BY or abs(b) > _NEAR_BY or other.seat is not None:
            continue
        its = other.velocity
        if (mine[0] - its[0]) * a + (mine[1] - its[1]) * b > _CLOSES * hypot(a, b):
            walks = other.walk is not None and not _is_there_first(body, other)
            found[walks].append(other.position)
    return found


def _lets_ahead(body: MapBody, other: MapBody) -> bool:
    """Tell whether somebody waits for one who goes beside him, so that they do not come together."""
    a, _, b = (there - here for there, here in zip(other.position, body.position, strict=True))
    if (
        other is body
        or hypot(a, b) >= ASIDE
        or abs(other.position[1] - body.position[1]) > _NEAR_BY
    ):
        return False
    mine, its = body.velocity, other.velocity
    if mine[0] * its[0] + mine[1] * its[1] <= 0:
        return False  # He stands, or comes the other way.
    if hypot(*mine) > hypot(*its) + _CLOSES:
        return False  # Whoever is faster goes past.
    is_ahead, am_ahead = mine[0] * a + mine[1] * b > 0, its[0] * a + its[1] * b < 0
    return is_ahead and (not am_ahead or body.number > other.number)


class Troops:
    """All soldiers of the map."""

    def __init__(self, peers: Mapping[int, Peer], broadcast: Callable[[bytes], None]) -> None:
        self._peers = peers  # The host's own, by connection number.
        self._broadcast = broadcast
        self._points: SpawnPoints | None = None
        self._doors: dict[tuple[int, int], tuple[Vector, Doorway]] = (
            {}
        )  # On the way between two points.
        self.bodies: dict[int, MapBody] = {}  # By entity.
        self._by_name: dict[str, MapBody] = {}
        self._news: dict[int, bool] = {}  # Who was hidden or shown in this pass.
        self._played: list[tuple[int, Animation]] = []  # In this pass.
        self._states = 0
        self._walked_at: float | None = None
        self.difficulty = 3

    def set_difficulty(self, number: int) -> None:
        """Take ``coopdifficulty``, 1 to 4; it counts from the next beginning of the map on."""
        self.difficulty = number

    def set_points(self, points: SpawnPoints | None) -> None:
        self._points = points
        self._doors = {} if points is None else dict(_places_at_doors(points))
        self.clear()

    def clear(self) -> None:
        """Put everybody back for a new round."""
        points = self._points
        posts = () if points is None else points.posts
        self.bodies = {post.soldier.entity: MapBody.at(post, self.difficulty) for post in posts}
        self._by_name = {body.post.name: body for body in self.bodies.values()}
        self._news.clear()
        self._played.clear()
        self._walked_at = None

    def equipment(self) -> bytes | None:
        """Give everybody the things of the files again, for clients who begin the map again."""
        soldiers = [body.post.soldier for body in self.bodies.values()]
        return messages.new_equipment(soldiers) if soldiers else None

    def awake(self) -> list[MapBody]:
        """Return who can be seen and hit."""
        return [body for body in self.bodies.values() if body.health and not body.is_hidden]

    def alert(self) -> list[MapBody]:
        """Return who sees and hears [CONFIRMED: experiment on Burgundy3], hidden or not."""
        return [body for body in self.bodies.values() if body.health and body.has_senses]

    def tell(self) -> None:
        """Tell everybody who was hidden or shown in this pass of the scripts, and who plays what."""
        if self._news:
            self._broadcast(messages.hidden(self._news))
            self._news.clear()
        if self._played:
            played, self._played = self._played, []
            self._broadcast(messages.animations(played))

    def states(self) -> bytes | None:
        """Return the states of everybody who can be seen."""
        awake = self.awake()
        if not awake or self._points is None:
            return None
        self._states += 1
        geometry = self._points.geometry
        if self._states % _PLACE_INTERVAL == 1:
            for body in awake:
                body.told = None
        told = [
            (
                body.number,
                *soldier_state(body.stance, body.gait, body.motion(geometry), body.deeds),
            )
            for body in awake
        ]
        for body in awake:
            body.deeds.clear()
        return encode_snapshots(told)

    def now(self, world: World) -> World:
        """Return the world for somebody who joins, with the soldiers as they are."""
        if not self.bodies or self._points is None:
            return world
        geometry = self._points.geometry
        things = []
        for thing in world.things:
            if isinstance(thing, MapSoldier):
                body = self.bodies[thing.entity]
                thing = replace(  # noqa: PLW2901
                    thing,
                    health=body.health,
                    items=tuple(
                        Carried(body.place_of(number) or 0, number, item)
                        for number, item in body.items.items()
                    ),
                    is_hidden=body.is_hidden,
                    was_woken=body.was_woken,
                    face=body.face,
                    animation=body.animation,
                    body=None if body.health else lying_at(geometry, body.position),
                    seat=body.seat if body.health else None,
                )
            things.append(thing)
        return replace(world, things=tuple(things))

    # --- Looks -------------------------------------------------------------

    def play(self, name: str, animation: Animation) -> None:
        """[CONFIRMED: static, 0x59B190] Only one that goes on is kept for who joins later."""
        _check_text(animation.name)
        if (body := self._by_name.get(name)) is not None and body.health:
            kept = bool(animation.name) and animation.goes_on
            body.animation = (animation.name, animation.times[1]) if kept else ("", 0)
            self._played.append((body.number, animation))

    def set_face(self, name: str, texture: str) -> None:
        """No client is told at once [CONFIRMED: experiment, nine missions]."""
        _check_text(texture)
        if (body := self._by_name.get(name)) is not None:
            body.face = texture

    # --- Walking -----------------------------------------------------------

    def walk(
        self,
        now: float,
        doors: Openable | None = None,
        is_open: Callable[[Vector, Vector], bool] = lambda _start, _end: True,
    ) -> list[tuple[str, Walk]]:
        """Let everybody go on their way; return who has come to its end, and which way it was."""
        seconds = 0.0 if self._walked_at is None else min(now - self._walked_at, _LONGEST_WAY)
        self._walked_at = now
        arrived = []
        awake = self.awake()
        for body in awake:
            if (walk := body.walk) is None:
                continue
            walk.aside = None
            if walk.waits <= 0 and walk.door is None:
                standing, walkers = _in_the_way(body, awake)
                walk.make_way(body.position, standing, partial(is_open, body.position), walkers)
                if walk.route and any(_lets_ahead(body, other) for other in awake):
                    walk.waits, body.told = _LETS_AHEAD, None
            before = walk.door, walk.back
            body.position = walk.go(body.position, speed(body.gait, body.stance), seconds)
            if walk.door is not None and walk.waits <= 0:
                self._at_door(walk, walk.door.entity, doors)
            if before != (walk.door, walk.back):
                body.told = None  # Where he stops and goes on.
            if not walk.route:
                body.walk = body.told = None
                arrived.append((body.post.name, walk))
            else:
                heading = walk.heading(body.position, body.yaw)
                if angle_between(heading, body.yaw) > _STRAIGHT_ON:
                    body.yaw, body.told = heading, None
        return arrived

    def _at_door(self, walk: Walk, door: int, doors: Openable | None) -> None:
        """Let somebody open the door that he stands at, locked or not, and wait until it is open.

        [CONFIRMED: experiment on Burgundy3] Nobody hears of the hand, only of the door. He steps back
        from a leaf that opens to his side. That who fights does the same is a [HYPOTHESIS].
        """
        if doors is None or not doors.is_in_the_way(door):
            walk.door, walk.opens, walk.back = None, False, None
        elif walk.back is not None:
            return
        elif doors.is_moving(door):
            walk.waits = PASS
        elif not walk.opens:
            walk.opens, walk.waits = True, _HAND_ON_DOOR
        else:
            walk.opens, walk.waits = False, PASS
            if walk.door is not None and walk.door.back is not None:
                walk.back, walk.waits = walk.door.back, _BEFORE_STEP
            doors.move(door, opening=True, by_soldier=True)

    def send(self, name: str, end: int) -> Walk | None:
        """Send a soldier to a point; ``None`` if it is there or no way leads there."""
        body, points = self._by_name.get(name), self._points
        if body is None or points is None or not body.health:
            return None
        # From where it stands straight to the second point, so that nobody goes back.
        self._set_out(body, self._route(body, end)[1:], body.mode)
        return body.walk

    def lead(self, body: MapBody, place: Vector, gait: Gait, *, to_the_place: bool) -> bool:
        """Send a soldier who fights to the point nearest to a place; tell whether he goes.

        He can go on to the place itself. Without a way he stays [UNKNOWN what the original does]: a
        straight line would lead through walls.
        """
        end = None if self._points is None else self._points.ways.nearest(place)
        way = [] if end is None else self._route(body, end)
        route = way[1:]
        if way and to_the_place and dist(body.position, place) > _THERE:
            route.append((place, 0.0))
        self._set_out(body, route, gait)
        return body.walk is not None

    def _route(self, body: MapBody, end: int) -> list[Stretch]:
        assert self._points is not None
        ways = self._points.ways
        start = ways.nearest(body.position)
        way = () if start is None else ways.between(start, end)
        route: list[Stretch] = []
        for point, following in zip_longest(way, way[1:]):
            route.append((ways.points[point], ways.radii[point]))
            if following is not None and (door := self._doors.get((point, following))) is not None:
                route.append((door[0], 0.0, door[1]))
        return route

    def _set_out(self, body: MapBody, route: list[Stretch], gait: Gait) -> None:
        before, body.walk = body.walk, None
        if route:
            body.gait = gait
            body.walk = Walk.begin(body.position, body.yaw, route, gait, body.stance)
            if before is not None:
                body.walk.keep_door(before)
            body.yaw, body.told = body.walk.heading(body.position, body.yaw), None

    def turn(self, name: str, there: Vector | None) -> None:
        """Let a soldier who stands look at a place."""
        body = self._by_name.get(name)
        if body is not None and there is not None and body.walk is None and body.health:
            x, z = there[0] - body.position[0], there[2] - body.position[2]
            body.yaw, body.told = atan2(z, x), None

    # -----------------------------------------------------------------------

    def do(self, name: str, call: str, first: Value) -> None:
        """Do what the script of a soldier says about it."""
        if call == "human_suspend":
            self._hide(name, bool(first))
        elif (body := self._by_name.get(name)) is None:
            return
        elif call in _STANCES:
            body.stance = _STANCES[call]
        elif call in _TEMPERS:
            body.temper = _TEMPERS[call]
        elif call in _GAITS:
            body.mode = _GAITS[call]
        elif call == "human_stop":
            body.walk = body.told = None
        elif call == "human_setevents":
            body.has_senses = bool(first)  # [CONFIRMED: static, 0x4444D3, 0x598D30, 0x598D60]

    def named(self, name: str) -> MapBody | None:
        """Return the soldier with this name, if it lives."""
        body = self._by_name.get(name)
        return body if body is not None and body.health else None

    def _hide(self, name: str, is_hidden: bool) -> None:
        body = self._by_name.get(name)
        if body is None or not body.health or body.is_hidden == is_hidden:
            return
        body.is_hidden, body.told = is_hidden, None
        body.has_senses = not is_hidden  # [CONFIRMED: static, 0x5993A0]
        body.was_woken |= not is_hidden
        body.deeds.clear()
        self._news[body.number] = is_hidden
