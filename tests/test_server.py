"""Server entry point: configuration, rotation, logging and shutdown."""

from __future__ import annotations

import asyncio
import json
import signal
import socket
import subprocess
import sys
from collections.abc import Callable
from contextlib import nullcontext, suppress
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import GAME_DIR
from hd2server import rotation as rotation_module
from hd2server.directplay.host import DP8Host
from hd2server.gamefiles.default_map import AFRICA1 as DEFAULT_MAP
from hd2server.gamefiles.game_map import GameMap
from hd2server.gamefiles.map_objects import MapObjects
from hd2server.gamefiles.maplist import Map, Objective
from hd2server.gamespy.query import QUERY_PACKET
from hd2server.rotation import MapRotation
from hd2server.server import _load_maps, _parse_args, _run
from hd2server.session import datagram, messages, rounds
from hd2server.session import host as gs
from hd2server.session.maps import AFRICA1, SpawnPoints
from hd2server.session.messages import settings
from hd2server.session.settings import SessionSettings, Style, build_settings

MAP_LIST = """<MAP_LIST>
<GAMESTYLE type="deathmatch">
<MAP name="Africa1" dir="Africa1_mp"><ALLOWEDPRESETS>"A"</ALLOWEDPRESETS></MAP>
<MAP name="Normandy" dir="Normandy_mp"><ALLOWEDPRESETS>"A"</ALLOWEDPRESETS></MAP>
</GAMESTYLE>
<GAMESTYLE type="teamplay"><MAP name="Alps1" dir="Alps1_mp_zone"/></GAMESTYLE>
</MAP_LIST>"""


@pytest.fixture
def map_list(tmp_path: Path) -> Path:
    path = tmp_path / "mpmaplist.txt"
    path.write_text(MAP_LIST, encoding="utf-8")
    return path


def _free_port() -> int:
    for _ in range(20):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as base:
            base.bind(("127.0.0.1", 0))
            port: int = base.getsockname()[1]
            if port > 65532:
                continue
            try:
                for offset in (1, 3):
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as extra:
                        extra.bind(("127.0.0.1", port + offset))
            except OSError:
                continue
            return port
    pytest.fail("no free UDP port range")


@pytest.mark.parametrize(
    "argv",
    [
        ["--port", "0"],
        ["--port", "65533"],
        ["--port", "x"],
        ["--name", ""],
        ["--name", "a\0b"],
        ["--keepalive", "0"],
        ["--keepalive", "nan"],
        ["--heartbeat-interval", "-1"],
        ["--round-limit", "-1"],
        ["--round-limit", "1441"],
        ["--round-limit", "x"],
        ["--point-limit", "-1"],
        ["--round-count", "-1"],
        ["--round-count", "1001"],
        ["--round-count", "x"],
        ["--game-dir", "no/such/folder"],
        ["--point-limit", "1001"],
        ["--point-limit", "x"],
        ["--master", "example.com:27900"],
        ["--master", "127.0.0.1"],
        ["--master", "127.0.0.1:0"],
        ["--map", "Normandy"],
        ["--map-list", "/nonexistent/mpmaplist.txt"],
        ["--max-ping", "-1"],
        ["--max-inactivity", "65536"],
        ["--admin-password", "short"],
        ["--admin-password", "1st-word"],  # The client takes it for a number.
        ["--admin-password", "two words"],
        ["--admin-password", "a" * 33],
        ["--unknown"],
    ],
)
def test_invalid_arguments_are_rejected(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        _parse_args(argv)
    assert caught.value.code == 2


@pytest.fixture
def _all_playable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let every map be one that the server can play, without its files."""
    monkeypatch.setattr(rotation_module, "_read_map", lambda *_, **__: (AFRICA1, None))


def test_map_that_cannot_be_played_is_refused(
    map_list: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Players would load it and could not start."""
    listed = ["--map-list", str(map_list), "--map", "Normandy"]
    with pytest.raises(SystemExit):
        _parse_args(listed)
    assert "is read from --game-dir" in capsys.readouterr().err
    # Among others it is left out, and the log says so.
    caplog.clear()
    assert _parse_args([*listed, "--map", "Africa1"])[1].map_name == "Africa1"
    assert [record.message for record in caplog.records] == [
        "map left out: what is on it is read from --game-dir"
    ]


@pytest.mark.usefixtures("_all_playable")
def test_valid_arguments(map_list: Path) -> None:
    assert _parse_args([])[1].map_name == "Africa1"
    assert _parse_args(["--master", "none"])[0].master is None
    assert _parse_args(["--master", "127.0.0.1:27900"])[0].master == ("127.0.0.1", 27900)
    assert _parse_args(["--map-list", str(map_list), "--map", "normandy_MP"])[1].map_name == (
        "Normandy"
    )


def test_sabre_squadron_needs_a_game_copy_that_has_it(tmp_path: Path, map_list: Path) -> None:
    sabre = "--sabre-squadron"
    for argv in (
        [sabre],
        [sabre, "--game-dir", str(tmp_path), "--map-list", str(map_list)],
        [sabre, "--game-dir", str(tmp_path)],  # Without the archive.
    ):
        with pytest.raises(SystemExit):
            _parse_args(argv)


@pytest.mark.skipif(not (GAME_DIR / "SabreSquadron.dta").exists(), reason="no Sabre Squadron")
def test_the_maps_of_sabre_squadron_come_from_its_archive() -> None:
    argv = ["--sabre-squadron", "--game-dir", str(GAME_DIR), "--map", "Libya1"]
    rotation = _parse_args(argv)[1]
    assert rotation.sabre and rotation.map_name == "Libya1"


def test_a_chosen_first_map_is_read_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    read = []

    def note(game_dir: Path | None, game_map: Map, *, sabre: bool) -> tuple[SpawnPoints, None]:
        read.append(game_map.name)
        return AFRICA1, None

    monkeypatch.setattr(rotation_module, "_read_map", note)
    rotation = MapRotation([_with_objectives(name) for name in ("One", "Two")])

    async def exercise() -> None:
        assert rotation.choose("one") and rotation._next is not None
        await rotation._next

    asyncio.run(exercise())
    assert read[-1] == "One"


def test_round_limit_reaches_the_settings(map_list: Path) -> None:
    for extra in ([], ["--map-list", str(map_list)]):
        session = gs.GameSessionHost()
        _parse_args(["--round-limit", "20", *extra])[1].apply(session)
        assert session.rounds.minutes == 20
        assert session.rounds.points == 20  # The default.
        assert session._map_settings.to_bytes()[18:20] == b"\x14\0"
    assert SessionSettings().round_limit == 0


@pytest.mark.usefixtures("_all_playable")
def test_style_brings_its_maps_and_limits(tmp_path: Path) -> None:
    listing = tmp_path / "maps.txt"
    listing.write_text(
        '<MAP_LIST><GAMESTYLE type="teamplay"><MAP name="Alps1" dir="Alps1_mp_zone" '
        'mode="FRONTLINE"><ALLOWEDPRESETS>"A"</ALLOWEDPRESETS></MAP></GAMESTYLE></MAP_LIST>',
        encoding="utf-8",
    )
    common = ["--style", "occupation", "--map-list", str(listing)]
    with pytest.raises(SystemExit):
        _parse_args(common)  # The zones are in the files of the map.
    for extra, limits in (([], (30, 0)), (["--round-limit", "0", "--point-limit", "9"], (0, 9))):
        session = gs.GameSessionHost()
        _, rotation = _parse_args([*common, "--game-dir", str(tmp_path), *extra])
        rotation.apply(session)
        assert (rotation.map_name, rotation.style) == ("Alps1", Style.OCCUPATION)
        assert (session.rounds.minutes, session.rounds.points) == limits
        assert session._map_settings.to_bytes()[13] == 1
        assert session._occupation._front_line


def test_the_shares_of_the_map_reach_the_session() -> None:
    game_map = replace(DEFAULT_MAP, balanced=(60, 40))
    session = gs.GameSessionHost()
    MapRotation((game_map,)).apply(session)
    assert (session._sides._first, session._sides._second) == (60, 40)


def _with_objectives(name: str, **changes: object) -> Map:
    objective = Objective(None, 1, 2, 3, None, messages.ALLIES)
    changed = replace(objective, **changes)  # type: ignore[arg-type]
    return replace(DEFAULT_MAP, name=name, objectives=(changed,))


def test_objectives_style_plays_only_maps_that_can_be_won(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def read(
        game_dir: Path | None, game_map: Map, *, sabre: bool
    ) -> tuple[SpawnPoints | None, GameMap | None]:
        return (None if game_map.name == "Papers" else AFRICA1), None

    monkeypatch.setattr(rotation_module, "_read_map", read)
    papers, good, other = (_with_objectives(name) for name in ("Papers", "Good", "Other"))
    rotation = MapRotation((papers, good, other), style=Style.OBJECTIVES)

    async def exercise() -> list[str]:
        session = gs.GameSessionHost(style=Style.OBJECTIVES)
        names = [rotation.map_name]
        for _ in range(2):
            rotation.advance(session)
            names.append(rotation.map_name)
        return names

    assert asyncio.run(exercise()) == ["Good", "Other", "Good"]
    with pytest.raises(ValueError, match="no map that this server can play"):
        MapRotation((papers,), style=Style.OBJECTIVES)


def test_a_map_with_an_objective_out_of_reach_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(rotation_module, "GameFiles", lambda path, sabre: nullcontext())
    monkeypatch.setattr(rotation_module, "MapModels", lambda files, directory: directory)
    monkeypatch.setattr(rotation_module, "load_objects", lambda models: None)
    monkeypatch.setattr(rotation_module, "playable", lambda objects, directory: AFRICA1)
    monkeypatch.setattr(rotation_module, "load_map", lambda models: None)
    points, _ = rotation_module._read_map(tmp_path, _with_objectives("Papers"))
    assert points is None
    assert "start positions not read" in caplog.text
    # The life of a player needs nothing on the map.
    points, _ = rotation_module._read_map(tmp_path, _with_objectives("Person", type="VIP"))
    assert points is AFRICA1


def test_patience_reaches_the_host_and_the_settings() -> None:
    session = gs.GameSessionHost()
    _parse_args([])[1].apply(session)
    rules = session.administration
    assert (rules.max_ping, rules.max_inactivity) == (0, 300)  # As the original's.
    assert session._map_settings.to_bytes()[60:64] == b"\0\0\x2c\x01"
    session = gs.GameSessionHost()
    rules = session.administration
    _parse_args(["--max-ping", "150", "--max-inactivity", "60"])[1].apply(session)
    assert (rules.max_ping, rules.max_inactivity) == (150, 60)
    assert session._map_settings.to_bytes()[60:64] == b"\x96\0\x3c\0"


def test_point_limit_reaches_the_settings(map_list: Path) -> None:
    for extra in ([], ["--map-list", str(map_list)]):
        session = gs.GameSessionHost()
        _parse_args(["--point-limit", "7", *extra])[1].apply(session)
        assert session.rounds.points == 7
        assert session._map_settings.to_bytes()[16:18] == b"\x07\0"


def test_game_dir_gives_walls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = gs.GameSessionHost()
    _parse_args([])[1].apply(session)
    assert session._fight.walls is None
    # A folder without the game's archives: the server runs, but says that walls are missing.
    _parse_args(["--game-dir", str(tmp_path)])[1].apply(session)
    assert session._fight.walls is None
    assert "walls do not stop shots" in caplog.text
    walls = GameMap(lost=3)
    monkeypatch.setattr(rotation_module, "MapModels", lambda files, directory: directory)
    monkeypatch.setattr(rotation_module, "load_map", lambda models: walls)

    def damaged(models: object) -> MapObjects:
        raise ValueError("damaged")

    monkeypatch.setattr(rotation_module, "load_objects", damaged)
    _parse_args(["--game-dir", str(tmp_path)])[1].apply(session)
    assert session._fight.walls is walls
    assert "part of the map was not found" in caplog.text
    # The map files are damaged, but the default map is also known without them.
    assert "start positions not read" in caplog.text
    assert session._spawn_points is AFRICA1


def test_load_maps_selects_deathmatch_only(map_list: Path, tmp_path: Path) -> None:
    assert [m.name for m in _load_maps(map_list, [], "deathmatch")] == ["Africa1", "Normandy"]
    with pytest.raises(ValueError, match="Alps1"):
        _load_maps(map_list, ["Alps1"], "deathmatch")
    broken = tmp_path / "broken.txt"
    broken.write_text("<MAP_LIST>", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot read"):
        _load_maps(broken, [], "deathmatch")


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.01)


def test_round_count_reaches_the_session() -> None:
    for argv, count in (([], 3), (["--round-count", "0"], 0), (["--round-count", "1000"], 1000)):
        session = gs.GameSessionHost()
        _parse_args(argv)[1].apply(session)
        assert session.rounds.count == count


def test_server_takes_players_to_the_next_map(
    map_list: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="hd2server")
    small = replace(AFRICA1, spawns=AFRICA1.spawns[:5])
    monkeypatch.setattr(
        rotation_module,
        "_read_map",
        lambda game_dir, game_map, sabre: (AFRICA1 if game_map.name == "Africa1" else small, None),
    )
    monkeypatch.setattr(rounds, "_BREAK", 0)

    async def exercise() -> None:
        port = _free_port()
        host = DP8Host("127.0.0.1", port)
        session = gs.GameSessionHost("127.0.0.1", port + 1)
        rotation = MapRotation(
            _load_maps(map_list, ["Africa1", "Normandy"], "deathmatch"), round_count=1
        )
        task = asyncio.create_task(
            _run(
                host,
                session,
                "Rotation",
                rotation=rotation,
                master_address=None,
                admin_password=b"hd2adm",
            )
        )
        try:
            await _until(lambda: "listening" in caplog.messages)
            assert host.admit("Test", 2, "127.0.0.1") == 0
            session.rounds.started_at = 0.0
            session.rounds._end_round(gs.monotonic())
            await _until(lambda: rotation.map_name == "Normandy")
            assert (host.map_name, host.capacity) == ("Normandy", 5)
            assert session.peer_count == 1
            assert session.administration.password == b"hd2adm"
            admin = session._peers[0]
            admin.is_administrator = True
            session.administration.run(admin, b"nextmap Nowhere")
            assert not session.rounds._leaving
            session.administration.run(admin, b"nextmap Africa1")
            await _until(lambda: rotation.map_name == "Africa1")
            session.administration.run(admin, b"nextmap normandy")
            await _until(lambda: rotation.map_name == "Normandy")
            session.administration.run(admin, b"nextmap")
            await _until(lambda: rotation.map_name == "Africa1")
            session.administration.run(admin, b"nextmap")
            await _until(lambda: rotation.map_name == "Normandy")
            loop = asyncio.get_running_loop()
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as browser:
                browser.bind(("127.0.0.1", 0))
                browser.setblocking(False)
                await loop.sock_sendto(browser, QUERY_PACKET, ("127.0.0.1", port + 3))
                async with asyncio.timeout(3):
                    reply = await loop.sock_recv(browser, 2048)
            assert b"mapname\0Normandy\0" in reply
            assert b"maxplayers\x005\0" in reply
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(exercise())


@pytest.mark.usefixtures("_all_playable")
def test_player_count_and_rotation(
    map_list: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="hd2server")

    async def exercise() -> None:
        loop = asyncio.get_running_loop()
        port = _free_port()
        host = DP8Host("127.0.0.1", port)
        session = gs.GameSessionHost("127.0.0.1", port + 1)
        maps = _load_maps(map_list, ["Africa1", "Normandy"], "deathmatch")
        monkeypatch.setattr(rotation_module, "randrange", lambda stop: 7)
        rotation = MapRotation(maps)
        task = asyncio.create_task(
            _run(host, session, "Rotation", rotation=rotation, master_address=None)
        )
        try:
            # Before any other bind: Windows hands out consecutive ports, so a client socket
            # opened earlier would take the server's port + 1.
            await _until(lambda: "listening" in caplog.messages)
            with (
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client,
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as browser,
            ):
                for sock in (client, browser):
                    sock.bind(("127.0.0.1", 0))
                    sock.setblocking(False)

                async def ask(data: bytes, offset: int, sock: socket.socket = client) -> bytes:
                    await loop.sock_sendto(sock, data, ("127.0.0.1", port + offset))
                    async with asyncio.timeout(3):
                        return await loop.sock_recv(sock, 2048)

                reply = await ask(QUERY_PACKET, 3, browser)
                assert b"mapname\0Africa1\0numplayers\x000\0" in reply

                async def expire_peers() -> None:
                    with monkeypatch.context() as patch:
                        patch.setattr(gs, "_PEER_IDLE_TIMEOUT", 0.0)
                        await _until(lambda: session.peer_count == 0)

                def record_zero(index: int, number: int = 0) -> bytes:
                    body = settings(build_settings(maps[index], seed=7), [(b"Test", 2, 0)])
                    return datagram.encode_datagram(-1, (datagram.Record(2, 8, 0, body),), number)

                # A peer that never joins does not rotate the map.
                assert host.admit("Test", 2, "127.0.0.1") == 0
                assert await ask(datagram.encode_ack(-1), 1) == record_zero(0)
                await expire_peers()
                assert rotation.map_name == "Africa1"

                assert host.admit("Test", 3, "127.0.0.1") == 1
                assert await ask(datagram.encode_ack(-1, 1), 1) == record_zero(0, 1)
                loaded = datagram.Record(2, 8, 0, bytes.fromhex("3401000020d800cc"))
                await ask(datagram.encode_datagram(0, (loaded,), 1), 1)
                await _until(lambda: session.player_count == 1)
                reply = await ask(QUERY_PACKET, 3, browser)
                assert b"numplayers\x001\0maxplayers\x0016\0" in reply
                assert b"\0\0\1player_\0" in reply
                assert b"team_\0\0Test\x000\x000\x000\x002\0\0\1team_t\0" in reply

                # The silent peer times out, the server empties and moves to the next map.
                await expire_peers()
                assert rotation.map_name == "Normandy"
                reply = await ask(QUERY_PACKET, 3, browser)
                assert b"mapname\0Normandy\0numplayers\x000\0" in reply
                assert host.admit("Test", 4, "127.0.0.1") == 2
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as newcomer:
                    newcomer.bind(("127.0.0.1", 0))
                    newcomer.setblocking(False)
                    assert await ask(datagram.encode_ack(-1, 2), 1, newcomer) == record_zero(1, 2)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(exercise())


def test_players_skip_maps_that_cannot_be_played(
    map_list: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    maps = _load_maps(map_list, ["Africa1", "Normandy", "Africa1"], "deathmatch")
    broken = False

    def read(
        game_dir: Path | None, game_map: Map, *, sabre: bool
    ) -> tuple[SpawnPoints | None, GameMap | None]:
        if broken:
            raise RuntimeError("unexpected")
        return (AFRICA1 if game_map.name == "Africa1" else None), None

    monkeypatch.setattr(rotation_module, "_read_map", read)

    async def exercise() -> None:
        nonlocal broken
        session = gs.GameSessionHost("127.0.0.1", 0)
        rotation = MapRotation(maps, round_count=1)
        rotation.apply(session)

        async def move_on() -> int:
            async with asyncio.timeout(3):
                while not rotation.move_on(session):
                    await asyncio.sleep(0.01)
            return rotation._index

        assert await move_on() == 2
        assert await move_on() == 0
        await _until(lambda: rotation._next is not None and rotation._next.done())
        only = MapRotation(maps[:2], round_count=1)
        only.apply(session)
        rotation = only
        assert await move_on() == 0  # Nobody could play on the other one.
        broken = True
        rotation._read.pop(1)
        rotation.prepare()
        assert await move_on() == 0
        assert "next map not read" in caplog.messages
        rotation._next = None

    asyncio.run(exercise())


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_signal_stops_server_with_json_logs(signum: signal.Signals) -> None:
    port = _free_port()
    command = [sys.executable, "-m", "hd2server.server", "--host", "127.0.0.1"]
    command += ["--port", str(port), "--master", "none"]
    with subprocess.Popen(command, stderr=subprocess.PIPE, text=True) as process:
        assert process.stderr is not None
        try:
            events = [json.loads(process.stderr.readline()) for _ in range(2)]
            process.send_signal(signum)
            _, rest = process.communicate(timeout=10)
        finally:
            process.kill()
    events += [json.loads(line) for line in rest.splitlines()]
    assert process.returncode == 0
    assert [event["msg"] for event in events] == ["map selected", "listening", "stopped"]
    assert events[1]["dp8_port"] == port
    # All three sockets are released.
    for offset in (0, 1, 3):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", port + offset))


def test_bind_failure_exits_with_error() -> None:
    port = _free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as occupied:
        occupied.bind(("127.0.0.1", port + 1))
        command = [sys.executable, "-m", "hd2server.server", "--host", "127.0.0.1"]
        command += ["--port", str(port), "--master", "none"]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode == 1
    last = json.loads(result.stderr.splitlines()[-1])
    assert (last["level"], last["msg"]) == ("error", "cannot start")


def test_cooperative_game_has_its_own_options(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    maps = tmp_path / "mpmaplist.txt"
    maps.write_text("")
    options = ["--style", "cooperative", "--game-dir", str(tmp_path), "--map-list", str(maps)]
    for more, problem in (
        ([], "needs --sabre-squadron"),
        (["--coop-lives", "100"], "between -1 and 99"),
        (["--coop-difficulty", "5"], "invalid choice"),
    ):
        with pytest.raises(SystemExit):
            _parse_args([*options, *more])
        assert problem in capsys.readouterr().err
