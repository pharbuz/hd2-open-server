"""Soldiers of the map who have had enough; places and times are those recorded on the original."""

from __future__ import annotations

from dataclasses import replace
from math import dist

import pytest
from test_tactics import _FAR, _HOME, _is_done, _play, _soldier, _stage

from conftest import GAME_DIR
from hd2server.gamefiles.figures import CROUCHING, LYING, STANDING
from hd2server.session import combat, messages
from hd2server.session.nerves import DEAD, HIT, SHOT_PAST, Nerves
from hd2server.session.senses import _passes
from hd2server.session.snapshot import Shot
from hd2server.session.troops import MapBody
from hd2server.session.walking import Gait
from stage import Stage, run_action

pytestmark = pytest.mark.skipif(
    not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present"
)

_KAR98 = 4
_UP, _DOWN = (messages.hands_raised(80, is_raised=up) for up in (True, False))


def _fight(mode: str, reactions: int, metres: float = 40.0) -> tuple[Stage, MapBody]:
    """Let the player stand so far before the soldier, who fights."""
    stage = _stage(mode)
    body = _soldier(stage)
    body.reactions = reactions
    _play(stage, 6)
    stage.peers[0].position = _HOME[0], _HOME[1] - 0.03, _HOME[2] - metres
    stage.sent.clear()
    _play(stage, 5, lambda: body.number in stage.fight.minds._minds)
    return stage, body


def _shake(stage: Stage, body: MapBody, by: int, *, is_shot: bool = True) -> None:
    run_action(lambda: stage.fight.minds.shakes(body, by, is_shot=is_shot))


def test_what_wears_him_out() -> None:
    nerves = Nerves(80)
    for number in (HIT, SHOT_PAST, DEAD):
        nerves.lose(number)
    assert nerves.left == 80 - 22
    for _ in range(50):
        nerves.recover(1)
    assert nerves.left == 59
    for _ in range(50):
        nerves.recover(4)
    assert nerves.left == 57
    for _ in range(2000):
        nerves.recover(0)
    assert nerves.left == 80
    nerves.lose(1000)
    assert nerves.left == 0


def test_a_zombie_lets_the_weapon_fall_and_raises_his_hands() -> None:
    stage, body = _fight("Zombie", 10)
    held = body.held if body.held is not None else body.shouldered
    assert _play(stage, 3, lambda: _UP in stage.sent) < 3
    assert (body.stance, body.walk, body.is_raised) == (STANDING, None, False)
    assert held not in body.items
    _play(stage, 20)
    assert dist(body.position, _HOME) < 0.1
    assert _DOWN not in stage.sent
    assert not _is_done(stage)


def test_who_is_shot_at_with_raised_hands_takes_his_pistol() -> None:
    stage, body = _fight("Zombie", 10, 14.0)
    _play(stage, 3, lambda: _UP in stage.sent)
    _shake(stage, body, SHOT_PAST)
    _play(stage, 1)
    assert _DOWN in stage.sent
    assert body.held_item is not None
    _play(stage, 3)
    assert dist(body.position, _HOME) > 1


@pytest.mark.parametrize(
    ("metres", "there"),
    [
        (20.0, (-69.93, 8.07, 43.95)),
        (30.0, (-74.89, 5.29, 34.95)),
        (40.0, (-64.11, 0.15, 25.32)),
        (60.0, (-64.11, 0.15, 25.32)),
    ],
)
def test_he_runs_away_as_recorded(metres: float, there: tuple[float, float, float]) -> None:
    stage, body = _fight("Defensive", 10, metres)
    assert _play(stage, 3, lambda: body.walk is not None) < 3
    assert (body.stance, body.gait) == (STANDING, Gait.RUN)
    _play(stage, 15, lambda: body.walk is None)
    assert dist(body.position, there) < 0.6


def test_near_the_enemy_he_does_not_run_away() -> None:
    stage, _ = _fight("Defensive", 10, 10.0)
    assert _play(stage, 3, lambda: _UP in stage.sent) < 3


def test_without_a_way_he_surrenders() -> None:
    stage, _ = _fight("Defensive", 10)
    points = stage.fight.points
    assert points is not None
    stage.fight.points = replace(points, ways=type(points.ways)())
    assert _play(stage, 3, lambda: _UP in stage.sent) < 3


def test_the_last_stand() -> None:
    stage, body = _fight("Defensive", 76)
    _play(stage, 3)
    assert body.stance == LYING
    for _ in range(28):
        _shake(stage, body, SHOT_PAST)
    _play(stage, 0.2)
    assert body.stance == LYING  # 20 or more are left.
    _shake(stage, body, SHOT_PAST)
    _play(stage, 1)
    assert _DOWN in stage.sent
    assert (body.stance, body.gait) == (STANDING, Gait.RUN)
    _play(stage, 12, lambda: body.walk is None)
    # Recorded: he stopped 9.1 m from him.
    assert 7 < dist(body.position, stage.peers[0].position) < 11
    stage.peers[0].position = _FAR
    assert _play(stage, 200, lambda: _is_done(stage)) < 199  # When he has recovered.


def test_who_is_firm_never_gives_up() -> None:
    stage, body = _fight("Defensive", 90)
    _shake(stage, body, 1000)
    _play(stage, 5)
    assert (body.stance, body.walk) == (LYING, None)


def test_a_burst_does_not_cost_him_both_weapons() -> None:
    stage, body = _fight("Zombie", 10, 14.0)
    weapons = len(body.items)
    _play(stage, 3, lambda: len(body.items) < weapons)
    _shake(stage, body, SHOT_PAST)
    assert _play(stage, 1, lambda: _UP in stage.sent) < 1
    _play(stage, 3)
    assert len(body.items) == weapons - 1


def test_who_never_had_a_weapon_does_not_give_up() -> None:
    stage = _stage("Defensive")
    body = _soldier(stage)
    body.items.clear()
    body.worn.clear()
    _play(stage, 6)
    stage.peers[0].position = _HOME[0], _HOME[1] - 0.03, _HOME[2] - 12.0
    stage.sent.clear()
    _play(stage, 8)
    assert body.number in stage.fight.minds._minds
    assert _UP not in stage.sent
    assert body.position == pytest.approx(_HOME, abs=0.1)


def test_he_recovers_and_takes_his_pistol() -> None:
    stage, body = _fight("Zombie", 80, 14.0)
    body.reactions = 80
    nerves = stage.fight.minds._minds[body.number].tactics._nerves
    nerves.is_proud = False
    _shake(stage, body, 70)
    assert _play(stage, 3, lambda: _UP in stage.sent) < 3
    stage.peers[0].position = _FAR
    assert _play(stage, 200, lambda: _is_done(stage)) < 199
    assert _DOWN in stage.sent


def test_he_runs_on_when_somebody_comes_near() -> None:
    stage, body = _fight("Defensive", 10)
    _play(stage, 3, lambda: body.walk is not None)
    _play(stage, 15, lambda: body.walk is None)
    x, y, z = hidden = body.position
    body.yaw = 0.0
    stage.peers[0].position = x + 10.0, y, z
    _play(stage, 4, lambda: body.walk is not None)
    if body.walk is None:  # He faces away, so he has to hear of him.
        run_action(lambda: stage.fight.minds.notices(body, stage.peers[0], stage.peers[0].position))
        _play(stage, 4, lambda: body.walk is not None)
    _play(stage, 15, lambda: body.walk is None)
    assert dist(body.position, hidden) > 5


def test_bullets_beside_who_crouches_as_recorded() -> None:
    shot = Shot((0.0, 0.0, 1.0), (0.0, 0.6, -10.0))
    for aside, up, is_near in ((0.30, 0.6, True), (0.35, 0.6, False), (0.0, 1.18, False)):
        past = replace(shot, muzzle=(aside, up, -10.0))
        assert (_passes(past, (0.0, 0.0, 0.0), CROUCHING) is not None) == is_near


def test_a_dead_one_shakes_him_but_does_not_end_the_surrender() -> None:
    stage, body = _fight("Zombie", 10)
    _play(stage, 3, lambda: _UP in stage.sent)
    _shake(stage, body, DEAD, is_shot=False)
    _play(stage, 2)
    assert _DOWN not in stage.sent


@pytest.mark.parametrize(
    ("aside", "up", "is_near"),
    [(0.65, 0.3, False), (0.63, 0.3, True), (0.0, 0.86, False), (0.0, 0.82, True)],
)
def test_bullets_beside_who_lies_as_recorded(aside: float, up: float, is_near: bool) -> None:
    stage, body = _fight("Defensive", 80)
    _play(stage, 3)
    player = stage.peers[0]
    x, y, z = player.position
    muzzle = x, y + 1.5, z + 0.6
    way = [b - a for a, b in zip(muzzle, (_HOME[0] + aside, _HOME[1] + up, _HOME[2]), strict=True)]
    length = dist(way, (0, 0, 0))
    shot = Shot((way[0] / length, way[1] / length, way[2] / length), muzzle)
    nerves = stage.fight.minds._minds[body.number].tactics._nerves
    before = nerves.left
    run_action(lambda: stage.fight.soldier_shoots(player, shot, combat.WEAPONS[_KAR98]))
    assert nerves.left == before - (SHOT_PAST if is_near else 0)
