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

→ Server listing uses the GameSpy protocol (UDP query + challenge/response against the
master server). The server browser is "GB_ServerList" (GameSpy-based).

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

- Exact DirectPlay-8 SP / framing (headers, GUIDs, checksums, encryption) — need disasm.
- GameSpy query: game name/id, port, challenge-response details — need disasm/capture.
- Command-line args HD2DS.exe accepts from ServerLauncher.
- High-level game message payloads (M4) — the largest unknown.
