"""Standalone HD2 server entry point (``python -m hd2server.server``)."""

from __future__ import annotations

import argparse
import asyncio

from hd2server.net.gamesession import GameSessionHost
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
    return parser.parse_args()


async def _run(host: DP8Host, session: GameSessionHost, session_name: str) -> None:
    await host.start()
    await session.start()
    print(
        f"listening DP8 {host.address[0]}:{host.address[1]} + "
        f"session {session.address[0]}:{session.address[1]} name={session_name!r}",
        flush=True,
    )
    await asyncio.Event().wait()


def main() -> None:
    args = _parse_args()
    host = DP8Host(args.host, args.port, session_name=args.name, keepalive_interval=args.keepalive)
    session = GameSessionHost(args.host, args.port + 1)
    try:
        asyncio.run(_run(host, session, args.name))
    except KeyboardInterrupt:
        pass
    finally:
        host.close()
        session.close()


if __name__ == "__main__":
    main()
