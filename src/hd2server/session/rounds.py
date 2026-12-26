"""The rounds on one map: what ends them, and how the map begins again."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from enum import Enum, auto
from time import monotonic

from hd2server.session import messages
from hd2server.session.fight import Fight
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer
from hd2server.session.reports import AUTO_TEAM
from hd2server.session.settings import MapSettings, SessionSettings
from hd2server.session.sides import Sides
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import Ground, World

# The clock of the whole map runs ahead of the round's by the original server's warm-up.
_WARM_UP = 10.1  # seconds
# From the end of a round to the restart, and from there to the start of the next round. The
# original server took 5.0 to 5.1 s (7.9 s in one recording) and 10.2 s.
_BREAK = 5.1  # seconds
_RESTART_WARM_UP = 10.2  # seconds
_LOG = logging.getLogger(__name__)


class Phase(Enum):
    PLAYING = auto()
    OVER = auto()  # The clients show the scoreboard.
    WARM_UP = auto()  # The clients count down to the next round.


class Rounds:
    """The clock of the map; it begins when the first player has loaded the map."""

    def __init__(
        self,
        peers: Mapping[int, Peer],
        broadcast: Callable[[bytes], None],
        fight: Fight,
        vehicles: Vehicles,
        occupation: Occupation,
        sides: Sides,
    ) -> None:
        self._peers = peers  # The host's own, by connection number.
        self._broadcast = broadcast
        self._fight = fight
        self._vehicles = vehicles
        self._occupation = occupation
        self._sides = sides
        self.phase = Phase.PLAYING
        self.started_at: float | None = None  # None: nobody plays.
        self._phase_ends_at = 0.0  # Unless playing.
        self._final_time = 0.0  # Of the round that is over, in seconds.
        self.minutes = 0  # What ends a round; 0: nothing.
        self.points = 0
        self.count = 0  # How many are played on a map; 0: no end.
        self.over = 0  # How many ended on this map.
        self.next_object = 0  # Given to the next thing; the numbers begin again with the map.
        # Called after the last round on the map, until it selects the next map.
        self.on_map_over: Callable[[], None] | None = None
        self._round_count: int | None = None  # As in the rules; None before the first ones.
        self._warm_up = 10  # seconds; a rule.
        self._delay = _WARM_UP, _RESTART_WARM_UP
        self._ahead = _WARM_UP  # Of the clock of the map, before that of this round.
        self._leaving = False  # The administrator does not want to wait for that.

    def set_rules(self, rules: SessionSettings) -> None:
        """Let other limits count from now on, also in a round that runs."""
        # Minutes, and points of one player or, on a map with zones, of a side; 0: nothing.
        self.minutes, self.points = rules.round_limit, rules.point_limit
        if not self._occupation.has_time_limit:
            self.minutes = 0
        if self._round_count is None:
            self.count = rules.round_count
        elif self._round_count != rules.round_count:
            # The operator's 0 means no end. The original's ends the map with this round
            # [CONFIRMED: static, 0x6DBCD0], and so does the administrator's.
            self.count = max(1, rules.round_count)
        self._round_count = rules.round_count
        self._set_warm_up(rules.warmup)

    def _set_warm_up(self, seconds: int) -> None:
        """Change the time before a round, also when it runs already [experiment]."""
        change, self._warm_up = seconds - self._warm_up, seconds
        self._delay = self._delay[0] + change, self._delay[1] + change
        if self.phase is Phase.WARM_UP:
            self._phase_ends_at += change

    def set_map(self, map_settings: MapSettings) -> None:
        """Begin the map just given to the others; connected players go there at once."""
        self.over, self._leaving = 0, False
        self.next_object = self.first_object
        if self.started_at is not None:
            self._move_players(monotonic(), map_settings)

    def begin(self) -> None:
        """Start the clock for the first player, like joining the original after its warm-up."""
        self.started_at, self._ahead = monotonic(), self._delay[0]
        self._occupation.clear()
        self._occupation.begin_round(self.started_at)

    def forget(self) -> None:
        """Put everything back when nobody is left."""
        self.phase, self.started_at, self.over = Phase.PLAYING, None, 0
        self._leaving = False
        self.next_object = self.first_object
        self._occupation.begin_map()
        self._fight.clear()
        self._vehicles.clear()

    @property
    def first_object(self) -> int:
        """The first object number after those of the map's own items."""
        return 0 if self._world is None else self._world.object_count

    @property
    def _world(self) -> World | None:
        return None if self._fight.points is None else self._fight.points.world

    @property
    def elapsed(self) -> float | None:
        """The clock in seconds, or None while nobody plays."""
        return None if self.started_at is None else self.time(monotonic())

    def time(self, now: float) -> float:
        """Return the seconds of this round, none in the warm-up."""
        if self.phase is Phase.OVER:
            return self._final_time
        if self.phase is Phase.WARM_UP or self.started_at is None:
            return 0.0
        elapsed = now - self.started_at
        return min(elapsed, 60.0 * self.minutes) if self.minutes else elapsed

    def clock(self, now: float) -> bytes:
        """The message with both clocks and all scores."""
        started = now if self.started_at is None else self.started_at
        return messages.clock(
            int(1000 * self.time(now)),
            int(1000 * (now - started + self._ahead)),
            [(peer.number, peer.score) for peer in self._peers.values() if peer.in_game],
            self._occupation.side_scores,
        )

    def advance(self, now: float) -> None:
        """End the round at its limits, begin the map again and start the next round."""
        if self.started_at is None:
            return  # Nobody plays.
        if self._leaving and self.on_map_over is not None:
            self.on_map_over()
            return
        if self._world is None:
            return  # Nobody can play on this map.
        if self.phase is Phase.PLAYING:
            played = now - self.started_at
            if self._occupation.is_on:
                decided = self._occupation.advance(now, played + self._ahead, self.points)
            else:
                best = max((peer.score.points for peer in self._peers.values()), default=0)
                decided = self.points != 0 and self.points <= best
            if decided or 0 < 60 * self.minutes <= played:
                self._end_round(now)
        elif self.phase is Phase.OVER and now < self._phase_ends_at:
            self._occupation.count_points(now)
        elif now >= self._phase_ends_at:
            if self.phase is Phase.WARM_UP:
                self._start_round(now)
            elif self.on_map_over is not None and 0 < self.count <= self.over:
                self.on_map_over()  # Nothing changes while it still reads the map.
            else:
                self._restart_map(now)

    def restart(self, now: float) -> bool:
        """Begin the map again at once; False if nobody can play.

        That the round which is left does not count is this server's choice.
        """
        if self.started_at is None or self._world is None:
            return False
        self._restart_map(now)
        return True

    def leave_map(self) -> None:
        """Go to the next map as soon as it is read, without an end of the round."""
        self._leaving = True

    def _end_round(self, now: float) -> None:
        self._final_time = self.time(now)
        self.over += 1
        winner, pause = messages.AXIS, _BREAK
        if self._occupation.is_on:
            winner, pause = self._occupation.end_round(), self._occupation.pause
        self.phase, self._phase_ends_at = Phase.OVER, now + pause
        self._broadcast(self.clock(now))
        self._broadcast(messages.round_over(winner))
        _LOG.info("round over", extra={"seconds": round(self._final_time)})

    def _restart_map(self, now: float) -> None:
        self.phase, self._phase_ends_at = Phase.WARM_UP, now + self._delay[1]
        world = self._world
        if world is not None:
            self._broadcast_if(world.open_doors())
        self._broadcast(messages.round_restart(self._first_ground))
        self._occupation.begin_again()
        self._occupation.clear()
        self._occupation.begin_round(now)
        for peer in self._peers.values():
            peer.begin_round(new_map=False)
        self.next_object = self.first_object
        if world is not None:
            self._broadcast_if(world.script_state(new_map=False))
            self._broadcast_if(world.reset())
        self._fight.clear()
        self._vehicles.clear()
        self._send_teams()
        self._occupation.announce()
        self._broadcast_if(self._fight.troops.equipment())
        if world is not None:
            self._broadcast_if(world.weather_state())

    def _send_teams(self) -> None:
        """Tell everybody all sides, evened out if the rules say so; a player may have none."""
        self._sides.even_out()
        teams = [(p.number, AUTO_TEAM if p.team is None else p.team) for p in self._peers.values()]
        self._broadcast(messages.teams(sorted(teams)))

    def _move_players(self, now: float, map_settings: MapSettings) -> None:
        """Let the clients load the map just selected; they choose team and equipment again."""
        self.phase, self._phase_ends_at = Phase.WARM_UP, now + self._delay[1]
        self._broadcast(messages.next_map(map_settings))
        for peer in self._peers.values():
            peer.begin_round(new_map=True)
            if self._occupation.keeps_scores:
                peer.score = messages.Score(ping=peer.score.ping)
        world = self._world
        if world is not None:
            self._broadcast_if(world.script_state(new_map=True))
            self._broadcast_if(world.reset())
        self._broadcast(messages.map_ready(self._first_ground))
        self._send_teams()
        self._occupation.announce()
        if world is not None:
            self._broadcast_if(world.weather_state())

    @property
    def _first_ground(self) -> Ground | None:
        """What lies on the map from the start."""
        points = self._fight.points
        if points is None or not points.world.own_things:
            return None
        world = points.world
        return Ground(world.own_things, world.lying, points.geometry, wires=world.wires)

    def _broadcast_if(self, body: bytes | None) -> None:
        if body is not None:
            self._broadcast(body)

    def _start_round(self, now: float) -> None:
        self.phase, self.started_at, self._ahead = Phase.PLAYING, now, self._delay[0]
        for peer in self._peers.values():
            if not self._occupation.keeps_scores:
                peer.score = messages.Score(ping=peer.score.ping)
            peer.awaits_round = False
            peer.team_kills = 0
        self._occupation.begin_round(now)
        self._occupation.draw_vip()
        self._broadcast(messages.round_started())
        _LOG.info("round started")
