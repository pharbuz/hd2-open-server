"""How much a soldier of the map bears, and what he does when it is too much.

Hits, near misses and the dead wear out his reactions. With few left he makes a last stand, raises his
hands or runs away, until he has enough of them again. Evidence: docs/reference/soldiers.md, "Giving
up", with what was recorded on the original.
"""

from __future__ import annotations

from enum import Enum, auto
from math import dist
from typing import TYPE_CHECKING

from hd2server.gamefiles.figures import STANDING
from hd2server.session import messages
from hd2server.session.bodies import Body
from hd2server.session.script_machine import PASS
from hd2server.session.troops import MapBody, Temper
from hd2server.session.walking import Gait

if TYPE_CHECKING:
    from hd2server.session.fight import Fight
    from hd2server.session.senses import Sight
    from hd2server.session.tactics import Tactics

# What it costs [CONFIRMED: static, 0x5B4060]: a hit, a shot past him and a dead one whom he finds. The
# number for the shots fits three recordings.
HIT, SHOT_PAST, DEAD = 15, 2, 5
_RECOVERS, _EVERY = 2, 5.0  # So much in so many seconds, less one for every enemy whom he sees.
_TOO_FEW, _ENOUGH = (
    20,
    40,
)  # He gives up with less than the first and until he has more than the second.
_FIRM, _PROUD = 90, 75  # Who began with so many never gives up, or makes a last stand.
# Metres:
_NEAR = 15.0  # From here he does not run away any more.
_CHARGES_FROM = 10.0
_FLEES_FROM = 20.0  # After he has run away once.
_SAFE = 40.0
# Seconds:
_LOOKS_AGAIN = 6.0
_RAISES_HANDS = 0.3  # After he let the weapon fall [CONFIRMED: experiment, six times].


class _State(Enum):
    CHOOSES = auto()
    STANDS_HIS_GROUND = auto()
    LETS_FALL = auto()
    SURRENDERED = auto()
    FLEES = auto()
    HIDES = auto()


class Nerves:
    """The reactions of one soldier in a fight."""

    def __init__(self, reactions: int) -> None:
        self._most = self.left = reactions
        self._next = _EVERY
        self.is_firm, self.is_proud = reactions >= _FIRM, _PROUD <= reactions < _FIRM

    def lose(self, number: int) -> None:
        self.left = max(0, self.left - number)

    def recover(self, enemies: int) -> None:
        """Let one pass go by, with so many enemies in sight."""
        self._next -= PASS
        if self._next < PASS / 2:
            self._next = _EVERY
            self.left = max(0, min(self._most, self.left + _RECOVERS - enemies))


class GivingUp:
    """What one soldier does who cannot stand it any more."""

    def __init__(self, fight: Fight, body: MapBody, tactics: Tactics, nerves: Nerves) -> None:
        self._fight, self._body, self._tactics, self._nerves = fight, body, tactics, nerves
        self._state: _State | None = None
        self._left = 0.0  # Seconds.
        self._has_raised_hands = False
        # Only the crew of the Tiger on Libya3 never has a weapon. On the original the rule about vehicles
        # comes first; until they get in here, they stand still instead of giving up (local policy).
        self.is_possible = self._is_armed()

    @property
    def is_on(self) -> bool:
        return self._state is not None

    @property
    def has_surrendered(self) -> bool:
        return self._state in (_State.LETS_FALL, _State.SURRENDERED)

    @property
    def is_silent(self) -> bool:
        """Tell whether he says nothing any more [CONFIRMED: static, 0x553F60; experiment]."""
        return self._state is _State.SURRENDERED

    def begins_or_ends(self) -> bool:
        """See whether he gives up now, or does not any more; tell whether that has changed."""
        nerves, was_on = self._nerves, self.is_on
        is_armed = self._is_armed()
        if not was_on:
            if not self.is_possible:
                return False
            if not is_armed or (nerves.left < _TOO_FEW and not nerves.is_firm):
                self._state = _State.CHOOSES
        elif is_armed and nerves.left > _ENOUGH:
            self._state = None
            self._show_hands(is_raised=False)
        return self.is_on != was_on

    def _is_armed(self) -> bool:
        body = self._body
        if body.held is not None or body.shouldered is not None:
            return True
        table = self._fight.things.table
        return any(item in table and table[item].firearm for item in body.items.values())

    def shot_at(self) -> None:
        """Take up the fight again, if he still has another weapon [CONFIRMED: experiment, once].

        [UNKNOWN] What a shot does before his hands are up. Here nothing.
        """
        if self._state is _State.SURRENDERED and self._is_armed():
            self._state = _State.CHOOSES

    def go(self, seen: list[Sight]) -> Sight | None:
        """Let him go on; return at whom he may shoot now."""
        self._left = max(0.0, self._left - PASS)
        if self._state is _State.CHOOSES and seen:
            self._choose(seen)
        match self._state:
            case _State.STANDS_HIS_GROUND:
                return self._stand_his_ground(seen)
            case _State.LETS_FALL if not self._left:
                self._show_hands(is_raised=True)
                self._state = _State.SURRENDERED
            case _State.FLEES if self._body.walk is None:
                self._state, self._left = _State.HIDES, _LOOKS_AGAIN
            case _State.HIDES:
                if seen and self._nearest(seen) < _FLEES_FROM:
                    self._flee(seen)
                elif not self._left:
                    self._state = _State.CHOOSES
        return None

    def _nearest(self, seen: list[Sight]) -> float:
        return min(dist(one.body.position, self._body.position) for one in seen)

    def _choose(self, seen: list[Sight]) -> None:
        is_armed = self._is_armed()
        if is_armed and (self._nerves.is_proud or self._has_raised_hands):
            self._show_hands(is_raised=False)
            self._begin_stand(seen)
        elif self._body.temper is Temper.ZOMBIE or self._nearest(seen) < _NEAR:
            self._surrender()
        else:
            self._flee(seen)

    # --- The last stand ------------------------------------------------------

    def _begin_stand(self, seen: list[Sight]) -> None:
        """Go for somebody, upright, and shoot on the way."""
        body, tactics = self._body, self._tactics
        self._state, self._left = _State.STANDS_HIS_GROUND, _LOOKS_AGAIN
        body.stance = STANDING
        tactics.target = tactics.best(seen)
        if tactics.target is None:
            tactics.stop()
        elif dist(tactics.target.position, body.position) > _CHARGES_FROM:
            tactics.go_to(tactics.target.position, Gait.RUN)

    def _stand_his_ground(self, seen: list[Sight]) -> Sight | None:
        target: Body | None = self._tactics.target
        sight = next((one for one in seen if one.body is target), None)
        if seen and self._nearest(seen) < _CHARGES_FROM:
            self._tactics.stop()
        if seen and (sight is None or not self._left):
            self._begin_stand(seen)
        elif not seen and target is not None:
            self._tactics.target, self._left = None, _LOOKS_AGAIN
            self._tactics.stop()
        elif not seen and not self._left:
            self._state = _State.CHOOSES
        return sight

    # --- Raised hands --------------------------------------------------------

    def _surrender(self) -> None:
        self._tactics.stop()
        self._body.stance, self._body.is_raised = STANDING, False
        self._fight.things.throw_away(self._body)
        self._state, self._left = _State.LETS_FALL, _RAISES_HANDS

    def _show_hands(self, *, is_raised: bool) -> None:
        # [CONFIRMED: experiment] The original also says it of who only begins his last stand.
        self._has_raised_hands = is_raised
        self._fight.broadcast(messages.hands_raised(self._body.number, is_raised=is_raised))

    # --- Flight --------------------------------------------------------------

    def _flee(self, seen: list[Sight]) -> None:
        """[CONFIRMED: experiment, four flights] Run the shortest way to a point far from all enemies."""
        enemies = [one.body.position for one in seen]
        points = self._fight.points
        ways = None if points is None else points.ways
        start = None if ways is None else ways.nearest(self._body.position)
        if ways is not None and start is not None:
            for point in ways.by_cost(start):
                place = ways.points[point]
                if point != start and all(dist(place, enemy) >= _SAFE for enemy in enemies):
                    self._tactics.lowers()
                    self._body.stance = STANDING
                    self._tactics.go_to(place, Gait.RUN)
                    self._state = _State.FLEES
                    return
        self._surrender()
