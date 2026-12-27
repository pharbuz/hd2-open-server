"""The maps with something to do can be played, all of them."""

from __future__ import annotations

import pytest

from conftest import GAME_DIR
from hd2server import rotation
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.maplist import MAP_LIST, parse_map_list
from hd2server.gamefiles.sounds import SOUNDS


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


@pytest.mark.skipif(not (GAME_DIR / "Patch.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize("damaged", [b"", b"\x01", None])
def test_items_are_read_without_the_table_of_sounds(
    monkeypatch: pytest.MonkeyPatch, damaged: bytes | None
) -> None:
    read = GameFiles.read

    def without_sounds(files: GameFiles, name: str) -> bytes:
        if name != SOUNDS:
            return read(files, name)
        if damaged is None:
            raise FileNotFoundError(name)
        return damaged

    assert any(item.heard for item in rotation._read_items(GAME_DIR).values())
    monkeypatch.setattr(GameFiles, "read", without_sounds)
    items = rotation._read_items(GAME_DIR)
    assert items and not any(item.heard for item in items.values())
