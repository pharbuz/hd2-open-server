"""What the soldiers of a map notice, and the alarm that it raises in their scripts.

They see and hear. Every soldier looks at everybody on the other side in turn, each time at one of five
points of the body. The first point that is free raises the alarm. A shot is heard as far as
the table of sounds says, but not farther than the soldier's own hearing. A wound, a bullet that only
just misses and somebody dead in sight alarm as well. Evidence:
docs/reference/soldiers.md, "Sight" and "Hearing", each with what was recorded on the original.

[UNKNOWN] and left out: when the motion of somebody makes less than ``_IN_MOTION`` of the distance, and
which side a player in the clothes of the enemy counts for. Not here either: noises without a recording that
has them alarm somebody, such as doors, and those that the original kept silent about (steps, grenades).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from math import atan2, cos, degrees, dist, hypot, inf, pi, sin
from typing import TYPE_CHECKING, NamedTuple

from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING
from hd2server.gamefiles.items import Item
from hd2server.gamefiles.scene import Vector
from hd2server.session import combat, messages
from hd2server.session.bodies import Body
from hd2server.session.nerves import DEAD, HIT, SHOT_PAST
from hd2server.session.peer import Peer
from hd2server.session.script_machine import PASS
from hd2server.session.snapshot import Shot
from hd2server.session.troops import MapBody, Temper

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

SEEN = 0x20  # The type of alarm, as scripts name it [CONFIRMED: static, 0x599AF0].
_SHOT = 2  # [CONFIRMED: static, 0x599E10; experiment]
_SHOT_PAST = 1  # [CONFIRMED: static, 0x599EF0; experiment]
_COMRADE = 0x100  # A shot of the own side [CONFIRMED: static, 0x5B2A20, 0x5769E0; experiment].
_WOUND = 0x40  # [CONFIRMED: static, 0x599F90; experiment]
_DEAD = 0x200  # [CONFIRMED: static, 0x5B27C0, 0x599A50; experiment]
# A bullet goes past somebody if it meets this and no part of the body: an upright cylinder with a round
# top, by the stance: its radius and height in metres [CONFIRMED: experiment]. How far the space reaches along
# somebody who lies was not measured. Of who crouches only that the height is less than 1.18 [HYPOTHESIS: 1.15].
_AROUND = {STANDING: (0.5, 2.05), CROUCHING: (0.33, 1.15), LYING: (0.64, 0.84)}
_EARS = 0.25  # Metres above the place of a soldier [CONFIRMED: static, 0x45A8A0].
_FIRST_LOOK = 4.0  # Seconds after the start of the map [CONFIRMED: static, 0x48ACA0].
_BETWEEN_LOOKS = 0.95  # Seconds between two at the same one [CONFIRMED: experiment on Burgundy3].
_POINTS, _EYES = 5, 1  # Of a body, and which one is the head [CONFIRMED: static, 0x48A580].
# How far somebody can be seen, in metres, and how much further in motion [CONFIRMED: experiment].
_VISIBLE = {STANDING: 100.0, CROUCHING: 70.0, LYING: 50.0}
_IN_MOTION = 1.6
_TALLEST = 2.0  # Metres that a head can be above a place, and more.
_DEAD_VISIBLE = 50.0  # [CONFIRMED: static, 0x571850]
# Degrees to both sides of where the head looks [CONFIRMED: static, 0x571850], and how far it is turned to
# the left [HYPOTHESIS]: that makes the -60 to +43 degrees that were measured.
_HALF_VIEW, _HEAD_TURNED = 50.0, 6.0
_TO_THE_RIGHT, _TO_THE_LEFT = _HALF_VIEW - _HEAD_TURNED, _HALF_VIEW + 2 * _HEAD_TURNED
# The parties by whom they fight [CONFIRMED: static, 0x5ACED0]; the third takes no part.
_PLAYERS = 1
_ALLIES, _ENEMIES = frozenset({_PLAYERS, 4}), frozenset({2, 5})


@dataclass(slots=True)
class _Look:
    """What a soldier has seen of somebody."""

    point: int = 0  # The one that is next.
    free: int = 0  # A bit for each point that was free.
    is_last_free: bool = False


# [CONFIRMED: experiment, 12 places from 20 to 70 m before a Panzer; static, 0x4896C0] The own car can hide
# others from a soldier. Who sits at the cannon of the Panzer sees nobody; its machine gunner and the gunner of
# the Tiger do. [UNKNOWN] why the first one fired in one of the recordings, at 30 m.
_BLIND_AT = {51}


class Sight(NamedTuple):
    """What a soldier sees of somebody."""

    body: Body
    points: tuple[int, ...]  # Of the five of the body.
    is_last_free: bool  # The one at which he looked last.

    def is_enough(self, temper: Temper) -> bool:
        """[CONFIRMED: static, 0x574B50, 0x5461F0] Tell whether he shoots at what he sees."""
        wanted = {Temper.ZOMBIE: inf, Temper.DEFENSIVE: 3, Temper.AGGRESSIVE: 1}[temper]
        return self.is_last_free or len(self.points) >= wanted


class Senses:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._looks: dict[tuple[int, int], _Look] = {}  # By the numbers of both, longest ago first.
        self._others: dict[int, list[Body]] = {}  # Whom a soldier can look at, by his number.
        self._known_dead: set[tuple[int, int]] = set()  # A soldier, and whom he has found.
        self._played = 0.0  # Seconds since the map began.
        self._due = 0.0  # Looks that are still to be made.

    def clear(self) -> None:
        """Forget everything for a new round."""
        self._looks.clear()
        self._others.clear()
        self._known_dead.clear()
        self._played = self._due = 0.0

    def go_through(self) -> None:
        """Make the looks that belong to one pass of the scripts."""
        self._played += PASS
        if self._played < _FIRST_LOOK:
            return
        pairs = self._pairs() + self._unknown_dead()
        there = {(body.number, other.number): (body, other) for body, other in pairs}
        for gone in self._looks.keys() - there.keys():
            del self._looks[gone]
        self._others.clear()
        for body, other in pairs:
            look = self._looks.setdefault((body.number, other.number), _Look())
            if not other.health:
                look.free = 0
            self._others.setdefault(body.number, []).append(other)
        self._due = min(self._due + len(pairs) * PASS / _BETWEEN_LOOKS, float(len(pairs)))
        while self._due >= 1:
            self._due -= 1
            # Who has waited longest: soldiers who wake up do not make the others wait anew.
            turn = next(iter(self._looks))
            self._looks[turn] = self._looks.pop(turn)
            self._look(*there[turn])

    def _pairs(self) -> list[tuple[MapBody, Body]]:
        """Return who can look at whom, and hear him."""
        troops = self._fight.troops
        by_side: dict[frozenset[int], list[Body]] = {
            _ALLIES: [peer for peer in self._fight.peers.values() if peer.health],
            _ENEMIES: [],
        }
        for body in troops.awake():
            for side, members in by_side.items():
                if body.post.party in side:
                    members.append(body)
        against = {_ALLIES: by_side[_ENEMIES], _ENEMIES: by_side[_ALLIES]}
        return [
            (body, other)
            for body in troops.alert()
            for side, others in against.items()
            if body.post.party in side
            for other in others
        ]

    def _unknown_dead(self) -> list[tuple[MapBody, Body]]:
        """Return who can find whom dead, of any side."""
        troops, peers = self._fight.troops, self._fight.peers.values()
        # [UNKNOWN] Whether he is alarmed anew by the next death of a player.
        living = {peer.number for peer in peers if peer.health}
        self._known_dead = {pair for pair in self._known_dead if pair[1] not in living}
        dead: list[Body] = [peer for peer in peers if _has_body(peer)]
        dead += [one for one in troops.bodies.values() if not one.health and not one.is_hidden]
        return [
            (body, other)
            for other in dead
            for body in troops.alert()
            if (body.number, other.number) not in self._known_dead
            # Not quite the distance that counts, but without most of those who are too far away.
            and dist(body.position, other.position) <= _DEAD_VISIBLE + _TALLEST
        ]

    # --- Sight -------------------------------------------------------------

    def _look(self, body: MapBody, other: Body) -> None:
        look = self._looks[body.number, other.number]
        if not other.health:
            self._look_at_dead(body, other, look)
            return
        if not _is_noticeable(body, other):
            look.free = 0
            return
        was_seen = bool(look.free)
        point = 1 << look.point
        if self._is_free(body, other, look.point):
            look.free |= point
        else:
            look.free &= ~point
        look.is_last_free = bool(look.free & point)
        look.point = (look.point + 1) % _POINTS
        if look.free and not was_seen:
            self._alarm(body, SEEN, other)
            self._fight.voices.says(body, messages.SEEN_VOICE)

    def _look_at_dead(self, body: MapBody, other: Body, look: _Look) -> None:
        """Find somebody dead once, in the stance in which he died [CONFIRMED: experiment]."""
        point, look.point = look.point, (look.point + 1) % _POINTS
        if _is_noticeable(body, other) and self._is_free(body, other, point):
            self._known_dead.add((body.number, other.number))
            self._alarm(body, _DEAD, other)
            self._fight.minds.shakes(body, DEAD, is_shot=False)

    def _is_free(self, body: MapBody, other: Body, point: int) -> bool:
        seat = body.seat
        if seat is not None and (gun := self._fight.vehicles.gun_of(seat)) is not None:
            if gun.weapon in _BLIND_AT:
                return False
        return self._is_clear(self.eyes(body), self._points_of(other)[point], body, other)

    def _is_clear(self, eyes: Vector, there: Vector, body: Body, other: Body) -> bool:
        """Tell whether nothing stands between two points of two bodies.

        The car of the other one does not count [CONFIRMED: static, 0x4896C0]. The own one would, but the
        gunner of the Tiger sees [CONFIRMED: experiment], so what decides there is not known: see ``_BLIND_AT``.
        """
        away = dist(eyes, there)
        if not away:
            return True
        x, y, z = ((b - a) / away for a, b in zip(eyes, there, strict=True))
        way = eyes, (x, y, z), away
        cars = {one.seat[0] for one in (body, other) if one.seat is not None}
        return (
            self._fight.solids.is_clear(*way)
            and not self._fight.doors.hides(*way)
            and not self._fight.wrecks.hides(*way, cars)
        )

    def _points_of(self, body: Body, stance: int | None = None) -> list[Vector]:
        """Return where on the map the points of a body are, also in another stance."""
        figures = self._fight.figures
        stance = body.stance if stance is None else stance
        if figures is None:
            return [combat.head(body.position, stance)] * _POINTS
        return _on_map(body, figures.seen_at(stance, body.held_item))

    def eyes(self, body: Body) -> Vector:
        return self._points_of(body)[_EYES]

    def last_look(self, body: MapBody, other: Body) -> Sight | None:
        """Return what a soldier saw of somebody last, also if nothing is free or that one is dead."""
        look = self._looks.get((body.number, other.number))
        if look is None:
            return None
        points = tuple(n for n in range(_POINTS) if look.free >> n & 1)
        return Sight(other, points, look.is_last_free)

    def seen_by(self, body: MapBody) -> list[Sight]:
        """Return whom a soldier sees now."""
        found = []
        for other in self._others.get(body.number, ()):
            look = self._looks.get((body.number, other.number))
            # Since the last pass he may have died or left.
            if look is not None and look.free and other.health and self._is_there(other):
                points = tuple(point for point in range(_POINTS) if look.free >> point & 1)
                found.append(Sight(other, points, look.is_last_free))
        return found

    def _is_there(self, other: Body) -> bool:
        if isinstance(other, MapBody):
            return not other.is_hidden
        return self._fight.peers.get(other.number) is other

    def could_see(self, body: MapBody, stance: int, other: Body) -> bool:
        """Tell whether a soldier would see some point of somebody in another stance."""
        eyes = self._points_of(body, stance)[_EYES]
        return any(self._is_clear(eyes, there, body, other) for there in self._points_of(other))

    def aims(self, other: Body, points: Collection[int], away: float) -> list[Vector]:
        """Return the places at which one can aim who sees these points of somebody."""
        figures = self._fight.figures
        if figures is None:
            return [combat.head(other.position, other.stance)]
        return _on_map(other, figures.aims(other.stance, other.held_item, points, away))

    def _whom_he_sees(self, body: MapBody) -> Body | None:
        """Return the first one whom a soldier saw at the last look, dead by now or not."""
        for other in self._others.get(body.number, ()):
            look = self._looks.get((body.number, other.number))
            if look is not None and look.free:
                return other
        return None

    # --- Hearing -----------------------------------------------------------

    def hear_shot(self, shooter: Body, item: int | None, place: Vector) -> None:
        """Let both sides hear a weapon: a soldier's comrades learn at whom he shoots."""
        weapon = None if item is None else self._fight.things.table.get(item)
        if weapon is None or not weapon.heard:
            return
        for body, other in self._pairs():
            if other is shooter and self._hears(body, weapon, place):
                self._alarm(body, _SHOT, other, place)
                self._fight.minds.notices(body, other, place, is_noise=True)
        if not isinstance(shooter, MapBody):
            return  # [UNKNOWN] what soldiers on the side of a player learn from his shots.
        target = self._fight.minds.target_of(shooter)
        if target is None:
            return
        for body in self._fight.troops.alert():
            if body is not shooter and _are_comrades(body, shooter):
                if self._hears(body, weapon, place):
                    # [HYPOTHESIS] Who fights already learns nothing new from it.
                    self._alarm(body, _COMRADE, target)

    @staticmethod
    def _hears(body: MapBody, weapon: Item, place: Vector) -> bool:
        x, y, z = body.position
        return dist((x, y + _EARS, z), place) <= min(weapon.heard, body.hearing)

    # --- What happens to him -----------------------------------------------

    def wounded(self, body: Body, by: Body | None) -> None:
        """Alarm a soldier whom somebody has hurt, of whatever side, in whatever way."""
        if isinstance(body, MapBody) and body.health and by is not None and by is not body:
            self._alarm(body, _WOUND, by)
            self._fight.minds.notices(body, by, by.position, is_noise=False)
            self._fight.minds.shakes(body, HIT, is_shot=True)

    def shot_past(
        self,
        shooter: Body,
        shot: Shot,
        weapon: combat.Weapon,
        hits: Collection[tuple[combat.Hit, Body]],
        reach: float,
    ) -> None:
        """Alarm the enemies whom a bullet only just misses before it ends."""
        met = [body for _, body in hits]
        for body, other in self._pairs():
            if other is not shooter or body in met or body.is_hidden:
                continue  # Past a hidden one nothing flies [CONFIRMED: experiment on Burgundy3].
            away = _passes(shot, body.position, body.stance)
            if away is not None and away <= reach:
                if self._fight.left_at(away, shooter, shot, weapon) > 0:
                    self._alarm(body, _SHOT_PAST, other)
                    self._fight.minds.notices(body, other, other.position, is_noise=False)
                    self._fight.minds.shakes(body, SHOT_PAST, is_shot=True)
                    # [UNKNOWN] Whether who takes up the fight again because of this shot speaks.
                    self._fight.voices.says(body, messages.MISSED_VOICE)

    # --- Alarm -------------------------------------------------------------

    def _alarm(self, body: MapBody, kind: int, by: Body, place: Vector | None = None) -> None:
        """[CONFIRMED: static, 0x599AF0] Begin ``OnAlarm``, once until the script lets the next one in."""
        if body.is_alarmed or kind & body.ignores:
            return
        body.is_alarmed, body.alarm = True, kind
        body.alarmed_by = by, by.position if place is None else place
        self._fight.scripts.happen(body.number, "onalarm")

    def end_alarm(self, body: MapBody) -> None:
        """[CONFIRMED: static, 0x597A20; experiment] Who still sees somebody is alarmed again at once."""
        body.is_alarmed = False
        if (other := self._whom_he_sees(body)) is not None:
            self._alarm(body, SEEN, other)

    def heed(self, body: MapBody, kinds: int, *, is_on: bool) -> None:
        """[CONFIRMED: static, 0x597920] Let these types of alarm count for a soldier, or not."""
        sees_again = is_on and bool(kinds & body.ignores & SEEN)
        body.ignores = body.ignores & ~kinds if is_on else body.ignores | kinds
        if sees_again and (other := self._whom_he_sees(body)) is not None:
            self._alarm(body, SEEN, other)


def _has_body(peer: Peer) -> bool:
    """Tell whether a player lies dead on the map."""
    only_watches = peer.loadout is not None and peer.loadout.only_watches
    return peer.has_soldier and not peer.health and not only_watches


def _are_comrades(one: MapBody, other: MapBody) -> bool:
    return any(one.post.party in side and other.post.party in side for side in (_ALLIES, _ENEMIES))


def _passes(shot: Shot, place: Vector, stance: int) -> float | None:
    """Return after how many metres a bullet is nearest to somebody, if that is near enough.

    That a steep shot counts like the recorded level ones is a [HYPOTHESIS]; what a shot does that begins
    inside the space is [UNKNOWN], here it counts.
    """
    x, y, z = (a - b for a, b in zip(shot.muzzle, place, strict=True))
    along, up, across = shot.direction
    # Only the part of the way above the feet.
    ground = -y / up if up else inf
    first, last = (max(0.0, ground), inf) if up > 0 else (0.0, ground)
    if last < 0 or (not up and y < 0):
        return None
    radius, height = _AROUND[stance]
    top, flat = height - radius, along * along + across * across

    def beside(at: float) -> float:
        above = max(0.0, y + at * up - top)
        return hypot(x + at * along, z + at * across, above)

    # Nearest from above, nearest to the middle of the round top, and as high as that middle.
    level = -(x * along + z * across)
    ways = [level / flat if flat else 0.0, level - (y - top) * up, (top - y) / up if up else 0.0]
    at = min((min(max(way, first), last) for way in ways), key=beside)
    return at if beside(at) <= radius else None


def _is_noticeable(body: MapBody, other: Body) -> bool:
    """Tell whether somebody is near enough and in front, whatever stands between."""
    is_moving = other.walk is not None if isinstance(other, MapBody) else other.is_moving
    far = _VISIBLE.get(STANDING if other.seat else other.stance, _VISIBLE[STANDING])
    far *= _IN_MOTION if is_moving else 1.0
    if not other.health:  # However he was going when he died.
        far = _DEAD_VISIBLE
    eyes = combat.head(body.position, body.stance)
    there = combat.head(other.position, other.stance)
    if dist(eyes, there) > min(far, body.sight):
        return False
    way = atan2(there[2] - eyes[2], there[0] - eyes[0])
    to_the_left = degrees((way - body.yaw + pi) % (2 * pi) - pi)
    return -_TO_THE_RIGHT <= to_the_left <= _TO_THE_LEFT


def _on_map(body: Body, points: Collection[Vector]) -> list[Vector]:
    """Turn points in the coordinates of a soldier into places on the map."""
    x, y, z = body.position
    # The soldier of the files looks along the z axis; one with yaw 0 looks along the x axis.
    ahead, aside = cos(body.yaw), sin(body.yaw)
    return [(x + a * aside + c * ahead, y + b, z - a * ahead + c * aside) for a, b, c in points]
