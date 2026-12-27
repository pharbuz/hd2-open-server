"""``HUMAN_Attack``: soldiers whom a script lets fire at a person or at a thing.

[CONFIRMED: static, 0x597770, 0x598040; experiment, Sicily2, 2026-12-27] The script waits for as long as it
says, whether or not he can fire, also while he fights by himself. On foot he fires straight, as fast as the weapon can. From the gunner's seat
of a car and at a mounted gun he turns the gun first, and does not fire at what it does not reach.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from math import asin, atan2, dist
from typing import TYPE_CHECKING

from hd2server.gamefiles.items import FirearmClass
from hd2server.gamefiles.scene import Vector
from hd2server.session.bodies import Body
from hd2server.session.gunners import EXACT, NEARLY, scattered
from hd2server.session.script_machine import PASS
from hd2server.session.snapshot import LOADED, NO_MAGAZINE, RAISES, SHOOTS, Deed, Shot
from hd2server.session.troops import MapBody

if TYPE_CHECKING:
    from hd2server.gamefiles.items import Firearm
    from hd2server.session.fight import Fight
    from hd2server.session.world import Gun

type Target = Callable[[], Body | Vector | None]  # Where it is may change.

# Seconds between two shots, more than the pause of the weapon [CONFIRMED: experiment]: a rifle with 1.4 s
# fired every 1.52 s, the machine gun of a tank with 0.1 s every 0.11 s, its cannon with 5.5 s every 5.69 s.
_MORE_ON_FOOT, _MORE_AT_GUN = 0.1, 0.01
_AFTER_LOADING = 0.1
_POINTS = range(5)  # All of the body, whether or not he sees them.


@dataclass(slots=True, eq=False)
class Attack:
    body: MapBody
    target: Target
    left: float  # Seconds.
    ready: float = PASS  # Seconds until the next shot: first he turns, and raises the weapon.


class Attacks:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._attacks: dict[int, Attack] = {}  # By the soldier.
        # By the soldier and the weapon in the hands, or by the gun and its seat:
        self._rounds: dict[tuple[int, int], int] = (
            {}
        )  # what is left in it, only of weapons in the hands,
        self._next: dict[tuple[int, int], float] = {}  # and when it can fire again.
        self._now = 0.0  # The seconds of all passes.

    def clear(self) -> None:
        self._attacks.clear()
        self._rounds.clear()
        self._next.clear()

    def order(self, body: MapBody, target: Target, seconds: float) -> Attack | None:
        """Let a soldier attack; ``None`` if he has nothing to fire with, and his script goes on."""
        gun = None if body.seat is None else self._fight.vehicles.gun_of(body.seat)
        able = self._firearm(body) if body.seat is None else gun and self._fight.guns.firearm(gun)
        if not body.health or able is None or seconds <= 0:
            return None
        attack = Attack(body, target, seconds)
        # A new order does not make the weapon faster.
        attack.ready = max(PASS, self._next.get(_weapon(body), 0.0) - self._now - PASS)
        self._attacks[body.number] = attack
        return attack

    def go(self, waits: Callable[[str, Attack], bool]) -> Iterator[tuple[str, Attack]]:
        """Go on for one pass; return the soldiers whose scripts go on.

        [UNKNOWN] Whether an event ends an attack; here it does, because the script waits no more.
        """
        self._now += PASS
        for number, attack in list(self._attacks.items()):
            body = attack.body
            if not body.health or not waits(body.post.name, attack):
                del self._attacks[number]
                continue
            if attack.left < PASS / 2:
                del self._attacks[number]
                yield body.post.name, attack
                continue
            if not self._fight.minds.fights(body):
                self._go_on(attack)
            attack.left -= PASS
            attack.ready -= PASS

    def _wait(self, attack: Attack, seconds: float) -> None:
        attack.ready = seconds
        self._next[_weapon(attack.body)] = self._now + seconds

    def _go_on(self, attack: Attack) -> None:
        body, target = attack.body, attack.target()
        if target is None or body.is_hidden:
            return
        gun = None if body.seat is None else self._fight.vehicles.gun_of(body.seat)
        if gun is not None:
            self._fire_gun(attack, gun, target)
        elif body.seat is None:
            self._shoot(attack, target)

    def _place(self, body: MapBody, target: Body | Vector) -> Vector:
        """Return the middle of a thing, or a random place on a body."""
        if isinstance(target, tuple):
            return target
        away = dist(body.position, target.position)
        return self._fight.random.choice(self._fight.senses.aims(target, _POINTS, away))

    # --- On foot ---------------------------------------------------------------

    def _firearm(self, body: MapBody) -> Firearm | None:
        known = None if body.held_item is None else self._fight.things.table.get(body.held_item)
        return None if known is None or not self._full(body) else known.firearm

    def _full(self, body: MapBody) -> int:
        """Return how many shots the loaded weapon has."""
        table = self._fight.things.table
        item = None if body.held_item is None else table.get(body.held_item)
        ammunition = None if item is None or item.ammunition is None else table.get(item.ammunition)
        return 0 if ammunition is None else ammunition.rounds

    def _shoot(self, attack: Attack, target: Body | Vector) -> None:
        body, firearm = attack.body, self._firearm(attack.body)
        weapon = self._fight.arms.weapons.get(body.held_item or 0)
        if firearm is None or weapon is None or body.held_item is None:
            return
        if not body.is_raised:
            body.is_raised = True
            body.deeds.append(Deed(RAISES))
        eyes = self._fight.senses.eyes(body)
        way = _way(eyes, self._place(body, target))
        yaw = atan2(way[2], way[0])
        if body.yaw != yaw and (isinstance(target, tuple) or attack.ready < PASS / 2):
            body.yaw, body.told = yaw, None
        key = body.number, body.held_item
        rounds = self._rounds.get(key, self._full(body))
        if not rounds:
            wanted = self._fight.things.table[body.held_item].ammunition
            magazine = next((n for n, item in body.items.items() if item == wanted), None)
            if magazine is not None:
                body.use_up(magazine)
            self._rounds[key] = self._full(body)
            body.deeds.append(
                Deed(LOADED, NO_MAGAZINE if magazine is None else magazine, self._full(body))
            )
            self._wait(attack, firearm.loading + _AFTER_LOADING)
        elif attack.ready < PASS / 2:
            self._rounds[key] = rounds - 1
            self._wait(attack, firearm.interval + _MORE_ON_FOOT)
            body.deeds.append(Deed(SHOOTS))
            self._fight.soldier_shoots(body, Shot(way, eyes), weapon)

    # --- At a gun --------------------------------------------------------------

    def _fire_gun(self, attack: Attack, gun: Gun, target: Body | Vector) -> None:
        body, guns, firearm = attack.body, self._fight.guns, self._fight.guns.firearm(gun)
        if firearm is None or gun.mount is None or not guns.is_whole(gun):
            return
        if not guns.rounds(gun):
            if guns.load(gun):
                self._wait(attack, firearm.loading + _AFTER_LOADING)
            return
        place = self._place(body, target)
        way = _way(gun.mount.origin, place)
        self._fight.vehicles.before_look(body)
        body.yaw, body.pitch, body.told = atan2(way[2], way[0]), asin(way[1]), None
        is_cannon = firearm.kind == FirearmClass.CANNON
        if attack.ready > PASS / 2:
            return
        if self._fight.vehicles.points_at(gun, way) < (EXACT if is_cannon else NEARLY):
            return
        if not is_cannon:
            x, y, z = (b - a for a, b in zip(gun.mount.origin, place, strict=True))
            way = gun.mount.held(scattered((x, y, z), firearm, body, self._fight.random))
        self._wait(attack, max(attack.ready, -PASS) + firearm.interval + _MORE_AT_GUN)
        guns.fire(gun)
        shot = Shot(way, gun.mount.muzzle(way))
        self._fight.fire(body, shot, guns.ammunition(gun), gun.weapon)


def _weapon(body: MapBody) -> tuple[int, int]:
    return body.seat or (body.number, body.held_item or 0)


def _way(start: Vector, end: Vector) -> Vector:
    away = dist(start, end) or 1.0
    x, y, z = ((b - a) / away for a, b in zip(start, end, strict=True))
    return x, y, z
