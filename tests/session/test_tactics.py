"""Where soldiers of the map go in a fight; the ways and times are those recorded on the original."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import replace
from functools import cache
from math import dist

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING, Figures, load_figures
from hd2server.gamefiles.game_map import GameFiles, GameMap, MapModels, load_map
from hd2server.gamefiles.items import ITEM_TABLE, Item, read_items
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scene import Vector
from hd2server.gamefiles.script_language import read_code
from hd2server.session import combat
from hd2server.session.maps import SpawnPoints, playable
from hd2server.session.senses import Sight
from hd2server.session.tactics import Tactics
from hd2server.session.troops import MapBody
from hd2server.session.walking import Gait
from stage import Stage, run_action

pytestmark = pytest.mark.skipif(
    not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present"
)

_NUMBER = 80
_HOME = (-68.18, -0.34, 22.97)
_BEFORE_HIM, _FAR = (-68.18, -0.37, -22.03), (41.78, 0.84, -122.48)
_SCRIPT = """HUMAN_SETAIMODE_%s(); SetAlarmType(1023, true); HUMAN_SETSIGHTRANGE(150);
OnAlarm() { EndScript(); }
OnAlarmDone() { SaveGameValue(1, _LoadGameValue(1) + 1); HUMAN_SetAlarm(false); }"""


@cache
def _load(name: str) -> tuple[SpawnPoints, GameMap, dict[int, Item], Figures]:
    with GameFiles(GAME_DIR, sabre=True) as files:
        models = MapModels(files, name)
        items = read_items(files.read(ITEM_TABLE))
        points = playable(load_objects(models), name)
        assert points is not None
        return points, load_map(models), items, load_figures(files, items, combat.HELMETS)


def _stage(mode: str, seed: int = 3, script: str = "") -> Stage:
    """Return Burgundy 3 with ``bur03_26`` alone, and a player far away."""
    points, walls, items, figures = _load("co_burgundy3")
    stage = Stage(players=1)
    stage.fight.walls, stage.fight.figures = walls, figures
    stage.fight.random = random.Random(seed)
    stage.set_points(replace(points, programs={"bur03_26": read_code(_SCRIPT % mode + script)}))
    stage.fight.things.table = items
    for body in stage.fight.troops.bodies.values():
        body.is_hidden = body.number != _NUMBER
    stage.peers[0].position = _FAR
    return stage


def _soldier(stage: Stage) -> MapBody:
    return stage.fight.troops.bodies[_NUMBER]


def _play(stage: Stage, seconds: float, until: Callable[[], bool] = lambda: False) -> float:
    """Let the time go on with a player whom nothing hurts; return how long it took."""

    def go_on() -> None:
        for _ in range(round(seconds * 10)):
            if until():
                return
            stage.fight.scripts.advance(stage.now)
            stage.now += 0.1
            for peer in stage.peers.values():
                peer.health = 585

    begin = stage.now
    run_action(go_on)
    return stage.now - begin


def _alarm(stage: Stage) -> None:
    """Bring the player before the soldier until he fights."""
    _play(stage, 6)
    stage.peers[0].position = _BEFORE_HIM
    assert _play(stage, 5, lambda: _soldier(stage).is_raised) < 5


def _is_done(stage: Stage) -> bool:
    return stage.fight.scripts._saved.get(1, 0) > 0


def _interrupt(stage: Stage) -> None:
    """Let the script do something in the middle of a fight, as one that did not end with the alarm."""
    machine = stage.fight.scripts._machine
    assert machine is not None
    script = machine.scripts["bur03_26"]
    event = script.event("onsignal")
    assert event is not None
    script.is_over = False
    script.begin(event)


def test_an_aggressive_one_shoots_and_then_runs_for_the_player() -> None:
    stage = _stage("Aggressive")
    _alarm(stage)
    body, player = _soldier(stage), stage.peers[0]
    assert body.stance == LYING
    # Recorded: 1.9 s, then upright and at 5.7 m a second straight for him.
    assert _play(stage, 5, lambda: body.walk is not None) == pytest.approx(1.9, abs=0.2)
    assert (body.stance, body.gait, body.is_raised) == (STANDING, Gait.SPRINT, False)
    # Recorded: after 7 s and 13 m from him he stops, on the way to the next point.
    assert 4 < _play(stage, 9, lambda: body.is_raised) < 8
    assert body.stance == CROUCHING
    _play(stage, 2)
    assert body.walk is None
    assert 5 < dist(body.position, player.position) < 20


def test_who_defends_himself_stays_where_he_is() -> None:
    for mode in ("Defensive", "Zombie"):
        stage = _stage(mode)
        _alarm(stage)
        assert _play(stage, 27, lambda stage=stage: _soldier(stage).walk is not None) >= 26.9
        assert dist(_soldier(stage).position, _HOME) < 0.1


@pytest.mark.parametrize("mode", ["Defensive", "Zombie"])
def test_he_searches_and_comes_back(mode: str) -> None:
    stage = _stage(mode)
    _alarm(stage)
    _play(stage, 5)
    body = _soldier(stage)
    stage.peers[0].position = _FAR
    # Recorded: 1.1 s until he crouched, and 24 more until he did not run any more and went back.
    assert _play(stage, 6, lambda: body.walk is not None) < 6
    assert (body.stance, body.gait) == (CROUCHING, Gait.RUN)
    _play(stage, 20, lambda: body.walk is None)
    assert (dist(body.position, _HOME) > 5, body.is_raised) == (True, True)
    assert 15 <= _play(stage, 30, lambda: body.walk is not None) <= 25.5
    assert (body.stance, body.gait, body.is_raised) == (STANDING, Gait.WALK, False)
    _play(stage, 60, lambda: body.walk is None)
    assert dist(body.position, _HOME) < 0.2
    assert 2 <= _play(stage, 10, lambda: _is_done(stage)) <= 5.5


def test_the_script_is_told_once_and_a_second_alarm_works() -> None:
    stage = _stage("Zombie")
    for number in (1, 2):
        _alarm(stage)
        stage.peers[0].position = _FAR
        _play(stage, 90, lambda number=number: stage.fight.scripts._saved.get(1, 0) == number)
        _play(stage, 5)
        assert stage.fight.scripts._saved.get(1) == number
        _soldier(stage).yaw = -1.57


def _posts(mode: str, place: Vector) -> set[tuple[float, float]]:
    """Return where he would search, by how far his places are."""
    found = set()
    for seed in range(40):
        stage = _stage(mode, seed)
        _play(stage, 0.5)
        tactics = Tactics(stage.fight, _soldier(stage))
        point = tactics._post_near(place)
        assert point is not None
        x, _, z = _load("co_burgundy3")[0].ways.points[point]
        found.add((round(x, 1), round(z, 1)))
    return found


def test_the_places_of_the_recordings() -> None:
    # The two at which he searched in two fights as a zombie, and the one as a defender.
    assert {(-59.4, 29.0), (-75.7, 17.8)} <= _posts("Zombie", _FAR)
    assert (-64.7, -2.4) in _posts("Defensive", _BEFORE_HIM)


def test_the_one_who_looks_at_him_is_the_target() -> None:
    stage = _stage("Defensive")
    stage = _with_two(stage)
    one, other = stage.peers[0], stage.peers[1]
    tactics = Tactics(stage.fight, _soldier(stage))
    one.position, other.position = (-68.0, 0.0, 3.0), (-68.4, 0.0, -2.0)
    one.yaw, other.yaw = -1.57, 1.57  # The nearer one looks away.
    seen = [Sight(one, (0,), is_last_free=True), Sight(other, (0,), is_last_free=True)]
    assert tactics.best(seen) is other
    one.yaw = 1.57
    assert tactics.best(seen) is one


def _with_two(stage: Stage) -> Stage:
    other = Stage(players=2).peers[1]
    stage.peers[1] = other
    return stage


def test_who_lost_half_of_his_health_defends_himself() -> None:
    stage = _stage("Aggressive")
    _soldier(stage).health = _soldier(stage).post.soldier.health // 2 - 1
    _alarm(stage)
    _play(stage, 12)
    assert dist(_soldier(stage).position, _HOME) < 0.1


def test_without_ways_he_shoots_from_where_he_is_and_the_fight_ends() -> None:
    stage = _stage("Aggressive")
    points = _load("co_burgundy3")[0]
    assert stage.fight.points is not None
    bare = replace(points, ways=type(points.ways)(), programs=stage.fight.points.programs)
    stage.set_points(bare)
    stage.fight.things.table = _load("co_burgundy3")[2]
    for body in stage.fight.troops.bodies.values():
        body.is_hidden = body.number != _NUMBER
    _alarm(stage)
    _play(stage, 8)
    assert dist(_soldier(stage).position, _HOME) < 0.1
    stage.peers[0].position = _FAR
    assert _play(stage, 60, lambda: _is_done(stage)) < 40


def test_without_a_way_back_he_stays_there() -> None:
    """A straight line would lead him through walls."""
    stage = _stage("Defensive")
    _alarm(stage)
    stage.peers[0].position = _FAR
    body = _soldier(stage)
    _play(stage, 6, lambda: body.walk is not None)
    _play(stage, 20, lambda: body.walk is None)
    there = body.position
    points = stage.fight.points
    assert points is not None
    alone = replace(points.ways, links=((),) * len(points.ways.points))
    stage.fight.troops._points = replace(points, ways=alone)
    assert _play(stage, 45, lambda: _is_done(stage)) < 40
    assert body.position == there


def test_orders_of_the_script_do_not_stop_the_search_for_good() -> None:
    for order in ('HUMAN_Move("33_02");', "HUMAN_Stop();"):
        for seconds in (1, 5, 15, 35):  # He waits, goes there, stays, goes back.
            stage = _stage("Defensive", script=f"OnSignal(1) {{ {order} SaveGameValue(2, 1); }}")
            _alarm(stage)
            stage.peers[0].position = _FAR
            _play(stage, seconds)
            _interrupt(stage)
            assert _play(stage, 130, lambda stage=stage: _is_done(stage)) < 129
            assert stage.fight.scripts._saved.get(2) == 1


def test_a_player_who_leaves_ends_the_search() -> None:
    stage = _stage("Aggressive")
    _alarm(stage)
    _play(stage, 4)
    del stage.peers[0]
    stage.peers[1] = Stage(players=2).peers[1]
    stage.peers[1].position = _FAR
    assert _play(stage, 150, lambda: _is_done(stage)) < 149


def test_an_aggressive_one_goes_after_the_player_himself() -> None:
    stage = _stage("Aggressive")
    body = _soldier(stage)
    tactics = Tactics(stage.fight, body)
    tactics.notices(stage.peers[0], (-60.0, 0.0, 12.0), is_noise=True)
    tactics._start_search()
    points = _load("co_burgundy3")[0].ways.points
    for _ in range(20):
        point = tactics._way_round()
        assert point is not None and dist(points[point], body.position) >= 10
    stage.peers[0].position = (-66.0, -0.3, 20.0)  # So near that he goes for him quietly.
    tactics._hunt()
    assert (body.stance, body.gait) == (CROUCHING, Gait.SILENT)
    stage.peers[0].position = _BEFORE_HIM
    tactics._hunt()
    assert (body.stance, body.gait) == (STANDING, Gait.WALK)


def test_the_script_can_change_how_he_fights() -> None:
    stage = _stage("Defensive", script="OnSignal(1) { HUMAN_SETAIMODE_Aggressive(); }")
    _alarm(stage)
    _interrupt(stage)
    _play(stage, 12)
    assert dist(_soldier(stage).position, _HOME) > 5


def test_hidden_on_the_way_he_goes_on_afterwards() -> None:
    stage = _stage("Zombie")
    _alarm(stage)
    stage.peers[0].position = _FAR
    body = _soldier(stage)
    _play(stage, 6, lambda: body.walk is not None)
    stage.fight.troops.do("bur03_26", "human_suspend", 1)
    _play(stage, 10)
    stage.fight.troops.do("bur03_26", "human_suspend", 0)
    assert _play(stage, 90, lambda: _is_done(stage)) < 85


def test_a_new_round_forgets_the_fight() -> None:
    stage = _stage("Aggressive")
    _alarm(stage)
    _play(stage, 3)
    assert stage.fight.points is not None
    stage.set_points(stage.fight.points)
    body = _soldier(stage)
    assert (stage.fight.minds._minds, body.is_raised, body.walk) == ({}, False, None)
    assert dist(body.position, _HOME) < 0.1
