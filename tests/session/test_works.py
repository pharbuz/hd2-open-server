"""What takes a player some seconds; recorded on Brest of the original server on 2026-12-27."""

from __future__ import annotations

from dataclasses import replace
from time import monotonic

import pytest

from hd2server.bits import BitReader, BitWriter
from hd2server.session import explosions, messages, reports, works
from hd2server.session.loadout import parse_loadout
from hd2server.session.maps import AFRICA1
from hd2server.session.peer import Peer
from hd2server.session.world import World
from scripted_players import CHOICE
from stage import Stage

_PLIERS = 59


class _Later:
    """Stands for the event loop: what is to be done after some seconds."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.seconds: list[float] = []
        self._done: list[tuple[object, ...]] = []
        monkeypatch.setattr(works.asyncio, "get_running_loop", lambda: self)

    def call_later(self, seconds: float, *done: object) -> None:
        self.seconds.append(seconds)
        self._done.append(done)

    def pass_by(self) -> None:
        done, self._done = self._done, []
        for call, *arguments in done:
            assert callable(call)
            call(*arguments)


@pytest.fixture(name="later")
def _later(monkeypatch: pytest.MonkeyPatch) -> _Later:
    return _Later(monkeypatch)


def _stage() -> tuple[Stage, Peer]:
    stage = Stage(players=2)
    stage.set_points(replace(AFRICA1, world=World((), 200, wires=94)))
    player = stage.peers[0]
    player.items = {500: _PLIERS}
    stage.sent.clear()
    return stage, player


def _number(body: bytes, bits: int) -> int:
    return int.from_bytes(body, "little") & (1 << bits) - 1


def _list_of_things(stage: Stage) -> BitWriter:
    writer = BitWriter()
    stage.fight.ground.write(writer)
    return writer


def test_a_wire_is_cut_with_pliers(later: _Later) -> None:
    stage, player = _stage()
    own = stage.fight.works
    whole = _list_of_things(stage)
    own.cut_wire(player, 5)
    assert stage.sent == [messages.acted(0, reports.CUT_WIRE, 5, 0)]
    assert later.seconds == [3.9] and not own.cut
    later.pass_by()
    assert _number(stage.sent[1], 30) == _number(bytes.fromhex("8c02fee6"), 30)
    listed = _list_of_things(stage)
    assert listed.width == whole.width + 8
    # The end of its entry, the whole one of the next wire after it.
    recorded = "111111110" + "1100010110000000000000"
    start = 23 * 5 + 22
    entry = "".join(str(listed.value >> start + n & 1) for n in range(len(recorded)))
    assert entry == recorded
    own.clear()  # A new round.
    assert _list_of_things(stage).value == whole.value


def test_wires_that_have_fallen_in_the_roster(later: _Later) -> None:
    """Brest has 100 objects that can fall: 5, 60, 93 and 30 were cut in this order."""
    stage, player = _stage()
    for number in (5, 60, 93, 30, 5):  # The last one again; it has fallen already.
        stage.fight.works.cut_wire(player, number)
        later.pass_by()
    writer = BitWriter()
    World((), 200, falling=100, wires=94).write(writer, (), ground=stage.fight.ground)
    reader = BitReader(writer.to_bytes())
    fallen = [(reader.take(16), reader.take(8)) for _ in range(4)]
    assert fallen == [(103, 0x7F), (102, 0x7F), (101, 0x7F), (100, 0x7F)]
    assert reader.take(16) == 0xFFFF


def test_nobody_cuts_what_cannot_be_cut(later: _Later) -> None:
    stage, player = _stage()
    stage.fight.works.cut_wire(player, 94)
    player.items = {}
    stage.fight.works.cut_wire(player, 5)
    assert not stage.sent and not later.seconds


def _mine(stage: Stage, number: int = 94) -> None:
    mine = explosions.Mine(number, 1, 70, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), monotonic())
    stage.fight.things.mines.append((mine, stage.peers[1]))


def test_a_mine_is_made_harmless(later: _Later) -> None:
    stage, player = _stage()
    _mine(stage)
    before = dict(player.items)
    stage.fight.works.disarm(player, reports.Disarming(94, 2))
    later.pass_by()
    assert later.seconds == [4.0]
    assert stage.sent == [messages.acted(0, reports.DISARM, 94, 2), bytes.fromhex("0c2f9a")]
    assert not stage.fight.things.mines and player.items == before
    stage.fight.works.disarm(player, reports.Disarming(94, 2))  # As there, nobody is told of it.
    assert len(stage.sent) == 2


@pytest.mark.parametrize(
    "why", ["dead", "same start", "other work", "left", "gone off", "new round"]
)
def test_a_work_that_comes_to_nothing(later: _Later, why: str) -> None:
    stage, player = _stage()
    _mine(stage)
    own = stage.fight.works
    own.disarm(player, reports.Disarming(94, 2))
    if why == "dead":
        player.health = 0
    elif why == "same start":
        loadout = parse_loadout(CHOICE)
        assert loadout is not None
        player.begin_life(AFRICA1.spawns[0], player.position, loadout, 700)
    elif why == "other work":
        own.cut_wire(player, 5)
    elif why == "left":
        stage.fight.forget(player)
    elif why == "gone off":
        stage.fight.things.mines.clear()
    else:
        own.clear()
    later.pass_by()
    assert messages.mine_taken_away(94) not in stage.sent
    assert own.cut == ([5] if why == "other work" else [])


def test_requests_for_wires_and_mines() -> None:
    cut = messages.acted(1, 16, 46, 0)
    disarm = messages.acted(1, 2, 94, 2)
    assert reports.parse_reports(cut, 1) == (reports.CuttingWire(46),)
    assert reports.parse_reports(disarm, 1) == (reports.Disarming(94, 2),)
    assert not reports.parse_reports(messages.acted(1, 16, 46, 1), 1)
