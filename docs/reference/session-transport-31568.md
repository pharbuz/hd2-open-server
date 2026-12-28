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

For a UDP payload of any length `N` (8 bytes and more observed):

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

The **11-byte probe/echo form** follows the same formula (its key is `fd 42 17 cd`); decoded
offsets 3-10 are `02 <connection> <probe-id> <LE32 tick> <state-byte>`.
The responder increments the even probe ID by one and echoes tick and state.

## Client 12-byte ACK-only frame (CONFIRMED)

`40 ff fe cc 05 bc e8 f2 fa bc 28 00` (repeats 53x before server game data).

| Offset | Wire | Decoded |
|---|---|---|
| 0-2 | `40 ff fe` | LE24 checksum 0xFEFF40 (not a command) |
| 3 | `cc` | class `01` |
| 4 | `05` | connection number, see below; 0 for the first client |
| 5-7 | `bc e8 f2` | `ff ff 3f`, constant |
| 8-10 | `fa bc 28` | ACK `-1` (LE24 - 0x400000). ACK 0/1 ack peer reliable records 0/1 |
| 11 | `00` | record count 0 (not masked) |

Later samples: #201 `40 00 ff ...` -> ACK 0; #224 `40 01 ff ...` -> ACK 1.

## Record-bearing datagram (CONFIRMED)

First server response (frame 190, 501 bytes) — `15 3b 36 cc 4d ad e8 f2 b2 ad 28 cc ...`:

| Offset | Decoded |
|---|---|
| 4 | connection number `00` |
| 5-7 | `ff ff 3f` |
| 8-10 | ACK `-1` |
| 11 | record count `1` |
| 12-13 | length/tag `0x078E` = 483 bytes (`>>2`), tag 2 (`&3`) |
| 14 | record byte `08` |
| 15-16 | reliable record sequence `0` (LE16) |
| 17 | record byte `40` |
| 18-500 | 483-byte application body (opening dwords `0x00000014`, `0xCA456C40`, `0x00000002`) |

Every record parses to its exact end using decoded byte 11 (record count) and a
6-byte header per record: `LE16 length/tag`, one class byte, `LE16 sequence`, one
marker byte (`40` or `c0`, see "Round end and restart"), then `length/tag >> 2` body bytes. Tag 2 records are ACK-tracked; tag 0
records use a separate advancing sequence. Do not rely on class byte `08` to detect
reliability (six tag-2 records carry `04`).

### Connection number [CONFIRMED: experiment, 2026-12-22]

The server gives each client a number in the last byte of its DirectPlay connect-info reply (the
"reply data" of Core `0xC2`). It is byte 4 of every datagram in both directions and also the
player's slot. The original server finds the player by this number alone. It counts upwards: nine
clients got 0-8, and after number 1 had left the next client got 2. Once, 41 s after 0 had left and with 5 as the highest, the next client got 0 [CONFIRMED: experiment, 2026-12-24]; the rule is [UNKNOWN]. This server always counts on
and begins again after 31, and
in addition drops datagrams from another IP address than the DirectPlay connection's (local policy).

### Fragments [CONFIRMED: experiment, 2026-12-22]

A datagram with more than 500 bytes after its checksum is sent in pieces: checksum, `0x80 | index`,
LE32 packet number with bit 31 set in the last piece, up to 500 bytes. Packet numbers count up per
server. The reassembled data starts at byte 3 of the original datagram. Record 0 reaches this size
with the second player in its list, a roster with the first player in the game. Fragments from a
client were never seen and are ignored.

### Repetition of lost records

The original server repeats an unacknowledged reliable record unchanged behind a tag-0 record whose
sequence advances on every send (record 1 in frames 214, 218 and 223) [CONFIRMED: experiment].
`session/host.py` does the same for the oldest unacknowledged record of each peer. Its timing,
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
installation. `session/settings.py` rebuilds the captured datagram byte-for-byte from the
`mpmaplist.txt` entry. [CONFIRMED: experiment] for Africa1 deathmatch. The original server was
also recorded on the seven other deathmatch maps; their record 0 was not compared.

| Offset | Field |
|---|---|
| 0–13 | zero, except 4–7: a `u32` that differs in every run of the original server and grows with the time of its start, the random seed [CONFIRMED: static]; this server sends a random number per map |
| 14–63 | 25 × 16-bit settings: maxclients, pointlimit, roundlimit, roundcount, warmup, respawntime, allowrespawn, friendlyfire, autoteambalance, 3rdpersonview, spawnprotection, inversedamage, fallingdmg, floodprotect, one without a name, allowvehicles, autorestart, coopdifficulty, cooplives (signed), allowcrosshair, spawnonstart, teamlives, maxfreq, maxping, maxinactivity |
| 64– | map name, NUL; map directory, NUL |
| | `u8` planes of the Axis, of the Allies, `u8` percent of players of the Axis, of the Allies, `ff` none (`objectives.md`); `u8` 0 mode; `u16` `ffff` [CONFIRMED: static] |
| | preset list as in `ALLOWEDPRESETS` (quoted, space separated), NUL |
| | `u8` 0 number of objectives (`objectives.md`) [CONFIRMED: static]; `u8` item count |
| | per item: `u16 item_id`, `u8 item_num`, `u8 ammo_num` (`ff` = attribute absent) |
| | `u8` number of players; per player: name, NUL, `u2` side, `u5` rank (`message-fields.md`) |
| | `u5` 19, the end of the message |

Settings with distinctive values (32, 20, 3, 10, 5, 5, 100, 3, -1, 50, 300) are
[CONFIRMED: experiment]. The order of the flags between them is that of the program's commands
[CONFIRMED: static]; the server keeps their captured values. The `u32` at 12 is the game style, 0 for
deathmatch [CONFIRMED: static], 1 for occupation (`occupation.md`), 2 for objectives (`objectives.md`) [CONFIRMED: experiment].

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

## Session messages [CONFIRMED: experiment, 2026-12-22]

Source: the original server in LAN mode on Africa1 deathmatch with two to nine scripted clients that
repeat a real client's messages. Recordings (local, git-ignored), as decoded text logs:

| File in `captures/` | Content |
|---|---|
| `original-two-clients-actions-2026-12-22.log` | two players, movement and every action number |
| `original-join-leave-2026-12-22.log` | join before the first player spawned, leave, rejoin |
| `original-nine-clients-2026-12-22.log` | nine clients: numbers, teams, spawn positions |
| `original-real-shots-2026-12-22.log` | reliable states of a real client, repeated by a scripted one |
| `original-chat*-2026-12-22.log` | chat lines of a real client, repeated by three scripted ones |
| `original-leave-2026-12-22.log` | a client leaves; also the DirectPlay frames |
| `original-eighteen-clients-2026-12-22.log` | eighteen clients: the count in the LAN list |
| `own-server-two-real-clients*-2026-12-22.log` | two real clients on this server, five sessions |
| `original-hits-*-2026-12-22.log` | hits, deaths, scores and respawns: up to sixteen scripted clients; columns are time, client, direction, bytes |
| `own-server-kill-respawn-2026-12-22.log` | two real clients on this server shoot each other |
| `original-two-clients-round-end-2026-12-22.log` | round end by time, scripted clients |
| `original-rounds-point-limit*-2026-12-22.log` | round end by points, new lives in every phase, a late joiner |
| `original-real-client-rounds*-2026-12-22.pcapng` | a real client through five round ends, subtypes 6 and 7 |

The byte-exact tests are in `tests/session/`.

All fields are read LSB-first. A reliable body is a `u5` type, its fields, and a closing `u5` 19; the
rest of the last byte is garbage.

The tables of all types, subtypes and parts are in `message-fields.md`.

**Order.** First client: record 0, roster, round started, team, spawn. Later clients get no "round
started"; the clock tells them the round's time. Automatic teams: the smaller team, team 1 if equal.
A choice of the team during the game is answered too, with message 14 (recorded in occupation; in the program it does not depend on the style [CONFIRMED: static]).

**Clock (8).** Per player in the game `u6` slot and the 46-bit score; `u6` 33; `u32` round time and
`u32` map time in ms; the sum of all scores in the same form; 82 zero bits, which are the
second team's score and four numbers of the occupation style (`occupation.md`). In deathmatch the sum covers both teams: 75 of 75
recorded clocks. Sent about every 5.05 s. The map time is ahead by 10,100 ms with
`warmup 10`. The round time stops at the round limit (`roundlimit` 1: 60,000 ms). This is what drives
the timer in the client; there is no separate message that starts it. The client shows
`roundlimit` minutes minus the round time, in deathmatch only on the scoreboard ("Pozostały czas",
key S) and on the equipment screen [CONFIRMED: experiment].

**Chat (3, 4).** In deathmatch the original server returns each line to every client, the sender
included. Bit 101, just before the text, is set for "say to team"; such a line also reached a player
of the other team, and the client shows `<TEAM>` in front of it. Whom the server sends it to in
team styles is [UNKNOWN]. The `u32` before that bit varies; the client ignores it [CONFIRMED: static]. A truncated
message gets no answer; an empty line was passed on in one run and not in another, and this server
drops it. The original server believes the slot in the message; this one requires the sender's own.
How the client treats `%` in a line is [UNKNOWN].

**Server probes and the ping** [CONFIRMED: static, a recorded real client]. Both sides send a probe every 2 s (0x7A71C0). After the class
and the connection come one bit that tells an answer, 8 bits for the number and 32 for the time in ms (0x7A8AB0), so the first byte
is even in a question; the last 7 bits were `0100000` in every one. The other side returns it with the bit set. The time that this
took, at least 1 ms, serves the original for repeating lost records and for `maxping` (below). The *ping of the score* is something else: half of the round trip
that DirectPlay reports (0x789B60); a real client on the same computer had 1 to 5. This server shows half of the last
answered probe's time, not smoothed; an answer that comes after the next question does not count. The totals have ping 0 on both.

**Removing players (17)** [CONFIRMED: static 0x786320, a recorded real client]. Every 3 s the original looks at everybody in the game:

- `maxping` (ms, 0: off): each time the last probe took longer, the player is counted; the count never goes down, and from the third on the
  notice goes out with reason 2, at every look.
- `maxinactivity` (s, 0: off, 300 unless set): nothing done for so long, dead or alive, brings reason 3 and starts the time again. What counts:
  appearing, walking or turning (0x534220), shooting and other actions of a living player (0x53A120), and a line of chat (0x77FA50).
- Three kills of the own team, 10 points less each, bring reason 1 (0x788E80). In deathmatch there are no such kills. The administrator's
  command brings reason 0.

The server only sends the notice, to everybody. The client named in it ends its DirectPlay connection itself: recorded 5.7 s later, and
the notice came 300.3 s after the player's last turn. A client that stays is not removed by force, here neither. This server does the same for
the ping and for inactivity; it hears of a new direction up to a second late. Differences, or not checked on the original:

- A driver is active while the car moves, and anybody in a car or behind a gun when it fires or the player looks elsewhere.
- Doors, seats, moves in the equipment and a change of stance do not count by themselves.
- An answer that comes after the next probe (2 s) is ignored, so the last time in range stays and counts again at the next look.

**Roster (21).** `u1` 1, `u8` count, then per player in the order of joining: `u32` DPNID, name, NUL,
`u32` slot (`ffffffff` if not in the game), the 46-bit score as in the clock. A player in the game adds three
`f32` for the position, three for the direction, the equipment with an empty name and the present
health, its pieces grouped by stack, a `u8` 0 and 256 zero bits. A dead player has
health 0 and nothing in the hands. The state of the map follows
(`map-objects.md`).

**Spawn (type 13).** `u5` 13, `u10` number of the map's first start position, `u2` 0, `u8` slot twice, position `u16` x, `u1` height present, `u15`
y, `u16` z, `u8` heading, 9 zero bits (no pitch, no chosen place); then from bit 98 name, DPNID and equipment. Sent to everybody
behind the player's first state. The server picks a random free start position of the map
(`map-objects.md`). `session/maps.py` lists the 16 points seen on Africa1, for use without the game's files.

**Round end and restart.** Recorded with the original server for the time limit and the point limit
(both end the round in the same way); times are after the round end.

| Time | Server sends | Client |
|---|---|---|
| 0 | clock with the final round time, then 13 | shows the scoreboard |
| to 5.1 s | clocks with that round time; the map time runs on | may still ask for a new life and gets it |
| 5.0-5.1 s (once 7.9 s) | 7, the world state (type 13), 12 | black screen, then "Rozgrzewka" (warm-up) counting down |
| to 15.3 s | no clocks | a client without a life may choose equipment and gets a spawn |
| +10.2 s | 11, round started | sends 1 with its old equipment by itself, gets 3 |

* **Round bit.** From 7 (or 6) on, the last byte of every record header changes from `40` to `c0`, at the
  next restart back to `40`, and so on, in both directions. The client changes its own after it has
  handled the message. A repeated older record gets the new marker as well. Sequence numbers and
  acknowledgements go on. A client that joins later starts with `40`, so the marker belongs to the
  connection.
* **Scores** stay during the break and the warm-up (a late joiner's roster has them) and are 0 from the
  first clock of the new round. The point limit counts one player's points in deathmatch.
  Kills and falls count also while a round is over, until 7; from then to 11 they do not
  [CONFIRMED: experiment, 2026-12-25: 2 s and 4 s after a round's end on Africa1, deathmatch and objectives;
  the same assumed for occupation].
* **Roster in the warm-up.** Players of the last round are listed with full health and no equipment.
* **World state.** The items of a fresh Africa1 as in the roster; five of the six lists change places
  from restart to restart. Object numbers begin again. It does not
  depend on the number of players (one to three). This server always sends the order of `items.dat`.
  On a map without guns and cars the original sends no such record (Czech1, Czech2: 7, then 12), and neither does this server; it sent an empty one until 2026-12-24.
* **Scripts.** Burma1 sends more at a restart: before 7 the doors that stand open (`u5` 13, `u10` door, `u3` 0: `ad094c`),
  after it the calls of the scripts that all begin again. Each is `u5` 4, `u9` number of the function and its arguments:
  95 `FRM_SetOn` (name, NUL, `u1`), 184 `WEATHER_SetOn` (`u1`), 185 `SetCount` (`u32`), 186 `SetSpeed` (`f32`),
  189 `SetSize` (2 x `f32`), 190 `SetColorIn` and 191 `SetColorOut` (4 x `u8`). The sounds come before the guns, the rain after 12.
* **6 instead of 7** [CONFIRMED: experiment, `original-map-change-*-2026-12-23.log`] comes when `-roundcount` rounds have ended
  on the map, and names the next `-mapname`, the same one if there is only one. It has the bytes of record 0 from the map's
  name to the items. Then follow the doors and sounds in one record, the guns, 20, 12 with the old teams, the rain; 10.3 s after 6
  comes 11. The marker flips as with 7. A client does not report the map as loaded (9): it chooses its team (5) and its equipment (0)
  as if it had just joined. Everything sent for this is byte-exact for Burma1, but for unused bits at the end.
  The list of things (20) has the wires here as at a restart (recorded on Arctic3); on a map with wires 6 was never recorded [HYPOTHESIS].
  A real client does the same when the next map is a different one (Africa1, Burma1, Africa5, Africa1 on this server); it is
  silent for about a second while it loads.
* **Normandy** also gets script calls: the door record is followed by the speed of the weather, later come `FRM_SetOn` 0 for the
  three lights of the lighthouse with the size of the weather, then its count and colours, one call per 0.1 s. The
  weather is never switched on. This server sends the three lights, not the weather; a client that joins later does not get them from the original either.
* **Clients still loading** (record 0 received, no 9 yet) get nothing when the map changes. One that then reports the
  number of things of the old map never gets a roster; one that reports that of the new map does, with marker `40`
  [CONFIRMED: experiment, scripted clients]. A real client does report the old map (101 things of Burma1 after the change to
  Africa1); without an answer its player stands on the old map with no equipment to choose, and so too when the server drops it
  [CONFIRMED: experiment, real client on this server, 2026-12-27]. **This server differs on purpose**: it keeps what everybody is told
  from the change on, and answers the report with the roster of the old map without soldiers, then with all that was kept. The real client
  then loads the new map and its player chooses and plays (two real clients, Africa1 to Burma1; with objectives one, Burma2 to Africa1, as far as the choice). A roster of the new map after 6 does
  not work: the client opens the choice twice and is stuck. With the same map once more the client just gets its roster.
  A client with another number on an unchanged map is dropped; the original never answers it. The states of the cars begin 0.4 s after "next map" for everybody who was in the game, before any client has loaded it
  [CONFIRMED: experiment, two clients taken from Normandy to Africa5 on 2026-12-23], and so they do here. A client that has not asked for record 0 yet gets that of the new map.
* A client that finishes loading during the break gets the roster as always, no 13, then the clocks, 7 and what follows
  [CONFIRMED: experiment, three scripted clients on Africa5, occupation, 2026-12-27]; so it does here.
* This server ignores kills for the score between the round end and the next start; what the original
  server does is [UNKNOWN].

## Player states [CONFIRMED: experiment, 2026-12-22]

Tag-0 bodies: `u1` direction (1 from a client), then `u9` object and its state, repeated; object 511
ends the list. A player's object number is the slot. A state is

* `u1` moved, then: `u1` position changed (`u1` 1 = relative: 7, flag + 7, 7 bits; 0 = absolute: 16,
  flag + 15, 16), `u1` velocity (8, flag + 8, 8), `u1` direction changed (relative 5, flag + 5, 5 or
  absolute 10, flag + 10, 10), `u2` mode;
* `u1` events, then a list of `u2`: 0 action (`u5` number), 1 without fields, 2 with `u1`, 3 end;
* `u1` item, then `u9` the object held.

The absolute widths are Africa1's and depend on the size of the map. A position `q` is
`origin + q * step` per axis, fitted to 31 positions with an error below 4 mm (`session/maps.py`).

The lowest two bits of the item are the stance: 0 standing, 1 lying, 2 crouching [CONFIRMED:
experiment]; 12, 13 and 14 with a weapon in the hands. A relative position is the way since the previous
state, -0.3 to 0.3 m in 7 bits, fitted to 141 stretches between absolute positions (median error 2 cm).

A client sends three `f32` for the direction of a shot (length one, spread included), the position of
the muzzle in map coordinates, a `u8` time since the previous shot in 0.1 s and an
optional `u4` (the strength of a throw) after the actions 2-9 and 16, and `u16`, `u8` after action 5 (a weapon was loaded: the magazine that is used up and gone from the bags, 65535 if
none is, and the rounds now in the weapon; the server takes it out of the equipment too, and ignores a magazine the player does not have; the weapon is loaded all the same
[CONFIRMED: experiment, 2026-12-24, `docs/reference/occupation.md`, "Boxes with supplies"]). The original server
passes the aim on for 4, 6, 7 and 16 only. All 25,748 recorded bodies parse, except two about object
41 of the map.

**Reliable states.** A real client sends idle and movement states in tag-0 records but every state
with an event in a reliable record of class 4; other reliable messages have class 8. Repeating such
records to the original server gave both players a tag-0 state of the shooter with the event 0.03 to
0.3 s later: `01...fdfd7706ff01` (25 bytes, a shot) became action 2 without its aim, `01483883ff`
action 1, `01483b83ff` action 13, `01484101a0...cfe03` action 5 with its values. No reliable record
followed, except once the unexplained `8d8609` (object 52) after a shot.

The original server sends everybody the full states of all players, their own included. This server
passes each state on to the *other* players as it is, without the aim where the original leaves it
out. A client may only get states of players it knows: they follow the acknowledgement of the roster
or spawn record that introduced the player.

All 4,054 tag-0 and 100 reliable states of two real clients parse (2026-12-22).

**Actions by item** [CONFIRMED: experiment, a real client on the original server,
`original-knife-grenades-mine-2026-12-22.pcapng`]:

| In the hands | Actions |
|---|---|
| knife | 1 when the swing begins, 8 with the aim 0.25 s later; the original passes 8 on without the aim |
| grenade | 1 key pressed, 14 pin out, 6 throw with the aim and in the `u4` the strength 1-15, 0 hands ready |
| anything, "quick grenade" key | 16 preparation (aim zero, `u4` strength), 4 throw about 1.5 s later, `u4` strength |
| mine | part 3 action 17 and state action 1; 2 s later the server announces the mine with a message of type 12 |
| nothing | the client sends nothing |

The absolute direction is three angles, not a vector: `u10` yaw = (v / 511.5 - 1) * pi, then pitch and roll
[CONFIRMED: experiment].

**Items moved in the equipment** [CONFIRMED: experiment, same recording]. The client sends an entity message for
its own slot, the original server returns the same fields to everybody, the sender included:

| Part | Fields |
|---|---|
| 7 move | `u16` object, `u3` from, `u3` to, `u4` which item of the place, 0, flag + `u10` other entity ("Things of the dead" below) |
| 8 exchange | `u16` object that leaves the hands, `u16` object that comes, `u3` 3, `u3` 1, flag + `u10` |

Examples: `0d80c30290013c01` takes object 44 out of the bags; `0d00c402d002b0c013` exchanges it for 45. Objects are
those of the spawn record. What is in the hands decides what a shot or a blow does. 

**Things of the dead** [CONFIRMED: experiment, two scripted players on Burgundy3 (Sabre Squadron, cooperative), three runs, 2026-12-26; static, 0x536040 for players, 0x57B500 for soldiers of the map,
0x5AF720, 0x5AF8B0, 0x812E30]. The same two parts, with the other entity:

* A move speaks for the one who **gets** the thing and names whose it was: `u3` from is the place of the other, `u3` to that of the taker. The answer goes to everybody and names the place that the
  server chose for 7. The key of the soldier `bur03_21`, taken like that, opened its door. The client can also speak for the dead one and name itself: then it leaves something there.
* In an exchange the first object and place are those of the one who speaks, the second those of the other. Uniforms, hats, and the gun in the hands for the one on the shoulder were exchanged. Who
  joins later is told of both with their new things.
* Nothing is answered if the thing is not in that place, if the place is taken or not for such things, or if the taker cannot carry it: the limits are those for things from the ground ("Dropped things"). A
  uniform goes only to the place of a uniform. That both things of an exchange must fit is taken over from the moves: only three exchanges that worked were recorded.
* A player in the uniform of the other side stays on the chosen side here; what the original makes of it is [UNKNOWN].
* Large things out of the backpack of a soldier (127 on Libya2 has three of item 205) can only be taken by who wears a backpack.
* The original asks neither for the distance nor whether the other one is dead: a player took a magazine from a living soldier, and the things of another living player. **Here the other one must be dead**
  (local policy). A uniform moved onto the taker's own replaced it on the original; here only the exchange does that. What a real client sends was not seen; the dead were killed by a script.

Places: 0 head, 1 bags, 2 shoulder, 3 hands, 4 uniform, 5 back, 6 backpack, 7 anywhere [CONFIRMED: static].
The original passed on 3 to 2, 2 to 3, 1 to 3 and 3 to 1, and 3 to 7 as 3 to **2** (a Bren gun). It
ignored moves from and to the back (5) and the head (0), and other things than guns for the shoulder [CONFIRMED: experiment,
`original-item-moves-2026-12-22.log`]. This server does the same, but follows what the client's hands hold in any case. A late
player finds the gun on the shoulder in slot 3 of the roster entry.

**A record holds a row of messages.** After one message (an entity's parts end with `u5` 24) comes either the `u5` type of the
next or 19, the end [CONFIRMED: experiment].

The other parts are in `message-fields.md`.

## Player action requests (2026-12-22)

Entity message, LSB-first: `u5` 13, `u10` entity, then parts that each start with a `u5` kind;
kind 24 ends the list. Part 3 is an action: `u6` action, `s16` object number, `u8` parameter.
Field widths come from the client's reader at `0x5b1230` [CONFIRMED: static]. Bits after the last
field are not cleared by the game. Action 27 opens a door, 28 closes it [CONFIRMED: experiment]: `map-objects.md`, "Doors".

| Capture | Request, and reply with the same body | Finished record |
|---|---|---|
| `doors-original-2026-12-22e.pcap` 1499/1500/1529 | `0d80b1910000e009`: entity 0, action 27, object 36, parameter 0 | `8d04cc`: object 36 is open, 0.73 s later |
| same, 2856/2857/2886 | `0d80b1850000e009`: object 33 | `2d04cc`: object 33 is open, 0.78 s later |
| `hd2_v4_loopback.pcapng` 2749/2750/2780 | `0d80b1910000e009` | `8d044c`: object 36 |
| same, 3065/3066/3097 | `0d80b1850000e009` | `2d04cc`: object 33 |

* The original server returns the request body as its own reliable record and reports the finished
  movement 0.71 to 0.78 s later. In both captures every in-game reliable server record follows a
  tag-0 record in the same datagram. The server does the same.
* Earlier runs crashed the client at `0x0060232D`: the server masked the bytes after the last whole
  word (see "Wire transform"), so the client read object `0x4024` instead of 36
  [CONFIRMED: experiment, debugger].
* The entity is the player's slot: a real second client sent `2d80b1910000e009` (entity 1)
  [CONFIRMED: experiment]. Both records go to every player.
* Server record `8d8609` (frame 1027 of the first capture) is entity 52 without fields: birds that fly up.

## Hits, death and respawn [CONFIRMED: experiment, 2026-12-22]

A client reports only the ray of its shot. The server decides who is hit and tells everybody with an
entity message about the victim. Field widths come from the client's readers `0x5b1510`, `0x5b16e0`,
`0x5b1f10` and `0x5b22b0` [CONFIRMED: static]; all recorded messages parse to their end.

| Part | Fields |
|---|---|
| 1 hit | `u10` health left (0 = dead), `u4` kind (0 fall, 1 bullet, 2 explosion, 3 knife, 5 car, 13 run over by a car of the server), `u4` part of the body, `s16` attacker's slot, `u1` 1, place `7, flag + 7, 7`, yaw `u5`, flag + pitch `u5`, `u8` 1; falls and knives have `u1` 0 instead of the place |
| 10 item dropped | `s16` object, yaw `u8`, flag + pitch `u8`, `u4` force, flag + `u16` running number. The weapon at death (before part 1) or a hit helmet (after it) |
| 19 sound | `u8` 117 with 187 of 235 wounds, 115 with 15 of 29 deaths; `u1` 0 |

* The place is in metres from the victim's feet, `floor((v + 2) * 63.5) & 127`, on the ray 0.55 m
  before the axis of the body. An angle is `floor((a + 3.145) * 4.92846)`, yaw = atan2(z, x).
* Example: `2d8030420000c073dfff099875f004`: entity 1, health 35, trunk, by player 0.
* The clients show "you wounded ... in the ...", "you killed ..." and the skull by themselves.

**Damage** = power, less a loss per metre beyond the weapon's range, times the factor of the part,
truncated. The distance ends at the place above. `session/combat.py` has the numbers of 29 firearms. They
were read from the memory of the running original server and are those of the game's item table
(`docs/reverse-engineering.md` §10.2); walls take some of the power (`map-geometry.md`); shots confirm those of Bren and MP40 in full
and the power of MP44 and BAR.

| Part | Number | Factor |
|---|---|---|
| trunk | 0 | 1 |
| head without a helmet, or what the helmet leaves free | 1 | 5 |
| arms, two pieces each | 2-5 | 0.2 |
| legs, two pieces each | 6-9 | 0.33 |
| helmet | 11 | 5 |

* A helmet stopped 31 of 46 shots at the head: damage 0.2 x power - 30 instead of 5 x power, and it is
  lost. Part 1 is not protected. The chance is 0.7
  [CONFIRMED: static].
* *The body* [CONFIRMED: static, experiment, 2026-12-26; `gamefiles/figures.py`, `docs/reverse-engineering.md` §10.3]. Ten boxes and the mesh of the helmet follow the
  stance, the yaw and the weapon in the hands. The first one in a fixed order counts, also when another is nearer: trunk, helmet, head, arms, legs. 126 new shots at
  chosen parts (standing, crouching, lying, and at the gunners of five guns on two maps, 2026-12-26). 24 are void: their targets were never hit on either server. Of the other 102, 89 hit on the original, 88 of them the
  part computed before, one another (8 for 5); 4 hit on neither; **9 hit nobody on the original and somebody here**. Of the 77 that hit on both servers 74 met the same part; the other 12 of the 89 were fired by two players whom both servers refused a side; the original gave them a life all the same, this server did not.
* *The nine*. None went past an edge (2 to 7 cm inside the box). Repeated with a view into the program, it did not look at the body at all for those shots. Five are the
  first shot of their game; two of these were repeated later in a game and hit. Two are shots from 1.7 m, in front of a gunner, with the muzzle beside his gun, at his arm: never in three repetitions each; once he had let go of the gun three of four met the arm as computed, the fourth the trunk 0.6 s after a hit.
  One hit when the game was repeated, one was not repeated. Why is [UNKNOWN]; this server hurts the target.
* **Not the same here**: a player in motion. The original's body turns 0.4 to 1 s behind the look, changes its stance in 1 to 1.3 s, walks, and flinches by up to 10 cm for
  a moment after a hit; this server uses the resting body of the state that the client sent last. Without the game's files, for a gunner at a Flak or a lying machine gun and for everybody in a car, upright cylinders stand for the body,
  and the head of who does not stand is trunk. A grenade in flight is taken to touch a body where its path meets the first part in the same order, which can be one step later than the nearest one.
* No damage in the first 4.7 to 5.0 s after a spawn (`spawnprotection 5`).
* The killer gets one point and one kill, the victim one death. Teams do not matter in deathmatch.

**Knives** [CONFIRMED: experiment; recordings `original-knife-2026-12-22a.log` and `b`]. Action 8 with item 56 or 57 takes
500 times the factor of the part, as `4d8050c500008059074f` (slot 2, 85 left, by 0). A helmet falls off but does not
help. The score counts as for a shot. Actions 2, 3, 7 and 9, or bare hands, did nothing. The program looks 1.2 m along
the ray [CONFIRMED: static]; the posed model decided at the limit: hits with the victim's middle at 0.6 to 1.0 m,
once at 1.25 m, once a miss at 1.05 m. This server hits up to 1.2 m. The same twelve blows against both servers, before it knew the body of the files: nine equal
results; this one also hit at 1.05 m and at the ankle (0.3 m), and named another leg once; not repeated since. That things in the way stop a knife is this server's policy.

**Falls** [CONFIRMED: static and experiment, `original-falls-scores-2026-12-22.log`; Africa1 and Czech2, 2026-12-24]. The client works out
`(height - 3 m) * 240`, at most 1000, and reports it with part 17: `u10` damage, `u4` kind 0, `u4` part of the body, `u10` own
slot. The server multiplies by the factor of the part and tells everybody: `2d80c0236000805907cf` is slot 1 with 572 of
585 left after 40 at part 8. A deadly fall costs a point and is a death, but in the warm-up it changes nothing
(corrected 2026-12-24: the first recording fell in the warm-up). Its voice is that of any death. No voice comes if the same soldier
was heard less than a second before, whatever the wound (`soldiers.md`, "Voices"). Reports of dead or protected players
are ignored. The original also takes reports about other players; this server does not.

**Explosions** [CONFIRMED: static and experiment; `original-explosions-2026-12-22.log`, `-numbers.txt` (what a
debugger read from the running original server), `original-boxes-2026-12-22a.txt` and `b`]. No message tells about an
explosion. Clients work it out from the throw; the server sends only the damage:

* Everybody whose body is within the radius is on the list, the thrower too. For each, `d2` is the *square* of the
  distance from the explosion to a box around the body and the item in the hands. The program never takes the root.
* `R = max(radius, largest d2 on the list)`; the damage is `power * (1 - d2 / R)`. So the farthest player loses
  nothing if `d2` exceeds the radius, and then raises the damage of the others: 205.7, 1168.5 and 0 were read where the
  usual formula gives something else. The
  program draws a line from six points of the body *to* the explosion, up to 0.05 m before it, and one must be free
  (`0x727390`). A wall with one side therefore shelters only from the front, and its strength does not matter; this server
  tries three heights of the body. The rule agrees with 72 of 80 recorded lines; of the rest three were at the end of a
  log and five were rounding of the floor.
* The box turns with the player and is not symmetric: without a gun -0.36 to 0.34 m aside and -0.27 to 0.34 m ahead,
  with a Bren gun -2.5 to 1.9 m and -1.8 to 2.5 m. `session/explosions.py` has it for every gun. It moves with the
  animation by up to 0.2 m, for somebody who has just thrown a grenade by up to 0.5 m ahead (`d2` 3.85 and 5.41 for the same throw, here 7.0): such a thrower lost 345 there and nothing here.
* The record is that of a hit with kind 2, part 0, no place, by the thrower, and the sound 117 or 115:
  `mine_gone` below shows one. Every player killed gives the thrower a point and a kill. The own death takes one
  point and adds a death; points below zero are sent modulo 2048.
* Doors whose origin is within the radius, height not counted, are on the list too and raise `R`, up to 234 in a house of
  Normandy. Not on this server's list: dropped weapons, bodies, cupboards, tables and the like; those that break: `map-objects.md`, "Scenery that breaks".

* An explosion of the map (kind 38, `map-objects.md`) hurts in the same way, but the hits have kind 4 and the slot -1. The dead get a death and nobody a point, the own side's count of deaths rises
  [CONFIRMED: static 0x726960; experiment, ten scripted players in a ring on Alps3, 2026-12-25].

**Things that explode** [CONFIRMED: static and experiment; `original-tanks-`, `-barrels-`, `-plane-2026-12-23.log`, `.txt`].
Fuel tanks, a plane and barrels, all read from the map files by `map_bombs.py`:

| Thing | Maps | Health | Own explosion | Delay |
|---|---|---|---|---|
| fuel tank (kind 25) | Africa1 5, Africa5 7, Arctic1 4 | 1500 | power 2000, radius 10 | 0.3 s |
| plane (kind 25) | Africa1 | 3000 | 150, 15 | 0.3 s |
| barrel (kind 5) | Normandy 29 | 1000 | 1500, 5 | 0.17 to 0.25 s, here 0.2 s |

* Every thing of kind 25 is one of them, whatever its script does: also tanks without an explosion (Arctic1 and Arctic3 with
  objectives) and the seven guns of Normandy (health 10000).
* Each explosion hurts them once, by the nearest part with a free line; all their parts whose middle is within the radius, height not counted,
  raise `R`, for a tank into the thousands (a tank of Africa1 with eight parts: one on the list from one side, seven from the other). The damage adds up. A tank is gone when it is *more* than the health
  (`0x5c8120`). Computed distances agree within 0.4 % (tanks, plane) and 6.5 % (barrels).
* *Armour* [CONFIRMED: static `0x726960`, `0x467a20`; read from the running server on Arctic3 and Africa1, 2026-12-25]. The material of the part
  (`matid<n>` in the model, else 11) takes `u32` 0x28 of its row in `hdmaterials.def` from every explosion and bullet; only the rest hurts. For the steel
  of a tank (13) it is 300: a grenade of 1499.8 takes 1199.8 of the 1200 of a tank on Arctic3, so it needs two.
* *Bullets* hurt them too: 550 of a Bren less 300 are 250, the fifth destroyed a tank with 1200, the seventh one with 1500 and the plane of Africa1 with objectives (1500 there, 3000 in deathmatch). A bullet stops there
  if it has less than the cost of the material (0x2C, 600 for 13), else it loses that and flies on. It must meet the visible
  shape; one past the edge, but through the box of the part, hit a player behind. Once the thing is gone nothing stops, not even the wreck of the plane.
* *Grenades* go off at the box (`BODYCOLB<nn>`), two of them where the bullet flew past. They do not shelter from an explosion: a player
  behind a tank died of a grenade in front of it. That shells stop at the visible shape like bullets is a [HYPOTHESIS].
* What a script destroys is gone in the same way.
* The own explosion of a tank or plane is one of the map (kind 4, slot -1) [CONFIRMED: experiment]: the plane of Africa1 and a tank of Arctic1, shot by a player; the
  tank killed somebody and nobody got a point in the three scores after it. So is that of a barrel: on Normandy it killed the one who had shot it, by slot -1. Both set off the next things.
* *Wrecks* [CONFIRMED: experiment, lists read from the running original on Arctic3 and Africa1 with objectives, 2026-12-26]. Field 0 of a thing of kind 25 names a second model
  (`#dm_nadrz01.i3d`). From the end of the thing nothing is there; when the animation of that model (`.5ds`, number of frames at byte 20, 25 each second) is over, its `BODYCOLB<nn>` lie where the
  model has them. In all six recorded runs they were missing before and there after: 130 frames (5.2 s) there at 5.15, 160 (6.4 s) missing at 6.20 and there at 6.36, 201 (8.04 s) missing at 7.49 and there at 8.19
  (counted from the record `0d06`, which comes up to 0.1 s late). They are flat (scale down to 0.09), and the distance is in their own units, so they raise `R` to hundreds and thousands: who is anywhere on the list then
  loses nearly everything once it is his turn (below). They stop grenades (one throw, 0.25 m farther on than here) and no bullets (three shots of 550 through its boxes). Not tried: wrecks of other things than tanks, and shells.
* *One after the other* [CONFIRMED: static, 0x727640; experiment]. An explosion hurts the things on its list in order, each when a front has reached its square: 40 at once, then 20 more in every 0.1 s. Of 126
  hits read from the original 122 came at the computed time within 0.13 s, four up to 0.02 s after that. The list is sorted by the squares, except that a new thing is never compared with the last one (0x72717c): it goes
  behind it if it is smaller than none of the others. So a player can stand behind a piece of a wreck and waits for its square. Seen three times on Arctic3 (squares of pieces 615, 1299 and 1299, the player's own 11, 4 and 4): one was hurt
  2.9 s late as computed, the other two not before the recording ended. In the other explosions beside wrecks the players were hurt at once.
  Six other things were never hurt although their turn had come more than 11 s before the recording ended; the program skips what a wall shelters, whether that was it was not looked at.
* *The order in which things are found* [CONFIRMED: static, 0x739E50, 0x73B580, 0x74B8A0 of `HD2DS.exe`]. What is not part of the map lies in a second grid, each thing in the one cell
  of its middle. Its bounds and the size of its cells (20 m on Arctic3, 10 on Africa1) are in the head of the grid in `tree.klz` (four floats at 0, a float at 32; the number of cells is rounded down). The program looks row by row (z),
  in it column by column (x), and takes the found things from the last to the first. Of 52 lists with three things or more all agree with the rule of the last one, and 49 also with this order of the cells; 36 agree with the opposite one, but 47 with column by column, so that rows come first rests on the code alone; the other three are of one crowd, two of whom stood 1.5 m past the edge of a cell, [UNKNOWN] why.
  In a cell they lie in the order in which they came in: the things of the map, the parts of each by number, then who walked in and the pieces of wrecks once they lie still. So who stood in the cell before the pieces
  of a wreck waits for them, and who comes later is hurt at once. The lists do not check this order in a cell.
* The same here since B45 (`session/blasts.py`). Not the same: players are looked at twenty times a second, and mounted guns, supply boxes and other things that nothing hurts are not on this server's list; the original has them there,
  where they can raise `R` and change the turns. If the explosion is inside a thing, the original puts that thing on the list first (0x74A1C0); not done here.
* *Numbers* [CONFIRMED: static, 0x5c5500; experiment]. The program looks for `BODYCOLB00`, `01` and so on until one is missing: `#dm_nadrz03` has a 07 but no 06, and 07 was never on a list.
* Not done here: a bullet with less power than the armour can fly off at an angle [static].
* Barrels: a bullet hurts them as well. Two of 550 destroyed one with 1000 (twice): the material (none named, so 11) keeps 50 of each [static: the same
  code as for tanks], and a barrel is gone when *nothing* is left (`0x630d50`), not only below it. One with health 0 (Africa1 with objectives) is never destroyed.
* A tank or the plane is announced to all by `u5` 13, `u10` thing, `u1` 0: `0d0613` is thing 48. In the roster its bit is 1
  for players who join later. A barrel is **not** announced, only the damage of the victims is sent, and
  the real client does not show it [CONFIRMED: experiment, HD2.exe 1.12.0 on both servers, Normandy]: the player beside it falls, the barrel stays whole on the screen, no explosion
  (pictures every 0.22 s; barrels 233 and 234 on the original, 2026-12-26; 233 and 240 here, 2026-12-25). For both servers it is gone all the same: a bullet then passes with all of its 550.

**Things in the way** [CONFIRMED: experiment, original HD2DS in LAN mode, scripted players with a Bren (550, health 585), 2026-12-25; `gamefiles/obstacles.py`, `session/solids.py`].
`tree.klz` does not have these things either. A bullet pays once for a thing, however many parts it meets:

| Kind | A bullet loses | Seen | A grenade without a fuse |
|---|---|---|---|
| 5 barrel | material of the part, 120 | 1 shot, then destroyed; afterwards nothing (1 shot) | goes off, 2 throws |
| 8 ladder | material that the model names: 120 (11), 0 (74 and 75) | 3 models, 8 shots | goes off, 1 throw |
| 9 supply box | 90, whatever its parts name | 15 shots at 6 boxes, 9 of them at the trunk; another one lost nothing [UNKNOWN] why | goes off, 4 throws |
| 21 mounted gun | 120, whatever its parts name (12 costs 300) | 3 models, 21 shots | goes off, 7 throws |
| 22 place of a charge | 120 | 4 shots | flies through, 2 throws |

* *Materials* [static]. Slot 54 of each class' table tells the material of a part: 11 for guns (`0x5cb860`) and most others, 25 (thin wood) for boxes (`0x61d630`), the part's own for barrels
  (`0x6313f0`), the part's or else the whole thing's for charges (`0x635df0`), else 11. A ladder reads it once from its model, else 25 (`0x60afb4`).
* *What only the gunner sees* stops nothing: the nodes `FPV...` and `VIEW<nn>` with what hangs on it (5 shots). The sight of the Flak 38 hangs on the gun and counts.
* *Shins*: five more shots at boxes hurt nobody on the original. They aim between the shins. Four of them without a box hurt nobody there either (8 shots, 2026-12-26), while 0.1 m to the side they hit a leg (4 shots) and
  0.85 m higher the trunk (4 shots): the legs have a gap.
* *A gun with a gunner* takes nothing from a shot that hits him: full 550 through the gun, four shots at four guns. Nor does it take anything from his own shots. What somebody else behind a manned gun
  loses is [UNKNOWN]; here 120.
* *Grenades* go off at the box around the whole thing, turned with it (0.01 to 0.07 m from the computed place for four throws in the first 0.2 s, at guns). Later ones go off up to 0.45 m farther
  on than here, two at the side of an MG 42 0.6 and 0.8 m: there the original's grenade seems to turn aside first [HYPOTHESIS].
* Not done here: the parts of a gun stay where they are in the file and do not turn with the gunner. That can only matter to somebody else behind a manned gun. What a gun that is shot at loses, whether a laid charge, an exploded one, an emptied box or a gun that a script destroyed (Ardennes1, Alps3 of Sabre Squadron) is different, and whether these things shelter from an explosion, [UNKNOWN]; here nothing
  of that changes what they stop, and they give no shelter.
* The body of a gunner is that of the pose of the seat: a shot at the knees behind a low MG 42 hits the trunk ("The body" above).

**Doors in the way** [CONFIRMED: experiment, both original servers, scripted players with a Bren or a Thompson, 2026-12-27; `session/doors.py`]. A closed door takes from a bullet what its own node names as material (`matid<n>`, costs in `hdmaterials.def`); without a name nothing, unlike the things above:

| Material | A bullet loses | Doors, closed |
|---|---|---|
| 25 | 90 | `mu_dv09`, `mu_dv11`, `mu_dv14` (Africa5), `m_b_budv_02` (Burma1) |
| 26 | 260 | `f_door_wood06` (Burgundy3) |
| 12 | 300 | `f_dvere_hang03`, `f_dvere_hang06` (Africa5) |
| 13, 14 | more than the weapon had (costs 600, 900) | `vrata40`, `vrata44` (Africa5), `f_b_door_00` (Burgundy3) |
| none | 0 | `h_dvere85`, `h_dvere86`, `h_dvere88` (Africa5) |

* Odd: `vrata86` (13) took 300, the gate `box03` (12) stopped the bullet [UNKNOWN] why; here they take what their material says.
* *Open* doors: on Burgundy3 (cooperative) two took nothing any more. On Africa5 and Burma1 (occupation) ten others went on taking the same at the place where they had stood closed, up to 2.7 s after the message (`mu_dv14` 90 once and 270 once [UNKNOWN] why). Only `m_b_budv_05` let shots pass, two of two 2.7 s after the message; 0.4 s after it one lost 90, and its open leaf took 90 once from one side and nothing from the other. Two shots at `vrata86` after opening hit nobody [UNKNOWN] why. Africa5 was the same on
  the Sabre Squadron server. The program stops a door whose leaf touches something and tries again every 0.2 s (0x625AB0, 0x624F80) [CONFIRMED: static]; that this keeps those doors closed on the server while the clients see them open is a [HYPOTHESIS]. Here an open door takes nothing, and its leaf neither.
* Here a door is the box around its node, also a fence with gaps [HYPOTHESIS]: nearly all recorded shots went through the middle.
* *Grenades and shells* [CONFIRMED: experiment, both original servers, scripted players, 2026-12-28]: No. 69 thrown and an M1 Bazooka fired straight at the middle of doors, a player on each side:

| Material | Doors, closed | No. 69 | Bazooka |
|---|---|---|---|
| 25 | `h_dvere68`, `mu_dv46` (Africa5) | goes off at it, 1 throw at the first | goes off at it, 2 shots at each, though a wall of 90 would let it through (99) |
| 12 | `f_dvere_hang05` (Africa5) | goes off at it, 1 throw | not tried |
| 26 | `f_door_wood09` (Burgundy3) | goes off at it, 1 throw | goes off at it, 1 shot |
| 14 | `f_b_door_02` (Burgundy3) | goes off at it, 2 throws | goes off at it, 4 shots; also 2 at `f_b_door_07`, by the map the only thing before the muzzle |
| none | `h_dvere85`, `h_dvere86` (Africa5) | flies through both | flies through `h_dvere86`; nobody was hurt at the other |

  So a closed door that names a material stops them, whatever it costs, and one without a material does not; the same here. Open, both doors of Burgundy3 let the grenade pass and the wooden one the
  rocket. The rocket at the open `f_b_door_02` went off at the same moment as at the closed one and killed the player before it, three of three, [UNKNOWN] why; here it flies through. Not tried:
  grenades with a fuse, which bounce off such a door here as off a wall [HYPOTHESIS], other launchers and cannons.
* *Explosions* [CONFIRMED: experiment, the same recordings]: a closed door is no shelter. Behind closed doors of 25, 12, 26 and 14 players died of the grenade that went off before it; one behind `f_b_door_02` lived, 3.4 m past it and 1.3 m aside. The same here.

**Laid explosives 66 to 68** [CONFIRMED: experiment, `original-explosives-*-2026-12-23.log`]. The action that lays a mine does
nothing with them; places for them exist only in the missions. Twice the original server even stopped answering
afterwards. This server ignores them.

**Grenades** [CONFIRMED: experiment, `original-grenades-*-2026-12-22.log`, `original-grenade-ways-2026-12-22a.txt` and
`b`]. Speed `max(5, 18 * strength / 15)` m/s from the place and in the direction of the state with action 6 or 4,
gravity 9.8, steps of 0.1 s. Items 60 and 63 go off 0.2 m above what they touch; for the first 0.2 s they pass their thrower.
At a wall or a tank they do not come that far: the last sixtieth of a second before counts, 0.2 m higher (two throws at walls of Africa1, three at tanks, read from the
running server, within 0.03 m). 61 and 62 go off after 3.5 and 4.0 s where they lie. They do not jump: the landing leaves about 0.7 of the
speed along the ground, less when steep, and then they lose 3.2 m/s each second. The original has some chance in this. Of 18
recorded throws this server ends within 0.8 m for 11, within 4 m for 17; one that turned aside is 10 m off. What a wall does
to 61 and 62 was not measured: here they slide along it. Which grenade the "quick" key takes from the bags is
not certain (once the last one in the order of objects); this server only counts them.

**Mines** [CONFIRMED: static and experiment, `original-mines-2026-12-22.log` and `b`; shown and set off by a real client].
The client asks with part 3, action 17 (`0d8011010000e009` for slot 0); the original passes it on and 2 s later puts the
mine 0.8 m ahead and 0.18 m aside on the ground. After 2 more seconds it goes off (power 2500, radius 5, 0.33 m above the
ground) under every living player who *moves* within 0.65 m, except its owner. The heavy mine 71 ignores players: see
"Damage to cars".
Message of type 12:

| Record | Fields after `u5` 12 |
|---|---|
| new | `u2` 1, `u2` 0, `u16` number, `u16` owner, `u16` item, place in the map's widths, slope as `u8` angle, flag 1, `u8` angle, `u5` 19 |
| gone off | `u2` 0, `u10` number, `u2` 0, then more messages or `u5` 19 |

Examples: `2c000002008c00b4f5623402f9fefe4e` is mine 0 of player 1 on level ground;
`0c006803282780bf9f3300200020100060cec113` is its end together with the death of player 3. Local policy: 64 mines at once; a
leaving owner's mines go. Who joins later finds the mines among the things on the map in the roster, in the order of their numbers (or
of their making, the same until the numbers wrap) with what others dropped, and gets no message of its own [CONFIRMED: experiment, two late joiners on the original server, 2026-12-24]. One of three
mines stood 0.12 m higher there than in its message ([UNKNOWN] why; the place of the message is used).
**Disarming** [CONFIRMED: experiment, 2026-12-27; static, 0x58D110]: action 2 with the number of the mine; HD2.exe sends the parameter 2 [UNKNOWN what it says], and 0 and 1 did the same. Everybody gets the action as it was sent, and 4.0 s later the mine is gone without going off, an own one or somebody else's.
Nobody gets the mine. A number without a mine is not answered. The same here (`session/works.py`); the mines of who leaves go with the same message, which is local policy. How far away the player is does not matter, nor for wires: scripted players cut four in a row from one place.

**Dropped things** [CONFIRMED: static and experiment, scripted clients on both servers 2026-12-23; `session/things.py`]. Messages:
`message-fields.md`, "Dropped things". A thing leaves the hand 1.2 m above the feet, 0.12 m ahead and 0.21 m aside in every stance; the
clients work out its flight. The server repeats a player's wish with the force n as `trunc((v - 1) * 15 / 4)`, v = 1 + 4 n / 15 in
32-bit numbers (4 becomes 3), and leaves out a level pitch. Twice, both times straight back (-180°), 1 came back as 1, here as 0: a rounding that seems to depend on the direction. At death the weapon in the hands, and what objectives are about
(`objectives.md`, "What a dead player drops"), flies with
`2 * normalize(ahead + up) + random * 0.2 * k`, k = random * 2 for each axis; every hit on the head tears the helmet off with
`2 * direction of the shot + up`. The original works out the flight as well and tells everybody where the thing has come to rest and how it is turned (type 12, `u2` 0, `u3` 1): in 204 of 208 recorded drops that could be followed for 12 s,
half of them within 4.3 s, nine of ten within 6.3 s; at least three of the others fell from somebody who died, [UNKNOWN] why nothing came. **This server does not**; the clients keep what they have worked out themselves. The roster goes on naming the place where the thing left the hand. After 30 to 40 s it vanishes, but for items of kind 10: type 12, `u2` 0, `u10` number, `u3` 0. Things stay when their owner leaves.

*Taking.* The server does not ask how far away the thing is, and says nothing when it refuses. All that is carried plus the thing may
weigh as many kilograms as the soldier's strength. Head gear goes on an empty head, what is worn on the back on an empty back,
knives, mines, grenades and guns into empty hands, long guns else on an empty shoulder; the rest into the holsters: size 0 or 1, together
at most 12, where size 0 counts 1 and others twice their size. Weight, size and kind are in the item table
(`docs/reverse-engineering.md` §10.2), so without `--game-dir` nobody can take anything. What fits nowhere else goes into the backpack ([CONFIRMED: static]; see "Backpacks").

**Vehicles and mounted guns** [CONFIRMED: experiment, scripted clients on the original server 2026-12-23; `session/vehicles.py`].

* *Seats.* Part 3 with action 3 gets in, 5 gets out, 4 is only repeated and moves nobody. A gun on the map is used like a car, with
  seat 0. The original answers nothing when the seat is taken, asks neither for the team nor the distance, and lets a player go straight from one seat
  or car to another. The seats are the nodes `SEATnn` of the model; who sits there is at that node (difference below 6 mm). The original
  also repeats a seat that does not exist; this server refuses it. Who gets in makes the server announce the fuel to everybody.
* *Fuel.* [CONFIRMED: static 0x4C97D0, 0x4E3BA0; real clients] The driver's client counts it and reports what is left about 50 ms after getting out
  (part 10, `2d114db898`: 449.9 of 450 l). The original takes it from anybody, at most what the tank holds, and tells everybody. This
  server takes it only from who drove the car in this round, and never more than there was. What a driver used who left the game in the seat
  is not counted, as nothing is reported. What repairs a car for a new round also fills its tank (0x4CB800).
* *Driving.* The state of the car comes from the driver's client. The original believes it from anybody, this server only from seat 0, and
  takes everybody along. Without a driver the original simulates the car ("Cars without a driver" below); here it brakes. Both repeat once a second where every car without a driver is, also one that never moved [CONFIRMED: experiment, 2026-12-24]; without
  that a real client showed the Tigers of Africa5 turned by 90 degrees after a new round. A new round puts it back.
* *Cars without a driver.* A car whose driver gets out under way brakes; it does not roll freely [CONFIRMED: experiment, 2026-12-27, Africa5
  occupation in LAN mode, four scripted drivers, 26 cases on nearly flat ground]. Metres until it stood, by the speed when he got out (m/s):

  | Car | 2 | 3 | 3.5 | 4.2 | 5 | 6 | 6.5 | 7 | 8 | 10 | 11 | 14 | 18 |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|---|
  | jeep (118) | | 1.5 | | | 3.6 | | 1.5 | | 1.9 | | 4.8 | 6.1 | 14.4 |
  | Kuebelwagen (128) | | 1.9 | | | 0.6 | | 1.5 | | 3.1 | | 6.0 | 8.6 | 14.6 |
  | Sherman (127) | 0.1 | | 2.2 | | 0.5 | | 1.0 | | 1.4 | 2.6 | | | |
  | Panzer III (131) | 0.6 | | 2.0 | 0.6 | 0.5 | 1.3 | | 1.6 | | | | | |

  Slow ones brake less, which is [UNKNOWN] why. The states have mode 1 and no wheels, gear or steering. Here (`session/drivers.py`) the car goes straight on along the ground with
  11.5 m/s² (tanks 18), below 5.5 m/s (tanks 4) with 3; the ways above differ from that by at most 1 m, but for the jeep at 14 m/s (2.4 m) and the Kuebelwagen at 5 m/s (3.6 m). A wall stops it ("Collisions" below).
  One that is left in a jump comes down (local policy: by free fall to 0.13 m, as parked cars stand).
  Not here: slopes that make it roll, cars on their side or roof and over a drop of more than 4 m, and what it does to other cars and mounted guns in its way.
* *Collisions* [CONFIRMED: static 0x4C19B0, 0x4C2020, 0x4C97D0, 0x4CF5B0, 0x5ACAF0; experiment, 2026-12-27, scripted clients on Africa5 and Burgundy1 of the original in LAN mode; `session/wrecks.py`, `session/drivers.py`].
  * *A player drives*: the client works it out and reports part 9 of the car (`message-fields.md`): whom, how much. The server does nothing by itself: a car whose states went through somebody hurt nobody. It takes the
    damage from the victim, or from everybody inside, and tells the usual hit with cause 5, the trunk and the player in seat 0. By the program a client names 1000 from 4 m/s on for who is run over; for a crash 5 times
    the speed that is lost (the push divided by the mass), nothing up to 20, 1000 for a car that lands on its roof. Recorded: 50 left 535 of 585; a friend's damage came back to the driver as with bullets, so 15 for a driver with
    a friend beside cost the driver 30. Who has just begun a life is not hurt [static]. The original believes everybody: a passenger and an enemy outside were obeyed too. This server believes only who sits in seat 0, and only for victims within 5 m of
    the box around the car, and tells nothing of a damage of 0 (local policy).
    Two real clients on this server (2026-12-27): the jeep of Africa5 at 11 m/s, the driver's client reported 1000 for the other player; four crashes cost the driver 25, 27, 22 and 32. Each push times 5 divided by the damage gives 1201 to 1233 kg, so the rule holds to the point.
  * *A soldier of the map or nobody drives*: the server works it out. A car faster than 2 m/s kills who is in its way, whatever the side, with cause **13**: the truck of Burgundy1 at 11 and at 7 m/s killed two players when its middle was
    3.4 to 3.8 m from theirs; the box around it ends at 3.1 m. Here who is inside of that box is hit [HYPOTHESIS for the exact shape]. For 3 s after somebody got out nobody is [static].
  * *It hits a wall or a barrier*: it stands, and everybody inside loses 5 times the speed that is lost, nothing up to 20. In four crashes at 6.4 to 8.4 m/s drivers lost 27, 29, 30 and 30, so 0.7 to 0.85 of the speed counted; here 0.8.
    The front of the car's box is what stops, also at the invisible borders of the map (`Camera_Border_00` of Burgundy1 at z = 185.5 stands across the road of `La_OpelE_03`: its middle stayed at z = 182.4 on the original
    for the 3 s that were recorded; whether it goes back later, as here, is [UNKNOWN]).
    A barrier is the box around its arm in the map's model, while it is down. On Burgundy1 the truck stood at x = -0.4, went back and drove round the barrier at z = 15 to 17; here it does the same from x = -0.3, and its driver loses 25.
  * *A player's car hits another car* [CONFIRMED: static 0x4C15A0, 0x4C1340; experiment, Africa5, 2026-12-27, three scripted players, 21 reports]: his client names the other car, the place and his own car in part 11 of the other car. If somebody drives that one,
    the server tells everybody the same, at most once a second for each car (the second report after 0.4 s was dropped, those after 1.6 s were not). The client of its driver then pushes it by 0.3 of the speed of the first car, times the share of the masses, at most 1 [static]; if a soldier of the map drives it, no client does. The original believed a player on foot too, and a car that
    does not exist; this server only who drives the first car, with the two at most 25 m apart and a place at most 15 m from the other (local policy). Nobody drives it: the original pushes it itself, without telling part 11. Hit at 5, 11 and 18 m/s, car 128 began with 1.5, 3.4 and 5.5 m/s in its first states (steps of 0.2). How far they went:

    | Car of Africa5 | 5 m/s | 11 m/s | 18 m/s |
    |---|---|---|---|
    | 128, stood for a while | 0.01 m | 0.02 and 0.03 m | 0.03 m |
    | 128, its driver got out 1.6 s before | | 0.8 m | |
    | 119 | | 0.45 m | 1.1 m |
    | 129 | | | 2.0 m |
    | 127, 131 (began with less than 0.3 m/s, so much heavier) | 0 (127) | 0.01 m | 0.01 m (127) |

    Why 128 moved so little is [UNKNOWN], so there is no rule yet and an empty car stays where it is here.
  * Not here: cars that a car of the server's runs into, and what becomes of a car that turns over.
* *Guns.* The guns are the nodes `BARRELnn_mm`: nn is the seat that fires it and the number in the shot, mm the `u2` after it, always 0.
  Other numbers were ignored. A hit counts as with any gun; the weapon follows from the ammunition in `items.dat`, which the item table names at 0x148
  (firearms) or 0x150 (cannons). MG 42 took 239 from a leg and 145 from an arm (725), the Tiger's MG 34 450 from the trunk. A shell of the
  Flak 38 (1400 within 5 m) or the Tiger (4000 within 5.5 m) goes off where it hits ("Shells and launchers" below). Where a car has two kinds of
  ammunition, the smaller number belongs to seat 1 and the other to seat 2; only the Tiger has two.
* *Shells and launchers* [CONFIRMED: static 0x4670C0, 0x4655A0, 0x53A120; experiment, two scripted players on Burma2, 2026-12-27; `session/shells.py`]. Panzerfaust, M1 Bazooka and
  Panzerschreck (items 38, 39, 264) are fired with action 2 like a rifle, and fly like the shells of cannons: with the speed at 0xBC of the item, straight for one pass, then falling with
  9.8 m/s². They go through what costs less than the `f32` at 0x94 (99; Flak 450), go off 0.2 m before a wall, and are gone after 600 m. Local policy: at most 8 of one shooter are in the air,
  and one whose shooter has left is gone. Half the power counts, a tenth beside a car, whose
  plate takes all of it. A gun that somebody sits at sends its shell the first 0.1 s at once. A player 15 m ahead died 0.20 s after the shot of a bazooka and 0.41 s after that of a
  Panzerfaust; here after 0.25 and 0.43 s.
* The original ignores a shot (action 2) if the time that the client gives since its last one is shorter than the pause of the weapon (0x9C), or if the weapon is empty [CONFIRMED: static
  0x53A120; experiment: a bazooka with 0.2 s did nothing]. Here too (`session/magazines.py`). The time counts in whole tenths, `tenths * 100 >= pause in ms`; every pause in the table is a multiple of 0.1 s, and
  the shots of a real client with a rifle (1.4 s) said 16 to 22. Like the original this server believes the time that the client gives [local policy: no clock of its own]. A weapon is full when a life begins, and the rounds stay in it when it changes hands. Four recordings with a TT-33 (8 rounds) and a Panzerfaust on
  Burma2, 2026-12-27: of nine shots eight hit; 0.1 s was too soon, 0.2 s was not (0.2 in the table); a Panzerfaust fired once. Loading (action 5) fills the weapon with what the client says,
  also when it names no magazine or one that is not there; the original believes 200 rounds, this server at most a magazine of the table, and
  no Panzerfaust [local policy]. The other players still get the state with a shot that does not count [UNKNOWN] whether the original passes it on. All 166 shots of real clients in the recordings
  on this server (2026-12-22, seven weapons) count by these rules; moves between hands and bags were not followed.
* *Death* in a car: the hit without a dropped weapon. Here the seat is free afterwards.
* An exploding tank on Africa5 also made the original call a start position 4.7 m away (entity 120) destroyed. [UNKNOWN] what that does; left out.
* The game itself names 0xFFFF when a player gets out, and reports the shots of the gun in reliable states (HD2.exe on this server, 2026-12-23).
* [UNKNOWN] whether a seated player can drop something or fall on the original; here both work. Mines cannot be laid from a seat.
* [UNKNOWN] and left out: reloading of guns on cars and of mounted guns as the server sees it.

**Damage to cars** [CONFIRMED: static, experiment with scripted clients and a debugger on the original server, 2026-12-23;
`gamefiles/armour.py`, `bodywork.py`, `turrets.py`, `session/wrecks.py`]. Only Africa5 and Normandy3 have cars.

* *Files.* `models\dm<car's model>.4ds` holds shapes nobody sees. `D_ZONE<n>` with `HP<health>,matid<material>` is a plate;
  `EXPL_D<n>` with `EXPL<seconds>` is fuel or ammunition; `SEAT<nn>` is who sits there. `u32` at 0x28 of a material in
  `hdmaterials.def` is the threshold of a plate: 100 to 300 on the truck, up to 3500 on tanks, 0 for glass. The program's
  numbers of plates and charges count from the end of the file.
* *Plates.* A hit takes `damage - threshold` from the plate, cut to whole numbers, and nothing if that is not positive. A
  bullet hits the first plate or taken seat in its line, an explosion the plate whose node has the nearest origin (the last in the
  file if several are equally near), on whatever side. A plate that falls below 0 stays at 0 and lets `damage - threshold` through.
* *What comes through.* An explosion or shell then destroys the car at once. A bullet hurts everybody whose seat is in the line
  (trunk, factor 1), and only if it also meets fuel or ammunition the car is lost: at once for `EXPL0`, else after that many seconds of fire.
  17 rifle shots at the truck gave the same health of all 18 plates in the test and on the original.
* *Explosions* find a car if one of its `BODYCOLB<nn>` nodes is within the radius, the height ignored, and need a clear line
  from the car's origin. The damage follows the squared distance to the box around the whole car. Who sits in it is not hurt by them.
* *The box around the car* is made of boxes around boxes: each node's own box over all its levels of detail, with those of its children
  turned into it. Somebody alive in a seat adds a corner about 2.07 m behind and 2.42 m above it ([UNKNOWN] what that is; measured).
  In seven positions of the gun the truck's box is within 3.5 cm of the original's.
* *Guns* (0x4A99B0). `HORT<seat>` turns sideways, `VERT<seat>` below it up and down; `BARREL<seat>_00` has the limits `up`, `down`, `left`,
  `right` in degrees and the speeds `hs`, `vs` in degrees a second (45 where missing). The gun follows the look of its gunner on the map
  (yaw 0 is +x, pi/2 is +z, up is positive) the short way round and stays when he leaves. The box, plates and seats that hang on it turn too:
  the same grenade took 0 from the truck with the gun turned one way and 591 with it turned the other.
* *What is seen* (0x4C9B40). Every shot, shell and explosion at a car also follows its line through the visible model; explosions fly
  towards the car's origin and leave wrecks alone. The first node decides. It is a part if its settings hold `[DEFORM <kind>]` or
  `[+DEFORM <kind>]`. Parts are numbered by a walk that takes the last child first and each node before its children; then, from the end,
  each bumper changes places with the last part that has not been one. A part has 100 and loses `damage * (1 - resistance / 100) * 0.2`;
  the resistance of its kind is in the car's definition (`map-objects.md`), the health beside it there is not used (a lamp has 80 there,
  and a rifle left 12 of 100). At 0 every further hit is told again. Glass tells the direction of the shot. Another part flies off with
  `damage * (direction + 0.1 up)`, a bumper or wing with `damage * (0.2 dx, 1.5, 0.2 dz)` from the car's origin to the node, and for
  bullets a hundredth of that.
* *Tyres.* A hit on a wheel is one on its tyre if the shot comes into the box around the car more than 0.7 of the radius from the hub: from the
  side about always. It changes nothing else.
* A bullet that meets no plate flies on. The original tells of the player it hits behind the car first, then of the car.
* *Shells.* The plate takes the full power, and what explodes there afterwards has a tenth of it (Flak 38: 1400 and 140). A shell that
  hits something else explodes with half the power, for cars and people.
* *The end.* Everybody inside dies (kind of hit 5, the kill counts), each of the first six wheels flies off with a chance of 1/2,
  and players whose head is within 5 m of a place 0.5 m above the car's origin, with a clear line through the map, lose
  `1000 * (1 - 0.2 * distance)`. That includes who sits in another car, with the head 0.68 m above the seat: the driver of the truck lost
  133 beside an exploding tank. Other cars are not in the way.
  Nobody gets into a wreck. In the roster it has condition 0, the flag, a bit for each lost wheel and no fuel. A new round repairs it.
* *Heavy mine 71* (power 25000, radius 8, from `items.sav`, 0.2 m above the mine). Only wheels set it off, not those of its owner. The
  original looks on a line from the hub down to 0.2 m below the wheel for a ball of 0.4 m around a place 0.2 m above the mine, and only
  every 0.1 s, at the place where the wheel is then [CONFIRMED: static 0x501B20, experiment with a debugger, 2026-12-24]. A quick car can
  jump over it: with 8 m/s its wheels were 0.45 and 0.60 m from a mine and nothing happened, on the way back 0.37 m, and it
  went off; another time at 0.38 m. This server looks at the same steps, on the straight way
  between two states of the driver, at most 1 s of it (local policy); the car stays where the mine went off.
  Scripted states without a velocity do not count: the original moves such a car only after 3 m.
* *Messages*: `message-fields.md`, "Damage to cars".
* Different here: wheels do not lean on their springs, so a grenade took 722 instead of 739 from the truck 1.6 m away. Parked cars stand where the file puts them; the original lets them settle (the truck
  13 cm higher). Grenades without a fuse go off at a plate they fly into [HYPOTHESIS: as at anything else]; others fly through.
* *Deadly ground.* [CONFIRMED: static, 0x4C0450 and 0x4C97D0; a real client, 2026-12-24] A client whose car touches ground with the flag 0x2000
  reports it once: `u5` 13, `u10` car, `u4` part 8, end (`4d109c`). The driver's client does so, or any if nobody drives. The original then makes
  a wreck of the car, whoever says it; the deaths inside count for the driver, but who began a life less than 5 s before survives, as with any other damage
  [CONFIRMED: experiment, Alps3, 2026-12-25: the driver of a tank lost 3 s after his start lived, 10 s after it he died; what becomes of who lives on in a wreck is [UNKNOWN], here he keeps the seat until he gets out] (whom the
  people around count for is [UNKNOWN]; here for nobody). This server does the same, but believes only the driver, or
  anybody if there is none. A truck driven up the east slope of Africa5 was reported so. [UNKNOWN] what the flag 0x4000 does.
* *Wheels on a wreck.* The wheels that fly off have health 100 in the message and the client takes one away only at 0 [CONFIRMED: static].
  So a wreck shows all its wheels on the original too; the bytes are the same.
  The tank of Alps3, lost on deadly ground, named no wheel on the original in both recordings; here about half of them, as for other cars. Why is [UNKNOWN]; nobody sees it.
* *Who joins later* is told nothing about broken parts, windows and tyres, and sees them whole: so does the original
  [CONFIRMED: experiment, 2026-12-24: a lamp, a window and a tyre were hit, the late joiner spawned and stayed for 7 s].
* *Windows of a repaired car* look cracked after the first and third wreck of a map and clear after the second, on the original server and on this one
  [CONFIRMED: experiment, 2026-12-24, one real client on each]. No server message does it, so the client does it itself.
* [UNKNOWN] and left out: whether a shell that
  meets no plate stops at what is seen of the car (here it flies on); shots at a gunner who sits in the open (here his seat's box, trunk only).

**The stab from behind** that kills at once (kind 11) is dead code in both programs: the only caller
(`HD2.exe 0x451230`, `HD2DS.exe 0x46bd30`) never asks for it [CONFIRMED: static]. There is nothing to implement.

**Respawn.** The client asks by itself 8.2 s after its death (`respawntime 5`). The original answers
at once, also when the player lives; a dead player's subtype 0 is ignored. Answer to everybody, type
20 subtype 3: `u32` slot, position and heading as in the spawn record, `u1` 0, equipment with new
object numbers (up to 1941 seen), and the first 99 bits of the spawn record's end.

**The end of both spawn records** starts with 7 zero bits, `u10` health and eleven `u7`
abilities (the last three always 50, 80, 0; then `u5` 19) that depend only on the soldier: stamina, strength (kg), reactions, shooting, morale, stealth,
first aid, lock picking. The client shows the same numbers for soldiers 0, 1 and 13 (WYT, SIŁ, STR, SKR,
LCZ, WŁM) [CONFIRMED: experiment]. They are the nine floats from byte 4 of chunk 0x26AD
in `tables\HumanStore.def`: health, strength, stamina, then the others in the order above [CONFIRMED: experiment, all 65 soldiers]. Sabre Squadron adds soldiers 65 to 72 and leaves
these numbers of the others as they are; its server answered with the file's numbers for 0, 35, 61 and 64 to 72 (2026-12-26). A number that is not in the file gets 800, 80, 80, 80, 80, 80, 50, 30, 20
on both. The server reads the file; `session/soldiers.py` holds the 65 for a server without the game's files.

## Equipment (2026-12-22)

Client record 2 (from bit 69), the respawn records and the spawn record (from bit 170) share this LSB-first part.
[CONFIRMED: experiment]: the spawn records of both original-server captures (frame 209 of
`doors-original-2026-12-22e.pcap`, frame 951 of `hd2_v4_loopback.pcapng`) are rebuilt exactly
from the client's choice; for their end see "Hits, death and respawn".

| Bits | Field |
|---|---|
| 8 x (n + 1) | the soldier's name, NUL |
| 31 | `u1` flag, cleared by the server; `u7` soldier; `u10` zone, `u1` only looks on (`objectives.md`), `u1` VIP [CONFIRMED: experiment]; `u10` health, in the roster only |
| 5 x 40 | fixed places head, uniform, back, shoulder, hands: `u16` network object, `u16` item, `u8` count; item `ffff` = empty, count 0 |
| 8 | number of further entries |
| 40 each | further entries, same layout |
| 8 | number of entries for the backpack, |
| 40 each | the same layout |
| 8 x 32 | memory of the client without meaning, copied by the server |

* The client sends object `ffff` and stack counts. The server gives each item its own object number
  (consecutive, from the first free number: 37 on a fresh Africa1, 50 for the second player) and splits stacks: the first
  piece stays in place, the others follow the list, last stack first (order seen in one capture).
* *Backpacks* [CONFIRMED: experiment, scripted clients on the original Sabre Squadron server, Burgundy1, 2026-12-27; `loadout.py`, `things.py`]. The stacks
  of the backpack are numbered like those of the holsters, after them. The server puts one thing after the other, by their numbers, into its place. What does not fit **takes a number too**, but
  is sent back with object `ffff`, and who joins later does not hear of it. All 15 recorded answers are rebuilt here to the last bit.
* *What does not fit.* All that is carried weighs more than the soldier's strength (25 kg: the first grenade came to 24.76 kg, the second to 25.13 kg); the holsters are full (12 of 14 magazines were
  taken); there is no backpack, or a radio in its place; the kilograms or the volume of the backpack are used up (table of items; 20 magazines in item 97, 50 in item 222, five rockets with the volume 4 in item
  97); or the thing is larger than size 1 and no ammunition (rifles, a bazooka, hats, another backpack). A uniform, a mine and a bag of charges went in. `[CONFIRMED: static]` 0x812E30.
* *Moves* from and to place 6 follow the same limits without the weight, and the answer names the place that the server chose for 7: a pistol went to the hands, a medical kit to the holsters. A
  pistol did not go to the shoulder, ammunition not to the hands. For 0.92 s after a move of what is in the hands the original refuses the next one there; this server does not (the client waits by itself: [HYPOTHESIS]).
  An exchange with the backpack was not recorded; here both things must fit.
* *A dropped backpack* keeps what is in it: who took it had the things with their old numbers. That one with a thing for an objective inside does not vanish is local policy. Who joins later
  is told of the backpack that lies there and not of what is in it, here too [CONFIRMED: experiment, two late joiners, a backpack with four things, 2026-12-28].
* Shots are reliable player states, see "Player states".
* Replaying another preset's spawn record left the player unable to shoot. With the chosen
  equipment and the position from the first capture, shooting works (human at the client, 2026-12-22).

## Minimal host implementation (historical milestones)

1. Bind 31568 before DP8 join completes; accept the game UDP endpoint independently
   of the 31567 endpoint (game traffic can precede the DP8 CONNECT).
2. Implement the verified codec (checksum + XOR + record framing); use frames #55,
   #190, #201, #202, #214, #228/#230 as byte-exact fixtures.
3. First milestone: after Core join + client ACK `-1`, send the #190 datagram as
   reliable record 0, retry until the client ACKs (ACK 0, like #201/#202).
4. Then: accept client record 0, send the #214-style record 1, verify #224/#226
   progression; answer 11-byte probes separately.
