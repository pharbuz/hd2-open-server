"""The scripts of maps: which thing has which, and what this server reads out of them."""

from __future__ import annotations

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.scripts import (
    Answer,
    Approach,
    Call,
    Carried,
    Script,
    Step,
    Watch,
    calls_of,
    parse_script,
    without_comments,
)
from hd2server.session.maps import playable
from hd2server.session.world import Charge, ChargeState


def test_what_follows_the_end_of_a_thing() -> None:
    source = """
    FRAME gone; FRM_FindFrame(gone, "Place_01");
    OnDeath(){ block { SetActorState(gone, 3); if (x) { SetObjectiveStatus(2, 1); } } EndScript(); }
    SetObjectiveStatus(2, 0);
    """
    script = parse_script("tank", source)
    at_once = (
        Call("setactorstate", ("place_01", "3")),
        Call("if", ("x",)),
        Call("setobjectivestatus", ("2", "1")),
    )
    assert script.on_death == (Step(), Step(at_once), Step((Call("endscript", ()),)))
    assert script.changes_something and not script.watches


@pytest.mark.parametrize(
    ("condition", "state", "is_other"),
    [
        ("!_ACTOR_GetState(place)", 0, False),
        ("_ACTOR_GetState(place)", 0, True),
        ("_ACTOR_GetState(place) == 2", 2, False),
    ],
)
def test_what_waits_for_a_state(condition: str, state: int, is_other: bool) -> None:
    source = f'FRAME place; FRM_FindFrame(place, "P"); Whenever it ({condition}) {{ Act(1); }}'
    steps = (Step(), Step((Call("act", ("1",)),)))
    assert parse_script("a", source) == Script("a", None, (Watch("p", state, is_other, steps),))


def test_what_a_signal_causes() -> None:
    source = """
    FRAME other; FRM_FindFrame(other, "Tank_02");
    OnSignal(10){
      if(_LoadGameValue(1)){ goto END; }
      if(_ACTOR_GetState(other)) { goto END; }
      if(_LoadGameValue(7)){ SetObjectiveStatus(3, 1); }
      SetObjectiveStatus(1, 1);
    }
    SaveGameValue(1, 1);
    OnDeath(){ SaveGameValue(1, 0); FRM_GetMyFrame(this); SetActorState(this, 0); }
    Label END:
    """
    script = parse_script("tank", source)
    jump = (Step(), Step(ends=True), Step())
    (answer,) = script.answers
    assert answer == Answer(
        10,
        (
            Step(),
            *(Step(question=Call("_loadgamevalue", ("1",)), skip=3), *jump),
            *(Step(question=Call("_actor_getstate", ("tank_02",)), skip=3), *jump),
            Step(question=Call("_loadgamevalue", ("7",)), skip=3),
            *(Step(), Step((Call("setobjectivestatus", ("3", "1")),)), Step()),
            Step((Call("setobjectivestatus", ("1", "1")),)),
        ),
    )
    assert script.at_start == (Call("savegamevalue", ("1", "1")),)
    assert script.on_death is not None
    assert [*calls_of(script.on_death)][-1] == Call("setactorstate", ("tank", "0"))


def test_a_script_that_looks_for_an_item() -> None:
    source = """
    FRAME who;
    Whenever back ((_FrameInRange(who) < 30) AND (_LoadGameValue(10))){ SetObjectiveStatus(3, 1); }
    Whenever other ((_FrameInRange(nobody) < 5) AND (_LoadGameValue(1))){ SaveGameValue(2, 2); }
    Whenever has (_MP_IsItemInTeamInventory(1, 254, who))
    { SetObjectiveStatus(2, 1); }
    """
    assert parse_script("goal", source).carried == (
        Carried(1, 254, (Step(), Step((Call("setobjectivestatus", ("2", "1")),)))),
        Carried(1, 254, (Step(), Step((Call("setobjectivestatus", ("3", "1")),))), 30, 10),
    )


def test_what_is_not_understood_is_left_out() -> None:
    for source in (
        "Whenever it (!_ACTOR_GetState(unknown)) { SetObjectiveStatus(1, 1); }",
        without_comments("// OnDeath() { SetObjectiveStatus(1, 1); }\n/* OnDeath() {\n } */"),
    ):
        assert parse_script("a", source) == Script("a", None)
    assert not parse_script("a", "OnDeath() {").changes_something  # Without an end.


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("directory", "objectives", "laid", "fuses"),
    [
        ("czech1_obj", {1, 2}, 0, {15.0, 20.0}),
        ("arctic1_obj", {1, 2, 3, 4, 5}, 5, {0.0}),
        ("africa1_obj", {1, 2}, 0, {15.0}),  # The third one is a VIP.
        ("arctic3_obj", {2, 3, 4}, 0, {15.0}),  # The first one is a VIP.
        ("africa3_obj", {1, 2}, 0, {15.0, 20.0}),
        ("africa4_obj", {1, 2}, 0, {15.0}),
        ("burma1_obj", {1, 2, 3}, 0, set()),  # Documents.
        ("burma2_obj", {1, 2, 3}, 0, set()),  # Documents at a radio set.
        ("czech3_obj", {2}, 0, set()),  # A photograph; the first one is a VIP.
    ],
)
def test_real_maps(directory: str, objectives: set[int], laid: int, fuses: set[float]) -> None:
    with GameFiles(GAME_DIR) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    charges = [thing for thing in points.world.things if isinstance(thing, Charge)]
    assert points.objectives == objectives
    assert [charge.state for charge in charges].count(ChargeState.LAID) == laid
    assert {charge.fuse for charge in charges} == fuses


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_what_objectives_are_about_lies_as_recorded() -> None:
    """From rosters of the original server (2026-12-25); the last number is the tilt."""
    recorded = {
        "burma1_obj": [(0, 254, 8, 171, None)],
        "burma2_obj": [(0, 239, 19, 201, None), (1, 243, 20, 52, 173)],
    }
    with GameFiles(GAME_DIR) as files:
        for directory, expected in recorded.items():
            world = playable(load_objects(MapModels(files, directory)), directory).world
            assert [(o.number, o.item, o.object, o.yaw, o.pitch) for o in world.lying] == expected
            assert (world.weather is not None) == (directory == "burma1_obj")
            assert not world.sounds


def test_what_follows_when_something_comes_near() -> None:
    source = """
    FRAME car; FRM_FindFrame(car, "Tank");
    Whenever near (_FrameInRange(car) < 15) { Act(1); goto END; }
    Whenever other (_FrameInRange(unknown) < 5) { Act(2); }
    Whenever gone (!_ACTOR_GetState(car)) {
      if(_LoadGameValue(50) == 0) { SetObjectiveStatus(1, 2); }
      if(_LoadGameValue(51)) { goto END; }
      Delay(200); SetObjectiveStatus(3, 2);
    }
    """
    script = parse_script("place", source)
    act = Step((Call("act", ("1",)),))
    assert script.approaches == (Approach("tank", 15, (Step(), act, Step(ends=True))),)
    (watch,) = script.watches
    assert watch.steps == (
        Step(),
        Step(question=Call("_loadgamevalue", ("50",)), wanted=False, skip=3),
        *(Step(), Step((Call("setobjectivestatus", ("1", "2")),)), Step()),
        Step(question=Call("_loadgamevalue", ("51",)), skip=3),
        *(Step(), Step(ends=True), Step()),
        Step((Call("delay", ("200",)),)),
        Step((Call("setobjectivestatus", ("3", "2")),)),
    )
    assert script.uses == {"tank"}


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="no Sabre Squadron")
@pytest.mark.parametrize("directory", ["alps3_obj", "ardens1_obj"])
def test_maps_of_sabre_squadron_can_be_won(directory: str) -> None:
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    assert points.objectives == {1, 2, 3}


def test_unusual_conditions() -> None:
    source = """
    OnDeath(){
      if (!_LoadGameValue(3)) { Act(1); } else { Act(2); }
      if (!done) { Act(3) }
      if (done) Act(4);
      if (_LoadGameValue(3)) { Act(5); }
    }"""
    steps = parse_script("a", source).on_death
    assert steps is not None
    assert steps[1] == Step(question=Call("_loadgamevalue", ("3",)), wanted=False, skip=3)
    assert [c.arguments for c in calls_of(steps) if c.name == "act"] == [*zip("1345", strict=True)]
    assert steps[-4] == Step(question=Call("_loadgamevalue", ("3",)), skip=3)
