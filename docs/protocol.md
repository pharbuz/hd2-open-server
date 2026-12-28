# Protocol specification (confirmed)

Status: implemented except where noted. This file holds only CONFIRMED protocol facts with evidence.
Hypotheses live in `docs/reverse-engineering.md` until verified.

## 1. Transport

- Game session: **standard Microsoft DirectPlay 8**, instantiated via COM
  (`CoCreateInstance`) with `CLSID_DirectPlay8Server/Client/Peer`; transport via the
  TCP/IP service provider (`CLSID_DP8SP_TCPIP`, also IPX + modem present).
  [CONFIRMED: static GUIDs in HD2DS.exe/HD2.exe — see docs/reverse-engineering.md §3.5]
- Wire protocol reference: Microsoft Open Specs `[MC-DPL8R]` (DirectPlay 8 Protocol:
  Reliable, over UDP) and `[MC-DPL8CS]` (Core and Service Providers).
- Server discovery: GameSpy over raw WinSock 1.1 (WSOCK32.dll), UDP. [CONFIRMED: static]

## 2. DirectPlay-8 message ids referenced by the game

The game's network layer names these DPN message ids (order as found in strings):

```
DPN_MSGID_TERMINATE_SESSION
DPN_MSGID_SERVER_INFO
DPN_MSGID_SEND_COMPLETE
DPN_MSGID_RETURN_BUFFER
DPN_MSGID_REMOVE_PLAYER_FROM_GROUP
DPN_MSGID_RECEIVE
DPN_MSGID_PEER_INFO
DPN_MSGID_INDICATED_CONNECT_ABORTED
DPN_MSGID_INDICATE_CONNECT
DPN_MSGID_HOST_MIGRATE
DPN_MSGID_GROUP_INFO
DPN_MSGID_ENUM_HOSTS_RESPONSE
DPN_MSGID_ENUM_HOSTS_QUERY
DPN_MSGID_DESTROY_PLAYER
DPN_MSGID_DESTROY_GROUP
DPN_MSGID_CREATE_PLAYER
DPN_MSGID_CREATE_GROUP
DPN_MSGID_CONNECT_COMPLETE
DPN_MSGID_CLIENT_INFO
DPN_MSGID_ASYNC_OP_COMPLETE
DPN_MSGID_APPLICATION_DESC
DPN_MSGID_ADD_PLAYER_TO_GROUP
```

_(Wire encoding of these ids, plus any game-specific framing/checksums, is NOT yet
confirmed and is the subject of the next RE step.)_

## 2b. DirectPlay 8 Reliable frame layer [CONFIRMED: MS Open Spec MC-DPL8R]

Implemented in `src/hd2server/directplay/reliable.py`. Frame formats (little-endian):

**CFRAME** (CONNECT/CONNECTED/HARD_DISCONNECT), 16-byte header:
```
offset 0  bCommand    0x80 CFRAME | 0x08 POLL (CONNECT/CONNECTED set POLL;
                      HARD_DISCONNECT does not)
offset 1  bExtOpCode  0x01 CONNECT, 0x02 CONNECTED, 0x03 CONNECTED_SIGNED,
                      0x04 HARD_DISCONNECT, 0x06 SACK
offset 2  bMsgID      echoed in bRspId by responder
offset 3  bRspId      0 on CONNECT; echo of peer's bMsgID otherwise
offset 4  dwCurrentProtocolVersion  = 0x00010006 (major 1, minor 6 = coalescence+signing)
offset 8  dwSessID    random; echoed by responder
offset 12 tTimestamp  tick count (ms)
```

**DFRAME** (data), minimum 4-byte header, then optional fields:
```
offset 0  bCommand  0x01 DATA | 0x02 RELIABLE | 0x04 SEQUENTIAL | 0x08 POLL |
                    0x10 NEW_MSG | 0x20 END_MSG | 0x40 USER_1 | 0x80 USER_2
offset 1  bControl  0x01 RETRY | 0x02 KEEPALIVE_OR_CORRELATE | 0x04 COALESCE |
                    0x08 END_STREAM | 0x10 SACK1 | 0x20 SACK2 | 0x40 SEND1 | 0x80 SEND2
offset 2  bSeq      sequence id (starts 0)
offset 3  bNRcv     next expected seq (acks all lower)
[+4B dwSACKMask1][+4B dwSACKMask2][+4B dwSendMask1][+4B dwSendMask2]  per bControl
[+8B ullSignature]  when signing negotiated
[+4B dwSessID]      on KeepAlive frames only
payload (variable)
```

**Handshake** (unsigned): connector sends CONNECT → listener replies CONNECTED
(POLL set) → connector replies CONNECTED (POLL clear) → established.

`directplay/host.py` sends KeepAlives and acknowledges with SACK frames. A client that is silent for 30 s
(or four KeepAlive intervals, if longer) is dropped; the limit is local policy.

**Leaving** [CONFIRMED: experiment] (`original-leave-2026-12-22.log`; the same first frame from a
real client in `own-server-real-leave-dp8-2026-12-22.log`): the client sends an empty data frame with
END_STREAM (`3f 08 seq nrcv`). The original host answers at once with a SACK and its own `3f 08`
frame, which the client acknowledges, and tells the other players (session message 2) about
50 ms later. Without the answer the client repeats its frame and waits on a black screen.
This server does the same; it repeats the answer with RETRY when the client repeats its frame.

Known gap: a lost KeepAlive of the server is not sent again, although it has a sequence number. If
the client insists on the order of frames it would then also miss the answer above and wait for its
own timeout [HYPOTHESIS].

**LAN list** [CONFIRMED: experiment]: the 16 bytes of ApplicationData in the enumeration answer are
bit fields, listed under "LAN list data" below. Checked with 8, 9, 16 and 32 slots and 1 to 17 players on
the original server, and in the list of a real client. The client shows exactly "0 of 16" as "0 / 33"
and refuses to join, with the original server too, so an empty server for 16 announces 15.

**Refusal**: Core message `0xC5` (`DN_CONNECT_FAILED`, [MC-DPL8CS] §2.2.1.3), the HRESULT `0x80158260` (`DPNERR_HOSTREJECTEDCONNECTION`,
"the host application declined"), offset and size of the reply data, and the reply: one byte with the reason [CONFIRMED: static, 0x77E020].
In the order of the original's checks: 7 the client's version is another one, 3 `maxclients` players are there, 4 the password is wrong. The version is
two `u32` from byte 20 of the client's 84 bytes of connect data, 1 and 12 (recorded). This server sends 7 and 3; it has no passwords, and it lets
a client in that sends no connect data at all, which the original refuses with 7. Such a refusal was seen twice from the original server on `-port 32000`,
but the reply byte was not written down then. A real client shows "Za dużo graczy." for 3 and "Niewłaściwa wersja" for 7, and ends the connection by itself with END_STREAM at once
[CONFIRMED: experiment, this server, 2026-12-24, the refusal forced for the test]; a client that does not is forgotten after 30 s of silence.
The `u32` at byte 28 is the edition: 1 from `HD2.exe` and 2 from `HD2_SabreSquadron.exe`. `HD2DS_SabreSquadron.exe` declines 1 with reason 7; `HD2DS.exe` lets both in
[CONFIRMED: experiment, scripted clients, both original servers in LAN mode, 2026-12-25]. This server does the same. The edition of a server is in its LAN listing (field 3 below: 1 or 2)
[CONFIRMED: experiment] and in the GameSpy key `expansion` (1 recorded, 2 [CONFIRMED: static]).

A repeated connect-info request gets the same reply again, with the same sequence and the RETRY bit
(unit-tested; not observed with an original client).

**Not yet implemented**: selective retransmission from SACK masks, the retry timer, CONNECTED_SIGNED/signing, coalesced payloads.

## 2c. Before joining from the internet list [CONFIRMED: static, HD2DS.exe; steps 1 and 2 also by experiment, 2026-12-26]

With `domain internet` the original lets only those in whom it knows from an exchange on UDP base + 2 (0x78B750, 0x78B3E0, 0x78B570, 0x77E020). Each datagram is a text whose bytes are XOR 0xA0,
followed by a `u32`, the sum over the wire bytes before it of `(c << 16) | c` with `c` the byte as a signed number: `c * 0x10001` below 0x80, else just `c`.

1. The client sends `c:NAME`. The server notes address, port and name, at most 100 of them, each for 15 s.
2. The server sends `c:CHALLENGE` with a NUL (8 small letters in the recording, for example `c39accd8c2cdc9cdcdd3a066fdffff` = `c:lxbmimms`), again every 200 ms until it is answered.
3. The client sends `r:RESPONSE:NAME`. The original has the response, made with the CD key, checked by GameSpy's server for keys.
4. The server repeats every 200 ms one letter without NUL: `m` when it agrees, `u` when the reason that came back begins with "C", `e` for all other reasons.

Then the client opens its DirectPlay connection. If its address and name are not among those who got `m`, it is declined with reason 5, and with 6 after a `u`.
This server does the same when it has a master, but it cannot check CD keys: every response gets `m` (`gamespy/admission.py`). Differences, all local policy: 8 ports of one address wait at once; the challenge comes
5 times at that pace, then once a second; who never responds is ignored for 15 s more, as a forged greeting could otherwise let two such servers talk to each other for ever. `m` is repeated for 15 s, while
the original stops when the player has joined. A real client in internet mode went through these steps with it and joined (2026-12-28, INTEROP B83), but from a row whose address was typed in, on the same computer; nobody has joined from the master's own entry yet.

## 3. Server discovery (GameSpy)

- Master server host template `%s.master.gamespy.com`, backups `%s.ms%d.gamespy.com`.
  Community-confirmed HD2 hosts: `hd2.master.gamespy.com` (69.10.30.248),
  `hd2.available.gamespy.com`, `hd2.ms14.gamespy.com` (69.10.30.247, CD-key auth).
  Master query port UDP 27900. [CONFIRMED: community]
- Live community masterlist replacement: RpR Clan hosts `78.47.255.224`, reached by
  redirecting the three gamespy domains in the Windows hosts file. [CONFIRMED: community]
  Re-checked 2026-12-22: <https://www.rprclan.com/hd2/play-online> still lists that address for
  `hd2.master`, `hd2.available` and `hd2.ms14`. An undated guide
  (<https://autoconfig.hidden-and-dangerous.net/articles/fixing-hidden-and-dangerous-2-multiplayer>)
  uses Qtracker, `65.112.87.186`, UDP 27900 instead; whether that one answers is [UNKNOWN].
- **That master listed one more server while this one ran** [CONFIRMED: experiment, 2026-12-27, one start and one stop]: the answer to a list request (TCP 28910, SDK server browser, no filter) had 282 bytes before, 289 while this server sent its heartbeats, and 282 again within a minute after it had stopped: one entry of flags, address and port.
  It sends **no challenge** and does not answer the SDK's availability check, so a heartbeat without an answer is no fault. The entry itself was not decrypted, so that it is this server follows only from the times; no client has joined from that list yet.
  Again on 2026-12-28, two starts: 7 bytes more each time while it ran, and 7 less about 6 s after a stop with the shutdown heartbeat. After a stop without one the entry stayed for more than 85 s and was gone at most a minute later. Seven bytes hold no private address. While the old entry was still there, the second start got one of its own beside it: a restart does not replace what a crash leaves.
  Perhaps the router had given it another outside port; then the listed port need not be base + 3 [HYPOTHESIS]. A few minutes before, in another run, a real client on the same computer showed ten servers of others and not this one [CONFIRMED: experiment]; whether the master listed it at that moment was not measured. Its counter read 10/10 [UNKNOWN what it counts].
  Possibly it asks the public address, and the router does not let that back in; then only a client behind another router can show whether joining works [HYPOTHESIS].
- Challenge/response handshake confirmed by the string
  "No challenge value was received from the master server."

[CONFIRMED: experiment, 2026-12-26] Behind `gamename` a heartbeat has the same bytes as the answer to a query, players and teams included. One is sent every 60 s; 20 s and 40 s
after it comes a sign of life, `08 | instance_id[4]`.

[CONFIRMED: experiment, HD2DS_SabreSquadron.exe with `domain internet`] At its start the original says up to three times that it is new (`statechanged` 3), 10 s apart. Whoever makes it answer ends that:

| Recorded | Heard by the original | `statechanged` 3 at | Then |
|---|---|---|---|
| 2026-12-28, three starts with the community master and one with a silent listener on the same computer | nothing | 0, 10, 20 s | signs of life at 40 and 60 s, a heartbeat at 80 s, and so on (the longest start, 150 s) |
| 2026-12-28, listener on the same computer | one query at 3 s | 0 s | sign of life at 20 s |
| 2026-12-28, listener on the same computer | a challenge from it at 3 s, answered | 0 s | sign of life at 20 s |
| 2026-12-26, listener on the same computer | a query every second | 0 s | signs of life at 20 and 40 s, a heartbeat at 60 s |

Since B84 this server does the same; before, it said so once. Whether a packet that it does not answer also ends the announcements is [UNKNOWN]; here it does not.

The community master never answered. It listed the original like this server (section 2c), and an entry left without a shutdown heartbeat was there 30 s later too.
The original names all four local addresses of the computer, in the order of `gethostbyname`; before B84 this server named two. Here the address of the route to the master is added when that list lacks it, and no more than 8 are named (local policy).
In a start of about 40 s all that its process sent on the network card was three heartbeats and four UDP packets to port 1900 of an address in the LAN; nothing answered those. Port 1900 is that of UPnP, seen before from DirectPlay (`docs/platforms.md`). That it asks for open ports, and which, is [HYPOTHESIS]; this server asks for none.

The server sends QR2 heartbeats from `base + 3` to the community master on UDP 27900:
`03 | instance_id[4] | NUL-separated key/value pairs | NUL | player/team sections`.
The server key list covers `localipN`, `localport`, `natneg`, optional `statechanged`
(`3` on startup, `2` on shutdown), `gamename=hd2`, and the server metadata. The
shutdown heartbeat (SDK; not recorded) omits metadata and player/team sections.

The master sends `FE FD 01 | instance_id[4] | ASCII challenge | NUL`. The server
replies `01 | instance_id[4] | encoded answer | NUL`. The answer is the challenge
without its terminator, encrypted with the HD2 game key using the QR2 algorithm,
then Base64-encoded after zero-filling its last three-byte group. The browser's
TCP 28910 list request is handled by the master, not the game server.

**Query packet** (client→game-server), confirmed from a community C# query sample (The Golden Squadron, 2009; not redistributed):
```
FE FD 00 43 4F 52 59 FF FF FF      (0xFE 0xFD header, 0x00, "CORY", 0xFFFFFF)
```
**Query port** = game session port + 2 (server on 11001 → query on 11003). [CONFIRMED: community]

**Response** (server→client) is a NULL-separated key/value stream — NOT the classic
GameSpy `\key\value\` text form. Byte-exact capture from the original dedicated server
(`-port 11007 -sessionname testgame -mapname Africa1 -style deathmatch -dedicated 1`,
238 bytes), field order:

```
\x00 CORY                      (leading null + "CORY" echo of the query)
hostname testgame              (then key\x00value\x00 pairs)
gamever 1.12
hostport 11007
mapname Africa1
numplayers 0
maxplayers 32
gamemode 0
gametype Deathmatch
isdedicated 1
password 0
voicechat 0
expansion 1
\x00                            (end of the fields)
\x00\x00                        (0 players)
player_ score_ deaths_ ping_ team_ \x00
\x00\x01                        (1 team)
team_t score_t \x00
axis 0
```

Reimplemented byte-for-byte in `src/hd2server/gamespy/query.py` (verified by a
byte-equality test against the captured response).

**Players and teams** [CONFIRMED: static, HD2DS.exe 0x795AD0, 0x77A770, 0x77A8F0, 0x77AAA0; the empty answer above fits]: after the fields a
NUL, then per section `u16` big-endian number of entries, the field names, a NUL, and the values entry after entry, each as text with a NUL.
A player: name, points, deaths, ping in milliseconds, side (0 Axis, 1 Allies by the uniform, 2 before the player has appeared). Deathmatch has one team, "axis",
the other styles "axis" and "allied", with the points for zones. An answer has at most 2048 bytes. The original server opens this port only with
`domain internet`. Empty answers were recorded there for deathmatch, objectives and cooperative (2026-12-26, a copy whose address of the master was changed to 127.0.0.1, so nothing
left the computer). None with players: in that mode the original declines scripted clients with reason 5 (section 2c), because they have not shown a CD key.

In this server: `numplayers` and the list hold the players who loaded the map, while the original counts everybody connected. The ping is that of the
clock (one way), which is the original's field too. The side is that of the newest uniform, also between two lives or rounds; the original takes over a newly
chosen side when a round ends [CONFIRMED: static, 0x6DA600]. Answers are limited to 5 a second per address and 50 in all (local policy).

Game name: the response has no `gamename` field; the query port is base port + 3
(server binds base+1..base+3).

## 4. DirectPlay 8 host enumeration (LAN) [CONFIRMED: experiment]

Captured client↔server enumeration in `domain local` (LAN) mode (loopback capture,
`captures/hd2_lan_loopback.pcapng`):

* Client broadcasts an enum query from UDP **2302** (IPv4 `255.255.255.255`, IPv6
  `ff02::130`) to the server's session port. Query payload: `00 02` (ENUM_QUERY),
  2-byte sequence, then the application GUID.
* Server replies from its session port with `00 03` (ENUM_RESPONSE): length/offset
  fields, a zeroed instance GUID, the application GUID, the session name as a
  0-terminated UTF-16-LE string, and what the LAN list shows (below).
* **Application GUID** (constant, needed for client compatibility):
  `{2AE5B082-CFA0-11D4-9E1D-0050FC213DE6}`, on the wire `82b0e52a a0cfd411 9e1d0050 fc213de6`
  (a version 1 UUID, made on 2000-12-11).
* **LAN list data**, LSB first: 2 zero bits, the map's name with NUL, `u8` 12 and `u8` 1 (version
  1.12), `u3` style, `u1` dedicated, `u6` slots, `u6` players, `u1` password, `u16` port (31567 in LAN mode, whatever the real
  one is), `u1` voice chat, `u2` 1; one byte more than needed [CONFIRMED: static]. The original's answers for Africa1,
  Normandy and Burma1 are rebuilt exactly [CONFIRMED: experiment, 2026-12-22]. The last `u2` is [UNKNOWN].
* In LAN mode the server binds EPHEMERAL session ports (e.g. `31567`), not the fixed
  `base+1..base+3` layout used in `domain internet` mode. Full enum-response decode
  (offset/size semantics) needs [MC-DPLHP].
