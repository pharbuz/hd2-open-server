"""The scripts of maps: what they call, and what the maps need."""

from __future__ import annotations

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.script_language import read_code
from hd2server.gamefiles.scripts import without_comments
from hd2server.session.maps import playable
from hd2server.session.world import Charge, ChargeState


def test_comments_are_left_out() -> None:
    source = "// OnDeath() { Act(1); }\nAct(2);/* OnDeath() {\n } */"
    assert without_comments(source) == "\nAct(2);"


def test_everything_that_is_called() -> None:
    source = """
    OnDeath() { if (!_LoadGameValue(3)) { SetObjectiveStatus(1, 1); } }
    Whenever it ((_FrameInRange(a) < 5) AND (_LoadGameValue(4))) { b = _RandomInt(_LoadGameValue(5)); }
    """
    assert [call.name for call in read_code(source).calls()] == [
        *("_loadgamevalue", "setobjectivestatus", "_randomint", "_loadgamevalue"),
        *("_frameinrange", "_loadgamevalue"),
    ]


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


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="no Sabre Squadron")
@pytest.mark.parametrize("directory", ["alps3_obj", "ardens1_obj"])
def test_maps_of_sabre_squadron_can_be_won(directory: str) -> None:
    with GameFiles(GAME_DIR, sabre=True) as files:
        points = playable(load_objects(MapModels(files, directory)), directory)
    assert points.objectives == {1, 2, 3}
