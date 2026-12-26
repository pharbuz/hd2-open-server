"""Players take things from the dead, and leave some with them."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from hd2server.gamefiles.items import Item, Kind
from hd2server.session import messages, reports
from hd2server.session.bodies import Body
from hd2server.session.cooperative import Cooperative
from hd2server.session.loadout import (
    IN_BACKPACK,
    IN_BAGS,
    IN_HANDS,
    IN_UNIFORM,
    ON_HEAD,
    ON_SHOULDER,
    ONLY_WATCHES,
    Loadout,
)
from hd2server.session.map_soldiers import MapSoldier, Stationed
from hd2server.session.maps import AFRICA1
from hd2server.session.peer import Allowance, Peer
from hd2server.session.world import World
from stage import Stage

_GUARD = 95
_KEY, _HAT, _HELMET, _RIFLE, _BREN, _PISTOL, _GREY, _GREEN = 240, 76, 69, 4, 29, 1, 129, 114
_EQUIPMENT = {  # As in ``items.sav``.
    _KEY: Item(0.1, 0, Kind.OTHER),
    60: Item(0.5, 0, Kind.GRENADE),
    _HAT: Item(2.0, 2, Kind.HEAD_GEAR),
    _HELMET: Item(2.0, 2, Kind.HEAD_GEAR),
    _RIFLE: Item(3.887, 2, Kind.WEAPON),
    _BREN: Item(10.13, 2, Kind.WEAPON),
    _PISTOL: Item(0.766, 1, Kind.WEAPON),
    _GREY: Item(4.0, 1, Kind.UNIFORM),
    _GREEN: Item(3.7, 1, Kind.UNIFORM),
}


def _beside_the_dead() -> tuple[Stage, Peer, Body]:
    """Two players and the soldier as in the recording on Burgundy3 on 2026-12-26."""
    soldier = MapSoldier(_GUARD, messages.AXIS, 0xFF, 400)
    stage = Stage(style=Cooperative, players=2)
    stage.set_points(
        replace(
            AFRICA1,
            world=World((soldier,), 200),
            posts=(Stationed("guard", soldier, (0.0, 0.0, 0.0), 0.0),),
        )
    )
    stage.fight.things.table = _EQUIPMENT
    player, dead = stage.peers[0], stage.fight.troops.bodies[_GUARD]
    player.event_allowance = Allowance(100.0, 100.0)
    player.items = {374: _HELMET, 375: _GREEN, 376: _BREN, 379: _PISTOL}
    player.worn = {ON_HEAD: 374, IN_UNIFORM: 375, IN_HANDS: 376}
    dead.items = {185: _HAT, 190: _KEY, 191: _RIFLE, 192: _GREY}
    dead.worn = {ON_HEAD: 185, ON_SHOULDER: 191, IN_UNIFORM: 192}
    dead.health = 0
    stage.sent.clear()
    return stage, player, dead


def _move(
    item: int, start: int, end: int, owner: int = _GUARD, other: int | None = None
) -> reports.Handling:
    return reports.Handling(item, other, start, end, 0, owner)


def test_a_player_takes_from_the_dead() -> None:
    async def take() -> None:
        stage, player, dead = _beside_the_dead()
        fight, anywhere = stage.fight, messages.ANYWHERE
        fight.hand_over(player, _move(190, IN_BAGS, anywhere))
        fight.hand_over(player, _move(191, ON_SHOULDER, anywhere))
        assert stage.sent == [
            messages.handled(0, _move(190, IN_BAGS, IN_BAGS)),
            messages.handled(0, _move(191, ON_SHOULDER, ON_SHOULDER)),
        ]
        assert player.place_of(190) == IN_BAGS and player.place_of(191) == ON_SHOULDER
        assert dead.items == {185: _HAT, 192: _GREY}
        assert dead.worn == {ON_HEAD: 185, IN_UNIFORM: 192}
        points = fight.points
        assert points is not None
        (soldier,) = (t for t in fight.troops.now(points.world).things if isinstance(t, MapSoldier))
        assert {c.object: c.place for c in soldier.items} == {185: ON_HEAD, 192: IN_UNIFORM}

    asyncio.run(take())


def test_a_player_exchanges_things_with_the_dead() -> None:
    async def exchange() -> None:
        stage, player, dead = _beside_the_dead()
        moves = [
            _move(375, IN_UNIFORM, IN_UNIFORM, other=192),
            _move(374, ON_HEAD, ON_HEAD, other=185),
            _move(376, IN_HANDS, ON_SHOULDER, other=191),
        ]
        for move in moves:
            stage.fight.hand_over(player, move)
        assert stage.sent == [messages.handled(0, move) for move in moves]
        assert player.worn == {ON_HEAD: 185, IN_UNIFORM: 192, IN_HANDS: 191}
        assert dead.worn == {ON_HEAD: 374, IN_UNIFORM: 375, ON_SHOULDER: 376}
        assert player.items.keys() == {379, 185, 192, 191}
        assert dead.items.keys() == {190, 374, 375, 376}

    asyncio.run(exchange())


def test_a_player_puts_something_into_the_equipment_of_the_dead() -> None:
    async def put() -> None:
        stage, player, dead = _beside_the_dead()
        request = messages.handled(_GUARD, _move(379, IN_BAGS, messages.ANYWHERE, owner=0))
        told = reports.put_into(request, 0)
        assert told is not None and told[0] == _GUARD
        stage.fight.hand_over(player, told[1], told[0])
        assert stage.sent == [messages.handled(_GUARD, _move(379, IN_BAGS, IN_HANDS, owner=0))]
        assert dead.held == 379 and 379 not in player.items
        assert reports.put_into(request, 1) is None
        assert reports.put_into(request[:-3], 0) is None
        assert reports.put_into(messages.handled(0, _move(379, 1, 3, owner=0)), 0) is None

    asyncio.run(put())


@pytest.mark.parametrize(
    "move",
    [
        _move(190, IN_HANDS, IN_BAGS),  # It is not there.
        _move(374, ON_HEAD, IN_BAGS),  # The dead does not have it.
        _move(185, ON_HEAD, messages.ANYWHERE),  # The head is covered, for the bags it is too big.
        _move(190, IN_BAGS, IN_HANDS),
        _move(192, IN_UNIFORM, messages.ANYWHERE),
        _move(192, IN_UNIFORM, IN_UNIFORM),
        _move(190, IN_BAGS, 6),
        _move(376, IN_HANDS, IN_BAGS, other=190),
        _move(190, IN_BAGS, IN_BAGS, owner=0),
        _move(190, IN_BAGS, IN_BAGS, owner=1),
        _move(190, IN_BAGS, IN_BAGS, owner=700),
    ],
)
def test_what_cannot_be_taken(move: reports.Handling) -> None:
    async def take() -> None:
        stage, player, dead = _beside_the_dead()
        before = dict(player.items), dict(player.worn), dict(dead.items), dict(dead.worn)
        stage.fight.hand_over(player, move)
        assert not stage.sent
        assert before == (player.items, player.worn, dead.items, dead.worn)

    asyncio.run(take())


def test_the_living_are_not_robbed_and_nobody_carries_too_much() -> None:
    async def take() -> None:
        stage, player, dead = _beside_the_dead()
        key = _move(190, IN_BAGS, IN_BAGS)
        dead.health = 1
        stage.fight.hand_over(player, key)
        dead.health = 0
        player.seat = 104, 0
        stage.fight.hand_over(player, key)
        player.seat = None
        player.loadout = Loadout(b"", 1, 0, 0, 0, (0xFFFF,) * 5, (), 0)
        player.items |= dict.fromkeys(range(500, 503), _BREN)
        stage.fight.hand_over(player, key)
        assert not stage.sent
        for number in range(500, 503):
            del player.items[number]
        stage.fight.hand_over(player, key)
        assert len(stage.sent) == 1

    asyncio.run(take())


def test_a_backpack_of_the_dead() -> None:
    async def take() -> None:
        stage, player, dead = _beside_the_dead()
        dead.packed = frozenset({190})
        stage.fight.hand_over(player, _move(190, IN_BAGS, IN_BAGS))
        assert not stage.sent
        stage.fight.hand_over(player, _move(190, IN_BACKPACK, IN_BAGS))
        assert len(stage.sent) == 1
        assert player.place_of(190) == IN_BAGS and not dead.packed

    asyncio.run(take())


def test_a_mine_given_away_is_not_being_laid() -> None:
    async def give() -> None:
        stage, player, dead = _beside_the_dead()
        player.laying = 376
        stage.fight.hand_over(player, _move(376, IN_HANDS, IN_HANDS, owner=0), _GUARD)
        assert dead.held == 376 and player.laying is None and player.held is None

    asyncio.run(give())


def test_a_thrown_grenade_is_not_given_away() -> None:
    async def give() -> None:
        stage, player, _ = _beside_the_dead()
        player.items |= {500: 60, 501: 60}
        player.quick_throws = 1
        for number in (501, 500):
            stage.fight.hand_over(player, _move(number, IN_BAGS, IN_BAGS, owner=0), _GUARD)
        assert stage.sent == [messages.handled(_GUARD, _move(500, IN_BAGS, IN_BAGS, owner=0))]

    asyncio.run(give())


def test_who_only_looks_on_is_not_robbed() -> None:
    async def take() -> None:
        stage, player, _ = _beside_the_dead()
        other = stage.peers[1]
        other.items, other.worn, other.health = {500: _KEY, 501: 60, 502: 60}, {}, 0
        other.loadout = Loadout(b"", 1, 0, ONLY_WATCHES, 0, (0xFFFF,) * 5, (), 0)
        stage.fight.hand_over(player, _move(500, IN_BAGS, IN_BAGS, owner=1))
        assert not stage.sent
        other.loadout = replace(other.loadout, flags=0)
        other.quick_throws = 1
        stage.fight.hand_over(player, _move(502, IN_BAGS, IN_BAGS, owner=1))
        assert not stage.sent  # It was thrown.
        stage.fight.hand_over(player, _move(501, IN_BAGS, IN_BAGS, owner=1))
        stage.fight.hand_over(player, _move(500, IN_BAGS, IN_BAGS, owner=1))
        assert len(stage.sent) == 2

    asyncio.run(take())
