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
- **M3 GameSpy query protocol confirmed & VERIFIED**: query packet `FE FD 00 CORY FF FF FF`,
  query port = game port + 3 (server binds base+1..base+3), null-separated response
  format captured byte-for-byte from the original server; responder in `net/gamespy.py`
  reproduces it exactly (byte-equality test passes). Live masterlist `78.47.255.224` (RpR).
- **Binary patch applied**: GameSpy master templates → `78.47.255.224` in all 4 exes
  (Sabre Squadron exes patched here; originals in `backup_original_exes/`).
- **Dynamic analysis UNBLOCKED**: with DirectPlay enabled + master redirect, HD2DS.exe
  now binds UDP ports (base+1..base+3 + DirectPlay) and answers GameSpy queries.

## In progress
- M2/M3 network layer: DP8 Reliable frame layer done (`net/reliable.py`); GameSpy query
  responder done + byte-exact vs original (`net/gamespy.py`); DP8 Core layer (MC-DPL8CS)
  and the client→server DP8 handshake capture are next.

## Blockers
- None blocking. To capture the live DP8 handshake the client must first create a player
  profile (multiplayer is grayed out until then) and then join the local server — being
  driven via computer_use (gpt-6.2-sol subagent); client launches on the desktop but not
  from the terminal (Session 0).

## Next actions
1. Fetch [MC-DPL8R]/[MC-DPL8CS] specs; implement DP8 Reliable+Core UDP host layer.
2. Reverse GameSpy query (challenge/response) from HD2.exe; implement master/query responder.
3. (Pending user) enable DirectPlay legacy feature / provide a cleaner env for dynamic verify.
4. Start M4 game-message payload RE.

## Known limitations (honest scope)
- No end-to-end client interop yet; network layer not implemented.
- ISD1 (Sabre Squadron patch) archive format not yet reversed.
- Game session payloads (M4) are unverified.
