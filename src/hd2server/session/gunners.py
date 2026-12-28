"""Soldiers of the map at mounted machine guns and cannons.

A script puts a soldier behind a gun, or he goes there by himself when he defends his place. Then he fires
bursts at what the gun can reach, and leaves when somebody comes too near. Evidence: docs/reference/soldiers.md,
"At a mounted machine gun" and "At a cannon", with what was recorded on the original.
"""

from __future__ import annotations

from enum import Enum, auto
from itertools import groupby
from math import asin, atan2, dist, hypot
from random import Random
from typing import TYPE_CHECKING

from hd2server.gamefiles.figures import CROUCHING, STANDING
from hd2server.gamefiles.items import FirearmClass
from hd2server.gamefiles.scene import Vector
from hd2server.session.bodies import Body
from hd2server.session.charges import GUN_DESTROYED
from hd2server.session.script_machine import PASS
from hd2server.session.snapshot import GunEvents, Shot, encode_snapshots, gun_state
from hd2server.session.troops import MapBody

if TYPE_CHECKING:
    from hd2server.gamefiles.items import Firearm
    from hd2server.session.fight import Fight
    from hd2server.session.senses import Sight
    from hd2server.session.tactics import Tactics
    from hd2server.session.world import Gun

# All of these [CONFIRMED: static, 0x544E50, 0x5456E0, 0x5455F0, 0x5467E0, 0x545950]. Seconds, least and more:
_BURST = 0.5, 3.0
_WATCHES = 15.0, 10.0
_PAUSE = 0.035, 0.065  # For every metre to the nearest enemy,
_PAUSE_ALONE = 0.5  # and when he sees nobody.
# Between two shots it takes one more frame of the original [CONFIRMED: experiment, 41 shots, 0.15 s].
_FRAME = 0.05
_FRAME_ON_CAR = 0.01  # [CONFIRMED: experiment, 27 shots of a Panzer in 2.9 s]
# Local policy: metres above and below the car within which the ground beside it is looked for.
_OUT_ABOVE, _OUT_BELOW = 1.5, 3.0
# [CONFIRMED: experiment, 27 cars: 0.03 to 0.06] So far above the ground he is then.
_OUT_STANDS = 0.05
# Metres:
_TOO_NEAR = 8.0
_NEAR = 20.0  # Too near for whom the gun does not reach.
_BESIDE, _IN_REACH = 6.0, 10.0  # How far away a gun may be to which he goes,
_FREE_FOR, _FREE_FOR_FAR = 12.0, 30.0  # and the nearest enemy at least, for the two.
_HIGHER = 0.5
_AT_THE_GUN = 2.5  # The points behind guns are up to 1.04 m from the seats, those of cannons 2.4.
_WITHOUT_ROUNDS = (
    44.0  # Seconds until he leaves an empty gun [CONFIRMED: experiment, once; UNKNOWN why].
)
_LOW = 0.3  # So much below the head he aims at who does not stand.
# For every metre of the way [CONFIRMED: static, 0x545950]: aside, and how much of it up and down.
_MACHINE_GUN, _CANNON = (0.06, 0.2, 1.0), (0.04, 0.7, 0.3)
EXACT, NEARLY = 0.9998, 0.985  # Cosines [CONFIRMED: static, 0x547AB0, 0x598040].
_LESS_SKILLED = 0.04  # More for who does not shoot well.
_PAKS = {41, 259}  # Item numbers, of the base game and of Sabre Squadron.
_KINDS = {FirearmClass.MOUNTED, FirearmClass.CANNON}


type _Key = tuple[int, int]  # The gun or car and the seat.


def _key(gun: Gun) -> _Key:
    return gun.entity, gun.seat


class _State(Enum):
    CHOOSES = auto()
    FIRES = auto()
    WAITS = auto()
    WATCHES = auto()


class Guns:
    """What is in the mounted guns that soldiers of the map have used.

    [CONFIRMED: experiment] Each begins full, also one for which the map has no magazines; these are spare.
    What a player leaves in a gun is not known here, as everywhere on this server.
    """

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._rounds: dict[_Key, int] = {}  # By the gun, and so are
        self._magazines: dict[_Key, int] = {}  # those that are left.
        self._shots: dict[_Key, int] = {}  # Since the last state.
        self._taken: set[_Key] = set()  # Since then too.

    def clear(self) -> None:
        """Fill all of them for a new round."""
        self._rounds.clear()
        self._magazines.clear()
        self._shots.clear()
        self._taken.clear()

    def take(self, gun: Gun) -> None:
        """Say how full the gun is at which somebody sits down."""
        if _key(gun) not in self._magazines:
            self._magazines[_key(gun)] = len(gun.magazines)
            self._rounds[_key(gun)] = self._in_a_magazine(gun)
        self._taken.add(_key(gun))

    def ammunition(self, gun: Gun) -> int | None:
        """Return what the weapon fires, also if the map has no magazines for the gun."""
        known = None if gun.weapon is None else self._fight.things.table.get(gun.weapon)
        return gun.item or (None if known is None else known.ammunition)

    def firearm(self, gun: Gun) -> Firearm | None:
        """Return how the gun fires."""
        known = None if gun.weapon is None else self._fight.things.table.get(gun.weapon)
        firearm = None if known is None else known.firearm
        return firearm if firearm is not None and firearm.kind in _KINDS else None

    def is_whole(self, gun: Gun) -> bool:
        return self._fight.charges.state(gun.entity) != GUN_DESTROYED

    def _in_a_magazine(self, gun: Gun) -> int:
        item = self.ammunition(gun)
        known = None if item is None else self._fight.things.table.get(item)
        return 0 if known is None else known.rounds

    def is_spent(self, gun: Gun) -> bool:
        """Tell whether soldiers of the map have fired all that belongs to a gun."""
        return _key(gun) in self._magazines and not (self.rounds(gun) or self._magazines[_key(gun)])

    def rounds(self, gun: Gun) -> int:
        return self._rounds.get(_key(gun), 0)

    def load(self, gun: Gun) -> bool:
        """Put the next magazine into an empty gun; tell whether there was one."""
        left = self._magazines.get(_key(gun), 0)
        if self.rounds(gun) or not left:
            return False
        self._magazines[_key(gun)] = left - 1
        self._rounds[_key(gun)] = self._in_a_magazine(gun)
        return True

    def fire(self, gun: Gun) -> None:
        self._rounds[_key(gun)] -= 1
        self._shots[_key(gun)] = self._shots.get(_key(gun), 0) + 1

    def states(self) -> bytes | None:
        """Return what the guns did since the last time."""
        told = sorted({*self._taken, *self._shots})
        if not told:
            return None
        states = []
        for entity, guns in groupby(told, key=lambda gun: gun[0]):
            is_on_car = self._fight.vehicles.car(entity) is not None
            events = [self._events(gun) for gun in guns]
            states.append((entity, *gun_state(*events, is_on_car=is_on_car)))
        self._taken.clear()
        self._shots.clear()
        return encode_snapshots(states)

    def _events(self, gun: _Key) -> GunEvents:
        shots, rounds = self._shots.get(gun, 0), self._rounds.get(gun, 0)
        full = rounds if gun in self._taken else None
        # [CONFIRMED: experiment] Only if there is another magazine; without one nothing is said.
        loads = bool(shots) and not rounds and bool(self._magazines.get(gun))
        return GunEvents(gun[1], shots, full, is_empty=loads)


class Gunner:
    """What one soldier does at mounted guns."""

    def __init__(self, fight: Fight, body: MapBody, tactics: Tactics) -> None:
        self._fight, self._body, self._tactics = fight, body, tactics
        # Then the fight is over when nobody comes any more, and he stays there.
        self._was_there = self.is_on
        self._state = _State.CHOOSES
        self._left = self._ready = 0.0  # Seconds.
        self._target: Body | None = None
        self._is_line_free = False  # As long as the target lived.
        self._idle = 0.0  # Seconds since the last round of the gun.

    @property
    def target(self) -> Body | None:
        return self._target

    @property
    def is_on(self) -> bool:
        return self._body.seat is not None

    # --- On the way there ----------------------------------------------------

    def find(self, seen: list[Sight], places: tuple[int, ...]) -> Gun | None:
        """Return the nearest gun at one of these points of the ways that is of use now."""
        points = self._fight.points
        here = self._body.position
        if points is None or not seen:
            return None
        found = []
        for gun in self._fight.vehicles.guns:
            place = dict(gun.seats).get(0)
            # Local policy: he does not come back to a gun that has nothing left.
            if place is None or not self.is_usable(gun) or self._fight.guns.is_spent(gun):
                continue
            ways, away = points.ways, dist(place, here)
            point = min(ways.at_guns, key=lambda n: dist(ways.points[n], place), default=None)
            if (
                point in places
                and self._fight.vehicles.is_free((gun.entity, 0))
                and self._is_of_use(gun, away, seen)
            ):
                found.append((away, gun))
        return min(found, key=lambda one: one[0])[1] if found else None

    def is_usable(self, gun: Gun) -> bool:
        """Tell whether nobody has blown it up."""
        guns = self._fight.guns
        return guns.is_whole(gun) and guns.firearm(gun) is not None

    def _is_of_use(self, gun: Gun, away: float, seen: list[Sight]) -> bool:
        """[CONFIRMED: static, 0x5467E0] Tell whether the enemies are where the gun helps."""
        ways = [dist(one.body.position, self._body.position) for one in seen]
        if away < _BESIDE:
            near = [one for one, way in zip(seen, ways, strict=True) if way < _FREE_FOR_FAR]
            return min(ways) >= _FREE_FOR and all(self._reaches(gun, one.body) for one in near)
        return (
            away < _IN_REACH
            and min(ways) >= _FREE_FOR_FAR
            and any(self._reaches(gun, one.body) for one in seen)
        )

    def board(self, gun: Gun) -> bool:
        """Sit down at a gun, if he has come to it, it is whole and nobody else sits there."""
        away = dist(dict(gun.seats)[0], self._body.position)
        if away > _AT_THE_GUN or not self.is_usable(gun):
            return False
        if not sit_down(self._fight, self._body, gun, 0):
            return False
        self._state, self._target = _State.CHOOSES, None
        return True

    def _gun(self) -> Gun | None:
        return None if self._body.seat is None else self._fight.vehicles.gun_of(self._body.seat)

    # --- At the gun ------------------------------------------------------------

    def go(self, seen: list[Sight]) -> None:
        """Let him go on for one pass."""
        gun = self._gun()
        if gun is None:
            return
        if not self.is_usable(gun):  # [UNKNOWN] what the original does then.
            self._leave()
            return
        self._idle = self._idle + PASS if self._fight.guns.is_spent(gun) else 0.0
        if self._idle > _WITHOUT_ROUNDS:
            self._leave()
            return
        self._left = max(0.0, self._left - PASS)
        self._ready -= PASS
        if self._state is _State.WATCHES:
            if seen:
                self._state = _State.CHOOSES
            elif not self._left:
                if self._was_there:
                    self._tactics.end()
                else:
                    self._leave()
                return
        if self._state is _State.CHOOSES:
            self._choose(gun, seen)
        if self._state in (_State.FIRES, _State.WAITS):
            if any(self._is_too_near(gun, one.body) for one in seen):
                self._leave()
            elif self._state is _State.FIRES:
                self._go_on(gun, seen)
            elif not self._left:
                self._state = _State.CHOOSES

    def _choose(self, gun: Gun, seen: list[Sight]) -> None:
        self._target = self._best(gun, seen)
        if self._target is None:
            self._begin(_State.WATCHES, self._between(_WATCHES))
        elif self._reaches(gun, self._target):
            self._begin(_State.FIRES, self._between(_BURST))
            self._ready = PASS  # He turns the gun first.
            self._look_at(self._target)
        else:
            self._wait(seen)

    def _go_on(self, gun: Gun, seen: list[Sight]) -> None:
        target = self._target
        assert target is not None
        if target.health and not self._reaches(gun, target):
            self._state = _State.CHOOSES
        elif not self._left or not self._fight.guns.rounds(gun):
            self._wait(seen)
        else:
            self._fire(gun, target)

    def _wait(self, seen: list[Sight]) -> None:
        ways = [dist(one.body.position, self._body.position) for one in seen]
        self._begin(_State.WAITS, min(ways) * self._between(_PAUSE) if ways else _PAUSE_ALONE)
        gun = self._gun()
        if gun is not None and (firearm := self._fight.guns.firearm(gun)) is not None:
            if self._fight.guns.load(gun):
                self._left = max(self._left, firearm.loading)

    def _leave(self) -> None:
        get_out(self._fight, self._body)
        self._was_there = False
        self._idle = 0.0
        self._tactics.goes_on()

    def _begin(self, state: _State, seconds: float) -> None:
        self._state, self._left = state, seconds

    def _between(self, span: tuple[float, float]) -> float:
        return span[0] + span[1] * self._fight.random.random()

    # --- Whom he fires at ------------------------------------------------------

    def _best(self, gun: Gun, seen: list[Sight]) -> Body | None:
        """[CONFIRMED: static, 0x5477E0] Return whom he fires at.

        When he sees nobody it is the nearest one of whom he still knows something. Left out: that such a
        one can also come before one whom he sees, and that a wounded one is worth more.
        """

        def points(one: Sight) -> float:
            body = one.body
            worth = 0.25 * (100 - min(100.0, dist(body.position, self._body.position)))
            worth += {STANDING: 10, CROUCHING: 5}.get(body.stance, 0)
            return worth + 20 * self._reaches(gun, body)

        if seen:
            return max(seen, key=points).body
        firearm = self._fight.guns.firearm(gun)
        is_cannon = firearm is not None and firearm.kind == FirearmClass.CANNON
        if is_cannon:
            return None  # [CONFIRMED: static, 0x5477E0]
        known = [one for one in self._tactics.remembered() if self._reaches(gun, one)]
        return min(known, key=lambda one: dist(one.position, self._body.position), default=None)

    def _is_too_near(self, gun: Gun, enemy: Body) -> bool:
        if gun.is_on_car:  # [CONFIRMED: static, 0x545660]
            return False
        away = dist(enemy.position, self._body.position)
        return away < _TOO_NEAR or (away < _NEAR and not self._reaches(gun, enemy))

    def _aim(self, target: Body) -> Vector:
        x, y, z = self._fight.senses.eyes(target)
        return x, y - (0.0 if target.stance == STANDING else _LOW), z

    def _reaches(self, gun: Gun, target: Body) -> bool:
        """[CONFIRMED: static, 0x545EC0, 0x5457A0; experiment] Tell whether he can fire at somebody.

        The feet of who stands count, or half a metre above them: from 18 m he left a gun that could still
        point at the head.
        """
        if gun.mount is None:
            return False
        x, y, z = target.position if target.stance == STANDING else self._aim(target)
        return gun.mount.reaches((x, y, z)) or gun.mount.reaches((x, y + _HIGHER, z))

    # --- Shots ------------------------------------------------------------------

    def _fire(self, gun: Gun, target: Body) -> None:
        """Shoot at the head, with a wide scatter that goes mostly below it.

        [CONFIRMED: static, 0x5461F0] He does not ask whether a comrade is in the way.
        """
        body, firearm = self._body, self._fight.guns.firearm(gun)
        if firearm is None or gun.mount is None:
            return
        if self._ready > PASS / 2:
            return
        # He goes on at who has just died, and at who is not seen for a moment [CONFIRMED: experiment].
        self._look_at(target)
        x, y, z = (b - a for a, b in zip(gun.mount.origin, self._aim(target), strict=True))
        if gun.weapon in _PAKS:
            # [CONFIRMED: experiment, two recordings] Who sits at a Pak aims at people, but never fires.
            self._turn(gun.mount.held((x, y, z)))
            return
        ammunition = self._fight.guns.ammunition(gun)
        is_cannon = firearm.kind == FirearmClass.CANNON
        if gun.is_on_car:
            # The turret turns to where he looks, and he waits for it.
            wanted = gun.mount.held((x, y, z))
            self._turn(wanted)
            if self._fight.vehicles.points_at(gun, wanted) < (EXACT if is_cannon else NEARLY):
                return
        if not self._is_line_free:
            return
        x, y, z = gun.mount.held(scattered((x, y, z), firearm, body, self._fight.random))
        if not gun.is_on_car:
            self._turn((x, y, z))
        self._ready = (
            max(self._ready, -PASS)
            + firearm.interval
            + (_FRAME_ON_CAR if gun.is_on_car else _FRAME)
        )
        self._fight.guns.fire(gun)
        self._fight.fire(body, Shot((x, y, z), gun.mount.muzzle((x, y, z))), ammunition, gun.weapon)

    def _look_at(self, target: Body) -> None:
        if target.health:
            sight = self._fight.senses.last_look(self._body, target)
            self._is_line_free = sight is not None and sight.is_enough(self._tactics.temper)

    def _turn(self, way: Vector) -> None:
        self._fight.vehicles.before_look(self._body)
        x, y, z = way
        self._body.yaw, self._body.pitch, self._body.told = atan2(z, x), asin(y), None


def scattered(way: Vector, firearm: Firearm, body: MapBody, random: Random) -> Vector:
    """Return the way to a target with the scatter of who fires a gun."""
    x, y, z = way
    r = random.random
    aside, up, down = _CANNON if firearm.kind == FirearmClass.CANNON else _MACHINE_GUN
    wide = (aside + _LESS_SKILLED * (1 - body.shooting / 100)) * hypot(x, y, z)
    x, z = x + wide * (2 * r() - 1), z + wide * (2 * r() - 1)
    return x, y + wide * ((up + down) * r() - down), z


def sit_down(fight: Fight, body: MapBody, gun: Gun, seat: int) -> bool:
    """Let a soldier take the seat behind a gun, if it is free."""
    sits = fight.vehicles.board(body, (gun.entity, seat))
    if sits:
        fight.guns.take(gun)
    return sits


def get_in(fight: Fight, body: MapBody, entity: int | None, seat: int) -> None:
    """[CONFIRMED: experiment] Let a script put a soldier at a gun or in a car, from wherever he is."""
    gun = None if entity is None else fight.vehicles.gun(entity)
    known = None if gun is None or gun.weapon is None else fight.things.table.get(gun.weapon)
    if body.seat is not None:
        return  # Nothing is told either.
    if entity is not None and fight.vehicles.car(entity) is not None:
        own = fight.vehicles.gun_of((entity, seat))
        if fight.vehicles.board(body, (entity, seat)) and own is not None:
            fight.guns.take(own)
    if gun is not None and known is not None and known.firearm is not None:
        sit_down(fight, body, gun, seat)


def get_out(fight: Fight, body: MapBody) -> None:
    """Let a script take a soldier away from a gun or out of a car."""
    if body.seat is None:
        return
    entity, seat = body.seat
    car = fight.vehicles.car(entity)
    fight.vehicles.leave(body)
    if car is None or (beside := car.model.exits.get(seat)) is None:
        return
    # [CONFIRMED: experiment] He stands on the ground beside his seat at once. What the original does when
    # something is in the way there is [UNKNOWN].
    x, y, z = car.locate((beside[0], 0.0, beside[1]))
    if fight.walls is not None:
        top = y + _OUT_ABOVE
        found = fight.walls.first_surface((x, top, z), (0.0, -1.0, 0.0), _OUT_ABOVE + _OUT_BELOW)
        y = y if found is None else top - found.distance + _OUT_STANDS
    body.position = x, y, z
