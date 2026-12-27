"""What the game session knows about one player."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from time import monotonic

from hd2server.session import messages, reports
from hd2server.session.bodies import Body
from hd2server.session.datagram import Probe, Record, unwrap
from hd2server.session.loadout import Loadout
from hd2server.session.snapshot import PlayerState, Vector
from hd2server.udp import Address

# Local policy, per player and second: doors and chat lines, and states with an event. Unused
# allowance adds up to one burst, because a repeated datagram brings several records at once.
_MESSAGE_RATE, _MESSAGE_BURST = 10, 5
_EVENT_RATE, _EVENT_BURST = 40, 40


@dataclass(slots=True)
class Unacked:
    """A reliable record kept until the peer acknowledges it."""

    number: int
    record: Record
    update: bytes
    sent_at: float
    delay: float


@dataclass(slots=True)
class Allowance:
    """Limit how often one player can make the server write to all the others."""

    rate: float
    burst: float
    left: float = field(init=False)
    checked_at: float = field(init=False)

    def __post_init__(self) -> None:
        self.left, self.checked_at = self.burst, monotonic()

    def take(self) -> bool:
        now = monotonic()
        self.left = min(self.burst, self.left + (now - self.checked_at) * self.rate)
        self.checked_at = now
        if self.left < 1:
            return False
        self.left -= 1
        return True


@dataclass(slots=True)
class Peer(Body):
    """One player, from the DirectPlay connection until it ends; the number is the player slot."""

    dpnid: int
    name: bytes
    ip: str
    last_seen: float
    address: Address | None = None  # Unknown until the first game-session datagram.
    record_zero: bytes | None = None  # Built once; a repetition must not change it.
    things: int = 0  # What the client will report of the map in record 0; 0: not known.
    known_rules: int = 0  # Those in record 0, as numbers of a message.
    record_zero_sent_at: float = 0.0
    questions: int = 0  # Probes sent to measure the ping.
    asked: Probe | None = None  # The last of them, if it has no answer.
    asked_at: float = 0.0
    answer_time: int = 0  # Milliseconds that the last answer took.
    slow_checks: int = 0  # How often that was too long.
    is_administrator: bool = False
    password_after: float = 0.0  # No password is looked at before; the last one was wrong.
    active_at: float = 0.0  # When the player last did something.
    last_received: int = -1
    last_sent: int = 0  # Reliable record 0 opens the session.
    acked: int = -1
    other_round: bool = False  # The bit of this peer's present round.
    changed_map: bool = False  # The present round is the first one on a map.
    loaded: bool = False  # The client has the map and the roster is on its way.
    # What everybody was told since the map changed under a client that still loads the one before,
    # with the bit of the round.
    missed: list[tuple[bytes, bool]] = field(default_factory=list)
    team: int | None = None
    last_uniform: int = reports.AUTO_TEAM  # The side of the newest life, kept without one.
    spawn: messages.Spawn | None = None
    flying: int = 0  # Thrown grenades that did not go off yet.
    has_soldier: bool = False  # Alive or dead, from the first life of the round on.
    awaits_round: bool = False  # Has no life in this warm-up because the round began again.
    team_kills: int = 0  # In this round.
    score: messages.Score = field(default_factory=messages.Score)
    next_update_seq: int = 0
    message_allowance: Allowance = field(
        default_factory=lambda: Allowance(_MESSAGE_RATE, _MESSAGE_BURST)
    )
    # For the side and the first equipment, so that they do not count against the chat.
    choice_allowance: Allowance = field(
        default_factory=lambda: Allowance(_MESSAGE_RATE, _MESSAGE_BURST)
    )
    event_allowance: Allowance = field(default_factory=lambda: Allowance(_EVENT_RATE, _EVENT_BURST))
    last_state: int = -1  # Sequence of the newest state from the client.
    unacked: deque[Unacked] = field(default_factory=deque)
    # The reliable record that announces each player in the game to this peer, by slot.
    announced: dict[int, int] = field(default_factory=dict)
    # What takes some seconds, for ``Works``; another object for each time.
    work: object | None = None

    def begin_round(self, *, new_map: bool) -> None:
        """Forget what belongs to the round that is over; the client does the same."""
        if self.loaded or self.missed:
            self.other_round = not self.other_round
        self.changed_map = new_map
        self.has_soldier = False
        if self.loadout is not None:
            # The client asks for a new life when the round starts.
            self.health, self.awaits_round = 0, True
            self.loadout, self.first_object = self.loadout.emptied(), 0
            self.items, self.worn, self.packed, self.seat = {}, {}, frozenset(), None
            self.quick_throws, self.laying = 0, None
        if new_map:
            # The client chooses its team and equipment as if it had just joined.
            self.spawn, self.loadout, self.awaits_round = None, None, False
            self.announced.clear()

    @property
    def in_game(self) -> bool:
        """Tell whether the player has appeared, alive or not."""
        return self.spawn is not None

    @property
    def side(self) -> int:
        """The side of the uniform, before that the chosen team [CONFIRMED: experiment]."""
        if self.loadout is not None:
            return messages.ALLIES if self.loadout.is_allied else messages.AXIS
        return reports.AUTO_TEAM if self.team is None else self.team

    @property
    def knows_life(self) -> bool:
        """Tell whether the client has seen its latest spawn; older states are from before."""
        return self.acked >= self.announced.get(self.number, 0)

    def soldier(self) -> messages.Soldier | None:
        if self.loadout is None:
            return None
        # The original server does not show the players of the last round as dead.
        # Who only looks on has full health too, and the flag [CONFIRMED: experiment].
        looks_well = self.awaits_round or self.loadout.only_watches
        health = self.loadout.person.health if looks_well else self.health
        thrown = self.thrown()
        items = {number: item for number, item in self.items.items() if number not in thrown}
        return messages.Soldier(
            self.number,
            self.position,
            self.loadout,
            self.first_object,
            health,
            items,
            {place: number for place, number in self.worn.items() if number in items},
            self.seat,
            [number for number in items if number in self.packed],
        )

    def begin_life(
        self, spawn: messages.Spawn, place: Vector, loadout: Loadout, first_object: int
    ) -> None:
        """Appear at a start position with the equipment, whose objects get these numbers."""
        self.spawn, self.position = spawn, place
        self.yaw, self.pitch, self.stance = 0.0, 0.0, 0
        self.loadout, self.first_object = loadout, first_object
        self.last_uniform = messages.ALLIES if loadout.is_allied else messages.AXIS
        self.items = loadout.objects(first_object)
        self.worn = loadout.worn(first_object)
        self.packed = loadout.in_backpack(first_object)
        self.quick_throws, self.laying, self.seat = 0, None, None
        self.work = None
        self.health = 0 if loadout.only_watches else loadout.person.health
        self.has_soldier, self.awaits_round = True, False

    def is_moved_by(self, state: PlayerState) -> bool:
        """Tell whether the player does something. A client at rest repeats its place too.

        The server knows the place of somebody in a car by the car, not by the state.
        """
        return (
            state.is_active
            or (self.seat is None and state.position not in (None, self.position))
            or state.yaw not in (None, self.yaw)
            or state.pitch not in (None, self.pitch)
        )

    def acknowledge(self, ack: int) -> None:
        """Forget the records that the client has; an impossible number changes nothing."""
        ack = unwrap(ack, self.acked)
        if self.acked < ack <= self.last_sent:
            self.acked = ack
            while self.unacked and self.unacked[0].number <= ack:
                self.unacked.popleft()

    def receive(self, sequence: int) -> bool:
        """Tell whether a reliable record is the next one, and count it."""
        if unwrap(sequence, self.last_received) != self.last_received + 1:
            return False
        self.last_received += 1
        return True

    def is_newer_state(self, sequence: int) -> bool:
        """Tell late and repeated states from new ones, and remember the newest."""
        sequence = unwrap(sequence, self.last_state)
        if sequence <= self.last_state:
            return False
        self.last_state = sequence
        return True
