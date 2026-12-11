"""DirectPlay 8 Core and Service Providers ([MC-DPL8CS]) — session-layer messages.

Core messages travel as the payload of Reliable-layer DFRAMEs ([MC-DPL8R]); a DFRAME
whose ``bCommand`` carries the user/command flag marks the payload as a Core system
message beginning with a 4-byte ``dwPacketType``.

Client/server connect sequence (HD2 uses a dedicated server, so only Figures 1+2 of
[MC-DPL8CS] §3.1 apply):

1. client → ``DN_INTERNAL_MESSAGE_PLAYER_CONNECT_INFO`` (0x000000C1)
2. server → ``DN_SEND_CONNECT_INFO`` (0x000000C2)
3. client → ``DN_ACK_CONNECT_INFO`` (0x000000C3, bare 4-byte packet type)
4. connection established

This module currently implements the messages needed first (0xC1 encode/decode and the
packet-type/flag constants). The 0xC2/0xC4 layouts carry a name table and application
description; they are added once captured client traffic confirms the byte layout.

**Offset convention** ([MC-DPL8CS] §2.2.1.1): every ``dw*Offset`` is measured "from the
end of dwPacketType", i.e. offset 0 == the byte immediately after the 4-byte packet
type (absolute byte 4). A field at offset ``o`` sits at absolute ``4 + o``.
[VERIFY against captured traffic before relying on wire compatibility.]
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

# --- Packet types ([MC-DPL8CS] §2.2.1) -----------------------------------------
DN_MSG_INTERNAL_PLAYER_CONNECT_INFO = 0x000000C1
DN_MSG_INTERNAL_SEND_CONNECT_INFO = 0x000000C2
DN_MSG_INTERNAL_ACK_CONNECT_INFO = 0x000000C3  # 4-byte packet type only, no payload
DN_MSG_INTERNAL_INSTRUCT_CONNECT = 0x000000C6  # peer-to-peer mode only (not HD2)

# The ACK is a bare dwPacketType with no further data (§2.2.1.8).
ACK_CONNECT_INFO = struct.pack("<I", DN_MSG_INTERNAL_ACK_CONNECT_INFO)

# --- dwFlags values for the connect-info message (§2.2.1.1) --------------------
DP_OBJECT_TYPE_CLIENT = 0x00000002  # connecting application is a client
DN_OBJECT_TYPE_PEER = 0x00000004  # connecting application is a peer

# --- dwDNETVersion values (§2.2.1.1) -------------------------------------------
DNET_VERSION_DIRECTX8 = 0x00000001
DNET_VERSION_DIRECTX81 = 0x00000002
DNET_VERSION_DIRECTX82 = 0x00000006

# Session flags for DN_SEND_CONNECT_INFO (§2.2.1.4).
DPNSESSION_CLIENT_SERVER = 0x00000001
DPNSESSION_MIGRATE_HOST = 0x00000002

# Fixed header of the connect-info message: 12 dwords (dwFlags..dwURLSize) followed by
# two 16-byte GUIDs (guidInstance, guidApplication), all after dwPacketType.
_FIXED_AFTER_TYPE = struct.Struct("<12I")
_FIXED_SIZE = _FIXED_AFTER_TYPE.size + 32  # 48 + 32 = 80 bytes

# Field order used when serialising the variable payload (offsets are explicit, so any
# order is valid on the wire; this one matches the spec's field diagram).
_VARIABLE_FIELDS = ("name", "data", "password", "connect_data", "url")


def _wide(text: str) -> bytes:
    """Encode a 0-terminated wide (UTF-16-LE) character array."""
    return text.encode("utf-16-le") + b"\x00\x00"


def _unwide(blob: bytes) -> str:
    """Decode a 0-terminated wide character array (terminator optional)."""
    return blob.decode("utf-16-le", "replace").rstrip("\x00")


@dataclass
class ConnectInfo:
    """``DN_INTERNAL_MESSAGE_PLAYER_CONNECT_INFO`` (0x000000C1).

    Fields are the variable section of the message; ``dwPacketType`` is implicit.
    """

    flags: int = DP_OBJECT_TYPE_CLIENT
    dnet_version: int = DNET_VERSION_DIRECTX81
    guid_instance: bytes = b"\x00" * 16
    guid_application: bytes = b"\x00" * 16
    name: str = ""
    data: bytes = b""
    password: str = ""
    connect_data: bytes = b""
    url: bytes = b""

    def encode(self) -> bytes:
        """Serialize to the on-the-wire byte string (Core payload, incl. packet type)."""
        blobs = {
            "name": _wide(self.name) if self.name else b"",
            "data": self.data,
            "password": _wide(self.password) if self.password else b"",
            "connect_data": self.connect_data,
            "url": self.url,
        }
        payload = bytearray()
        offsets: dict[str, int] = {}
        sizes: dict[str, int] = {}
        for key in _VARIABLE_FIELDS:
            blob = blobs[key]
            if blob:
                offsets[key] = _FIXED_SIZE + len(payload)
                sizes[key] = len(blob)
                payload += blob
            else:
                offsets[key] = 0
                sizes[key] = 0

        header = struct.pack(
            "<I12I",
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
        )
        return header + self.guid_instance + self.guid_application + bytes(payload)

    @classmethod
    def decode(cls, data: bytes) -> ConnectInfo:
        """Parse a Core payload beginning with the packet type."""
        if len(data) < 4 + _FIXED_SIZE:
            raise ValueError("connect info message too short")
        packet_type = struct.unpack_from("<I", data, 0)[0]
        if packet_type != DN_MSG_INTERNAL_PLAYER_CONNECT_INFO:
            raise ValueError(f"unexpected packet type 0x{packet_type:08x}")
        (
            flags,
            dnet_version,
            name_off,
            name_size,
            data_off,
            data_size,
            pw_off,
            pw_size,
            conn_off,
            conn_size,
            url_off,
            url_size,
        ) = _FIXED_AFTER_TYPE.unpack_from(data, 4)
        guid_instance = data[52:68]
        guid_application = data[68:84]

        def read_var(offset: int, size: int) -> bytes:
            if offset == 0:
                return b""
            start = 4 + offset  # offset base is the byte after dwPacketType
            return data[start : start + size]

        return cls(
            flags=flags,
            dnet_version=dnet_version,
            guid_instance=guid_instance,
            guid_application=guid_application,
            name=_unwide(read_var(name_off, name_size)),
            data=read_var(data_off, data_size),
            password=_unwide(read_var(pw_off, pw_size)),
            connect_data=read_var(conn_off, conn_size),
            url=read_var(url_off, url_size),
        )


def decode_packet_type(data: bytes) -> int:
    """Return the ``dwPacketType`` of a Core payload (first 4 bytes)."""
    if len(data) < 4:
        raise ValueError("message shorter than dwPacketType")
    return int(struct.unpack_from("<I", data, 0)[0])
