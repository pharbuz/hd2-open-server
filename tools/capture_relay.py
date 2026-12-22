"""Relay HD2 LAN traffic to an original server on this machine and record it as a pcap file.

The original server holds the wildcard address of its LAN ports (31567 and 31568) and answers
broadcast enumeration itself. The relay binds the specific LAN address of the same ports, so
the unicast session that follows passes through it. Start the server first (it cannot open
31568 while the relay holds it), then the relay, then the client (one that is already
connecting can get around the relay). No capture privileges are needed. Captures stay local
(see AGENTS.md).

    uv run python tools/capture_relay.py --local-ip 192.168.0.7 --output captures/doors.pcap
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import struct
import time
from functools import partial
from pathlib import Path
from socket import (
    AF_INET,
    SO_BROADCAST,
    SO_REUSEADDR,
    SOCK_DGRAM,
    SOL_SOCKET,
    inet_aton,
    socket,
)
from typing import BinaryIO, cast

_DP8_PORT = 31567
_SESSION_PORT = 31568
_UPSTREAM = "127.0.0.1"
_LINKTYPE_RAW = 101

type _Address = tuple[str, int]


class PcapWriter:
    """Write UDP payloads as raw-IPv4 packets."""

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self.packets = 0
        stream.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 0xFFFF, _LINKTYPE_RAW))
        stream.flush()

    def write(self, source: _Address, target: _Address, payload: bytes) -> None:
        now = time.time_ns() // 1000
        udp = struct.pack("!HHHH", source[1], target[1], 8 + len(payload), 0) + payload
        size = 20 + len(udp)
        ip = struct.pack("!BBHHHBBH", 0x45, 0, size, 0, 0, 64, 17, 0)
        packet = ip + inet_aton(source[0]) + inet_aton(target[0]) + udp
        header = struct.pack("<IIII", now // 1_000_000, now % 1_000_000, len(packet), len(packet))
        self._stream.write(header + packet)
        self._stream.flush()
        self.packets += 1


class _Upstream(asyncio.DatagramProtocol):
    """One socket towards the server for one client address."""

    def __init__(self, front: _Front, client: _Address) -> None:
        self._front = front
        self._client = client

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._front.reply(data, addr[1], self._client)


class _Front(asyncio.DatagramProtocol):
    """The client-facing socket of one port."""

    def __init__(self, host: str, port: int, pcap: PcapWriter) -> None:
        self._host = host
        self._server = ("127.0.0.1", port)
        self._upstream = (_UPSTREAM, port)
        self._pcap = pcap
        self._transport: asyncio.DatagramTransport | None = None
        self._links: dict[_Address, asyncio.Task[asyncio.DatagramTransport]] = {}

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = cast("asyncio.DatagramTransport", transport)

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._pcap.write(addr, self._server, data)
        link = self._links.get(addr)
        if link is None:
            print(f"new client {addr[0]}:{addr[1]} on port {self._server[1]}", flush=True)
            link = asyncio.get_running_loop().create_task(self._connect(addr))
            self._links[addr] = link
        # Callbacks run in the order they were added, so the packet order is kept.
        link.add_done_callback(lambda task: task.result().sendto(data, self._upstream))

    async def _connect(self, client: _Address) -> asyncio.DatagramTransport:
        # The server answers from its LAN address, so the socket is not connected. It also
        # ignores everything after CONNECT unless the packets come from that same address.
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(
            lambda: _Upstream(self, client), local_addr=(self._host, 0)
        )
        return transport

    def reply(self, data: bytes, source_port: int, client: _Address) -> None:
        if source_port != self._upstream[1]:
            return
        self._pcap.write(self._server, client, data)
        if self._transport is not None:
            self._transport.sendto(data, client)


def _same(front: _Front) -> _Front:
    return front


def _bind(host: str, port: int) -> socket:
    """Bind one address of a port whose wildcard address the server may hold."""
    sock = socket(AF_INET, SOCK_DGRAM)
    sock.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
    sock.setsockopt(SOL_SOCKET, SO_BROADCAST, 1)
    sock.setblocking(False)
    sock.bind((host, port))
    return sock


async def relay(local_ip: str, output: Path) -> None:
    """Relay until SIGINT or SIGTERM."""
    loop = asyncio.get_running_loop()
    stopped = asyncio.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(name, stopped.set)
    with output.open("xb") as stream:
        pcap = PcapWriter(stream)
        for port in (_DP8_PORT, _SESSION_PORT):
            front = _Front(local_ip, port, pcap)
            sock = _bind(local_ip, port)
            await loop.create_datagram_endpoint(partial(_same, front), sock=sock)
            print(f"relaying {local_ip}:{port}", flush=True)
        await stopped.wait()
        print(f"{pcap.packets} packets in {output}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--local-ip", required=True, help="LAN address the server uses")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(relay(args.local_ip, args.output))


if __name__ == "__main__":
    main()
