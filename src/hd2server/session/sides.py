"""Which side a player gets: refusals, the automatic choice, and evening the sides out.

Program and recordings of the original: ``docs/reference/sides.md``.
"""

from __future__ import annotations

from collections.abc import Mapping
from struct import pack, unpack

from hd2server.session.messages import ALLIES, AXIS
from hd2server.session.peer import Peer
from hd2server.session.reports import AUTO_TEAM

_MAX_DIFFERENCE = 1.5  # Players that the Axis may have more or less than their share.
_NO_SHARES = (-1, -1)  # The program has these numbers for a map without shares.


def _single(value: float) -> float:
    result: float = unpack("<f", pack("<f", value))[0]
    return result


def _wanted_axis(players: int, percent: int) -> int:
    """Return how many the Axis should have, rounded like the original: 60 % of 5 are 2 there."""
    return int(_single(players * _single(percent * _single(0.01))))


class Sides:
    """The sides of all players of one session."""

    def __init__(self, peers: Mapping[int, Peer]) -> None:
        self._peers = peers  # The host's own, by connection number.
        self.are_evened = False  # The rule ``autoteambalance``.
        self._first, self._second = _NO_SHARES

    def set_shares(self, balanced: tuple[int, int] | None) -> None:
        """Take the percent of the Allies and the Axis from the map list.

        [CONFIRMED: experiment] The original mixes them up here: on the maps with 60 % for the
        Allies it lets the Axis have 60 %.
        """
        self._first, self._second = _NO_SHARES if balanced is None else balanced

    def _counts(self) -> tuple[int, int]:
        teams = [peer.team for peer in self._peers.values()]
        return teams.count(AXIS), teams.count(ALLIES)

    def _refuses(self, peer: Peer, team: int) -> bool:
        """Tell whether the sides would differ too much from their shares.

        The original does not look which side is too large: at 4 to 0 it refuses both, and only
        the automatic choice helps.
        """
        if not self.are_evened:
            return False
        if self._second == 0:
            return True  # The original divides by it.
        axis, allies = self._counts()
        axis += (team == AXIS) - (peer.team == AXIS)
        allies += (team == ALLIES) - (peer.team == ALLIES)
        return abs(axis - self._first / self._second * allies) > _MAX_DIFFERENCE

    def side_for(self, peer: Peer, wanted: int) -> int | None:
        """Return the side that a player gets, or None if the wanted one is refused."""
        if wanted == AUTO_TEAM:
            # Neither the shares count here nor that the player leaves the side before.
            axis, allies = self._counts()
            return ALLIES if allies <= axis else AXIS
        return None if self._refuses(peer, wanted) else wanted

    def even_out(self) -> None:
        """Move the last players of a side that is too large, when the map begins (again).

        Who has not chosen a side counts among all players but stays without one.
        """
        if not self.are_evened:
            return
        axis, _ = self._counts()
        missing = _wanted_axis(len(self._peers), self._first) - axis
        if abs(missing) <= 1:
            return
        source, target = (ALLIES, AXIS) if missing > 0 else (AXIS, ALLIES)
        last_first = sorted(self._peers.values(), key=lambda peer: peer.number, reverse=True)
        for peer in [peer for peer in last_first if peer.team == source][: abs(missing)]:
            peer.team = target
