"""A body on the map: its health, what it carries and where it is.

What shots, explosions and things on the ground need to know. Who controls it is not a matter for this module.
"""

from __future__ import annotations

from dataclasses import KW_ONLY, dataclass, field

from hd2server.session import combat, explosions, reports
from hd2server.session.loadout import (
    FIXED_PLACES,
    IN_BACKPACK,
    IN_BAGS,
    IN_HANDS,
    ON_HEAD,
    ON_SHOULDER,
    Loadout,
)
from hd2server.session.snapshot import PlayerState, Vector


@dataclass(slots=True)
class Body:
    number: int  # In the messages about who is hurt, drops something and so on.
    _: KW_ONLY
    loadout: Loadout | None = None
    first_object: int = 0
    items: dict[int, int] = field(default_factory=dict)  # Item number of each object.
    worn: dict[int, int] = field(default_factory=dict)  # Objects in the fixed places.
    packed: frozenset[int] = frozenset()  # Objects in the backpack.
    seat: tuple[int, int] | None = None  # The car, and the place in it.
    quick_throws: int = 0  # Grenades from the bags; which ones is not known.
    laying: int | None = None  # The mine that is being laid.
    yaw: float = 0.0  # Radians.
    pitch: float = 0.0
    position: Vector = (0.0, 0.0, 0.0)
    stance: int = 0
    is_moving: bool = False
    health: int = 0  # The dead have none.
    protected_until: float = 0.0

    def bagged_grenades(self) -> list[int]:
        """Return the grenades outside the hands, the ones thrown with the quick key too.

        Those in the backpack come first: the ones from the holsters count as thrown before them.
        """
        grenades = [
            number
            for number, item in self.items.items()
            if item in explosions.GRENADES and number != self.held
        ]
        return sorted(grenades, key=lambda number: number not in self.packed)

    def thrown(self) -> list[int]:
        """Return the grenades that count as thrown with the quick key; which ones is not known."""
        return self.bagged_grenades()[-self.quick_throws or len(self.items) :]

    @property
    def held(self) -> int | None:
        """The object in the hands."""
        return self.worn.get(IN_HANDS)

    @property
    def shouldered(self) -> int | None:
        return self.worn.get(ON_SHOULDER)

    @property
    def helmet(self) -> int | None:
        """Return the item number of the helmet, if one is worn."""
        item = self.items.get(self.worn.get(ON_HEAD, -1))
        return item if item in combat.HELMETS else None

    @property
    def has_helmet(self) -> bool:
        return self.helmet is not None

    @property
    def held_item(self) -> int | None:
        """Return the item number of what is in the hands."""
        return None if self.held is None else self.items[self.held]

    def use_up(self, number: int) -> None:
        """Take out of the equipment what was thrown, laid, dropped or given away."""
        del self.items[number]
        self.packed -= {number}
        self.worn = {place: own for place, own in self.worn.items() if own != number}
        if number == self.laying:
            self.laying = None

    def follow(self, state: PlayerState) -> None:
        """Remember where the client says that its player is."""
        if state.position is not None:
            self.position = state.position
        elif state.step is not None:
            x, y, z = (a + b for a, b in zip(self.position, state.step, strict=True))
            self.position = (x, y, z)
        self.is_moving = state.is_moving
        if state.stance is not None:
            self.stance = state.stance
        if state.yaw is not None:
            self.yaw = state.yaw
        if state.pitch is not None:
            self.pitch = state.pitch

    def place_of(self, number: int) -> int | None:
        """Return where in the equipment an object is, or None if it is not there."""
        if number not in self.items:
            return None
        if number in self.packed:
            return IN_BACKPACK
        return next((place for place, there in self.worn.items() if there == number), IN_BAGS)

    def move_item(self, move: reports.Handling) -> None:
        """Remember where everything is after a move."""
        for place in FIXED_PLACES:
            there = move.after(place, self.worn.get(place))
            if there is None or (place != move.end and there == move.item):
                self.worn.pop(place, None)
            else:
                self.worn[place] = there
        for number, start, end in (
            (move.item, move.start, move.end),
            (move.other, move.end, move.start),
        ):
            if number is None:
                continue
            if end == IN_BACKPACK:
                self.packed |= {number}
                self.items[number] = self.items.pop(number)  # The roster names it last.
            elif start == IN_BACKPACK:
                self.packed -= {number}
        if self.held != self.laying:
            self.laying = None

    def lose_health(self, lost: int) -> None:
        self.health = max(0, self.health - lost)
