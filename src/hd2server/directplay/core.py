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

The 0xC1 and 0xC2 codecs are verified against the HD2 loopback capture. The 0xC2
response includes the application description and name table.

**Offset convention** ([MC-DPL8CS] §§2.2.1.1 and 2.2.1.4): ``dw*Offset`` is measured
from the end of the 4-byte ``dwPacketType``. A nonzero offset ``o`` points to Core
byte ``4 + o``; zero denotes an absent field.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

# --- Packet types ([MC-DPL8CS] §2.2.1) -----------------------------------------
DN_MSG_INTERNAL_PLAYER_CONNECT_INFO = 0x000000C1
DN_MSG_INTERNAL_SEND_CONNECT_INFO = 0x000000C2
DN_MSG_INTERNAL_ACK_CONNECT_INFO = 0x000000C3  # 4-byte packet type only, no payload
_DN_MSG_INTERNAL_CONNECT_FAILED = 0x000000C5
_DPNERR_HOSTREJECTEDCONNECTION = 0x80158260

# The ACK is a bare dwPacketType with no further data (§2.2.1.8).
ACK_CONNECT_INFO = struct.pack("<I", DN_MSG_INTERNAL_ACK_CONNECT_INFO)

# --- dwFlags values for the connect-info message (§2.2.1.1) --------------------
DP_OBJECT_TYPE_CLIENT = 0x00000002  # connecting application is a client
DN_OBJECT_TYPE_PEER = 0x00000004  # connecting application is a peer

# --- dwDNETVersion values (§2.2.1.1) -------------------------------------------
DNET_VERSION_DIRECTX81 = 0x00000002

# Session flags for DN_SEND_CONNECT_INFO (§2.2.1.4).
DPNSESSION_CLIENT_SERVER = 0x00000001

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


# 0xC2 wire structures ([MC-DPL8CS] §§2.2.1.4–2.2.1.6).
_C2_PREFIX = struct.Struct("<3I")  # packet type, reply offset and size
_C2_APP_DESC = struct.Struct("<12I16s16s")  # dwSize through guidApplication
_C2_TABLE_HEADER = struct.Struct("<5I")  # dpnid through dwMembershipCount
_C2_ENTRY = struct.Struct("<12I")
_C2_MEMBERSHIP = struct.Struct("<4I")
_C2_FIXED_SIZE = _C2_PREFIX.size + _C2_APP_DESC.size + _C2_TABLE_HEADER.size


@dataclass(frozen=True)
class NameTableEntry:
    """A player or group in a ``DN_SEND_CONNECT_INFO`` name table."""

    dpnid: int
    dpnid_owner: int = 0
    flags: int = 0
    version: int = 0
    version_not_used: int = 0
    dnet_version: int = 0
    name: str | None = None
    data: bytes = b""
    url: bytes = b""


@dataclass(frozen=True)
class NameTableMembership:
    """A player/group membership in the name table."""

    dpnid_player: int
    dpnid_group: int
    version: int
    version_not_used: int = 0


@dataclass(frozen=True)
class SendConnectInfo:
    """``DN_SEND_CONNECT_INFO`` (0x000000C2), formatted as a Core payload.

    ``reply_offset`` records the decoded wire offset (0 for an absent reply;
    None on a new message). Encoding always derives offsets from the data.
    """

    flags: int = DPNSESSION_CLIENT_SERVER
    max_players: int = 0
    current_players: int = 0
    guid_instance: bytes = b"\x00" * 16
    guid_application: bytes = b"\x00" * 16
    session_name: str | None = None
    password: str | None = None
    reserved_data: bytes = b""
    application_reserved_data: bytes = b""
    dpnid: int = 0
    version: int = 0
    version_not_used: int = 0
    entries: tuple[NameTableEntry, ...] = ()
    memberships: tuple[NameTableMembership, ...] = ()
    reply: bytes = b""
    reply_offset: int | None = field(default=None, compare=False)

    def encode(self) -> bytes:
        """Serialize the description, table and offset-addressed data."""
        if len(self.guid_instance) != 16 or len(self.guid_application) != 16:
            raise ValueError("send connect info GUIDs must be 16 bytes")

        table_end = (
            _C2_FIXED_SIZE
            + len(self.entries) * _C2_ENTRY.size
            + len(self.memberships) * _C2_MEMBERSHIP.size
        )
        variable = bytearray()

        def append(blob: bytes) -> tuple[int, int]:
            if not blob:
                return (0, 0)
            offset = table_end + len(variable) - 4  # relative to end of dwPacketType
            variable.extend(blob)
            return (offset, len(blob))

        table = bytearray()
        for entry in self.entries:
            url = append(entry.url)
            data = append(entry.data)
            name = append(_wide(entry.name) if entry.name is not None else b"")
            table.extend(
                _C2_ENTRY.pack(
                    entry.dpnid,
                    entry.dpnid_owner,
                    entry.flags,
                    entry.version,
                    entry.version_not_used,
                    entry.dnet_version,
                    *name,
                    *data,
                    *url,
                )
            )
        for membership in self.memberships:
            table.extend(
                _C2_MEMBERSHIP.pack(
                    membership.dpnid_player,
                    membership.dpnid_group,
                    membership.version,
                    membership.version_not_used,
                )
            )

        app_reserved = append(self.application_reserved_data)
        reserved = append(self.reserved_data)
        password = append(_wide(self.password) if self.password is not None else b"")
        session_name = append(_wide(self.session_name) if self.session_name is not None else b"")
        reply = append(self.reply)
        return (
            _C2_PREFIX.pack(DN_MSG_INTERNAL_SEND_CONNECT_INFO, *reply)
            + _C2_APP_DESC.pack(
                _C2_APP_DESC.size,
                self.flags,
                self.max_players,
                self.current_players,
                *session_name,
                *password,
                *reserved,
                *app_reserved,
                self.guid_instance,
                self.guid_application,
            )
            + _C2_TABLE_HEADER.pack(
                self.dpnid,
                self.version,
                self.version_not_used,
                len(self.entries),
                len(self.memberships),
            )
            + table
            + variable
        )

    @classmethod
    def decode(cls, data: bytes) -> SendConnectInfo:
        """Parse a Core payload beginning with the 0xC2 packet type."""
        if len(data) < _C2_FIXED_SIZE:
            raise ValueError("send connect info message too short")
        packet_type, reply_offset, reply_size = _C2_PREFIX.unpack_from(data)
        if packet_type != DN_MSG_INTERNAL_SEND_CONNECT_INFO:
            raise ValueError(f"unexpected packet type 0x{packet_type:08x}")
        (
            app_size,
            flags,
            max_players,
            current_players,
            session_off,
            session_size,
            password_off,
            password_size,
            reserved_off,
            reserved_size,
            app_reserved_off,
            app_reserved_size,
            guid_instance,
            guid_application,
        ) = _C2_APP_DESC.unpack_from(data, _C2_PREFIX.size)
        if app_size != _C2_APP_DESC.size:
            raise ValueError("unexpected send connect info application description size")

        dpnid, version, version_not_used, entry_count, membership_count = (
            _C2_TABLE_HEADER.unpack_from(data, _C2_PREFIX.size + app_size)
        )
        entries_end = _C2_FIXED_SIZE + entry_count * _C2_ENTRY.size
        table_end = entries_end + membership_count * _C2_MEMBERSHIP.size
        if table_end > len(data):
            raise ValueError("send connect info name table is truncated")

        def read_var(offset: int, size: int, label: str) -> bytes:
            if offset == size == 0:
                return b""
            start = 4 + offset
            end = start + size
            if start < table_end or not size or end > len(data):
                raise ValueError(f"invalid send connect info {label} offset/size")
            return data[start:end]

        def read_wide(offset: int, size: int, label: str) -> str | None:
            blob = read_var(offset, size, label)
            return _unwide(blob) if blob else None

        entries = []
        for record in _C2_ENTRY.iter_unpack(data[_C2_FIXED_SIZE:entries_end]):
            (
                entry_id,
                owner_id,
                entry_flags,
                entry_version,
                entry_unused,
                dnet_version,
                name_off,
                name_size,
                data_off,
                data_size,
                url_off,
                url_size,
            ) = record
            entries.append(
                NameTableEntry(
                    dpnid=entry_id,
                    dpnid_owner=owner_id,
                    flags=entry_flags,
                    version=entry_version,
                    version_not_used=entry_unused,
                    dnet_version=dnet_version,
                    name=read_wide(name_off, name_size, "entry name"),
                    data=read_var(data_off, data_size, "entry data"),
                    url=read_var(url_off, url_size, "entry URL"),
                )
            )
        return cls(
            flags=flags,
            max_players=max_players,
            current_players=current_players,
            guid_instance=guid_instance,
            guid_application=guid_application,
            session_name=read_wide(session_off, session_size, "session name"),
            password=read_wide(password_off, password_size, "password"),
            reserved_data=read_var(reserved_off, reserved_size, "reserved data"),
            application_reserved_data=read_var(
                app_reserved_off, app_reserved_size, "application reserved data"
            ),
            dpnid=dpnid,
            version=version,
            version_not_used=version_not_used,
            entries=tuple(entries),
            memberships=tuple(
                NameTableMembership(*record)
                for record in _C2_MEMBERSHIP.iter_unpack(data[entries_end:table_end])
            ),
            reply=read_var(reply_offset, reply_size, "reply"),
            reply_offset=reply_offset,
        )


def connect_failed(reply: bytes) -> bytes:
    """Build ``DN_CONNECT_FAILED`` (§2.2.1.3): the application declines, for the reason in ``reply``."""
    fields = _DPNERR_HOSTREJECTEDCONNECTION, 12, len(reply)  # The offset counts as in 0xC1.
    return struct.pack("<4I", _DN_MSG_INTERNAL_CONNECT_FAILED, *fields) + reply


def decode_packet_type(data: bytes) -> int:
    """Return the ``dwPacketType`` of a Core payload (first 4 bytes)."""
    if len(data) < 4:
        raise ValueError("message shorter than dwPacketType")
    return int(struct.unpack_from("<I", data, 0)[0])
