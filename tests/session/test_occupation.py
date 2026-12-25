"""The occupation style: zones, points, sides. The times and bytes are those of the original."""

from __future__ import annotations

from dataclasses import replace
from math import atan2

import pytest

from hd2server.gamefiles.game_map import Place
from hd2server.gamefiles.map_objects import Start, ZoneArea
from hd2server.server import _status
from hd2server.session import host as gs
from hd2server.session import messages, rounds
from hd2server.session.loadout import parse_loadout
from hd2server.session.maps import AFRICA1, SpawnPoints, quantize_angle
from hd2server.session.messages import ALLIES, AXIS, Score, SideScores
from hd2server.session.occupation import NOBODY, Occupation, holds
from hd2server.session.peer import Peer
from hd2server.session.reports import AUTO_TEAM
from hd2server.session.snapshot import Vector
from hd2server.session.world import Zone, ZoneNews, zones_changed
from scripted_players import (
    CHOICE,
    SETTINGS,
    ScriptedClient,
    aim_at,
    for_slot,
    hits_seen,
    hosting,
    run_exchange,
    shoot_record,
    subtype_of,
)

_NO_TURN = (0.0, 0.0, 0.0, 1.0)
_FAR = (500.0, 0.0, 500.0)
_FIRST = 200  # The entity of the first zone.


def _area(order: int, x: float, owner: int, starts: tuple[Start, ...] = ()) -> ZoneArea:
    place = Place((x, 0.0, 0.0), _NO_TURN, (10.0, 10.0, 10.0))
    return ZoneArea(f"zone{order}", order, False, owner, 15, place, starts)


def _starts(x: float) -> tuple[Start, ...]:
    return tuple(Start((x + n, 0.0, 0.0), 0.0) for n in range(3))


def _points(*owners: int, seconds: float = 15) -> SpawnPoints:
    zones = tuple(
        Zone(
            _FIRST + n,
            owner,
            replace(_area(n, 40.0 * n, owner, _starts(40.0 * n)), seconds=seconds),
        )
        for n, owner in enumerate(owners)
    )
    world = replace(AFRICA1.world, things=(*AFRICA1.world.things, *zones))
    return replace(AFRICA1, world=world, spawns=())


def _peer(number: int, side: int, position: Vector = _FAR) -> Peer:
    loadout = parse_loadout(CHOICE)
    assert loadout is not None
    peer = Peer(number, 1000 + number, b"Test", "127.0.0.1", 0.0, health=585, position=position)
    peer.loadout, peer.team = replace(loadout, side=side), side
    return peer


class _Game:
    """An occupation whose time goes on in tenths of a second."""

    def __init__(self, *owners: int, front_line: bool = False, point_limit: int = 0) -> None:
        self.peers: dict[int, Peer] = {}
        self.sent: list[tuple[float, bytes]] = []
        self.tenths = 0
        self.point_limit = point_limit
        self.occupation = Occupation(
            self.peers, lambda body: self.sent.append((self.tenths / 10, body))
        )
        self.world = _points(*owners).world
        self.occupation.set_world(self.world, front_line=front_line)
        self.occupation.set_respawn_time(1000)
        self.occupation.begin_round(0.0)
        # Somebody far away on both sides, so that the round goes on.
        self.add(AXIS)
        self.add(ALLIES)

    def add(self, side: int, position: Vector = _FAR) -> Peer:
        peer = _peer(len(self.peers), side, position)
        self.peers[peer.number] = peer
        return peer

    def play(self, seconds: float) -> bool:
        """Return whether something ended the round."""
        for _ in range(round(seconds * 10)):
            self.tenths += 1
            now = self.tenths / 10
            if self.occupation.advance(now, now + 10, self.point_limit):
                return True
        return False

    def owners(self) -> list[int]:
        return [zone.owner for zone in self.occupation.now(self.world).zones]

    def news(self) -> list[bytes]:
        return [body for _, body in self.sent]


def _zone(number: int, owner: int = NOBODY) -> Zone:
    return Zone(_FIRST + number, owner, _area(number, 40.0 * number, owner))


def test_zone_records_match_recordings() -> None:
    zone = Zone(85, 1, _area(0, 0, 1))  # Burma1, and what one player did there.
    lost = replace(zone, owner=NOBODY)
    axis = replace(zone, owner=AXIS)
    assert zones_changed([(ZoneNews.TAKING, zone)]).hex() == "ad0a26"
    assert zones_changed([(ZoneNews.STOPPED, zone)]).hex()[:4] == "ad8a"
    assert zones_changed([(ZoneNews.OWNER, zone)]).hex() == "ad0a9b"
    assert zones_changed([(ZoneNews.OWNER, axis)]).hex() == "ad0a99"
    both = zones_changed([(ZoneNews.OWNER, lost), (ZoneNews.TAKING, lost)])
    # The last bits are garbage in the recording.
    assert both.hex()[:10] == "ad0a6d5530"


def test_other_records_match_recordings() -> None:
    assert messages.wave().hex() == "140200006002"
    assert messages.no_start(3, first=True).hex()[:10] == "f401000060"
    assert messages.round_over(ALLIES).hex()[:10] == "b4010000a0"


def test_clock_with_sides_matches_recording() -> None:
    raw = bytes.fromhex(
        "140100000000000001000002fb071000004000000000000086020010000020842c030040e80400000000010000"
        "ee1f800000800002000898"
    )
    scores = [
        (0, Score(deaths=1)),
        (1, Score(-10, 1, 1)),
        (2, Score()),
        (3, Score(5, 0, 1)),
    ]
    sides = SideScores((Score(deaths=1), Score(-9, 1, 2)), (1, 1), (0, 1))
    assert messages.clock(26_000, 40_200, scores, sides) == raw


@pytest.mark.parametrize("is_round", [False, True])
def test_a_zone_holds_its_box_or_ball(is_round: bool) -> None:
    turned = Place((10.0, 5.0, 20.0), (0.0, 0.3826834, 0.0, 0.9238795), (4.0, 2.0, 6.0))
    area = ZoneArea("zone1", 0, is_round, 2, 15, turned, ())
    for own, is_inside in (
        ((0.0, 0.0, 0.0), True),
        ((0.49, 0.49, 0.49), True),
        ((0.51, 0.0, 0.0), is_round),
        ((0.0, 0.0, 0.86), is_round),
        ((0.0, 0.0, 0.87), False),
    ):
        assert holds(area, turned.apply(own)) is is_inside


def test_a_free_zone_is_taken_after_half_of_the_time() -> None:
    game = _Game(ALLIES, NOBODY, AXIS)
    taker = game.add(ALLIES, (40.0, 0.0, 0.0))
    friend = game.add(ALLIES, (41.0, 0.0, 0.0))
    dead = game.add(ALLIES, (41.0, 0.0, 0.0))
    dead.health = 0
    game.play(4.9)
    assert not game.sent  # Not before the clock of the map shows 15 seconds.
    game.play(7.5)
    assert game.sent == [(5.0, zones_changed([(ZoneNews.TAKING, _zone(1))]))]
    game.play(0.3)
    when, body = game.sent[-1]
    assert 12.5 <= when <= 12.7
    assert body == zones_changed([(ZoneNews.OWNER, _zone(1, ALLIES))])
    assert game.owners() == [ALLIES, ALLIES, AXIS]
    assert [peer.score.points for peer in (taker, friend, dead)] == [5, 5, 0]
    # The scores of the sides hold only fights.
    assert game.occupation.scores == (Score(), Score())


def test_a_zone_of_the_enemy_is_free_first() -> None:
    game = _Game(ALLIES, ALLIES, AXIS)
    taker = game.add(AXIS, (40.0, 0.0, 0.0))
    game.play(12.7)
    lost = _zone(1)
    assert game.news()[-1] == zones_changed([(ZoneNews.OWNER, lost), (ZoneNews.TAKING, lost)])
    assert (game.owners()[1], taker.score.points) == (NOBODY, 2)
    game.play(7.6)
    assert game.news()[-1] == zones_changed([(ZoneNews.OWNER, _zone(1, AXIS))])
    assert (game.owners()[1], taker.score.points) == (AXIS, 7)


def test_an_enemy_in_the_zone_stops_it() -> None:
    game = _Game(ALLIES, NOBODY, AXIS)
    game.add(ALLIES, (40.0, 0.0, 0.0))
    enemy = game.add(AXIS)
    game.play(11)
    enemy.position = (40.0, 0.0, 0.0)
    game.play(1)
    stopped = zones_changed([(ZoneNews.STOPPED, _zone(1))])
    taking = zones_changed([(ZoneNews.TAKING, _zone(1))])
    assert game.news() == [taking, stopped]
    game.play(20)
    assert len(game.sent) == 2
    enemy.position = _FAR
    game.play(8)
    assert game.news() == [taking, stopped, taking]  # From the beginning again.
    assert game.owners()[1] == NOBODY


def test_who_comes_between_two_looks() -> None:
    """[CONFIRMED: static] The first half goes by the last look, the second looks again."""
    game = _Game(ALLIES, NOBODY, AXIS)
    ally = game.add(ALLIES, (40.0, 0.0, 0.0))
    axis = game.add(AXIS)
    game.play(12.4)
    axis.position = (40.0, 0.0, 0.0)
    game.play(0.4)
    assert game.owners()[1] == AXIS
    game = _Game(ALLIES, ALLIES, AXIS)
    axis = game.add(AXIS, (40.0, 0.0, 0.0))
    ally = game.add(ALLIES)
    game.play(12.4)
    ally.position = (40.0, 0.0, 0.0)
    game.play(0.4)
    assert game.owners()[1] == NOBODY
    assert axis.score.points == ally.score.points == 2
    game.play(1)
    assert game.news()[-1] == zones_changed([(ZoneNews.STOPPED, _zone(1))])


def test_a_front_line_moves_step_by_step() -> None:
    game = _Game(AXIS, AXIS, NOBODY, ALLIES, ALLIES, front_line=True)
    first = game.add(ALLIES, (0.0, 0.0, 0.0))
    game.play(15)
    assert not game.sent
    first.position = (80.0, 0.0, 0.0)
    game.play(9)
    assert game.owners() == [AXIS, AXIS, ALLIES, ALLIES, ALLIES]
    first.position = (40.0, 0.0, 0.0)
    game.play(17)
    assert game.owners() == [AXIS, ALLIES, ALLIES, ALLIES, ALLIES]


def test_points_for_zones_end_a_round() -> None:
    game = _Game(ALLIES, ALLIES, AXIS, point_limit=1)
    assert game.play(60)
    assert game.tenths in (400, 410)  # 2 zones, 0.0125 points a second each.
    sides = game.occupation.side_scores
    assert sides is not None
    assert (sides.points, sides.wins) == ((0, 1), (0, 0))
    assert game.occupation.end_round() == ALLIES
    # They go on being paid until the next round, which does not forget who won.
    game.occupation.count_points(81.0)
    sides = game.occupation.side_scores
    assert sides is not None
    assert (sides.points, sides.wins) == ((1, 2), (0, 1))
    game.occupation.clear()
    game.occupation.begin_round(91.0)
    sides = game.occupation.side_scores
    assert sides is not None
    assert (sides.points, sides.wins) == ((0, 0), (0, 1))


def test_all_zones_or_no_way_back_end_a_round() -> None:
    game = _Game(ALLIES, ALLIES, NOBODY)
    assert not game.play(10)
    game.peers[0].health = 0  # The last one of the Axis, which has no zone.
    assert game.play(1)
    assert game.occupation.end_round() == AXIS  # As recorded: 0 to 0 points.
    game = _Game(ALLIES, ALLIES)
    assert game.play(1)
    assert game.occupation.end_round() == ALLIES
    game = _Game(AXIS, AXIS)
    assert game.play(1)
    assert game.occupation.end_round() == AXIS


def test_waves_go_on_where_the_round_before_ended() -> None:
    game = _Game(ALLIES, AXIS)
    game.occupation.set_world(game.world, front_line=False)
    game.occupation.set_respawn_time(30)
    game.occupation.begin_round(0.0)
    assert not game.play(20)
    game.occupation.clear()
    game.occupation.begin_round(20.0)
    game.play(45)
    assert [round(when) for when, _ in game.sent] == [31, 62]
    assert set(game.news()) == {messages.wave()}


def test_players_start_in_a_zone_of_their_side() -> None:
    game = _Game(ALLIES, AXIS, AXIS)
    geometry = AFRICA1.geometry
    begin = game.occupation.start

    def place(x: float, goal: float) -> messages.Spawn:
        return messages.Spawn(*geometry.quantize((x, 0.0, 0.0)), quantize_angle(atan2(0, goal - x)))

    # The last position of the files comes first; all look at the last zone of the enemy.
    assert begin(_FIRST + 1, AXIS, geometry) == (_FIRST + 1, place(42.0, 80.0))
    assert begin(_FIRST + 1, AXIS, geometry) == (_FIRST + 1, place(41.0, 80.0))
    assert begin(_FIRST, AXIS, geometry) is None  # It has two others.
    assert begin(0, ALLIES, geometry) == (_FIRST, place(2.0, 0.0))  # The only one.
    game.peers[0].position = (1.2, 0.0, 0.0)
    assert begin(_FIRST, ALLIES, geometry) == (_FIRST, place(0.0, 0.0))
    game.occupation.begin_round(1.0)
    assert begin(_FIRST, ALLIES, geometry) == (_FIRST, place(2.0, 0.0))


def test_nobody_starts_where_everybody_stands() -> None:
    game = _Game(ALLIES, AXIS)
    for x in range(3):
        game.add(AXIS, (float(x), 0.0, 0.0))
    assert game.occupation.start(_FIRST, ALLIES, AFRICA1.geometry) is None


def test_sides_are_balanced() -> None:
    """[CONFIRMED: experiment] 1:0 and 2:1 are allowed, 2:0 and 3:1 are not."""
    game = _Game(ALLIES, AXIS)
    newcomer = game.add(ALLIES)
    assert not game.occupation.refuses(newcomer, ALLIES)
    fourth = game.add(ALLIES)
    assert game.occupation.refuses(fourth, ALLIES)
    assert not game.occupation.refuses(fourth, AXIS)
    # The original compares the difference only [CONFIRMED: static].
    for _ in range(2):
        game.add(ALLIES)
    late = game.add(AXIS)
    assert game.occupation.refuses(late, AXIS)
    game.occupation.evens_teams = False  # autoteambalance 0
    assert not game.occupation.refuses(late, AXIS)
    game.occupation.evens_teams = True


def test_scores_of_the_sides() -> None:
    game = _Game(ALLIES, AXIS)
    axis, allies = game.peers[0], game.peers[1]
    friend = game.add(ALLIES)
    count = game.occupation.count_death
    count(allies, axis)
    count(allies, friend)
    count(allies, allies)
    count(None, axis)
    assert game.occupation.scores == (Score(deaths=2), Score(-9, 1, 2))


def test_without_zones_nothing_happens() -> None:
    occupation = Occupation({}, lambda body: None)
    occupation.set_world(AFRICA1.world, front_line=False)
    occupation.set_respawn_time(5)
    assert not occupation.is_on
    assert occupation.side_scores is None
    assert not occupation.are_friends(_peer(0, 1), _peer(1, 1))
    assert not occupation.refuses(_peer(0, 1), 1)


# --- Through the server ------------------------------------------------------------------


async def _enter(host: gs.GameSessionHost, name: str, side: int, zone: int) -> ScriptedClient:
    client = ScriptedClient(host, name, 1001 + len(host._peers))
    await client.load()
    await client.choose(side)
    await client.say(_choice(client.number, side, zone))
    peer = host._peers[client.number]
    await client.until(lambda: peer.in_game and peer.knows_life)
    await client.settle()
    return client


def _choice(slot: int, side: int, zone: int, *, again: bool = False) -> bytes:
    """The recorded choice with another side, uniform and zone, which follow the soldier's name."""
    loadout = parse_loadout(CHOICE)
    assert loadout is not None
    at = 5 + 32 + 32 + 8 * (len(loadout.preset) + 1)
    value = int.from_bytes(CHOICE, "little")
    value = value & ~(1 << at) | side << at
    value = value & ~(0x3FF << at + 9) | zone << at + 9
    value = value & ~(0xFFFF << at + 87) | (114 if side == ALLIES else 139) << at + 87
    if again:
        value |= 1 << 5
    body = for_slot(value.to_bytes(len(CHOICE), "little"), slot)
    read = parse_loadout(body, slot, respawn=again)
    assert read is not None
    assert (read.side, read.zone, read.is_allied) == (side, zone, side == ALLIES)
    return body


def _open(host: gs.GameSessionHost, points: SpawnPoints, point_limit: int = 0) -> None:
    host.set_map(SETTINGS, points)
    host.rounds.points = point_limit
    host._occupation.set_respawn_time(30)


def test_a_side_takes_the_zones_and_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rounds, "_WARM_UP", 20.0)
    monkeypatch.setattr(rounds, "_OCCUPATION_BREAK", 0.3)
    monkeypatch.setattr(rounds, "_RESTART_WARM_UP", 0.3)
    monkeypatch.setattr("hd2server.session.occupation.CHECK_INTERVAL", 0.1)

    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS, seconds=0.4))
            assert host.capacity == 32
            anna = await _enter(host, "Anna", ALLIES, _FIRST)
            bert = await _enter(host, "Bert", AXIS, _FIRST + 1)
            peer = host._peers[anna.number]
            assert peer.loadout is not None
            assert (peer.loadout.side, peer.loadout.zone) == (ALLIES, _FIRST)
            assert holds(_area(0, 0.0, 1), peer.position)
            host._peers[bert.number].position = _FAR
            peer.position = (40.0, 0.0, 0.0)
            over = await bert.wait_for(13)
            assert over == messages.round_over(ALLIES)
            assert peer.score.points == 7
            host._occupation._points = [3.0, 8.5]
            status = _status(host)
            assert [player.name for player in status.players] == [b"Anna", b"Bert"]
            assert [player.team for player in status.players] == [ALLIES, AXIS]
            assert (status.players[0].score, status.team_scores) == (7, (3, 8))
            clock = bert.reliable[-2]
            assert subtype_of(clock) == 8
            await bert.wait_for(12)
            zones = host._occupation.now(host._spawn_points.world).zones  # type: ignore[union-attr]
            assert [zone.owner for zone in zones] == [ALLIES, AXIS]
            assert [player.team for player in _status(host).players] == [ALLIES, AXIS]
            sides = host._occupation.side_scores
            assert sides is not None
            assert sides.wins == (0, 1)

    run_exchange(exchange)


def test_who_has_no_zone_gets_no_place() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS, AXIS))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.load()
            await anna.choose(AXIS)
            await anna.say(_choice(anna.number, AXIS, _FIRST))
            assert await anna.wait_for(15) == messages.no_start(anna.number, first=True)
            assert not host._peers[anna.number].in_game
            await anna.say(_choice(anna.number, AXIS, _FIRST + 1))
            await anna.until(lambda: host._peers[anna.number].in_game)

    run_exchange(exchange)


def test_full_side_is_refused() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS))
            await _enter(host, "Anna", ALLIES, _FIRST)
            bert = ScriptedClient(host, "Bert", 1002)
            await bert.load()
            await bert.choose(ALLIES)
            answer = [body for body in bert.reliable if subtype_of(body) == 14][-1]
            assert answer == messages.team_assigned(bert.number, AUTO_TEAM)
            assert host._peers[bert.number].team is None
            await bert.choose(AXIS)
            await bert.settle()
            assert host._peers[bert.number].team == AXIS

    run_exchange(exchange)


def test_the_side_is_the_one_that_was_given() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.load()
            await anna.say(_choice(anna.number, ALLIES, _FIRST))
            await anna.settle()
            peer = host._peers[anna.number]
            assert not peer.in_game  # No side yet.
            await anna.choose(ALLIES)
            await anna.say(_choice(anna.number, AXIS, _FIRST + 1))
            await anna.until(lambda: peer.in_game)
            assert peer.loadout is not None
            assert (peer.loadout.side, peer.loadout.zone) == (ALLIES, _FIRST)
            peer.health = 0
            await anna.say(_choice(anna.number, AXIS, _FIRST + 1, again=True))
            await anna.until(lambda: peer.health > 0)
            assert (peer.loadout.side, peer.loadout.zone) == (ALLIES, _FIRST)

    run_exchange(exchange)


def test_a_player_changes_sides_during_the_game() -> None:
    """As recorded: the answer comes at once, the other side counts from the next life on."""

    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS))
            anna = await _enter(host, "Anna", ALLIES, _FIRST)
            await _enter(host, "Bert", AXIS, _FIRST + 1)
            peer = host._peers[anna.number]
            await anna.choose(AXIS)
            await anna.settle()
            answers = [body for body in anna.reliable if subtype_of(body) == 14]
            assert answers[-1] == messages.team_assigned(anna.number, ALLIES)  # 2 to 0.
            assert peer.team == ALLIES
            await _enter(host, "Carl", ALLIES, _FIRST)
            await anna.choose(AXIS)
            await anna.until(lambda: peer.team == AXIS)
            assert peer.loadout is not None
            assert (peer.health, peer.loadout.side) == (585, ALLIES)
            # As recorded: with the old equipment on the old side once more.
            peer.health = 0
            await anna.say(_choice(anna.number, ALLIES, _FIRST, again=True))
            await anna.until(lambda: peer.health > 0)
            assert (peer.loadout.side, peer.loadout.zone, peer.team) == (ALLIES, _FIRST, AXIS)
            peer.health = 0
            await anna.say(_choice(anna.number, AXIS, _FIRST + 1, again=True))
            await anna.until(lambda: peer.health > 0)
            assert (peer.loadout.side, peer.loadout.zone) == (AXIS, _FIRST + 1)

    run_exchange(exchange)


def test_refused_starts_are_not_sent_without_end() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS, AXIS))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.load()
            await anna.choose(AXIS)
            for _ in range(60):
                await anna.say(_choice(anna.number, AXIS, _FIRST))
            await anna.settle()
            await anna.wait_for(15)
            await anna.settle()
            assert 0 < len([b for b in anna.reliable if subtype_of(b) == 15]) < 30

    run_exchange(exchange)


def test_an_empty_server_forgets_who_won() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS))
            anna = await _enter(host, "Anna", ALLIES, _FIRST)
            host._occupation.end_round()
            host._remove([host._peers[anna.number]], "test")
            sides = host._occupation.side_scores
            assert sides is not None
            assert sides.wins == (0, 0)

    run_exchange(exchange)


def test_shots_at_the_own_side_come_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hd2server.session.fight._SPAWN_PROTECTION", 0)

    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS))
            anna = await _enter(host, "Anna", ALLIES, _FIRST)
            await _enter(host, "Bert", AXIS, _FIRST + 1)
            await _enter(host, "Carl", ALLIES, _FIRST)
            shooter, _, friend = (host._peers[n] for n in range(3))
            friend.position = tuple(a + b for a, b in zip(shooter.position, (6, 0, 0), strict=True))
            await shoot_record(anna, aim_at(anna, friend.position))
            assert shooter.health == friend.health < 585
            await anna.until(lambda: len(hits_seen(anna)) >= 2)
            (own, own_health, own_part, by), (hit, health, part, first) = hits_seen(anna)[-2:]
            assert (own, by, hit, first) == (0, 0, 2, 0)
            assert (own_health, own_part) == (health, part)
            await shoot_record(anna, aim_at(anna, friend.position))
            assert shooter.health == friend.health == 0
            assert (shooter.score, friend.score) == (Score(-11, 0, 1), Score(0, 0, 1))
            assert host._occupation.scores == (Score(), Score(-10, 0, 2))

    run_exchange(exchange)


def test_the_third_friend_killed_is_one_too_many() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            _open(host, _points(ALLIES, AXIS))
            anna = await _enter(host, "Anna", ALLIES, _FIRST)
            await _enter(host, "Bert", AXIS, _FIRST + 1)
            await _enter(host, "Carl", ALLIES, _FIRST)
            shooter, friend = host._peers[0], host._peers[2]
            friend.health = 0
            for _ in range(2):
                host._fight.count_death(shooter, friend)
            await anna.settle()
            assert not [body for body in anna.reliable if subtype_of(body) == 17]
            host._fight.count_death(shooter, friend)
            assert await anna.wait_for(17) == messages.removed(0, messages.TEAM_KILLS)

    run_exchange(exchange)
