"""Who cries out when he is hurt, and what the soldiers of the map say.

[CONFIRMED: static, 0x5AEC3B, 0x58F960; experiment] Evidence: docs/reference/soldiers.md, "Voices".
"""

from __future__ import annotations

from math import dist
from time import monotonic
from typing import TYPE_CHECKING

from hd2server.session import combat, messages
from hd2server.session.bodies import Body
from hd2server.session.troops import MapBody

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

_SILENT_AFTER = 1.0  # Seconds in which the same soldier says nothing more.
_CRY_AGAIN = 0.2  # The same line in the same voice, whoever has it.
_AGAIN = {messages.SEEN_VOICE: 10.0, messages.MISSED_VOICE: 5.0}
_FARTHER = 2.0  # A voice goes twice as far as its recording says.
_OF_PLAYERS = 1, 4  # The first and the last voice that a player can have.


class Voices:
    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._spoke: dict[int, float] = {}  # When each soldier may speak again,
        self._said: dict[tuple[int, int], float] = {}  # and each line of a voice.
        self._of: dict[int, tuple[int, int]] = {}  # The life of a player, and the voice in it.

    def clear(self) -> None:
        self._spoke.clear()
        self._said.clear()
        self._of.clear()

    def forget(self, number: int) -> None:
        self._spoke.pop(number, None)
        self._of.pop(number, None)

    def cries(self, body: Body, part: int = combat.TRUNK) -> bool:
        """Tell whether somebody who has just been hurt is heard; the dead with a hit neck are not."""
        if not body.health and part == combat.NECK:
            return False
        line = messages.INJURY_VOICE if body.health else messages.DEATH_VOICE
        return self._speaks(body, line, _CRY_AGAIN)

    def says(self, body: MapBody, line: int) -> None:
        """Let a soldier say one of the lines of those who fight, if he does and has not given up."""
        if self._fight.minds.is_defiant(body) and self._speaks(body, line, _AGAIN[line]):
            self._fight.broadcast(messages.spoken(body.number, line))

    def _speaks(self, body: Body, line: int, pause: float) -> bool:
        now, voice = monotonic(), self._voice(body)
        points = self._fight.points
        sets = () if points is None else points.voices
        metres = sets[voice].get(line) if voice < len(sets) else None
        if metres is None and isinstance(body, MapBody):
            return False  # Players have both cries in every voice.
        if now < self._said.get((voice, line), 0.0) or now < self._spoke.get(body.number, 0.0):
            return False
        # Also when nobody is there to hear it.
        self._said[voice, line], self._spoke[body.number] = now + pause, now + _SILENT_AFTER
        return metres is None or not isinstance(body, MapBody) or self._is_heard(body, metres)

    def _is_heard(self, body: MapBody, metres: float) -> bool:
        return any(
            peer.health and dist(peer.position, body.position) <= metres * _FARTHER
            for peer in self._fight.peers.values()
        )

    def _voice(self, body: Body) -> int:
        """A player gets any of the four voices for each life [CONFIRMED: static, 0x5AAC60; experiment].

        [UNKNOWN] When the program takes a certain one instead.
        """
        if isinstance(body, MapBody):
            return body.post.voices
        life, voice = self._of.get(body.number, (None, 0))
        if life != body.first_object:
            voice = self._fight.random.randint(*_OF_PLAYERS)
            self._of[body.number] = body.first_object, voice
        return voice
