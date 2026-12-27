"""Shots: which part of whom they hit, and how much health that costs.

A client reports only the ray of its shot; the server decides. All numbers were measured on the
original server with scripted clients (docs/reference/session-transport-31568.md, "Hits"):

* damage = power, less ``falloff`` for every metre beyond ``reach``, times the factor of the
  part of the body. The three numbers per weapon were read from the running original server and
  agree with the shots of the four weapons that were fired there;
* a helmet stopped 31 of 46 shots at the head and is lost by that;
* a knife takes its whole power within 1.2 m, the program's number; a helmet is lost but does
  not help.

The body is the one of the game's files (``gamefiles/figures.py``): boxes that follow the stance and what is in
the hands. Without the files, and for who sits in a way that was not recorded, upright cylinders stand for it,
fitted to the points that were hit and missed. ``game_map`` tells what a shot loses in walls.

The numbers of the weapons and materials are the game's own: ``TABLES\\items.sav`` holds the name,
the power, the reach and the falloff of every item. The names below are from there.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import cos, hypot, sin, sqrt
from struct import Struct
from typing import NamedTuple

from hd2server.gamefiles.figures import CROUCHING, HELMET, LYING, STANDING, Figures
from hd2server.session.snapshot import Shot, Vector

HELMET_CHANCE = 0.7  # [CONFIRMED: static] That a helmet stops a shot.
# The class of pistols in `items.sav` [CONFIRMED: game files]. They do not fit on the shoulder.
PISTOLS = frozenset({0, 1, 2, 3, 5, 260, 261})
KNIVES = {56: 500, 57: 500}  # Power by item number: the German and the British one.
STAB_REACH = 1.2  # Metres [CONFIRMED: static].
_HELMET_FACTOR, _HELMET_ABSORBS = 0.2, 30
_MAX_DISTANCE = 1000.0  # Metres; far beyond the point where every weapon's damage is zero.
_FLOAT = Struct("<f")
# Metres between a shooter and the muzzle: the weapon's height and length, and what the last
# known position may be behind.
MAX_MUZZLE_DISTANCE = 4.0


@dataclass(frozen=True, slots=True)
class Weapon:
    power: float
    reach: float  # Metres without loss.
    falloff: float  # Loss per metre after that.

    def damage(self, distance: float) -> float:
        return max(0.0, self.power - self.falloff * max(0.0, distance - self.reach))


# By item number: the firearms that fit into a soldier's hands, with the numbers of the base game. Those of
# the game that is played come first (``arms.py``).
WEAPONS = {
    0: Weapon(300, 15, 14),  # Parabellum P08
    1: Weapon(216, 15, 8),  # Enfield .38
    2: Weapon(280, 15, 12),  # Colt 1911
    3: Weapon(270, 15, 10),  # Taisho 14
    4: Weapon(488, 75, 1.5),  # Karabiner 98K
    5: Weapon(225, 15, 8),  # Tokarev
    6: Weapon(419, 70, 1.8),  # Enfield Mk. 4
    7: Weapon(620, 25, 10.35),  # De Lisle
    8: Weapon(405, 72, 1.5),  # Mosin-Nagant
    10: Weapon(390, 85, 1.6),  # M1 Garand
    11: Weapon(341, 45, 3.2),  # M1A1 Carbine
    12: Weapon(410, 73, 1.5),  # Arisaka
    13: Weapon(488, 75, 1.5),  # K98k with optics
    14: Weapon(490, 85, 1.4),  # Springfield
    15: Weapon(490, 86, 1.4),  # Springfield with optics
    16: Weapon(410, 73, 1.5),  # Arisaka with optics
    17: Weapon(419, 70, 1.8),  # Enfield Mk. 4 with optics
    18: Weapon(340, 30, 5.5),  # MP 40
    19: Weapon(555, 75, 2),  # ZB 26
    20: Weapon(380, 25, 6.6),  # M1 Thompson
    21: Weapon(300, 35, 5.7),  # Sten Mk2
    22: Weapon(275, 28, 5),  # Sten with silencer
    23: Weapon(1000, 40, 35),  # Side by Side
    24: Weapon(320, 18, 4.4),  # PPSh
    25: Weapon(310, 20, 4.2),  # PPS-1943
    26: Weapon(333, 60, 2),  # MP 44
    28: Weapon(480, 75, 2),  # BAR
    29: Weapon(550, 75, 2),  # Bren
    31: Weapon(480, 84, 2),  # Degtyarev
    260: Weapon(275, 15, 13),  # Parabellum P08 with silencer
    262: Weapon(385, 82, 1.5),  # Gewehr 43
    263: Weapon(425, 80, 1.65),  # MAS 36
}
# Machine guns that are mounted, by the item number of what they fire [CONFIRMED: experiment for
# 211 and 216; the weapon 34 of ``items.sav`` for 202]: M1919, Type 97, the Tiger's MG 34 and MG 42.
MOUNTED = {
    202: Weapon(705, 85.3, 2),
    199: Weapon(750, 200, 2),
    211: Weapon(450, 75, 2),
    216: Weapon(725, 75.4, 2),
}
# Head gear of the class that includes the helmet that was tested (69); the game's names of all
# these items are helmets. Caps and berets are another class.
HELMETS = frozenset({27, 32, 69, *range(73, 87), 227})


@dataclass(frozen=True, slots=True)
class Part:
    """A piece of the body: an upright cylinder around the player's axis."""

    number: int  # As in the hit record.
    bottom: float
    top: float
    radius: float


class Pose(NamedTuple):
    """How somebody stands, as far as shots care."""

    position: Vector
    stance: int = STANDING
    yaw: float = 0.0  # Radians.
    item: int | None = None  # In the hands.
    helmet: int | None = None  # The item, if one is worn.


@dataclass(frozen=True, slots=True)
class Hit:
    part: int  # As in the hit record.
    distance: float  # Metres from the muzzle, for the loss of power.
    offset: Vector  # From the player's position to the place that the hit record shows.
    reached: float  # Metres from the muzzle to the body; walls before it count.

    @property
    def factor(self) -> float:
        return PART_FACTORS[self.part]


HEAD = HELMET  # A head without one is the part that the cylinders call the neck.
_WIDEST = 1.5  # Metres; no part of a soldier is farther from the axis.
_BELOW_TOP = 0.18  # Metres from the top of the body to the place of the head.
TRUNK, NECK, _ARM, _LEG = 0, 1, 2, 6  # Arms are 2-5 and legs 6-9; which one does not matter.
# The original server's places of hits are this far before the middle of the body.
_BEFORE_AXIS = 0.55

# The outer parts come last: a shot that also goes through the trunk counts for the trunk.
_STANDING = (
    Part(HEAD, 1.63, 1.85, 0.15),
    Part(NECK, 1.5, 1.63, 0.15),
    Part(TRUNK, 1.0, 1.5, 0.15),
    Part(_LEG, 0.0, 1.0, 0.18),
    Part(_ARM, 1.0, 1.5, 0.32),
)
# A crouching or lying player's head is in front of the axis. This server does not follow where
# players look, so a hit there counts for the trunk.
_CROUCHING = (
    Part(TRUNK, 0.4, 1.05, 0.2),
    Part(_LEG, 0.0, 0.4, 0.25),
    Part(_ARM, 0.4, 1.05, 0.32),
)
_LYING = (Part(TRUNK, 0.0, 0.3, 0.4), Part(_LEG, 0.0, 0.3, 0.7))
_BODIES = {CROUCHING: _CROUCHING, LYING: _LYING}
# What a part of the body makes of the damage, by its number.
PART_FACTORS = {
    HEAD: 5.0,
    TRUNK: 1.0,
    NECK: 5.0,
    **dict.fromkeys(range(2, 6), 0.2),
    **dict.fromkeys(range(6, 10), 0.33),
}


def _crossing(origin: Vector, direction: Vector, part: Part) -> float | None:
    """Return the distance at which a ray inside the cylinder is nearest to its axis."""
    x, y, z = origin
    dx, dy, dz = direction
    near, far = 0.0, _MAX_DISTANCE
    across = dx * dx + dz * dz
    beside = x * x + z * z - part.radius**2
    middle = 0.0
    if across > 1e-9:
        half = x * dx + z * dz
        root = half * half - across * beside
        if root < 0:
            return None
        middle = -half / across
        near = max(near, middle - sqrt(root) / across)
        far = min(far, middle + sqrt(root) / across)
    elif beside > 0:
        return None
    if abs(dy) > 1e-9:
        ends = sorted(((part.bottom - y) / dy, (part.top - y) / dy))
        near, far = max(near, ends[0]), min(far, ends[1])
    elif not part.bottom <= y <= part.top:
        return None
    return min(max(middle, near), far) if near <= far else None


def _hit(part: int, start: Vector, direction: Vector, nearest: float, reached: float) -> Hit:
    distance = max(0.0, nearest - _BEFORE_AXIS)
    x, y, z = (a + distance * b for a, b in zip(start, direction, strict=True))
    return Hit(part, distance, (x, y, z), reached)


def trace(shot: Shot, pose: Pose, figures: Figures | None = None) -> Hit | None:
    """Return where a shot hits somebody."""
    x, y, z = (a - b for a, b in zip(shot.muzzle, pose.position, strict=True))
    dx, dy, dz = shot.direction
    if figures is None:
        for part in _BODIES.get(pose.stance, _STANDING):
            crossing = _crossing((x, y, z), shot.direction, part)
            if crossing is not None:
                return _hit(part.number, (x, y, z), shot.direction, crossing, crossing)
        return None
    across = dx * dx + dz * dz
    middle = -(x * dx + z * dz) / across if across > 1e-9 else 0.0
    if hypot(x + middle * dx, z + middle * dz) > _WIDEST:
        return None
    # The soldier of the files looks along the z axis; a player with yaw 0 looks along the x axis.
    ahead, aside = cos(pose.yaw), sin(pose.yaw)
    met = figures.meet(
        (x * aside - z * ahead, y, x * ahead + z * aside),
        (dx * aside - dz * ahead, dy, dx * ahead + dz * aside),
        pose.stance,
        pose.item,
        pose.helmet,
    )
    if met is None:
        return None
    nearest = min(max(middle, met.enters), met.leaves)
    return _hit(met.part, (x, y, z), shot.direction, nearest, met.enters)


def head(position: Vector, stance: int) -> Vector:
    """Return about where the head is; 1.6 to 1.75 m were measured above a standing player."""
    return position[0], position[1] + tallness(stance) - _BELOW_TOP, position[2]


def tallness(stance: int) -> float:
    """Return how far a body reaches above the ground."""
    return max(part.top for part in _BODIES.get(stance, _STANDING))


def through_helmet(damage: float) -> int:
    """Return what is left of the weapon's damage when the helmet stops the shot."""
    return max(0, truncated(_HELMET_FACTOR * damage) - _HELMET_ABSORBS)


def percentage(value: int) -> float:
    """Return a hundredth of a rule, in the original's single precision: 0.1 becomes a bit less."""
    return _single(value * _single(0.01))


def _single(value: float) -> float:
    return _FLOAT.unpack(_FLOAT.pack(value))[0]  # type: ignore[no-any-return]


def truncated(damage: float) -> int:
    """Return whole points of health, in spite of products such as 0.2 * 340 = 67.99..."""
    return int(damage + 1e-6)


def is_plausible(shot: Shot, position: Vector, limit: float) -> bool:
    """Tell whether the shot starts near the shooter and has a direction of length one."""
    apart = (a - b for a, b in zip(shot.muzzle, position, strict=True))
    return hypot(*apart) <= limit and abs(hypot(*shot.direction) - 1) < 0.01
