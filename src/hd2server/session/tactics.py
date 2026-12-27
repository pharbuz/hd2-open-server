"""Where a soldier of the map goes once he fights by himself, and when his fight is over.

He attacks or defends himself while he sees somebody, searches when he sees nobody any more, goes back
to where the fight took him over, and is through with it. How he shoots is in ``minds``. Evidence:
docs/reference/soldiers.md, "The goals of a soldier who fights", with what was recorded.

He never goes to a place because it gives cover: the program asks there for a point that hides
somebody who stands but not somebody who crouches, and no map has one.

What he does when he has had enough is in ``nerves``. Not here yet: mounted weapons, and that he turns
round for something new while he is on his way.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from math import atan2, cos, dist, hypot, inf, sin
from typing import TYPE_CHECKING

from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING
from hd2server.gamefiles.scene import Vector
from hd2server.session.bodies import Body
from hd2server.session.gunners import Gunner
from hd2server.session.nerves import GivingUp, Nerves
from hd2server.session.script_machine import PASS
from hd2server.session.snapshot import LOWERS, RAISES, Deed
from hd2server.session.troops import MapBody, Temper
from hd2server.session.walking import Gait, Walk

if TYPE_CHECKING:
    from hd2server.session.fight import Fight
    from hd2server.session.senses import Sight
    from hd2server.session.world import Gun

# All numbers are [CONFIRMED: static] unless something else is said. Seconds:
_LOOKS_AGAIN = 0.2  # After he saw nobody, before he searches.
_FIRST_SHOTS = 2.0  # In which somebody aggressive shoots before he runs [also recorded].
_SHOOTS = 3.0
_DEFENDS, _DEFENDS_NEAR = 6.0, 3.0
_STEP, _FAR_STEP = 1.0, 2.0  # Between two looks at the way of an attack.
_STOPS_AFTER, _STOPS_MORE = 4.0, 3.0
_NOTHING_KNOWN = 5.0  # What he waits when he does not know where to search.
_HESITATES = {True: (0.2, 0.6), False: (0.5, 2.0)}  # At least and more; aggressive ones first.
_LOOKS_ROUND = 1.5, 2.0
_STAYS = 15.0, 10.0
_ENDS = 2.0, 3.0
# Seconds for which something is known.
_LOST, _HEARD, _HURT = 30.0, 20.0, 10.0
# Metres:
_NEAR = 10.0
_BEFORE = 10.0  # He stops so much farther away than what is too near.
_SPOT = 5.0  # Around the place that he searches.
_CLOSE = 6.0
_ROUND, _AWAY = 20.0, 10.0  # How far the points are at which he looks for somebody.
_POSTS = {Temper.ZOMBIE: (7.0, 5.0), Temper.DEFENSIVE: (20.0, 10.0)}  # At least and more.
_SPRINTS_FROM, _RUNS_FROM = (60.0, 20.0), (20.0, 20.0)
_STILL_BEHIND = 0.5  # The cosine of the way back.
_KEEPS_ON, _KEEPS_ON_NEAR = 0.6, 0.8
_WEAKENED = 0.5  # The share of the health below which nobody is aggressive.

# Metres by the class of the weapon; the second number is for all others.
_TOO_NEAR = {2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 4.0, 7: 3.0, 9: 12.0, 12: 5.0}, 20.0
_TOO_FAR = {2: 20.0, 3: 30.0, 4: 60.0, 5: 70.0, 6: 35.0, 7: 15.0, 9: 45.0, 12: 70.0}, 60.0

# What makes somebody the target.
_FREE_POINTS = 30, 10, 5, 5, 10
_STANCES = {STANDING: 10, CROUCHING: 5, LYING: 0}


class _State(Enum):
    CHOOSES = auto()
    LOOKS_AGAIN = auto()
    FIRST_SHOTS = auto()
    SHOOTS = auto()
    CHARGES = auto()
    GOES_TO_GUN = auto()
    HESITATES = auto()  # From here on he searches.
    GOES_THERE = auto()
    LOOKS_ROUND = auto()
    HUNTS = auto()
    CLOSES_IN = auto()
    STAYS = auto()
    GOES_BACK = auto()
    ENDS = auto()


_IN_FIGHT = {
    _State.CHOOSES,
    _State.LOOKS_AGAIN,
    _State.FIRST_SHOTS,
    _State.SHOOTS,
    _State.CHARGES,
    _State.GOES_TO_GUN,
}


_FROM_HIS_PLACE = {_State.FIRST_SHOTS, _State.SHOOTS}


@dataclass(slots=True)
class _News:
    """Something that a soldier knows of somebody."""

    about: Body
    place: Vector
    weight: int  # The first digit of its kind.
    life: float  # Seconds.
    fresh: float = field(init=False)  # Half of it.

    def __post_init__(self) -> None:
        self.fresh = self.life / 2


class Tactics:
    """One soldier who fights by himself."""

    def __init__(self, fight: Fight, body: MapBody) -> None:
        self._fight = fight
        self._body = body
        self._home = body.position
        self._is_weakened = False
        self._nerves = Nerves(body.reactions)
        self.giving_up = GivingUp(fight, body, self, self._nerves)
        self.gunner = Gunner(fight, body, self)
        self._gun: Gun | None = None  # The one to which he goes.
        self.is_new = False  # Whether he has just begun to shoot from where he is.
        self._state = _State.CHOOSES
        self._left = 0.0  # Seconds until the state may end,
        self._since = 0.0  # and since the last step of it.
        self._seen_for = 0.0
        self._visible: list[Body] = []
        self._news: dict[int, _News] = {}  # By the one it is about.
        self._current: _News | None = None
        self._posts: tuple[int, ...] | None = None
        self.target: Body | None = None
        self.walk: Walk | None = None  # The last one on which he went by himself.

    @property
    def is_over(self) -> bool:
        return self._state is _State.ENDS and not self._left

    def goes_on(self) -> None:
        """Fight without the gun that he has left."""
        self._begin(_State.CHOOSES)

    def end(self) -> None:
        self._begin(_State.ENDS)

    # --- What he learns ------------------------------------------------------

    def notices(self, about: Body, place: Vector, *, is_noise: bool) -> None:
        """Remember who was heard, or who hit him or shot past him."""
        self._learn(_News(about, place, 3, _HEARD) if is_noise else _News(about, place, 4, _HURT))

    def begins_with(self, about: Body, place: Vector, weight: int) -> None:
        """Remember for a while what alarmed him."""
        self._learn(_News(about, place, weight, _HURT))

    def shaken(self, by: int, *, is_shot: bool) -> None:
        """Wear out his nerves, with a shot or without one."""
        self._nerves.lose(by)
        if is_shot:
            self.giving_up.shot_at()

    def _learn(self, news: _News) -> None:
        old = self._news.get(news.about.number)
        if old is not None:
            news.life = max(news.life, old.life)
        self._news[news.about.number] = news

    def remembered(self) -> list[Body]:
        """Return whom he does not see any more, but of whom his news is still fresh."""
        return [
            one.about for one in self._news.values() if one.about.health and one.life >= one.fresh
        ]

    def _next_news(self) -> _News | None:
        """[CONFIRMED: static, 0x5BE280] Return what is new, near and important."""
        here = self._body.position
        return max(
            self._news.values(),
            key=lambda one: one.life / max(dist(one.place, here), 0.001) * one.weight,
            default=None,
        )

    @property
    def temper(self) -> Temper:
        """How he fights now. That his script can still change it in a fight is a [HYPOTHESIS]."""
        temper = self._body.temper
        return Temper.DEFENSIVE if self._is_weakened and temper is Temper.AGGRESSIVE else temper

    # --- One pass --------------------------------------------------------------

    def go(self, seen: list[Sight], kind: int) -> Sight | None:
        """Let him go on, with the class of his weapon; return at whom he may shoot now."""
        self.is_new = False
        self._left = max(0.0, self._left - PASS)
        self._since += PASS
        self._remember(seen)
        self._seen_for = self._seen_for + PASS if seen else 0.0
        self._nerves.recover(len(seen))
        if self.gunner.is_on:
            self.gunner.go(seen)
            return None
        if self.giving_up.begins_or_ends() and not self.giving_up.is_on:
            self.stop()
            self._begin(_State.LOOKS_AGAIN)
        if self.giving_up.is_on:
            return self.giving_up.go(seen)
        if seen and self._state not in _IN_FIGHT:
            self._begin(_State.CHOOSES)
        if self._state in _IN_FIGHT:
            self._fight_on(seen, kind)
        else:
            self._search()
        if self._state not in _FROM_HIS_PLACE:
            return None
        return next((one for one in seen if one.body is self.target), None)

    def _remember(self, seen: list[Sight]) -> None:
        for number, news in list(self._news.items()):
            news.life -= PASS
            if news.life <= 0:
                del self._news[number]
        visible = [one.body for one in seen]
        for body in self._visible:
            if body not in visible:  # Also when he is dead [CONFIRMED: experiment].
                self._learn(_News(body, body.position, 1, _LOST))
        self._visible = visible

    def _begin(self, state: _State, seconds: float = 0.0) -> None:
        self._state, self._left, self._since = state, seconds, 0.0
        self.is_new = state in _FROM_HIS_PLACE

    @property
    def _random(self) -> Callable[[], float]:
        return self._fight.random.random

    def _between(self, span: tuple[float, float]) -> float:
        return span[0] + span[1] * self._random()

    # --- Attack and defence --------------------------------------------------

    def _fight_on(self, seen: list[Sight], kind: int) -> None:
        match self._state:
            case _State.LOOKS_AGAIN:
                if seen:
                    self._begin(_State.CHOOSES)
                elif not self._left:
                    self._start_search()
            case _State.FIRST_SHOTS:
                if not self._is_visible(seen) or self._seen_for >= _FIRST_SHOTS:
                    self._begin(_State.CHOOSES)
            case _State.SHOOTS:
                if not self._is_visible(seen) or not self._left:
                    self._begin(_State.CHOOSES)
            case _State.CHARGES:
                self._charge(seen, kind)
            case _State.GOES_TO_GUN if self._body.walk is None:
                if self._gun is None or not self.gunner.board(self._gun):
                    self._begin(_State.SHOOTS, _DEFENDS)
        if self._state is _State.CHOOSES:
            self._choose(seen, kind)

    def _is_visible(self, seen: list[Sight]) -> bool:
        return any(one.body is self.target for one in seen)

    def _choose(self, seen: list[Sight], kind: int) -> None:
        body = self._body
        self._is_weakened |= body.health < body.post.soldier.health * _WEAKENED
        self.target = self.best(seen)
        if self.target is None:
            self._begin(_State.LOOKS_AGAIN, _LOOKS_AGAIN)
            return
        away = dist(self.target.position, body.position)
        if not self._is_aggressive:
            self.stop()
            if self._goes_to_gun(seen):
                return
            self._begin(_State.SHOOTS, _DEFENDS_NEAR if away < _NEAR else _DEFENDS)
        elif self._seen_for < _FIRST_SHOTS:
            self.stop()
            self._begin(_State.FIRST_SHOTS)
        elif away <= _by_class(_TOO_FAR, kind) or not self._charge_at(self.target):
            self.stop()
            self._begin(_State.SHOOTS, _SHOOTS)
        else:
            self._begin(_State.CHARGES, _STEP)

    def _goes_to_gun(self, seen: list[Sight]) -> bool:
        """[CONFIRMED: static, 0x53F840, 0x546B00] Take a mounted gun at one of his places."""
        self._gun = self.gunner.find(seen, self._own_places())
        if self._gun is None:
            return False
        self.lowers()
        self._body.stance = STANDING
        self.go_to(dict(self._gun.seats)[0], Gait.RUN)
        self._begin(_State.GOES_TO_GUN)
        return True

    @property
    def _is_aggressive(self) -> bool:
        return self.temper is Temper.AGGRESSIVE

    def _charge_at(self, target: Body) -> bool:
        """Run straight for somebody, if there is a way.

        [UNKNOWN] and left out: indoors the program lets him run slower; which rooms count as that.
        """
        self.lowers()
        self._body.stance = STANDING
        return self.go_to(target.position, Gait.SPRINT)

    def _charge(self, seen: list[Sight], kind: int) -> None:
        if self.target is None:
            self._begin(_State.CHOOSES)
        elif self._body.walk is None:
            self._begin(_State.SHOOTS, _SHOOTS)
        elif not self._left:
            away = dist(self.target.position, self._body.position)
            if away < _by_class(_TOO_NEAR, kind) + _BEFORE:
                self._stop_at_next()
                self._begin(_State.SHOOTS, _SHOOTS)
            elif away > _by_class(_TOO_FAR, kind):
                self._left = _FAR_STEP
            elif self._since > _STOPS_AFTER + _STOPS_MORE * self._random():
                self._stop_at_next()
                self._begin(_State.SHOOTS, _STEP)
            else:
                if self.best(seen) is self.target:
                    self._charge_at(self.target)
                self._left = _STEP

    def best(self, seen: list[Sight]) -> Body | None:
        """[CONFIRMED: static, 0x572A30] Return whom he fights.

        Left out: who fights him, who has just shot, and that one is worth less whom comrades fight.
        """

        def points(one: Sight) -> float:
            other, here = one.body, self._body
            away = dist(other.position, here.position)
            worth = max(0.0, 100 - away) + sum(_FREE_POINTS[point] for point in one.points)
            if not isinstance(other, MapBody):
                worth += 50 if _faces(other.position, other.yaw, here.position) > 0.9 else 30
            worth += _STANCES.get(other.stance, 0)
            return worth + 5 * (_faces(here.position, here.yaw, other.position) > 0.95)

        return max(seen, key=points).body if seen else None

    # --- Search ----------------------------------------------------------------

    def _start_search(self) -> None:
        self.target = None
        self.stop()
        self._current = self._next_news()
        if self._current is None:
            self._begin(_State.STAYS, _NOTHING_KNOWN)
        else:
            self._hesitate()

    def _hesitate(self) -> None:
        assert self._current is not None
        body = self._body
        if body.stance == STANDING or not self._is_aggressive:
            body.stance = CROUCHING
        self._turn(self._current.place)
        self._begin(_State.HESITATES)

    def _search(self) -> None:
        has_arrived = self._body.walk is None
        match self._state:
            case _State.HESITATES:
                # Drawn anew in every pass, as in the program.
                if self._since > self._between(_HESITATES[self._is_aggressive]):
                    self._go_there()
            case _State.GOES_THERE if has_arrived:
                self._look_round()
            case _State.GOES_THERE:
                self._slow_down()
            case _State.LOOKS_ROUND:
                self._look_on()
            case _State.HUNTS | _State.CLOSES_IN if has_arrived:
                chance = _KEEPS_ON if self._state is _State.HUNTS else _KEEPS_ON_NEAR
                if self._random() < chance:
                    self._hunt()
                else:
                    self._begin(_State.STAYS, self._between(_STAYS))
            case _State.STAYS if not self._left:
                self.lowers()
                self._body.stance = STANDING
                self.go_to(self._home, Gait.WALK, to_the_place=True)
                self._begin(_State.GOES_BACK)
            case _State.GOES_BACK if has_arrived:
                self._begin(_State.ENDS, self._between(_ENDS))

    def _go_there(self) -> None:
        """Go to where somebody was seen or heard, or as near to it as he dares."""
        assert self._current is not None
        place, body = self._current.place, self._body
        point = self._spot(place) if self._is_aggressive else self._post_near(place)
        if point is None:
            self._begin(_State.STAYS, self._between(_STAYS))
            return
        away = dist(place, body.position)
        gait = Gait.RUN
        if self._is_aggressive:
            if away > self._between(_SPRINTS_FROM):
                gait = Gait.SPRINT
            elif away <= self._between(_RUNS_FROM):
                gait = Gait.WALK
        if gait != Gait.WALK:
            self.lowers()
            if self._is_aggressive:
                body.stance = STANDING
        self.go_to(self._points[point], gait)
        self._begin(_State.GOES_THERE)

    def _slow_down(self) -> None:
        """Go more slowly near the place."""
        assert self._current is not None
        body, r = self._body, self._random
        away = dist(self._current.place, body.position)
        nearly = (r() + r() + r() + r()) / 4 - 0.5
        gait = body.gait
        if gait == Gait.SPRINT and away * away < 150 + 100 * nearly:
            gait = Gait.WALK
        elif gait == Gait.RUN and away * away < 100 + 100 * nearly:
            gait = Gait.WALK
        elif gait != Gait.SILENT and away * away < 25 + 24 * r():
            gait, body.stance = Gait.SILENT, CROUCHING
        if gait != body.gait:
            body.gait, body.told = gait, None
            self._raises()

    def _look_round(self) -> None:
        assert self._current is not None
        self._raises()
        self._turn(self._current.place)
        self._begin(_State.LOOKS_ROUND, self._between(_LOOKS_ROUND))

    def _look_on(self) -> None:
        assert self._current is not None
        if self._is_aggressive and self._current.about.health:
            if not self._left:
                self._hunt()
            return
        news = self._next_news()
        if news is None or news is self._current:
            self._begin(_State.STAYS, self._between(_STAYS))
        else:
            self._current = news
            self._hesitate()

    def _hunt(self) -> None:
        """Go for the person himself, wherever he is."""
        assert self._current is not None
        body, place = self._body, self._current.about.position
        if not self._current.about.health:
            self._begin(_State.STAYS, self._between(_STAYS))
        elif dist(place, body.position) < _CLOSE:
            body.stance = CROUCHING
            self.go_to(place, Gait.SILENT)
            self._begin(_State.CLOSES_IN)
        elif (point := self._way_round()) is None:
            self._begin(_State.STAYS, self._between(_STAYS))
        else:
            body.stance = STANDING
            self.go_to(self._points[point], Gait.WALK)
            self._begin(_State.HUNTS)

    # --- Points of the map -----------------------------------------------------

    @property
    def _points(self) -> tuple[Vector, ...]:
        points = self._fight.points
        return () if points is None else points.ways.points

    def _around(self, place: Vector, metres: float, near: float = inf) -> tuple[int, ...]:
        """Return the points that are not farther to walk from the one nearest to a place."""
        points = self._fight.points
        if points is None or (start := points.ways.nearest(place, near)) is None:
            return ()
        return points.ways.within(start, metres)

    def _pick(self, points: list[int]) -> int | None:
        return points[int(self._random() * len(points))] if points else None

    def _spot(self, place: Vector) -> int | None:
        """[CONFIRMED: static, 0x54DB30] Return a point around a place, on this side of it."""
        points, here = self._points, self._body.position
        around = self._around(place, _SPOT, _SPOT)
        before = [n for n in around if _along(here, place, points[n], place) >= 0]
        return self._pick(before) if before else next(iter(around), None)

    def _post_near(self, place: Vector) -> int | None:
        """[CONFIRMED: static, 0x5529B0; experiment] Return the one of his places nearest to another.

        They are the points in the distance that belongs to how he fights; for a zombie those with cover.
        """
        points = self._fight.points
        if points is None:
            return None
        around = self._own_places()
        if self.temper is Temper.ZOMBIE:
            around = tuple(n for n in around if n in points.ways.covered)
        return min(around, key=lambda n: dist(self._points[n], place), default=None)

    def _own_places(self) -> tuple[int, ...]:
        """Return the points around the place where his fight began; how far is drawn once."""
        if self._posts is None:
            metres = self._between(_POSTS.get(self.temper, _POSTS[Temper.DEFENSIVE]))
            self._posts = self._around(self._home, metres)
        return self._posts

    def _way_round(self) -> int | None:
        """[CONFIRMED: static, 0x54DF40] Return a point farther on, and not back."""
        assert self._current is not None
        here, place, points = self._body.position, self._current.place, self._points
        return self._pick(
            [
                n
                for n in self._around(here, _ROUND)
                if dist(points[n], here) >= _AWAY
                and _cosine(here, place, points[n], here) <= _STILL_BEHIND
            ]
        )

    def go_to(self, place: Vector, gait: Gait, *, to_the_place: bool = False) -> bool:
        goes = self._fight.troops.lead(self._body, place, gait, to_the_place=to_the_place)
        self.walk = self._body.walk
        return goes

    # --- What he does with himself -------------------------------------------

    def stop(self) -> None:
        if self._body.walk is not None:
            self._body.walk = self._body.told = None

    def _stop_at_next(self) -> None:
        """[CONFIRMED: experiment] Go on to the next point of the way, but no farther."""
        if (walk := self._body.walk) is not None:
            del walk.route[1:]
            self._body.gait, self._body.told = Gait.RUN, None

    def _turn(self, place: Vector) -> None:
        body = self._body
        x, z = place[0] - body.position[0], place[2] - body.position[2]
        if x or z:
            body.yaw, body.told = atan2(z, x), None

    def _raises(self) -> None:
        if not self._body.is_raised:
            self._body.is_raised = True
            self._body.deeds.append(Deed(RAISES))

    def lowers(self) -> None:
        if self._body.is_raised:
            self._body.is_raised = False
            self._body.deeds.append(Deed(LOWERS))


def _by_class(table: tuple[dict[int, float], float], kind: int) -> float:
    return table[0].get(kind, table[1])


def _along(a: Vector, b: Vector, c: Vector, d: Vector) -> float:
    """Return the product of the ways from b to a and from d to c."""
    return sum((p - q) * (r - s) for p, q, r, s in zip(a, b, c, d, strict=True))


def _cosine(a: Vector, b: Vector, c: Vector, d: Vector) -> float:
    return _along(a, b, c, d) / ((dist(a, b) * dist(c, d)) or 1.0)


def _faces(place: Vector, yaw: float, there: Vector) -> float:
    """Return the cosine between the direction of somebody and the way to a place, from above."""
    x, z = there[0] - place[0], there[2] - place[2]
    return (x * cos(yaw) + z * sin(yaw)) / (hypot(x, z) or 1.0)
