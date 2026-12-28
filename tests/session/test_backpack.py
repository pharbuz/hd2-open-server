"""Backpacks as recorded on the original Sabre Squadron server, Burgundy1, on 2026-12-27."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from random import Random

import pytest

from hd2server.bits import BitWriter
from hd2server.gamefiles.items import Item, Kind
from hd2server.session import messages, reports
from hd2server.session.loadout import (
    IN_BACKPACK,
    IN_BAGS,
    IN_HANDS,
    IN_UNIFORM,
    ON_BACK,
    ON_SHOULDER,
    Loadout,
    parse_loadout,
)
from hd2server.session.maps import AFRICA1
from hd2server.session.messages import ANYWHERE
from hd2server.session.peer import Allowance, Peer
from hd2server.session.things import Things
from hd2server.session.world import Ground, Lying
from scripted_players import ScriptedClient, for_slot, hosting, run_exchange
from stage import Stage

NONE = 0xFFFF
_BAG, _SMALL_BAG, _RADIO, _ROCKET, _KIT, _ROUNDS, _PISTOL, _GRENADE, _UNIFORM = (
    *(222, 97, 243, 206, 54, 171, 1, 60, 114),
)
_TABLE = {  # As in ``items.sav``.
    69: Item(2.0, 2, Kind.HEAD_GEAR),
    _UNIFORM: Item(3.7, 1, Kind.UNIFORM),
    _BAG: Item(1.2, 5, Kind.BACK, room=(40.0, 50.0, 1)),
    _SMALL_BAG: Item(0.7, 5, Kind.BACK, room=(30.0, 20.0, 1)),
    _RADIO: Item(4.5, 5, Kind.BACK),
    _ROCKET: Item(2.8, 2, Kind.OTHER),
    _KIT: Item(1.0, 1, Kind.MEDICAL_KIT),
    _ROUNDS: Item(0.1, 0, Kind.OTHER),
    _PISTOL: Item(0.766, 1, Kind.WEAPON),
    _GRENADE: Item(0.37, 0, Kind.GRENADE),
    11: Item(2.3, 2, Kind.WEAPON),
    21: Item(3.5, 2, Kind.WEAPON),
    29: Item(10.13, 2, Kind.WEAPON),
    39: Item(6.02, 2, Kind.GRENADE),
    64: Item(2.0, 2, Kind.HEAD_GEAR),
    87: Item(1.0, 2, Kind.HEAD_GEAR),
    198: Item(0.75, 0, Kind.OTHER),
    230: Item(0.2, 2, Kind.HEAD_GEAR),
}
_NAME = "e90dcd0d0465aa2d8d0e2d2f05e488ad6c4e2c"
_END = "00" * 32
# What the client wished, what the original answered, and the first number of an object there.
_RECORDED = {
    "only the medical kit fits": (
        f"1400000000000000 40{_NAME}0f60801900f0ff5f0410f0ff2f0710f0ffef0d10f0ffffff0ff0ffffff0f0080"
        "f0ff0f0410f0ff1f0610f0ff7f0510f0ff6f0e10f0ffbf0010f0ff5f0110f0ff7f0210f0ff6f0310"
        f"{_END}3001",
        f"0d1300007274fe4c4d539c0520282c2c0c602ea4d147{_NAME}0f60801900101a500410201a200710301ae0"
        "0d10f0ffffff0ff0ffffff0f0080f0ff0f0410f0ff1f0610f0ff7f0510f0ff6f0e10f0ffbf0010f0ff5f0110"
        f"f0ff7f0210b01a600310{_END}00",
        417,
    ),
    "14 magazines and two without a backpack": (
        f"1400000020000000 40{_NAME}0f60801900f0ffffff0ff0ff2f0710f0ffffff0ff0ffffff0ff0ffffff0f10"
        f"f0ffbf0ae010f0ffbf0a20{_END}3001",
        f"0d1302028e780e417d549c05c0c8cccc0c60be8cad4a{_NAME}0f60801900f0ffffff0fa01a200710f0ffff"
        "ff0ff0ffffff0ff0ffffff0fe0b01ab00a10c01ab00a10d01ab00a10e01ab00a10f01ab00a10001bb00a1010"
        "1bb00a10201bb00a10301bb00a10401bb00a10501bb00a10601bb00a10f0ffbf0a10f0ffbf0a1020f0ffbf0a"
        f"10f0ffbf0a10{_END}00",
        426,
    ),
    "a small backpack for five rockets": (
        f"1400000060000000 40{_NAME}0f60801900f0ff5f0410f0ff2f0710f0ff1f0610f0ffffff0ff0ffffff0f00"
        f"10f0ffef0c60{_END}3001",
        f"0d130606c681163b5d6eec0580888c8c0c603f74925a{_NAME}0f60801900a020500410b020200710c020100"
        "610f0ffffff0ff0ffffff0f0060d020e00c10e020e00c10f020e00c100021e00c101021e00c10f0ffef0c10"
        f"{_END}00",
        522,
    ),
}
_NAME_IN_ANSWER = 173  # Bits.


def _things() -> Things:
    things = Things(lambda _: None, Random(1))
    things.table = _TABLE
    return things


def _choice(
    back: int = _BAG,
    packed: tuple[tuple[int, int], ...] = (),
    stacks: tuple[tuple[int, int], ...] = (),
) -> Loadout:
    known = parse_loadout(bytes.fromhex(_RECORDED["only the medical kit fits"][0]))
    assert known is not None
    slots = (69, _UNIFORM, back, NONE, NONE)
    choice = replace(known, slots=slots, stacks=stacks, packed=packed)
    return replace(choice, refused=_things().refused(choice))


@pytest.mark.parametrize("name", _RECORDED)
def test_answer_of_the_original(name: str) -> None:
    asked, answered, first = _RECORDED[name]
    request = bytes.fromhex(asked)
    choice = parse_loadout(request, request[4] >> 5)
    assert choice is not None
    choice = replace(choice, refused=_things().refused(choice))
    value, width = choice.encode(first)
    # The health is the server's; the last byte of the recorded piece is cut off.
    equipment = 8 * (len(choice.preset) + 1) + 31
    mask = (1 << width - 256 - equipment) - 1
    recorded = int.from_bytes(bytes.fromhex(answered), "little") >> _NAME_IN_ANSWER
    assert value >> equipment & mask == recorded >> equipment & mask


def test_numbers_of_what_is_in_the_backpack() -> None:
    """A late player was told of the same numbers, the pieces of a stack one after the other."""
    choice = _choice(packed=((_ROCKET, 2), (_KIT, 1), (_ROUNDS, 2)), stacks=((_PISTOL, 1),))
    assert not choice.refused
    assert choice.object_count == 9
    items = choice.objects(417)
    assert choice.in_backpack(417) == {421, 422, 423, 424, 425}
    in_order = [n for n in items if n in choice.in_backpack(417)]
    assert in_order == [421, 425, 422, 423, 424]
    assert [items[n] for n in in_order] == [_ROCKET, _ROCKET, _KIT, _ROUNDS, _ROUNDS]
    # Refused things have used up their numbers and are nowhere else.
    choice = _choice(_SMALL_BAG, ((_ROUNDS, 30),))
    assert choice.object_count == 33
    assert len(choice.refused) == 10
    assert choice.in_backpack(426) == {*range(429, 449)}
    assert {*choice.objects(426)} == {*range(426, 449)}


@pytest.mark.parametrize(
    ("back", "packed", "fits"),
    [
        (_BAG, (_ROUNDS, 60), 50),
        (_RADIO, (_ROUNDS, 2), 0),
        (NONE, (_ROUNDS, 2), 0),
        (_BAG, (29, 1), 0),
        (_BAG, (_UNIFORM, 1), 1),
        (_BAG, (_SMALL_BAG, 1), 0),
    ],
)
def test_what_a_backpack_holds(back: int, packed: tuple[int, int], fits: int) -> None:
    assert len(_choice(back, (packed,)).in_backpack(0)) == fits


def test_without_the_files_of_the_game_everything_fits() -> None:
    things = Things(lambda _: None, Random(1))
    assert not things.refused(_choice(packed=((_ROUNDS, 60),)))


def _on_stage(check: Callable[[Stage, Peer, Peer], None]) -> None:
    async def play() -> None:
        stage = Stage(players=2)
        stage.fight.things.table = _TABLE
        packed = ((_ROCKET, 2), (_KIT, 1), (_ROUNDS, 2))
        for peer, choice, first in zip(
            stage.peers.values(),
            (_choice(packed=packed, stacks=((_PISTOL, 1),)), _choice(NONE)),
            (417, 439),
            strict=True,
        ):
            peer.begin_life(AFRICA1.spawns[0], peer.position, choice, first)
            peer.event_allowance = Allowance(100.0, 100.0)
        stage.sent.clear()
        check(stage, stage.peers[0], stage.peers[1])

    asyncio.run(play())


def _moved(stage: Stage, peer: Peer, item: int, start: int, end: int) -> int | None:
    """Move something and return where it is then, or None if nothing happens."""
    wish = reports.Handling(item, None, start, end, 0, None)
    done = stage.fight.things.moved(peer, wish)
    if done is None:
        return None
    peer.move_item(done)
    assert peer.place_of(item) == done.end
    return done.end


def test_moves_to_and_from_the_backpack() -> None:
    """The same wishes in the same order as in the recording, and the same answers."""

    def check(stage: Stage, peer: Peer, _: Peer) -> None:
        peer.move_item(reports.Handling(420, None, IN_BAGS, IN_HANDS, 0, None))
        for item, start, end, there in (
            (421, IN_BACKPACK, IN_HANDS, None),  # Ammunition is not for the hands.
            (420, IN_HANDS, IN_BACKPACK, IN_BACKPACK),
            (420, IN_BACKPACK, IN_HANDS, IN_HANDS),
            (420, IN_HANDS, IN_BACKPACK, IN_BACKPACK),
            (420, IN_BACKPACK, ON_SHOULDER, None),
            (420, IN_BACKPACK, ANYWHERE, IN_HANDS),
            (420, ON_SHOULDER, IN_BACKPACK, None),  # It is not there.
            (420, IN_HANDS, IN_BACKPACK, IN_BACKPACK),
            (422, IN_BACKPACK, ANYWHERE, IN_BAGS),
            (424, IN_BACKPACK, IN_BAGS, IN_BAGS),
            (421, IN_BACKPACK, IN_BAGS, None),  # Too large.
            (418, IN_UNIFORM, IN_BACKPACK, None),
        ):
            assert _moved(stage, peer, item, start, end) == there
        soldier = peer.soldier()
        assert soldier is not None
        # As the late player was told, but for the order in which two stacks come.
        assert {*soldier.backpack} == {421, 425, 423, 420}
        assert soldier.backpack[-1] == 420
        # Too heavy for others does not count for what is the player's own.
        assert peer.loadout is not None
        weak = peer.loadout.person._replace(strength=1)
        peer.loadout = replace(peer.loadout, person=weak)
        assert _moved(stage, peer, 422, IN_BAGS, IN_BACKPACK) == IN_BACKPACK

    _on_stage(check)


def test_exchange_with_the_backpack() -> None:
    def check(stage: Stage, peer: Peer, _: Peer) -> None:
        wish = reports.Handling(420, 422, IN_BAGS, IN_BACKPACK, 0, None)
        done = stage.fight.things.moved(peer, wish)
        assert done == wish
        peer.move_item(wish)
        assert (peer.place_of(420), peer.place_of(422)) == (IN_BACKPACK, IN_BAGS)
        # A rocket does not go into the holsters.
        assert stage.fight.things.moved(peer, replace(wish, item=422, other=421)) is None

    _on_stage(check)


def test_a_dropped_backpack_keeps_what_is_in_it() -> None:
    """The original gave the medical kit 427 in backpack 419 to the player who took that."""

    def check(stage: Stage, peer: Peer, other: Peer) -> None:
        things = stage.fight.things
        things.drop(peer, reports.Dropping(419, 128, None, 3))
        assert {*peer.items} == {417, 418, 420}
        assert not peer.packed
        thing = next(iter(things.lying.values()))
        things.take(other, thing.number)
        assert other.worn[ON_BACK] == 419
        assert other.packed == {421, 422, 423, 424, 425}
        assert other.items[422] == _KIT
        assert not things.lying
        # The weight of all of it counts.
        things.drop(other, reports.Dropping(419, 128, None, 3))
        assert other.loadout is not None
        weak = other.loadout.person._replace(strength=10)
        other.loadout = replace(other.loadout, person=weak)
        thing = next(iter(things.lying.values()))
        things.take(other, thing.number)
        assert things.lying

    _on_stage(check)


def test_backpacks_of_the_dead() -> None:
    def check(stage: Stage, dead: Peer, taker: Peer) -> None:
        dead.health = 0
        kit = reports.Handling(422, None, IN_BACKPACK, ANYWHERE, 0, dead.number)
        stage.fight.hand_over(taker, kit)
        assert taker.place_of(422) == IN_BAGS
        whole = reports.Handling(419, None, ON_BACK, ON_BACK, 0, dead.number)
        stage.fight.hand_over(taker, whole)
        assert taker.packed == {421, 423, 424, 425}
        assert not dead.packed
        # A thing can go straight into the backpack too.
        pistol = reports.Handling(420, None, IN_BAGS, IN_BACKPACK, 0, dead.number)
        stage.fight.hand_over(taker, pistol)
        assert taker.place_of(420) == IN_BACKPACK

    _on_stage(check)


def test_two_backpacks_change_places() -> None:
    def check(stage: Stage, dead: Peer, taker: Peer) -> None:
        stage.fight.things.give(taker, _SMALL_BAG, 500, {501: _ROUNDS})
        assert taker.packed == {501}
        dead.health = 0
        swap = reports.Handling(500, 419, ON_BACK, ON_BACK, 0, dead.number)
        stage.fight.hand_over(taker, swap)
        assert (taker.worn[ON_BACK], dead.worn[ON_BACK]) == (419, 500)
        assert taker.packed == {421, 422, 423, 424, 425}
        assert dead.packed == {501}

    _on_stage(check)


def test_quick_grenades_come_from_the_holsters_first() -> None:
    def check(stage: Stage, peer: Peer, _: Peer) -> None:
        things = stage.fight.things
        things.give(peer, _GRENADE, 600)
        peer.move_item(reports.Handling(600, None, IN_HANDS, IN_BAGS, 0, None))
        things.give(peer, _GRENADE, 601)
        peer.move_item(reports.Handling(601, None, IN_HANDS, IN_BACKPACK, 0, None))
        peer.quick_throws = 1
        assert peer.thrown() == [600]

    _on_stage(check)


def test_a_new_life_and_a_new_round_begin_without_the_old_things() -> None:
    def check(_stage: Stage, peer: Peer, _: Peer) -> None:
        assert peer.packed and peer.spawn is not None
        assert peer.loadout is not None
        peer.begin_life(peer.spawn, peer.position, peer.loadout, 700)
        assert min(peer.packed) == 704
        peer.begin_round(new_map=False)
        assert not peer.packed and not peer.items
        assert not peer.loadout.packed

    _on_stage(check)


def test_a_backpack_for_the_mission_outlasts_many_other_things(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("hd2server.session.things.MAX_LYING", 2)

    def check(stage: Stage, peer: Peer, other: Peer) -> None:
        things = stage.fight.things
        things.table = {**_TABLE, 254: Item(0.5, 0, Kind.MISSION)}
        peer.items[422] = 254
        things.drop(peer, reports.Dropping(419, 128, None, 3))
        for number in range(600, 604):
            other.items[number] = _ROUNDS
            things.drop(other, reports.Dropping(number, 128, None, 3))
        assert 419 in {thing.object for thing in things.lying.values()}
        assert len(things.lying) == 2

    _on_stage(check)


def test_without_the_files_of_the_game_every_move_is_believed() -> None:
    def check(stage: Stage, peer: Peer, _: Peer) -> None:
        stage.fight.things.table = {}
        assert _moved(stage, peer, 422, IN_BACKPACK, ANYWHERE) == IN_BAGS
        assert _moved(stage, peer, 422, IN_BAGS, IN_BACKPACK) == IN_BACKPACK
        assert _moved(stage, peer, 422, IN_BAGS, IN_HANDS) is None  # It is not there.

    _on_stage(check)


def test_numbers_inside_a_lying_backpack_are_in_use() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            host._fight.things.table = _TABLE
            lying = Lying(5, _BAG, 45, (0.0, 0.0, 0.0), 0, None, {60: _KIT})
            host._fight.things.lying[5] = lying
            host.rounds.next_object = 1940  # So few are left that it begins again.
            first = host._free_objects(20)
            assert first is not None
            assert not {45, 60} & {*range(first, first + 20)}

    run_exchange(exchange)


def test_who_joins_later_does_not_hear_what_is_in_a_lying_backpack() -> None:
    """[CONFIRMED: experiment] Two late joiners on the original got no word of four things."""
    geometry = AFRICA1.geometry
    full = Lying(5, _BAG, 45, geometry.position(9, 9, 9), 0, None, {60: _KIT, 61: _GRENADE})
    told = []
    for lying in (full, replace(full, inside={})):
        writer = BitWriter()
        Ground(6, (lying,), geometry).write(writer)
        told.append(writer.to_bytes())
    assert told[0] == told[1]


def test_false_moves_change_nothing() -> None:
    asked, _, _ = _RECORDED["only the medical kit fits"]

    async def exchange() -> None:
        async with hosting() as host:
            host._fight.things.table = _TABLE
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.load()
            await anna.choose()
            await anna.say(for_slot(bytes.fromhex(asked), anna.number))
            await anna.until(lambda: len(anna.spawns()) == 1)
            peer = host._peers[anna.number]
            (kit,) = peer.packed
            bag, worn = peer.worn[ON_BACK], dict(peer.worn)
            uniform = peer.worn[IN_UNIFORM]
            for item, start, end in (
                (kit, IN_BAGS, IN_HANDS),
                (bag, ON_BACK, IN_BAGS),
                (uniform, IN_BAGS, ON_BACK),
                (uniform, ON_BACK, IN_HANDS),
            ):
                move = reports.Handling(item, None, start, end, 0, None)
                await anna.say(messages.handled(anna.number, move))
            await anna.settle()
            assert (peer.worn, peer.packed) == (worn, {kit})

    run_exchange(exchange)


def test_things_come_out_of_a_backpack_that_is_not_worn() -> None:
    """Only a server without the game's files believes a client that puts them there."""

    async def exchange() -> None:
        async with hosting() as host:
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.join()
            await anna.settle()
            peer = host._peers[anna.number]
            assert ON_BACK not in peer.worn
            thing = next(n for n in peer.items if peer.place_of(n) == IN_BAGS)
            for start, end in ((IN_BAGS, IN_BACKPACK), (IN_BACKPACK, IN_BAGS)):
                move = reports.Handling(thing, None, start, end, 0, None)
                await anna.say(messages.handled(anna.number, move))
                await anna.settle()
                assert peer.place_of(thing) == end

    run_exchange(exchange)


def test_a_thrown_grenade_that_is_worn_does_not_break_the_roster() -> None:
    def check(_stage: Stage, peer: Peer, _: Peer) -> None:
        peer.items[600] = _GRENADE
        peer.move_item(reports.Handling(600, None, IN_BAGS, ON_SHOULDER, 0, None))
        peer.quick_throws = 1
        soldier = peer.soldier()
        assert soldier is not None
        assert 600 not in soldier.worn.values()
        assert peer.loadout is not None
        peer.loadout.encode_present(417, 500, soldier.items, soldier.worn, soldier.backpack)

    _on_stage(check)


def test_a_player_with_a_backpack_starts_and_moves_things() -> None:
    """Nobody with something in it could start here before."""
    asked, _, _ = _RECORDED["only the medical kit fits"]

    async def exchange() -> None:
        async with hosting() as host:
            host._fight.things.table = _TABLE
            anna = ScriptedClient(host, "Anna", 1001)
            await anna.load()
            await anna.choose()
            await anna.say(for_slot(bytes.fromhex(asked), anna.number))
            await anna.until(lambda: len(anna.spawns()) == 1)
            peer = host._peers[anna.number]
            kit = next(n for n, item in peer.items.items() if item == _KIT)
            assert peer.packed == {kit}
            for move, is_done in (
                (reports.Handling(kit, None, IN_BACKPACK, IN_HANDS, 0, None), False),
                (reports.Handling(kit, None, IN_BACKPACK, IN_BAGS, 0, None), True),
            ):
                shown = messages.handled(anna.number, move)
                before = len(anna.reliable)
                await anna.say(shown)
                await anna.settle()
                if is_done:
                    await anna.until(lambda seen=shown: seen in anna.reliable)  # type: ignore[misc]
                assert (shown in anna.reliable[before:]) == is_done
            assert not peer.packed

    run_exchange(exchange)
