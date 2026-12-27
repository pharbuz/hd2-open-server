"""Who is told of a death, and what it does to the scores."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from hd2server.session import messages
from hd2server.session.occupation import FOR_FRIEND
from hd2server.session.peer import Peer
from hd2server.session.troops import MapBody

if TYPE_CHECKING:
    from hd2server.session.fight import Fight, Fighter

_MAX_TEAM_KILLS = 3  # In a round. [CONFIRMED: static] Then a player has to leave.
_LOG = logging.getLogger(__name__)


class Deaths:
    def __init__(self, fight: Fight, counts: Callable[[], bool]) -> None:
        self._fight = fight
        self._counts = counts

    def _count_soldier(self, shooter: Fighter | None, victim: MapBody) -> None:
        """Count the death of a soldier of the map.

        [CONFIRMED: experiment] An enemy is a point and a kill. What a comrade costs is [UNKNOWN], and
        here it is nothing.
        """
        self._fight.scripts.happen(victim.number, "ondeath")
        if not isinstance(shooter, Peer) or not self._counts() or victim.side == shooter.side:
            return
        shooter.score.kills += 1
        self._fight.occupation.pay(shooter, 1)

    def count(self, shooter: Fighter | None, victim: Fighter) -> None:
        """Count a death; nobody gains from it when the one who caused it has left."""
        if victim.health:
            self._fight.senses.wounded(victim, shooter)
            return
        if isinstance(victim, MapBody):
            self._count_soldier(shooter, victim)
            return
        self._fight.occupation.died(victim)
        killer = shooter if isinstance(shooter, Peer) else None
        if not self._counts():
            return
        pay = self._fight.occupation.pay
        is_friend = killer is not None and self._fight.occupation.are_friends(killer, victim)
        self._fight.occupation.count_death(killer, victim)
        victim.score.deaths += 1
        if killer is victim:
            pay(victim, -1)
        elif killer is not None and is_friend:
            killer.team_kills += 1
            if killer.team_kills == _MAX_TEAM_KILLS:
                self._fight.broadcast(messages.removed(killer.number, messages.TEAM_KILLS))
            pay(killer, -FOR_FRIEND)
        elif killer is not None:
            killer.score.kills += 1
            pay(killer, 1)
        by = None if shooter is None else shooter.number
        _LOG.info("player killed", extra={"slot": victim.number, "by": by})
