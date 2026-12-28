"""The missions of Sabre Squadron from their beginning until the Allies have won.

Players without a client do what the scripts ask for; nobody can hurt them, and the time goes on by itself.
What they do goes the way of a client's reports, except that enemies fall down and cars are put somewhere.
Brest is in ``test_map_scripts``, as it was recorded.
"""

from __future__ import annotations

import asyncio
import random
import selectors
from collections.abc import Awaitable, Callable
from dataclasses import replace
from math import dist, inf

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels, load_map
from hd2server.gamefiles.items import ITEM_TABLE, read_items
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.maplist import MAP_LIST, parse_map_list
from hd2server.gamefiles.scene import Vector
from hd2server.session import messages, vehicles
from hd2server.session.cooperative import Cooperative
from hd2server.session.explosions import Explosive
from hd2server.session.gunners import get_in, get_out
from hd2server.session.loadout import parse_loadout
from hd2server.session.maps import playable
from hd2server.session.messages import ALLIES, FAILED
from hd2server.session.peer import Peer
from hd2server.session.reports import DEFUSE, LAY_CHARGE, PICK_LOCK, USE
from hd2server.session.world import ChargeState
from scripted_players import CHOICE
from stage import Stage

_NOWHERE = (0.0, -500.0, 0.0)
_CAMERA, _EXPLOSIVE = 229, Explosive(20000, 4.0)
_THOMPSON = 20
_IS_CLOSED, _IS_LOCKED = 0, 4  # The states of a door.
_ENEMIES = 2  # The party of the soldiers whom the players fight.


class _QuickSelector(selectors.SelectSelector):
    """Lets the time of the loop go on instead of waiting."""

    now = 0.0

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        self.now += timeout or 0.0
        return super().select(0)


class _QuickLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self._clock = _QuickSelector()
        super().__init__(self._clock)

    def time(self) -> float:
        return self._clock.now


class _Game:
    def __init__(self, directory: str, monkeypatch: pytest.MonkeyPatch) -> None:
        with GameFiles(GAME_DIR, sabre=True) as files:
            models = MapModels(files, directory)
            self.points, walls = playable(load_objects(models), directory), load_map(models)
            items = read_items(files.read(ITEM_TABLE))
            maps = parse_map_list(files.read(MAP_LIST).decode("cp1250")).maps()
        listed = next(it for it in maps if it.directory.lower() == directory)
        self.stage = Stage(players=2, style=Cooperative)
        self.fight, self.players = self.stage.fight, list(self.stage.peers.values())
        self.fight.walls, self.fight.random = walls, random.Random(1)
        monkeypatch.setattr(vehicles, "monotonic", lambda: self.stage.now)
        monkeypatch.setattr(Peer, "lose_health", lambda peer, lost: None)
        for player in self.players:
            player.team, player.position = ALLIES, _NOWHERE
        self.stage.set_points(self.points)
        self.fight.set_items(items)
        rules = self.fight.occupation
        assert isinstance(rules, Cooperative)
        self.rules = rules
        rules.set_objectives(listed.objectives)

    def place(self, name: str) -> Vector:
        soldier = self.fight.troops.named(name)
        if soldier is not None:
            return soldier.position
        car = self.fight.vehicles.car(self.points.entities.get(name, -1))
        return self.points.stands[name].position if car is None else car.position

    async def wait(self, seconds: float) -> None:
        for _ in range(round(seconds * 10)):
            self.fight.scripts.advance(self.stage.now)
            self.stage.now += 0.1
            await asyncio.sleep(0.1)

    async def go(self, name: str, seconds: float = 3, beside: float = 1) -> None:
        """Take everybody to a place and stay there."""
        x, y, z = self.place(name)
        for player in self.players:
            player.position = (x + beside, y, z)
        await self.wait(seconds)

    async def leave(self, seconds: float) -> None:
        for player in self.players:
            player.position = _NOWHERE
        await self.wait(seconds)

    async def kill(self, *names: str, seconds: float = 1) -> None:
        for name in names:
            soldier = self.fight.troops.named(name)
            assert soldier is not None, name
            self.fight.kill(soldier)
        await self.wait(seconds)

    async def kill_enemies(self, near: str = "", seconds: float = 1) -> None:
        middle, reach = (self.place(near), 60.0) if near else (_NOWHERE, inf)
        for soldier in self.fight.troops.bodies.values():
            is_enemy = soldier.post.party == _ENEMIES and soldier.health
            if is_enemy and dist(soldier.position, middle) < reach:
                self.fight.kill(soldier)
        await self.wait(seconds)

    async def blow_up(self, *names: str, seconds: float = 1) -> None:
        for name in names:
            x, y, z = self.place(name)
            self.fight.blasts.explode((x, y + 0.5, z), _EXPLOSIVE, self.players[0])
        await self.wait(seconds)

    async def work(self, action: int, name: str, seconds: float, item: int | None = None) -> None:
        player, entity = self.players[0], self.points.entities[name]
        player.position = self.place(name)
        if item is not None:
            player.items[900 + len(player.items)] = item
        assert self.fight.charges.act(player, action, entity)
        await self.wait(seconds)

    async def pick_lock(self, name: str) -> None:
        """Open the way to who is behind a door, as a client has to."""
        player, entity = self.players[0], self.points.entities[name]
        player.position, player.loadout = self.place(name), parse_loadout(CHOICE)
        assert self.fight.doors.state(entity) == _IS_LOCKED
        self.fight.doors.use(player, messages.acted(player.number, PICK_LOCK, entity, 0))
        await self.wait(6)
        assert self.fight.doors.state(entity) == _IS_CLOSED

    async def lay(self, name: str, seconds: float) -> None:
        entity = self.points.entities[name]
        charge = next(
            it for it in self.fight.charges.now(self.points.world).things if it.entity == entity
        )
        await self.work(LAY_CHARGE, name, seconds, charge.item)  # type: ignore[union-attr]

    def charge(self, name: str) -> int | None:
        return self.fight.charges.state(self.points.entities[name])


async def _sicily1(game: _Game) -> None:
    for name in ("d1", "d2", "d3", "p1", "p2", "p3", "f1", "f2", "palivo", "munice"):
        await game.lay(f"bum_{name}", 7)


async def _libya1(game: _Game) -> None:
    """Two prisoners, three officers, the radio, two lorries, three plans and a sniper."""
    for name, cell in (("npc1", "hv01_174"), ("npc2", "hv01_164")):
        await game.go(name, 3, beside=7)
        await game.pick_lock(cell)
        await game.go(name, 5, beside=1.5)
    await game.kill("af1_20", "af1_49", "af1_55", "add_9", seconds=5)
    await game.blow_up("radio", seconds=5)
    await game.blow_up("opel1", "opel2", seconds=5)
    for number in (2, 3, 4):
        await game.work(USE, f"m_mapa_{number}", 4, _CAMERA)
    await game.wait(5)


async def _libya2(game: _Game) -> None:
    """The crews of the guns, a car brought along, and all cars of the enemy."""
    await game.kill(*(f"af2_{number}" for number in range(44, 50)), seconds=2)
    await game.go("af2_obj", 10, beside=40)
    await game.go("af2_obj", 5, beside=60)
    x, y, z = game.place("af2_obj")
    game.fight.vehicles.put(game.points.entities["opel1"], (x + 30, y, z))
    await game.wait(10)
    cars = (*(f"opel{number}" for number in range(1, 6)), "opelflak1", "opelflak2", "la_kubelaf_")
    await game.blow_up(*cars, seconds=5)


async def _libya3(game: _Game) -> None:
    """A place to be held against those who come, then the charges in the order of the scripts."""
    for _ in range(80):
        if game.charge("w_explosive_1") == ChargeState.FREE:
            break
        await game.kill_enemies("d_zone2_flag")
        await game.go("d_zone2_flag", 10)
    await game.lay("w_explosive_1", 30)
    await game.blow_up("tiger", seconds=30)
    await game.kill("village_officer_1", "village_officer_11", seconds=30)
    await game.lay("w_explosive_2", 30)
    await game.lay("w_explosive_3", 30)
    await game.go("__objective8", 60)


async def _sicily2(game: _Game) -> None:
    await game.go("dummy_obj1_detector", 5)
    await game.kill("it_7", seconds=10)
    for number in range(1, 7):
        await game.work(DEFUSE, f"naloz_{number}", 8)
    await game.blow_up("panzer_1", "panzer_2", "tiger", seconds=10)
    await game.kill_enemies(seconds=20)


async def _burgundy1(game: _Game) -> None:
    """The scripts lay the two charges that go off in the place of those that the player laid."""
    await game.kill_enemies()
    await game.lay("w_explosive_02_hide", 4)
    await game.lay("w_explosive_03_hide", 4)
    assert game.charge("w_explosive_02") == ChargeState.LAID
    await game.lay("w_explosive_01", 4)
    await game.leave(200)
    await game.go("dummy_obj1_detector", 10)
    await game.leave(60)
    await game.go("maquis01", 10)


async def _burgundy2(game: _Game) -> None:
    await game.kill("gumak", seconds=3)
    await game.kill_enemies(seconds=20)
    await game.go("zajmi", 10)
    game.players[0].items[900] = 239
    await game.go("detectteam", 20)


async def _burgundy3(game: _Game) -> None:
    await game.kill("bur03_31", "bur03_32", seconds=5)
    await game.go("bur3_obj3", 10)
    for name in ("bur03_sas01", "bur03_sas02"):
        for beside in (100, 50, 20, 5, 2):
            await game.go(name, 6, beside)
    await game.blow_up("la_b1_radio_", seconds=5)
    game.players[0].items[900] = 280
    await game.wait(20)


async def _ride(game: _Game) -> None:
    """Bring the reinforcement while somebody shoots at the road."""
    machine = game.fight.scripts._machine
    assert machine is not None
    table = game.fight.things.table
    game.fight.things.table = {**table, _THOMPSON: replace(table[_THOMPSON], heard=200.0)}
    player, passengers = game.players[0], ("spolujezd", *(f"vojak{n}" for n in range(1, 5)))
    names = [f"{car}_{one}" for car in ("hakl", "hakl3") for one in passengers]
    soldiers = [soldier for name in names if (soldier := game.fight.troops.named(name)) is not None]
    await game.wait(8)
    for driver in ("hakl_ridic", "hakl3_ridic"):
        machine.signal(driver, 1)
    await game.wait(5)
    assert len(soldiers) == 10 and all(one.seat is not None for one in soldiers)
    for _ in range(45):
        for car in ("hakl2", "hakl3"):
            player.position = place = game.place(car)
            game.fight.senses.hear_shot(player, _THOMPSON, place)
        player.position = _NOWHERE
        await game.wait(1)
    assert [one.post.name for one in soldiers if one.seat is not None] == []


# Where the original put who got out of hakl2 on Burgundy2, by the seat (recorded on 2026-12-28).
_BESIDE_HAKL2 = (
    (221.51, -1.97, -30.36),
    (218.40, -1.34, -28.20),
    (218.83, -1.31, -27.51),
    (222.16, -1.95, -29.35),
    (219.33, -1.28, -26.80),
    (222.64, -1.91, -28.61),
)


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_who_gets_out_stands_beside_the_car(monkeypatch: pytest.MonkeyPatch) -> None:
    async def play() -> None:
        game = _Game("co_burgundy2", monkeypatch)
        body = game.fight.troops.named("gumak")
        entity = game.points.entities["hakl2"]
        assert body is not None
        for seat, place in enumerate(_BESIDE_HAKL2):
            get_in(game.fight, body, entity, seat)
            assert body.seat == (entity, seat)
            get_out(game.fight, body)
            assert body.seat is None
            assert dist(body.position, place) < 0.25
            assert body.position[1] == pytest.approx(place[1], abs=0.06)
        # So does who leaves the gun of a car by himself.
        get_in(game.fight, body, entity, 1)
        game.fight.minds.begin(body)
        game.fight.minds._minds[body.number].tactics.gunner._leave()
        assert body.seat is None
        assert dist(body.position, _BESIDE_HAKL2[1]) < 0.25

    loop = _QuickLoop()
    try:
        loop.run_until_complete(play())
    finally:
        loop.close()


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
def test_who_hears_shots_on_the_way_still_gets_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """Burgundy2, seen by real clients on 2026-12-28: ten men stayed in their half-tracks."""

    async def play() -> None:
        await _ride(_Game("co_burgundy2", monkeypatch))

    loop = _QuickLoop()
    try:
        loop.run_until_complete(play())
    finally:
        loop.close()


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("directory", "play"),
    [
        ("co_sicily1", _sicily1),
        ("co_libye1", _libya1),
        ("co_libye2", _libya2),
        ("co_libye3", _libya3),
        ("co_sicily2", _sicily2),
        ("co_burgundy1", _burgundy1),
        ("co_burgundy2", _burgundy2),
        ("co_burgundy3", _burgundy3),
    ],
)
def test_mission_can_be_won(
    directory: str,
    play: Callable[[_Game], Awaitable[None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    game = _Game(directory, monkeypatch)

    async def whole() -> None:
        await game.wait(8)
        await play(game)

    loop = _QuickLoop()
    try:
        loop.run_until_complete(whole())
    finally:
        loop.close()
    assert FAILED not in game.rules._statuses
    assert game.rules.end_round() == ALLIES
