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

from hd2server import jsonlog
from hd2server.directplay.host import BASE_GAME, SABRE_SQUADRON, DP8Host
from hd2server.gamefiles.default_map import AFRICA1 as DEFAULT_MAP
from hd2server.gamefiles.game_map import GameFiles
from hd2server.gamefiles.maplist import MAP_LIST, Map, parse_map_list
from hd2server.gamespy.admission import ADMISSION_PORT_OFFSET, Admission
from hd2server.gamespy.master import (
    HEARTBEAT_INTERVAL,
    MASTER_ADDRESS,
    QUERY_PORT_OFFSET,
    GameSpyMaster,
)
from hd2server.gamespy.query import PlayerInfo, ServerInfo, Status
from hd2server.rotation import MapRotation
from hd2server.session.host import GameSessionHost
from hd2server.session.settings import Style

_MAX_ROUND_LIMIT = 1440
_MAX_POINT_LIMIT = 1000  # The score field holds up to 1023 here.
_MAX_ROUND_COUNT = 1000
_MAX_LIVES = 99  # As in the original
_MIN_PASSWORD, _MAX_PASSWORD = 6, 32  # Local policy; the client can send 127.
_LOG = logging.getLogger("hd2server.server")  # Not __name__: this runs as __main__.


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


def _lives(value: str) -> int:
    lives = int(value)
    if not -1 <= lives <= _MAX_LIVES:
        raise argparse.ArgumentTypeError(f"must be between -1 and {_MAX_LIVES}")
    return lives


def _rounds(value: str) -> int:
    rounds = int(value)
    if not 0 <= rounds <= _MAX_ROUND_COUNT:
        raise argparse.ArgumentTypeError(f"must be 0-{_MAX_ROUND_COUNT} rounds")
    return rounds


def _setting(value: str) -> int:
    number = int(value)
    if not 0 <= number <= 0xFFFF:  # The clients are told in 16 bits.
        raise argparse.ArgumentTypeError("must be 0-65535")
    return number


def _session_name(value: str) -> str:
    if not value.strip() or not value.isprintable():
        raise argparse.ArgumentTypeError("must be non-empty printable text")
    return value


def _password(value: str) -> bytes:
    """The client takes a word that begins with a digit for a number and sends no such password."""
    if (
        not _MIN_PASSWORD <= len(value) <= _MAX_PASSWORD
        or not value.isascii()
        or not value.isprintable()
    ):
        raise argparse.ArgumentTypeError(
            f"must be {_MIN_PASSWORD}-{_MAX_PASSWORD} printable ASCII characters"
        )
    if value[0] in "0123456789->" or " " in value or '"' in value:
        raise argparse.ArgumentTypeError("must be one word that begins with a letter")
    return value.encode()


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


def _sabre_map_list(game_dir: Path) -> str:
    """Return the map list of Sabre Squadron, which only its archive holds."""
    with GameFiles(game_dir, sabre=True) as files:
        return files.read(MAP_LIST).decode("latin-1")


def _load_maps(path: Path, names: Sequence[str], style: str, *, sabre: bool = False) -> list[Map]:
    """Return the named maps of a style, or all of them, from ``mpmaplist.txt``.

    With ``sabre`` the path is that of the game copy.
    """
    try:
        styles = parse_map_list(_sabre_map_list(path) if sabre else path).styles
    except (OSError, ValueError, ET.ParseError) as error:
        raise ValueError(f"cannot read map list {path}: {error}") from error
    available = [game_map for known in styles if known.type == style for game_map in known.maps]
    if not available:
        raise ValueError(f"map list {path} has no {style} maps")
    if not names:
        return available
    by_name = {key.lower(): m for m in available for key in (m.name, m.directory)}
    missing = [name for name in names if name.lower() not in by_name]
    if missing:
        known = ", ".join(m.name for m in available)
        raise ValueError(f"unknown {style} map(s): {', '.join(missing)} (available: {known})")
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
        help="Folder of your game copy, only read; makes all maps playable and lets "
        "walls stop shots",
    )
    parser.add_argument(
        "--sabre-squadron",
        action="store_true",
        help="Play with the map list, maps and items of Sabre Squadron from --game-dir; the "
        "players need it too",
    )
    parser.add_argument(
        "--map",
        action="append",
        default=[],
        dest="maps",
        help="Map of the style from --map-list; repeat for a rotation (default: all)",
    )
    parser.add_argument(
        "--style",
        choices=[style.name.lower() for style in Style],
        default=Style.DEATHMATCH.name.lower(),
        help="What the players fight for (default deathmatch); the others need --map-list and "
        "--game-dir, cooperative also --sabre-squadron. In a cooperative game the enemies walk "
        "around, see and hear the players and fight them, but do not drive, use mounted weapons or give up yet",
    )
    parser.add_argument(
        "--coop-lives",
        type=_lives,
        help="Lives that all players of a cooperative game have together, besides the first one of "
        "each (default 30); -1 means no limit",
    )
    parser.add_argument(
        "--coop-difficulty",
        type=int,
        choices=range(1, 5),
        help="Difficulty of a cooperative game (default 3)",
    )
    parser.add_argument(
        "--round-limit",
        type=_minutes,
        help="Round length in minutes (default 0, in an occupation 30, with objectives 5); 0 means no limit",
    )
    parser.add_argument(
        "--point-limit",
        type=_points,
        help="Points of one player that end the round (default 20), in an occupation those of a "
        "side for its zones (default 0); 0 means no limit",
    )
    parser.add_argument(
        "--round-count",
        type=_rounds,
        default=3,
        help="Rounds on a map before the next one (default 3); 0 means no limit",
    )
    parser.add_argument(
        "--max-ping",
        type=_setting,
        default=0,
        help="Milliseconds of ping above which players have to leave; 0 (default) means no limit",
    )
    parser.add_argument(
        "--max-inactivity",
        type=_setting,
        default=300,
        help="Seconds without moving after which players have to leave (default 300); 0 means never",
    )
    parser.add_argument(
        "--admin-password",
        type=_password,
        default=b"",
        help="Lets a player who types adminlogin PASSWORD in the game's console use svcmd with "
        "kickplayer, restart, nextmap and asay (default: nobody)",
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
    if args.sabre_squadron and (args.game_dir is None or args.map_list is not None):
        parser.error("--sabre-squadron needs --game-dir and brings its own map list")
    map_list = args.game_dir if args.sabre_squadron else args.map_list
    if map_list is None and [name.lower() for name in args.maps] not in (
        [],
        [DEFAULT_MAP.name.lower()],
    ):
        parser.error(f"--map-list is required for maps other than {DEFAULT_MAP.name}")
    if args.game_dir is not None and not args.game_dir.is_dir():
        parser.error(f"--game-dir: no such folder: {args.game_dir}")
    style = Style[args.style.upper()]
    if style is not Style.DEATHMATCH and None in (map_list, args.game_dir):
        parser.error(f"--style {args.style} needs --map-list and --game-dir")
    if style is Style.COOPERATIVE and not args.sabre_squadron:
        parser.error(f"--style {args.style} needs --sabre-squadron")
    try:
        maps = (
            _load_maps(map_list, args.maps, style.map_type, sabre=args.sabre_squadron)
            if map_list is not None
            else []
        )
        rotation = MapRotation(
            maps,
            args.round_limit,
            args.point_limit,
            args.game_dir,
            args.round_count,
            args.max_ping,
            args.max_inactivity,
            style,
            sabre=args.sabre_squadron,
            coop_lives=args.coop_lives,
            coop_difficulty=args.coop_difficulty,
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


def _status(session: GameSessionHost) -> Status:
    """Tell the server browser who plays and how the sides stand."""
    return Status(
        [
            PlayerInfo(
                peer.name,
                peer.score.points,
                peer.score.deaths,
                peer.score.ping,
                peer.last_uniform,
            )
            for peer in session.players
        ],
        session.zone_points or (0,),
    )


async def _run(
    host: DP8Host,
    session: GameSessionHost,
    session_name: str,
    *,
    rotation: MapRotation | None = None,
    master_address: tuple[str, int] | None = MASTER_ADDRESS,
    heartbeat_interval: float = HEARTBEAT_INTERVAL,
    admin_password: bytes = b"",
) -> None:
    rotation = rotation or MapRotation()
    master: GameSpyMaster | None = None
    admission: Admission | None = None
    stop = asyncio.Event()
    _stop_on_signals(stop)
    try:
        rotation.apply(session)
        host.admit = session.admit
        host.release = session.release
        session.on_dropped = host.drop
        host.capacity = session.capacity
        host.map_name = rotation.map_name
        host.style = rotation.style
        host.edition = SABRE_SQUADRON if rotation.sabre else BASE_GAME
        await host.start()
        await session.start()
        ip, port = host.address[:2]
        info = ServerInfo(
            hostname=session_name,
            host_port=port,
            mapname=rotation.map_name,
            maxplayers=session.capacity,
            gametype=rotation.style.name.capitalize(),
            expansion=host.edition,
            status=lambda: _status(session),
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
        session.rounds.on_map_over = map_over
        session.administration.password = admin_password
        session.administration.choose_map = rotation.choose
        rotation.prepare()
        master = GameSpyMaster(
            ip, info, master_address=master_address, heartbeat_interval=heartbeat_interval
        )
        if master_address is not None:  # The original has this port only then, too.
            admission = Admission(ip, port + ADMISSION_PORT_OFFSET)
            await admission.start()
        await master.start()  # Last, because it announces the server.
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
            if admission is not None:
                admission.close()
            rotation.close()
            host.close()
            session.close()
            _LOG.info("stopped")


def main(argv: Sequence[str] | None = None) -> int:
    jsonlog.configure()
    args, rotation = _parse_args(argv)
    host = DP8Host(args.host, args.port, session_name=args.name, keepalive_interval=args.keepalive)
    session = GameSessionHost(args.host, args.port + 1, style=rotation.style)
    try:
        asyncio.run(
            _run(
                host,
                session,
                args.name,
                rotation=rotation,
                master_address=args.master,
                heartbeat_interval=args.heartbeat_interval,
                admin_password=args.admin_password,
            )
        )
    except KeyboardInterrupt:
        pass
    except OSError as error:
        _LOG.error(
            "cannot start",
            extra={
                "host": args.host,
                "ports": f"{args.port} to {args.port + QUERY_PORT_OFFSET}",
                "error": str(error),
            },
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
