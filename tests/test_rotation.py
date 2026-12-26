"""The maps with something to do can be played, all of them."""

from __future__ import annotations

import pytest

from conftest import GAME_DIR
from hd2server import rotation
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.maplist import MAP_LIST, parse_map_list


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="no Sabre Squadron")
@pytest.mark.parametrize(("missions", "count"), [(True, 9), (False, 12)])
def test_no_map_with_objectives_is_refused(
    monkeypatch: pytest.MonkeyPatch, missions: bool, count: int
) -> None:
    """The list of the add-on has the maps of the base game too."""
    monkeypatch.setattr(rotation, "load_map", lambda models: None)  # Walls take long.
    with GameFiles(GAME_DIR, sabre=True) as files:
        every = parse_map_list(files.read(MAP_LIST).decode("cp1250")).maps()
        maps = [
            one
            for one in every
            if one.objectives and one.directory.lower().startswith("co_") == missions
        ]
    assert len(maps) == count
    read = {one.name: rotation._read_map(GAME_DIR, one, sabre=True)[0] for one in maps}
    assert [name for name, points in read.items() if points is None] == []
