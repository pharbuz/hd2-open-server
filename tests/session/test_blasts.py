"""Whom an explosion hurts first, against lists read from the running original (Arctic3, 2026-12-26)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, GameMap, Grid, MapModels, load_map
from hd2server.gamefiles.map_bombs import ANIMATION, MapBomb, Part, Wreck
from hd2server.gamefiles.obstacles import BARREL
from hd2server.gamefiles.scene import Place, Vector
from hd2server.session.blasts import _Entry, in_turn
from hd2server.session.explosions import Explosive, Target
from stage import CAR, Stage

_WEST, _EAST = (-31.0, 2.8, 94.8), (-29.7, 3.0, 95.4)
_NO_TURN = (0.0, 0.0, 0.0, 1.0)
_CAR = replace(CAR, position=(900.0, 0.0, 0.0))  # Out of the way.


@pytest.mark.parametrize(
    ("found", "turns"),
    [
        # The pieces 2 to 4 of a wreck, two players, and piece 5 that came to lie after them.
        (
            [1774.6, 3.3, 285.18, 3.85, 11.44, 614.95],
            [3.3, 3.85, 285.18, 614.95, 11.44, 1774.6],
        ),
        # Pieces 0, 2, 3 and 4, a player, piece 5.
        (
            [93.53, 230.9, 0.9, 663.44, 3.85, 1298.63],
            [0.9, 93.53, 230.9, 663.44, 1298.63, 3.85],
        ),
        ([21.24, 301.17, 3.85], [3.85, 301.17, 21.24]),  # Pieces 1 and 4, a player.
        ([5.0], [5.0]),
        ([], []),
    ],
)
def test_order_of_the_original(found: list[float], turns: list[float]) -> None:
    entries = [_Entry(square, (0, 0, 0)) for square in found]
    assert [entry.square for entry in in_turn(entries)] == turns


@pytest.mark.skipif(not GAME_DIR.is_dir(), reason="needs the game files")
def test_cells_of_arctic3() -> None:
    """Between piece 3 and piece 5 of that wreck ends a row of cells."""
    with GameFiles(GAME_DIR) as files:
        grid = load_map(MapModels(files, "arctic3_obj")).grid
    assert (grid.cell(_WEST), grid.cell(_EAST)) == ((12, 10), (13, 10))


def _wreck(square: float, at: Vector = (-3.0, 1.0, 0.0)) -> Target:
    """Return a wreck of one piece with that square of the distance to (0, 1, 0)."""
    scale = 3 / (square**0.5 + 1)
    place = Place(at, _NO_TURN, (scale, scale, scale))
    piece = Part((place,), (-1, -1, -1), (1, 1, 1), in_metres=False)
    bomb = MapBomb(16, ANIMATION, at, 1500, 0, 0, (), wreck=Wreck((piece,), 0.0))
    return Target(bomb)


async def _explode(stage: Stage, *, wreck_is_first: bool = False) -> None:
    """Let a grenade go off beside a player and a wreck that is farther away."""
    stage.peers[0].position = (1.5, 0.0, 0.0)
    stage.fight.targets = [_wreck(81)]
    if wreck_is_first:
        stage.peers[0].position = (500.0, 0.0, 0.0)
    stage.fight.blasts.advance()
    await asyncio.sleep(0.03)
    stage.fight.destroy(48)
    await asyncio.sleep(0.03)
    stage.peers[0].position = (1.5, 0.0, 0.0)
    stage.fight.blasts.explode((0.0, 1.0, 0.0), Explosive(2000, 5), None)


def test_who_was_there_before_the_wreck_waits_for_it() -> None:
    async def play() -> None:
        stage = Stage(_CAR)
        await _explode(stage)
        assert stage.peers[0].health == 585
        await asyncio.sleep(0.15)
        assert stage.peers[0].health == 585  # The front is at 60, not at 81.
        await asyncio.sleep(0.3)
        assert not stage.peers[0].health

    asyncio.run(play())


def test_who_comes_to_the_wreck_is_hurt_at_once() -> None:
    async def play() -> None:
        stage = Stage(_CAR)
        stage.fight.walls = GameMap(grid=Grid((-1000.0, -1000.0), (400.0, 400.0), (5, 5)))
        await _explode(stage, wreck_is_first=True)
        assert not stage.peers[0].health

    asyncio.run(play())


def _leave(stage: Stage) -> None:
    del stage.peers[0]


def _live_again(stage: Stage) -> None:
    stage.peers[0].first_object += 10


def _restart(stage: Stage) -> None:
    stage.fight.clear()


@pytest.mark.parametrize("change", [_leave, _live_again, _restart])
def test_the_front_hurts_nobody_who_was_not_there(change: Callable[[Stage], None]) -> None:
    async def play() -> None:
        stage = Stage(_CAR)
        victim = stage.peers[0]
        await _explode(stage)
        change(stage)
        await asyncio.sleep(0.4)
        assert victim.health == 585

    asyncio.run(play())


def test_what_lies_farther_is_hurt_later() -> None:
    async def play() -> None:
        stage = Stage(_CAR)
        at = (-3.0, 1.0, 0.0)
        part = _wreck(81).bomb.wreck.parts
        bomb = replace(_wreck(81).bomb, parts=part, health=10, position=at)
        stage.fight.targets = [Target(bomb), Target(replace(bomb, index=17))]
        stage.fight.blasts.explode((0.0, 1.0, 0.0), Explosive(2000, 100), None)
        assert not stage.fight.used
        await asyncio.sleep(0.4)
        assert stage.fight.used == {48, 49}

    asyncio.run(play())


def test_two_explosions_destroy_a_thing_once(monkeypatch: pytest.MonkeyPatch) -> None:
    async def play() -> None:
        stage = Stage(_CAR)
        bomb = _wreck(81).bomb
        barrel = replace(bomb, parts=bomb.wreck.parts, kind=BARREL, health=10, power=5, radius=5)
        stage.fight.targets = [Target(barrel)]
        blown = []
        monkeypatch.setattr(stage.fight, "_blow_up", lambda target, _: blown.append(target))
        for _ in range(2):
            stage.fight.blasts.explode((0.0, 1.0, 0.0), Explosive(2000, 100), None)
        await asyncio.sleep(0.8)
        assert len(blown) == 1

    asyncio.run(play())


def test_who_gets_into_a_car_before_the_front_is_there_is_safe() -> None:
    async def play() -> None:
        stage = Stage(_CAR)
        await _explode(stage)
        stage.peers[0].seat = (130, 0)
        await asyncio.sleep(0.4)
        assert stage.peers[0].health == 585

    asyncio.run(play())
