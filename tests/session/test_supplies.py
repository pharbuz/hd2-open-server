"""Supplies out of the boxes. The bytes and times are those of the original on Burma1."""

from __future__ import annotations

from dataclasses import replace

import pytest

from hd2server.bits import BitReader, BitWriter
from hd2server.gamefiles.items import Item, Kind
from hd2server.session import datagram, messages
from hd2server.session.fight import Fight
from hd2server.session.loadout import IN_HANDS, ON_HEAD, parse_loadout
from hd2server.session.maps import AFRICA1
from hd2server.session.messages import ALLIES, AXIS
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer
from hd2server.session.reports import TakingSupplies
from hd2server.session.snapshot import Geometry
from hd2server.session.supplies import Supplies
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import SupplyBox, World
from scripted_players import CHOICE, SETTINGS, ScriptedClient, hosting, run_exchange

_BURMA = Geometry(
    (16, 16, 15),
    (-198.043701171875, -25.44598388671875, -160.32948303222656),
    (0.006137936435593815, 0.001261375300933542, 0.009208909010077307),
)
_PLACE = (-9.703093528747559, -1.1925441026687622, 94.857177734375)
_AMMUNITION = SupplyBox(94, 1, 20, _PLACE, _BURMA, seconds=20)
_GRENADES = replace(_AMMUNITION, entity=95, seconds=30, items=((54, 61, -1), (54, 62, 60)))
# What the recorded players carried, and what they found: from the game's table of items.
_TABLE = {
    29: Item(10.13, 2, Kind.WEAPON, ammunition=198),
    1: Item(1.0, 1, Kind.WEAPON, ammunition=171),
    69: Item(2.0, 2, Kind.HEAD_GEAR),
    114: Item(0.0, 0, Kind.UNIFORM),
    54: Item(1.0, 1, Kind.MEDICAL_KIT),
    60: Item(0.37, 0, Kind.GRENADE),
    61: Item(0.363, 0, Kind.GRENADE),
    62: Item(0.77, 0, Kind.GRENADE),
    171: Item(0.1, 0, Kind.OTHER),
    198: Item(0.75, 0, Kind.OTHER),
}
# The box in the rosters of players who joined the original server so long after it was empty; its
# clock is up to 0.3 s behind because it counts tenths of a second that take a little longer.
_RECORDED = [
    # seconds, flags, supplies, engine, moves, phase, time, moved
    (6.82, 4, 0, 0, 5, 2, 15600, 2400),
    (17.64, 4, 0, 1, 5, 2, 4900, 2400),
    (23.74, 1, 20, 1, 5, 3, None, 0),
    (34.53, 1, 20, 0, 3, 4, 1600, 400),
    (35.75, 1, 20, 0, 5, 4, 400, 1200),
    (38.19, 1, 20, 0, 5, 0, None, 1000),
]


def _loaded(slot: int, magazine: int) -> bytes:
    """What a real client sends when it has loaded its gun, with the scale of Africa1."""
    writer = BitWriter()
    fields = [(1, 1), (slot, 9), (0, 1), (1, 1), (0, 2), (5, 5), (magazine, 16), (5, 8), (0, 96)]
    x, _, z = AFRICA1.geometry.widths
    fields += [(0, x), (0, 1), (0, z), (20, 8), (0, 1), (3, 2), (1, 1), (3 << 2, 9), (511, 9)]
    for value, width in fields:
        writer.add(value, width)
    return writer.to_bytes()


def _light() -> bytes:
    """The recorded choice with one piece of everything, or the bags would be full."""
    loadout = parse_loadout(CHOICE)
    assert loadout is not None
    value = int.from_bytes(CHOICE, "little")
    stacks = 69 + 8 * (len(loadout.preset) + 1) + 31 + 5 * 40 + 8
    for index in range(len(loadout.stacks)):
        at = stacks + 40 * index + 32
        value = value & ~(0xFF << at) | 1 << at
    return value.to_bytes(len(CHOICE), "little")


class _Game:
    def __init__(self, *boxes: SupplyBox) -> None:
        self.sent: list[bytes] = []
        peers: dict[int, Peer] = {}
        broadcast = self.sent.append
        occupation = Occupation(peers, broadcast)
        fight = Fight(peers, broadcast, Vehicles(peers, broadcast), occupation, lambda: True)
        fight.things.table = _TABLE
        self.supplies: Supplies = fight.supplies
        self.world = World(things=boxes, first_start=200)
        self.supplies.set_world(self.world)
        self.next_number = 31

    def player(self, number: int, side: int, choice: bytes | None = None) -> Peer:
        loadout = parse_loadout(_light() if choice is None else choice)
        assert loadout is not None
        peer = Peer(number, 1000 + number, b"Test", "127.0.0.1", 0.0, team=side)
        peer.begin_life(
            messages.Spawn(0, 0, 0, 0), _PLACE, replace(loadout, side=side), 100 + 20 * number
        )
        return peer

    def take(self, peer: Peer, box: int, index: int, now: float = 0.0) -> bool:
        taken = self.supplies.take(peer, TakingSupplies(box, index), self.next_number, now)
        self.next_number += taken
        return taken

    def shown(self, now: float) -> SupplyBox:
        box, *_ = self.supplies.now(self.world, now).things
        assert isinstance(box, SupplyBox)
        return box

    def emptied(self) -> None:
        """Let players take everything at 0.0."""
        while self.shown(0.0).stand.phase == 0:
            assert self.take(self.player(0, AXIS), _AMMUNITION.entity, 0)


def test_what_two_players_got_from_the_original() -> None:
    game = _Game(_AMMUNITION, _GRENADES, replace(_GRENADES, entity=92))
    axis, allied = game.player(0, AXIS), game.player(1, ALLIES)
    wishes = [(axis, 95, n) for n in range(3)] + [(allied, 95, n) for n in range(3)]
    wishes += [(axis, 94, 0), (allied, 94, 0), (axis, 94, 1), (axis, 92, 0), (axis, 95, 0)]
    for peer, box, index in wishes:
        game.take(peer, box, index)
    assert [body.hex() for body in game.sent] == [
        "0d80f505fc00089e",
        "0d80f5450401089e",
        "2d80f5050c01089e",
        "2d80f5451401089e",
        "2d80f5851c01089e",
        "0d80e5052401089e",
        "2d80e5052c01089e",
        "0d80e5453401089e",
    ]
    assert [axis.items[n] for n in (31, 32, 36, 38)] == [54, 61, 198, 198]
    assert [allied.items[n] for n in (33, 34, 35, 37)] == [54, 62, 60, 198]


def test_nothing_is_taken_when_it_cannot_be() -> None:
    game = _Game(_AMMUNITION, _GRENADES)
    # The original gave nothing to players with the whole recorded equipment.
    assert not any(game.take(game.player(0, AXIS, CHOICE), box, 0) for box in (94, 95))
    player = game.player(0, AXIS)
    assert not game.take(player, 93, 0)
    assert not game.take(player, 95, 9)
    player.use_up(player.worn[IN_HANDS])
    assert not game.take(player, 94, 0)
    assert game.take(player, 95, 0)
    player.seat = (110, 1)
    assert not game.take(player, 95, 0)
    assert len(game.sent) == 1


def test_a_player_who_chose_the_other_side_gets_things_of_the_old_one() -> None:
    game = _Game(_GRENADES)
    player = game.player(0, AXIS)
    player.team = ALLIES
    assert not game.take(player, 95, 2)
    assert game.take(player, 95, 1)
    assert player.items[31] == 61


def test_an_empty_box_comes_back() -> None:
    game = _Game(_AMMUNITION)
    game.emptied()
    assert len(game.sent) == 20
    assert not game.take(game.player(0, AXIS), 94, 0, 37.7)
    assert game.take(game.player(0, AXIS), 94, 0, 37.9)
    assert game.shown(37.9).supplies == 19


def test_a_box_that_never_comes_back() -> None:
    """Recorded on Brest on 2026-12-27: box 283, whose time is -1."""
    game = _Game(replace(_AMMUNITION, seconds=-1))
    game.emptied()
    assert not game.take(game.player(0, AXIS), 94, 0, 9999.0)
    writer = BitWriter()
    game.shown(9999.0).write(writer, ())
    reader = BitReader(writer.to_bytes())
    fields = [reader.take(width) for width in (6, 32, 32, 1, 64, 8, 32)]
    assert fields == [4, 0, 6000, 0, 0, 37, 0xFFFFFFFF]
    assert writer.value >> writer.width - 32 == 2400


def test_a_new_round_fills_the_boxes() -> None:
    game = _Game(_AMMUNITION)
    game.emptied()
    game.supplies.clear()
    assert game.shown(1.0) == _AMMUNITION


@pytest.mark.parametrize("recorded", _RECORDED)
def test_box_for_a_player_who_joins(
    recorded: tuple[float, int, int, int, int, int, int | None, int],
) -> None:
    seconds, flags, supplies, engine, moves, phase, time, moved = recorded
    game = _Game(_AMMUNITION)
    game.emptied()
    writer = BitWriter()
    game.shown(seconds).write(writer, ())
    reader = BitReader(writer.to_bytes())
    fields = [reader.take(width) for width in (6, 32, 32, 1, 64, 4, 4, 32)]
    assert fields[:-1] == [flags, supplies, 6000, engine, 0, moves, phase]
    assert fields[-1] == (0xFFFFFFFF if time is None else pytest.approx(time, abs=300))
    assert writer.value >> writer.width - 32 == pytest.approx(moved, abs=300)


def test_a_box_vanishes_and_opens() -> None:
    game = _Game(_AMMUNITION)
    game.emptied()
    vanishing, opening = game.shown(0.4), game.shown(37.2)
    assert (vanishing.supplies, vanishing.stand.phase, vanishing.stand.moves) == (0, 1, 2)
    assert (opening.supplies, opening.stand.phase, opening.stand.moves) == (20, 6, 1)


def test_a_box_falls_from_the_height_of_the_map() -> None:
    game = _Game(_AMMUNITION)
    game.emptied()
    box = game.shown(22.4)
    # The parachute was seen at 52.88 m after 1.2 s, with the box 3 m below it.
    assert box.stand.height is not None
    assert box.stand.height + _PLACE[1] - 1.2 * 5 + 3 == pytest.approx(52.88, abs=0.01)
    high = replace(_BURMA, step=(1.0, 1.0, 1.0))
    game = _Game(replace(_AMMUNITION, geometry=high))
    game.emptied()
    assert game.shown(22.4).stand.height == 85.0


def test_supplies_over_the_network() -> None:
    async def exchange() -> None:
        world = replace(AFRICA1.world, things=(*AFRICA1.world.things, _GRENADES))
        async with hosting() as host:
            host.set_map(SETTINGS, replace(AFRICA1, world=world))
            host.set_items(_TABLE)
            client = ScriptedClient(host)
            await client.join()
            peer = host._peers[client.number]
            peer.items = {n: item for n, item in peer.items.items() if item in (29, 69, 114)}
            before = host.rounds.next_object
            writer = BitWriter()
            for value, width in ((13, 5), (client.number, 10), (11, 5), (95, 10), (0, 4), (0, 1)):
                writer.add(value, width)
            writer.add(24 | 19 << 5, 10)
            await client.say(writer.to_bytes())
            seen = messages.took_supplies(client.number, TakingSupplies(95, 0), before, 1)
            await client.until(lambda: seen in client.reliable)
            assert peer.items[before] == 54
            assert host.rounds.next_object == before + 1

            # The message about loading the gun, after which the magazine is gone.
            gun, helmet = peer.worn[IN_HANDS], peer.worn[ON_HEAD]
            peer.items[before] = 198
            for number in (0xFFFF, gun, helmet, before + 1, before):
                assert before in peer.items
                body = _loaded(client.number, number)
                client.sent += 1
                record = datagram.Record(2, 4, client.sent, body, client.other_round)
                await client.send(
                    datagram.encode_datagram(client.received, (record,), client.number)
                )
                await client.settle()
            assert before not in peer.items
            assert {gun, helmet} <= peer.items.keys()

    run_exchange(exchange)
