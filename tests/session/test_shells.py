"""Shells of cannons and launchers on their way."""

from __future__ import annotations

from dataclasses import replace
from math import inf
from typing import Any

import pytest

from hd2server.gamefiles.game_map import GameMap, _Triangle
from hd2server.gamefiles.items import Item, Kind
from hd2server.gamefiles.scene import Vector
from hd2server.session.explosions import Explosive
from hd2server.session.shells import Shells
from hd2server.session.snapshot import Shot
from stage import Stage

_BAZOOKA = 39
_ROCKET = Explosive(2400, 4.5, to_people=0.5, speed=100, passes=99)
_AHEAD = (1.0, 0.0, 0.0)


class _Range:
    """A shooter at the origin; the time goes on by hand."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.stage = Stage()
        self.shooter = self.stage.peers[3]
        self.shooter.position = (0.0, 0.0, 200.0)
        self.waiting: list[Any] = []
        self.explosions: list[tuple[Vector, Explosive]] = []
        monkeypatch.setattr(Shells, "_later", lambda _, shell: self.waiting.append(shell))
        monkeypatch.setattr(
            self.stage.fight.blasts,
            "explode",
            lambda at, what, by: self.explosions.append((at, what)),
        )

    def fire(self, explosive: Explosive = _ROCKET, way: Vector = _AHEAD) -> None:
        self.stage.fight.shells.fire(self.shooter, Shot(way, (0.0, 1.0, 200.0)), explosive)

    def passes(self, most: int = 400) -> int:
        """Return after how many passes nothing flies any more."""
        for count in range(most):
            if not self.waiting:
                return count
            self.stage.fight.shells._go_on(self.waiting.pop())
        raise AssertionError("it still flies")


def _walls(*places: tuple[float, float]) -> GameMap:
    """Return walls across the way: how far they are, and what they cost a shot."""
    walls = GameMap()
    for solid, (x, cost) in enumerate(places):
        corner, *edges = (x, -99.0, 0.0), (0.0, 198.0, 200.0), (0.0, 0.0, 400.0)
        normal = (1.0, 0.0, 0.0)
        thing = _Triangle(corner, edges[0], edges[1], normal, True, cost, solid)
        walls.add(thing, (corner, (x, 99.0, 200.0), (x, -99.0, 400.0)))
    return walls


def test_shell_needs_time_and_falls(monkeypatch: pytest.MonkeyPatch) -> None:
    place = _Range(monkeypatch)
    place.stage.fight.walls = _walls((52.0, inf))
    place.fire()
    assert not place.explosions  # From the hands it leaves with the next pass.
    assert place.passes() == 11
    (((x, y, z), what),) = place.explosions
    assert what == _ROCKET and x == pytest.approx(51.8) and z == 200
    assert y == pytest.approx(1 - 9.8 * 0.52**2 / 2, abs=0.15)


def test_gun_fires_the_first_tenth_of_a_second_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    place = _Range(monkeypatch)
    place.shooter.seat = (200, 0)
    place.stage.fight.walls = _walls((9.0, inf))
    place.fire()
    assert len(place.explosions) == 1 and not place.waiting
    place.stage.fight.walls = _walls((12.0, inf))
    place.fire()
    assert len(place.explosions) == 1 and place.passes() == 1


def test_shell_goes_through_what_costs_little(monkeypatch: pytest.MonkeyPatch) -> None:
    place = _Range(monkeypatch)
    # Glass, say; 9 of 99 are left after the first two.
    place.stage.fight.walls = _walls((10.0, 60.0), (12.0, 30.0), (20.0, 30.0))
    place.fire()
    place.passes()
    ((at, _),) = place.explosions
    assert at[0] == pytest.approx(19.8)


def test_shell_is_gone_after_600_metres(monkeypatch: pytest.MonkeyPatch) -> None:
    place = _Range(monkeypatch)
    place.fire()
    assert place.passes() == 115 and not place.explosions  # It falls faster and faster.
    place.fire()  # The next one is not one too many.
    assert place.waiting


@pytest.mark.parametrize("end", ["restart", "leaves"])
def test_shell_ends_with_the_round_and_with_its_owner(
    monkeypatch: pytest.MonkeyPatch, end: str
) -> None:
    place = _Range(monkeypatch)
    place.stage.fight.walls = _walls((52.0, inf))
    place.fire()
    if end == "restart":
        place.stage.fight.clear()
    else:
        del place.stage.peers[3]
    assert place.passes() == 1 and not place.explosions


def test_who_has_too_many_in_the_air_holds_up_nobody_else(monkeypatch: pytest.MonkeyPatch) -> None:
    place = _Range(monkeypatch)
    for _ in range(70):
        place.fire()
    assert len(place.waiting) == 8
    place.stage.fight.shells.fire(place.stage.peers[1], Shot(_AHEAD, (0.0, 1.0, 200.0)), _ROCKET)
    assert len(place.waiting) == 9


def test_shell_that_goes_wrong_does_not_count_for_good(monkeypatch: pytest.MonkeyPatch) -> None:
    place = _Range(monkeypatch)
    place.stage.fight.walls = _walls((2.0, inf))

    def explode(*_: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(place.stage.fight.blasts, "explode", explode)
    for _ in range(10):
        place.fire()
        with pytest.raises(RuntimeError):
            place.passes()


@pytest.mark.parametrize("off", [-0.001, 0.0, 0.0005, 0.001, 0.002])
def test_wall_between_two_passes_stops_it(monkeypatch: pytest.MonkeyPatch, off: float) -> None:
    place = _Range(monkeypatch)
    place.stage.fight.walls = _walls((5.0 + off, inf))
    place.fire()
    assert place.passes() == (1 if off < 0 else 2)
    ((at, _),) = place.explosions
    assert at[0] == pytest.approx(4.8 + off, abs=0.01)


def test_launcher_kills_with_what_it_fires(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Burma2: a player 15 m ahead of a bazooka died 0.2 s after the shot."""
    place = _Range(monkeypatch)
    item = Item(6, 2, Kind.GRENADE, blast=(2400, 4.5, 0), launch=(91, 99))
    place.stage.fight.set_items({_BAZOOKA: item})
    victim = place.stage.peers[1]
    victim.position = (15.0, 0.0, 200.0)
    place.stage.shoot((0.0, 1.0, 200.0), _AHEAD, item=_BAZOOKA)
    assert place.passes() == 4
    ((at, what),) = place.explosions
    assert at[0] == pytest.approx(14.8, abs=0.3) and what == replace(_ROCKET, speed=91)
    place.stage.shoot((0.0, 1.0, 200.0), _AHEAD, item=_BAZOOKA, stab=True)
    assert not place.waiting
