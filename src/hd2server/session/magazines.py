"""What is in the weapons of the players, and which of their shots count."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hd2server.session.fight import Fight
    from hd2server.session.peer import Peer
    from hd2server.session.snapshot import Load, Shot


class Magazines:
    """The rounds in each weapon, by the number of the object: they stay in it when it changes hands."""

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._left: dict[int, int] = {}  # Of the weapons that are not full.

    def clear(self) -> None:
        self._left.clear()

    def forget(self, objects: range) -> None:
        """Take these numbers for new things, which are full."""
        for number in self._left.keys() & set(objects):
            del self._left[number]

    def takes_shot(self, shooter: Peer, shot: Shot) -> bool:
        """Take a round out of the weapon in the hands; tell whether it can have fired.

        [CONFIRMED: static, 0x53A120] The pause is compared with the time that the client gives.
        """
        weapon, item = shooter.held, shooter.held_item
        known = None if item is None else self._fight.things.table.get(item)
        if weapon is None or item is None or known is None:
            return True  # Without the game's files nobody knows better.
        if shot.tenths * 100 < round(known.pause * 1000):
            return False
        room = self._room(item)
        if room is None:
            return True
        left = self._left.get(weapon, room)
        if left:
            self._left[weapon] = left - 1
        return left > 0

    def load(self, body: Peer, load: Load) -> None:
        """Load the weapon in the hands; what is used up for it is gone from the bags.

        [CONFIRMED: experiment] The weapon is loaded too when the client names something that is not there.
        That it takes no more than a magazine of the table is local policy: the original believes 200.
        """
        if load.magazine in body.items and load.magazine not in body.worn.values():
            body.use_up(load.magazine)
        if body.held is None or body.held_item is None:
            return
        room = self._room(body.held_item)
        # Local policy: what has no ammunition, a Panzerfaust, cannot be loaded.
        if room is not None and self._fight.things.table[body.held_item].ammunition is not None:
            self._left[body.held] = min(load.rounds, room)

    def _room(self, item: int) -> int | None:
        """Return how many rounds go into a weapon, if the table tells."""
        table = self._fight.things.table
        known = table.get(item)
        if known is None:
            return None
        ammunition = known.ammunition
        if ammunition is None and known.launch is not None:
            return 1  # [CONFIRMED: experiment] A Panzerfaust fires once.
        magazine = None if ammunition is None else table.get(ammunition)
        return None if magazine is None else magazine.rounds or None
