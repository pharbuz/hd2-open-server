"""Verbatim HD2 game-session and enumeration captures used for byte-exact replay.

This module is *data*, not logic: it holds the raw bytes the server reproduces from the
original client/server loopback capture (``captures/hd2_v4_loopback.pcapng`` and the DP8
enumeration in ``captures/hd2_lan_loopback.pcapng``) plus the field offsets decoded from
them. Confidence labels follow ``AGENTS.md``.

Two shapes live here:

* ``RECORD_ZERO`` is a **full UDP datagram** (501 bytes, frame 190) — the server sends it
  verbatim, wire-XOR and checksum included.
* ``RECORD_ONE``..``RECORD_SIX``, ``RECORD_SIX_UPDATE`` and ``SMALL_UPDATE`` are **record
  bodies** — ``net/gamesession.py`` wraps them in a record header and datagram envelope.

Never edit a byte here to "fix" a test: a changed byte changes the wire and breaks
interoperability. If a field is later decoded with evidence, move it to a typed model and
reference the body that still supplies the unproven remainder.
"""

from __future__ import annotations

# --- Record 0: initial session configuration -------------------------------
# Full wire datagram, frame 190 of captures/hd2_v4_loopback.pcapng. Reliable
# record 0, tag 2, class 8, sequence 0, 483-byte body. Skipping five low-order
# bits and reading LSB-first exposes "Africa1", "Africa1_mp" and the Allied/Axis
# role names: the session settings and map rules, see net/session_config.py.
RECORD_ZERO = bytes.fromhex(
    "153b36cc4dade8f2b2ad28ccc3551fcd4d1203cd4d5257a1089815cd4d5217cd4d5697cf4d5277cd"
    "0d53b7cd6d5217cd4d5217cded5297c16d5237cd6d5237cd4d5277cdadad28cd4d5237cd0d5417cd"
    "cd773705017c7ae161543705017c7ae161b4bcc043b2e832b24df73212769f4060ff9bc1a9fed900"
    "e01e59c909761fe2205cf361839fba81035653e9c5df3a60c15e7303605fb981035653e9457d7ac3"
    "299c3ac0e31e59c909769f4060ff9bc1097cda41e0fe3a01005653e9457d7ac3097cda41e0fe3a01"
    "005653e9c5df3a60c15e1360619e39c2a9fed900e01e59c909761fe2205c1360619e39c2a9fed900"
    "e01e59c909769f4060ff9bc1693e79e3e1dc9ac3a9fed900e01e59c909761fe2205c33a1237cbb43"
    "c05cf361839fba810356178d4b52378d6c52378d0c52374d2f52378dcc52374def52378d8c52374d"
    "af52374d4f53374d6f53372d1253374d2f53374dcf53374def53374d8f53374daf53374d4f50374d"
    "6f50374d0f50374d2f50374dcf50374def50374d8f50374daf50378d4c51374d6f51374d0f51374d"
    "cf51374def51374daf51374def54372d9254b72d5255372d7255372dd255b72df255b72d9255b72d"
    "b255b72d925a572d725e372d325e372d125c37edad5c37edcd5d37ed2d4337edcd4337eded4337ed"
    "ad4337eded4137edcd4e372d72d2bda1c35c573001"
)

# --- Join record bodies (frames 214/232/356/565/778/951) -------------------
# Reliable record bodies the original server sent in response to a joining client.

# Record 1 (180 B). [CONFIRMED: experiment] u32 at bit 46 = the DPNID assigned by
# DP8 Core 0xC2 in frame 185; bit 78 starts the NUL-terminated DP8 name "Test".
# The remaining roster/configuration data is [UNKNOWN].
RECORD_ONE = bytes.fromhex(
    "b40200006080ea33630455d91c1dc0ffffff3f0000000000000060f51f00001811111191"
    "0000b00300b00500b00700b00900b00b00b00d00b04b00b0ffff810e00b01100b01300b0"
    "1500b01700b01900b04d00b0ffff6b00c07600c07e00c08600c08e00c09600c03e01c0fe"
    "ff6f02009b0200bb0200db0200fb02001b03001b0500fbffbf0c006c0d00ec0d006c0e00"
    "ec0e006c0f00ec1400ecffff3e00b04100b04300b04500b04700b04900b05500b0ffffa7"
)

# Record 2 (7 B). [UNKNOWN] No occurrence of the DPNID at any bit alignment;
# no player-specific field established. Preserve unchanged.
RECORD_TWO = bytes.fromhex("d401000000346d")

# Records 3/4/5 (30 B each, type 14 01). [CONFIRMED: experiment] only bytes 5-11
# vary; the LE32 at bytes 5 and 9 each advance by 40,000 per ~5 s. They arrive
# before selection and are not spawn coordinates. Exact clock semantics [UNKNOWN].
RECORD_THREE = bytes.fromhex("140100002024560700c09108000000000000000000000000000000000098")
RECORD_FOUR = bytes.fromhex("140100002064f20700002e09000000000000000000000000000000000098")
RECORD_FIVE = bytes.fromhex("1401000020a48e080040ca09000000000000000000000000000000000098")

# Tag-0 update body (2 B) bundled with each join record and sent alone every ~50 ms.
# [CONFIRMED: experiment] the client treats its absence as a connection problem. Field
# meaning [UNKNOWN].
SMALL_UPDATE = bytes.fromhex("febb")

# Record 6 (167 B, the spawn record). [CONFIRMED: experiment] bit 98 starts
# "Test\0", bit 138 holds the DPNID, bit 170 starts the same preset as client
# record 2, and the 56-bit packed transform at bit 32 is copied to bit 12 of the
# accompanying tag-0 body. [UNKNOWN] axis/rotation quantization and other fields.
RECORD_SIX = bytes.fromhex(
    "4d05000012d79639567dff005095cdd101a83e334628bda1b981a04cb5a5d1a1e5a5801cb195"
    "cd89e50108f81f0056008a00025800e40002feffffff01feffffff015a003a0002145c007800"
    "025e008c01026000020002620056010264006c000266008c010268008c01026a008c01026c00"
    "8c01026e007800020032000000def9628300000000000000000000000000000000b2c89681"
    "18000000926c65aac7e0731491410113"
)

# Tag-0 update (16 B) sent with record 6. [CONFIRMED: experiment] the 56-bit
# transform at bit 12 mirrors the spawn transform; rest [UNKNOWN].
RECORD_SIX_UPDATE = bytes.fromhex("002c716d9963d5f79fbffef39f02f83f")

# --- Periodic 37-byte game-state record (type 14 01, frame 1235 onward) -----
# [HYPOTHESIS] round clock; neither field is established as the HUD clock.
PERIODIC_RECORD_TYPE = b"\x14\x01"
PERIODIC_CNT = b"\x00\x08"  # big-endian 2-byte field, byte-exact from the capture
PERIODIC_CONST = b"\x00\x42"
PERIODIC_TAIL = bytes.fromhex("80b9")

# --- DP8 enumeration application data --------------------------------------
# Opaque 16-byte ApplicationData from the original host's enum response,
# identical over IPv4 and IPv6 (captures/hd2_lan_loopback.pcapng). DirectPlay uses
# the UDP reply's source endpoint for joining, not this blob. [UNKNOWN].
ENUM_APPLICATION_DATA = bytes.fromhex("0499c9a58d85c5003004200878da1300")

# --- Decoded player fields -------------------------------------------------
# Record bodies are LSB-first; bit offsets count from zero, least significant bit
# first, relative to the record body. Evidence: docs/reference/session-transport-31568.md
# "Player fields and round-start evidence".

# These unaligned DPNIDs both match DirectPlay frame 185. Slot zero preserves the
# observed ID for byte-exact compatibility with the first join.
CAPTURED_DPNID = 0x118CCFAA
JOIN_DPNID_BIT = 46
SPAWN_DPNID_BIT = 138
SPAWN_TRANSFORM_BIT = 32
UPDATE_TRANSFORM_BIT = 12
POSITION_BITS = 48
TRANSFORM_BITS = 56  # Position, then one byte that only the spawn record varies [UNKNOWN].
SPAWN_LOADOUT_BIT = 170
SPAWN_TAIL_BITS = 102  # After the equipment. [UNKNOWN]

# Africa1: spawns of the original server in captures/doors-original-2026-12-22e.pcap (frame 209)
# and captures/hd2_v4_loopback.pcapng (frame 951). [CONFIRMED: experiment]. How the original
# server picks one is [UNKNOWN]; this server gives the first free one.
SPAWN_TRANSFORMS = (0x437F4234C2C7F8, 0xFF7D563996D712)

JOIN_BODIES = (RECORD_ONE, RECORD_TWO, RECORD_THREE, RECORD_FOUR, RECORD_FIVE, RECORD_SIX)
JOIN_UPDATE_SEQUENCES = (0, 12, 70, 170, 270, 352)
SPAWN_SEQUENCE = len(JOIN_BODIES)
