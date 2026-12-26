"""The soldiers of a map while a round runs: who is hidden, who lives, what their scripts do.

They do not think yet: a script that lets one walk stands still at that place until something else
happens to it. Evidence: docs/reference/cooperative.md.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import KW_ONLY, dataclass, replace
from math import dist
from random import Random
from struct import pack, unpack

from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING
from hd2server.gamefiles.script_language import Value
from hd2server.session import messages
from hd2server.session.bodies import Body
from hd2server.session.loadout import FIXED_PLACES
from hd2server.session.map_soldiers import NO_NUMBER, MapSoldier, Stationed
from hd2server.session.maps import SpawnPoints
from hd2server.session.peer import Peer
from hd2server.session.script_machine import FOREVER, PASS, Machine, Script
from hd2server.session.snapshot import encode_snapshots, lying_at, standing
from hd2server.session.world import World

# The part of the health that is left for ``coopdifficulty`` 1 and 2; 3 and 4 leave all of it.
_HEALTH = {1: 0.7, 2: 0.85}
_TOO_LATE = 1.0  # Seconds that are not made up for when the server stood still; local policy.
_PLACE_INTERVAL = 20  # States between two with the place; local policy, about once a second.
_STANCES = {
    "human_setmode_stand": STANDING,
    "human_setmode_crouch": CROUCHING,
    "human_setmode_lie": LYING,
}
# What takes a soldier time that is not known here, because it does not move yet.
_UNFINISHED = frozenset(
    {
        "human_attack",
        "human_attackmove",
        "human_drive",
        "human_drivenearplayer",
        "human_move",
        "human_movefromframe",
        "human_moverandomradius",
        "human_movetoframe",
        "human_turnat",
        "human_turnatnearestplayer",
    }
)


def _single(number: float) -> float:
    (rounded,) = unpack("<f", pack("<f", number))
    return float(rounded)


@dataclass(slots=True, eq=False)
class MapBody(Body):
    """A soldier of the map; the number is that of the thing."""

    _: KW_ONLY
    post: Stationed
    is_hidden: bool = False
    was_woken: bool = False

    @property
    def side(self) -> int:
        return self.post.soldier.side

    @classmethod
    def at(cls, post: Stationed, difficulty: int) -> MapBody:
        soldier = post.soldier
        health = soldier.health
        # A 32-bit factor, as in the original. The two with a number in a recording kept all.
        if difficulty in _HEALTH and soldier.soldier == NO_NUMBER:
            health = int(health * _single(_HEALTH[difficulty]))
        return cls(
            soldier.entity,
            post=post,
            items={thing.object: thing.item for thing in soldier.items},
            worn={t.place: t.object for t in soldier.items if t.place in FIXED_PLACES},
            position=post.position,
            yaw=post.yaw,
            health=health,
        )


class Troops:
    """All soldiers of the map, and the ``Game`` that their scripts act on."""

    def __init__(self, peers: Mapping[int, Peer], broadcast: Callable[[bytes], None]) -> None:
        self._peers = peers  # The host's own, by connection number.
        self._broadcast = broadcast
        self._points: SpawnPoints | None = None
        self.bodies: dict[int, MapBody] = {}  # By entity.
        self._by_name: dict[str, MapBody] = {}
        self._machine: Machine | None = None
        self._next: float | None = None
        self._saved: dict[Value, Value] = {}
        self._news: dict[int, bool] = {}  # Who was hidden or shown in this pass.
        self._states = 0
        self._random = Random()
        self._difficulty = 3

    def set_difficulty(self, number: int) -> None:
        """Take ``coopdifficulty``, 1 to 4; it counts from the next beginning of the map on."""
        self._difficulty = number

    def set_points(self, points: SpawnPoints | None) -> None:
        self._points = points
        self.clear()

    def clear(self) -> None:
        """Put everybody back for a new round."""
        points = self._points
        posts = () if points is None else points.posts
        self.bodies = {post.soldier.entity: MapBody.at(post, self._difficulty) for post in posts}
        self._by_name = {body.post.name: body for body in self.bodies.values()}
        self._machine = Machine(points.programs, self) if points and points.programs else None
        self._next = None
        self._saved.clear()
        self._news.clear()

    def equipment(self) -> bytes | None:
        """Give everybody the things of the files again, for clients who begin the map again."""
        soldiers = [body.post.soldier for body in self.bodies.values()]
        return messages.new_equipment(soldiers) if soldiers else None

    def awake(self) -> list[MapBody]:
        """Return who can be seen and hit."""
        return [body for body in self.bodies.values() if body.health and not body.is_hidden]

    def advance(self, now: float) -> None:
        """Make the passes through the scripts that are due."""
        if self._machine is None:
            return
        if self._next is None or now - self._next > _TOO_LATE:
            self._next = now
        while self._next <= now:
            self._next += PASS
            self._machine.go_through()
            if self._news:
                self._broadcast(messages.hidden(self._news))
                self._news.clear()

    def died(self, body: MapBody) -> None:
        """Let the script of a soldier know."""
        if self._machine is not None:
            self._machine.happen(body.post.name, "ondeath")

    def states(self) -> bytes | None:
        """Return the states of everybody who can be seen; they only stand there."""
        awake = self.awake()
        if not awake or self._points is None:
            return None
        self._states += 1
        geometry = self._points.geometry
        placed = self._states % _PLACE_INTERVAL == 1
        return encode_snapshots(
            (
                body.number,
                *standing(body.stance, (geometry, body.position, body.yaw) if placed else None),
            )
            for body in awake
        )

    def now(self, world: World) -> World:
        """Return the world for somebody who joins, with the soldiers as they are."""
        if not self.bodies or self._points is None:
            return world
        geometry = self._points.geometry
        things = []
        for thing in world.things:
            if isinstance(thing, MapSoldier):
                body = self.bodies[thing.entity]
                thing = replace(  # noqa: PLW2901
                    thing,
                    health=body.health,
                    items=tuple(item for item in thing.items if item.object in body.items),
                    is_hidden=body.is_hidden,
                    was_woken=body.was_woken,
                    body=None if body.health else lying_at(geometry, body.position),
                )
            things.append(thing)
        return replace(world, things=tuple(things))

    # --- What the scripts ask and do ---------------------------------------

    def call(self, script: Script, name: str, arguments: tuple[Value, ...]) -> Value | None:
        first = arguments[0] if arguments else 0
        second = arguments[1] if len(arguments) > 1 else 0
        match name:
            case "_loadgamevalue":
                return self._saved.get(first, 0)
            case "savegamevalue":
                self._saved[first] = second
            case "_spgetgamedifficulty":
                return self._difficulty
            case "_randomint":
                # [CONFIRMED: static, 0x43F320] The rest of a division by the number.
                most = first if isinstance(first, int) else 0
                return self._random.randrange(most) if most > 0 else 0
            case "_playerinrange":
                return int(self._is_player_near(script.thing, first))
            case "human_setmode_stand" | "human_setmode_crouch" | "human_setmode_lie":
                if (body := self._by_name.get(script.thing)) is not None:
                    body.stance = _STANCES[name]
            case "human_suspend":
                self._hide(script.thing, bool(first))
            case "sendsignal":
                if self._machine is not None and isinstance(second, int):
                    self._machine.signal(str(first), second)
        return None

    def seconds(self, script: Script, name: str, arguments: tuple[Value, ...]) -> float:
        if name == "delay" and arguments and not isinstance(arguments[0], str):
            return arguments[0] / 1000
        return FOREVER if name in _UNFINISHED else 0.0

    def _is_player_near(self, thing: str, metres: Value) -> bool:
        place = None if self._points is None else self._points.stands.get(thing)
        if place is None or isinstance(metres, str):
            return False
        return any(
            peer.health and dist(peer.position, place) < metres for peer in self._peers.values()
        )

    def _hide(self, name: str, is_hidden: bool) -> None:
        body = self._by_name.get(name)
        if body is None or not body.health or body.is_hidden == is_hidden:
            return
        body.is_hidden = is_hidden
        body.was_woken |= not is_hidden
        self._news[body.number] = is_hidden
