"""The occupation style: zones, who takes them, and what the sides get for them.

The rules are those of the original server; docs/reference/occupation.md has them with their
evidence.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import atan2, hypot, sqrt

from hd2server.gamefiles.map_objects import Start, ZoneArea
from hd2server.gamefiles.maplist import Objective
from hd2server.session.loadout import Loadout
from hd2server.session.maps import quantize_angle
from hd2server.session.messages import ALLIES, AXIS, Score, SideScores, Spawn, promoted, wave
from hd2server.session.peer import Peer
from hd2server.session.reports import AUTO_TEAM
from hd2server.session.snapshot import Geometry, Vector
from hd2server.session.world import World, Zone, ZoneNews, zones_changed

NOBODY = 2
CHECK_INTERVAL = 1.0  # Seconds between two looks at who is in the zones.
FIRST_TAKING = 15.0  # Seconds on the clock of the map; the warm-up and 5 more.
_POINTS_PER_SECOND = 0.0125
FOR_FRIEND = 10  # Points that are lost for killing somebody of the own side.
_FOR_FREEING, _FOR_TAKING = 2, 5  # Points of everybody in the zone.
_CORNER = sqrt(0.75)  # From the middle of a zone, whose sides have the length 1.
_START_TRIES = 32
# Local policy: the original looks with a ray whether somebody stands there.
_TAKEN_WITHIN, _TAKEN_HEIGHT = 0.5, 2.0  # Metres.
_MAX_DIFFERENCE = 1.5  # Players that one side may have more, with equal shares.


def holds(area: ZoneArea, position: Vector) -> bool:
    """Tell whether a place on the map is in a zone."""
    x, y, z = area.place.undo(position)
    if area.is_round:
        return hypot(x, y, z) < _CORNER
    return max(abs(x), abs(y), abs(z)) <= 0.5


@dataclass(slots=True)
class ZoneState:
    entity: int
    area: ZoneArea
    owner: int
    taken_since: float | None = None  # None: nobody is taking it.
    seen: tuple[bool, bool] = (False, False)  # Axis and Allies there at the last look.
    used_starts: int = 0  # The last start position of the files is the first one.

    @property
    def shown(self) -> Zone:
        return Zone(self.entity, self.owner, self.area)


class Occupation:
    """The zones of one map; without any the style is another one and nothing happens here."""

    keeps_scores = False  # Whether the scores go on in the next round.

    def __init__(self, peers: Mapping[int, Peer], broadcast: Callable[[bytes], None]) -> None:
        self._peers = peers
        self._broadcast = broadcast
        self._zones: list[ZoneState] = []
        self._first: tuple[Zone, ...] = ()  # As the map begins.
        self._front_line = False
        self.evens_teams = True  # Whether a side that would be too large is refused.
        self._wave_interval = 0.0
        self._next_wave = 0.0  # Seconds of play until then.
        self._before = 0.0  # When the points were counted last,
        self._looked_at = 0.0  # and when the zones were looked at.
        self._points = [0.0, 0.0]
        self.scores = (Score(), Score())  # Of the fights of the Axis and the Allies.
        self._wins = [0, 0]

    def set_world(self, world: World | None, *, front_line: bool) -> None:
        """Take the zones of another map."""
        self._first = () if world is None else world.zones
        self._front_line = front_line
        self.begin_map()

    def set_respawn_time(self, seconds: int) -> None:
        """Change how long the dead wait, also in the wait that has begun [experiment]."""
        self._next_wave += seconds + 1.0 - self._wave_interval
        self._wave_interval = seconds + 1.0

    def begin_map(self) -> None:
        """Forget the rounds before."""
        self._next_wave = self._wave_interval
        self._wins = [0, 0]
        self.clear()

    @property
    def is_on(self) -> bool:
        return bool(self._first)

    def clear(self) -> None:
        """Give the zones back to those who have them when the map begins."""
        self._zones = [ZoneState(zone.entity, zone.area, zone.owner) for zone in self._first]

    def begin_round(self, now: float) -> None:
        self._points = [0.0, 0.0]
        self.scores = (Score(), Score())
        self._begin_looking(now)

    def _begin_looking(self, now: float) -> None:
        self._before = self._looked_at = now
        for zone in self._zones:
            zone.used_starts = 0

    def now(self, world: World) -> World:
        """Return the map with the zones as they are, for a player who joins."""
        zones = {zone.entity: zone.shown for zone in self._zones}
        return replace(world, things=tuple(zones.get(t.entity, t) for t in world.things))

    def give(self, entity: int, side: int) -> None:
        """Follow a script that gives a zone to a side."""
        for zone in self._zones:
            if zone.entity == entity and zone.owner != side:
                zone.owner, zone.taken_since = side, None
                self._broadcast(zones_changed([(ZoneNews.OWNER, zone.shown)]))

    # --- Objectives, for the style that has some ---------------------------

    def set_objectives(self, objectives: Sequence[Objective]) -> None:
        """Take the objectives of another map."""

    def set_objective(self, number: int, status: int) -> None:
        """Follow what a script says about an objective, from 1 on."""

    def announce(self) -> None:
        """Tell the players how things stand after the map began again."""

    def draw_vip(self) -> None:
        """Choose at the start of a round whose life is an objective."""

    def died(self, peer: Peer) -> None:
        """Somebody has died, whatever the cause."""

    def forget(self, peer: Peer) -> None:
        """Somebody has left."""

    # --- Fights ------------------------------------------------------------

    def are_friends(self, peer: Peer, other: Peer) -> bool:
        """Tell whether two different players fight for the same side."""
        return (
            self.is_on
            and peer is not other
            and peer.loadout is not None
            and other.loadout is not None
            and peer.loadout.side == other.loadout.side
        )

    def count_death(self, shooter: Peer | None, victim: Peer) -> None:
        """Count a death for the sides, whose scores hold nothing but these."""
        if not self.is_on or victim.loadout is None:
            return
        self.scores[victim.loadout.side].deaths += 1
        if shooter is None or shooter is victim or shooter.loadout is None:
            return
        score = self.scores[shooter.loadout.side]
        if self.are_friends(shooter, victim):
            score.points -= FOR_FRIEND
        else:
            score.points += 1
            score.kills += 1

    @property
    def side_scores(self) -> SideScores | None:
        """What the clock tells of the sides."""
        if not self.is_on:
            return None
        axis, allies = self._points
        return SideScores(self.scores, (int(axis), int(allies)), (self._wins[0], self._wins[1]))

    # --- Players -----------------------------------------------------------

    def refuses(self, peer: Peer, team: int) -> bool:
        """Tell whether the sides would differ too much.

        The original compares without looking which side is the larger one: at 4 to 0 it refuses
        both, and only the automatic choice helps.
        """
        teams = [other.team for other in self._peers.values() if other is not peer]
        teams.append(team)
        if not self.is_on or not self.evens_teams:
            return False
        return abs(teams.count(AXIS) - teams.count(ALLIES)) > _MAX_DIFFERENCE

    def side_for(self, peer: Peer, wanted: int) -> int | None:
        """Return the side that a player gets, or None if the wanted one is refused."""
        if wanted == AUTO_TEAM:
            # The original server gave its first nine clients the teams 1, 0, 1, 0, ...
            teams = [other.team for other in self._peers.values() if other is not peer]
            return ALLIES if teams.count(ALLIES) <= teams.count(AXIS) else AXIS
        return None if self.refuses(peer, wanted) else wanted

    def life(
        self, peer: Peer, team: int, loadout: Loadout, geometry: Geometry, round_time: float
    ) -> tuple[Loadout, Spawn] | None:
        """Return the equipment with its side and zone, and the place, or None without one.

        The original believes the side in the equipment. Who changed sides and has no new
        equipment yet comes back on the old side once more. Local policy: no other side than
        these two, or the balance could be evaded. ``round_time`` is 0 in the warm-up.
        """
        before = peer.loadout.side if peer.in_game and peer.loadout is not None else None
        side = loadout.side if loadout.side == before else team
        start = self.start(loadout.zone, side, geometry)
        if start is None:
            return None
        return replace(loadout, side=side, zone=start[0]), start[1]

    def start(self, wanted: int, side: int, geometry: Geometry) -> tuple[int, Spawn] | None:
        """Return the zone and the place where a player starts, or None if there is none.

        The wanted zone counts if the side has it. Otherwise it is the only one of the side.
        """
        own = [zone for zone in self._zones if zone.owner == side]
        chosen = [zone for zone in own if zone.entity == wanted] or own
        if len(chosen) != 1:
            return None
        zone = chosen[0]
        starts = zone.area.starts
        for _ in range(_START_TRIES if starts else 0):
            zone.used_starts += 1
            chosen_start = starts[-1 - (zone.used_starts - 1) % len(starts)]
            place = chosen_start.position
            if not self._is_taken(place):
                x, y, z = geometry.nearest(place)
                return zone.entity, Spawn(x, y, z, self._heading(chosen_start, side))
        return None

    def _is_taken(self, place: Vector) -> bool:
        return any(
            peer.health
            and hypot(peer.position[0] - place[0], peer.position[2] - place[2]) < _TAKEN_WITHIN
            and abs(peer.position[1] - place[1]) < _TAKEN_HEIGHT
            for peer in self._peers.values()
        )

    def _heading(self, start: Start, side: int) -> int:
        """Look towards the enemy."""
        place = start.position
        ends = min if side == ALLIES else max
        x, _, z = ends(self._zones, key=lambda zone: zone.area.order).area.place.position
        return quantize_angle(atan2(z - place[2], x - place[0]))

    def _inside(self, zone: ZoneState) -> list[Peer]:
        return [
            peer
            for peer in self._peers.values()
            if peer.health and peer.loadout is not None and holds(zone.area, peer.position)
        ]

    # --- Rounds ------------------------------------------------------------

    def count_points(self, now: float) -> None:
        """Pay the sides for the zones that they have, also while a round is over."""
        for zone in self._zones:
            if zone.owner != NOBODY:
                self._points[zone.owner] += _POINTS_PER_SECOND * (now - self._before)
        self._before = now

    def advance(self, now: float, map_time: float, point_limit: int) -> bool:
        """Follow the zones during a round; True when something but the time ends it."""
        is_time = now - self._looked_at >= CHECK_INTERVAL
        self._send_waves(now)
        self.count_points(now)
        news: list[tuple[ZoneNews, Zone]] = []
        for zone in self._zones:
            if is_time:
                news += self._look(zone, now, map_time)
            if zone.taken_since is not None and now - zone.taken_since > zone.area.seconds / 2:
                news += self._change_owner(zone, now)
        if news:
            self._broadcast(zones_changed(news))
        if not is_time:
            return False
        self._looked_at += CHECK_INTERVAL
        return self._is_decided(point_limit)

    def _send_waves(self, now: float) -> None:
        """The time runs on where it was when the round before ended."""
        self._next_wave -= now - self._before
        if self._next_wave <= 0:
            self._next_wave = self._wave_interval
            self._broadcast(wave())

    def _sides_in(self, zone: ZoneState) -> tuple[bool, bool]:
        sides = {peer.loadout.side for peer in self._inside(zone) if peer.loadout is not None}
        return AXIS in sides, ALLIES in sides

    def _look(
        self, zone: ZoneState, now: float, map_time: float
    ) -> Iterable[tuple[ZoneNews, Zone]]:
        """Begin or stop to take a zone, by who is there."""
        axis, allies = zone.seen = self._sides_in(zone)
        side = AXIS if axis else ALLIES
        has_one_enemy = axis != allies and zone.owner != side
        if zone.taken_since is None:
            if map_time >= FIRST_TAKING and has_one_enemy and self._may_take(zone, side):
                zone.taken_since = now
                yield ZoneNews.TAKING, zone.shown
        elif not has_one_enemy or not self._may_take(zone, side):
            zone.taken_since = None
            yield ZoneNews.STOPPED, zone.shown

    def _may_take(self, zone: ZoneState, side: int) -> bool:
        """On a map with a front line only what is next to an own zone can be taken."""
        if not self._front_line:
            return True
        own = [other.area.order for other in self._zones if other.owner == side]
        if not own:
            return zone.owner == NOBODY
        return zone.area.order + (1 if side == ALLIES else -1) in own

    def _change_owner(self, zone: ZoneState, now: float) -> Iterable[tuple[ZoneNews, Zone]]:
        """Free a zone after half of the time, or give it to those who are there.

        Like the original: the first half goes by the last look, up to a second ago; the second
        looks again, and if both sides have just met there, the Axis get the zone.
        """
        inside = self._inside(zone)
        axis, allies = self._sides_in(zone) if zone.owner == NOBODY else zone.seen
        side = AXIS if axis else ALLIES
        if not (axis or allies) or not self._may_take(zone, side):
            zone.taken_since = None
            yield ZoneNews.STOPPED, zone.shown
            return
        is_free = zone.owner == NOBODY
        zone.owner = side if is_free else NOBODY
        zone.taken_since = None if is_free else now
        for peer in inside:
            self._pay(peer, _FOR_TAKING if is_free else _FOR_FREEING)
        yield ZoneNews.OWNER, zone.shown
        if not is_free:
            yield ZoneNews.TAKING, zone.shown

    def _pay(self, peer: Peer, points: int) -> None:
        rank = peer.score.rank
        peer.score.points += points
        if peer.score.rank != rank:
            self._broadcast(promoted(peer.number, peer.score.rank))

    def _is_decided(self, point_limit: int) -> bool:
        owners = [zone.owner for zone in self._zones]
        alive = {
            peer.loadout.side
            for peer in self._peers.values()
            if peer.health and peer.loadout is not None
        }
        return (
            (point_limit != 0 and point_limit <= int(max(self._points)))
            or any(side not in owners and side not in alive for side in (AXIS, ALLIES))
            or any(owners.count(side) == len(owners) for side in (AXIS, ALLIES))
        )

    def end_round(self) -> int:
        """Count the round for the side that won it and return the side."""
        owners = [zone.owner for zone in self._zones]
        axis, allies = (int(points) for points in self._points)
        has_all = owners.count(ALLIES) == len(owners)
        winner = ALLIES if has_all or (allies > axis and ALLIES in owners) else AXIS
        self._wins[winner] += 1
        return winner
