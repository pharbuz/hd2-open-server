"""Verbatim HD2 game-session and enumeration captures used for byte-exact replay.

This module is *data*, not logic: it holds the raw bytes the server reproduces from the
original client/server loopback capture (``captures/hd2_v4_loopback.pcapng`` and the DP8
enumeration in ``captures/hd2_lan_loopback.pcapng``) plus the field offsets decoded from
them. Confidence labels follow ``AGENTS.md``.

Two shapes live here:

* ``RECORD_ZERO`` is a **full UDP datagram** (501 bytes, frame 190) — the server sends it
  verbatim, wire-XOR and checksum included.
* ``ROSTER``, ``RECORD_SIX``, ``RECORD_SIX_UPDATE`` and ``SMALL_UPDATE`` are **record bodies**;
  ``net/messages.py`` takes the undecoded parts of its messages from them.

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

# --- Join record bodies ----------------------------------------------------

# The roster a freshly started original server sent to its first client on Africa1
# (captures/original-join-leave-2026-12-22.log). After the player "Anna" it holds the state
# of the world: the map's items and their object numbers. [UNKNOWN] beyond that.
ROSTER = bytes.fromhex(
    "b402000060804cdfad49909b5b18c0ffffff3f0000000000000060f51f000018111111910000b00300b00500"
    "b00700b00900b00b00b00d00b0ffff810e00b01100b01300b01500b01700b01900b0ffff6b00c07600c07e00"
    "c08600c08e00c09600c0feff6f02009b0200bb0200db0200fb02001b0300fbffbf0c006c0d00ec0d006c0e00"
    "ec0e006c0f00ecffff3e00b04100b04300b04500b04700b04900b0ffffa7"
)
_ROSTER_WORLD_BIT = 196
WORLD_STATE_BITS = 1098  # Up to and including the closing u5 19.
WORLD_STATE = int.from_bytes(ROSTER, "little") >> _ROSTER_WORLD_BIT & (1 << WORLD_STATE_BITS) - 1
# Here the original server adds one zero bit for every player who is in the game.
WORLD_STATE_SOLDIER_BIT = 33

# The same items on Africa1 once more, as the original server sends them when a round begins again
# (captures/original-two-clients-round-end-2026-12-22.log). Five of its six lists change places
# from round to round; the numbers in them stay the same. The last four bits are garbage.
WORLD_RESET = bytes.fromhex(
    "2d050000b00300b00500b00700b00900b00b00b00d00b0ffff5b141c00602300602700602b00602f00603300"
    "60ffff37296800c07600c07e00c08600c08e00c09600c0feff6f533001804d01805d01806d01807d01808d01"
    "80fdffdfa82003005b03007b03009b0300bb0300db0300fbffbf55c10700360800760800b60800f608003609"
    "00f6ffff0c"
)

# Snapshot without objects (2 B) bundled with each join record and sent alone every ~50 ms.
# [CONFIRMED: experiment] the client treats its absence as a connection problem.
SMALL_UPDATE = bytes.fromhex("febb")

# Record 6 (167 B, the spawn record). net/messages.py replaces the slot, the position, the
# name, the DPNID and the equipment. [UNKNOWN] the first 17 and the last SPAWN_TAIL_BITS bits.
RECORD_SIX = bytes.fromhex(
    "4d05000012d79639567dff005095cdd101a83e334628bda1b981a04cb5a5d1a1e5a5801cb195"
    "cd89e50108f81f0056008a00025800e40002feffffff01feffffff015a003a0002145c007800"
    "025e008c01026000020002620056010264006c000266008c010268008c01026a008c01026c00"
    "8c01026e007800020032000000def9628300000000000000000000000000000000b2c89681"
    "18000000926c65aac7e0731491410113"
)

# Snapshot (16 B) sent with record 6: the new player's state.
RECORD_SIX_UPDATE = bytes.fromhex("002c716d9963d5f79fbffef39f02f83f")

# The state in RECORD_SIX_UPDATE without the object list around it.
SPAWN_STATE_BITS = 105
SPAWN_STATE = int.from_bytes(RECORD_SIX_UPDATE, "little") >> 10 & (1 << SPAWN_STATE_BITS) - 1
SPAWN_STATE_POSITION_BIT = 3
SPAWN_TAIL_BITS = 102


def fall_report(
    slot: int, damage: int, part: int = 0, kind: int = 0, by: int | None = None
) -> bytes:
    """The client's report as the scripted clients sent it to the original server."""
    value = 13 | slot << 5 | 17 << 15 | damage << 20 | kind << 30 | part << 34
    value |= (slot if by is None else by) << 38 | 24 << 48 | 19 << 53
    return value.to_bytes(8, "little")
