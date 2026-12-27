"""How a soldier of the map fights by himself, once ``EndScript`` has handed him over.

He takes the weapon into the hands, lies down or crouches, turns to his target and shoots in bursts.
Whom he fights and where he goes is in ``tactics``. Evidence: docs/reference/soldiers.md, "Aim", "Rate
of fire" and "When he holds his fire", with what was recorded on the original.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import asin, atan2, cos, degrees, dist, hypot, inf, pi, sin, sqrt
from typing import TYPE_CHECKING

from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING
from hd2server.gamefiles.items import Firearm, FirearmClass
from hd2server.gamefiles.scene import Vector
from hd2server.session import combat, messages, reports
from hd2server.session.bodies import Body
from hd2server.session.loadout import IN_BAGS, IN_HANDS, ON_SHOULDER
from hd2server.session.script_machine import PASS
from hd2server.session.senses import SEEN
from hd2server.session.snapshot import LOADED, LOWERS, NO_MAGAZINE, RAISES, SHOOTS, Deed, Shot
from hd2server.session.tactics import Tactics
from hd2server.session.troops import MapBody, Temper

if TYPE_CHECKING:
    from hd2server.session.fight import Fight
    from hd2server.session.senses import Sight

# The first digit of what he knows, by the type of the alarm: that of the event with which the program tells
# it, as 2 of 0x20000013 for the shot of a comrade [CONFIRMED: static]. [HYPOTHESIS for the first one.]
_FIRST_NEWS = {0x20: 1, 0x100: 2, 0x2: 3, 0x40: 4, 0x1: 4}
_NO_WEAPON = -1  # Instead of the class of one.
_ENEMY = 2  # The party. The mind of comrades and prisoners was not read: they do not fight.
_HANDED_OVER = 0.2  # Seconds until he does something.
# Seconds from raising the weapon to the first shot [CONFIRMED: experiment]; that of standing is taken
# from crouching. The second number: when he has just taken the weapon.
_AIMS = {LYING: 0.4, CROUCHING: 0.2, STANDING: 0.2}
_AIMS_WITH_NEW = 1.0
_FIRST_BURST = 0.1, 0.4  # Seconds, before he has shot at this one [CONFIRMED: static].
# Seconds after the last enemy whom he saw is dead [CONFIRMED: experiment]. That it is the same when he
# only loses sight of him is a [HYPOTHESIS].
_LOWERS_AFTER = 0.5
_SPREAD = 0.1  # Of the limits below, to both sides.
_LIES_FROM = 20.0  # Metres [CONFIRMED: static, 0x54C050],
_LIES_AT_MOST = 10.0  # and degrees up or down.
_LIE_WITH = frozenset({3, 4, 5, 12})  # Classes of weapons.
_TURNS_FROM = 2.0  # Degrees between two directions that the clients are told; local policy.
_SHOT_BEFORE = 2.5  # For so many seconds the last shot makes the next one worse.
_STRAIGHT = 0.98481  # The cosine of the ten degrees in which an enemy "looks at" him.
_SAFE_LINE = 200.0  # Metres of the line of fire in which he looks for comrades.
_NOTHING_LEFT = 0.001  # Seconds.
# Seconds that the recorded pauses are longer than his breath: 0.1 at 20 m and 0.2 at 45 m fit best
# [CONFIRMED: experiment, 101 pauses]. Nothing in the program was found that says so.
_AFTER_BREATH = 0.15
_AFTER_LOADING = 0.1  # Seconds [CONFIRMED: static, 0x578E00; experiment].
_WORSE = {1: 2.0, 2: 1.5}  # The scatter, by ``coopdifficulty`` [CONFIRMED: static].


@dataclass(frozen=True, slots=True)
class _Rate:
    """Seconds of a burst and of a pause, by the metres to the target [CONFIRMED: static, 0x553C70]."""

    burst: tuple[float, float]  # Near and far,
    pause: tuple[float, float]
    burst_from: tuple[float, float]  # and what near and far are.
    pause_from: tuple[float, float]


_MACHINE_GUN = _Rate((0.48, 0.38), (1.4, 2.52), (10, 100), (10, 100))
_RATES: dict[int, _Rate] = {  # By the class of the weapon.
    FirearmClass.PISTOL: _Rate((0.11, 0.05), (0.48, 1.0), (5, 25), (5, 20)),
    FirearmClass.SUBMACHINE_GUN: _Rate((0.38, 0.095), (0.58, 1.48), (5, 50), (5, 50)),
    FirearmClass.RIFLE: _Rate((0.28, 0.093), (0.48, 1.78), (5, 50), (10, 100)),
    FirearmClass.MACHINE_GUN: _MACHINE_GUN,
    FirearmClass.AUTOMATIC_RIFLE: _MACHINE_GUN,
}


def _between(values: tuple[float, float], limits: tuple[float, float], away: float) -> float:
    """Return what holds at a distance; between the limits it follows its square."""
    near, far = (limit * limit for limit in limits)
    share = min(1.0, max(0.0, (away * away - near) / (far - near)))
    return values[0] + (values[1] - values[0]) * share


@dataclass(slots=True, eq=False)
class _Mind:
    body: MapBody
    tactics: Tactics
    rounds: int | None = None  # In the weapon; None before he has had it in the hands.
    target: Body | None = None
    has_shot_at_it: bool = False
    # Seconds until he does the next thing, can shoot again and has breathed enough.
    waits: float = _HANDED_OVER
    ready: float = 0.0
    pause: float = 0.0
    burst: float | None = None  # Seconds that are left of it.
    burst_shots: int = 0
    may_shoot: float = 0.0  # Seconds in which he does not hold his fire.
    last_shot: float = inf  # Seconds ago.
    alone: float = 0.0  # Seconds since he saw an enemy.

    def pass_by(self) -> None:
        self.waits = max(0.0, self.waits - PASS)
        self.ready = max(0.0, self.ready - PASS)
        self.pause = max(0.0, self.pause - PASS)
        self.may_shoot = max(0.0, self.may_shoot - PASS)
        self.last_shot += PASS


class Minds:
    """All soldiers of the map who fight by themselves."""

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._minds: dict[int, _Mind] = {}  # By the number of the soldier.

    def clear(self) -> None:
        """Forget everybody for a new round."""
        self._minds.clear()

    def begin(self, body: MapBody) -> None:
        """[CONFIRMED: static, 0x598E30] Let a soldier fight by himself from now on."""
        if body.post.party == _ENEMY and body.number not in self._minds:
            tactics = Tactics(self._fight, body)
            if body.is_alarmed and body.alarmed_by is not None and body.alarm in _FIRST_NEWS:
                tactics.begins_with(*body.alarmed_by, _FIRST_NEWS[body.alarm])
            self._minds[body.number] = _Mind(body, tactics)
            if body.is_alarmed and body.alarm == SEEN:
                self._fight.voices.says(body, messages.SEEN_VOICE)

    def notices(self, body: MapBody, about: Body, place: Vector, *, is_noise: bool) -> None:
        """Let a soldier who fights already know what he heard, or who hit him or shot past him."""
        if (mind := self._minds.get(body.number)) is not None:
            mind.tactics.notices(about, place, is_noise=is_noise)

    def fights(self, body: MapBody) -> bool:
        return body.number in self._minds

    def is_defiant(self, body: MapBody) -> bool:
        """Tell whether a soldier fights and does not have his hands up."""
        mind = self._minds.get(body.number)
        return mind is not None and not mind.tactics.giving_up.is_silent

    def target_of(self, body: MapBody) -> Body | None:
        """Return whom a soldier fights."""
        mind = self._minds.get(body.number)
        if mind is None:
            return None
        gunner = mind.tactics.gunner
        return gunner.target if gunner.is_on else mind.target

    def shakes(self, body: MapBody, by: int, *, is_shot: bool) -> None:
        """Wear out the nerves of a soldier who fights."""
        if (mind := self._minds.get(body.number)) is not None:
            mind.tactics.shaken(by, is_shot=is_shot)

    def go_through(self) -> None:
        """Let everybody think once in a pass of the scripts."""
        for number, mind in list(self._minds.items()):
            if not mind.body.health:
                del self._minds[number]
            elif not mind.body.is_hidden:
                mind.pass_by()
                self._think(mind)
                if mind.tactics.is_over:
                    del self._minds[number]
                    self._fight.scripts.happen(number, "onalarmdone")

    # -----------------------------------------------------------------------

    def _think(self, mind: _Mind) -> None:
        body = mind.body
        if mind.waits:
            return
        seen = self._fight.senses.seen_by(body)
        if self._rides(body):
            # He does what his script says, and for him the alarm goes on until he is out of the car.
            return  # [UNKNOWN] Whether passengers fight, or get out for it.
        if self._is_on_errand(mind, seen):
            return
        if mind.tactics.gunner.is_on:
            mind.tactics.go(seen, _NO_WEAPON)
            return
        if seen and body.held is None and not mind.tactics.giving_up.has_surrendered:
            if self._take_weapon(mind):
                return
        firearm, weapon = self._weapon(body)
        if seen and (firearm is None or weapon is None):
            # [UNKNOWN] What he does with a weapon that is not known here, or who never had one.
            if body.held is not None or not mind.tactics.giving_up.is_possible:
                return
        sight = mind.tactics.go(seen, _NO_WEAPON if firearm is None else firearm.kind)
        if seen:
            mind.alone = 0.0
        else:
            mind.alone += PASS
            if body.is_raised and abs(mind.alone - _LOWERS_AFTER) < PASS / 2:
                body.is_raised = False
                body.deeds.append(Deed(LOWERS))
        if sight is None or firearm is None or weapon is None:
            mind.target = mind.burst = None
            return
        target = sight.body
        away = dist(target.position, body.position)
        if target is not mind.target:
            mind.target, mind.has_shot_at_it, mind.burst = target, False, None
        if mind.tactics.is_new:
            body.stance = self._posture(body, target, firearm, away)
        self._turn(body, target)
        if not mind.tactics.giving_up.is_on and not self._is_free_to_shoot(mind, seen, away):
            mind.burst = None
            return
        if not body.is_raised:
            self._raise(mind)
        if mind.rounds == 0:  # [CONFIRMED: experiment] For that he does not wait for his breath.
            if not mind.ready:
                self._load(mind, firearm)
        elif not mind.pause:
            self._shoot(mind, sight, firearm, weapon, away)

    def _rides(self, body: MapBody) -> bool:
        """Tell whether he sits in a car without a gun for him."""
        vehicles = self._fight.vehicles
        return (
            body.seat is not None
            and vehicles.car(body.seat[0]) is not None
            and vehicles.gun_of(body.seat) is None
        )

    def _is_on_errand(self, mind: _Mind, seen: list[Sight]) -> bool:
        """Tell whether he goes on with a walk that his script began.

        [UNKNOWN] What the original does with one. Here he goes on with it until he sees somebody. Then he
        stops, and his script goes on as if he had arrived, so that it does not wait for good.
        """
        walk = mind.body.walk
        if walk is None or walk is mind.tactics.walk:
            return False
        if seen:
            mind.body.walk = mind.body.told = None
            self._fight.scripts.go_on(mind.body.post.name, walk)
        return not seen

    def _weapon(self, body: MapBody) -> tuple[Firearm | None, combat.Weapon | None]:
        """Return how the weapon in the hands shoots and what a hit does; ``None`` for no firearm."""
        item = body.held_item
        if item is None or (known := self._fight.things.table.get(item)) is None:
            return None, None
        if not self._rounds(body):
            return None, None
        return known.firearm, self._fight.arms.weapons.get(item)

    def _take_weapon(self, mind: _Mind) -> bool:
        """[CONFIRMED: experiment] He takes the weapon from the shoulder first, or a pistol out of the
        holsters. That he does not prefer the pistol when he has both is a [HYPOTHESIS]."""
        body = mind.body
        place, number = ON_SHOULDER, body.shouldered
        if number is None:
            place, number = IN_BAGS, self._holstered(body)
        if number is None:
            return False
        move = reports.Handling(number, None, place, IN_HANDS, 0, None)
        body.move_item(move)
        self._fight.broadcast(messages.handled(body.number, move))
        mind.waits, mind.ready, mind.rounds = PASS, PASS + _AIMS_WITH_NEW, None
        return True

    def _holstered(self, body: MapBody) -> int | None:
        """Return the first firearm in the holsters."""
        table = self._fight.things.table
        elsewhere = {*body.worn.values(), *body.packed}
        for number, item in body.items.items():
            known = table.get(item)
            if number not in elsewhere and known is not None and known.firearm is not None:
                return number
        return None

    def _raise(self, mind: _Mind) -> None:
        aims = max(mind.ready, _AIMS[mind.body.stance])
        mind.body.is_raised, mind.ready = True, aims
        mind.body.deeds.append(Deed(RAISES))

    def _begin_burst(self, mind: _Mind, away: float | None, firearm: Firearm | None) -> None:
        rate = None if firearm is None or away is None else _RATES.get(firearm.kind)
        mind.burst_shots = 0
        if rate is None or away is None:
            low, high = _FIRST_BURST
            # It counts from the first shot, but for a part of a pass: 36 recorded ones had 1 to 4 shots,
            # 8, 14, 7 and 7 times [CONFIRMED: experiment].
            mind.burst = mind.ready + low + (high - low) * self._random() - PASS * self._random()
        else:
            mind.burst = self._about(_between(rate.burst, rate.burst_from, away))

    def _end_burst(self, mind: _Mind, away: float, firearm: Firearm) -> None:
        """Wait for the longer one of the pause between two bursts and of his breath."""
        rate = _RATES.get(firearm.kind)
        pause = 0.0 if rate is None else self._about(_between(rate.pause, rate.pause_from, away))
        mind.burst, mind.pause = None, max(pause, self._breath(away) + _AFTER_BREATH)

    def _breath(self, away: float) -> float:
        """[CONFIRMED: static, 0x552EC0] Seconds without a shot after a burst, for who stands still."""
        if away < 6 + 4 * self._random():
            return 0.0
        if away < 15 + 5 * self._random():
            return 0.3 + 0.5 * self._random()
        return away * (0.02 + 0.04 * self._random())

    @property
    def _random(self) -> Callable[[], float]:
        return self._fight.random.random

    def _about(self, middle: float) -> float:
        return middle * (1 + _SPREAD * (2 * self._random() - 1))

    # --- Whether he shoots ----------------------------------------------------

    def _is_free_to_shoot(self, mind: _Mind, seen: list[Sight], away: float) -> bool:
        """[CONFIRMED: static, 0x53E3B0, 0x53E4F0, 0x53E720; experiment] Hold the fire from far away.

        He begins when the nearest enemy comes near enough, or when one whom he sees looks at him.
        """
        body = mind.body
        temper = mind.tactics.temper
        if temper is Temper.AGGRESSIVE:
            return True
        is_zombie = temper is Temper.ZOMBIE
        # The program cuts it to whole metres.
        limit = int(max(25.0, body.sight / 3) if is_zombie else max(50.0, body.sight / 2))
        if mind.may_shoot < 1 and (away < limit or any(_looks_at(one.body, body) for one in seen)):
            least, more = (5, 4) if is_zombie else (7, 5)
            mind.may_shoot = least + more * self._random()
        return mind.may_shoot > 0

    def _posture(self, body: MapBody, target: Body, firearm: Firearm, away: float) -> int:
        """[CONFIRMED: static, 0x54C050] Lie down if one can shoot like that, else crouch, else stand.

        The program asks the network of ways whether the line is free; here the map itself answers.
        """
        rise = abs(degrees(asin((target.position[1] - body.position[1]) / away))) if away else 90.0
        may_lie = firearm.kind in _LIE_WITH and away >= _LIES_FROM and rise <= _LIES_AT_MOST
        for stance in (LYING, CROUCHING) if may_lie else (CROUCHING,):
            if self._fight.senses.could_see(body, stance, target):
                return stance
        return STANDING

    # --- Shots ----------------------------------------------------------------

    def _shoot(
        self,
        mind: _Mind,
        sight: Sight,
        firearm: Firearm,
        weapon: combat.Weapon,
        away: float,
    ) -> None:
        body = mind.body
        if mind.burst is None:
            self._begin_burst(mind, away if mind.has_shot_at_it else None, firearm)
        assert mind.burst is not None
        if mind.rounds is None:
            mind.rounds = self._rounds(body)
        if not mind.ready and mind.rounds and sight.is_enough(mind.tactics.temper):
            eyes = self._fight.senses.eyes(body)
            aim = self._aim(body, sight, away)
            if not self._is_comrade_in_the_way(body, eyes, aim):
                self._fire(mind, Shot(self._scattered(mind, aim, firearm), eyes), weapon)
                mind.ready = firearm.interval
        mind.burst -= PASS
        # What is left is less than a pass can tell from nothing. The first shot comes in any case.
        if not mind.rounds or (mind.burst < _NOTHING_LEFT and mind.burst_shots):
            self._end_burst(mind, away, firearm)

    def _fire(self, mind: _Mind, shot: Shot, weapon: combat.Weapon) -> None:
        assert mind.rounds is not None
        mind.rounds -= 1
        mind.burst_shots += 1
        mind.has_shot_at_it, mind.last_shot = True, 0.0
        mind.body.deeds.append(Deed(SHOOTS))
        self._fight.soldier_shoots(mind.body, shot, weapon)

    def _rounds(self, body: MapBody) -> int:
        """Return how many shots a loaded weapon has."""
        table = self._fight.things.table
        item = None if body.held_item is None else table.get(body.held_item)
        ammunition = None if item is None or item.ammunition is None else table.get(item.ammunition)
        return 0 if ammunition is None else ammunition.rounds

    def _load(self, mind: _Mind, firearm: Firearm) -> None:
        """[CONFIRMED: experiment] Load an empty weapon; without a magazine too, as often as he likes."""
        body = mind.body
        assert body.held_item is not None
        wanted = self._fight.things.table[body.held_item].ammunition
        magazine = next((n for n, item in body.items.items() if item == wanted), None)
        if magazine is not None:
            body.use_up(magazine)
        mind.rounds = self._rounds(body)
        body.deeds.append(Deed(LOADED, NO_MAGAZINE if magazine is None else magazine, mind.rounds))
        mind.pause = firearm.loading + _AFTER_LOADING

    def _aim(self, body: MapBody, sight: Sight, away: float) -> Vector:
        """Return the way to a random bone of what he sees of the target."""
        eyes = self._fight.senses.eyes(body)
        places = self._fight.senses.aims(sight.body, sight.points, away)
        there = places[min(int(self._random() * len(places)), len(places) - 1)]
        length = dist(eyes, there) or 1.0
        x, y, z = ((b - a) / length for a, b in zip(eyes, there, strict=True))
        return x, y, z

    def _is_comrade_in_the_way(self, body: MapBody, eyes: Vector, aim: Vector) -> bool:
        """[CONFIRMED: static, 0x553FA0] He does not shoot when somebody of his side is in the line."""
        return any(
            hit.reached < _SAFE_LINE and isinstance(other, MapBody) and other.side == body.side
            for hit, other in self._fight.traced(Shot(aim, eyes), body)
        )

    def _scattered(self, mind: _Mind, aim: Vector, firearm: Firearm) -> Vector:
        """[CONFIRMED: static, 0x573EF0, 0x5740F0] Turn a shot aside, never up or down.

        The numbers are metres at a distance of 100 metres.
        """
        r = self._random
        aside = 2 * (1 - mind.body.shooting / 100)
        match mind.body.stance:  # Which stance has which numbers is [HYPOTHESIS].
            case stance if stance == STANDING:
                aside += 0.7 + 0.3 * r()
            case stance if stance == CROUCHING:
                aside += 0.3 + 0.6 * r()
            case _:
                aside += 0.4 * r()
        aside += 0.5 * r()  # Of somebody who does not walk.
        if mind.last_shot < _SHOT_BEFORE:
            aside += 0.4 + 0.6 * r()
        if firearm.kind == FirearmClass.PISTOL:
            aside += 1 + 0.4 * r()
        elif firearm.kind in (FirearmClass.SUBMACHINE_GUN, FirearmClass.MACHINE_GUN):
            aside += 0.3 + 0.2 * r()
        aside *= _WORSE.get(self._fight.troops.difficulty, 1.0)
        x, y, z = aim
        flat = hypot(x, z) or 1.0
        x += -z / flat * aside * (2 * r() - 1) / 100
        z += aim[0] / flat * aside * (2 * r() - 1) / 100
        length = sqrt(x * x + y * y + z * z)
        return x / length, y / length, z / length

    def _turn(self, body: MapBody, target: Body) -> None:
        """Turn to the target; how fast the original does that was not looked for."""
        x, _, z = (b - a for a, b in zip(body.position, target.position, strict=True))
        yaw = atan2(z, x)
        if abs(degrees((yaw - body.yaw + pi) % (2 * pi) - pi)) >= _TURNS_FROM:
            body.yaw, body.told = yaw, None


def _looks_at(other: Body, body: Body) -> bool:
    """[CONFIRMED: static, 0x58B220] Tell whether somebody looks at a soldier, up to ten degrees aside."""
    flat = cos(other.pitch)
    look = cos(other.yaw) * flat, sin(other.pitch), sin(other.yaw) * flat
    away = dist(other.position, body.position) or 1.0
    way = ((b - a) / away for a, b in zip(other.position, body.position, strict=True))
    return sum(a * b for a, b in zip(look, way, strict=True)) > _STRAIGHT
