"""Bytes recorded from the original server, which the tests compare the server's own with.

Every field has a name in ``docs/reference/message-fields.md``. The recordings are not in the
repository; the comments name them. Never change a byte here to make a test pass.

``RECORD_ZERO`` is a whole UDP datagram, masked and with its checksum. The others are the bodies
of records.
"""

from __future__ import annotations

# The settings of a session, frame 190 of captures/hd2_v4_loopback.pcapng: reliable record 0 with
# a body of 483 bytes. See net/session_config.py.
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

# The roster that a freshly started server sent to its first client on Africa1
# (captures/original-join-leave-2026-12-22.log): the player "Anna", then the state of the map.
ROSTER = bytes.fromhex(
    "b402000060804cdfad49909b5b18c0ffffff3f0000000000000060f51f000018111111910000b00300b00500"
    "b00700b00900b00b00b00d00b0ffff810e00b01100b01300b01500b01700b01900b0ffff6b00c07600c07e00"
    "c08600c08e00c09600c0feff6f02009b0200bb0200db0200fb02001b0300fbffbf0c006c0d00ec0d006c0e00"
    "ec0e006c0f00ecffff3e00b04100b04300b04500b04700b04900b0ffffa7"
)
# The items of Africa1 once more, as the server sends them when a round begins again
# (captures/original-two-clients-round-end-2026-12-22.log). Five of its six lists change places
# from round to round; the numbers in them stay the same. The last four bits are garbage.
WORLD_RESET = bytes.fromhex(
    "2d050000b00300b00500b00700b00900b00b00b00d00b0ffff5b141c00602300602700602b00602f00603300"
    "60ffff37296800c07600c07e00c08600c08e00c09600c0feff6f533001804d01805d01806d01807d01808d01"
    "80fdffdfa82003005b03007b03009b0300bb0300db0300fbffbf55c10700360800760800b60800f608003609"
    "00f6ffff0c"
)

# From the same recording: the snapshot without objects (2 B) bundled with each join record and sent alone every ~50 ms.
# [CONFIRMED: experiment] the client treats its absence as a connection problem.
SMALL_UPDATE = bytes.fromhex("febb")

# Record 6 of captures/hd2_v4_loopback.pcapng: the player appears.
RECORD_SIX = bytes.fromhex(
    "4d05000012d79639567dff005095cdd101a83e334628bda1b981a04cb5a5d1a1e5a5801cb195"
    "cd89e50108f81f0056008a00025800e40002feffffff01feffffff015a003a0002145c007800"
    "025e008c01026000020002620056010264006c000266008c010268008c01026a008c01026c00"
    "8c01026e007800020032000000def9628300000000000000000000000000000000b2c89681"
    "18000000926c65aac7e0731491410113"
)

# The new player's state, sent with record 6 in the same recording.
RECORD_SIX_UPDATE = bytes.fromhex("002c716d9963d5f79fbffef39f02f83f")
