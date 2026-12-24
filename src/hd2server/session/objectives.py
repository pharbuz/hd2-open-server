"""The objectives style: what one side has to do on the map and the other has to prevent.

The rules are those of the original server; docs/reference/objectives.md has them with their
evidence. The sides, their start positions and the zones are those of the occupation.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from random import randrange

from hd2server.gamefiles.map_objects import Start
from hd2server.gamefiles.maplist import VIP, Objective
from hd2server.session import messages
from hd2server.session.loadout import ONLY_WATCHES, Loadout
from hd2server.session.maps import quantize_angle
from hd2server.session.messages import ALLIES, AXIS, Score, Spawn
from hd2server.session.mission import DONE, FAILED, OPEN
from hd2server.session.occupation import CHECK_INTERVAL, FIRST_TAKING, Occupation, ZoneState
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Geometry
from hd2server.session.world import World, ZoneNews, zones_changed

_FOR_SURVIVING = 2  # When the side of the objectives wins and a side has nobody left.
_LATE = 30.0  # Seconds of a round after which who joins has to wait for the next.


class Objectives(Occupation):
    """The objectives of one map."""

    keeps_scores = True

    def __init__(self, peers: Mapping[int, Peer], broadcast: Callable[[bytes], None]) -> None:
        super().__init__(peers, broadcast)
        self._objectives: tuple[Objective, ...] = ()
        self._statuses: list[int] = []
        self._is_over = False
        self._vip: int | None = None  # The slot of who is it, or will be with the next life.
        self._had_vip = False  # In this round.

    def set_objectives(self, objectives: Sequence[Objective]) -> None:
        self._objectives = tuple(objectives)
        self.clear()

    def begin_map(self) -> None:
        self._points, self.scores = [0.0, 0.0], (Score(), Score())
        self._vip = None
        super().begin_map()

    def clear(self) -> None:
        super().clear()
        self._statuses = [OPEN] * len(self._objectives)
        self._is_over = self._had_vip = False

    def begin_round(self, now: float) -> None:
        """Begin without another score: the points are those of the whole map."""
        self._begin_looking(now)

    def now(self, world: World) -> World:
        return replace(super().now(world), objectives=tuple(self._statuses))

    def life(
        self, peer: Peer, team: int, loadout: Loadout, geometry: Geometry, round_time: float
    ) -> tuple[Loadout, Spawn] | None:
        """Let nobody in without a choice on the map, and who comes late only look on.

        [CONFIRMED: static, 0x6DF640; a real client was seen to do both on the original.]
        """
        if not peer.in_game and all(
            zone.entity != loadout.zone or zone.owner != team for zone in self._zones
        ):
            return None
        life = super().life(peer, team, loadout, geometry, round_time)
        if life is None:
            return None
        chosen, start = life
        if not peer.in_game and round_time > _LATE and self._lives(chosen.side):
            chosen = replace(chosen, flags=chosen.flags | ONLY_WATCHES)
        return self._as_vip(peer, chosen, is_warm_up=not round_time), start

    def announce(self) -> None:
        """Tell that everything is still to be done, as the scripts do when the map begins."""
        for number, status in enumerate(self._statuses, 1):
            self._broadcast(messages.objective(number, status))

    def _heading(self, start: Start, side: int) -> int:
        """[CONFIRMED: experiment] Look where the map says, on three maps."""
        return quantize_angle(start.heading)

    # --- The VIP -----------------------------------------------------------

    def draw_vip(self) -> None:
        """Draw the VIP at the end of the warm-up out of the defenders who have been on this map.

        Like the original: who has been drawn becomes it only with the next life, and nobody else
        does meanwhile. So a round has no VIP when that player has come during the warm-up. The
        first in the order of the slots is drawn twice as often as the others.
        """
        defenders = [
            number
            for number, peer in sorted(self._peers.items())
            if peer.loadout is not None and peer.loadout.side != self._attackers
        ]
        if defenders:
            self._vip = defenders[max(0, randrange(len(defenders) + 1) - 1)]
        self._had_vip = False

    def _as_vip(self, peer: Peer, loadout: Loadout, *, is_warm_up: bool) -> Loadout:
        """Make the first defender who comes in a round the VIP, or the one who was drawn."""
        if loadout.side == self._attackers:
            if self._vip == peer.number:
                self._vip = None
            return loadout
        uniform = next((o.vip_uniform_id for o in self._objectives if o.type == VIP), None)
        if uniform is not None and peer.health and peer.loadout and peer.loadout.is_vip:
            return loadout.as_vip(uniform)  # Local policy: a new life does not shed the role.
        if uniform is None or is_warm_up or self._had_vip or self._vip not in (None, peer.number):
            return loadout
        self._vip, self._had_vip = peer.number, True
        return loadout.as_vip(uniform)

    def died(self, peer: Peer) -> None:
        """Decide the objective when it was the VIP, whatever the cause.

        [CONFIRMED: static, 0x52FBC0] The team counts here, not the side.
        """
        if peer.loadout is None or not peer.loadout.is_vip:
            return
        status = FAILED if peer.team == self._attackers else DONE
        for number, objective in enumerate(self._objectives, 1):
            if objective.type == VIP:
                self.set_objective(number, status)

    def forget(self, peer: Peer) -> None:
        if self._vip == peer.number:
            self._vip = None

    @property
    def _attackers(self) -> int:
        return self._objectives[0].side if self._objectives else ALLIES

    # --- Points ------------------------------------------------------------

    def set_objective(self, number: int, status: int) -> None:
        """Say that an objective is done; its side gets the points for it."""
        if self._is_over or not 0 < number <= len(self._objectives):
            return
        if self._statuses[number - 1] == status:
            return
        if status == DONE:
            objective = self._objectives[number - 1]
            self._reward(objective.side, objective.value)
        self._statuses[number - 1] = status
        self._broadcast(messages.objective(number, status))

    def _reward(self, side: int, points: int) -> None:
        """Give points to a side and to everybody of it who lives."""
        self._points[side] += points
        for peer in self._peers.values():
            if peer.health and peer.loadout is not None and peer.loadout.side == side:
                self._pay(peer, points)

    def count_death(self, shooter: Peer | None, victim: Peer) -> None:
        super().count_death(shooter, victim)
        if shooter is None or shooter is victim or shooter.loadout is None:
            return
        if self.is_on and victim.loadout is not None and not self.are_friends(shooter, victim):
            self._points[shooter.loadout.side] += 1

    def count_points(self, now: float) -> None:
        """Nobody gets anything for holding a zone here."""

    # --- Rounds ------------------------------------------------------------

    def advance(self, now: float, map_time: float, point_limit: int) -> bool:
        """Follow the zones during a round; True when something but the time ends it.

        The program does not look at the limit of points in this style.
        """
        is_time = now - self._looked_at >= CHECK_INTERVAL
        for zone in self._zones:
            if zone.area.objective is None or zone.owner != zone.area.owner:
                continue  # Only a start, or taken for the rest of the round.
            news: list[tuple[ZoneNews, ZoneState]] = []
            if is_time:
                news += self._look_at_objective(zone, now, map_time)
            is_taken = zone.taken_since is not None and now - zone.taken_since > zone.area.seconds
            if is_taken:
                news.append(self._take(zone))
            if news:
                self._broadcast(zones_changed([(what, state.shown) for what, state in news]))
            if zone.owner != zone.area.owner:
                self.set_objective(zone.area.objective, DONE)
        if not is_time:
            return False
        self._looked_at += CHECK_INTERVAL
        return OPEN not in self._statuses or any(self._is_beaten(side) for side in (AXIS, ALLIES))

    def _look_at_objective(
        self, zone: ZoneState, now: float, map_time: float
    ) -> Iterable[tuple[ZoneNews, ZoneState]]:
        sides = self._sides_in(zone)
        is_held = zone.area.is_defended and sides[zone.owner]
        if zone.taken_since is None:
            if map_time >= FIRST_TAKING and sides[_enemy(zone.owner)] and not is_held:
                zone.taken_since = now
                yield ZoneNews.TAKING, zone
        elif is_held or not any(sides):
            zone.taken_since = None
            yield ZoneNews.STOPPED, zone

    def _take(self, zone: ZoneState) -> tuple[ZoneNews, ZoneState]:
        zone.taken_since = None
        # [CONFIRMED: static] Whoever is there, even the owner alone.
        if not any(self._sides_in(zone)):
            return ZoneNews.STOPPED, zone
        zone.owner = _enemy(zone.owner)
        return ZoneNews.OWNER, zone

    def _lives(self, side: int) -> bool:
        return any(
            peer.health and peer.loadout is not None and peer.loadout.side == side
            for peer in self._peers.values()
        )

    def _is_beaten(self, side: int) -> bool:
        """Tell whether a side had soldiers in this round and nobody of it lives.

        [CONFIRMED: experiment] Who has not asked for a life since the restart does not count.
        """
        return not self._lives(side) and any(
            peer.has_soldier and peer.loadout is not None and peer.loadout.side == side
            for peer in self._peers.values()
        )

    def end_round(self) -> int:
        """Decide what is still open, count the round for the side that won and return it."""
        attackers = self._attackers
        # [CONFIRMED: static] A side without players loses too, and the Axis win if nobody lives.
        lives = self._lives(AXIS), self._lives(ALLIES)
        if OPEN not in self._statuses:
            winner = attackers if set(self._statuses) == {DONE} else _enemy(attackers)
        elif not lives[ALLIES]:
            winner = AXIS
        elif not lives[AXIS]:
            winner = ALLIES
        else:
            winner = _enemy(attackers)  # The time is over.
        if winner == attackers and not all(lives):
            self._reward(winner, _FOR_SURVIVING)
        for number, status in enumerate(tuple(self._statuses), 1):
            if status != OPEN:
                continue
            if winner == attackers:
                self.set_objective(number, DONE)
            else:
                self._reward(winner, self._objectives[number - 1].value)
                self.set_objective(number, FAILED)
        self._is_over = True
        self._wins[winner] += 1
        return winner


def _enemy(side: int) -> int:
    return ALLIES if side == AXIS else AXIS
