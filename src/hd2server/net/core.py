"""DirectPlay 8 Core and Service Providers ([MC-DPL8CS]) — session-layer messages.

Core messages are carried as the payload of DFRAMEs from the Reliable layer
([MC-DPL8R]). A DFRAME whose ``bCommand`` has ``PACKET_COMMAND_USER_1`` set is a
system message to be interpreted here; without that flag the payload is application
data passed straight through.

Connect sequence (client/server mode): client sends
``DN_INTERNAL_MESSAGE_PLAYER_CONNECT_INFO`` → server validates and replies
``DN_SEND_CONNECT_INFO`` → client ACKs (``DN_ACK_CONNECT_INFO``) → session joined.

Confirmed packet type for the first message: ``0x000000C1``. The remaining ``DN_*``
message type values are enumerated in the spec §2.2 and are TODO.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .reliable import CommandFlag

# A DFRAME carrying a Core system message has this flag set in bCommand.
SYSTEM_MESSAGE_FLAG = CommandFlag.USER_1

# dwPacketType values (spec §2.2.1).
DN_MSG_INTERNAL_PLAYER_CONNECT_INFO = 0x000000C1

# dwFlags values for the connect message.
DP_OBJECT_TYPE_CLIENT = 0x00000002
DN_OBJECT_TYPE_PEER = 0x00000004

# All field offsets are relative to the byte just after dwPacketType (byte 4).
# [HYPOTHESIS: "offset from the end of dwPacketType" per spec §2.2.1.1 — verify
# against captured traffic before relying on wire compatibility.]
_OFFSET_BASE = 4

_HEADER = struct.Struct("<13I")  # 13 dwords before the two GUIDs


@dataclass
class ConnectInfo:
    """``DN_INTERNAL_MESSAGE_PLAYER_CONNECT_INFO`` (0xC1)."""

    flags: int
    dnet_version: int
    guid_instance: bytes
    guid_application: bytes
    name: str = ""
    data: bytes = b""
    password: str = ""
    connect_data: bytes = b""
    url: bytes = b""

    def encode(self) -> bytes:
        name_b = self.name.encode("utf-16-le")
        password_b = self.password.encode("utf-16-le")

        # Fixed header (13 dwords) + two GUIDs, then variable payload.
        fixed_size = _HEADER.size + 32
        base = fixed_size  # first variable field starts here

        offsets: dict[str, int] = {}
        sizes: dict[str, int] = {}
        payload = bytearray()
        for key, blob in (
            ("name", name_b),
            ("data", self.data),
            ("password", password_b),
            ("connect_data", self.connect_data),
            ("url", self.url),
        ):
            if blob:
                offsets[key] = _OFFSET_BASE + base + len(payload)
                sizes[key] = len(blob)
                payload += blob
            else:
                offsets[key] = 0
                sizes[key] = 0

        header = _HEADER.pack(
            DN_MSG_INTERNAL_PLAYER_CONNECT_INFO,
            self.flags,
            self.dnet_version,
            offsets["name"],
            sizes["name"],
            offsets["data"],
            sizes["data"],
            offsets["password"],
            sizes["password"],
            offsets["connect_data"],
            sizes["connect_data"],
            offsets["url"],
            sizes["url"],
            0,
        )
        return header + self.guid_instance + self.guid_application + bytes(payload)

    @classmethod
    def decode(cls, data: bytes) -> ConnectInfo:
        if len(data) < _HEADER.size + 32:
            raise ValueError("connect info too short")
        fields = _HEADER.unpack(data[: _HEADER.size])
        packet_type = fields[0]
        if packet_type != DN_MSG_INTERNAL_PLAYER_CONNECT_INFO:
            raise ValueError(f"unexpected packet type 0x{packet_type:x}")
        guid_instance = data[_HEADER.size : _HEADER.size + 16]
        guid_application = data[_HEADER.size + 16 : _HEADER.size + 32]

        def read_var(offset: int, size: int) -> bytes:
            if offset == 0:
                return b""
            start = offset - _OFFSET_BASE
            return data[start : start + size]

        return cls(
            flags=fields[1],
            dnet_version=fields[2],
            guid_instance=guid_instance,
            guid_application=guid_application,
            name=read_var(fields[3], fields[4]).decode("utf-16-le", "replace"),
            data=read_var(fields[5], fields[6]),
            password=read_var(fields[7], fields[8]).decode("utf-16-le", "replace"),
            connect_data=read_var(fields[9], fields[10]),
            url=read_var(fields[11], fields[12]),
        )
