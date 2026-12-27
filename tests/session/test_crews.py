"""Soldiers at the guns of tanks, and ``HUMAN_Attack``; times are those recorded on the original."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import replace
from math import cos, dist, hypot, radians, sin

import pytest
from test_tactics import _load

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameMap, _Triangle
from hd2server.gamefiles.scene import Vector
from hd2server.gamefiles.script_language import read_code
from hd2server.session import vehicles
from hd2server.session.shells import Shells
from hd2server.session.snapshot import LOADED, RAISES, SHOOTS
from hd2server.session.troops import MapBody
from stage import Stage, run_action

pytestmark = pytest.mark.skipif(
    not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present"
)

_TANK = 152  # The Panzer of Sicily1.
_AHEAD = (109.9, 12.75, 289.6)  # Of it, 30 m.
_BEHIND = (118.0, 15.0, 340.0)
_FAR = (-159.0, -3.0, -181.0)
_CREW = """OnAlarm() { EndScript(); } HUMAN_SETAIMODE_Defensive(); HUMAN_SetSightRange(200);
HUMAN_BoardVehicle("Tank1", true, %d); goto END; Label END:"""


class _Crews:
    """A map on which only these soldiers are awake; what the guns fire is written down."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, name: str, programs: dict[str, str], at: Vector
    ) -> None:
        points, walls, items, figures = _load(name)
        self.stage = stage = Stage(players=1)
        fight = stage.fight
        fight.walls, fight.figures, fight.random = walls, figures, random.Random(1)
        stage.set_points(
            replace(points, programs={n: read_code(text) for n, text in programs.items()})
        )
        fight.set_items(items)
        for body in fight.troops.bodies.values():
            body.is_hidden = body.post.name.lower() not in programs
        stage.peers[0].position = at
        self.shots: list[tuple[float, int]] = []
        fire = fight.guns.fire
        monkeypatch.setattr(vehicles, "monotonic", lambda: stage.now)
        monkeypatch.setattr(Shells, "_later", lambda *_: None)
        monkeypatch.setattr(
            fight.guns, "fire", lambda gun: (self.shots.append((stage.now, gun.seat)), fire(gun))
        )

    def play(self, seconds: float, look: Callable[[], None] = lambda: None) -> None:
        def go_on() -> None:
            for _ in range(round(seconds * 10)):
                self.stage.fight.scripts.advance(self.stage.now)
                self.stage.now += 0.1
                self.stage.peers[0].health = 585
                look()

        run_action(go_on)

    def body(self, name: str) -> MapBody:
        found = self.stage.fight.troops.named(name)
        assert found is not None
        return found

    def times(self, seat: int) -> list[float]:
        return [round(time, 1) for time, one in self.shots if one == seat]


def _tank(monkeypatch: pytest.MonkeyPatch, at: Vector) -> _Crews:
    crews = _Crews(
        monkeypatch,
        "co_sicily1",
        {"add2_tank1": _CREW % 1, "add3_tank1": _CREW % 2},
        _FAR,
    )
    crews.play(2)
    crews.stage.peers[0].position = at
    return crews


def test_machine_gunner_of_a_tank_fires_bursts(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _tank(monkeypatch, _AHEAD)
    states = crews.stage.fight.guns.states()
    assert states is not None and crews.stage.fight.guns.states() is None
    crews.play(20)
    times = crews.times(1)
    assert 30 < len(times) < 150
    pauses = [b - a for a, b in zip(times, times[1:], strict=False)]
    assert sorted(pauses)[len(pauses) // 2] == pytest.approx(0.1, abs=0.02)
    assert max(pauses) > 1
    # Who sits at the cannon sees nothing past his own tank.
    assert not crews.times(2)
    assert crews.body("add2_tank1").seat == (_TANK, 1)


def test_machine_gunner_of_a_tank_does_not_reach_behind_it(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _tank(monkeypatch, _BEHIND)
    crews.play(10)
    assert not crews.shots


def test_nobody_fires_from_a_wreck(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _tank(monkeypatch, _AHEAD)
    crews.stage.vehicles.wreck(_TANK, ())
    crews.play(5)
    assert not crews.shots
    assert crews.stage.vehicles.gun_of((_TANK, 1)) is None


# --- HUMAN_Attack ----------------------------------------------------------------

_FIRES = """frame a; FRM_FindFrame(a, "%s"); SetAlarmType(1023, false); %s
HUMAN_Attack(a, %d); SaveGameValue(1, 7); goto END; Label END:"""
_TARGET = "dummy_panyer1_bum2"


def _saved(crews: _Crews) -> object:
    return crews.stage.fight.scripts._saved.get(1)


def _attack(monkeypatch: pytest.MonkeyPatch, name: str, before: str, time: int) -> _Crews:
    return _Crews(monkeypatch, "co_sicily2", {name: _FIRES % (_TARGET, before, time)}, _FAR)


@pytest.mark.parametrize(("name", "car", "shots"), [("ger_18", 1, 5), ("ger_21", 2, 0)])
def test_cannon_fires_at_what_a_script_says(
    monkeypatch: pytest.MonkeyPatch, name: str, car: int, shots: int
) -> None:
    """The two Panzers stand on a slope; the second one leans back too much to get its cannon low enough."""
    crews = _attack(monkeypatch, name, f'HUMAN_BoardVehicle("Panzer_{car}", true, 2);', 25000)
    crews.play(24.5)
    assert _saved(crews) is None
    crews.play(1.5)
    assert _saved(crews) == 7  # Also if he could not fire.
    times = crews.times(2)
    assert len(times) == shots
    assert all(
        b - a == pytest.approx(5.69, abs=0.15) for a, b in zip(times, times[1:], strict=False)
    )


def test_soldier_on_foot_fires_as_fast_as_his_rifle_can(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _attack(monkeypatch, "ger_25", "", 20000)
    body, deeds = crews.body("ger_25"), []

    def look() -> None:
        deeds.extend((crews.stage.now, deed.action) for deed in body.deeds)
        body.deeds.clear()

    crews.play(19, look)
    assert _saved(crews) is None
    crews.play(2, look)
    assert _saved(crews) == 7
    assert deeds[0][1] == RAISES
    times = [time for time, kind in deeds if kind == SHOOTS]
    first, sixth = times[:5], times[5]
    assert all(
        b - a == pytest.approx(1.52, abs=0.06) for a, b in zip(first, first[1:], strict=False)
    )
    assert [kind for _, kind in deeds].count(LOADED) >= 1
    assert sixth - first[-1] == pytest.approx(4.06, abs=0.15)


def test_who_has_no_weapon_in_the_hands_does_not_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _attack(monkeypatch, "ger_25", "", 20000)
    crews.body("ger_25").worn.clear()
    crews.play(0.5)
    assert _saved(crews) == 7


def test_the_dead_do_not_attack(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _attack(monkeypatch, "ger_25", "", 20000)
    crews.play(1)
    body = crews.body("ger_25")
    run_action(lambda: crews.stage.fight.kill(body))
    body.deeds.clear()
    crews.play(3)
    assert not body.deeds and not crews.stage.fight.attacks._attacks


# --- Parked cars -----------------------------------------------------------------


def test_parked_cars_lie_as_on_the_original(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _Crews(monkeypatch, "co_sicily2", {}, _FAR)
    recorded = {
        89: ((-296.20, 3.11, 13.19), (0.02, 0.999, 0.046)),
        107: ((-1.86, 13.10, 277.14), (-0.004, 0.995, 0.104)),
        108: ((-22.58, 13.38, 276.82), (-0.068, 0.985, 0.16)),
    }
    for entity, (place, up) in recorded.items():
        car = crews.stage.vehicles.car(entity)
        assert car is not None
        assert dist(car.position, place) < 0.1
        x, y, z = (b - a for a, b in zip(car.position, car.place.apply((0, 1, 0)), strict=True))
        assert dist((x, y, z), up) < 0.03


def test_car_without_ground_stays_where_the_map_has_it() -> None:
    stage = Stage()
    car = stage.vehicles.car(130)
    assert car is not None
    assert stage.fight.drivers.lay(car) == car  # No map at all.
    stage.fight.walls = GameMap()
    assert stage.fight.drivers.lay(car) == car
    # A floor 1.2 m above it: it leans as this one does, but is not lifted there.
    x, y, z = car.position
    walls = GameMap()
    corner, *edges = (x - 50, y + 1.2, z - 50), (0.0, 0.0, 200.0), (200.0, 0.0, 0.0)
    thing = _Triangle(corner, edges[0], edges[1], (0.0, 1.0, 0.0), True, 0.0, 0)
    walls.add(thing, (corner, (x - 50, y + 1.2, z + 150), (x + 150, y + 1.2, z - 50)))
    stage.fight.walls = walls
    assert stage.fight.drivers.lay(car).position == car.position


def test_muzzles_of_tanks_are_ahead_of_them(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _Crews(monkeypatch, "co_sicily1", {}, _FAR)
    gun = crews.stage.vehicles.gun_of((_TANK, 2))
    assert gun is not None and gun.mount is not None
    way = gun.mount.held((0.0, 0.0, -1.0))
    assert hypot(*way) == pytest.approx(1)
    assert dist(gun.mount.muzzle(way), gun.mount.origin) == pytest.approx(1.28, abs=0.01)


# --- Orders that follow each other ---------------------------------------------------


def _orders(crews: _Crews, name: str, orders: list[tuple[Vector, float]]) -> list[float]:
    """Give a soldier one order after the other; return when he was told each one."""
    attacks, told = crews.stage.fight.attacks, []

    def go() -> None:
        for target, seconds in orders:
            told.append(crews.stage.now)
            assert attacks.order(crews.body(name), lambda target=target: target, seconds)  # type: ignore[misc]
            is_over = False
            while not is_over:
                is_over = bool(list(attacks.go(lambda *_: True)))
                crews.stage.now += 0.1

    run_action(go)
    return told


def _around(crews: _Crews, seat: tuple[int, int], degrees: float) -> Vector:
    """Return a place 40 m from a gun, turned from where it points at rest."""
    gun = crews.stage.vehicles.gun_of(seat)
    assert gun is not None and gun.mount is not None
    yaw, (x, y, z) = gun.mount.yaw + radians(degrees), gun.mount.origin
    return x + 40 * cos(yaw), y, z + 40 * sin(yaw)


def test_turret_needs_its_time_also_after_a_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _tank(monkeypatch, _FAR)
    ahead, aside = (_around(crews, (_TANK, 2), angle) for angle in (0, 150))
    _orders(crews, "add3_tank1", [(ahead, 3)])
    crews.play(20)
    crews.shots.clear()
    (told,) = _orders(crews, "add3_tank1", [(aside, 6)])
    armour = crews.stage.vehicles.car(_TANK).model.armour  # type: ignore[union-attr]
    assert armour is not None
    needs = radians(150) / armour.turrets[2].sideways_speed
    assert needs > 1
    first = crews.times(2)[0] - told
    assert needs - 0.05 < first < needs + 0.4


def test_muzzle_goes_round_with_the_turret(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _tank(monkeypatch, _FAR)
    _orders(crews, "add3_tank1", [(_around(crews, (_TANK, 2), 90), 6)])
    car, gun = crews.stage.vehicles.car(_TANK), crews.stage.vehicles.gun_of((_TANK, 2))
    assert car is not None and car.model.armour is not None
    assert gun is not None and gun.mount is not None
    turret, turn = car.model.armour.turrets[2], crews.stage.vehicles.turns(car)[2]
    held = turret.barrel.undo(turret.barrel_ahead.muzzle, {2: (0.0, 0.0)})
    muzzle = car.place.apply(turret.barrel.locate(held, {2: turn}))
    assert dist(gun.mount.muzzle(turret.way(turn, 2, car.place)), muzzle) < 0.02


def test_new_orders_do_not_make_a_weapon_faster(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _tank(monkeypatch, _FAR)
    _orders(crews, "add3_tank1", [(_around(crews, (_TANK, 2), 0), 1.0)] * 12)
    times = crews.times(2)
    assert len(times) >= 2
    assert all(b - a > 5.4 for a, b in zip(times, times[1:], strict=False))


def test_who_fights_by_himself_does_not_keep_his_script_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    crews = _attack(monkeypatch, "ger_25", "", 5000)
    crews.play(1)
    monkeypatch.setattr(crews.stage.fight.minds, "fights", lambda body: True)
    crews.play(3)
    assert _saved(crews) is None
    crews.play(1.5)
    assert _saved(crews) == 7


def test_attack_ends_when_the_script_waits_no_more(monkeypatch: pytest.MonkeyPatch) -> None:
    crews = _attack(monkeypatch, "ger_25", "", 20000)
    crews.play(1)
    machine = crews.stage.fight.scripts._machine
    assert machine is not None
    script = next(s for name, s in machine.scripts.items() if name.lower() == "ger_25")
    script.errand, script.wait = None, 100
    crews.body("ger_25").deeds.clear()
    crews.play(4)
    assert not crews.body("ger_25").deeds
