"""Grenades and mines: where they go off and what that costs whom.

A client reports only the throw; every program works out the flight on its own, and the server
decides about the damage. Evidence: docs/reference/session-transport-31568.md, "Explosions".

* The damage follows the program and was read, with all distances, from the running original
  server [CONFIRMED: static, experiment]. It works with *squares* of distances to a box around
  the player that also holds the weapon, and stretches the radius to the farthest one, who loses
  nothing.
* The free flight is exact [CONFIRMED: experiment]. After the first touch of the ground the
  original moves a rigid body with some chance in it; here that is a point that slides and slows
  down, fitted to its recorded ways.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import cos, floor, hypot, sin
from time import monotonic
from typing import Protocol

from hd2server.gamefiles.game_map import GameMap, Surface
from hd2server.gamefiles.map_bombs import ANIMATION, MapBomb, Part
from hd2server.gamefiles.obstacles import BARREL
from hd2server.session.snapshot import Vector


@dataclass(frozen=True, slots=True)
class Explosive:
    power: float
    radius: float
    fuse: float | None = None  # Seconds from the throw; None: goes off when it touches something.
    to_people: float = 1.0  # Share of the power.
    # Of a shell: metres a second, and the power with which it goes through things.
    speed: float = 0.0
    passes: float = 0.0


# By item number, from ``TABLES\\items.sav``.
GRENADES = {
    60: Explosive(1500, 5),  # No. 69
    61: Explosive(1999, 10, 3.5),  # Stielhandgranate 39
    62: Explosive(1999, 10, 4.0),  # No. 36
    63: Explosive(1500, 5),  # Type 97
}
# What cannons fire goes off where it hits [CONFIRMED: experiment]: Flak 38 and the Tiger's KwK 40.
# People lose half as much as things on the map.
SHELLS = {
    209: Explosive(1400, 5, to_people=0.5, speed=800, passes=450),
    213: Explosive(4000, 5.5, to_people=0.5, speed=250, passes=99),
}
# Players set off the first one and only the wheels of cars the second [CONFIRMED: static, experiment].
MINES = {70: Explosive(2500, 5), 71: Explosive(25000, 8)}
PLAYER_MINE, CAR_MINE = 70, 71

# A mine lies in front of the player and goes off under anybody who walks there but the owner.
MINE_LAID_AFTER, MINE_ARMED_AFTER = 2.0, 2.0  # Seconds.
MINE_REACH = 0.65
_MINE_LIES_AT = 0.8, 0.18  # Metres ahead and to the side; the same in three recordings.
MINE_CENTRE = 0.2  # Metres above the mine; where one goes off:
_MINE_BLASTS = {PLAYER_MINE: 0.33, CAR_MINE: 0.2}

THROW_STEP = 0.1  # Seconds, the original server's.
FULL_STRENGTH = 15
_SPEED, _LEAST_SPEED = 18.0, 5.0  # Metres per second.
_GRAVITY = 9.8
LEAVES_THROWER_AFTER = 0.2  # Seconds in which a grenade without a fuse passes its thrower.
_ABOVE_SURFACE = 0.2  # Where a grenade without a fuse goes off. It does not reach a wall:
_FLIGHT_STEPS = 6  # the last of these steps of a tenth of a second before it counts.
_MAX_FLIGHT = 20.0  # Seconds; local policy for one that leaves the map.
# Fitted to 18 recorded ways on level ground: the share of the speed along the ground that is left
# after the landing, less the steeper it is.
_KEPT_ON_LANDING, _LOST_BY_STEEPNESS = 0.72, 0.23
_SLOWING = 3.2  # Metres per second, each second.
_RESTS_ABOVE = 0.03
_LEVEL = 0.5  # Height of the normal from which a surface counts as ground.
_FOLLOWS_GROUND = 0.3  # Metres down.

# The box around a standing player and the item in the hands, as read from the original server:
# lowest and highest values to the side, up and ahead, in metres from the middle of the body.
type _Bounds = tuple[tuple[float, float, float], tuple[float, float, float]]
_BODY: _Bounds = ((-0.36, -0.9, -0.27), (0.34, 0.93, 0.34))
_WITH_ITEM: dict[int, _Bounds] = {
    0: ((-0.36, -0.9, -0.3), (0.65, 0.93, 0.55)),
    1: ((-0.36, -0.9, -0.32), (0.65, 0.98, 0.6)),
    2: ((-0.36, -0.9, -0.3), (0.68, 0.93, 0.56)),
    3: ((-0.36, -0.9, -0.29), (0.62, 0.93, 0.51)),
    4: ((-2.27, -1.41, -1.62), (1.85, 2.05, 2.51)),
    5: ((-0.36, -0.9, -0.3), (0.64, 0.93, 0.53)),
    6: ((-2.48, -1.59, -1.79), (2.03, 2.19, 2.72)),
    7: ((-1.49, -0.9, -1.08), (1.41, 1.56, 1.82)),
    8: ((-2.29, -1.43, -1.7), (1.95, 2.13, 2.55)),
    10: ((-2.24, -1.36, -1.56), (1.8, 2.02, 2.48)),
    11: ((-2.39, -1.51, -1.77), (2.02, 2.19, 2.64)),
    12: ((-2.43, -1.56, -1.76), (2.0, 2.16, 2.68)),
    13: ((-2.2, -1.36, -1.56), (1.8, 2.0, 2.44)),
    14: ((-2.38, -1.52, -1.72), (1.97, 2.12, 2.63)),
    15: ((-2.34, -1.59, -1.79), (1.93, 2.26, 2.71)),
    16: ((-2.5, -1.61, -1.81), (2.05, 2.2, 2.74)),
    17: ((-2.48, -1.59, -1.79), (2.03, 2.19, 2.72)),
    18: ((-1.57, -1.02, -1.01), (1.31, 1.55, 1.79)),
    19: ((-2.49, -1.61, -1.76), (1.89, 2.28, 2.5)),
    20: ((-1.93, -1.25, -1.36), (1.58, 1.88, 2.05)),
    21: ((-2.09, -1.38, -1.52), (1.69, 1.98, 2.15)),
    22: ((-1.29, -0.91, -1.06), (1.16, 1.41, 1.46)),
    23: ((-3.06, -1.99, -2.33), (2.56, 2.74, 3.29)),
    24: ((-2.13, -1.43, -1.53), (1.74, 2.01, 2.23)),
    25: ((-1.97, -1.3, -1.43), (1.67, 1.94, 2.1)),
    26: ((-2.97, -1.97, -2.24), (2.47, 2.63, 3.21)),
    28: ((-3.97, -2.75, -2.85), (2.83, 3.31, 3.75)),
    29: ((-2.53, -1.63, -1.8), (1.92, 2.33, 2.54)),
    31: ((-2.55, -1.76, -1.8), (1.94, 2.24, 2.58)),
    71: ((-0.36, -0.9, -0.34), (0.66, 0.95, 0.55)),
}
_MIDDLE = 0.88  # Height of the middle.
_TWIST = 0.08  # Radians between the look and the body; 0.04 to 0.1 was measured.
_BODY_RADIUS = 0.35
_SEEN_AT = (0.15, 0.9, 1.4)  # Heights of the body that a clear line may reach.
_SHORT = 0.05  # Such a line ends this many metres before the explosion [CONFIRMED: static].
# Seconds between the end of a thing on the map and its own explosion [CONFIRMED: experiment].
_TANK_DELAY, _BARREL_DELAY = 0.3, 0.2


def distance_squared(place: Vector, feet: Vector, yaw: float, item: int | None) -> float:
    """Return the squared distance from a place to the box around a player."""
    x, y, z = (a - b for a, b in zip(place, feet, strict=True))
    ahead, aside = cos(yaw - _TWIST), sin(yaw - _TWIST)
    inside = (x * aside - z * ahead, y - _MIDDLE, x * ahead + z * aside)
    low, high = _BODY if item is None else _WITH_ITEM.get(item, _BODY)
    return sum(
        max(0.0, least - value, value - most) ** 2
        for least, value, most in zip(low, inside, high, strict=True)
    )


def damages(what: Explosive, squares: Sequence[float], others: Iterable[float] = ()) -> list[float]:
    """Return what everybody within the radius loses, from the squared distances.

    ``others`` are the squares of the things on the map; they stretch the radius too.
    """
    reach = max((what.radius, *squares, *others))
    return [what.power * (1 - square / reach) for square in squares]


def is_within(place: Vector, feet: Vector, radius: float) -> bool:
    """Tell whether an explosion reaches the body itself, without the weapon."""
    x, y, z = (a - b for a, b in zip(place, feet, strict=True))
    up = max(0.0, _BODY[0][1] - y + _MIDDLE, y - _MIDDLE - _BODY[1][1])
    return hypot(max(0.0, hypot(x, z) - _BODY_RADIUS), up) <= radius


def mine_place(walls: GameMap | None, feet: Vector, yaw: float) -> tuple[Vector, Vector]:
    """Return where a player who looks that way lays a mine, and the slope of the ground."""
    ahead, aside = _MINE_LIES_AT
    x = feet[0] + ahead * cos(yaw) - aside * sin(yaw)
    z = feet[2] + ahead * sin(yaw) + aside * cos(yaw)
    top = (x, feet[1] + 1.0, z)
    ground = walls.first_surface(top, (0.0, -1.0, 0.0), 2.0) if walls else None
    if ground is None:
        return (x, feet[1], z), (0.0, 1.0, 0.0)
    return (x, top[1] - ground.distance, z), ground.normal


def is_open(walls: GameMap | None, place: Vector, feet: Vector) -> bool:
    """Tell whether nothing stands between an explosion and some part of a player."""
    if walls is None:
        return True
    x, y, z = feet
    return any(is_clear(walls, (x, y + height, z), place, _SHORT) for height in _SEEN_AT)


def is_clear(walls: GameMap, start: Vector, place: Vector, short: float = 0.0) -> bool:
    """Tell whether nothing stands between a thing and an explosion.

    [CONFIRMED: static, experiment] The line runs from the thing to the explosion, not the other way: a wall
    with one side stops it only from the front. How much power the wall takes does not matter.
    """
    way = (place[0] - start[0], place[1] - start[1], place[2] - start[2])
    length = hypot(*way)
    if length <= max(short, 1e-6):
        return True
    direction = (way[0] / length, way[1] / length, way[2] / length)
    return not walls.power_lost(start, direction, length - short)


@dataclass(slots=True)
class Target:
    """A thing on the map that explodes when explosions have destroyed it.

    [CONFIRMED: static, experiment] An explosion hurts it once, by its nearest part that has a clear line;
    it is destroyed when it has lost *more* than its health, a barrel when it has none left
    (0x5C8120, 0x630D50). Bullets hurt it too.
    """

    bomb: MapBomb
    lost: float = 0.0
    removed_at: float | None = None  # When everybody was told that it is destroyed.

    @property
    def is_gone(self) -> bool:
        lost, health = self.lost, self.bomb.health
        is_empty = lost == health and self.bomb.kind == BARREL
        return self.removed_at is not None or lost > health or is_empty

    @property
    def is_wreck(self) -> bool:
        """Whether its pieces lie still; until then neither it nor they are there."""
        return (
            self.removed_at is not None and monotonic() >= self.removed_at + self.bomb.wreck.after
        )

    @property
    def body(self) -> GameMap | None:
        """What grenades meet."""
        if self.is_gone:
            return self.bomb.wreck.body if self.is_wreck else None
        return self.bomb.body

    @property
    def explosive(self) -> Explosive:
        return Explosive(self.bomb.power, self.bomb.radius)

    @property
    def is_announced(self) -> bool:
        """Whether the server tells the clients that it is gone; barrels are left to them."""
        return self.bomb.kind == ANIMATION

    @property
    def delay(self) -> float:
        return _TANK_DELAY if self.bomb.kind == ANIMATION else _BARREL_DELAY

    def near(self, place: Vector, radius: float) -> list[tuple[float, Part]]:
        """Return its parts within the radius, or those of its wreck, with their squared distances.

        [CONFIRMED: experiment] Each part counts for itself; a wreck only widens the reach.
        """
        parts = self.bomb.parts
        if self.is_gone:
            parts = self.bomb.wreck.parts if self.is_wreck else ()
        return [
            (part.distance_squared(place), part) for part in parts if part.is_near(place, radius)
        ]

    def nearest(
        self, walls: GameMap | None, place: Vector, near: Sequence[tuple[float, Part]]
    ) -> tuple[float, float] | None:
        return nearest(walls, place, near)


def nearest(
    walls: GameMap | None, place: Vector, near: Sequence[tuple[float, Part]]
) -> tuple[float, float] | None:
    """Return the smallest square of a part with nothing in between, and the armour of the part.

    Other things do not count as something in between [CONFIRMED: experiment].
    """
    for square, part in sorted(near, key=lambda found: found[0]):
        if walls is None or is_clear(walls, part.origin, place):
            return square, part.armour
    return None


@dataclass(slots=True)
class Mine:
    number: int
    owner: int
    item: int
    position: Vector
    normal: Vector  # Of the ground.
    armed_at: float

    def is_touched(self, feet: Vector) -> bool:
        x, y, z = self.position
        return hypot(feet[0] - x, feet[1] - y - MINE_CENTRE, feet[2] - z) <= MINE_REACH

    @property
    def blast(self) -> Vector:
        x, y, z = self.position
        return x, y + _MINE_BLASTS[self.item], z


class Surfaces(Protocol):
    def first_surface(self, origin: Vector, direction: Vector, length: float) -> Surface | None: ...


@dataclass(slots=True)
class Grenade:
    """A thrown grenade, moved in steps."""

    explosive: Explosive
    position: Vector
    velocity: Vector
    age: float = 0.0
    lies: bool = False

    @classmethod
    def thrown(
        cls, explosive: Explosive, muzzle: Vector, direction: Vector, strength: int
    ) -> Grenade:
        speed = max(_LEAST_SPEED, _SPEED * strength / FULL_STRENGTH)
        x, y, z = direction
        return cls(explosive, muzzle, (x * speed, y * speed, z * speed))

    def way(self, seconds: float) -> tuple[Vector, float]:
        """Return the direction and the length of the next step."""
        x, y, z = self.velocity
        if not self.lies:
            y -= _GRAVITY * seconds / 2
        length = hypot(x, y, z)
        if length < 1e-9:
            return (0.0, -1.0, 0.0), 0.0
        return (x / length, y / length, z / length), length * seconds

    def advance(self, walls: Surfaces | None, seconds: float = THROW_STEP) -> bool:
        """Move on; return True when it goes off, at ``position``."""
        fuse = self.explosive.fuse
        if fuse is not None:
            seconds = min(seconds, fuse - self.age)
        self.age += seconds
        direction, length = self.way(seconds)
        surface = walls.first_surface(self.position, direction, length) if walls else None
        if fuse is None:
            if surface is not None:
                if surface.normal[1] >= _LEVEL:
                    self.go(direction, surface.distance)
                    self.go(surface.normal, _ABOVE_SURFACE)
                else:
                    steps = floor(_FLIGHT_STEPS * surface.distance / length)
                    self.go(direction, length * steps / _FLIGHT_STEPS)
                    self.go((0.0, 1.0, 0.0), _ABOVE_SURFACE)
            else:
                self.go(direction, length)
                self._fall(seconds)
            return surface is not None
        self.go(direction, length if surface is None else surface.distance)
        if surface is not None:
            self._meet(surface)
        elif self.lies:
            self._slide(walls, seconds)
        else:
            self._fall(seconds)
        return self.age >= fuse - 1e-9

    @property
    def is_lost(self) -> bool:
        return self.age > _MAX_FLIGHT

    def go(self, direction: Vector, length: float) -> None:
        x, y, z = (p + length * d for p, d in zip(self.position, direction, strict=True))
        self.position = (x, y, z)

    def _fall(self, seconds: float) -> None:
        x, y, z = self.velocity
        self.velocity = (x, y - _GRAVITY * seconds, z)

    def _meet(self, surface: Surface) -> None:
        """Lose the speed into a surface; the ground also takes some of the rest."""
        into = sum(v * n for v, n in zip(self.velocity, surface.normal, strict=True))
        lands = surface.normal[1] >= _LEVEL
        x, y, z = (v - into * n for v, n in zip(self.velocity, surface.normal, strict=True))
        if lands and not self.lies:
            along = hypot(x, y, z)
            kept = max(0.0, _KEPT_ON_LANDING - _LOST_BY_STEEPNESS * -into / along) if along else 0
            x, y, z = x * kept, y * kept, z * kept
        self.velocity = (x, y, z)
        self.lies = self.lies or lands
        self.go(surface.normal, _RESTS_ABOVE)

    def _slide(self, walls: Surfaces | None, seconds: float) -> None:
        below = _RESTS_ABOVE + _FOLLOWS_GROUND
        ground = walls.first_surface(self.position, (0.0, -1.0, 0.0), below) if walls else None
        if ground is None:
            self.lies = False  # Over an edge.
            return
        self.go((0.0, -1.0, 0.0), ground.distance - _RESTS_ABOVE)
        speed = hypot(*self.velocity)
        left = max(0.0, speed - _SLOWING * seconds) / speed if speed else 0.0
        x, y, z = self.velocity
        self.velocity = (x * left, y * left, z * left)
