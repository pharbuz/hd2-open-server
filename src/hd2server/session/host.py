"""HD2's UDP game-session transport, separate from the DirectPlay 8 handshake."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterator
from dataclasses import replace
from enum import Enum, auto
from math import isfinite
from random import Random
from time import monotonic
from typing import cast

from hd2server.gamefiles.game_map import GameMap
from hd2server.session import combat, explosions, messages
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
    split_datagram,
)
from hd2server.session.loadout import Loadout, parse_loadout
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.peer import Peer, Unacked
from hd2server.session.snapshot import (
    Shot,
    Throw,
    Vector,
    appeared,
    empty_snapshot,
    encode_snapshot,
    parse_client_snapshot,
)
from hd2server.session.world import FIRST_ENTITY
from hd2server.udp import Address

_PERIODIC_INTERVAL = 5.05  # seconds between clock updates, as recorded
_HEARTBEAT_INTERVAL = 0.05
# The clock of the whole map runs ahead of the round's by the original server's warm-up.
_WARM_UP = 10.1  # seconds
# From the end of a round to the restart, and from there to the start of the next round. The
# original server took 5.0 to 5.1 s (7.9 s in one recording) and 10.2 s.
_BREAK = 5.1  # seconds
_RESTART_WARM_UP = 10.2  # seconds
_PEER_IDLE_TIMEOUT = 30.0
# The original server had given its clients item numbers up to 1941 when a recording ended.
_MAX_OBJECTS = 1942
# Limits for input, local policy: the recorded clients stay below 146 and 27 bytes.
_MAX_DATAGRAM = 1500
_MAX_STATE = 128
_NO_NEWS = empty_snapshot()
_SPAWN_PROTECTION = 5.0  # seconds; the setting in the session configuration
_MINE_NUMBERS = 1 << 10
# Local policy. Every mine is one record for whoever joins, and those may not pile up.
_MAX_MINES = 64
_MAX_FLYING = 8  # Grenades of one player.
# Metres between a shooter and the muzzle: the weapon's height and length, and what the last
# known position may be behind.
_MAX_MUZZLE_DISTANCE = 4.0
_MAX_STAB_DISTANCE = 2.5  # From the feet to the eyes, and the same for the last position.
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
        self._restarts = 0  # How often everything on the map was put back.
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
        self._walls: GameMap | None = None
        self._used: set[int] = set()  # Opened doors and destroyed tanks, by entity.
        self._targets: list[explosions.Target] = []
        self._mines: list[tuple[explosions.Mine, Peer]] = []  # With their owners.
        self._next_mine = 0
        self._round_limit = 0
        self._point_limit = 0
        self._round_count = 0
        self._rounds = 0  # How many ended on this map.
        # Called after the last round on the map, until it selects the next map.
        self.on_map_over: Callable[[], None] | None = None
        self._random = Random()  # Start positions and helmets.

    def set_map(
        self,
        map_settings: bytes,
        spawn_points: SpawnPoints | None,
        round_limit: int = 0,
        point_limit: int = 0,
        walls: GameMap | None = None,
        round_count: int = 0,
    ) -> None:
        """Select the map and what ends a round: minutes and one player's points (0: nothing).

        Without ``walls`` shots go through everything. After ``round_count`` rounds (0: never)
        ``on_map_over`` is called. Connected players go to the new map at once.
        """
        self._map_settings = map_settings
        self._spawn_points = spawn_points
        self._round_limit = round_limit
        self._point_limit = point_limit
        self._walls = walls
        self._round_count, self._rounds = round_count, 0
        self._next_object = self._first_object
        self._clear_map()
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

    def _clear_map(self) -> None:
        """Restore the map; what was timed for flying grenades and mines does nothing."""
        self._restarts += 1
        self._used.clear()
        self._mines.clear()
        bombs = () if self._spawn_points is None else self._spawn_points.bombs
        self._targets = [explosions.Target(bomb) for bomb in bombs]

    def _remove(self, gone: list[Peer], reason: str) -> None:
        for peer in gone:
            del self._peers[peer.number]
            _LOG.info(reason, extra={"peer": peer.address or peer.ip, "slot": peer.number})
        for peer in gone:
            for other in self._peers.values():
                other.announced.pop(peer.number, None)
            self._broadcast(messages.player_left(peer.dpnid))
            # Local policy: the next player with this number must not own these.
            for entry in [entry for entry in self._mines if entry[1] is peer]:
                self._mines.remove(entry)
                self._broadcast(messages.mine_gone(entry[0].number))
        if not self._peers:
            self._round_started_at = None
            self._phase = _Phase.PLAYING
            self._rounds = 0
            self._clear_map()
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
        self._clear_map()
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
            best = max((peer.score.points for peer in self._peers.values()), default=0)
            by_time = 0 < 60 * self._round_limit <= now - self._round_started_at
            if by_time or 0 < self._point_limit <= best:
                self._end_round(now)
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
        self._phase, self._phase_ends_at = _Phase.OVER, now + _BREAK
        self._broadcast(self._clock_body(now))
        self._broadcast(messages.round_over())
        _LOG.info("round over", extra={"seconds": round(self._final_time)})

    def _restart_map(self, now: float) -> None:
        self._phase, self._phase_ends_at = _Phase.WARM_UP, now + _RESTART_WARM_UP
        world = None if self._spawn_points is None else self._spawn_points.world
        if world is not None:
            self._broadcast_if(world.open_doors())
        self._broadcast(messages.round_restart())
        for peer in self._peers.values():
            peer.begin_round(new_map=False)
        self._next_object = self._first_object
        if world is not None:
            self._broadcast_if(world.script_state(new_map=False))
            self._broadcast(world.reset())
        self._clear_map()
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
        self._broadcast(messages.map_ready())
        self._send_teams()
        if world is not None:
            self._broadcast_if(world.weather_state())

    def _broadcast_if(self, body: bytes | None) -> None:
        if body is not None:
            self._broadcast(body)

    def _start_round(self, now: float) -> None:
        self._phase, self._round_started_at = _Phase.PLAYING, now
        for peer in self._peers.values():
            peer.score = messages.Score()
            peer.awaits_round = False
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
        for peer in self._loaded_peers():
            self._send(peer, (self._next_update(peer),))
            self._resend_oldest(peer, now)

    # --- Joining -----------------------------------------------------------

    def _send_record_zero(self, peer: Peer, now: float) -> None:
        if peer.record_zero is None:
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
        self._send_reliable(peer, messages.roster(players, world, self._used))
        for other in self._peers.values():
            if other.in_game:
                peer.announced[other.number] = peer.last_sent
        for mine, _ in self._mines:
            self._send_reliable(peer, self._mine_body(mine))
        _LOG.info("player joined", extra={"peer": peer.address, "slot": peer.number})
        if self._round_started_at is None:
            # Like joining the original server after its warm-up.
            self._round_started_at = monotonic()
            self._send_reliable(peer, messages.round_started())
        self._peers_changed()

    def _assign_team(self, peer: Peer, wanted: int) -> None:
        if wanted == messages.AUTO_TEAM:
            # The original server gave its first nine clients the teams 1, 0, 1, 0, ...
            teams = [other.team for other in self._peers.values() if other is not peer]
            wanted = int(teams.count(1) <= teams.count(0))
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
        if first_object is None:
            _LOG.warning("no object numbers left", extra={"slot": peer.number})
            return
        taken = {other.spawn for other in self._peers.values() if other is not peer}
        free = [spawn for spawn in points.spawns if spawn not in taken]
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
        peer.protected_until = monotonic() + _SPAWN_PROTECTION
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
                self._broadcast(messages.chat(message))
            return
        if old_round and peer.changed_map:
            return  # It was meant for the map before.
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
        elif isinstance(message, messages.TeamChoice):
            if peer.loaded and message.slot == peer.number:
                self._assign_team(peer, message.team)
        elif peer.loaded:
            # A first choice counts also when the round began again on its way: players may
            # spawn in the warm-up.
            loadout = parse_loadout(body, peer.number)
            if loadout is not None:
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
            if peer.health and peer.event_allowance.take():
                self._handle_report(peer, report)

    def _handle_report(self, peer: Peer, report: messages.Report) -> None:
        if isinstance(report, messages.Fall):
            self._fall(peer, report)
        elif isinstance(report, messages.LayingMine):
            self._begin_laying(peer)
        elif report.item in peer.items and (report.other is None or report.other in peer.items):
            self._move_item(peer, report)

    def _fall(self, peer: Peer, fall: messages.Fall) -> None:
        factor = combat.PART_FACTORS.get(fall.part)
        if factor is None or monotonic() < peer.protected_until:
            return
        lost = combat.truncated(fall.damage * factor)
        if lost:
            peer.lose_health(lost)
            # The original server does not count such a death.
            self._broadcast(messages.fallen(peer.number, peer.health, fall.part))

    def _begin_laying(self, peer: Peer) -> None:
        if peer.held_item in explosions.MINES and peer.laying is None:
            peer.laying = peer.held
            self._broadcast(messages.laying_mine(peer.number))
            asyncio.get_running_loop().call_later(
                explosions.MINE_LAID_AFTER, self._lay_mine, peer, peer.held, self._restarts
            )

    def _move_item(self, peer: Peer, move: messages.Handling) -> None:
        """Follow a move in the equipment.

        The hands count in any case, but others only see what real clients are known to send.
        """
        moved = {peer.items[n] for n in (move.item, move.other) if n is not None}
        fits_shoulder = moved <= combat.WEAPONS.keys() - combat.PISTOLS
        if move.end == messages.ANYWHERE and fits_shoulder:
            move = replace(move, end=messages.ON_SHOULDER)
        peer.move_item(move)
        uses_shoulder = messages.ON_SHOULDER in (move.start, move.end)
        if move.is_known and (fits_shoulder or not uses_shoulder):
            self._broadcast(messages.handled(peer.number, move))
        else:
            _LOG.debug("move not shown", extra={"slot": peer.number, "move": str(move)})

    def _use_door(self, peer: Peer, body: bytes) -> None:
        """Show everybody the use of a door, then the end of its movement."""
        door = messages.used_door(body, peer.number)
        if door is None:
            _LOG.debug("in-game record ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        if self._spawn_points is None or door not in self._spawn_points.world.doors:
            _LOG.debug("not a door", extra={"slot": peer.number, "door": door})
            return
        if not peer.message_allowance.take():
            return
        self._used.add(door)
        _LOG.info("door used", extra={"slot": peer.number, "door": door})
        self._broadcast(body)
        asyncio.get_running_loop().call_later(
            _DOOR_MOVE_TIME, self._finish_door, door, self._restarts
        )

    def _finish_door(self, door: int, restarts: int) -> None:
        if restarts == self._restarts:  # A restart puts the doors back.
            self._broadcast(messages.action_finished(door))

    def _relay_state(self, peer: Peer, body: bytes, *, newest: bool = True) -> None:
        """Pass what a living player does on to everybody who knows that player."""
        if self._spawn_points is None or not peer.health or not peer.knows_life:
            return
        try:
            state = parse_client_snapshot(body, peer.number, self._spawn_points.geometry)
        except ValueError:
            _LOG.debug("snapshot ignored", extra={"slot": peer.number, "body": body.hex()})
            return
        if state is None:
            return
        if newest:
            peer.follow(state)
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
                self._shoot(peer, shot)
            for throw in state.throws[:1]:
                self._throw(peer, throw)
        elif state.position is not None or state.step is not None:
            self._step_on_mine(peer)

    def _shoot(self, shooter: Peer, shot: Shot) -> None:
        """Let a shot or a knife hurt the first living player in its way."""
        item = shooter.held_item
        weapon = None if item is None or shot.stab else combat.WEAPONS.get(item)
        blow = combat.KNIVES.get(item) if item is not None and shot.stab else None
        if (weapon is None and blow is None) or not combat.is_plausible(
            shot, shooter.position, _MAX_STAB_DISTANCE if shot.stab else _MAX_MUZZLE_DISTANCE
        ):
            return
        hits = [
            (hit, other)
            for other in self._peers.values()
            if other is not shooter
            and other.health
            and (hit := combat.trace(shot, other.position, other.stance)) is not None
        ]
        if not hits:
            return
        hit, victim = min(hits, key=lambda found: found[0].reached)
        if monotonic() < victim.protected_until:
            return
        absorbed = (
            0.0
            if self._walls is None
            else self._walls.power_lost(shot.muzzle, shot.direction, hit.reached)
        )
        if weapon is not None:
            self._hit_by_shot(shooter, victim, shot, hit, weapon.damage(hit.distance) - absorbed)
        # That anything in the way stops a knife is local policy.
        elif blow is not None and hit.reached <= combat.STAB_REACH and not absorbed:
            if hit.part.number == combat.HEAD:
                victim.has_helmet = False
            lost = combat.truncated(blow * hit.part.factor)
            victim.lose_health(lost)
            self._broadcast(
                messages.stabbed(victim.number, victim.health, hit.part.number, shooter.number)
            )
            self._count_death(shooter, victim)

    def _hit_by_shot(
        self, shooter: Peer, victim: Peer, shot: Shot, hit: combat.Hit, damage: float
    ) -> None:
        if damage <= 0:
            return
        if (
            hit.part.number == combat.HEAD
            and victim.has_helmet
            and self._random.random() < combat.HELMET_CHANCE
        ):
            victim.has_helmet = False
            lost = combat.through_helmet(damage)
        else:
            lost = combat.truncated(damage * hit.part.factor)
        if not lost:
            return
        victim.lose_health(lost)
        self._broadcast(
            messages.hurt(
                victim.number,
                victim.health,
                hit.part.number,
                shooter.number,
                hit.offset,
                shot.direction,
            )
        )
        self._count_death(shooter, victim)

    # --- Explosions --------------------------------------------------------

    def _throw(self, peer: Peer, throw: Throw) -> None:
        """Let a grenade fly that the player really has."""
        bagged = peer.bagged_grenades()
        if throw.quick:
            # Which one the client takes is not known, so none leaves the list: a wrong guess
            # would make the server ignore the client's next move of that one.
            left = bagged[: len(bagged) - peer.quick_throws]
            number = left[-1] if left else None
        else:
            number = peer.held if peer.held_item in explosions.GRENADES else None
        start = Shot(throw.direction, throw.hand)
        if (
            number is None
            or peer.flying >= _MAX_FLYING
            or not combat.is_plausible(start, peer.position, _MAX_MUZZLE_DISTANCE)
        ):
            return
        explosive = explosions.GRENADES[peer.items[number]]
        if throw.quick:
            peer.quick_throws += 1
        else:
            peer.use_up(number)
        peer.flying += 1
        grenade = explosions.Grenade.thrown(explosive, throw.hand, throw.direction, throw.strength)
        now = asyncio.get_running_loop().time()
        self._fly_later(grenade, peer, self._restarts, now)

    def _fly_later(
        self, grenade: explosions.Grenade, thrower: Peer, restarts: int, now: float
    ) -> None:
        asyncio.get_running_loop().call_at(
            now + explosions.THROW_STEP, self._fly, grenade, thrower, restarts, now
        )

    def _fly(
        self, grenade: explosions.Grenade, thrower: Peer, restarts: int, before: float
    ) -> None:
        if (
            restarts != self._restarts
            or self._peers.get(thrower.number) is not thrower  # Nobody to name as the cause.
            or grenade.is_lost
        ):
            thrower.flying -= 1
            return
        touched = grenade.explosive.fuse is None and self._touches_player(grenade, thrower)
        if touched or grenade.advance(self._walls):
            thrower.flying -= 1
            self._explode(grenade.position, grenade.explosive, thrower)
        else:
            self._fly_later(grenade, thrower, restarts, before + explosions.THROW_STEP)

    def _touches_player(self, grenade: explosions.Grenade, thrower: Peer) -> bool:
        """Stop a grenade without a fuse at the first player in its next step."""
        direction, length = grenade.way(explosions.THROW_STEP)
        start = Shot(direction, grenade.position)
        if self._walls is not None:
            surface = self._walls.first_surface(grenade.position, direction, length)
            length = length if surface is None else surface.distance
        reached = [
            hit.reached
            for other in self._peers.values()
            if other.health
            and (other is not thrower or grenade.age >= explosions.LEAVES_THROWER_AFTER)
            and (hit := combat.trace(start, other.position, other.stance)) is not None
            and hit.reached <= length
        ]
        if reached:
            grenade.go(direction, min(reached))
        return bool(reached)

    def _explode(self, place: Vector, explosive: explosions.Explosive, by: Peer) -> None:
        """Hurt everybody near an explosion, the one who caused it too, and what can explode.

        Without the one who caused it, who has left, only other things explode.
        """
        near = [
            (peer, explosions.distance_squared(place, peer.position, peer.yaw, peer.held_item))
            for peer in self._peers.values()
            if peer.health and explosions.is_within(place, peer.position, explosive.radius)
        ]
        things = [
            (target, squares)
            for target in self._targets
            if (squares := target.squares(place, explosive.radius))
        ]
        reached = [
            (target, square)
            for target, squares in things
            if (square := target.nearest(self._walls, place, squares)) is not None
        ]
        doors = () if self._spawn_points is None else self._spawn_points.doors
        losses = explosions.damages(
            explosive,
            [square for _, square in (*near, *reached)],
            [
                *(square for _, squares in things for square in squares),
                *(
                    door.distance_squared(place)
                    for door in doors
                    if door.is_near(place, explosive.radius)
                ),
            ],
        )
        self._damage_targets(
            [
                (target, loss)
                for (target, _), loss in zip(reached, losses[len(near) :], strict=True)
            ],
            by,
        )
        if self._peers.get(by.number) is not by:
            return
        now = monotonic()
        for (victim, _), damage in zip(near, losses[: len(near)], strict=True):
            lost = combat.truncated(damage)
            if (
                lost <= 0
                or now < victim.protected_until
                or not explosions.is_open(self._walls, place, victim.position)
            ):
                continue
            victim.lose_health(lost)
            self._broadcast(messages.blown_up(victim.number, victim.health, by.number))
            self._count_death(by, victim)

    def _damage_targets(self, hits: list[tuple[explosions.Target, float]], by: Peer) -> None:
        loop = asyncio.get_running_loop()
        for target, loss in hits:
            target.lost += loss
            if target.is_gone:
                entity = FIRST_ENTITY + target.bomb.index
                if target.is_announced:
                    self._used.add(entity)
                    self._broadcast(messages.destroyed(entity))
                loop.call_later(target.delay, self._blow_up, target, by, self._restarts)

    def _blow_up(self, target: explosions.Target, by: Peer, restarts: int) -> None:
        """Let a destroyed tank or barrel explode; it counts for the one who destroyed it."""
        if restarts == self._restarts:
            self._explode(target.bomb.position, target.explosive, by)

    def _mine_body(self, mine: explosions.Mine) -> bytes:
        geometry = (self._spawn_points or AFRICA1).geometry
        return messages.mine_laid(
            mine.number, mine.owner, mine.item, mine.position, mine.normal, geometry
        )

    def _lay_mine(self, peer: Peer, number: int | None, restarts: int) -> None:
        """Put the mine from the player's hands on the ground."""
        if (
            restarts != self._restarts
            or self._peers.get(peer.number) is not peer
            or not peer.health
            or number is None
            or not number == peer.laying == peer.held
            or self._spawn_points is None
        ):
            return
        peer.laying = None
        position, normal = explosions.mine_place(self._walls, peer.position, peer.yaw)
        geometry = self._spawn_points.geometry
        if not geometry.holds(*geometry.quantize(position)) or len(self._mines) >= _MAX_MINES:
            return
        mine = explosions.Mine(
            self._next_mine,
            peer.number,
            peer.items[number],
            position,
            normal,
            monotonic() + explosions.MINE_ARMED_AFTER,
        )
        self._next_mine = (self._next_mine + 1) % _MINE_NUMBERS
        peer.use_up(number)
        self._mines.append((mine, peer))
        self._broadcast(self._mine_body(mine))

    def _step_on_mine(self, peer: Peer) -> None:
        now = monotonic()
        for entry in self._mines:
            mine, owner = entry
            if (
                mine.item == explosions.PLAYER_MINE
                and owner is not peer
                and now >= mine.armed_at
                and mine.is_touched(peer.position)
            ):
                self._mines.remove(entry)
                self._broadcast(messages.mine_gone(mine.number))
                self._explode(mine.blast, explosions.MINE, owner)
                return

    def _count_death(self, shooter: Peer, victim: Peer) -> None:
        if not victim.health and self._phase is _Phase.PLAYING:
            rank = shooter.score.rank
            victim.score.deaths += 1
            if shooter is victim:
                victim.score.points -= 1
            else:
                shooter.score.kills += 1
                shooter.score.points += 1
            if shooter.score.rank != rank:
                self._broadcast(messages.promoted(shooter.number, shooter.score.rank))
            _LOG.info("player killed", extra={"slot": victim.number, "by": shooter.number})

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
