"""The cooperative style. The rules and bytes are those of the original (2026-12-26)."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from time import monotonic

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import Start, ZoneArea, load_objects
from hd2server.gamefiles.maplist import Objective
from hd2server.gamefiles.scene import Place
from hd2server.session import messages
from hd2server.session.cooperative import Cooperative
from hd2server.session.explosions import GRENADES
from hd2server.session.loadout import IN_HANDS, parse_loadout
from hd2server.session.map_soldiers import NO_NUMBER, Carried, MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, playable
from hd2server.session.messages import (
    ALLIES,
    AXIS,
    DONE,
    FAILED,
    OPEN,
    CoopLives,
    Score,
    SideScores,
    Spawn,
)
from hd2server.session.peer import Peer
from hd2server.session.settings import COOPERATIVE_SETTINGS, Style
from hd2server.session.troops import MapBody, Troops
from hd2server.session.world import Zone
from scripted_players import (
    CHOICE,
    SETTINGS,
    ScriptedClient,
    aim_at,
    hits_seen,
    hosting,
    round_again,
    run_exchange,
    shoot_record,
)
from stage import CAR, Stage, run_action

_ZONE = 160
_START = Start((0.0, 0.0, 0.0), 1.0)
_AREA = ZoneArea(
    "zone1",
    0,
    False,
    ALLIES,
    20,
    Place((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)),
    (_START,),
)
_GUARD = MapSoldier(_ZONE + 1, AXIS, NO_NUMBER, 400, (Carried(IN_HANDS, 0, 18),))


def _peer(number: int) -> Peer:
    loadout = parse_loadout(CHOICE)
    assert loadout is not None
    peer = Peer(number, 1000 + number, b"Test", "127.0.0.1", 0.0, health=585)
    peer.loadout, peer.team = replace(loadout, side=ALLIES, zone=_ZONE), ALLIES
    peer.has_soldier, peer.spawn = True, Spawn(0, 0, 0, 0)
    return peer


class _Mission:
    """Two players with one life for both, and three objectives."""

    def __init__(self, supply: int = 1, *, is_shared: bool = True) -> None:
        self.sent: list[bytes] = []
        self.anna, self.bert = _peer(0), _peer(1)
        self.bert.position = (9.0, 0.0, 9.0)
        self.style = Cooperative({0: self.anna, 1: self.bert}, self.sent.append)
        first = replace(AFRICA1.world, things=(Zone(_ZONE, ALLIES, _AREA),))
        self.style.set_world(first, front_line=False)
        self.style.set_objectives((Objective(None, 0, 0, 3, None),) * 3)
        self.style.set_lives(supply, is_shared=is_shared)
        self.style.set_respawn_time(600)
        self.style.begin_round(0.0)
        for number in (1, 2, 3):  # As the script of a map does.
            self.style.set_objective(number, OPEN)
        self.sent.clear()
        self.time = 0.0

    def play(self, seconds: float) -> bool:
        """Return whether the round ends within this time."""
        end = self.time + seconds
        while self.time < end:
            self.time += 0.25
            if self.style.advance(self.time, 30.0, 0):
                return True
        return False

    @property
    def lives(self) -> CoopLives | None:
        scores = self.style.side_scores
        assert scores is not None
        return scores.lives


def test_everybody_shares_the_lives() -> None:
    game = _Mission()
    assert game.style.takes_life(game.anna) and game.lives == CoopLives((1,))
    assert not game.style.takes_life(game.bert) and not game.style.takes_life(game.anna)
    assert game.lives == CoopLives((1,))
    game.bert.spawn = None  # Who comes for the first time needs none.
    assert game.style.takes_life(game.bert) and game.lives == CoopLives((1,))


def test_everybody_has_lives_of_ones_own() -> None:
    game = _Mission(is_shared=False)
    assert game.style.takes_life(game.anna) and not game.style.takes_life(game.anna)
    assert game.style.takes_life(game.bert)
    assert game.lives == CoopLives((1, 1, 0, 0, 0, 0), is_shared=False)
    game.anna.health = game.bert.health = 0
    assert game.play(1)


def test_without_a_limit_nobody_loses() -> None:
    game = _Mission(-1)
    for _ in range(100):
        assert game.style.takes_life(game.anna)
    game.anna.health = game.bert.health = 0
    assert not game.play(5)


def test_round_is_lost_when_nobody_is_left() -> None:
    game = _Mission()
    game.anna.health = 0
    assert not game.play(3)
    game.bert.health = 0
    assert not game.play(3)  # One of them can come again.
    assert game.style.takes_life(game.anna)
    game.sent.clear()
    assert game.play(1)
    assert game.style.end_round() == AXIS
    assert game.sent == [messages.objective(n, FAILED) for n in (1, 2, 3)]
    scores = game.style.side_scores
    assert scores is not None and (scores.points, scores.wins) == ((0, 0), (0, 0))
    game.style.set_objective(1, DONE)
    assert len(game.sent) == 3  # The round is over.


def test_round_is_won_when_nothing_is_open() -> None:
    game = _Mission()
    game.style.set_objective(1, DONE)
    game.style.set_objective(2, FAILED)
    assert not game.play(2)
    game.style.set_objective(3, 4)  # It does not count.
    game.sent.clear()
    assert game.play(1)
    assert game.style.end_round() == ALLIES and not game.sent
    assert game.anna.score.points == 0


def test_objectives_that_do_not_count_do_not_win() -> None:
    game = _Mission()
    for number in (1, 2, 3):
        game.style.set_objective(number, 4)
    assert not game.play(3)
    game.style.set_objective(9, DONE)  # There is no such one.
    game.style.set_objective(0, DONE)
    assert len(game.sent) == 3
    game.style.set_objective(1, OPEN)
    game.style.clear()  # Recorded on Burgundy1: 4 for all that no script has opened.
    assert game.style.now(AFRICA1.world).objectives == (4,) * 3


def test_first_life_of_another_round_is_free() -> None:
    """Recorded: -2 with two players after the round began again."""
    game = _Mission()
    game.style.takes_life(game.anna)
    game.style.begin_again()
    assert game.lives == CoopLives((-2,))
    assert [game.style.takes_life(p) for p in (game.anna, game.bert, game.bert)] == [True] * 3
    assert game.lives == CoopLives((1,)) and not game.style.takes_life(game.anna)
    game.style.begin_map()
    assert game.lives == CoopLives((0,))


def test_who_comes_late_plays_all_the_same() -> None:
    game = _Mission()
    game.anna.spawn = None
    game.anna.health = 0
    loadout = game.anna.loadout
    assert loadout is not None
    # The only zone of the side is taken when the wanted one is not there.
    life = game.style.life(
        game.anna, ALLIES, replace(loadout, zone=5), AFRICA1.geometry, round_time=100.0
    )
    assert life is not None
    assert (life[0].zone, life[0].flags) == (_ZONE, loadout.flags)


@pytest.mark.parametrize(
    ("round_ms", "map_ms", "deaths", "used", "recorded"),
    [
        (
            5100,
            15200,
            0,
            1,
            "140100000000000000000002000000000020649f000000db010008000000000000000000000000000000000098",
        ),
        (
            10000,
            20200,
            1,
            1,
            "140100000000000001000002000010000020843801004077020008000000000000000000800000000000000098",
        ),
        (
            5000,
            15100,
            1,
            -2,
            "140100000000000001000002000010000020449c0000e0d70100f0ff0700000000000000800000000000000098",
        ),
    ],
)
def test_clock_tells_the_lives(
    round_ms: int, map_ms: int, deaths: int, used: int, recorded: str
) -> None:
    score = Score(deaths=deaths)
    sides = SideScores((Score(), Score(deaths=2 * deaths)), (0, 0), (0, 0), CoopLives((used,)))
    assert messages.clock(round_ms, map_ms, [(0, score), (1, score)], sides).hex() == recorded


def test_clock_tells_the_lives_of_each() -> None:
    """[CONFIRMED: static] Seven bits for each of six slots; what does not fit is 126."""
    lives = CoopLives((1, 0, -1, 200, 127, 3), is_shared=False)
    sides = (Score(), Score()), (0, 0), (0, 0)
    without = int.from_bytes(messages.clock(0, 0, [], SideScores(*sides)), "little")
    with_lives = int.from_bytes(messages.clock(0, 0, [], SideScores(*sides, lives)), "little")
    start = 5 + 32 + 6 + 64
    assert [with_lives >> start + 7 * n & 0x7F for n in range(6)] == [1, 0, 126, 126, 127, 3]
    assert with_lives >> start + 42 == without >> start


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_soldiers_get_their_things_again_as_recorded() -> None:
    """All 81 of Libya1 in the order of the recording, 4578 bytes."""
    first = (184, 125, 101, 103, 105, 106, 122, 149, 150, 178, 123, 124)
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, "co_libye1")), "co_libye1")
    soldiers = {post.soldier.entity: post.soldier for post in points.posts}
    order = (*first, *(entity for entity in sorted(soldiers) if entity not in first))
    message = messages.new_equipment(soldiers[entity] for entity in order)
    assert len(message) == 4578
    assert (
        sha256(message[:-1]).hexdigest()
        == "c6474887555111e9104e19356c580e5834887d0f152ba324d40c02ec939f8fa1"
    )


def test_players_fight_a_soldier_of_the_map() -> None:
    async def exchange() -> None:
        world = replace(AFRICA1.world, things=(Zone(_ZONE, ALLIES, _AREA), _GUARD))
        post = Stationed("guard", _GUARD, (10.0, 0.0, 0.0), 0.0)
        async with hosting(style=Style.COOPERATIVE) as host:
            host.set_map(SETTINGS, replace(AFRICA1, world=world, posts=(post,)))
            host.set_rules(replace(COOPERATIVE_SETTINGS, coop_lives=1))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            guard, peer = host._fight.troops.bodies[_GUARD.entity], host._peers[anna.number]
            peer.position = (0.0, 0.0, 0.0)
            shot = aim_at(anna, guard.position)

            guard.is_hidden = True  # Local policy: nobody hits who is hidden.
            await shoot_record(anna, shot)
            guard.is_hidden = False
            assert guard.health == 400 and not hits_seen(anna)
            await shoot_record(anna, shot)
            await anna.until(lambda: len(hits_seen(anna)) == 1)
            ((victim, health, _, by),) = hits_seen(anna)
            assert (victim, health, by) == (_GUARD.entity, 0, anna.number)
            assert (peer.score.points, peer.score.kills) == (1, 1)
            assert not host._fight.troops.awake()
            _, lying = host._fight.troops.now(world).things
            assert isinstance(lying, MapSoldier) and lying.health == 0 and lying.body is not None

            # The last life is taken, then nobody is left.
            peer.health = 1
            await anna.say(round_again(anna.number))
            await anna.settle()
            assert peer.health == 585
            scores = host._occupation.side_scores
            assert scores is not None and scores.lives == CoopLives((1,))
            peer.health = 1
            await anna.settle()
            count = len(anna.reliable)
            await anna.say(round_again(anna.number))
            await anna.settle()
            assert (peer.health, len(anna.reliable)) == (1, count)  # Without an answer.
            peer.health = 0
            host._occupation._looked_at = monotonic() - 2
            assert await anna.wait_for(13) == messages.round_over(AXIS)

            host.rounds._phase_ends_at = 0.0
            equipment = messages.new_equipment([_GUARD])
            await anna.until(lambda: equipment in anna.reliable)
            assert [body.health for body in host._fight.troops.awake()] == [400]

    run_exchange(exchange)


def _guarded() -> tuple[Stage, MapBody]:
    stage = Stage()
    x, y, z = CAR.position
    post = Stationed("guard", _GUARD, (x + 3.0, y, z), 0.0)
    stage.fight.points = replace(AFRICA1, posts=(post,))
    stage.fight.troops.set_points(stage.fight.points)
    stage.fight.scripts.clear()
    (guard,) = stage.fight.troops.bodies.values()
    guard.is_hidden = False
    return stage, guard


def test_everything_that_hurts_players_hurts_soldiers_of_the_map() -> None:
    def action() -> None:
        stage, guard = _guarded()
        x, y, z = guard.position
        # What comes back to who hurts a friend does not come from them.
        stage.fight.friendly_fire, stage.fight.inverse_damage = 1, 100
        stage.shoot((x - 1.0, y + 1.25, z), (1.0, 0.0, 0.0), item=56, stab=True)
        assert guard.health == 0 and stage.peers[3].health == 585
        assert stage.peers[3].score.kills == 1

        stage, guard = _guarded()
        stage.fight.blasts.explode(guard.position, GRENADES[60], stage.peers[3])
        assert guard.health == 0 and stage.peers[3].score.kills == 1

        stage, guard = _guarded()
        stage.fight.wrecks._wreck(CAR, stage.peers[3])
        assert guard.health < 400

    run_action(action)


def test_no_life_is_taken_when_nobody_can_come() -> None:
    async def exchange() -> None:
        world = replace(AFRICA1.world, things=(Zone(_ZONE, ALLIES, _AREA),))
        async with hosting(style=Style.COOPERATIVE) as host:
            host.set_map(SETTINGS, replace(AFRICA1, world=world))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            host._free_objects = lambda count: None  # type: ignore[method-assign]
            host._peers[anna.number].health = 1
            await anna.say(round_again(anna.number))
            await anna.settle()
            scores = host._occupation.side_scores
            assert host._peers[anna.number].health == 1
            assert scores is not None and scores.lives == CoopLives((0,))

    run_exchange(exchange)


def test_everybody_has_lives_of_ones_own_on_the_server() -> None:
    async def exchange() -> None:
        world = replace(AFRICA1.world, things=(Zone(_ZONE, ALLIES, _AREA),))
        async with hosting(style=Style.COOPERATIVE) as host:
            host.set_map(SETTINGS, replace(AFRICA1, world=world))
            host.set_rules(replace(COOPERATIVE_SETTINGS, coop_lives=1, team_lives=0))
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            peer = host._peers[anna.number]
            for health in (585, 1):  # The second time there is no life left.
                peer.health = 1
                await anna.say(round_again(anna.number))
                await anna.settle()
                assert peer.health == health
            host._drop([peer], "left")
            scores = host._occupation.side_scores
            assert scores is not None and scores.lives is not None
            assert scores.lives.used[anna.number] == 0

    run_exchange(exchange)


def test_difficulty_takes_health() -> None:
    """Recorded on Libya1 with 1 and 2: those with a number keep all."""
    many = [replace(_GUARD, entity=161 + n, health=h) for n, h in enumerate((350, 380, 400))]
    many.append(replace(_GUARD, entity=170, soldier=58, health=800))
    posts = tuple(Stationed(f"g{s.entity}", s, (0.0, 0.0, 0.0), 0.0) for s in many)
    for difficulty, left in ((1, [244, 265, 279, 800]), (2, [297, 323, 340, 800])):
        troops = Troops({}, lambda body: None)
        troops.set_difficulty(difficulty)
        troops.set_points(replace(AFRICA1, posts=posts))
        assert [body.health for body in troops.bodies.values()] == left
        troops.set_difficulty(4)
        troops.clear()
        assert [body.health for body in troops.bodies.values()] == [350, 380, 400, 800]
