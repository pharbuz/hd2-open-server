"""Standalone HD2 server entry point (``python -m hd2server.server``)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from ipaddress import IPv4Address
from math import isfinite
from pathlib import Path
from random import randrange

from hd2server import jsonlog
from hd2server.config.default_map import AFRICA1 as DEFAULT_MAP
from hd2server.config.maplist import Map, parse_map_list
from hd2server.game_map import GameFiles, GameMap, MapModels, load_map
from hd2server.map_objects import load_objects
from hd2server.net.gamesession import GameSessionHost
from hd2server.net.gamespy import ServerInfo
from hd2server.net.gamespy_master import (
    HEARTBEAT_INTERVAL,
    MASTER_ADDRESS,
    QUERY_PORT_OFFSET,
    GameSpyMaster,
)
from hd2server.net.host import DP8Host
from hd2server.net.maps import AFRICA1, SpawnPoints, playable
from hd2server.net.session_config import SessionSettings, build_settings

_STYLE = "deathmatch"  # Record 0 is decoded for this style only.
_MAX_ROUND_LIMIT = 1440
_MAX_POINT_LIMIT = 1000  # The score field holds up to 1023 here.
_MAX_ROUND_COUNT = 1000
_LOG = logging.getLogger("hd2server.server")  # Not __name__: this runs as __main__.


def _is_default(game_map: Map) -> bool:
    return game_map.directory.lower() == DEFAULT_MAP.directory.lower()


def _read_map(game_dir: Path | None, game_map: Map) -> tuple[SpawnPoints | None, GameMap | None]:
    """Return where players start and what stops shots on a map, from the operator's game copy.

    Without the files only the default map is playable, and there shots go through walls.
    """
    points, walls = AFRICA1 if _is_default(game_map) else None, None
    if game_dir is not None:
        extra = {"map": game_map.name}
        try:
            with GameFiles(game_dir) as files:
                models = MapModels(files, game_map.directory)
                try:
                    points = playable(load_objects(models), game_map.directory)
                except (OSError, ValueError) as error:
                    _LOG.warning("start positions not read", extra=extra | {"error": str(error)})
                walls = load_map(models)
        except (OSError, ValueError) as error:
            _LOG.warning("walls do not stop shots", extra=extra | {"error": str(error)})
        if walls is not None and walls.lost:
            _LOG.warning("part of the map was not found", extra=extra | {"triangles": walls.lost})
    return points, walls


class MapRotation:
    """The configured maps. The next one comes after some rounds or when the server is empty."""

    def __init__(
        self,
        maps: Sequence[Map] = (),
        round_limit: int = 0,
        point_limit: int = 20,
        game_dir: Path | None = None,
        round_count: int = 3,
    ) -> None:
        settings = SessionSettings(
            round_limit=round_limit, point_limit=point_limit, round_count=round_count
        )
        seed = randrange(1 << 32)
        self._round_limit = round_limit
        self._point_limit = point_limit
        self._game_dir = game_dir
        self._round_count = round_count
        # Build all settings up front so a bad entry fails at startup.
        self._entries = [
            (game_map, build_settings(game_map, settings, seed))
            for game_map in maps or (DEFAULT_MAP,)
        ]
        self._index = 0
        self._read: dict[int, tuple[SpawnPoints | None, GameMap | None]] = {}
        self._next: asyncio.Future[int] | None = None
        self._closed = False

    @property
    def map_name(self) -> str:
        return self._entries[self._index][0].name

    def _files(self, index: int) -> tuple[SpawnPoints | None, GameMap | None]:
        """Read a map, which takes one to three seconds, once."""
        if index not in self._read:
            self._read[index] = _read_map(self._game_dir, self._entries[index][0])
        return self._read[index]

    def _next_playable(self, present: int) -> int:
        """Read maps until one can be played; without any, stay on the present one."""
        for step in range(1, len(self._entries)):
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

    def apply(self, session: GameSessionHost) -> None:
        """Select the present map for the game session."""
        game_map, settings = self._entries[self._index]
        points, walls = self._files(self._index)
        session.set_map(
            settings, points, self._round_limit, self._point_limit, walls, self._round_count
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


def _positive_seconds(value: str) -> float:
    seconds = float(value)
    if not isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("must be a positive number of seconds")
    return seconds


def _minutes(value: str) -> int:
    minutes = int(value)
    if not 0 <= minutes <= _MAX_ROUND_LIMIT:
        raise argparse.ArgumentTypeError(f"must be 0-{_MAX_ROUND_LIMIT} minutes")
    return minutes


def _points(value: str) -> int:
    points = int(value)
    if not 0 <= points <= _MAX_POINT_LIMIT:
        raise argparse.ArgumentTypeError(f"must be 0-{_MAX_POINT_LIMIT} points")
    return points


def _rounds(value: str) -> int:
    rounds = int(value)
    if not 0 <= rounds <= _MAX_ROUND_COUNT:
        raise argparse.ArgumentTypeError(f"must be 0-{_MAX_ROUND_COUNT} rounds")
    return rounds


def _session_name(value: str) -> str:
    if not value.strip() or not value.isprintable():
        raise argparse.ArgumentTypeError("must be non-empty printable text")
    return value


def _master(value: str) -> tuple[str, int] | None:
    if value == "none":
        return None
    address, _, port = value.rpartition(":")
    try:
        result = str(IPv4Address(address)), int(port)
    except ValueError:
        result = "", 0
    if not 1 <= result[1] <= 65535:
        raise argparse.ArgumentTypeError("must be IPV4:PORT or 'none'")
    return result


def _load_maps(path: Path, names: Sequence[str]) -> list[Map]:
    """Return the named deathmatch maps, or all of them, from ``mpmaplist.txt``."""
    try:
        styles = parse_map_list(path).styles
    except (OSError, ValueError, ET.ParseError) as error:
        raise ValueError(f"cannot read map list {path}: {error}") from error
    available = [game_map for style in styles if style.type == _STYLE for game_map in style.maps]
    if not available:
        raise ValueError(f"map list {path} has no {_STYLE} maps")
    if not names:
        return available
    by_name = {key.lower(): m for m in available for key in (m.name, m.directory)}
    missing = [name for name in names if name.lower() not in by_name]
    if missing:
        known = ", ".join(m.name for m in available)
        raise ValueError(f"unknown {_STYLE} map(s): {', '.join(missing)} (available: {known})")
    return [by_name[name.lower()] for name in names]


def _parse_args(argv: Sequence[str] | None = None) -> tuple[argparse.Namespace, MapRotation]:
    parser = argparse.ArgumentParser(description="HD2 DirectPlay 8 host server")
    parser.add_argument(
        "--host", default="0.0.0.0", help="IP to bind (set to the LAN IP on multi-homed hosts)"
    )
    parser.add_argument("--port", type=int, default=31567, help="UDP DP8 port (default 31567)")
    parser.add_argument("--name", type=_session_name, default="testgame", help="Session name")
    parser.add_argument(
        "--map-list", type=Path, help="mpmaplist.txt of your game copy; enables other maps"
    )
    parser.add_argument(
        "--game-dir",
        type=Path,
        help="Folder of your game copy, only read; makes all deathmatch maps playable and lets "
        "walls stop shots",
    )
    parser.add_argument(
        "--map",
        action="append",
        default=[],
        dest="maps",
        help="Deathmatch map from --map-list; repeat for a rotation (default: all)",
    )
    parser.add_argument(
        "--round-limit",
        type=_minutes,
        default=0,
        help="Round length in minutes; 0 (default) means no limit",
    )
    parser.add_argument(
        "--point-limit",
        type=_points,
        default=20,
        help="Points of one player that end the round (default 20); 0 means no limit",
    )
    parser.add_argument(
        "--round-count",
        type=_rounds,
        default=3,
        help="Rounds on a map before the next one (default 3); 0 means no limit",
    )
    parser.add_argument(
        "--master",
        type=_master,
        default=MASTER_ADDRESS,
        help="GameSpy master as IPV4:PORT, or 'none' to stay unlisted",
    )
    parser.add_argument(
        "--keepalive",
        type=_positive_seconds,
        default=3.0,
        help="KeepAlive interval in seconds (default 3.0)",
    )
    parser.add_argument(
        "--heartbeat-interval",
        type=_positive_seconds,
        default=HEARTBEAT_INTERVAL,
        help="GameSpy heartbeat interval in seconds (default 60)",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535 - QUERY_PORT_OFFSET:
        parser.error(f"--port must be 1–{65535 - QUERY_PORT_OFFSET} (QR2 uses base + 3)")
    if args.map_list is None and [name.lower() for name in args.maps] not in (
        [],
        [DEFAULT_MAP.name.lower()],
    ):
        parser.error(f"--map-list is required for maps other than {DEFAULT_MAP.name}")
    if args.game_dir is not None and not args.game_dir.is_dir():
        parser.error(f"--game-dir: no such folder: {args.game_dir}")
    try:
        maps = _load_maps(args.map_list, args.maps) if args.map_list is not None else []
        rotation = MapRotation(
            maps, args.round_limit, args.point_limit, args.game_dir, args.round_count
        )
    except ValueError as error:
        parser.error(str(error))
    return args, rotation


def _stop_on_signals(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stop.set)
        except NotImplementedError, RuntimeError, ValueError:
            # Windows event loops: Ctrl+C still cancels the main task through asyncio.run.
            return


async def _run(
    host: DP8Host,
    session: GameSessionHost,
    session_name: str,
    *,
    rotation: MapRotation | None = None,
    master_address: tuple[str, int] | None = MASTER_ADDRESS,
    heartbeat_interval: float = HEARTBEAT_INTERVAL,
) -> None:
    rotation = rotation or MapRotation()
    master: GameSpyMaster | None = None
    stop = asyncio.Event()
    _stop_on_signals(stop)
    try:
        rotation.apply(session)
        host.admit = session.admit
        host.release = session.release
        session.on_dropped = host.drop
        host.capacity = session.capacity
        host.map_name = rotation.map_name
        await host.start()
        await session.start()
        ip, port = host.address[:2]
        info = ServerInfo(
            hostname=session_name,
            host_port=port,
            mapname=rotation.map_name,
            maxplayers=session.capacity,
        )

        played = False

        def show_map() -> None:
            info.mapname = host.map_name = rotation.map_name
            info.maxplayers = host.capacity = session.capacity

        def map_over() -> None:
            if rotation.move_on(session):
                show_map()

        def peers_changed() -> None:
            nonlocal played
            info.numplayers = session.player_count
            played = played or info.numplayers > 0
            if played and session.peer_count == 0:
                played = False
                rotation.advance(session)
                show_map()

        session.on_peers_changed = peers_changed
        session.on_map_over = map_over
        rotation.prepare()
        master = GameSpyMaster(
            ip, info, master_address=master_address, heartbeat_interval=heartbeat_interval
        )
        await master.start()
        _LOG.info(
            "listening",
            extra={
                "address": ip,
                "dp8_port": port,
                "session_port": session.address[1],
                "query_port": port + QUERY_PORT_OFFSET,
                "session_name": session_name,
                "master": master_address,
            },
        )
        await stop.wait()
    finally:
        try:
            if master is not None:
                master.close()
        finally:
            rotation.close()
            host.close()
            session.close()
            _LOG.info("stopped")


def main(argv: Sequence[str] | None = None) -> int:
    jsonlog.configure()
    args, rotation = _parse_args(argv)
    host = DP8Host(args.host, args.port, session_name=args.name, keepalive_interval=args.keepalive)
    session = GameSessionHost(args.host, args.port + 1)
    try:
        asyncio.run(
            _run(
                host,
                session,
                args.name,
                rotation=rotation,
                master_address=args.master,
                heartbeat_interval=args.heartbeat_interval,
            )
        )
    except KeyboardInterrupt:
        pass
    except OSError as error:
        _LOG.error(
            "cannot start",
            extra={"host": args.host, "port": args.port, "error": str(error)},
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
