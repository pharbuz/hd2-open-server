# HD2 game-session transport (UDP port 31568) — decoded reference

Source: `captures/hd2_v4_loopback.pcapng` (original client 60207 <-> original server
31568). Decoded 2026-12-18 and verified against all 19,261 datagrams (9,453
client->server, 9,808 server->client).

## Summary

Port 31568 (= session port + 1) carries a SEPARATE HD2 transport — NOT DirectPlay,
NOT a DP8 signing preamble. The bytes `0x40`/`0x15` that looked like DP8 commands are
the high bytes of a **24-bit little-endian checksum**. Each datagram is XOR-obfuscated
with a length-derived key and carries a checksum.

## Wire transform + checksum (CONFIRMED)

For a UDP payload of length `N >= 12`:

```
x = 8 * (N - 12) + 5
key = [x & 0xff, (0xbc - (x >> 8)) ^ 0xff, 0x17, 0xcd]
decoded[i] = wire[i] XOR key[i % 4]     # for absolute offsets i >= 3
checksum = sum(LE32(decoded[i:i+4]) for i = 3, 7, 11, ... while i+4 <= N)
wire[0:3] = LE24(checksum & 0xffffff)
```

The XOR is symmetric (encode == decode). The 12-byte form's last wire byte is a
literal `00`, outside the checksum.

The separate **11-byte probe/echo form** uses fixed key `fd 42 17 cd` and the same
checksum rule; decoded offsets 3-10 are `02 00 <probe-id> <LE32 tick> <state-byte>`.
The responder increments the even probe ID by one and echoes tick and state.

## Client 12-byte ACK-only frame (CONFIRMED)

`40 ff fe cc 05 bc e8 f2 fa bc 28 00` (repeats 53x before server game data).

| Offset | Wire | Decoded |
|---|---|---|
| 0-2 | `40 ff fe` | LE24 checksum 0xFEFF40 (not a command) |
| 3 | `cc` | class `01` |
| 4-7 | `05 bc e8 f2` | `00 ff ff 3f` (varies with datagram length) |
| 8-10 | `fa bc 28` | ACK `-1` (LE24 - 0x400000). ACK 0/1 ack peer reliable records 0/1 |
| 11 | `00` | literal terminator |

Later samples: #201 `40 00 ff ...` -> ACK 0; #224 `40 01 ff ...` -> ACK 1.

## Record-bearing datagram (CONFIRMED)

First server response (frame 190, 501 bytes) — `15 3b 36 cc 4d ad e8 f2 b2 ad 28 cc ...`:

| Offset | Decoded |
|---|---|
| 4-7 | `00 ff ff 3f` |
| 8-10 | ACK `-1` |
| 11 | record count `1` |
| 12-13 | length/tag `0x078E` = 483 bytes (`>>2`), tag 2 (`&3`) |
| 14 | record byte `08` |
| 15-16 | reliable record sequence `0` (LE16) |
| 17 | record byte `40` |
| 18-500 | 483-byte application body (opening dwords `0x00000014`, `0xCA456C40`, `0x00000002`) |

Every record parses to its exact end using decoded byte 11 (record count) and a
6-byte header per record: `LE16 length/tag`, one class byte, `LE16 sequence`, one
byte `40`, then `length/tag >> 2` body bytes. Tag 2 records are ACK-tracked; tag 0
records use a separate advancing sequence. Do not rely on class byte `08` to detect
reliability (six tag-2 records carry `04`).

Skipping five low-order bits of frame 190's body and reading LSB-first exposes
`Africa1`, `Africa1_mp`, and the Allied/Axis role names (HYPOTHESIS: initial
map/session configuration).

## Ordered flow (CONFIRMED)

- **55-189**: client repeats ACK `-1`; one unanswered 11-byte probe at #152. First
  request precedes the DP8 CONNECT (#179). DP8 Core 0xC3 completes at #186 on 31567.
- **190/191/200**: server sends the same 501-byte reliable record 0 three times.
- **201-213**: client ACKs record 0, sends its own record 0 (34 bytes), then 20-byte
  tag-0 updates.
- **214/218/223**: server ACKs client record 0; 206-byte datagrams carry reliable
  record 1 bundled with a tag-0 record (sequence advances each send).
- **224-232**: client ACKs server record 1, sends client record 1, completes a
  probe/echo pair.
- **950-951 .. 20218**: client sends a 145-byte datagram with the player name; server
  replies 207 bytes. Steady state is bidirectional ~23-byte traffic plus probe/echo.

Port 31567 independently continues DP8 KeepAlive/SACK.

## Minimal host implementation (next step)

1. Bind 31568 before DP8 join completes; accept the game UDP endpoint independently
   of the 31567 endpoint (game traffic can precede the DP8 CONNECT).
2. Implement the verified codec (checksum + XOR + record framing); use frames #55,
   #190, #201, #202, #214, #228/#230 as byte-exact fixtures.
3. First milestone: after Core join + client ACK `-1`, send the #190 datagram as
   reliable record 0, retry until the client ACKs (ACK 0, like #201/#202).
4. Then: accept client record 0, send the #214-style record 1, verify #224/#226
   progression; answer 11-byte probes separately.
