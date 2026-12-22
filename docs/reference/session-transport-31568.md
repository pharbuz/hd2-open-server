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
end = N - (N - 3) % 4                   # end of the last whole word
decoded[i] = wire[i] XOR key[i % 4]     # for absolute offsets 3 <= i < end
decoded[i] = wire[i]                    # for i >= end: one to three bytes stay plain
checksum = sum(LE32(decoded[i:i+4]) for i = 3, 7, 11, ... while i+4 <= N)
wire[0:3] = LE24(checksum & 0xffffff)
```

The XOR is symmetric (encode == decode). The bytes from `end` on are outside both the mask and
the checksum [CONFIRMED: experiment]: all 28,769 datagrams of the two original-server captures
decode and re-encode exactly, and a debugger showed the client reading them unmasked. Until
2026-12-22 this project masked them too, which corrupted the last bytes of generated records.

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
| 11 | `00` | record count 0 (not masked) |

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

### Repetition of lost records

The original server repeats an unacknowledged reliable record unchanged behind a tag-0 record whose
sequence advances on every send (record 1 in frames 214, 218 and 223) [CONFIRMED: experiment].
`net/gamesession.py` does the same for the oldest unacknowledged record of each peer. Its timing,
0.25 s doubling to 2 s, is local policy; the original timing is [UNKNOWN]. An original client on
Windows joined, spawned and used doors although the first copy of every record from 1 on was
discarded [CONFIRMED: experiment, 2026-12-22]. A peer with more than 256 unacknowledged records is
dropped.

Skipping five low-order bits of frame 190's body and reading LSB-first exposes
`Africa1`, `Africa1_mp`, and the Allied/Axis role names; the layout is in
"Record 0 layout" below.

## Record 0 layout (2026-12-22)

The 483-byte body is five leading bits (`0x14 & 0x1f`) followed by byte-sized fields, read
LSB-first. Offsets below are bytes after those five bits. Evidence: aligning frame 190 with the
original server's configuration dump (`XDServer_*.txt`) and `mpmaplist.txt` of the same
installation. `net/session_config.py` rebuilds the captured datagram byte-for-byte from the
`mpmaplist.txt` entry. [CONFIRMED: experiment] for Africa1 deathmatch; no other map has been
observed on the wire.

| Offset | Field |
|---|---|
| 0–13 | [UNKNOWN] constant; 4–7 = `62 2b 52 16`, the rest zero |
| 14–63 | 25 × 16-bit settings: maxclients, pointlimit, roundlimit, roundcount, warmup, respawntime, allowrespawn, friendlyfire, autoteambalance, 3rdpersonview, spawnprotection, inversedamage, fallingdmg, [UNKNOWN] = 1, [UNKNOWN] = 1, allowvehicles, autorestart, coopdifficulty, cooplives (signed), allowcrosshair, spawnonstart, teamlives, maxfreq, maxping, maxinactivity |
| 64– | map name, NUL; map directory, NUL |
| | `ff ff ff ff 00 ff ff` [UNKNOWN] |
| | preset list as in `ALLOWEDPRESETS` (quoted, space separated), NUL |
| | `00` [UNKNOWN]; `u8` item count |
| | per item: `u16 item_id`, `u8 item_num`, `u8 ammo_num` (`ff` = attribute absent) |
| | `01`, `Test` NUL (the client's profile name in the capture), 3 bytes [UNKNOWN] |

Settings with distinctive values (32, 20, 3, 10, 5, 5, 100, 3, -1, 50, 300) are
[CONFIRMED: experiment]. The 0/1 flags between them are placed by the order of the dump only
[HYPOTHESIS]; the server keeps their captured values. No game-style field has been identified,
so only deathmatch maps are offered.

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

## Player fields and round-start evidence

Offsets below are relative to the **decoded record body**, not the UDP packet.
Bit offsets count from zero, least significant bit first.

| Reliable sequence | Capture frames | Evidence and implementation |
|---|---|---|
| 1 | 185 (DP8), 214, 218, 223 | **[CONFIRMED: experiment]** The u32 at bit 46 is `0x118CCFAA`, the DPNID assigned by DP8 Core `0xC2` in frame 185. Bit 78 starts the NUL-terminated DP8 name `Test`. The remaining roster/configuration data is opaque. |
| 2 | 232 | **[UNKNOWN]** The seven-byte body has no occurrence of that DPNID at any bit alignment. No player-specific field has been established; preserve it unchanged. |
| 3–5 | 356, 565, 778 | **[CONFIRMED: experiment]** Within these three 30-byte `14 01` bodies only bytes 5–11 vary; LE32 values at bytes 5 and 9 each advance by 40,000 per roughly five seconds. They also arrive before selection and are not spawn coordinates. Their exact clock semantics are unknown. |
| Client 2 | 950; `hd2-heartbeat-join.pcapng` 1957 | **[CONFIRMED: experiment]** The NUL-terminated preset begins at bit 69: `John (Smithy) Glesby` in the original (119 bytes), `Douglas Lauer` in the second trace (92 bytes). **[UNKNOWN]** Team enum and remaining loadout fields. The host copies the choice into the spawn record, see "Equipment". |
| 6 | 951, 953–954 | **[CONFIRMED: experiment]** Bit 98 starts `Test\0`, bit 138 holds the same u32 DPNID, and bit 170 starts the same preset as client record 2. The 56-bit packed transform at bit 32 is copied at bit 12 of the accompanying tag-0 body; subsequent client and server snapshots carry changing values in the same tag-0 region. **[UNKNOWN]** Exact axis/rotation quantization and other spawn payload fields. |

The host gives its first Africa1 slot the spawn transform `0x437F4234C2C7F8`
(frame 209 of `doors-original-2026-12-22e.pcap`) and the second one
`0xFF7D563996D712` (frame 951). How the original server picks one is [UNKNOWN].
It rewrites both occurrences of the
assigned identity and both copies of the transform; with the frame 951 position, records
0–6 match the capture byte-for-byte. The two game-session identities are
allocated by game UDP endpoint; no safe mapping to the separate DP8 endpoint
has yet been established. This does not synchronize players' entities with one
another. Slots are reclaimed after 30 seconds of game-transport inactivity.

**[CONFIRMED: experiment]** All 19,261 datagrams in the original game stream
belong to one client endpoint. The 37-byte `14 01` messages continue to advance
while only this peer is present; frame 987 (sequence 7) has a different field at
bytes 8–9 than the recurring body from frame 1235 (sequence 8). Sequence 100
(frame 19984, about 446 seconds after spawn) is a 14-byte `34 02` reliable body
bundled with an ordinary transform update; the following frames continue the
same update cadence. None of these observations establishes a round-start
message or what switches the stock HUD from `0:00`. The sampled original
server configuration also documents `roundlimit 0`; that does not prove a
waiting-for-players state. A scratch copy of HD2DS did not listen on the
requested LAN ports, so no additional two-player stock-server trace was obtained.

The host starts a **server-side** monotonic clock once two peers acknowledge
their spawn, and returns to waiting if a slot expires. Independent UDP tests
verify the two joins, distinct wire identities and transforms, reliable tick
sequencing, and that clock transition. The client HUD timer, team/loadout
application, and synchronized stock-client gameplay remain unverified. A new
stock capture with two players and a nonzero round limit is needed before
emitting any purported round-start packet.

## Player action requests (2026-12-22)

Entity message, LSB-first: `u5` 13, `u10` entity, then parts that each start with a `u5` kind;
kind 24 ends the list. Part 3 is an action: `u6` action, `s16` object number, `u8` parameter.
Field widths come from the client's reader at `0x5b1230` [CONFIRMED: static]. Bits after the last
field are not cleared by the game. Action 27 is using a door [CONFIRMED: experiment].

| Capture | Request, and reply with the same body | Finished record |
|---|---|---|
| `doors-original-2026-12-22e.pcap` 1499/1500/1529 | `0d80b1910000e009`: entity 0, action 27, object 36, parameter 0 | `8d04cc`: object 36, no parts, 0.73 s later |
| same, 2856/2857/2886 | `0d80b1850000e009`: object 33 | `2d04cc`: object 33, 0.78 s later |
| `hd2_v4_loopback.pcapng` 2749/2750/2780 | `0d80b1910000e009` | `8d044c`: object 36 |
| same, 3065/3066/3097 | `0d80b1850000e009` | `2d04cc`: object 33 |

* The original server returns the request body as its own reliable record and reports the finished
  movement 0.71 to 0.78 s later. In both captures every in-game reliable server record follows a
  tag-0 record in the same datagram. The server does the same.
* Earlier runs crashed the client at `0x0060232D`: the server masked the bytes after the last whole
  word (see "Wire transform"), so the client read object `0x4024` instead of 36
  [CONFIRMED: experiment, debugger].
* The server handles doors for one player: the reply names entity 0, as in the captures, and goes
  to the requesting client only. Other players and other actions need a two-client capture.
* Server record `8d8609` (entity 52, kind 19, frame 1027 of the first capture) is [UNKNOWN].

## Equipment (2026-12-22)

Client record 2 (from bit 69) and the spawn record (from bit 170) share this LSB-first part.
[CONFIRMED: experiment]: the spawn records of both original-server captures (frame 209 of
`doors-original-2026-12-22e.pcap`, frame 951 of `hd2_v4_loopback.pcapng`) are rebuilt exactly
from the client's choice, except for their last 102 bits.

| Bits | Field |
|---|---|
| 8 x (n + 1) | preset name, NUL |
| 31 | [UNKNOWN]; the server clears the lowest bit |
| 5 x 40 | fixed slots: `u16` network object, `u16` item, `u8` count; item `ffff` = empty, count 0 |
| 8 | number of further entries |
| 40 each | further entries, same layout |
| 257 | [UNKNOWN], copied by the server |

* The client sends object `ffff` and stack counts. The server gives each item its own object number
  (consecutive, from 37 in the first capture and 43 in the second) and splits stacks: the first
  piece stays in place, the others follow the list, last stack first (order seen in one capture).
* The byte after the 48-bit position differs between spawns (`43`, `ff`), but is `ff` in both
  accompanying tag-0 updates [UNKNOWN].
* The original server sent no reliable reply to the client's shots (type 1, 25 bytes).
* Replaying another preset's spawn record left the player unable to shoot. With the chosen
  equipment and the position from the first capture, shooting works (human at the client, 2026-12-22).
* The original server echoes the player's state in tag-0 updates; this server sends an empty one.

## Minimal host implementation (historical milestones)

1. Bind 31568 before DP8 join completes; accept the game UDP endpoint independently
   of the 31567 endpoint (game traffic can precede the DP8 CONNECT).
2. Implement the verified codec (checksum + XOR + record framing); use frames #55,
   #190, #201, #202, #214, #228/#230 as byte-exact fixtures.
3. First milestone: after Core join + client ACK `-1`, send the #190 datagram as
   reliable record 0, retry until the client ACKs (ACK 0, like #201/#202).
4. Then: accept client record 0, send the #214-style record 1, verify #224/#226
   progression; answer 11-byte probes separately.
