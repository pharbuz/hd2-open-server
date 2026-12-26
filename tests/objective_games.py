"""A small game of the objectives style that several tests play."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest

from hd2server.gamefiles.game_map import Place
from hd2server.gamefiles.map_bombs import ANIMATION, MapBomb, Part
from hd2server.gamefiles.map_objects import Start, ZoneArea
from hd2server.gamefiles.maplist import Objective
from hd2server.gamefiles.script_language import read_code
from hd2server.session import charges, messages, reports, rounds
from hd2server.session import host as gs
from hd2server.session.loadout import _NAME_BIT, parse_loadout
from hd2server.session.maps import AFRICA1
from hd2server.session.messages import ALLIES, AXIS
from hd2server.session.occupation import Occupation
from hd2server.session.peer import Peer
from hd2server.session.settings import Style
from hd2server.session.snapshot import Vector
from hd2server.session.world import (
    FIRST_ENTITY,
    Charge,
    ChargeState,
    Zone,
)
from scripted_players import (
    CHOICE,
    SETTINGS,
    ScriptedClient,
    for_slot,
    hosting,
)

NO_TURN = (0.0, 0.0, 0.0, 1.0)


FAR = (500.0, 0.0, 500.0)


ZONE, CHARGE, TARGET = 200, 210, 211


CHARGE_ITEM = 60  # Something that the recorded equipment has.


def new_objective(value: int = 3, side: int = ALLIES) -> Objective:
    return Objective(None, 1, 2, value, None, side)


def new_area(objective: int | None, owner: int = AXIS, *, is_defended: bool = True) -> ZoneArea:
    place = Place((0.0, 0.0, 0.0), NO_TURN, (10.0, 10.0, 10.0))
    return ZoneArea("zone", 0, False, owner, 15, place, (), objective, is_defended)


def let_pass(host: gs.GameSessionHost, number: int) -> None:
    """Let the scripts go on for so many tenths of a second."""
    for _ in range(number):
        host._fight.scripts.go_through()


def new_peer(number: int, side: int, position: Vector = FAR) -> Peer:
    loadout = parse_loadout(CHOICE)
    assert loadout is not None
    peer = Peer(number, 1000 + number, b"Test", "127.0.0.1", 0.0, health=585, position=position)
    peer.loadout, peer.team = replace(loadout, side=side), side
    peer.has_soldier = True
    peer.spawn = messages.Spawn(0, 0, 0, 0)
    return peer


def choice_of(side: int, flags: int = 0) -> bytes:
    """The recorded equipment with the start zone that the player chose on the map."""
    loadout = parse_loadout(CHOICE)
    assert loadout is not None
    zone_bit = _NAME_BIT + 8 * (len(loadout.preset) + 1) + 1 + 8
    value = int.from_bytes(CHOICE, "little") & ~(4095 << zone_bit)
    return (value | (ZONE + side | flags << 10) << zone_bit).to_bytes(len(CHOICE), "little")


def start_of(side: int) -> Start:
    return Start((100.0, 0.0, 50.0 * side), 1.0 + side)


def with_scripts(points: gs.SpawnPoints, **scripts: str) -> gs.SpawnPoints:
    """Give the things of a map scripts; ``c`` is the charge, ``me`` the script's own thing."""
    begin = 'Block { Frame c, me; FRM_FindFrame(c, "charge"); FRM_GetMyFrame(me); }'
    return replace(
        points, programs={name: read_code(begin + text) for name, text in scripts.items()}
    )


def charge_map(charge: Charge) -> gs.SpawnPoints:
    """A charge beside something that is destroyed for the first objective."""
    zones = tuple(
        Zone(ZONE + side, side, replace(new_area(None, side), starts=(start_of(side),)))
        for side in (AXIS, ALLIES)
    )
    part = Part((Place((0, 0, 0), NO_TURN, (1, 1, 1)),), (-1, -1, -1), (1, 1, 1), in_metres=False)
    target = MapBomb(TARGET - FIRST_ENTITY, ANIMATION, (0.0, 0.0, 0.0), 500, 0, 0, (part,))
    things = (*AFRICA1.world.things, *zones, charge)
    # Taking the charge away is the second objective, if it is laid when the map begins.
    until_free = "Whenever free (_ACTOR_GetState(me) == 0) { SetObjectiveStatus(2, 1); }"
    scripts = {"charge": until_free} if charge.state is ChargeState.LAID else {}
    points = replace(
        AFRICA1,
        spawns=(),
        world=replace(AFRICA1.world, things=things, wires=2),
        bombs=(target,),
        entities={"charge": CHARGE, "target": TARGET},
    )
    return with_scripts(
        points, target="OnDeath() { SetActorState(c, 3); SetObjectiveStatus(1, 1); }", **scripts
    )


def new_charge(state: ChargeState = ChargeState.FREE) -> Charge:
    return Charge(CHARGE, (2.0, 0.0, 0.0), CHARGE_ITEM, 0.1, 8000, 15, state)


@asynccontextmanager
async def playing(
    monkeypatch: pytest.MonkeyPatch, charge: Charge
) -> AsyncIterator[tuple[gs.GameSessionHost, ScriptedClient, ScriptedClient]]:
    monkeypatch.setattr(charges, "_WORK_TIMES", {reports.LAY_CHARGE: 0.1, reports.DEFUSE: 0.1})
    monkeypatch.setattr("hd2server.session.objectives.CHECK_INTERVAL", 0.05)
    monkeypatch.setattr(Occupation, "pause", 0.2)
    monkeypatch.setattr(rounds, "_RESTART_WARM_UP", 0.2)
    async with hosting(style=Style.OBJECTIVES) as host:
        objectives = (new_objective(), new_objective())
        host.set_map(SETTINGS, charge_map(charge), objectives=objectives)
        players = []
        for name, side in (("Anna", ALLIES), ("Bert", AXIS)):
            client = ScriptedClient(host, name, 1001 + side)
            await client.load()
            await client.choose(side)
            await client.say(for_slot(choice_of(side), client.number))
            await client.until(lambda c=client: host._peers[c.number].in_game)  # type: ignore[misc]
            players.append(client)
        yield host, players[0], players[1]
