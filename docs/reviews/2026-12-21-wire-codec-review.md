# HD2 server wire-codec review — 2026-12-21

Scope: every raw wire literal and protocol-parsing site in `src/hd2server/`, focused on
`net/gamesession.py` and `net/host.py` (the two modules with `bytes.fromhex` literals),
plus the parsing/validation quality of the whole `net/` layer.

Method: line-level inventory against the evidence base
(`docs/reference/session-transport-31568.md`, `docs/reference/session-handshake.md`,
`docs/protocol.md`, `docs/reverse-engineering.md`, `captures/hd2_v4_loopback.pcapng`).
Wire-compatibility is sacred: this review classifies sites, does **not** change bytes.

Confidence labels follow `AGENTS.md`: `[CONFIRMED: …]`, `[HYPOTHESIS]`, `[UNKNOWN]`.

## 1. Inventory

### 1.1 `net/gamesession.py` (13 `bytes.fromhex` sites)

The file already separates the codec (XOR/checksum/record framing — structured, confirmed)
from verbatim capture bodies (opaque), but the two are interleaved in one module and the
capture bodies carry only prose comments, not confidence labels.

**Codec / envelope constants — STRUCTURED `[CONFIRMED: experiment]`**
(session-transport-31568.md "Wire transform + checksum", "Client 12-byte ACK-only frame",
"Record-bearing datagram"):

| Site | Constant | Meaning | Evidence |
|---|---|---|---|
| :11 | `_ACK_RECORD_CLASS = 1` | decoded byte 3 = class | transport §ACK-only |
| :12 | `_HEADER_SIZE = 12` | datagram envelope size | transport §ACK-only |
| :13 | `_ACK_BASE = 0x400000` | ACK bias (`LE24 - 0x400000`) | transport §ACK-only |
| :14 | `_CHECKSUM_MASK = 0xFFFFFF` | 24-bit checksum mask | transport §transform |
| :15 | `_ACK_PREFIX = 01 00 ff ff 3f` | decoded bytes 3–7: class `01` + magic `00 ff ff 3f` | transport §ACK-only; magic verified constant across all captured frames |
| :16 | `_ACK_TERMINATOR = 0xCD` | decoded byte 11 on ACK-only frames (= wire `00` XOR key `0xCD`) | transport §ACK-only |
| :17 | `_RECORD_HEADER_SIZE = 6` | per-record header size | transport §record |
| :18 | `_RECORD_MARKER = 0x40` | record header byte 17 | transport §record |
| :19 | `_RELIABLE_TAG = 2` | `length_tag & 3` == 2 → ACK-tracked | transport §record |
| :20–22 | `_PROBE_SIZE`, `_PROBE_PREFIX`, `_PROBE_KEY` | 11-byte probe/echo form | transport §transform |
| :87–91 | `_JOIN_DPNID_BIT`, `_SPAWN_DPNID_BIT`, `_SPAWN_TRANSFORM_BIT`, `_UPDATE_TRANSFORM_BIT`, `_TRANSFORM_BITS` | bit offsets of known fields | transport §player fields |
| :86, :94 | `_CAPTURED_DPNID`, `_SPAWN_TRANSFORMS` | DPNID / sampled transforms | transport §player fields |

**Capture bodies — OPAQUE / MIXED** (verbatim bytes, structure partially unproven):

| Site | Constant | Category | Confidence | Evidence |
|---|---|---|---|---|
| :28–42 | `_RECORD_ZERO` (483 B) | OPAQUE | `[UNKNOWN]` (HYPOTHESIS: Africa1 deathmatch config) | frame 190 |
| :46–52 | `_RECORD_ONE` (180 B) | MIXED | u32 @ bit 46 = DPNID `[CONFIRMED: experiment]`; bit 78 = NUL-terminated name; rest `[UNKNOWN]` | frames 214/218/223 |
| :53 | `_RECORD_TWO` (7 B) | OPAQUE | `[UNKNOWN]` (no DPNID at any alignment) | frame 232 |
| :54 | `_RECORD_THREE` (30 B) | MIXED | bytes 5–11 vary; two LE32 advance +40000/5 s, clock semantics `[UNKNOWN]` | frame 356 |
| :55 | `_SMALL_UPDATE` (`fe bb`) | OPAQUE | `[UNKNOWN]` (tag-0 update body) | frames 214/232/356 |
| :56 | `_RECORD_FOUR` (30 B) | MIXED | as `_RECORD_THREE` | frame 565 |
| :57 | `_RECORD_FIVE` (30 B) | MIXED | as `_RECORD_THREE` | frame 778 |
| :58–64 | `_RECORD_SIX` (167 B) | MIXED | bit 98 name, bit 138 DPNID, bit 170 preset, bit 32 transform `[CONFIRMED: experiment]`; rest `[UNKNOWN]` | frame 951 |
| :65 | `_RECORD_SIX_UPDATE` (16 B) | MIXED | bit 12 = transform copy `[CONFIRMED: experiment]` | frame 951 |
| :70–76 | `_PERIODIC_RECORD_TYPE` (`14 01`), `_PERIODIC_CNT`, `_PERIODIC_CONST`, `_PERIODIC_TAIL` (`80 74`) | MIXED | type/fields byte-exact; `[UNKNOWN]` semantics (HYPOTHESIS: round clock) | frame 1235 |
| :82 | `_HEARTBEAT_BODY` (`fe 76`) | OPAQUE | `[CONFIRMED: experiment]` (client stalls without it); field meaning `[UNKNOWN]` | frame 215 |

### 1.2 `net/host.py` (2 `bytes.fromhex` sites)

| Site | Constant | Category | Confidence | Evidence |
|---|---|---|---|---|
| :38 | `_APPLICATION_GUID` | STRUCTURED | `[CONFIRMED: experiment]` | session-handshake.md, protocol.md §4 |
| :58 | `_ENUM_APPLICATION_DATA` (16 B) | OPAQUE | `[UNKNOWN]` (comment: identical IPv4/IPv6; DP8 joins by source endpoint, not this blob) | session-handshake.md enum response |

Inline magic numbers in `_handle_enum_query` (not `fromhex`, but raw literals):
`:147` `0x50` ApplicationDescSize, `:148` `0x01` DPNSESSION_CLIENT_SERVER, `:149` `0`
MaxPlayers, `:153–158` reserved-offset zeros — all named only by inline comment.

### 1.3 Other modules (for completeness — no `fromhex`)

- `net/core.py`, `net/reliable.py`: already structured (`struct.Struct`, frozen dataclasses,
  `IntEnum`/`IntFlag`, named packet-type constants). No raw `fromhex`; GUIDs held as `bytes`.
- `net/gamespy.py` / `net/gamespy_master.py`: already structured (`QUERY_PACKET`,
  `_CHALLENGE_HEADER`, `_GAME_KEY`, `_CHALLENGE_HEADER` named constants; `gs_encrypt`/`gs_encode`).

## 2. Findings (ranked)

### High — robustness against malformed input

**F1.** `gamesession._check_header` validates only `len >= 12` and `decoded[3] == 1`; it does
not check the magic `decoded[4:8] == 00 ff ff 3f`. A datagram whose checksum happens to be
self-consistent but whose class/magic is wrong is silently parsed as a record frame.
Fix: assert class **and** magic (verified constant across all captured frames) and raise the
module's error type. (Correctness is unaffected — only rejection of invalid input tightens.)

**F2.** `gamesession` signals truncation/format errors with bare `ValueError`, while `host.py`
already catches `(ValueError, StructError)` because `struct.Struct.unpack` raises
`struct.error`, not `ValueError`. When `gamesession` adopts `struct.Struct` for the envelope
and record header, `struct.error` could escape `datagram_received`'s `except ValueError`.
Fix: a single `DecodeError(ValueError)` subclass for all codec rejections; transport catches
only that (or `ValueError` as today), never a bare `struct.error`/`IndexError`.

### Medium — architecture / readability

**F3.** Opaque capture bodies (`_RECORD_ZERO`…`_RECORD_SIX`, `_SMALL_UPDATE`, `_PERIODIC_*`,
`_HEARTBEAT_BODY`, plus the transform/bit-offset constants) live inline in `gamesession.py`
with prose-only provenance and no confidence label. They are replay data, not logic.
Fix: move to `net/replay_records.py` with capture file + frame provenance and
`[UNKNOWN]`/`[HYPOTHESIS]`/`[CONFIRMED: …]` labels; `gamesession.py` re-imports them so its
public surface (and the golden tests) are unchanged.

**F4.** The datagram envelope and per-record header are hand-sliced with `int.from_bytes`
and literal offsets (`encode_record`, `encode_datagram`, `encode_ack`, `extract_ack`,
`parse_records`, `decode_probe`). These are the *understood* parts of the format and deserve
precompiled `struct.Struct`s: `<3sB4s3sB` (checksum, class, magic, ack-LE24, count) and
`<HBHB` (length/tag, class, sequence, marker). Fix: two module-level `Struct` constants.

**F5.** `host._handle_enum_query` packs inline magic numbers (`0x50`, `0x01`, `0`, …). Fix:
named constants (`APPLICATION_DESC_SIZE`, `DPNSESSION_CLIENT_SERVER`, `MAX_PLAYERS`).

**F6.** `host._ENUM_APPLICATION_DATA` is opaque with no confidence label and no capture-frame
provenance. Fix: keep the bytes, add `[UNKNOWN]` label + provenance, or move to
`replay_records.py` alongside the other verbatim captures.

### Low / evaluated-and-not-adopted

**F7.** `WireMessage` `typing.Protocol` (encode/decode). Evaluated: the only two candidate
users (`Probe`, `Record`) have *different* envelopes — `Probe` is a full 11-byte XORed
datagram, `Record` is a 6-byte-header + body fragment carried inside a datagram. A shared
protocol would force a `decode` contract that neither honours naturally. Not adopted; the
module-level pure codec functions + frozen dataclasses are the idiomatic stdlib fit.

**F8.** Dispatch table for `datagram_received` if/elif chains. Evaluated: `host.py` has a
3-branch classifier (enum-query / DFRAME / CFRAME), `gamesession` a 2-branch (probe / record).
Both are readable and stable; a table adds indirection without removing ambiguity. Not adopted.

**F9.** `_APPLICATION_GUID` as `uuid.UUID(bytes_le=…)`. Evaluated: the GUID is only ever
compared/sent as a raw 16-byte blob (byte-exact); the repo's documented string form
(`82b0e52a-a0cf-d411-…`) is the raw-hex hyphenation, not the canonical `bytes_le` parse, so
round-tripping through `uuid.UUID` would risk a silent re-serialisation. Not adopted; kept as
a named `bytes` constant.

## 3. Refactor plan (adopted vs proposed)

Adopted (safe, byte-preserving, each its own green commit):
1. Extract replay bodies → `net/replay_records.py` (F3, F6). Pure move + labels.
2. `struct.Struct` envelope + record-header codec in `gamesession.py` (F4).
3. `DecodeError(ValueError)` + class/magic header validation (F1, F2).
4. Named DP8 enum-response constants in `host.py` (F5).
5. Golden tests: pin header constants and the new malformed-input rejections; every existing
   byte-exact capture test must pass unchanged.

Proposed (documented, not implemented — no evidence to justify a change yet):
- Decoding the `14 01` periodic record's clock fields, the `fe76` heartbeat, and the join
  records' remaining opaque bytes → backlog B2/B6 (needs a 2-player original-server capture).

## 4. Verification

- `uv run python tools/check.py` must stay green after every commit (134 tests + Black/Ruff/mypy).
- Golden byte assertions in `tests/test_gamesession.py`, `tests/test_host.py`,
  `tests/test_core.py`, `tests/test_reliable.py` are unchanged.
- Live-client validation is out of scope for a byte-preserving refactor; interop claims remain
  at their existing verification level (see `STATUS.md`).
