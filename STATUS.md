# STATUS.md — current state

Updated: 2026-12-18

## Operating model (multi-agent)

Supervisor distributes work to specialist subagents. Model routing via the
`advanced-delegation` plugin (`delegation.backend: model_map`):

| Route    | Provider     | Model           | Roles                                              |
|----------|--------------|-----------------|----------------------------------------------------|
| deepseek | deepseek     | deepseek-v4-pro | Supervisor, Designer, Reverse Engineer, Tester, **Python Developer** |
| codex    | openai-codex | gpt-6.2-sol     | Computer Operator (vision/desktop ops only)        |

NOTE: the `model_map` backend was switched on 2026-12-18; it takes effect for NEW
sessions. In the current session subagents run on gpt-6.2-sol (the prior
`delegation.model`), so `option` routing is unavailable — the supervisor does
development work directly on deepseek-v4-pro. Verify each child's self-reported model.

## Task registry

| ID    | Owner            | Status | Notes |
|-------|------------------|--------|-------|
| RE-1  | Reverse Engineer | DONE   | Handshake on 2302↔31567 decodes and COMPLETES. |
| QA-1  | Tester           | DONE   | Test-coverage gap analysis for net/ layer. |
| DEV-1 | Python Developer | DONE   | reliable.py wire format (49 tests). |
| DEV-2 | Python Developer | DONE   | 0xC2 SendConnectInfo byte-exact (57 tests). |
| DEV-3 | Python Developer | DONE   | DP8Host asyncio UDP handshake. |
| DEV-4 | Python Developer | DONE   | DP8 LAN enumeration responder. |
| RE-2  | Reverse Engineer | DONE   | 31568 = separate HD2 game-session transport (XOR + 24-bit checksum). |
| RE-3  | Reverse Engineer | DONE   | GameSpy master protocol (QR2 UDP 27900 + binary list TCP 28910). |
| DEV-5 | Python Developer | DONE   | gamesession.py codec + record-0 responder (byte-exact). |
| DEV-6 | Python Developer | DONE   | Replay records 1–6 (join → team-select → spawn). |
| DEV-7 | Python Developer | DONE   | 37-byte tick records + fe76 heartbeat keep-alive. |
| DEV-8 | Python Developer | DONE   | Dynamic per-player state (distinct DPNID/spawn per peer), round clock at ≥2 spawns. |
| DEV-9 | Python Developer | DONE   | GameSpy QR2 heartbeat + challenge response (gs_encrypt/gs_encode vs SDK). |
| DSG-1 | Designer         | QUEUED  | Architecture review (deferred; changes are small and focused). |

## Done (cumulative)

- M0 scaffolding; M1 config/file-format parsers (`.dta` ISD0, `mpmaplist.txt`,
  `ServerLauncher.dat`, CLI).
- M2 DirectPlay 8 wire protocol = [MC-DPL8R]/[MC-DPL8CS]. DP8 handshake, KeepAlive,
  0xC1→0xC2→0xC3, SACK all byte-mapped and reproduced.
- M3 GameSpy registration and challenge response implemented and verified over
  loopback; the query responder preserves the captured empty-server response.
  The original executables' master address was patched to `78.47.255.224`.
- M4 game-session transport: XOR codec + 24-bit checksum, records, ACK, probes.
  **End-to-end client interop achieved**: an unmodified HD2 client joins `testgame`
  over LAN, completes DP8, exchanges record 0 → client record 0 → records 1–6, reaches
  the team-select screen, spawns onto Africa1 (Deathmatch), and the HUD stays stable
  (no "Problemy z połączeniem") thanks to the fe76 heartbeat + 37-byte ticks.

## In progress

- Game timer: the equipment screen shows "Przewidywany czas: 0:00" and the HUD has no
  visible clock. Likely needs a "game start" record and/or ≥2 players for Deathmatch.
- M3 GameSpy registration still needs public-network verification with the patched HD2
  browser and the community master.

## Blockers

- None blocking. Model routing to deepseek subagents requires a new session.

## Next actions

1. Verify the HUD round timer starts with two real HD2 clients (the server-side clock
   starts at ≥2 spawns; the client-side HUD transition is not yet decoded).
2. Verify public QR2 registration and list visibility from a patched HD2 client.
3. Populate GameSpy player/team records (currently the heartbeat sends empty sections).

## Known limitations (honest scope)

- Record 0 and the per-player join records 1–6 are patched from a one-player capture;
  the DPNID and spawn-transform fields are dynamic per peer, but other byte fields are
  still the captured values.
- The HUD round timer start (client-side) is not yet decoded/verified.
- GameSpy populated player/team records and dynamic player counts are not implemented.
- ISD1 (Sabre Squadron patch) archive format not yet reversed.
