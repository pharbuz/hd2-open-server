# STATUS.md — current state

Updated: 2026-12-11

## Done
- M0 scaffolding: git repo, `.gitignore`, `pyproject.toml` (py3.15, black/ruff/mypy/pytest),
  `docs/`, `AGENTS.md`, `PLAN.md`, `STATUS.md`, `README.md`.
- Environment discovery: Python 3.15.3 + uv 0.13.14 + git + Scoop available.
  radare2 (`r2`/`rabin2`), `file`, `7z`, `sqlite3`, Wireshark/tshark available.
  Ghidra, LLVM, binwalk NOT installed (binwalk zip present in repo root).
- Binary inventory: all PE32 x86, MSVC, not stripped (symbols present).
- Confirmed networking stack: WSOCK32.dll + DirectPlay-8 message layer; GameSpy for
  server discovery. `rw_data.dll` = `.dta` archive library (ISD0/ISD1).
- `ServerLauncher.exe` behavior: reads `.cfg`/`mpmaplist.txt`, port-check via bind,
  launches `HD2DS.exe` via CreateProcessA.
- **`.dta` (ISD0) format fully reversed & verified** (keys, XOR obfuscation, layout).
- **CLI, `mpmaplist.txt`, `ServerLauncher.dat` formats confirmed** (Readme.htm + files).
- **M1 done**: `dta.py`, `config/maplist.py`, `config/launcher.py`, `cli.py`.
  19 tests pass, incl. real-file tests against `Others.DTA`, `mpmaplist.txt`,
  `ServerLauncher.dat`.
- **M2 prerequisite RESOLVED**: standard Microsoft DirectPlay 8 confirmed via COM
  (CLSID/IID GUIDs + SP CLSIDs TCPIP/IPX/Modem in HD2DS.exe/HD2.exe). Wire protocol
  = MS Open Specs [MC-DPL8R]/[MC-DPL8CS].
- **Server config surface captured** (dynamic): full command set + defaults from
  `XDServer_11001.txt` (maxclients, pointlimit, warmup, … + `server` start command).
- **M3 GameSpy query protocol confirmed**: query packet `FE FD 00 CORY FF FF FF`,
  query port = game port + 2, response keys (gamename/hostname/mapname/numplayers/
  fraglimit/roundtime/player_* …), live community masterlist `78.47.255.224` (RpR).

## In progress
- M2/M3 network layer: DP8 Reliable frame layer done (`net/reliable.py`); GameSpy query
  responder done (`net/gamespy.py`); DP8 Core layer (MC-DPL8CS) and SACK/signing next.

## Blockers
- Dynamic verification (running original server) is blocked: HD2DS.exe runs (LS3D inits,
  writes config dump) but never binds a socket — DirectPlay 8 TCP/IP SP fails to init on
  Windows 11. Enabling "Legacy Components > DirectPlay" likely needs admin.

## Next actions
1. Fetch [MC-DPL8R]/[MC-DPL8CS] specs; implement DP8 Reliable+Core UDP host layer.
2. Reverse GameSpy query (challenge/response) from HD2.exe; implement master/query responder.
3. (Pending user) enable DirectPlay legacy feature / provide a cleaner env for dynamic verify.
4. Start M4 game-message payload RE.

## Known limitations (honest scope)
- No end-to-end client interop yet; network layer not implemented.
- ISD1 (Sabre Squadron patch) archive format not yet reversed.
- Game session payloads (M4) are unverified.
