"""The maps that the server plays, one after the other."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from random import randrange

from hd2server.gamefiles.default_map import AFRICA1 as DEFAULT_MAP
from hd2server.gamefiles.figures import Figures, load_figures
from hd2server.gamefiles.game_map import GameFiles, GameMap, MapModels, load_map
from hd2server.gamefiles.human_store import PATH as PEOPLE
from hd2server.gamefiles.human_store import read_people
from hd2server.gamefiles.items import ITEM_TABLE, Item, read_items
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.maplist import VIP, Map
from hd2server.gamefiles.sounds import SOUNDS, read_ranges
from hd2server.session.combat import HELMETS
from hd2server.session.host import GameSessionHost
from hd2server.session.maps import AFRICA1, SpawnPoints, playable
from hd2server.session.settings import USUAL_SETTINGS, Style, build_settings
from hd2server.session.soldiers import MEASURED, Soldier, from_people

_LOG = logging.getLogger(__name__)


def _is_default(game_map: Map) -> bool:
    return game_map.directory.lower() == DEFAULT_MAP.directory.lower()


def _numbers(game_map: Map) -> set[int]:
    """Return the objectives that something on the map has to make possible; a VIP is a player."""
    return {n for n, objective in enumerate(game_map.objectives, 1) if objective.type != VIP}


def _read_map(
    game_dir: Path | None, game_map: Map, *, sabre: bool = False
) -> tuple[SpawnPoints | None, GameMap | None]:
    """Return where players start and what stops shots on a map, from the operator's game copy.

    Without the files only the default map is playable, and there shots go through walls.
    """
    points, walls = AFRICA1 if _is_default(game_map) else None, None
    if game_dir is not None:
        extra = {"map": game_map.name}
        try:
            with GameFiles(game_dir, sabre=sabre) as files:
                models = MapModels(files, game_map.directory)
                try:
                    points = playable(load_objects(models), game_map.directory)
                    # A mission also has some that it only hides: status 4 of the first on Burgundy3.
                    missing = set() if points.posts else _numbers(game_map) - points.objectives
                    if missing:
                        points = None
                        raise ValueError(f"objectives not supported: {sorted(missing)}")
                except (OSError, ValueError) as error:
                    _LOG.warning("start positions not read", extra=extra | {"error": str(error)})
                walls = load_map(models)
        except (OSError, ValueError) as error:
            _LOG.warning("walls do not stop shots", extra=extra | {"error": str(error)})
        if walls is not None and walls.lost:
            _LOG.warning("part of the map was not found", extra=extra | {"triangles": walls.lost})
    return points, walls


def _read_items(game_dir: Path | None, *, sabre: bool = False) -> dict[int, Item]:
    """Return what the items are like; without the files nobody can take anything up."""
    if game_dir is not None:
        try:
            with GameFiles(game_dir, sabre=sabre) as files:
                return read_items(files.read(ITEM_TABLE), _read_shots(files))
        except (OSError, ValueError) as error:
            _LOG.warning("items not read: nothing can be taken up", extra={"error": str(error)})
    return {}


def _read_shots(files: GameFiles) -> tuple[float, ...]:
    """Return how far the shots are heard, by their place in the table of sounds."""
    try:
        return read_ranges(files.read(SOUNDS))
    except (OSError, ValueError) as error:
        _LOG.warning("sounds not read: no soldier hears shots", extra={"error": str(error)})
    return ()


def _read_people(game_dir: Path | None, *, sabre: bool = False) -> tuple[Soldier, ...]:
    """Return what the soldiers can do; without the files those of the game without Sabre Squadron."""
    if game_dir is not None:
        try:
            with GameFiles(game_dir, sabre=sabre) as files:
                return from_people(read_people(files.read(PEOPLE)))
        except (OSError, ValueError) as error:
            _LOG.warning("abilities of the soldiers not read", extra={"error": str(error)})
    return MEASURED


def _read_figures(
    game_dir: Path | None, items: Mapping[int, Item], *, sabre: bool = False
) -> Figures | None:
    """Return the shapes of soldiers; without the files cylinders stand for them."""
    if game_dir is not None:
        try:
            with GameFiles(game_dir, sabre=sabre) as files:
                return load_figures(files, items, HELMETS)
        except (OSError, ValueError) as error:
            _LOG.warning("soldiers not read: hits are less exact", extra={"error": str(error)})
    return None


class MapRotation:
    """The configured maps. The next one comes after some rounds or when the server is empty."""

    def __init__(
        self,
        maps: Sequence[Map] = (),
        round_limit: int | None = None,
        point_limit: int | None = None,
        game_dir: Path | None = None,
        round_count: int = 3,
        max_ping: int = 0,
        max_inactivity: int = 300,
        style: Style = Style.DEATHMATCH,
        *,
        sabre: bool = False,
        coop_lives: int | None = None,
        coop_difficulty: int | None = None,
    ) -> None:
        """Without limits or other rules those of the original server for the style count.

        ``sabre``: the maps may be those of Sabre Squadron, and its items count.
        """
        usual = USUAL_SETTINGS[style]
        settings = replace(
            usual,
            round_limit=usual.round_limit if round_limit is None else round_limit,
            point_limit=usual.point_limit if point_limit is None else point_limit,
            round_count=round_count,
            max_ping=max_ping,
            max_inactivity=max_inactivity,
            coop_lives=usual.coop_lives if coop_lives is None else coop_lives,
            coop_difficulty=usual.coop_difficulty if coop_difficulty is None else coop_difficulty,
        )
        if style is Style.COOPERATIVE:
            _LOG.warning(
                "the soldiers of the map shoot at the players from their place but do not move in a fight yet"
            )
        seed = randrange(1 << 32)
        self.style = style
        self._settings = settings
        self._game_dir, self.sabre = game_dir, sabre
        # Build all settings up front so a bad entry fails at startup.
        self._entries = [
            (game_map, build_settings(game_map, settings, seed, style))
            for game_map in maps or (DEFAULT_MAP,)
        ]
        self._items: dict[int, Item] | None = None
        self._index = 0
        self._read: dict[int, tuple[SpawnPoints | None, GameMap | None]] = {}
        self._next: asyncio.Future[int] | None = None
        self._closed = False
        if style.needs_its_maps:
            self._index = self._next_playable(-1)
            if self._index < 0:
                raise ValueError("no map that this server can play in this style")

    @property
    def map_name(self) -> str:
        return self._entries[self._index][0].name

    def _files(self, index: int) -> tuple[SpawnPoints | None, GameMap | None]:
        """Read a map, which takes one to three seconds, once."""
        if index not in self._read:
            self._read[index] = _read_map(self._game_dir, self._entries[index][0], sabre=self.sabre)
        return self._read[index]

    def _next_playable(self, present: int) -> int:
        """Read maps until one can be played; without any, stay on the present one."""
        for step in range(1, len(self._entries) + 1):
            if self._closed:
                break
            index = (present + step) % len(self._entries)
            if self._files(index)[0] is not None:
                return index
        return present

    def close(self) -> None:
        """Read no more maps in the background; the server stops."""
        self._closed = True

    def prepare(self) -> None:
        """Read the next map in the background, while the others play."""
        self._next = asyncio.get_running_loop().run_in_executor(
            None, self._next_playable, self._index
        )

    def choose(self, name: str | None) -> bool:
        """Read a map that is wanted next, or the usual next one; False if there is no such map."""
        names = [game_map.name.lower() for game_map, _ in self._entries]
        if name is None:
            return True
        if name.lower() not in names:
            return False
        # If it cannot be played, the one after it is.
        before = (names.index(name.lower()) - 1) % len(names)
        self._next = asyncio.get_running_loop().run_in_executor(None, self._next_playable, before)
        return True

    def apply(self, session: GameSessionHost) -> None:
        """Select the present map for the game session."""
        game_map, settings = self._entries[self._index]
        points, walls = self._files(self._index)
        if self._items is None:
            self._items = _read_items(self._game_dir, sabre=self.sabre)
            session.set_people(_read_people(self._game_dir, sabre=self.sabre))
            session.set_items(
                self._items, _read_figures(self._game_dir, self._items, sabre=self.sabre)
            )
        if session.rules is None:  # Later the administrator may have changed them.
            session.set_rules(self._settings)
        session.set_map(
            settings,
            points,
            walls,
            front_line=game_map.front_line,
            balanced=game_map.balanced,
            objectives=game_map.objectives,
        )
        if points is not None:
            _LOG.info(
                "map selected",
                extra={
                    "map": game_map.name,
                    "starts": len(points.spawns),
                    "walls": walls is not None,
                },
            )
        else:
            _LOG.warning(
                "map selected without known start positions: clients load it but cannot spawn",
                extra={"map": game_map.name},
            )

    def advance(self, session: GameSessionHost) -> None:
        """Go to the next map while nobody plays, even to one without start positions.

        A map that is not read yet is read here, and the server answers nobody for that time.
        """
        if len(self._entries) > 1:
            if self.style.needs_its_maps:
                self._index = self._next_playable(self._index)
            else:
                self._index = (self._index + 1) % len(self._entries)
            self.apply(session)
            self.prepare()

    def move_on(self, session: GameSessionHost) -> bool:
        """Take the players to the next map; False while its files are still being read."""
        if self._next is None:
            self.prepare()
        if self._next is None or not self._next.done():
            return False
        if error := self._next.exception():
            _LOG.error("next map not read", extra={"error": repr(error)})
        else:
            self._index = self._next.result()
        self.apply(session)
        self.prepare()
        return True
