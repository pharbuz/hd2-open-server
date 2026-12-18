"""Standalone HD2 server entry point (``python -m hd2server.server``)."""

from __future__ import annotations

import argparse
import asyncio

from hd2server.net.gamesession import GameSessionHost
from hd2server.net.gamespy import ServerInfo
from hd2server.net.gamespy_master import (
    HEARTBEAT_INTERVAL,
    MASTER_ADDRESS,
    QUERY_PORT_OFFSET,
    GameSpyMaster,
)
from hd2server.net.host import DP8Host


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="HD2 DirectPlay 8 host server")
    parser.add_argument(
        "--host", default="0.0.0.0", help="IP to bind (set to the LAN IP on multi-homed hosts)"
    )
    parser.add_argument("--port", type=int, default=31567, help="UDP DP8 port (default 31567)")
    parser.add_argument("--name", default="testgame", help="Session name")
    parser.add_argument(
        "--keepalive", type=float, default=3.0, help="KeepAlive interval in seconds (default 3.0)"
    )
    parser.add_argument(
        "--heartbeat-interval",
        type=float,
        default=HEARTBEAT_INTERVAL,
        help="GameSpy heartbeat interval in seconds (default 60)",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 - QUERY_PORT_OFFSET:
        parser.error(f"--port must be 1–{65535 - QUERY_PORT_OFFSET} (QR2 uses base + 3)")
    return args


async def _run(
    host: DP8Host,
    session: GameSessionHost,
    session_name: str,
    *,
    master_address: tuple[str, int] = MASTER_ADDRESS,
    heartbeat_interval: float = HEARTBEAT_INTERVAL,
) -> None:
    master: GameSpyMaster | None = None
    try:
        await host.start()
        await session.start()
        ip, port = host.address[:2]
        master = GameSpyMaster(
            ip,
            ServerInfo(hostname=session_name, host_port=port, mapname="Africa1"),
            master_address=master_address,
            heartbeat_interval=heartbeat_interval,
        )
        await master.start()
        print(
            f"listening DP8 {ip}:{port} + session {session.address[0]}:{session.address[1]}"
            f" + QR2 {ip}:{port + QUERY_PORT_OFFSET} name={session_name!r}",
            flush=True,
        )
        await asyncio.Event().wait()
    finally:
        try:
            if master is not None:
                master.close()
        finally:
            host.close()
            session.close()


def main() -> None:
    args = _parse_args()
    host = DP8Host(args.host, args.port, session_name=args.name, keepalive_interval=args.keepalive)
    session = GameSessionHost(args.host, args.port + 1)
    try:
        asyncio.run(_run(host, session, args.name, heartbeat_interval=args.heartbeat_interval))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
