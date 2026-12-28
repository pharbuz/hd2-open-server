"""What the scripts of a map ask about the map and do on it.

``script_machine`` knows the language and when each step comes; here are the calls. One that is not
known here does nothing, and a condition that needs its answer does not hold: that is how it is with
everything about a fight. Evidence: docs/reference/cooperative.md, "What the
scripts ask and do".
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from math import dist
from random import Random
from typing import TYPE_CHECKING

from hd2server.gamefiles.script_language import Value
from hd2server.gamefiles.sounds import NO_SPEECH_LENGTH
from hd2server.session import explosions, gunners, script_calls
from hd2server.session.bodies import Body
from hd2server.session.explosions import Explosive
from hd2server.session.messages import ALLIES, AXIS, Animation
from hd2server.session.peer import Peer
from hd2server.session.script_machine import FOREVER, PASS, Machine, Script
from hd2server.session.snapshot import Vector
from hd2server.session.world import FIRST_ENTITY, World

if TYPE_CHECKING:
    from hd2server.session.fight import Fight

_TOO_LATE = 1.0  # Seconds that are not made up for when the server stood still; local policy.
_THOUSANDTHS = 1000  # Of a second, a metre and a unit of power.
_KNEE = 0.5  # Metres above the ground at which a wall counts for a step aside; local policy.
_NOWHERE = 1000  # Metres to somebody dead [CONFIRMED: static, 0x43F320].
_PLAYER = "player "  # Before the slot, where a script keeps somebody in a variable.
_ENEMY = 2  # The party.

# [CONFIRMED: static, 0x443B50] The script goes on when the soldier is there. As long as nobody
# fights, an attack is a walk like the others [CONFIRMED: experiment on Libya1].
_WALKS = frozenset(
    {
        "human_attackmove",
        "human_move",
        "human_movefromframe",
        "human_moverandomradius",
        "human_movetoframe",
    }
)
_NEAR_POINT = 5.0  # Metres to the point that belongs to a place [CONFIRMED: static, 0x443B50].


class MapScripts:
    """The scripts of a map, and the ``Game`` that they act on."""

    def __init__(self, fight: Fight) -> None:
        self._fight = fight
        self._machine: Machine | None = None
        self._next: float | None = None
        self._saved: dict[Value, Value] = {}
        self._silent: set[str] = set()  # Sounds that everybody has been told are off.
        self._sounds: list[str] = []  # Those that a script has set so far, the last new one first.
        self._random = Random()

    def clear(self) -> None:
        """Let all scripts begin again."""
        points = self._fight.points
        self._machine = Machine(points.programs, self) if points and points.programs else None
        self._next = None
        self._saved.clear()
        self._sounds = [] if points is None else list(points.world.sounds)
        self._silent = {name.lower() for name in self._sounds}

    def advance(self, now: float) -> None:
        """Make the passes that are due."""
        if self._next is None or now - self._next > _TOO_LATE:
            self._next = now
        walked = self._fight.troops.walk(now, self._fight.doors, self._is_open)
        for thing, errand in (*walked, *self._fight.drivers.go(now)):
            self.go_on(thing, errand)
        while self._next <= now:
            self._next += PASS
            self.go_through()

    def _is_open(self, start: Vector, end: Vector) -> bool:
        """Tell whether somebody can step from one place to another beside him."""
        walls = self._fight.walls
        x, y, z = start
        return walls is None or explosions.is_clear(
            walls, (x, y + _KNEE, z), (end[0], y + _KNEE, end[2])
        )

    def go_on(self, thing: str, errand: object) -> None:
        """Let a script go on that waits for something that will not end any more."""
        if self._machine is not None:
            self._machine.go_on(thing, errand)

    def go_through(self) -> None:
        """Make one pass."""
        self._fight.senses.go_through()
        if self._machine is not None:
            self._machine.go_through()
            for thing, attack in self._fight.attacks.go(self._machine.waits_for):
                self._machine.go_on(thing, attack)
        self._fight.minds.go_through()
        self._fight.doors.go_through()
        if self._machine is not None:
            self._fight.troops.tell()

    def happen(self, entity: int, event: str) -> None:
        """Let the script of a thing or a soldier know its end, ``ondeath``, or its use, ``onuse``."""
        points = self._fight.points
        if self._machine is None or points is None:
            return
        for name, number in points.entities.items():
            if number == entity:
                self._machine.happen(name, event)

    def break_down(self, thing: str) -> None:
        """Let the script of a piece of scenery know that it breaks; it has no number."""
        if self._machine is not None:
            self._machine.happen(thing, "ondeath")

    # --- The calls ---------------------------------------------------------

    def call(self, script: Script, name: str, arguments: tuple[Value, ...]) -> Value | None:
        if name.startswith("_"):
            return self._answer(script, name, arguments)
        self._do(script, name, arguments)
        return None

    def seconds(self, script: Script, name: str, arguments: tuple[Value, ...]) -> float:
        match name, arguments:
            case "delay", (int() | float() as milliseconds, *_):
                return milliseconds / _THOUSANDTHS
            case "frm_morphspeechdelayed", (_, line, *_) if self._fight.points is not None:
                lengths = self._fight.points.speeches
                return lengths.get(line, NO_SPEECH_LENGTH) if isinstance(line, int) else 0.0
        return FOREVER if script.errand is not None else 0.0

    def _answer(self, script: Script, name: str, arguments: tuple[Value, ...]) -> Value | None:
        """[CONFIRMED: static, 0x43F320] Answer a question; ``None`` for one that is not known."""
        match name, arguments:
            case "_loadgamevalue", (number,):
                return self._saved.get(number, 0)
            case "_spgetgamedifficulty", ():
                return self._fight.troops.difficulty
            case "_randomint", (int() as most,):
                # The rest of a division by the number.
                return self._random.randrange(most) if most > 0 else 0
            case "_actor_getstate", (str() as thing,):
                return self._state(thing)
            case "_getalarmtype", ():
                body = self._fight.troops.named(script.thing)
                return None if body is None else body.alarm
            case "_frameinrange", (str() as thing,):
                return self._distance(script.thing, thing)
            case "_playerinrange", (int() | float() as metres,):
                here = self._place(script.thing)
                return None if here is None else sum(p < metres for p in self._distances(here))
            case "_enemyinrange", (str() as thing, int() | float() as metres):
                here = self._place(thing)
                return int(here is not None and self._is_enemy_near(here, metres))
            case "_playerinbox", (str() as thing,):
                points = self._fight.points
                stand = None if points is None else points.stands.get(thing)
                return int(
                    stand is not None and any(stand.holds(peer.position) for peer in self._living())
                )
            case "_mp_allteammembersareinrange", (team, int() | float() as metres):
                distances = self._team_distances(script, team)
                return int(bool(distances) and max(distances, default=0.0) <= metres)
            case "_mp_isteammemberinrange", (team, int() | float() as metres):
                return int(min(self._team_distances(script, team), default=metres) < metres)
            case "_mp_isiteminteaminventory", (team, item):
                for peer in self._living():
                    if peer.team == _side(team) and item in peer.items.values():
                        return f"{_PLAYER}{peer.number}"
                return 0
        return None

    def _do(self, script: Script, name: str, arguments: tuple[Value, ...]) -> None:
        """[CONFIRMED: static, 0x435E50] Do what a script calls."""
        fight = self._fight
        match name, arguments:
            case "savegamevalue", (number, value):
                self._saved[number] = value
            case "sendsignal", (str() as thing, int() as number):
                if self._machine is not None:
                    self._machine.signal(thing, number)
            case "setobjectivestatus", (int() as number, int() as status):
                fight.occupation.set_objective(number, status)
            case "mp_enablespawnzone", (str() as zone, side):
                entity = self._entity(zone.lower())
                if entity is not None:
                    fight.occupation.give(entity, _side(side))
            case "setactorstate", (str() as thing, int() as state):
                self._set_state(thing, state)
            case "door_lock", (str() as thing, locked):
                if (entity := self._entity(thing)) is not None:
                    fight.doors.lock(entity, is_locked=bool(locked))
            case (
                "setalarmtype" | "human_setalarm" | "human_setsightrange" | "human_sethearrange"
            ), _:
                self._set_sense(script.thing, name, arguments)
            case "endscript", ():
                if (soldier := fight.troops.named(script.thing)) is not None:
                    soldier.has_senses = True  # [CONFIRMED: static, 0x598E30]
                    fight.minds.begin(soldier)
            case "human_kill", (str() as thing, *_):
                self._kill(thing)
            case "human_killallinbox", (str() as thing, *_):
                stand = None if fight.points is None else fight.points.stands.get(thing)
                for body in fight.everybody() if stand is not None else ():
                    if stand is not None and body.health and stand.holds(body.position):
                        fight.kill(body)
            case "makeexplosion", (str() as thing, int() as power, int() as radius):
                self._explode(script, thing, Explosive(power / _THOUSANDTHS, radius / _THOUSANDTHS))
            case "car_setfuel", (str() as thing, int() | float() as fuel):
                if (entity := self._entity(thing)) is not None:
                    fight.vehicles.set_fuel(entity, fuel / 10)
            case _ if name in _WALKS:
                self._walk(script, name, arguments)
            case "human_setanim", (str() as animation, int() as one, int() as two, goes_on):
                # Two per cent signs are one, as in all texts of the scripts.
                shown = Animation(animation.replace("%%", "%"), (one, two), goes_on=bool(goes_on))
                fight.troops.play(script.thing, shown)
            case "frm_switchfacetexture", (str() as thing, str() as texture):
                fight.troops.set_face(thing, texture)
            case "item_teleport", (str() as model, str() as thing):
                stand = None if fight.points is None else fight.points.stands.get(thing)
                if stand is not None:
                    fight.things.move(model, stand)
            case "human_turnat", (str() as thing, *_):
                fight.troops.turn(script.thing, self._place(thing))
            case "human_boardvehicle", (str() as thing, is_in, int() as seat, *_):
                if (soldier := fight.troops.named(script.thing)) is None:
                    return
                if is_in:
                    gunners.get_in(fight, soldier, self._entity(thing.lower()), seat)
                else:
                    gunners.get_out(fight, soldier)
            case "human_attack", (str() as thing, int() | float() as milliseconds, *_):
                if (soldier := fight.troops.named(script.thing)) is not None:
                    script.errand = fight.attacks.order(
                        soldier, lambda: self._middle(thing), milliseconds / _THOUSANDTHS
                    )
            case "human_drive", (str() as point, int() | float() as speed, *_):
                if (soldier := fight.troops.named(script.thing)) is not None:
                    script.errand = fight.drivers.order(soldier, point, speed)
            case "human_drivenearplayer", (int() | float() as speed, *_):
                if (soldier := fight.troops.named(script.thing)) is not None:
                    places = [peer.position for peer in self._living()]
                    script.errand = fight.drivers.order_near(soldier, places, speed)
            case "human_turnatnearestplayer", _:
                if (here := self._place(script.thing)) is not None:
                    places = [peer.position for peer in self._living()]
                    nearest = min(places, key=lambda one: dist(one, here), default=None)
                    fight.troops.turn(script.thing, nearest)
            case _:
                if not self._tell(name, arguments):
                    first = arguments[0] if arguments else 0
                    fight.troops.do(script.thing, name, first)

    def _set_sense(self, thing: str, name: str, arguments: tuple[Value, ...]) -> None:
        """Do what a script says about what its soldier notices."""
        if (body := self._fight.troops.named(thing)) is None:
            return
        match name, arguments:
            case "setalarmtype", (int() as kinds, is_on, *_):
                self._fight.senses.heed(body, kinds, is_on=bool(is_on))
            case "human_setalarm", (False | 0, *_):
                self._fight.senses.end_alarm(body)
            case "human_setsightrange", (int() | float() as metres, *_):
                body.sight = metres
            case "human_sethearrange", (int() | float() as metres, *_):
                body.hearing = metres

    def _walk(self, script: Script, name: str, arguments: tuple[Value, ...]) -> None:
        """[CONFIRMED: static, 0x443B50] Send a soldier to a point of the ways, and let the script wait.

        Without such a point it goes on, and so does a walk from before.
        """
        points = self._fight.points
        here = self._place(script.thing)
        if points is None or here is None:
            return
        ways, end = points.ways, None
        match name, arguments:
            case ("human_move" | "human_attackmove"), (str() as point, *_):
                end = ways.named(point)
            case ("human_movetoframe" | "human_movefromframe"), (
                str() as thing,
                int() | float() as metres,
            ):
                if (there := self._place(thing)) is not None:
                    start = there if name == "human_movetoframe" else here
                    away = dist(here, there) or 1.0
                    x, y, z = (
                        a + (b - c) / away * metres
                        for a, b, c in zip(start, here, there, strict=True)
                    )
                    end = ways.nearest((x, y, z), _NEAR_POINT)
            case "human_moverandomradius", (int() | float() as metres, *_):
                if (start_point := ways.nearest(here)) is not None:
                    end = self._random.choice(ways.within(start_point, metres))
        soldier = self._fight.troops.named(script.thing)
        if end is None:
            return
        if soldier is not None and soldier.seat is not None:
            # [CONFIRMED: experiment] At a gun he does not go, and his script never comes past this.
            script.errand = soldier.seat
        else:
            script.errand = self._fight.troops.send(script.thing, end)

    def _tell(self, name: str, arguments: tuple[Value, ...]) -> bool:
        """Do what only the clients show; False if it is something else."""
        match name, arguments:
            case "frm_seton", (str() as thing, is_on):
                if not is_on and thing in self._silent:
                    return True  # The roster or the beginning of the map has said so.
                self._silent.discard(thing)
                if (shown := self._written(thing)) is not None:
                    self._remember(thing, shown)
                    self._fight.broadcast(script_calls.frame_on(shown, is_on=bool(is_on)))
            case (
                ("frm_morphspeech" | "frm_morphspeechdelayed"),
                (str() as thing, int() as line, int() as first, int() as second),
            ):
                if (shown := self._written(thing)) is not None:
                    self._fight.broadcast(script_calls.speech(shown, line, (first, second)))
            case "frm_setlightmap", (str() as thing, int() as number):
                if (shown := self._written(thing)) is not None:
                    self._fight.broadcast(script_calls.light_map(shown, number))
            case "frm_setgrouplightmap", (str() as group, int() as number):
                self._fight.broadcast(script_calls.group_light_map(group, number))
            case "frm_createparticle", (int() as number, str() as thing):
                if (shown := self._written(thing)) is not None:
                    self._fight.broadcast(script_calls.particle(number, shown))
            case "thunderstorm_mp", (int() as milliseconds,):
                self._fight.broadcast(script_calls.lightning(milliseconds))
            case "subtitles_seton", (is_on, *_):
                self._fight.broadcast(script_calls.subtitles_on(is_on=bool(is_on)))
            case "subtitles_settext", (int() as number, *_):
                self._fight.broadcast(script_calls.subtitles_text(number))
            case _:
                return False
        return True

    # --- Things ------------------------------------------------------------

    def _entity(self, name: str) -> int | None:
        return None if self._fight.points is None else self._fight.points.entities.get(name)

    def now(self, world: World) -> World:
        """Return the world with the sounds that scripts have set, for somebody who joins.

        All are told to be off, also one that plays [CONFIRMED: experiment, Africa2 and Burma1].
        """
        return replace(world, sounds=tuple(self._sounds))

    def _remember(self, thing: str, shown: str) -> None:
        points = self._fight.points
        if points is not None and points.stands[thing].is_sound and shown not in self._sounds:
            self._sounds.insert(0, shown)

    def _written(self, name: str) -> str | None:
        """Return a name with the capitals of the map; ``None`` if there is no such thing."""
        points = self._fight.points
        stand = None if points is None else points.stands.get(name)
        return None if stand is None else stand.name

    def _place(self, name: str) -> Vector | None:
        """Return where something is now."""
        if name.startswith(_PLAYER):
            peer = self._fight.peers.get(int(name.removeprefix(_PLAYER)))
            return None if peer is None else peer.position
        entity = self._entity(name)
        if entity is not None:
            if (body := self._fight.troops.bodies.get(entity)) is not None:
                return body.position
            if (car := self._fight.vehicles.car(entity)) is not None:
                return car.position
        points = self._fight.points
        stand = None if points is None else points.stands.get(name)
        return None if stand is None else stand.position

    def _middle(self, name: str) -> Body | Vector | None:
        """Return whom or what a soldier attacks: somebody, or the middle of a thing."""
        if name.startswith(_PLAYER):
            return self._fight.peers.get(int(name.removeprefix(_PLAYER)))
        entity = self._entity(name)
        if entity is not None and (body := self._fight.troops.bodies.get(entity)) is not None:
            return body
        points = self._fight.points
        stand = None if points is None else points.stands.get(name)
        if stand is None or stand.box is None:
            return self._place(name)
        x, y, z = ((a + b) / 2 for a, b in zip(*stand.box, strict=True))
        return x, y, z

    def _state(self, name: str) -> int | None:
        """Return the state of a thing; 0 for one that is gone, and for a name without a thing."""
        entity, fight = self._entity(name), self._fight
        if entity is None:
            return 0
        if (body := fight.troops.bodies.get(entity)) is not None:
            return int(body.health > 0)  # Also while it is hidden [CONFIRMED: experiment].
        if (car := fight.vehicles.car(entity)) is not None:
            return int(not car.is_wrecked)
        if (door := fight.doors.state(entity)) is not None:
            return door
        return fight.charges.state(entity)

    def _set_state(self, name: str, state: int) -> None:
        entity = self._entity(name)
        if entity is None or self._fight.doors.move(entity, opening=bool(state)):
            return
        self._fight.charges.set_state(entity, state)

    def _kill(self, name: str) -> None:
        entity = self._entity(name)
        if entity is None:
            return
        if (body := self._fight.troops.bodies.get(entity)) is None:
            self._fight.charges.destroy(entity)
        elif body.health:
            self._fight.kill(body)

    def _explode(self, script: Script, name: str, explosive: Explosive) -> None:
        """[CONFIRMED: static, 0x7282C0] No client is told; what it hurts is."""
        place, own = self._place(name), self._entity(script.thing)
        bombs = () if self._fight.points is None else self._fight.points.bombs
        if own is not None and any(b.power and b.index == own - FIRST_ENTITY for b in bombs):
            return  # It has exploded without its script.
        if place is not None:
            self._fight.blasts.explode(place, explosive, None)

    # --- People ------------------------------------------------------------

    def _living(self) -> list[Peer]:
        """Return the players who live, the last slot first like the original."""
        peers = self._fight.peers
        return [peers[slot] for slot in sorted(peers, reverse=True) if peers[slot].health]

    def _distances(self, here: Vector) -> Iterator[float]:
        return (dist(peer.position, here) for peer in self._living())

    def _distance(self, here: str, there: str) -> int | None:
        """Return the whole metres between two things."""
        entity, fight = self._entity(there), self._fight
        body = None if entity is None else fight.troops.bodies.get(entity)
        a, b = self._place(here), self._place(there)
        if body is not None and not body.health:
            return _NOWHERE
        if there.startswith(_PLAYER) and there not in {
            f"{_PLAYER}{peer.number}" for peer in self._living()
        }:
            return _NOWHERE
        return None if a is None or b is None else int(dist(a, b))

    def _is_enemy_near(self, here: Vector, metres: float) -> bool:
        return any(
            body.health and body.post.party == _ENEMY and dist(body.position, here) < metres
            for body in self._fight.troops.bodies.values()
        )

    def _team_distances(self, script: Script, team: Value) -> list[float]:
        """Return how far a side is; nothing while one of it is dead who can come again."""
        here, fight = self._place(script.thing), self._fight
        for peer in fight.peers.values():
            if peer.loadout is not None and not peer.health and fight.occupation.can_return(peer):
                return []
        if here is None:
            return []
        return [dist(peer.position, here) for peer in self._living() if peer.team == _side(team)]


def _side(team: Value) -> int:
    return ALLIES if team else AXIS
