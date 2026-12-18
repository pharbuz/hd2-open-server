# PLAN.md — milestones, dependencies, acceptance criteria

Adaptive working plan. Re-evaluate after each milestone; this is not a rigid script.

## M0 — Project scaffolding (DONE)
- git init, .gitignore (exclude game dir, venv, analysis artifacts).
- `pyproject.toml` with Python 3.15, black/ruff/mypy/pytest.
- `.venv` via `uv`, `uv sync`.
- `AGENTS.md`, `PLAN.md`, `STATUS.md`, `README.md`, `docs/`.
- Acceptance: `uv run black --check .`, `uv run ruff check .`, `uv run mypy`,
  `uv run pytest` all pass on a trivial package.

## M1 — Config & file-format parsers (DONE)
- `mpmaplist.txt` (XML) parser. ✅ `config/maplist.py`
- `ServerLauncher.dat` (UTF-16LE) parser. ✅ `config/launcher.py`
- `.dta` (ISD0) archive reader/writer. ✅ `dta.py` (format fully reversed + verified)
- Server command-line parser (hd2ds.exe). ✅ `cli.py`
- Acceptance: 19 tests pass, incl. real-file fixtures (read-only). ✅

## M2 — DirectPlay-8 network layer (IN PROGRESS)
- ✅ Prerequisite resolved: standard DP8 via COM confirmed (CLSID/IID GUIDs + SP CLSIDs).
- ✅ Reliable layer frame encode/decode + unsigned handshake (`net/reliable.py`).
- Remaining: SACK/signing/coalescing/timers, then DP8 Core host (MC-DPL8CS).
- Acceptance: an original client can enumerate/discover the reimplemented host.
- Dynamic verification currently blocked by DirectPlay SP failing on Win11 (see STATUS.md).

## M3 — GameSpy-compatible master/query responder (IN PROGRESS)
- ✅ Query packet, query port, response keys, live masterlist confirmed.
- ✅ GameSpy query responder implemented (`net/gamespy.py`, tested).
- ✅ Game-server QR2 registration and challenge response implemented and tested over loopback.
- Remaining acceptance: refresh the internet list in a patched client and see the
  server via the community master, which owns the TCP list endpoint.

## M4 — Session/game protocol (the hard part)
- Reverse the game's higher-level message payloads (player join, state sync, map/mission).
- Acceptance: original client joins and participates in declared scope.

## Cross-cutting risks
- Exact DP8 service provider / packet framing (headers, checksums, GUIDs) — unknown until M2.
- GameSpy is defunct; direct-IP / LAN connect path must be identified.
- Game message payloads (M4) are the largest unknown; requires deep RE.

## Delegation candidates
- .dta format analysis (rw_data.dll disassembly).
- DP8 packet framing RE (HD2DS.exe network functions).
- GameSpy query RE (HD2.exe client).
- Independent verification of each finding.
