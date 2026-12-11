# Reverse-engineering findings

All findings labelled with confidence. Evidence = offsets / strings / references / experiments.
Original files are read-only reference; offsets refer to them, never include their content.

## 1. Environment & tools (verified 2026-12-11)

| Tool | Status |
|------|--------|
| Python 3.15.3 (`C:\Users\Paweł\scoop\shims\python3.exe`) | available |
| Python 3.14.9 (Hermes-bundled) | available (helper) |
| uv 0.13.14 | available |
| git 2.56.1 | available |
| Scoop 0.6.0 | available |
| radare2 / rabin2 / r2 | available |
| file, 7z, sqlite3, tshark, wireshark | available |
| Ghidra / analyzeHeadless | NOT installed |
| LLVM (llvm-config/clang) | NOT installed |
| binwalk | zip present at repo root, NOT installed |
| strings | not present (use `rabin2 -zz`) |

## 2. Binary inventory

All `HD2DS.exe`, `HD2DS_SabreSquadron.exe`, `HD2.exe`, `HD2_SabreSquadron.exe`,
`ServerLauncher.exe`, `H&D2.exe`, `HD2SS.exe`, `rw_data.dll`, `LS3DF.dll`, `LS3DRF.dll`:

- `arch x86`, `bits 32`, `class PE32`, `machine i386`, `os windows`, `subsys Windows GUI`.
- `lang msvc` (game exes) / `lang c` (launcher + small exes).
- `stripped false` → symbols/debug info present [CONFIRMED: static].
- `canary true`, `nx false`, `pic false`, `crypto false`.

Sizes: HD2.exe = HD2_SabreSquadron.exe = 6,889,472 B (identical client binaries);
HD2DS.exe = HD2DS_SabreSquadron.exe = 5,214,242 B (identical server binaries).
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
  [UNKNOWN — needs elevation or a cleaner environment to confirm]

### 3.7 Binary patch — redirect GameSpy master to the community masterlist

Applied to working copies (originals backed up to `backup/`). The game links the master
server via two format strings; both were replaced with the RpR masterlist IP
`78.47.255.224` (null-padded, no overflow):

```
HD2DS.exe  0x004864FC  %s.master.gamespy.com  -> 78.47.255.224
HD2DS.exe  0x00486C48  %s.ms%d.gamespy.com    -> 78.47.255.224
HD2.exe    0x00445694  %s.master.gamespy.com  -> 78.47.255.224
HD2.exe    0x00445CC8  %s.ms%d.gamespy.com    -> 78.47.255.224
```

(`gamestats.gamespy.com` left as-is — non-blocking stats.) Since the strings are
`sprintf` format strings, the literal IP is produced regardless of the `%s` game-name
argument. Result: the server still does not bind after this patch, confirming the
dynamic-analysis blocker is DirectPlay socket init, NOT the (dead) GameSpy master.

## 4. `rw_data.dll` = `.dta` archive library [CONFIRMED: static — exports + magic]

Exports are all `dta*`: `dtaOpen, dtaClose, dtaCreate, dtaDelete, dtaRead, dtaWrite,
dtaSeek, dtaFlush, dtaOpenWrite, dtaAddDir, dtaAddExtension, dtaAddFQLExtensionFilter,
dtaGetPackDirectAccess, dtaGetTime, dtaBin2Text, dtaFQLBegin/FQLEnd, dtaOpenFileLog, ...`
(stdcall decorations `_name@N`).

`.dta` magic (file head):
- `Others.DTA`, `Scripts.dta`, `Maps.dta`, `Missions.dta`, `Models.dta`, `Sounds.dta`,
  `LangEnglish.dta`, `Patch.dta`, `SabreSquadron.dta` → magic `ISD0`.
- `PatchX01.dta` → magic `ISD1` (different/updated format revision).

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

- Exact DirectPlay-8 service provider / framing (headers, GUIDs, checksums) — resolve via
  `[MC-DPL8R]`/`[MC-DPL8CS]` + disasm of HD2DS.exe network code. [OPEN]
- Whether the game uses COM `dpnet.dll` or a private DP8 reimplementation. [HYPOTHESIS]
- GameSpy query: exact query strings, challenge algorithm. [OPEN]
- High-level game message payloads (M4) — the largest unknown. [OPEN]

## 10. `.dta` archive format (ISD0) [CONFIRMED: experiment + community source]

Verified by decrypting `Others.DTA` and matching the header arithmetic
(`num_files=2969`, `content_size = 2969*28`) and by reading real entries
(`TABLES\anim.sav`, `TABLES\items.sav`, ...). Format matches the community
`DTAUnpacker` reference (MassaSnygga / jovan-s).

Layout:
- 4 bytes magic `ISD0` (patch archives use `ISD1`, a different format).
- 16-byte header (obfuscated): `num_files`, `content_offset`, `content_size`, `extra`.
- Content table (`num_files` × 28 bytes, obfuscated): `extra1`, `file_offset`,
  `extra2`, `name_hint[16]` (16-byte name hint, may truncate long names).
- Per file at `file_offset`: 32-byte header (`extra1..4`, `file_size`, `extra5`,
  `name_len`, `pad[7]`) + `name_len` obfuscated filename bytes + `file_size` raw bytes
  (file payload is NOT obfuscated).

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

Implemented and tested in `src/hd2server/dta.py`.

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
Implemented in `src/hd2server/cli.py`.

## 12. `mpmaplist.txt` schema [CONFIRMED: shipped file]

XML: `<MAP_LIST>` → `<GAMESTYLE type>` → `<MAP name dir>` containing
`<ALLOWEDITEMS version>` (`<ITEM item_id item_num ammo_num>`),
`<ALLOWEDPRESETS>` (space-separated quoted soldier preset names),
`<BALANCED allied axis>`, `<OBJECTIVE type? allied_text axis_text value
vip_uniform_id?>`, `<AIRCRAFTATACK allied axis>`. 30 maps across 3 styles.
Implemented in `src/hd2server/config/maplist.py`.

## 13. `ServerLauncher.dat` format [CONFIRMED: shipped file]

UTF-16LE, CRLF. `;` = comment. Each line `<id> "<text>"` with printf-style
`%i`/`%s` placeholders. Ids 1001–1094 (localization) + 2000–2147 (codec labels).
Notable: 1064 "Port '%i' is not free…", 1093 "Coop mode is not supported by
original server", 1094 "Map '%s' is not supported… for current game style".
Implemented in `src/hd2server/config/launcher.py`.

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
`domain local` selects LAN vs internet. This is the authoritative config surface the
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
exes were patched here. Originals of the Sabre Squadron exes backed up to
`C:\hd2_multi\backup_original_exes\`. `gamestats.gamespy.com` (stats) was left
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
