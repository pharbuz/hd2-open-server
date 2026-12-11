# PLAN.md — milestones, dependencies, acceptance criteria

Adaptive working plan. Re-evaluate after each milestone; this is not a rigid script.

## M0 — Project scaffolding (DONE)
- git init, .gitignore (exclude game dir, venv, analysis artifacts).
- `pyproject.toml` with Python 3.15, black/ruff/mypy/pytest.
- `.venv` via `uv`, `uv sync`.
- `AGENTS.md`, `PLAN.md`, `STATUS.md`, `README.md`, `docs/`.
- Acceptance: `uv run black --check .`, `uv run ruff check .`, `uv run mypy`,
  `uv run pytest` all pass on a trivial package.

## M1 — Config & file-format parsers (verified against real files)
- `mpmaplist.txt` (XML) parser.
- `ServerLauncher.dat` (UTF-16LE localization/ini) parser.
- `ServerLauncher` `.cfg` format (ServerConfigs\*.cfg) parser.
- `.dta` archive (ISD0/ISD1) reader — derive format from `rw_data.dll` exports + files.
- Acceptance: parsers round-trip on real files; unit tests use real fixtures (read-only copies).

## M2 — DirectPlay-8 network layer (enum hosts + connect handshake)
- Implement DP8 wire protocol over UDP (and TCP where the game uses it).
- Acceptance: an original client can enumerate/discover the reimplemented host.

## M3 — GameSpy-compatible master server / query responder
- Implement GameSpy challenge/response + server query so clients list the server.
- Acceptance: client "refreshes list" and sees the server (verify via real client or
  captured traffic comparison).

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
