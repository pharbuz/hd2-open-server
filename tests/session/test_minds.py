"""How soldiers of the map shoot; times and numbers are those recorded on the original."""

from __future__ import annotations

import random
from dataclasses import replace
from math import pi, radians

import pytest

from hd2server.gamefiles.game_map import GameMap
from hd2server.gamefiles.items import Firearm, FirearmClass, Item, Kind
from hd2server.gamefiles.script_language import read_code
from hd2server.session import combat, messages
from hd2server.session.loadout import ON_SHOULDER
from hd2server.session.map_soldiers import Carried, MapSoldier, Stationed
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.peer import Peer
from hd2server.session.snapshot import LOADED, LOWERS, RAISES, SHOOTS, Shot
from hd2server.session.troops import MapBody
from stage import Stage, run_action

_KAR98, _MP40, _CLIP, _MAGAZINE = 4, 18, 193, 199
_WEAPON, _LOAD = 500, 501  # Objects.
_ITEMS = {
    _KAR98: Item(4.0, 2, Kind.WEAPON, _CLIP, firearm=Firearm(FirearmClass.RIFLE, 1.4, 3.8, 0.18)),
    _MP40: Item(
        4.0, 2, Kind.WEAPON, _MAGAZINE, firearm=Firearm(FirearmClass.SUBMACHINE_GUN, 0.1, 2.4, 2.5)
    ),
    _CLIP: Item(0.1, 0, Kind.OTHER, rounds=5),
    _MAGAZINE: Item(0.7, 1, Kind.OTHER, rounds=32),
}
_READY = 4.2  # Seconds until everybody looks.


def _points(item: int, party: int, mode: str) -> SpawnPoints:
    load = _ITEMS[item].ammunition
    assert load is not None
    carried = (Carried(ON_SHOULDER, _WEAPON, item), Carried(0, _LOAD, load))
    soldier = MapSoldier(95, messages.AXIS, 0xFF, 400, carried)
    return replace(
        AFRICA1,
        world=replace(AFRICA1.world, things=(soldier,)),
        posts=(Stationed("guard", soldier, (0.0, 0.0, 0.0), 0.0, party, 200.0, 0.0, 100),),
        programs={"guard": read_code(f"{mode} OnAlarm() {{ EndScript(); }}")},
        entities={"guard": 95},
    )


def _stage(
    away: float, item: int = _KAR98, mode: str = "Human_SetAiMode_Aggressive();", party: int = 2
) -> Stage:
    stage = Stage(players=1)
    stage.set_points(_points(item, party, mode))
    stage.fight.things.table = dict(_ITEMS)
    stage.fight.random = random.Random(1)
    _player(stage).position = away, 0.0, 0.0
    _player(stage).yaw = 0.0  # He looks away from the soldier.
    return stage


def _player(stage: Stage) -> Peer:
    return stage.peers[0]


def _guard(stage: Stage) -> MapBody:
    return stage.fight.troops.bodies[95]


def _deeds(stage: Stage, seconds: float) -> list[tuple[float, int]]:
    """Let the soldier go on and return what he does and when, until the player is dead."""
    done = []

    def go_on() -> None:
        for number in range(round(seconds * 10)):
            stage.fight.scripts.go_through()
            body = _guard(stage)
            done.extend((round(number / 10, 1), deed.action) for deed in body.deeds)
            body.deeds.clear()
            _player(stage).health = 585

    run_action(go_on)
    return done


def _shots(deeds: list[tuple[float, int]]) -> list[float]:
    return [at for at, action in deeds if action == SHOOTS]


def test_he_takes_the_weapon_lies_down_and_shoots() -> None:
    stage = _stage(30.0)
    deeds = _deeds(stage, _READY + 4)
    raised = next(at for at, action in deeds if action == RAISES)
    first = _shots(deeds)[0]
    assert deeds[0] == (raised, RAISES)
    assert first - raised == pytest.approx(1.0, abs=0.11)
    assert _guard(stage).stance == 1  # Lying.
    assert _guard(stage).held == _WEAPON


def test_the_rifle_shoots_once_in_1_4_seconds_and_is_loaded_after_five() -> None:
    deeds = _deeds(_stage(50.0), 25)
    shots = _shots(deeds)
    assert min(b - a for a, b in zip(shots, shots[1:], strict=False)) >= 1.4 - 1e-6
    loaded = [at for at, action in deeds if action == LOADED]
    assert len([at for at in shots if at < loaded[0]]) == 5
    before = max(at for at in shots if at < loaded[0])
    after = min(at for at in shots if at > loaded[0])
    assert loaded[0] - before == pytest.approx(1.4, abs=0.11)  # Without a breath.
    assert after - before == pytest.approx(5.4, abs=0.21)  # The original: 5.34 to 5.44.


def test_a_submachine_gun_shoots_in_bursts() -> None:
    shots = _shots(_deeds(_stage(20.0, _MP40), 30))
    bursts = [1]
    for before, now in zip(shots, shots[1:], strict=False):
        if now - before < 0.15:
            bursts[-1] += 1
        else:
            assert now - before >= 0.5
            bursts.append(1)
    assert set(bursts[1:-1]) <= {3, 4}


@pytest.mark.parametrize(
    ("mode", "away", "shoots"),
    [
        ("Human_SetAiMode_Zombie();", 60.0, True),  # A third of 200 metres.
        ("Human_SetAiMode_Zombie();", 70.0, False),
        ("Human_SetAiMode_Defensive();", 95.0, True),  # Half of them.
        ("", 95.0, True),
        ("Human_SetAiMode_Aggressive();", 95.0, True),
    ],
)
def test_who_holds_his_fire(mode: str, away: float, shoots: bool) -> None:
    assert bool(_deeds(_stage(away, mode=mode), 12)) is shoots


def test_he_shoots_at_somebody_far_away_who_looks_at_him() -> None:
    stage = _stage(80.0, mode="Human_SetAiMode_Zombie();")
    _player(stage).yaw = pi - radians(12)
    assert not _deeds(stage, 8)
    _player(stage).yaw = pi - radians(8)
    assert _shots(_deeds(stage, 5))


def test_he_lowers_the_weapon_when_the_enemy_is_gone() -> None:
    stage = _stage(30.0)
    assert _shots(_deeds(stage, _READY + 4))
    _player(stage).position = 500.0, 0.0, 0.0
    ((at, action),) = _deeds(stage, 5)
    assert action == LOWERS and 0.4 <= at <= 1.1  # He looks twice a second.
    _player(stage).position = 30.0, 0.0, 0.0
    again = _deeds(stage, 5)
    assert [action for _, action in again][:2] == [RAISES, SHOOTS]


def test_comrades_and_hidden_soldiers_do_not_fight() -> None:
    assert not _deeds(_stage(20.0, party=4), 12)
    stage = _stage(20.0)
    _guard(stage).is_hidden = True
    assert not _deeds(stage, 12)


def test_he_does_not_shoot_at_who_is_behind_a_wall() -> None:
    stage = _stage(20.0)
    assert _shots(_deeds(stage, 8))
    wall = GameMap()
    corners = [(10.0, -5.0, -20.0), (10.0, 9.0, -20.0), (10.0, 9.0, 20.0), (10.0, -5.0, 20.0)]
    wall.add_face((corners[0], corners[1], corners[2]))
    wall.add_face((corners[0], corners[2], corners[3]))
    stage.fight.walls = wall
    _deeds(stage, 5)  # He looks at one point after the other.
    assert not _shots(_deeds(stage, 8))


@pytest.mark.parametrize(("difficulty", "lost"), [(1, 0.2), (2, 0.4), (3, 1.0), (4, 1.2)])
def test_what_a_hit_costs_a_player(difficulty: int, lost: float) -> None:
    normal = _cost(3)
    assert normal > 100
    assert _cost(difficulty) == pytest.approx(normal * lost, abs=1.2)


def _cost(difficulty: int) -> int:
    """Return what the breast of a player loses by one shot of a soldier."""
    stage = _stage(20.0)
    stage.fight.troops.set_difficulty(difficulty)
    stage.fight.clear()
    player, guard = _player(stage), _guard(stage)
    player.health = 585
    shot = Shot((1.0, 0.0, 0.0), (0.0, 1.2, 0.0))
    run_action(lambda: stage.fight.soldier_shoots(guard, shot, combat.WEAPONS[_MP40]))
    return 585 - player.health


def test_nobody_gains_when_a_soldier_kills_a_player() -> None:
    stage = _stage(20.0)
    player = _player(stage)
    before = player.score.points, player.score.deaths
    player.health = 0
    stage.fight.count_death(_guard(stage), player)
    assert (player.score.points, player.score.deaths) == (before[0], before[1] + 1)
