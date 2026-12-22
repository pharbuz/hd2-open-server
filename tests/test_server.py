"""Server entry point: configuration, rotation, logging and shutdown."""

from __future__ import annotations

import asyncio
import json
import signal
import socket
import subprocess
import sys
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

import pytest

from hd2server.net import gamesession as gs
from hd2server.net.gamespy import QUERY_PACKET
from hd2server.net.host import DP8Host
from hd2server.net.replay_records import RECORD_ZERO
from hd2server.net.session_config import build_record_zero
from hd2server.server import MapRotation, _load_maps, _parse_args, _run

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
        ["--master", "example.com:27900"],
        ["--master", "127.0.0.1"],
        ["--master", "127.0.0.1:0"],
        ["--map", "Normandy"],
        ["--map-list", "/nonexistent/mpmaplist.txt"],
        ["--unknown"],
    ],
)
def test_invalid_arguments_are_rejected(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        _parse_args(argv)
    assert caught.value.code == 2


def test_valid_arguments(map_list: Path) -> None:
    assert _parse_args([])[1].map_name == "Africa1"
    assert _parse_args(["--master", "none"])[0].master is None
    assert _parse_args(["--master", "127.0.0.1:27900"])[0].master == ("127.0.0.1", 27900)
    assert _parse_args(["--map-list", str(map_list), "--map", "normandy_MP"])[1].map_name == (
        "Normandy"
    )


def test_load_maps_selects_deathmatch_only(map_list: Path, tmp_path: Path) -> None:
    assert [m.name for m in _load_maps(map_list, [])] == ["Africa1", "Normandy"]
    with pytest.raises(ValueError, match="Alps1"):
        _load_maps(map_list, ["Alps1"])
    broken = tmp_path / "broken.txt"
    broken.write_text("<MAP_LIST>", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot read"):
        _load_maps(broken, [])


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.01)


def test_player_count_and_rotation(
    map_list: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="hd2server")

    async def exercise() -> None:
        loop = asyncio.get_running_loop()
        port = _free_port()
        host = DP8Host("127.0.0.1", port)
        session = gs.GameSessionHost("127.0.0.1", port + 1)
        maps = _load_maps(map_list, ["Africa1", "Normandy"])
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

                # A peer that never joins does not rotate the map.
                assert await ask(gs.encode_ack(-1), 1) == build_record_zero(maps[0])
                await expire_peers()
                assert rotation.map_name == "Africa1"

                assert await ask(gs.encode_ack(-1), 1) == build_record_zero(maps[0])
                hello = gs.encode_datagram(0, (gs.Record(2, 8, 0, bytes(8)),))
                await ask(hello, 1)
                await _until(lambda: session.player_count == 1)
                with pytest.raises(RuntimeError, match="while peers are connected"):
                    session.set_map(RECORD_ZERO, ())
                reply = await ask(QUERY_PACKET, 3, browser)
                assert b"numplayers\x001\0" in reply

                # The silent peer times out, the server empties and moves to the next map.
                await expire_peers()
                assert rotation.map_name == "Normandy"
                reply = await ask(QUERY_PACKET, 3, browser)
                assert b"mapname\0Normandy\0numplayers\x000\0" in reply
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as newcomer:
                    newcomer.bind(("127.0.0.1", 0))
                    newcomer.setblocking(False)
                    reply = await ask(gs.encode_ack(-1), 1, newcomer)
                    assert reply == build_record_zero(maps[1])
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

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
