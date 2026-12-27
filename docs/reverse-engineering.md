# Reverse-engineering findings

All findings labelled with confidence. Evidence = offsets / strings / references / experiments.
Original files are read-only reference; offsets refer to them, never include their content.

## 1. Analysis tooling (historical Windows host, 2026-12-11)

radare2/rabin2, tshark/Wireshark, 7z, sqlite3 and Python 3.15 were used; Ghidra, LLVM and
binwalk were not installed (use `rabin2 -zz` instead of `strings`). The current
development environment is described in `docs/platforms.md`.

## 2. Binary inventory

All `HD2DS.exe`, `HD2DS_SabreSquadron.exe`, `HD2.exe`, `HD2_SabreSquadron.exe`,
`ServerLauncher.exe`, `H&D2.exe`, `HD2SS.exe`, `rw_data.dll`, `LS3DF.dll`, `LS3DRF.dll`:

- `arch x86`, `bits 32`, `class PE32`, `machine i386`, `os windows`, `subsys Windows GUI`.
- `lang msvc` (game exes) / `lang c` (launcher + small exes).
- `stripped false` → symbols/debug info present [CONFIRMED: static].
- `canary true`, `nx false`, `pic false`, `crypto false`.

Sizes: HD2.exe and HD2_SabreSquadron.exe 6,889,472 B, HD2DS.exe and HD2DS_SabreSquadron.exe 5,214,242 B. Correction (2026-12-24): each pair has
equal sizes but is two builds of one program, linked minutes apart. Only the Sabre Squadron builds name `SabreSquadron.dta` and `PatchX01.dta` to
`PatchX03.dta`, and `hd2ds_sabresquadron.exe`. Both servers have the same version numbers 1 and 12.
`H&D2.exe` / `HD2SS.exe` = 12,288 B each — tiny launchers.

## 3. Networking stack [CONFIRMED: static — import tables + strings]

### 3.1 Imported DLLs

| Binary | Network-relevant imports |
|--------|--------------------------|
| HD2DS.exe | WSOCK32.dll, MPR.dll (WNetAddConnection2A/Cancel), KERNEL32 (ConnectNamedPipe/DisconnectNamedPipe) |
| HD2.exe | WSOCK32.dll, MPR.dll |
| ServerLauncher.exe | WS2_32.dll (bind, closesocket, htons, socket, WSAStartup, WSACleanup), KERNEL32 (CreateProcessA) |
| rw_data.dll | no sockets — it is the `.dta` archive library |
| LS3DF/LS3DRF.dll | renderer (d3d8, binkw32, dsound, vorbisfile) |

### 3.2 WSOCK32.dll functions used (ordinal → name)

HD2DS.exe and HD2.exe import the same set (via ordinals). Mapping to WinSock 1.1 exports:

```
2 bind, 3 closesocket, 4 connect, 6 getsockname, 7 getsockopt, 8 htonl, 9 htons,
10 inet_addr, 11 inet_ntoa, 12 ioctlsocket, 14 ntohl, 15 ntohs, 16 recv, 17 recvfrom,
18 select, 19 send, 20 sendto, 21 setsockopt, 22 shutdown, 23 socket, 52 gethostname,
57 (host lookup), 115 WSAStartup, 116 WSACleanup, 151 __WSAFDIsSet
```

Both UDP (`sendto`/`recvfrom`) and TCP (`send`/`recv`/`connect`/`bind`/`listen`-capable)
primitives are used → the protocol uses both transports.

### 3.3 DirectPlay-8 message layer [CONFIRMED: static — string table]

Both HD2DS.exe (offset ~0x004858ac, `.data`) and HD2.exe (offset ~0x00444c78, `.data`)
contain the full set of DirectPlay-8 message-id name strings:

`DPN_MSGID_TERMINATE_SESSION, SERVER_INFO, SEND_COMPLETE, RETURN_BUFFER,
REMOVE_PLAYER_FROM_GROUP, RECEIVE, PEER_INFO, INDICATED_CONNECT_ABORTED, INDICATE_CONNECT,
HOST_MIGRATE, GROUP_INFO, ENUM_HOSTS_RESPONSE, ENUM_HOSTS_QUERY, DESTROY_PLAYER,
DESTROY_GROUP, CREATE_PLAYER, CREATE_GROUP, CONNECT_COMPLETE, CLIENT_INFO,
ASYNC_OP_COMPLETE, APPLICATION_DESC, ADD_PLAYER_TO_GROUP`.

Format string `index: %d name: %s dpnid: %x \n` (HD2DS.exe 0x00485cf4) confirms the game
tracks DirectPlay player ids (`DPNID`). `CoCreateInstance` is imported (OLE32) but no
`dpnet.dll`/`dplayx.dll` import exists → the game speaks the DirectPlay-8 **wire protocol
over raw WinSock** rather than linking Microsoft's DP8 provider.

### 3.4 GameSpy server discovery [CONFIRMED: static — HD2.exe client strings]

```
%s.master.gamespy.com                 (master server host template)
%s.ms%d.gamespy.com                   (master backup template)
gamestats.gamespy.com                 (stats host)
Software\GameSpy\GameSpy 3D\Registration   (registry key)
No challenge value was received from the master server.   (challenge/response)
gamespylogo, GB_ServerList, %s\ServerList.bin
bport, hostport, localport, port %d, HD2 port %d
brefresh status, brefresh list
```

Community-confirmed HD2 GameSpy hosts [CONFIRMED: community]:
`hd2.master.gamespy.com` (69.10.30.248), `hd2.available.gamespy.com`,
`hd2.ms14.gamespy.com` (69.10.30.247, CD-key authorization). Master query goes to
UDP port 27900; the server uses **3 consecutive UDP ports** (base `N`, `N+1`, `N+2`)
with `N+2` used for the master-server link. [CONFIRMED: community + Readme port note]

GameSpy query protocol strings [CONFIRMED: static — HD2.exe `.data`]:
`\basic\info\`, `\status\`, `\echo\test` (client→server queries) and the final
response template `final\queryid\1.1`. Client port constants 11000–11009 present
in HD2.exe (default server/query port range).

### 3.5 Networking architecture — DirectPlay 8 CONFIRMED

- Raw WinSock (WSOCK32.dll, UDP+TCP) + `CoCreateInstance` (OLE32) + `DPN_MSGID_*`
  strings, with **no** `dpnet.dll` in the import table.
- **CONFIRMED [static]**: both `HD2DS.exe` and `HD2.exe` embed the standard DirectPlay 8
  COM GUIDs (found at `.rdata` offsets below) → the game instantiates the standard
  Microsoft DP8 runtime (`dpnet.dll`) via COM, NOT a private reimplementation:

```
CLSID_DirectPlay8Server   HD2DS.exe@0x458f80  HD2.exe@0x4190a8
CLSID_DirectPlay8Client   HD2DS.exe@0x458f90  HD2.exe@0x4190b8
CLSID_DirectPlay8Peer     HD2DS.exe@0x458f70  HD2.exe@0x419098
IID_IDirectPlay8Server    HD2DS.exe@0x458f40  HD2.exe@0x419068
IID_IDirectPlay8Client    HD2DS.exe@0x458f20  HD2.exe@0x419048
IID_IDirectPlay8LobbiedApplication  HD2DS.exe@0x458e80  HD2.exe@0x418fa8
CLSID_DP8SP_TCPIP         HD2DS.exe@0x458ec0  HD2.exe@0x418fe8
CLSID_DP8SP_IPX           HD2DS.exe@0x458ef0  HD2.exe@0x419018
CLSID_DP8SP_MODEM         HD2DS.exe@0x458ee0  HD2.exe@0x419008
```

→ Session transport = DirectPlay 8 over the TCP/IP (and IPX/modem) service provider.
Microsoft's open wire-protocol specs `[MC-DPL8R]` (Reliable, UDP) and `[MC-DPL8CS]`
(Core and Service Providers) are the implementation reference for M2.
WSOCK32.dll is used separately for the GameSpy query, not the game session.

### 3.6 Dynamic analysis attempt (2026-12-11)

- `HD2DS.exe` runs on Windows 11 (LS3D engine V5.59.5 initializes, `Log.txt`).
- Server accepts the documented command line and writes a config dump to
  `XDServer_<port+1>.txt` (default port 11000 → file `XDServer_11001.txt`).
- **Blocker**: after engine init the process goes idle and never binds any UDP/TCP
  socket (0 sockets; 0 GameSpy/DirectPlay packets captured on loopback). Consistent
  with DirectPlay 8's TCP/IP SP failing to initialize on Windows 11 (legacy feature).
  Enabling the "Legacy Components > DirectPlay" Windows feature likely requires admin.
  **Resolved later (§15):** with DirectPlay enabled the server binds and answers; on the
  test host it bound IPv6 link-local only (see `docs/knowledge/history.md` §6).

### 3.7 Binary patch — GameSpy master redirect

Consolidated in §15.

## 4. `rw_data.dll` = `.dta` archive library [CONFIRMED: static — exports + magic]

Exports are all `dta*`: `dtaOpen, dtaClose, dtaCreate, dtaDelete, dtaRead, dtaWrite,
dtaSeek, dtaFlush, dtaOpenWrite, dtaAddDir, dtaAddExtension, dtaAddFQLExtensionFilter,
dtaGetPackDirectAccess, dtaGetTime, dtaBin2Text, dtaFQLBegin/FQLEnd, dtaOpenFileLog, ...`
(stdcall decorations `_name@N`).

`.dta` magic (file head):
- `Others.DTA`, `Scripts.dta`, `Maps.dta`, `Missions.dta`, `Models.dta`, `Sounds.dta`,
  `LangEnglish.dta`, `Patch.dta`, `SabreSquadron.dta` → magic `ISD0`.
- `PatchX01.dta` → magic `ISD1` (different/updated format revision).

- Correction (2026-12-22): `LangEnglish.dta`, `Patch.dta` and `SabreSquadron.dta` in the current
  `game/` copy are also `ISD1`; `Maps_U.dta` is `ISD0`.

→ `ISD` = Illusion Softworks Data archive. Illusion Softworks (now 2K Czech) also shipped
the `.dta` format in Mafia; community knowledge may cover it [to verify].

## 5. ServerLauncher [CONFIRMED: static — strings]

- Reads `ServerConfigs\*.cfg` (default `Default.cfg`), `mpmaplist.txt` (XML),
  `ServerLauncher.dat` (UTF-16LE localization — message ids 1001…1087).
- Config keys seen: `sessionname, port, dedicated, coopdifficulty, cooplives` and game
  styles `deathmatch, cooperative, occupation`.
- Launches `HD2DS.exe`, `HD2DS_SabreSquadron.exe`, or `HD2DS_SS_DEMO.exe` via CreateProcessA;
  `GetCommandLineA` used → passes command-line args to the server.
- Port check: `Port '%i' is not free, can't be used. (range %i - %i)` (msg 10064) →
  binds a socket to test availability (uses WS2_32 bind/socket/closesocket/htons).
- `MAP_LIST tag not found`, `Invalid xml element format`, etc. → it parses mpmaplist.txt
  as XML (the "MAP_LIST" root tag).

## 6. `mpmaplist.txt` [CONFIRMED: static — file content]

XML, root `<MAP_LIST>`, children `<GAMESTYLE type="...">` (deathmatch, cooperative, ...),
each with `<MAP name dir>` and optional `<ALLOWEDITEMS version>` → `<ITEM item_id item_num
ammo_num>` lists. ~106 KB. Style names tie to game modes.

## 7. Game-style names [CONFIRMED: static — strings]

HD2DS.exe `.data` (~0x0047f038): `BALANCED, cooperative, teamplay, hd2multiplayer,
deathmatch`. ServerLauncher: `deathmatch, cooperative, occupation`.

## 8. Other notable strings (leads, not yet resolved)

- HD2DS.exe `.data` (~0x0047xxxx): extensive game-script API surface — `CSC_*`, `FRM_*`,
  `HUMAN_*`, `ITEM_*`, `SetPlayerInput`, `CheckpointJoin`, `_GetDistToActivePlayer`,
  `_AllPlayersDead`, `C_PlayerAiBrain::ServerLoad`, `HeavyFireSupportModule`,
  `tables\airsupport.tbl`. → the server embeds the game's script engine (missions).
- Serialization tags in `.text`: `=LMAP`, `=OBJ_`, `=SNGM`, `=SMMR` — the game-state
  serialization format uses these binary tag markers.
- `send svcl car impuls` / `send clsv car impuls` — client↔server vehicle impulse messages.
- `bmultiplayernet`, `bmultiplayerlan`, `bsingleplayer` — mode flags.
- `PlayersProfiles` — profile directory.

## 9. Open questions

- DirectPlay 8 framing, COM `dpnet.dll` usage and the GameSpy query/QR2 protocol are
  resolved — see §3.5 and `docs/protocol.md`.
- Remaining game-session semantics (round start, scoring, map change) — open; tracked in
  `PLAN.md` backlog B2/B5/B6.

## 10. `.dta` archive format (ISD0) [CONFIRMED: experiment + community source]

Verified by decrypting `Others.DTA` and matching the header arithmetic
(`num_files=2969`, `content_size = 2969*28`) and by reading real entries
(`TABLES\anim.sav`, `TABLES\items.sav`, ...). Format matches the community
`DTAUnpacker` reference (MassaSnygga / jovan-s).

Layout:
- 4 bytes magic `ISD0` (`ISD1` differs, see §10.1).
- 16-byte header (obfuscated): `num_files`, `content_offset`, `content_size`, `extra`.
- Content table (`num_files` × 28 bytes, obfuscated): `extra1`, `file_offset`,
  `extra2`, `name_hint[16]` (16-byte name hint, may truncate long names).
- Per file at `file_offset`: 32-byte header (`extra1..4`, `file_size`, `extra5`,
  `name_len`, `pad[7]`) + `name_len` obfuscated filename bytes + the data.
  `extra2` is the flags field; all sampled files (about 210 in five archives) have 0x20: the
  data are blocks of 32 KiB, each a `u32` (low 16 bits = stored size) and the obfuscated type byte and
  block, with the types of §10.1 [CONFIRMED: experiment, 2026-12-22]. Until then this section
  wrongly said that the data are raw. The tests write such raw data without the flag.

Obfuscation (symmetric XOR): 8-byte chunks → `[dword0 ^ key2, dword1 ^ key1]`;
trailing bytes XOR with `key2` then `key1` little-endian bytes. Equivalent to the
original `~((~x) ^ key)`.

Per-archive keys [CONFIRMED: community]:
```
Maps.dta        0xF26527FA 0xB438D0A5
Missions.dta    0x22BCDA98 0x7654A3F0
Models.dta      0x10ACB252 0x5D805259
Others.dta      0x65F7AB23 0xEA85902A
Sounds.dta      0x8D2965CA 0x4FE85106
Scripts.dta     0xCF761298 0x0AB4E72D
```

Implemented and tested in `src/hd2server/gamefiles/dta.py`.

What the archives and loose files of the installation hold (all opened 2026-12-22): sounds, models, pictures, texts and
films are for the client only. Rules of the server are in the programs, `TABLES\items.sav`, `mpmaplist.txt`, the maps, and
the scripts of `Scripts.dta` (3,182), `Patch.dta` (701) and `SabreSquadron.dta` (2,165), see `docs/reference/map-objects.md`,
"Scripts".

### 10.1 `ISD1` revision [CONFIRMED: experiment, 2026-12-22]

Derived from the archive bytes (header arithmetic, known plaintext) and checked by exact-size
decoding: every sampled block consumed its whole input and produced its declared size.
Coverage: all files of `LangEnglish` (4,560), `Patch` (1,059) and `PatchX01` (1), and every third
file of `SabreSquadron` (3,246 of 9,736); the block tables were checked for all files.

- Same XOR obfuscation (restarting for each structure and block) and content table as `ISD0`;
  table `extra2` is the offset of the file data.
- Archive header: `num_files, content_offset, content_size, extra, extra` (5 × u32).
- File header, 32 bytes: `u32 distance to the end of the file entry`, `u32 flags`
  (0x20/0x21/0x80, [UNKNOWN]), `FILETIME`, `u32 size`, `u32 block_count`, `u32` [UNKNOWN],
  `u8 name_len`, 3 bytes [UNKNOWN]; then the name.
- `block_count` = ceil(size / 32768) plain `u32` words: low 16 bits = stored size, high 16 bits
  [UNKNOWN]. Then `block_count` obfuscated type bytes, then the blocks.
- Type 0 = stored. Type 1 = LZSS: big-endian u16 flags, MSB first; 0 = literal; 1 = 16-bit
  token, 12-bit offset + 4-bit length (copy `length + 3`); offset 0 = run of
  `(length << 8 | next byte) + 16` copies of the following byte.
- Types 8, 12, 16, 20, 24, 28, 32 occur only in WAV files (audio codec, not decoded).

Keys (from `content_size = 28 × num_files` and `content_offset + content_size = file size`):

```
LangEnglish.dta    0xA0A0A0A0 0xA0A0A0A0
Patch.dta          0x10ACB252 0x5D805270
PatchX01.dta       0xA0A0A0A0 0xA0A0A0A2
SabreSquadron.dta  0xA0A0A0A0 0xA0A0A0A1
Maps_U.dta (ISD0)  0xF26520FA 0xB038D1A1
```

### 10.2 Names of the items: `TABLES\items.sav` [CONFIRMED: shipped file, 2026-12-22]

The item numbers of the network messages are the places in this table (253 items in `Patch.dta`, 495 with
Sabre Squadron). A `u32` 0 is an unused number; 1 is followed by 504 bytes; bytes 0xCD fill the end. Read by `gamefiles/items.py`:

| Offset | Field |
|---|---|
| 0 | `u32` 0 ammunition, 1 weapon, 2 equipment and clothing |
| 4 | name of the model |
| 0x54 | name shown to players (28 bytes) |
| 0x6C, 0x70 | `f32` weight in kilograms, `u32` size 0 to 2 [CONFIRMED: static] |
| 0x84 | `u32` kind: 1 knife, 2 mine, 3 grenade, 4 firearm, 6 uniform, 7 medical kit, 8 worn on the back, 9 head gear, 0 others |
| 0x90, 0x94, 0x98, 0x9C | of what is worn on the back: `u32` 0 for a backpack; `f32` kilograms, `f32` volume, `u32` largest size that go in [CONFIRMED: experiment, volume and size] |
| 0x94 | `f32` power |
| 0x98 | `i32` of weapons: group of the shot in `Tables\IngameSounds.def` (`docs/reference/soldiers.md`) [CONFIRMED: shipped file] |
| 0xBC, 0xC0 | `f32` reach in metres and loss per metre beyond it |
| 0x9C, 0xB8 | `f32` ms between two uses; muzzle speed [CONFIRMED: static] |
| 0xB4, 0xC4 | `f32` ms of loading [CONFIRMED: experiment, Kar 98]; scatter in degrees [HYPOTHESIS] |
| 0xAC | `f32` of ammunition: shots in one magazine or clip [CONFIRMED: shipped file] |
| 0x140, of pistols 0x130 | `u32` class by which soldiers of the map shoot (`docs/reference/soldiers.md`, "Rate of fire") [CONFIRMED: static; experiment] |
| 0x148, 0x150 | `u32` item of the ammunition, of firearms and of cannons, if `u32` 0x108 or 0x110 is 5; if that is 0 (pistols, mounted cannons) at 0x138, 0x140 [CONFIRMED: shipped file] |
| 0xBC, 0x94 of cannons and launchers | `f32` metres a second of what they fire; the power with which it goes through things [CONFIRMED: static] |
| 0xD0, 0xE0, 0xE4 | fuse in ms, power and radius of the explosion [CONFIRMED: static] |

Read from the program [CONFIRMED: static]: a fall takes `(height - 3 m) * 240`, at most 1000, if `fallingdmg` is
set; a knife reaches 1.2 m with power 500. Both are implemented
(`docs/reference/session-transport-31568.md`, "Hits, death and respawn").

Explosions (`docs/reference/session-transport-31568.md`, "Explosions") [CONFIRMED: static]:

* A thrown grenade starts with `max(least, strength * most)` m/s, strength 0 to 1; most is the `f32` at 0xBC (18) and least
  the one at 0xC4 (5). It bounces as a rigid body (HD2.exe `0x4cc520` to `0x4cf440`). Fuse 0 means on contact, which
  ignores the thrower for the first 200 ms.
* An explosion takes `power * |1 - d2 / R|` with the squared distance `d2` and `R = max(radius, largest d2)`. An
  earlier reading missed the square, so the measured victims did not seem to fit. Mines: their
  power and radius are at 0x94 and 0xAC. Confirmed with a debugger on the running server (`0x727640`, `0x726960`, `0x727044`).

Cars in HD2DS.exe [CONFIRMED: static, experiment]: takes a hit `0x4c9b40`, plates `0x4d1540`, people inside `0x4d1370`, destruction
`0x4ca180`, blast of the wreck `0x4ca9a0`, reading the hidden model `0x4d00c0`, the ray of a wheel `0x501b20`.

Power, reach and loss of all 29 weapons in `session/combat.py` are equal to the table (`tests/session/test_combat.py`);
they had been read from the memory of the running server before. Sabre Squadron differs for 23
(reach 35), 26 (power 380, reach 70) and 28 (460, 70, 2.2). Ranges: 0-8 and 10-31 firearms, 33-39 machine
guns and rocket launchers, 53/54 medical kits, 56/57 knives, 60-63 grenades, 66-68 explosives, 70/71
mines, 73-94 and 102-113 head gear, 114-169 uniforms, 170-220 ammunition. No list of
these numbers was found on the web.

### 10.3 The shape of a soldier for shots [CONFIRMED: static, experiment, 2026-12-26]

Read by `gamefiles/figures.py`. What it means for a hit: `docs/reference/session-transport-31568.md`, "The body".

* *Test of a ray* (`0x46e190` in HD2DS.exe). Ten boxes of `models\humanzones.4ds`, on the bones `c f l m h i s t o p` of the soldier
  (parts 0 to 9 of the hit record), are tried in this order and the first that the line enters counts, not the nearest. Before the box of the head comes the
  mesh of the worn helmet, part 11. Nothing met: 0xff.
* *Helmet*. The mesh is the first node of the model that the item names (20 characters at `0x2C` of its record). Its place on the bone `f` is the same for
  all, (0.0167346, 0.138342, -0.0175083), a constant of the program (`0x7f9800`).
* *Pose*. The bones follow the animation of the stance and, for the arms, the one of the weapon in the hands. `TABLES\anim.sav`: two tables of
  22008 bytes with rows of 28 (`u32`, `f32`, 20 characters), then from 44016 on seven tables of 8736 bytes, one for each class, with 91 rows of three stances
  (standing, crouching, lying) of 32 bytes with the name at 4. Row 30 is the one of a soldier who only holds the weapon. The class of a weapon is the `u32`
  at `0x13C` of its item: 1 submachine guns, 3 rifles, 4 light machine guns; pistols, knives and an empty hand have none and leave the arms as they are. What the rest of the file is for: gestures
  and gunners by their names, not used here.
* *Rest*. `!static02NEW` standing, `!drep1` crouching. For lying the table names `#leh1b1`, which the game does not have; the bones recorded are those of the first frame of
  `!leh_vyklL1b`.
* *Animation files* (`models\*.5ds`): `5DS\0`, `u16` 0x7a, together a header of 18 bytes; all offsets count from its end. `u16` tracks, `u16` frames, for every track
  `u32` offset of the name and `u32` offset of the data. A track: `u32` flags (4 rotation, 2 position, 8 scale); for each of them `u16` count, that many `u16` frames,
  padding (rotations to 16 bytes, the others to 4), the values. Rotations are stored inverted.
* *Evidence*. The bones of players on the running original, read from its memory, against the files: ten bones, three stances, all classes, 1 to 14 mm. Of 317
  recorded shots at players at rest 313 met the same part when computed (standing 219 of 223, crouching 55 of 55, lying 39 of 39); the other four passed an edge
  within the 2 cm that a resting soldier sways.
* *Gunners* have a pose of their own seat: the first digit of `SEAT<nn>` in the settings of the model of the gun. 3 (MG 42 and Type 97 on low mounts) is the crouching one, 2 (MG 42 on a high mount or a motorcycle) the standing one,
  1 to 11 mm, on the motorcycle up to 17 mm; the arms of an empty hand. The body faces the gun from the seat and does not move when the gunner looks elsewhere (up to 0.5 radians tried). 1 (Flak) and 6 (a lying MG 42, on one
  map) were not observed. That the other guns with a 3 (`la_pak40`, `la_kan17mmw`, `w_1919crouch`) or a 2 (`w_97stand`, `la_m_bunkr01`) are alike is concluded from the digit [HYPOTHESIS].

## 11. Command-line interface [CONFIRMED: shipped Readme.htm, section 6]

`hd2ds.exe` (dedicated server console) accepts:

```
-cmd / -c                       open the dedicated server console (flag)
-server                         run as a server (flag)
-restart                        restart (flag)
-sessionname <name>
-style <deathmatch|occupation|objectives|cooperative|teamplay|hd2multiplayer>
-mapname <dir>                  add a map to the active list (repeatable)
-dedicated <0|1>                dedicated server (host only, cannot play)
-join <ip>                      connect to a server
-port <n>                       UDP port; game also uses port n+1
-password <pw>
-friendlyfire <0|1>
-voicechat <0|1>
```

Style names span sources: mpmaplist.txt uses `deathmatch|hd2multiplayer|teamplay`;
the Readme and ServerLauncher use `deathmatch|occupation|objectives|cooperative`;
`BALANCED` also appears near style names in HD2DS.exe strings (role unconfirmed).
The server has options of its own (`src/hd2server/server.py`).

## 12. `mpmaplist.txt` schema [CONFIRMED: shipped file]

XML: `<MAP_LIST>` → `<GAMESTYLE type>` → `<MAP name dir>` containing
`<ALLOWEDITEMS version>` (`<ITEM item_id item_num ammo_num>`),
`<ALLOWEDPRESETS>` (space-separated quoted soldier preset names),
`<BALANCED allied axis>`, `<OBJECTIVE type? allied_text axis_text value
vip_uniform_id?>`, `<AIRCRAFTATACK allied axis>`. 30 maps across 3 styles.
Implemented in `src/hd2server/gamefiles/maplist.py`.

## 13. `ServerLauncher.dat` format [CONFIRMED: shipped file]

UTF-16LE, CRLF. `;` = comment. Each line `<id> "<text>"` with printf-style
`%i`/`%s` placeholders. Ids 1001–1094 (localization) + 2000–2147 (codec labels).
Notable: 1064 "Port '%i' is not free…", 1093 "Coop mode is not supported by
original server", 1094 "Map '%s' is not supported… for current game style".
The server does not need this file.

## 14. Dedicated-server configuration surface [CONFIRMED: experiment]

Running `HD2DS.exe -cmd … -server` writes `XDServer_<port+1>.txt` (default port
11000 → `XDServer_11001.txt`) — the full server command/config set with defaults:

```
sessionname "testgame"    style deathmatch         mapname Africa1
domain local              dedicated 1              password ""
maxclients 32             pointlimit 20            roundlimit 0
roundcount 3              warmup 10                respawntime 5
allowrespawn 1            friendlyfire 0           autoteambalance 0
3rdpersonview 0           spawnprotection 5        inversedamage 100
fallingdmg 1              maxfreq 50               maxping 0
maxinactivity 300         allowvehicles 1          autorestart 0
coopdifficulty 3          cooplives -1             allowcrosshair 1
spawnonstart 0            teamlives 1              server
```

Each line is a console command (`<cmd> [value]`); `server` (last) starts the server.
`domain local` selects LAN, `domain internet` registers with the GameSpy master. The `port`
command sets the domain to `internet`, so `domain local` must come after it [CONFIRMED:
experiment, 2026-12-22]. Treat an original-server launch as one that may contact the master. This is the authoritative config surface the
reimplementation must support (see `docs/protocol.md` / M4).

## 15. Binary patch — GameSpy master redirect [CONFIRMED: experiment]

The game hardcodes the GameSpy master hostnames as printf templates. To redirect them
to the live community masterlist (`78.47.255.224`) without editing the Windows hosts
file, the templates are replaced by the literal IP (same length, null-padded). The
server then resolves `78.47.255.224` directly via `gethostbyname` and — after this
patch + DirectPlay enabled — the dedicated server binds its ports and answers queries.

Patched strings and file offsets (``paddr``):

| File | Original | Offset |
|------|----------|--------|
| HD2.exe | `%s.master.gamespy.com` | 0x00445694 |
| HD2.exe | `%s.ms%d.gamespy.com` | 0x00445cc8 |
| HD2_SabreSquadron.exe | `%s.master.gamespy.com` | 0x0044577c |
| HD2_SabreSquadron.exe | `%s.ms%d.gamespy.com` | 0x00445db0 |
| HD2DS.exe | `%s.master.gamespy.com` | 0x004864fc |
| HD2DS.exe | `%s.ms%d.gamespy.com` | 0x00486c48 |
| HD2DS_SabreSquadron.exe | `%s.master.gamespy.com` | 0x004865f4 |
| HD2DS_SabreSquadron.exe | `%s.ms%d.gamespy.com` | 0x00486d40 |

`HD2.exe` and `HD2DS.exe` were already patched on arrival; the two Sabre Squadron
exes were patched here. Unpatched executables are kept locally (git-ignored) in
`backups/original-exes/`; the installation in `game/` contains the patched ones. `gamestats.gamespy.com` (stats) was left
unchanged — it is not needed for the server list.

## 16. Client startup + player profiles [CONFIRMED: experiment]

* The CLIENT (`HD2.exe`) exits immediately when launched from the bash terminal
  (Session 0 / no interactive desktop) but runs fine when launched on the interactive
  desktop (Explorer / computer_use). The dedicated server (`HD2DS.exe`) is unaffected.
* Multiplayer (LAN/Internet) is GRAYED OUT in the main menu until a player profile
  exists ("BRAK BIEŻĄCEGO PROFILU"). A profile must be created in-game before the client
  can join a session.
* Profile storage [CONFIRMED: static strings in HD2.exe]: a per-profile directory under
  `PlayersProfiles\`, with `profile.sav` (`%s\%s\profile.sav`) and `profile.pr`; the
  last-used profile is tracked via `LASTPROFIL`. Creation flow is in-game only
  (`bcreate profile` / `text_profile00`).
* `profile.sav` observed format [CONFIRMED: experiment]: 168 bytes for a fresh profile
  named "Test" — a custom tagged serialization (repeated `0x1e` field markers, the UTF-8
  profile name at offset 0x0c). Full decode is TODO; a real profile can be created in-game.
