"""HD2's UDP game-session transport, separate from the DirectPlay 8 handshake."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from enum import Enum, auto
from math import isfinite
from random import Random
from time import monotonic
from typing import cast

from hd2server.gamefiles.game_map import GameMap
from hd2server.gamefiles.items import Item
from hd2server.session import combat, messages
from hd2server.session.datagram import (
    LAST_FRAGMENT,
    MESSAGE_CLASS,
    PROBE_SIZE,
    RELIABLE_TAG,
    STATE_CLASS,
    STATE_TAG,
    Probe,
    Record,
    build_datagram,
    decode,
    decode_probe,
    encode_ack,
    encode_probe,
    encode_record,
    extract_ack,
    extract_connection,
    parse_records,
    question,
    split_datagram,
)
from hd2server.session.fight import Fight
from hd2server.session.loadout import ON_SHOULDER, Loadout, parse_loadout
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer, Unacked
from hd2server.session.snapshot import (
    VehicleState,
    appeared,
    empty_snapshot,
    encode_snapshot,
    parse_client_snapshot,
)
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import Ground
from hd2server.udp import Address

_PERIODIC_INTERVAL = 5.05  # seconds between clock updates, as recorded
_HEARTBEAT_INTERVAL = 0.05
_PROBE_INTERVAL = 2.0  # [CONFIRMED: static, 0x7A71C0]
# How often the original looks for players who have to go, and how often a ping may be too high.
_CHECK_INTERVAL, _SLOW_CHECKS = 3.0, 2  # [CONFIRMED: static, 0x786320]
# The clock of the whole map runs ahead of the round's by the original server's warm-up.
_WARM_UP = 10.1  # seconds
# From the end of a round to the restart, and from there to the start of the next round. The
# original server took 5.0 to 5.1 s (7.9 s in one recording) and 10.2 s.
_BREAK = 5.1  # seconds
_OCCUPATION_BREAK = 9.3  # [CONFIRMED: experiment] Three times 9.28 to 9.30.
_RESTART_WARM_UP = 10.2  # seconds
_PEER_IDLE_TIMEOUT = 30.0
# The original server had given its clients item numbers up to 1941 when a recording ended.
_MAX_OBJECTS = 1942
# Limits for input, local policy: the recorded clients stay below 146 and 27 bytes.
_MAX_DATAGRAM = 1500
_MAX_STATE = 128
_NO_NEWS = empty_snapshot()
_SPAWN_PROTECTION = 5.0  # seconds; the setting in the session configuration
_DOOR_MOVE_TIME = 0.75  # seconds; 0.71 to 0.78 in the four captured uses
# The original server repeats an unacknowledged reliable record behind a fresh update record
# (frames 214, 218 and 223). The timing here is local policy; the delay doubles up to the maximum.
_RESEND_DELAY = 0.25
_MAX_RESEND_DELAY = 2.0
# A peer that stays active but acknowledges nothing cannot recover and must not grow the queue.
# A client that loads the next map acknowledges nothing for that time, while others may play.
_MAX_UNACKED = 1024
# Players on maps without known spawn positions; they stop before the spawn record.
_UNSPAWNED_PLAYERS = 2
_CONNECTION_NUMBERS = 32  # The number is also the player's slot, a u5 in some messages.
_MAX_NAME = 31  # Local policy; the client reads names into a 50-byte buffer.
_LOG = logging.getLogger(__name__)


class _Phase(Enum):
    PLAYING = auto()
    OVER = auto()  # The clients show the scoreboard.
    WARM_UP = auto()  # The clients count down to the next round.


class GameSessionHost(asyncio.DatagramProtocol):
    """Serve the separate UDP game session for the players that DirectPlay admitted."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 31568,
        *,
        retry_interval: float = 0.1,
        periodic_interval: float = _PERIODIC_INTERVAL,
    ) -> None:
        if not isfinite(retry_interval) or retry_interval < 0:
            raise ValueError("retry_interval must be finite and nonnegative")
        if not isfinite(periodic_interval) or periodic_interval <= 0:
            raise ValueError("periodic_interval must be finite and positive")
        self._bind_address = (host, port)
        self._retry_interval = retry_interval
        self._periodic_interval = periodic_interval
        self._transport: asyncio.DatagramTransport | None = None
        self._peers: dict[int, Peer] = {}  # By connection number, in the order of joining.
        self._next_number = 0
        self._next_packet = 0
        self._next_object = 0
        self._round_started_at: float | None = None
        self._phase = _Phase.PLAYING
        self._phase_ends_at = 0.0  # Unless playing.
        self._final_time = 0.0  # Of the round that is over, in seconds.
        self._periodic_task: asyncio.Task[None] | None = None
        self._heartbeat_task: asyncio.Task[None] | None = None
        # Called after a player joins the game session and after players leave.
        self.on_peers_changed: Callable[[], None] | None = None
        # Called with the DPNID of a player this host removed on its own.
        self.on_dropped: Callable[[int], None] | None = None
        self._map_settings = b""
        self._spawn_points: SpawnPoints | None = None
        self._vehicles = Vehicles(self._peers, self._broadcast)
        self._occupation = Occupation(self._peers, self._broadcast)
        self._fight = Fight(
            self._peers,
            self._broadcast,
            self._vehicles,
            self._occupation,
            lambda: self._phase is _Phase.PLAYING,
        )
        self._round_limit = 0
        self._point_limit = 0
        self._round_count = 0
        self._rounds = 0  # How many ended on this map.
        # Called after the last round on the map, until it selects the next map.
        self.on_map_over: Callable[[], None] | None = None
        self._random = Random()  # Start positions.
        self._max_ping = 0  # Milliseconds.
        self._max_inactivity = 0  # Seconds.
        self._checked_at = 0.0

    def set_items(self, table: Mapping[int, Item]) -> None:
        """Tell what items weigh and where they fit. Without it nobody can take anything."""
        self._fight.things.table = table

    def set_patience(self, max_ping: int, max_inactivity: int) -> None:
        """Tell when players have to go: milliseconds of ping and seconds of rest (0: never)."""
        self._max_ping, self._max_inactivity = max_ping, max_inactivity

    def set_map(
        self,
        map_settings: bytes,
        spawn_points: SpawnPoints | None,
        round_limit: int = 0,
        point_limit: int = 0,
        walls: GameMap | None = None,
        round_count: int = 0,
        *,
        front_line: bool = False,
        respawn_time: int = 0,
    ) -> None:
        """Select the map and what ends a round: minutes and points (0: nothing).

        The points are those of one player, or of a side on a map with zones. There ``front_line``
        tells whether the zones can only be taken one after the other and ``respawn_time`` how
        many seconds the dead wait.
        Without ``walls`` shots go through everything. After ``round_count`` rounds (0: never)
        ``on_map_over`` is called. Connected players go to the new map at once.
        """
        self._map_settings = map_settings
        self._spawn_points = spawn_points
        self._round_limit = round_limit
        self._point_limit = point_limit
        self._fight.points, self._fight.walls = spawn_points, walls
        self._round_count, self._rounds = round_count, 0
        self._next_object = self._first_object
        self._fight.clear()
        world = None if spawn_points is None else spawn_points.world
        self._vehicles.set_world(world)
        self._fight.supplies.set_world(world)
        self._occupation.set_world(world, front_line=front_line, respawn_time=respawn_time)
        if self._round_started_at is not None:
            self._move_players(monotonic())

    @property
    def _first_object(self) -> int:
        """The first object number after those of the map's own items."""
        return 0 if self._spawn_points is None else self._spawn_points.world.object_count

    @property
    def capacity(self) -> int:
        """Number of players the current map has room for."""
        points = self._spawn_points
        if self._occupation.is_on:
            return _CONNECTION_NUMBERS
        limit = _UNSPAWNED_PLAYERS if points is None else len(points.spawns)
        return min(limit, _CONNECTION_NUMBERS)

    @property
    def peer_count(self) -> int:
        """Number of admitted players, including those still joining."""
        return len(self._peers)

    @property
    def player_count(self) -> int:
        """Number of players who loaded the map."""
        return sum(peer.loaded for peer in self._peers.values())

    @property
    def players(self) -> list[Peer]:
        """The players who loaded the map, by slot."""
        return sorted((p for p in self._peers.values() if p.loaded), key=lambda p: p.number)

    @property
    def zone_points(self) -> tuple[int, int] | None:
        """What the Axis and the Allies got for holding zones; None in a deathmatch."""
        scores = self._occupation.side_scores
        return None if scores is None else scores.points

    @property
    def round_elapsed(self) -> float | None:
        """Return the round clock in seconds, or None while nobody has joined."""
        if self._round_started_at is None:
            return None
        return self._round_time(monotonic())

    def _round_time(self, now: float) -> float:
        if self._phase is _Phase.OVER:
            return self._final_time
        if self._phase is _Phase.WARM_UP or self._round_started_at is None:
            return 0.0
        elapsed = now - self._round_started_at
        return min(elapsed, 60.0 * self._round_limit) if self._round_limit else elapsed

    def _peers_changed(self) -> None:
        if self.on_peers_changed is not None:
            self.on_peers_changed()

    # --- Players -----------------------------------------------------------

    def admit(self, name: str, dpnid: int, ip: str) -> int | None:
        """Take a DirectPlay client in and return its connection number, or None when full."""
        if len(self._peers) >= self.capacity:
            _LOG.warning("server full", extra={"peer": ip})
            return None
        if not self._peers:
            self._next_object = self._first_object
        # Like the original server, do not reuse the number of a player who has just left: that
        # client's late datagrams would pass for the new player's.
        number = self._next_number
        while number in self._peers:
            number = (number + 1) % _CONNECTION_NUMBERS
        self._next_number = (number + 1) % _CONNECTION_NUMBERS
        text = "".join(char for char in name if char.isprintable())[:_MAX_NAME] or "Player"
        peer = Peer(number, dpnid, text.encode("latin-1", "replace"), ip, monotonic())
        self._broadcast(messages.player_joined(peer.name))
        self._peers[number] = peer
        _LOG.info("player admitted", extra={"peer": ip, "slot": number, "dpnid": dpnid})
        return number

    def release(self, dpnid: int) -> None:
        """Forget a player whose DirectPlay connection ended."""
        gone = [peer for peer in self._peers.values() if peer.dpnid == dpnid]
        if gone:
            self._remove(gone, "player left")

    def _remove(self, gone: list[Peer], reason: str) -> None:
        for peer in gone:
            del self._peers[peer.number]
            _LOG.info(reason, extra={"peer": peer.address or peer.ip, "slot": peer.number})
        for peer in gone:
            for other in self._peers.values():
                other.announced.pop(peer.number, None)
            self._broadcast(messages.player_left(peer.dpnid))
            self._fight.forget(peer)
        if not self._peers:
            self._round_started_at = None
            self._phase = _Phase.PLAYING
            self._rounds = 0
            self._occupation.begin_map()
            self._fight.clear()
            self._vehicles.clear()
        self._peers_changed()

    def _drop(self, peers: list[Peer], reason: str) -> None:
        """Remove players on this host's own account and forget their DirectPlay connections."""
        self._remove(peers, reason)
        if self.on_dropped is not None:
            for peer in peers:
                self.on_dropped(peer.dpnid)

    # --- Life cycle --------------------------------------------------------

    async def start(self) -> None:
        """Bind on the running event loop, independently of the DP8 listener."""
        if self._transport is not None:
            raise RuntimeError("GameSessionHost is already listening")
        loop = asyncio.get_running_loop()
        await loop.create_datagram_endpoint(lambda: self, local_addr=self._bind_address)
        self._periodic_task = loop.create_task(self._periodic_loop())
        self._heartbeat_task = loop.create_task(self._heartbeat_loop())

    @property
    def address(self) -> Address:
        """Return the bound socket address, including the assigned port for port 0."""
        if self._transport is None:
            raise RuntimeError("GameSessionHost is not listening")
        return cast("Address", self._transport.get_extra_info("sockname"))

    def close(self) -> None:
        """Stop listening and discard peer and round state."""
        for task in (self._periodic_task, self._heartbeat_task):
            if task is not None:
                task.cancel()
        self._periodic_task = None
        self._heartbeat_task = None
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        self._peers.clear()
        self._fight.clear()
        self._vehicles.clear()
        self._round_started_at = None
        self._phase = _Phase.PLAYING

    # --- Sending -----------------------------------------------------------

    def _send(self, peer: Peer, records: tuple[Record, ...]) -> None:
        if self._transport is None or peer.address is None:
            return
        records = tuple(replace(record, other_round=peer.other_round) for record in records)
        decoded = build_datagram(peer.last_received, records, peer.number)
        packets = split_datagram(decoded, self._next_packet)
        if len(packets) > 1:
            self._next_packet = (self._next_packet + 1) % LAST_FRAGMENT
        for packet in packets:
            self._transport.sendto(packet, peer.address)

    @staticmethod
    def _next_update(peer: Peer, body: bytes = _NO_NEWS) -> Record:
        sequence = peer.next_update_seq
        peer.next_update_seq = sequence + 1
        return Record(STATE_TAG, STATE_CLASS, sequence, body)

    def _send_reliable(self, peer: Peer, body: bytes, update: bytes = _NO_NEWS) -> None:
        """Send the next reliable record and keep it until the peer acknowledges it."""
        record = Record(RELIABLE_TAG, MESSAGE_CLASS, peer.last_sent + 1, body)
        encode_record(record)  # Fail before the queue holds a record that cannot be sent.
        peer.last_sent += 1
        item = Unacked(peer.last_sent, record, update, monotonic(), _RESEND_DELAY)
        peer.unacked.append(item)
        self._transmit(peer, item)

    def _transmit(self, peer: Peer, item: Unacked) -> None:
        """Send a reliable record behind an update record, as every captured one is."""
        self._send(peer, (self._next_update(peer, item.update), item.record))

    def _resend_oldest(self, peer: Peer, now: float) -> None:
        """Repeat the first missing record; the peer accepts later ones only after it."""
        if not peer.unacked:
            return
        item = peer.unacked[0]
        if now - item.sent_at >= item.delay:
            item.sent_at = now
            item.delay = min(2 * item.delay, _MAX_RESEND_DELAY)
            self._transmit(peer, item)
            _LOG.debug("record repeated", extra={"slot": peer.number, "sequence": item.number})

    def _loaded_peers(self) -> Iterator[Peer]:
        return (peer for peer in self._peers.values() if peer.loaded)

    def _broadcast(self, body: bytes, update: bytes = _NO_NEWS) -> None:
        """Send a reliable record to everybody who has the roster."""
        for peer in self._loaded_peers():
            self._send_reliable(peer, body, update)

    def _clock_body(self, now: float) -> bytes:
        started = now if self._round_started_at is None else self._round_started_at
        return messages.clock(
            int(1000 * self._round_time(now)),
            int(1000 * (now - started + _WARM_UP)),
            [(peer.number, peer.score) for peer in self._peers.values() if peer.in_game],
            self._occupation.side_scores,
        )

    async def _periodic_loop(self) -> None:
        """Send the clock to everybody who has the roster."""
        while True:
            await asyncio.sleep(self._periodic_interval)
            if self._phase is not _Phase.WARM_UP:
                self._broadcast(self._clock_body(monotonic()))

    # --- Rounds ------------------------------------------------------------

    def _advance_round(self, now: float) -> None:
        """End the round at its limits, begin the map again and start the next round."""
        if self._round_started_at is None or self._spawn_points is None:
            return  # Nobody plays, or nobody can on this map.
        if self._phase is _Phase.PLAYING:
            played = now - self._round_started_at
            if self._occupation.is_on:
                decided = self._occupation.advance(now, played + _WARM_UP, self._point_limit)
            else:
                best = max((peer.score.points for peer in self._peers.values()), default=0)
                decided = 0 < self._point_limit <= best
            if decided or 0 < 60 * self._round_limit <= played:
                self._end_round(now)
        elif self._phase is _Phase.OVER and now < self._phase_ends_at:
            self._occupation.count_points(now)
        elif now >= self._phase_ends_at:
            if self._phase is _Phase.WARM_UP:
                self._start_round(now)
            elif self.on_map_over is not None and 0 < self._round_count <= self._rounds:
                self.on_map_over()  # Nothing changes while it still reads the map.
            else:
                self._restart_map(now)

    def _end_round(self, now: float) -> None:
        self._final_time = self._round_time(now)
        self._rounds += 1
        winner, pause = messages.AXIS, _BREAK
        if self._occupation.is_on:
            winner, pause = self._occupation.end_round(), _OCCUPATION_BREAK
        self._phase, self._phase_ends_at = _Phase.OVER, now + pause
        self._broadcast(self._clock_body(now))
        self._broadcast(messages.round_over(winner))
        _LOG.info("round over", extra={"seconds": round(self._final_time)})

    def _restart_map(self, now: float) -> None:
        self._phase, self._phase_ends_at = _Phase.WARM_UP, now + _RESTART_WARM_UP
        world = None if self._spawn_points is None else self._spawn_points.world
        if world is not None:
            self._broadcast_if(world.open_doors())
        self._broadcast(messages.round_restart(self._first_ground))
        self._occupation.clear()
        self._occupation.begin_round(now)
        for peer in self._peers.values():
            peer.begin_round(new_map=False)
        self._next_object = self._first_object
        if world is not None:
            self._broadcast_if(world.script_state(new_map=False))
            self._broadcast(world.reset())
        self._fight.clear()
        self._vehicles.clear()
        self._send_teams()
        if world is not None:
            self._broadcast_if(world.weather_state())

    def _send_teams(self) -> None:
        teams = [(p.number, p.team) for p in self._peers.values() if p.team is not None]
        self._broadcast(messages.teams(teams))

    def _move_players(self, now: float) -> None:
        """Let the clients load the map just selected; they choose team and equipment again."""
        self._phase, self._phase_ends_at = _Phase.WARM_UP, now + _RESTART_WARM_UP
        self._broadcast(messages.next_map(self._map_settings))
        for peer in self._peers.values():
            peer.begin_round(new_map=True)
        world = None if self._spawn_points is None else self._spawn_points.world
        if world is not None:
            self._broadcast_if(world.script_state(new_map=True))
            self._broadcast(world.reset())
        self._broadcast(messages.map_ready(self._first_ground))
        self._send_teams()
        if world is not None:
            self._broadcast_if(world.weather_state())

    @property
    def _first_ground(self) -> Ground | None:
        """What lies on the map from the start."""
        points = self._spawn_points
        if points is None or not points.world.lying:
            return None
        return Ground(points.world.own_things, points.world.lying, points.geometry)

    def _broadcast_if(self, body: bytes | None) -> None:
        if body is not None:
            self._broadcast(body)

    def _start_round(self, now: float) -> None:
        self._phase, self._round_started_at = _Phase.PLAYING, now
        for peer in self._peers.values():
            peer.score = messages.Score(ping=peer.score.ping)
            peer.awaits_round = False
            peer.team_kills = 0
        self._occupation.begin_round(now)
        self._broadcast(messages.round_started())
        _LOG.info("round started")

    async def _heartbeat_loop(self) -> None:
        """Send empty snapshots, repeat lost records and remove players who went silent."""
        while True:
            await asyncio.sleep(_HEARTBEAT_INTERVAL)
            try:
                self._heartbeat(monotonic())
            except Exception:  # One bad peer must not end the task that serves all others.
                _LOG.exception("heartbeat failed")

    def _heartbeat(self, now: float) -> None:
        silent = [
            peer
            for peer in self._peers.values()
            if now - peer.last_seen >= _PEER_IDLE_TIMEOUT or len(peer.unacked) > _MAX_UNACKED
        ]
        if silent:
            self._drop(silent, "player timed out")
        self._advance_round(now)
        self._ask_for_answers(now)
        if now - self._checked_at >= _CHECK_INTERVAL:
            self._checked_at = now
            self._send_away(now)
        for peer in self._loaded_peers():
            self._send(peer, (self._next_update(peer),))
            self._resend_oldest(peer, now)
        if self._spawn_points is not None:
            for pose in self._vehicles.poses(now, self._spawn_points.geometry):
                for peer in self._loaded_peers():
                    self._send(peer, (self._next_update(peer, pose),))

    def _ask_for_answers(self, now: float) -> None:
        """Send every player a probe from time to time; the answers tell the ping."""
        for peer in self._peers.values():
            if (
                self._transport is None
                or peer.address is None
                or peer.record_zero is None
                or now - peer.asked_at <= _PROBE_INTERVAL
            ):
                continue
            peer.questions += 1
            peer.asked = question(peer.questions, int(now * 1000), peer.number)
            peer.asked_at = now
            self._transport.sendto(encode_probe(peer.asked), peer.address)

    def _send_away(self, now: float) -> None:
        """Tell players with a slow connection, and those who do nothing, to go.

        Like the original server, leave the rest to the client, which ends its connection.
        """
        for peer in [peer for peer in self._peers.values() if peer.in_game]:
            if 0 < self._max_ping < peer.answer_time:
                peer.slow_checks += 1
            if peer.slow_checks > _SLOW_CHECKS:
                self._tell_to_go(peer, messages.HIGH_PING)
            if 0 < self._max_inactivity <= now - peer.active_at:
                peer.active_at = now
                self._tell_to_go(peer, messages.INACTIVITY)

    def _tell_to_go(self, peer: Peer, reason: int) -> None:
        self._broadcast(messages.removed(peer.number, reason))
        _LOG.info("player told to go", extra={"slot": peer.number, "reason": reason})

    # --- Joining -----------------------------------------------------------

    def _send_record_zero(self, peer: Peer, now: float) -> None:
        if peer.record_zero is None:
            peer.asked_at = now  # The first probe follows an interval later.
            players = [
                (other.name, other.side, other.score.rank)
                for other in self._peers.values()
                if other is peer or other.record_zero is not None
            ]
            peer.record_zero = messages.settings(self._map_settings, players)
        peer.record_zero_sent_at = now
        # The first record travels alone and acknowledges nothing.
        self._send(peer, (Record(RELIABLE_TAG, MESSAGE_CLASS, 0, peer.record_zero),))

    def _send_roster(self, peer: Peer) -> None:
        """Answer a loaded map with all players and, for the first one, start the round."""
        players = [(p.dpnid, p.name, p.score, p.soldier()) for p in self._peers.values()]
        points = self._spawn_points or AFRICA1  # Without a known map nobody can play anyway.
        world = points.world
        peer.loaded = True
        things = self._fight.things
        mines = [mine for mine, _ in things.mines]
        ground = Ground(
            things.next_number, tuple(things.lying.values()), points.geometry, tuple(mines)
        )
        world = self._occupation.now(self._vehicles.now(world))
        world = self._fight.supplies.now(world, monotonic())
        self._send_reliable(peer, messages.roster(players, world, self._fight.used, ground))
        for other in self._peers.values():
            if other.in_game:
                peer.announced[other.number] = peer.last_sent
        _LOG.info("player joined", extra={"peer": peer.address, "slot": peer.number})
        if self._round_started_at is None:
            # Like joining the original server after its warm-up.
            self._round_started_at = monotonic()
            self._occupation.clear()
            self._occupation.begin_round(self._round_started_at)
            self._send_reliable(peer, messages.round_started())
        self._peers_changed()

    def _assign_team(self, peer: Peer, wanted: int) -> None:
        if wanted == messages.AUTO_TEAM:
            # The original server gave its first nine clients the teams 1, 0, 1, 0, ...
            teams = [other.team for other in self._peers.values() if other is not peer]
            wanted = int(teams.count(1) <= teams.count(0))
        elif self._occupation.refuses(peer, wanted):
            # The answer names the side before, or none.
            before = messages.AUTO_TEAM if peer.team is None else peer.team
            self._broadcast(messages.team_assigned(peer.number, before))
            return
        peer.team = wanted
        self._broadcast(messages.team_assigned(peer.number, wanted))

    def _free_objects(self, count: int) -> int | None:
        """Return the first of that many free object numbers, or None if there are none.

        Numbers of players who left come back only after all higher ones were used.
        """
        used = [
            (peer.first_object, peer.first_object + peer.loadout.object_count)
            for peer in self._peers.values()
            if peer.loadout is not None and peer.loadout.object_count
        ]
        # What lies on the ground or was taken by others can be from a life that is over.
        elsewhere = {thing.object for thing in self._fight.things.lying.values()}
        for peer in self._peers.values():
            elsewhere |= peer.items.keys()
        used += [(number, number + 1) for number in elsewhere]
        for first in (self._next_object, self._first_object, *(end for _, end in sorted(used))):
            end = first + count
            if end <= _MAX_OBJECTS and all(end <= a or b <= first for a, b in used):
                return first
        return None

    def _spawn(self, peer: Peer, loadout: Loadout) -> None:
        """Put a player on the map: for the first time or with a new life."""
        points = self._spawn_points
        if points is None:
            return
        first_object = self._free_objects(loadout.object_count)
        spawn: messages.Spawn | None = None
        if self._occupation.is_on:
            # The original believes the side in the equipment. Who changed sides and has no new
            # equipment yet comes back on the old side once more. Local policy: no other side
            # than these two, or the balance could be evaded.
            if peer.team is None:
                return
            before = peer.loadout.side if peer.in_game and peer.loadout is not None else None
            if loadout.side != before:
                loadout = replace(loadout, side=peer.team)
            start = self._occupation.start(loadout.zone, loadout.side, points.geometry)
            if start is None:
                self._broadcast(messages.no_start(peer.number, first=not peer.in_game))
                return
            loadout, spawn = replace(loadout, zone=start[0]), start[1]
        else:
            loadout = replace(loadout, side=messages.AXIS)
        if first_object is None:
            _LOG.warning("no object numbers left", extra={"slot": peer.number})
            return
        if spawn is None:
            taken = {other.spawn for other in self._peers.values() if other is not peer}
            free = [place for place in points.spawns if place not in taken]
            # The next map can have fewer start positions than there are players.
            spawn = self._random.choice(free or points.spawns)
        if peer.in_game:
            body = messages.respawned(peer.number, spawn, loadout, first_object, points.geometry)
        else:
            body = messages.spawned(
                peer.number,
                peer.dpnid,
                peer.name,
                spawn,
                loadout,
                first_object,
                points.geometry,
                points.world.first_start,
            )
        place = points.geometry.position(spawn.x, spawn.y, spawn.z)
        peer.begin_life(spawn, place, loadout, first_object)
        peer.active_at = monotonic()
        peer.protected_until = peer.active_at + _SPAWN_PROTECTION
        self._next_object = first_object + loadout.object_count
        state = appeared((spawn.x, spawn.y, spawn.z), points.geometry)
        self._broadcast(body, encode_snapshot(peer.number, *state))
        for other in self._loaded_peers():
            other.announced[peer.number] = other.last_sent
        _LOG.info(
            "player spawned",
            extra={"slot": peer.number, "preset": loadout.preset.decode("latin-1")},
        )

    # --- Receiving ---------------------------------------------------------

    def _handle_reliable(self, peer: Peer, body: bytes, *, old_round: bool) -> None:
        message = messages.parse_client_message(body)
        if isinstance(message, messages.Chat):
            if peer.loaded and message.slot == peer.number and peer.message_allowance.take():
                peer.active_at = monotonic()
                self._broadcast(messages.chat(message))
            return
        if old_round and peer.changed_map:
            return  # It was meant for the map before.
        if isinstance(message, messages.TeamChoice):
            # Also during the game, dead or alive; it counts from the next life on.
            if peer.loaded and message.slot == peer.number and peer.choice_allowance.take():
                self._assign_team(peer, message.team)
            return
        if peer.in_game:
            self._handle_in_game(peer, body, old_round=old_round)
        elif isinstance(message, messages.MapLoaded):
            if peer.loaded or message.slot != peer.number:
                return
            if peer.missed_map:
                # The original server never answers, and the client waits forever.
                self._drop([peer], "player loaded the map before")
            else:
                self._send_roster(peer)
        elif peer.loaded:
            # A first choice counts also when the round began again on its way: players may
            # spawn in the warm-up.
            loadout = parse_loadout(body, peer.number)
            if loadout is not None and peer.choice_allowance.take():
                self._spawn(peer, loadout)

    def _handle_in_game(self, peer: Peer, body: bytes, *, old_round: bool) -> None:
        # Like the original server, do not insist that the player is dead: only the client
        # knows of deaths that this server does not handle.
        again = parse_loadout(body, peer.number, respawn=True)
        if old_round:
            return  # The client asks for its life once more when the new round starts.
        if again is not None:
            if peer.message_allowance.take():
                self._spawn(peer, again)
            return
        reports = messages.parse_reports(body, peer.number)
        if not reports:
            self._use_door(peer, body)
        for report in reports:
            of_car = isinstance(report, messages.LostCar | messages.FuelLeft)
            if not peer.health and not of_car:
                continue
            if peer.event_allowance.take():
                self._handle_report(peer, report)

    def _handle_report(self, peer: Peer, report: messages.Report) -> None:
        if isinstance(report, messages.Fall):
            self._fight.fall(peer, report)
        elif isinstance(report, messages.LayingMine):
            self._fight.begin_laying(peer)
        elif isinstance(report, messages.Dropping):
            self._fight.things.drop(peer, report)
        elif isinstance(report, messages.Taking):
            self._fight.things.take(peer, report.number)
        elif isinstance(report, messages.TakingSupplies):
            number = self._free_objects(1)
            if number is not None and self._fight.supplies.take(peer, report, number, monotonic()):
                self._next_object = number + 1
        elif isinstance(report, messages.LostCar):
            self._fight.wrecks.lose(report.entity, peer)
        elif isinstance(report, messages.FuelLeft):
            self._vehicles.use_fuel(peer, report)
        elif isinstance(report, messages.Riding):
            self._vehicles.act(peer, report)
        elif report.item in peer.items and (report.other is None or report.other in peer.items):
            self._move_item(peer, report)

    def _move_item(self, peer: Peer, move: messages.Handling) -> None:
        """Follow a move in the equipment.

        The hands count in any case, but others only see what real clients are known to send.
        """
        moved = {peer.items[n] for n in (move.item, move.other) if n is not None}
        fits_shoulder = moved <= combat.WEAPONS.keys() - combat.PISTOLS
        if move.end == messages.ANYWHERE and fits_shoulder:
            move = replace(move, end=ON_SHOULDER)
        peer.move_item(move)
        uses_shoulder = ON_SHOULDER in (move.start, move.end)
        if move.is_known and (fits_shoulder or not uses_shoulder):
            self._broadcast(messages.handled(peer.number, move))
        else:
            _LOG.debug("move not shown", extra={"slot": peer.number, "move": str(move)})

    def _use_door(self, peer: Peer, body: bytes) -> None:
        """Show everybody the use of a door, then the end of its movement."""
        request = messages.used_door(body, peer.number)
        if request is None:
            _LOG.debug("in-game record ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        door, opening = request
        if self._spawn_points is None or door not in self._spawn_points.world.usable:
            _LOG.debug("not a door", extra={"slot": peer.number, "door": door})
            return
        if not peer.message_allowance.take():
            return
        world = self._spawn_points.world
        for moved in world.moved_by(door):
            if moved.is_open == opening:
                self._fight.used.discard(moved.entity)
            else:
                self._fight.used.add(moved.entity)
        _LOG.info("door used", extra={"slot": peer.number, "door": door, "opening": opening})
        end = world.end_of_use(door, opening=opening)
        self._broadcast(body)
        asyncio.get_running_loop().call_later(
            _DOOR_MOVE_TIME, self._finish_door, end, self._fight.restarts
        )

    def _finish_door(self, body: bytes, restarts: int) -> None:
        if restarts == self._fight.restarts:  # A restart puts the doors back.
            self._broadcast(body)

    def _relay_state(self, peer: Peer, body: bytes, *, newest: bool = True) -> None:
        """Pass what a living player does on to everybody who knows that player."""
        if self._spawn_points is None or not peer.health or not peer.knows_life:
            return
        try:
            state, vehicle = parse_client_snapshot(
                body, peer.number, self._spawn_points.geometry, self._vehicles.form(peer)
            )
        except ValueError:
            _LOG.debug("snapshot ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        if vehicle is not None:
            self._relay_vehicle(peer, vehicle, newest=newest)
        if state is None:
            return
        if peer.is_moved_by(state):
            peer.active_at = monotonic()
        if newest:
            self._vehicles.before_look(peer)
            peer.follow(state)
            self._vehicles.carry_all()
        snapshot = encode_snapshot(peer.number, state.bits, state.width)
        for other in self._loaded_peers():
            # Announcements are reliable but snapshots are not: they could overtake one.
            announced = other.announced.get(peer.number)
            if other is not peer and announced is not None and other.acked >= announced:
                self._send(other, (self._next_update(other, snapshot),))
        # Real clients report shots in reliable states only, and only those count against the
        # event allowance. A state has at most one shot.
        if not newest:
            for shot in state.shots[:1]:
                self._fight.shoot(peer, shot)
            for throw in state.throws[:1]:
                self._fight.throw(peer, throw)
            for magazine in state.used_up[:1]:
                if magazine in peer.items and magazine not in peer.worn.values():
                    peer.use_up(magazine)
        elif peer.seat is None and (state.position is not None or state.step is not None):
            self._fight.step_on_mine(peer)

    def _relay_vehicle(self, peer: Peer, state: VehicleState, *, newest: bool) -> None:
        """Pass on what a driver or gunner does; everybody knows the things of the map."""
        if state.step is not None or state.shots:
            peer.active_at = monotonic()
        steps = self._vehicles.follow(state) if newest else ()
        snapshot = encode_snapshot(state.entity, state.bits, state.width)
        for other in self._loaded_peers():
            if other is not peer:
                self._send(other, (self._next_update(other, snapshot),))
        for shot in state.shots[:1]:  # As for the player's own gun.
            # Reliable states have counted against the allowance already.
            if not newest or peer.event_allowance.take():
                self._fight.fire(peer, shot, self._vehicles.ammunition(state))
        for car in steps:
            if self._fight.drive_over_mine(peer, car):
                break

    def _find_peer(self, number: int, addr: Address) -> Peer | None:
        """Return the player with this connection number.

        The original server believes the number from any address. This one also requires the IP
        address of the DirectPlay connection, so nobody else can take the player over.
        """
        peer = self._peers.get(number)
        return peer if peer is not None and peer.ip == addr[0] else None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = cast("asyncio.DatagramTransport", transport)

    def datagram_received(self, data: bytes, addr: Address) -> None:
        if self._transport is None or len(data) > _MAX_DATAGRAM:
            return
        if all(peer.ip != addr[0] for peer in self._peers.values()):
            return
        try:
            if len(data) == PROBE_SIZE:
                self._answer_probe(decode_probe(data), addr)
                return
            decoded = decode(data)
            ack = extract_ack(decoded)
            records = parse_records(decoded)
        except ValueError:
            return
        peer = self._find_peer(extract_connection(decoded), addr)
        if peer is None:
            return
        if not records and ack == -1:
            self._answer_poll(peer, addr)
        elif peer.record_zero is not None:
            peer.last_seen, peer.address = monotonic(), addr
            peer.acknowledge(ack)
            self._receive(peer, records)

    def _answer_probe(self, probe: Probe, addr: Address) -> None:
        peer = self._find_peer(probe.connection, addr)
        if peer is None:
            return
        peer.last_seen = monotonic()  # A client that loads a map only probes.
        if probe.probe_id % 2 == 0 and self._transport is not None:
            reply = Probe(probe.probe_id + 1, probe.tick, probe.state, peer.number)
            self._transport.sendto(encode_probe(reply), addr)
        elif peer.asked == replace(probe, probe_id=probe.probe_id - 1, connection=peer.number):
            peer.asked = None
            # [CONFIRMED: static, 0x789B60] The original shows half of the time that DirectPlay
            # needs there and back. This server measures that time with the probes instead.
            peer.answer_time = max(1, int((monotonic() - peer.asked_at) * 1000))
            peer.score.ping = peer.answer_time // 2

    def _answer_poll(self, peer: Peer, addr: Address) -> None:
        """Send record 0. A client that acknowledged it has no reason to poll again."""
        if peer.acked >= 0:
            return
        now = monotonic()
        peer.last_seen, peer.address = now, addr
        if peer.record_zero is None or now - peer.record_zero_sent_at >= self._retry_interval:
            self._send_record_zero(peer, now)

    def _receive(self, peer: Peer, records: tuple[Record, ...]) -> None:
        reliable = [record for record in records if record.tag == RELIABLE_TAG]
        # Only contiguous reliable input can advance application state.
        accepted = [record for record in reliable if peer.receive(record.sequence)]
        # The client sends one state per datagram.
        state = next((record for record in records if record.tag == STATE_TAG), None)
        if (
            state is not None
            and len(state.body) <= _MAX_STATE
            and state.other_round == peer.other_round
            and peer.is_newer_state(state.sequence)
            and peer.in_game
        ):
            self._relay_state(peer, state.body)
        if reliable and self._transport is not None and peer.address is not None:
            self._transport.sendto(encode_ack(peer.last_received, peer.number), peer.address)
        for record in accepted:
            if self._peers.get(peer.number) is not peer:
                return  # Dropped because of the record before.
            old_round = record.other_round != peer.other_round
            if record.record_class != STATE_CLASS:
                self._handle_reliable(peer, record.body, old_round=old_round)
            elif (
                not old_round
                and peer.in_game
                and len(record.body) <= _MAX_STATE
                and peer.event_allowance.take()
            ):
                # Shots, reloading and changing weapons. The original server also passes them
                # on in ordinary unreliable snapshots.
                # A repeated one can be older than the last ordinary state.
                self._relay_state(peer, record.body, newest=False)
