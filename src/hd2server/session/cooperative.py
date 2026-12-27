"""The cooperative style: the players against the soldiers of the map, with a supply of lives.

The rules are those of the original server; docs/reference/cooperative.md has them with their
evidence. The objectives are those of the scripts, the start zones those of the occupation.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from hd2server.session.loadout import Loadout
from hd2server.session.messages import (
    ALLIES,
    AXIS,
    DONE,
    FAILED,
    OPEN,
    CoopLives,
    SideScores,
    Spawn,
    objective,
)
from hd2server.session.objectives import Objectives
from hd2server.session.occupation import CHECK_INTERVAL, Occupation
from hd2server.session.peer import Peer
from hd2server.session.snapshot import Geometry

_UNLIMITED = -1
_NOT_SHOWN = 4  # The status of an objective that does not count (yet).
_TOLD_PLAYERS = 6  # Without a common supply the clock has the lives of so many slots.


class Cooperative(Objectives):
    """The objectives of one mission, and the lives that are left for it."""

    pause = 5.3  # Seconds after a round [CONFIRMED: experiment, once].
    most_players = 6  # [CONFIRMED: static, 0x7A23E0]
    has_time_limit = False  # [CONFIRMED: static, 0x6DA820]

    def __init__(self, peers: Mapping[int, Peer], broadcast: Callable[[bytes], None]) -> None:
        super().__init__(peers, broadcast)
        self._supply, self._is_shared = _UNLIMITED, True
        self._used = 0  # By all together,
        self._used_by: dict[int, int] = {}  # and by each slot.

    # --- Lives -------------------------------------------------------------

    def set_lives(self, supply: int, *, is_shared: bool) -> None:
        self._supply, self._is_shared = supply, is_shared

    def clear(self) -> None:
        """Hide every objective until a script opens it.

        [CONFIRMED: experiment] The rosters of the original say so of all that no script has named.
        """
        super().clear()
        self._statuses = [_NOT_SHOWN] * len(self._statuses)

    def begin_map(self) -> None:
        super().begin_map()
        self._used = 0
        self._used_by.clear()

    def begin_again(self) -> None:
        """Give everybody who had a soldier the first life of the new round for nothing.

        [CONFIRMED: static, 0x6DD180; experiment] So the count begins below zero.
        """
        slots = [peer.number for peer in self._peers.values() if peer.in_game]
        self._used = -len(slots)
        self._used_by = dict.fromkeys(slots, -1)

    def takes_life(self, peer: Peer) -> bool:
        """Take a life for a player who comes again; without one the original is silent.

        [CONFIRMED: static, 0x6DEAB0; experiment] The first one after joining is not counted.
        """
        if not peer.in_game:
            return True
        if not self.can_return(peer):
            return False
        if self._is_shared:
            self._used += 1
        else:
            self._used_by[peer.number] = self._used_by.get(peer.number, 0) + 1
        return True

    def can_return(self, peer: Peer) -> bool:
        """[CONFIRMED: static, 0x78AC00]"""
        used = self._used if self._is_shared else self._used_by.get(peer.number, 0)
        return self._supply == _UNLIMITED or used < self._supply

    def _is_lost(self) -> bool:
        """Tell whether no player lives and nobody can come again."""
        if self._supply == _UNLIMITED or self._lives(AXIS) or self._lives(ALLIES):
            return False
        if self._is_shared:
            return self._used >= self._supply
        slots = [peer.number for peer in self._peers.values() if peer.in_game]
        return bool(slots) and all(self._used_by.get(n, 0) >= self._supply for n in slots)

    def forget(self, peer: Peer) -> None:
        super().forget(peer)
        self._used_by.pop(peer.number, None)

    @property
    def side_scores(self) -> SideScores | None:
        scores = super().side_scores
        if scores is None:
            return None
        lives: tuple[int, ...] = (self._used,)
        if not self._is_shared:
            lives = tuple(self._used_by.get(slot, 0) for slot in range(_TOLD_PLAYERS))
        return SideScores(
            scores.scores, scores.points, scores.wins, CoopLives(lives, self._is_shared)
        )

    # --- Players -----------------------------------------------------------

    def life(
        self, peer: Peer, team: int, loadout: Loadout, geometry: Geometry, round_time: float
    ) -> tuple[Loadout, Spawn] | None:
        """Choose the zone as in an occupation; there is no VIP and nobody comes too late."""
        return Occupation.life(self, peer, team, loadout, geometry, round_time)

    # --- Rounds ------------------------------------------------------------

    def set_objective(self, number: int, status: int) -> None:
        """Say how an objective stands; nobody gets points [CONFIRMED: static, 0x6DC720]."""
        if not self._is_over and 0 < number <= len(self._statuses):
            self._statuses[number - 1] = status
            self._broadcast(objective(number, status))

    def announce(self) -> None:
        """Leave it to the scripts of the map, which tell of one objective after the other."""

    def count_points(self, now: float) -> None:
        self._before = now

    def advance(self, now: float, map_time: float, point_limit: int) -> bool:
        """Once a second tell whether everything is done or everybody lost."""
        self._send_waves(now)
        self.count_points(now)
        if now - self._looked_at < CHECK_INTERVAL:
            return False
        self._looked_at += CHECK_INTERVAL
        return self._is_done() or self._is_lost()

    def _is_done(self) -> bool:
        """Nothing is open; also what has failed counts [CONFIRMED: static, 0x6DA820]."""
        counted = [status for status in self._statuses if status != _NOT_SHOWN]
        return bool(counted) and OPEN not in counted

    def end_round(self) -> int:
        """Decide what is still open and return who won; wins are not counted here."""
        winner = ALLIES if self._is_done() else AXIS
        for number, status in enumerate(tuple(self._statuses), 1):
            if status == OPEN:
                self.set_objective(number, DONE if winner == self._attackers else FAILED)
        self._is_over = True
        return winner
