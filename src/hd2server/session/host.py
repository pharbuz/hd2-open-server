"""HD2's UDP game-session transport, separate from the DirectPlay 8 handshake."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from math import isfinite
from random import Random
from time import monotonic
from typing import cast

from hd2server.gamefiles.figures import Figures
from hd2server.gamefiles.game_map import GameMap
from hd2server.gamefiles.items import Item
from hd2server.gamefiles.maplist import Objective
from hd2server.session import combat, messages, reports
from hd2server.session.administration import Administration
from hd2server.session.cooperative import Cooperative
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
from hd2server.session.loadout import IN_BACKPACK, ON_BACK, ON_SHOULDER, Loadout, parse_loadout
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.objectives import Objectives
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer, Unacked
from hd2server.session.rounds import Phase, Rounds
from hd2server.session.settings import MapSettings, SessionSettings, Style
from hd2server.session.sides import Sides
from hd2server.session.snapshot import (
    VehicleState,
    appeared,
    empty_snapshot,
    encode_snapshot,
    parse_client_snapshot,
)
from hd2server.session.soldiers import MEASURED, Soldier
from hd2server.session.vehicles import Vehicles
from hd2server.udp import Address

_PERIODIC_INTERVAL = 5.05  # seconds between clock updates, as recorded
_HEARTBEAT_INTERVAL = 0.05
_PROBE_INTERVAL = 2.0  # [CONFIRMED: static, 0x7A71C0]
_PEER_IDLE_TIMEOUT = 30.0
# The original server had given its clients item numbers up to 1941 when a recording ended.
_MAX_OBJECTS = 1942
# Limits for input, local policy: the recorded clients stay below 146 and 27 bytes.
_MAX_DATAGRAM = 1500
_MAX_STATE = 128
_NO_NEWS = empty_snapshot()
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


_RULES = {Style.OBJECTIVES: Objectives, Style.COOPERATIVE: Cooperative}


class GameSessionHost(asyncio.DatagramProtocol):
    """Serve the separate UDP game session for the players that DirectPlay admitted."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 31568,
        *,
        retry_interval: float = 0.1,
        periodic_interval: float = _PERIODIC_INTERVAL,
        style: Style = Style.DEATHMATCH,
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
        self._periodic_task: asyncio.Task[None] | None = None
        self._heartbeat_task: asyncio.Task[None] | None = None
        # Called after a player joins the game session and after players leave.
        self.on_peers_changed: Callable[[], None] | None = None
        # Called with the DPNID of a player this host removed on its own.
        self.on_dropped: Callable[[int], None] | None = None
        self._map_settings = MapSettings()
        self.rules: SessionSettings | None = None  # None: nothing ends a round.
        self._spawn_points: SpawnPoints | None = None
        self._vehicles = Vehicles(self._peers, self._broadcast)
        self._occupation = _RULES.get(style, Occupation)(self._peers, self._broadcast)
        self._fight = Fight(
            self._peers,
            self._broadcast,
            self._vehicles,
            self._occupation,
            lambda: self.rounds.phase is not Phase.WARM_UP,
        )
        self._sides = Sides(self._peers)
        self.rounds = Rounds(
            self._peers, self._broadcast, self._fight, self._vehicles, self._occupation, self._sides
        )
        self._random = Random()  # Start positions.
        self._people: Sequence[Soldier] = MEASURED
        self.administration = Administration(
            self._peers, self._broadcast, self._send_reliable, self.rounds
        )
        self.administration.change_rules = self.change_rules
        self.administration.rules = lambda: self.rules or SessionSettings()

    def set_people(self, people: Sequence[Soldier]) -> None:
        """Tell what the soldiers can do whom players choose."""
        self._people = people

    def set_items(self, table: Mapping[int, Item], figures: Figures | None = None) -> None:
        """Tell about items, without which nobody can take anything, and the shape of soldiers."""
        self._fight.set_items(table)
        self._fight.figures = figures

    def set_map(
        self,
        map_settings: MapSettings,
        spawn_points: SpawnPoints | None,
        walls: GameMap | None = None,
        *,
        front_line: bool = False,
        objectives: Sequence[Objective] = (),
        balanced: tuple[int, int] | None = None,
    ) -> None:
        """Select the map; connected players go there at once.

        ``front_line`` tells whether zones can only be taken one after the other; ``objectives``
        are for the style of that name; ``balanced`` has the shares of the Allies and the Axis.
        Without ``walls`` shots go through everything.
        """
        if self.rules is not None:
            map_settings = map_settings.with_rules(self.rules)
        self._remember_for_loading(map_settings)
        self._map_settings = map_settings
        self._spawn_points = spawn_points
        self._fight.set_map(spawn_points, walls)
        world = None if spawn_points is None else spawn_points.world
        self._occupation.set_world(world, front_line=front_line)
        self._occupation.set_objectives(objectives)
        self._sides.set_shares(balanced)
        self.rounds.set_map(self._map_settings)

    def set_rules(self, rules: SessionSettings) -> None:
        """Let other rules count from now on, also in a round that runs."""
        players = min(rules.max_clients, self._occupation.most_players)
        rules = replace(rules, max_clients=players)
        self.rules = rules
        self._map_settings = self._map_settings.with_rules(rules)
        self.rounds.set_rules(rules)
        self._occupation.set_respawn_time(rules.respawn_time)
        self._occupation.set_lives(rules.coop_lives, is_shared=rules.team_lives != 0)
        self._sides.are_evened = rules.auto_team_balance != 0
        self._fight.set_rules(rules)
        self._fight.troops.set_difficulty(rules.coop_difficulty)
        self.administration.max_ping = rules.max_ping
        self.administration.max_inactivity = rules.max_inactivity
        self._peers_changed()

    def change_rules(self, rules: SessionSettings, times: int) -> None:
        """Like the original, tell everybody once for each rule that the administrator gave."""
        self.set_rules(rules)
        for _ in range(times):
            self._broadcast(messages.new_rules(self._map_settings))

    @property
    def capacity(self) -> int:
        """Number of players the current map has room for."""
        points = self._spawn_points
        allowed = _CONNECTION_NUMBERS
        if self.rules is not None:
            allowed = min(allowed, max(0, self.rules.max_clients))
        if self._occupation.is_on:
            return allowed
        limit = _UNSPAWNED_PLAYERS if points is None else len(points.spawns)
        return min(limit, allowed)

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
        """What the Axis and the Allies got for zones or objectives; None in a deathmatch."""
        scores = self._occupation.side_scores
        return None if scores is None else scores.points

    @property
    def round_elapsed(self) -> float | None:
        """Return the round clock in seconds, or None while nobody has joined."""
        return self.rounds.elapsed

    def _peers_changed(self) -> None:
        if self.on_peers_changed is not None:
            self.on_peers_changed()

    # --- Players -----------------------------------------------------------

    def admit(self, name: str, dpnid: int, ip: str) -> int | None:
        """Take a DirectPlay client in and return its connection number, or None when full."""
        if len(self._peers) >= self.capacity:
            _LOG.warning("server full", extra={"peer": ip})
            return None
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
            self._occupation.forget(peer)
        if not self._peers:
            self.rounds.forget()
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
        self.rounds.forget()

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
        for peer in self._peers.values():
            if peer.loaded:
                self._send_reliable(peer, body, update)
            elif peer.missed:
                peer.missed.append((body, peer.other_round))

    async def _periodic_loop(self) -> None:
        """Send the clock to everybody who has the roster."""
        while True:
            await asyncio.sleep(self._periodic_interval)
            if self.rounds.phase is not Phase.WARM_UP:
                self._broadcast(self.rounds.clock(monotonic()))

    # --- Heartbeat ---------------------------------------------------------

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
            if now - peer.last_seen >= _PEER_IDLE_TIMEOUT
            or len(peer.unacked) + len(peer.missed) > _MAX_UNACKED
        ]
        if silent:
            self._drop(silent, "player timed out")
        if self.rounds.started_at is not None:
            self._fight.scripts.advance(now)
            self._fight.blasts.advance()
        self.rounds.advance(now)
        self._ask_for_answers(now)
        self.administration.look(now)
        for peer in self._loaded_peers():
            self._send(peer, (self._next_update(peer),))
            self._resend_oldest(peer, now)
        for states in (self._fight.troops.states(), self._fight.guns.states()):
            if states is None:
                continue
            for peer in self._loaded_peers():
                self._send(peer, (self._next_update(peer, states),))
        if self._spawn_points is not None:
            drivers = self._fight.drivers
            for pose in (
                *self._vehicles.poses(now, self._spawn_points.geometry, drivers.under_way),
                *drivers.states(now),
            ):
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

    # --- Joining -----------------------------------------------------------

    def _send_record_zero(self, peer: Peer, now: float) -> None:
        if peer.record_zero is None:
            peer.asked_at = now  # The first probe follows an interval later.
            players = [
                (other.name, other.side, other.score.rank)
                for _, other in sorted(self._peers.items())
                if other is peer or other.record_zero is not None
            ]
            peer.record_zero = messages.settings(self._map_settings, players)
            peer.known_rules = self._map_settings.rules
            peer.things = 0 if self._spawn_points is None else self._spawn_points.thing_count
        peer.record_zero_sent_at = now
        # The first record travels alone and acknowledges nothing.
        self._send(peer, (Record(RELIABLE_TAG, MESSAGE_CLASS, 0, peer.record_zero),))

    def _let_in(self, peer: Peer, things: int) -> None:
        """Answer the report that the client has loaded a map with so many things."""
        if peer.things not in (0, things):
            self._drop([peer], "player has another version of the map")
        elif peer.missed:
            self._catch_up(peer)
        else:
            self._send_roster(peer)

    def _remember_for_loading(self, following: MapSettings) -> None:
        """Keep from now on what everybody is told for players who still load the present map.

        The original only looks at the number of things that they report. With that of the map before
        it never answers, and the player stays there with nothing to choose [CONFIRMED: experiment,
        real client]. This server lets them join the map before and takes them along at once.
        """
        loading = [
            peer
            for peer in self._peers.values()
            if peer.record_zero is not None and not peer.loaded and not peer.missed
        ]
        if not loading or messages.next_map(following) == messages.next_map(self._map_settings):
            return  # The client is right with the same map once more.
        world = self._occupation.now((self._spawn_points or AFRICA1).world)
        players = {p.number: (p.dpnid, p.name, p.score, None) for p in self._peers.values()}
        for peer in loading:
            peer.missed.append((messages.roster(players, world), peer.other_round))
            if peer.known_rules != self._map_settings.rules:
                peer.missed.append((messages.new_rules(self._map_settings), peer.other_round))
        if self.rounds.started_at is None:
            self.rounds.begin()  # Otherwise nobody is told of the next map.

    def _catch_up(self, peer: Peer) -> None:
        """Tell a player who loaded the map before what everybody else was told since."""
        missed, peer.missed = peer.missed, []
        present, peer.loaded = peer.other_round, True
        for body, peer.other_round in missed:
            self._send_reliable(peer, body)
        peer.other_round = present
        for other in self._peers.values():
            if other.in_game:
                peer.announced[other.number] = peer.last_sent
        _LOG.info("player joined late", extra={"peer": peer.address, "slot": peer.number})
        self._peers_changed()

    def _send_roster(self, peer: Peer) -> None:
        """Answer a loaded map with all players and, for the first one, start the round."""
        players = {p.number: (p.dpnid, p.name, p.score, p.soldier()) for p in self._peers.values()}
        points = self._spawn_points or AFRICA1  # Without a known map nobody can play anyway.
        peer.loaded = True
        world = self._fight.now(self._occupation.now(self._vehicles.now(points.world)))
        used, ground = self._fight.used, self._fight.ground
        self._send_reliable(peer, messages.roster(players, world, used, ground))
        for other in self._peers.values():
            if other.in_game:
                peer.announced[other.number] = peer.last_sent
        _LOG.info("player joined", extra={"peer": peer.address, "slot": peer.number})
        if self.rounds.started_at is None:
            self.rounds.begin()
            self._send_reliable(peer, messages.round_started())
        if peer.known_rules != self._map_settings.rules:
            # Changed while the player loaded the map. The original does not tell (experiment).
            self._send_reliable(peer, messages.new_rules(self._map_settings))
        self._peers_changed()

    def _assign_team(self, peer: Peer, wanted: int) -> None:
        team = self._sides.side_for(peer, wanted)
        if team is not None:
            peer.team = team
        # A refusal names the side before, or none.
        shown = reports.AUTO_TEAM if peer.team is None else peer.team
        self._broadcast(messages.team_assigned(peer.number, shown))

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
        lying = self._fight.things.lying.values()
        elsewhere = {number for thing in lying for number in (thing.object, *thing.inside)}
        for peer in self._peers.values():
            elsewhere |= peer.items.keys()
        for soldier in self._fight.troops.bodies.values():
            elsewhere |= soldier.items.keys()
        used += [(number, number + 1) for number in elsewhere]
        for first in (
            self.rounds.next_object,
            self.rounds.first_object,
            # What lies there from the start has numbers among those of the map.
            *(end for _, end in sorted(used) if end > self.rounds.first_object),
        ):
            end = first + count
            if end <= _MAX_OBJECTS and all(end <= a or b <= first for a, b in used):
                return first
        return None

    def _take_objects(self, first: int, count: int) -> None:
        """Give out numbers that are free; a new weapon does not have the rounds of an old one."""
        self._fight.magazines.forget(range(first, first + count))
        self.rounds.next_object = first + count

    def _spawn(self, peer: Peer, loadout: Loadout) -> None:
        """Put a player on the map: for the first time or with a new life."""
        points = self._spawn_points
        if points is None:
            return
        spawn: messages.Spawn | None = None
        if self._occupation.is_on:
            if peer.team is None:
                return
            round_time = self.rounds.time(monotonic())
            start = self._occupation.life(peer, peer.team, loadout, points.geometry, round_time)
            if start is None:
                self._broadcast(messages.no_start(peer.number, first=not peer.in_game))
                return
            loadout, spawn = start
        else:
            loadout = replace(loadout, side=messages.AXIS)
        loadout = replace(loadout, refused=self._fight.things.refused(loadout))
        first_object = self._free_objects(loadout.object_count)
        if first_object is None:
            _LOG.warning("no object numbers left", extra={"slot": peer.number})
            return
        if self._occupation.is_on and not self._occupation.takes_life(peer):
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
        peer.protected_until = peer.active_at + self._fight.spawn_protection
        self._take_objects(first_object, loadout.object_count)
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
        message = reports.parse_client_message(body)
        if isinstance(message, reports.Chat):
            if peer.loaded and message.slot == peer.number and peer.message_allowance.take():
                peer.active_at = monotonic()
                self._broadcast(messages.chat(message))
            return
        if isinstance(message, reports.Password | reports.Command):
            if peer.loaded and peer.message_allowance.take():
                if isinstance(message, reports.Command):
                    self.administration.run(peer, message.text)
                elif message.slot == peer.number:
                    self.administration.log_in(peer, message.text)
            return
        if old_round and peer.changed_map and not peer.missed:
            return  # It was meant for the map before.
        if isinstance(message, reports.TeamChoice):
            # Also during the game, dead or alive; it counts from the next life on.
            if peer.loaded and message.slot == peer.number and peer.choice_allowance.take():
                self._assign_team(peer, message.team)
            return
        if peer.in_game:
            self._handle_in_game(peer, body, old_round=old_round)
        elif isinstance(message, reports.MapLoaded):
            if peer.loaded or message.slot != peer.number:
                return
            self._let_in(peer, message.things)
        elif peer.loaded:
            # A first choice counts also when the round began again on its way: players may
            # spawn in the warm-up.
            loadout = parse_loadout(body, peer.number, people=self._people)
            if loadout is not None and peer.choice_allowance.take():
                self._spawn(peer, loadout)

    def _handle_in_game(self, peer: Peer, body: bytes, *, old_round: bool) -> None:
        # Like the original server, do not insist that the player is dead: only the client
        # knows of deaths that this server does not handle.
        again = parse_loadout(body, peer.number, respawn=True, people=self._people)
        if old_round:
            return  # The client asks for its life once more when the new round starts.
        if again is not None:
            if peer.message_allowance.take():
                self._spawn(peer, again)
            return
        points = self._spawn_points
        widths = None if points is None else points.geometry.widths
        told = reports.parse_reports(body, peer.number, widths)
        if not told and (put := reports.put_into(body, peer.number)) is not None:
            if peer.health and peer.event_allowance.take():
                self._fight.hand_over(peer, put[1], put[0])
        elif not told:
            self._fight.doors.use(peer, body)
        for report in told:
            of_car = isinstance(report, reports.LostCar | reports.FuelLeft)
            if not peer.health and not of_car:
                continue
            if peer.event_allowance.take():
                self._handle_report(peer, report)

    def _handle_report(self, peer: Peer, report: reports.Report) -> None:
        if isinstance(report, reports.Fall):
            self._fight.fall(peer, report)
        elif isinstance(report, reports.LayingMine):
            self._fight.mines.begin(peer)
        elif isinstance(report, reports.Dropping):
            self._fight.things.drop(peer, report)
        elif isinstance(report, reports.Taking):
            self._fight.things.take(peer, report.number)
        elif isinstance(report, reports.TakingSupplies):
            number = self._free_objects(1)
            if number is not None and self._fight.supplies.take(peer, report, number, monotonic()):
                self._take_objects(number, 1)
        elif isinstance(report, reports.LostCar):
            self._fight.wrecks.lose(report.entity, peer)
        elif isinstance(report, reports.CarHurts):
            self._fight.wrecks.crash(report, peer)
        elif isinstance(report, reports.CarPushed):
            self._fight.wrecks.push(report, peer)
        elif isinstance(report, reports.FuelLeft):
            self._vehicles.use_fuel(peer, report)
        elif isinstance(report, reports.Disarming):
            self._fight.works.disarm(peer, report)
        elif isinstance(report, reports.CuttingWire):
            self._fight.works.cut_wire(peer, report.wire)
        elif isinstance(report, reports.Defusing):
            self._fight.charges.work(peer, reports.DEFUSE, report.target, report.parameter)
        elif isinstance(report, reports.PuttingDown):
            self._fight.charges.put_down(peer, report.target)
        elif isinstance(report, reports.Riding):
            wish = report.action, report.target, report.seat
            if not self._fight.charges.act(peer, *wish):
                self._vehicles.act(peer, report)
        elif report.owner is not None:
            self._fight.hand_over(peer, report)
        elif report.item in peer.items and (report.other is None or report.other in peer.items):
            self._move_item(peer, report)

    def _move_item(self, peer: Peer, move: reports.Handling) -> None:
        """Follow a move in the equipment.

        The hands count in any case, but others only see what real clients are known to send.
        """
        bag = peer.worn.get(ON_BACK)
        is_of_back = ON_BACK in (move.start, move.end) or bag in (move.item, move.other)
        if peer.packed and bag is not None and is_of_back:
            return  # Local policy: what is inside would be left without a backpack.
        places = {peer.place_of(n) for n in (move.item, move.other) if n is not None}
        if IN_BACKPACK in {move.start, move.end, *places}:
            done = self._fight.things.moved(peer, move)
            if done is not None:
                peer.move_item(done)
                self._broadcast(messages.handled(peer.number, done))
            return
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
                if shot.stab or self._fight.magazines.takes_shot(peer, shot):
                    self._fight.shoot(peer, shot)
            for throw in state.throws[:1]:
                self._fight.grenades.throw(peer, throw)
            for load in state.loads[:1]:
                self._fight.magazines.load(peer, load)
        elif peer.seat is None and (state.position is not None or state.step is not None):
            self._fight.mines.step_on(peer)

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
                ammunition = self._vehicles.ammunition(state)
                if (gun := self._vehicles.gun(state.entity)) is not None:
                    ammunition = self._fight.guns.ammunition(gun)
                self._fight.fire(peer, shot, ammunition, self._vehicles.weapon(state))
        for car in steps:
            if self._fight.mines.drive_over(peer, car):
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
