"""Soldiers of the map at mounted machine guns; places and times are those recorded on the original."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from math import degrees, dist, pi

import pytest
from test_tactics import _play, _soldier, _stage

from conftest import GAME_DIR
from hd2server.session import messages, reports
from hd2server.session.gunners import Gunner
from hd2server.session.senses import Sight
from hd2server.session.snapshot import gun_state
from hd2server.session.troops import MapBody
from stage import Stage, run_action

pytestmark = pytest.mark.skipif(
    not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present"
)

_GUN = 104
_SEAT = (-45.98, 2.08, 86.34)
_BOARDS = '\nHUMAN_BoardVehicle("w_mg42stand_", true, 0);'
_LEAVES = '\nDelay(2000);\nHUMAN_BoardVehicle("w_mg42stand_", false, 0);'
_FAR_AHEAD = (-45.96, 4.65, 157.3)
_AHEAD = (-45.96, 2.3, 122.8)
_TOO_LOW = (-45.96, 1.1, 105.3)
_OUT = messages.rode(80, reports.Riding(reports.GET_OUT, 0, 0))


def _manned(script: str = _BOARDS, mode: str = "Defensive") -> tuple[Stage, MapBody]:
    stage = _stage(mode, script=script)
    _play(stage, 2)
    return stage, _soldier(stage)


def _gunner(stage: Stage, body: MapBody) -> Gunner:
    return stage.fight.minds._minds[body.number].tactics.gunner


def _shots(stage: Stage, seconds: float, until: Callable[[], bool] = lambda: False) -> list[float]:
    """Return when the gun fired, by what it had left."""
    guns, gun = stage.fight.guns, stage.fight.vehicles.gun(_GUN)
    assert gun is not None
    times, left = [], [guns.rounds(gun)]

    def look() -> bool:
        if guns.rounds(gun) < left[0]:
            times.append(stage.now)
        left[0] = guns.rounds(gun)
        return until()

    _play(stage, seconds, look)
    return times


def test_a_script_puts_him_at_the_gun_at_once() -> None:
    stage, body = _manned()
    assert body.seat == (_GUN, 0)
    assert dist(body.position, _SEAT) < 0.01
    assert degrees(body.yaw) == pytest.approx(89, abs=1)
    assert messages.rode(80, reports.Riding(reports.GET_IN, _GUN, 0)) in stage.sent
    assert stage.fight.guns.states() is not None
    assert stage.fight.guns.states() is None


def test_a_script_takes_him_away() -> None:
    stage, body = _manned(_BOARDS + _LEAVES)
    _play(stage, 3)
    assert body.seat is None
    assert _OUT in stage.sent


def test_a_seat_that_is_taken() -> None:
    stage, body = _manned()
    vehicles, player = stage.fight.vehicles, stage.peers[0]
    ride = reports.Riding(reports.GET_IN, _GUN, 0)
    vehicles.act(player, ride)
    assert player.seat is None
    body.health = 0
    vehicles.act(player, ride)
    assert player.seat == (_GUN, 0)
    body.health, body.seat = 100, None
    assert not vehicles.board(body, (_GUN, 0))


def test_he_fires_bursts_and_loads() -> None:
    stage, _ = _manned()
    stage.peers[0].position = _FAR_AHEAD
    times = _shots(stage, 90)
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    in_burst = [gap for gap in gaps if gap < 0.35]
    # Recorded: 0.15 s between two shots, pauses of 0.4 to 6.9 s, 75 shots in 24 to 26 s.
    assert sum(in_burst) / len(in_burst) == pytest.approx(0.15, abs=0.02)
    assert all(gap < 7.6 for gap in gaps)
    assert len(times) > 75
    assert times[75] - times[74] >= 4.5
    assert 15 < times[74] - times[0] < 80


def test_the_scatter_and_the_reach_of_the_gun() -> None:
    stage, body = _manned()
    gun = stage.fight.vehicles.gun(_GUN)
    assert gun is not None and gun.mount is not None
    mount = gun.mount
    assert [round(degrees(n)) for n in (mount.up, mount.down, mount.left, mount.right)] == [
        *(15, 5, 30, 30)
    ]
    assert degrees(mount.yaw) == pytest.approx(89, abs=1)
    x, y, z = mount.origin
    assert mount.reaches((x, y, z + 20))
    assert not mount.reaches((x, y - 2, z + 20))
    assert mount.reaches((x, y + 5, z + 20))
    assert not mount.reaches((x, y + 6, z + 20))
    assert mount.reaches((x + 11, y, z + 20))
    assert not mount.reaches((x + 12.5, y, z + 20))
    assert not mount.reaches((x, y, z - 20))
    assert mount.held((0.0, -1.0, 1.0))[1] == pytest.approx(-0.087, abs=0.001)
    stage.peers[0].position = _AHEAD
    yaws = []
    for _ in range(40):
        _play(stage, 0.5)
        yaws.append(degrees(body.yaw))
    assert max(yaws) - min(yaws) > 3  # Recorded: 84 to 94 degrees.
    assert 81 < min(yaws) < max(yaws) < 99


@pytest.mark.parametrize("place", [_TOO_LOW, (-45.96, 2.7, 93.3)])
def test_he_leaves_when_somebody_is_too_near(place: tuple[float, float, float]) -> None:
    stage, body = _manned()
    stage.peers[0].position = place
    _play(stage, 4, lambda: body.seat is None)
    assert body.seat is None
    assert _OUT in stage.sent
    assert not _shots(stage, 0.1)


def test_a_zombie_does_not_fire() -> None:
    stage, body = _manned(mode="Zombie")
    stage.peers[0].position = _AHEAD
    assert not _shots(stage, 15)
    assert body.seat is not None


def test_when_nobody_comes_any_more_he_stays_there() -> None:
    stage, body = _manned()
    stage.peers[0].position = _AHEAD
    _play(stage, 6)
    assert body.number in stage.fight.minds._minds
    stage.peers[0].position = (-45.96, -30.0, 60.0)
    took = _play(stage, 60, lambda: body.number not in stage.fight.minds._minds)
    assert 14 < took < 45
    assert body.seat is not None


def test_he_goes_to_a_free_gun_by_himself() -> None:
    stage, body = _manned("")
    x, y, z = _SEAT
    body.position, body.yaw = (x, y, z - 1.0), pi / 2
    player = stage.peers[0]
    player.position = _AHEAD
    run_action(lambda: stage.fight.minds.begin(body))
    assert _play(stage, 12, lambda: body.seat is not None) < 11
    assert _shots(stage, 6)


def test_a_gun_far_away_or_near_the_enemy_is_of_no_use() -> None:
    stage, body = _manned("")
    run_action(lambda: stage.fight.minds.begin(body))
    gunner, points = _gunner(stage, body), stage.fight.points
    assert points is not None
    places = tuple(range(len(points.ways.points)))
    player = stage.peers[0]
    x, y, z = _SEAT

    def is_found(place: tuple[float, float, float], metres: float) -> bool:
        body.position, player.position = (x, y, z - metres), place
        return gunner.find([Sight(player, (0, 1, 2), is_last_free=True)], places) is not None

    assert is_found(_AHEAD, 1.0)
    assert not is_found((_AHEAD[0], y, z + 10), 1.0)  # Nearer than 12 m.
    assert is_found(_AHEAD, 8.0)
    assert not is_found((x, y, z + 21), 8.0)  # Nearer than 30 m.
    assert not is_found(_AHEAD, 10.5)
    vehicles = stage.fight.vehicles
    vehicles.act(player, reports.Riding(reports.GET_IN, _GUN, 0))
    assert not is_found(_AHEAD, 1.0)


def test_a_player_who_joins_is_told_of_his_seat() -> None:
    stage, body = _manned()
    points = stage.fight.points
    assert points is not None
    told = stage.fight.troops.now(points.world)
    (soldier,) = [thing for thing in told.things if thing.entity == body.number]
    assert soldier == replace(soldier, seat=(_GUN, 0))


def test_the_state_of_a_gun() -> None:
    """The bits of recorded states: how full it is, one shot, and the last one."""
    value, width = gun_state(0, rounds=75)
    assert width == 2 + 3 + 3 + 10 + 3
    assert value >> 8 & 1023 == 75
    assert gun_state(0, 1) == (0b100_00_000_000_10, 13)
    assert gun_state(0, 1, is_empty=True)[1] == 19
