# PLAN.md — milestones, dependencies, acceptance criteria

Adaptive working plan. Re-evaluate after each milestone. Current state and task registry:
`STATUS.md`. Process: `docs/workflows/lifecycle.md`.

## M0 — Project scaffolding (DONE)
- uv + Python 3.15, Black/Ruff/mypy/pytest, core docs.

## M1 — Config & file-format parsers (DONE)
- `.dta` ISD0 reader, `mpmaplist.txt`, `ServerLauncher.dat`, server CLI parser.

## M2 — DirectPlay 8 network layer (DONE, single-client verified)
- Reliable frames, handshake, KeepAlive, SACK; Core 0xC1/0xC2/0xC3; LAN enumeration; host.
- Acceptance met: an original client enumerates and connects over LAN (2026-12-18).

## M3 — GameSpy query / master (PARTIAL)
- Done: query responder (byte-exact), QR2 heartbeat + challenge (`gs_encrypt`/`gs_encode`).
- Open acceptance: server visible in a patched client's internet list via the community
  master. Blocked on a responding master (78.47.255.224 did not answer, 2026-12-18).

## M4 — Game-session protocol (PARTIAL)
- Done: base+1 transport codec, records 0–6, ticks, `fe76` heartbeat; per-peer DPNID/spawn.
- Open acceptance: two real clients in one round; HUD round timer runs; leave/rejoin.

## M5 — AI-native development workflow (DONE 2026-12-21)
- Repository-as-memory, role definitions, shared skills, least-privilege agent settings,
  `tools/check.py`, workflow validator, CI matrix, `hd2dev` cross-platform harness,
  Hermes project integration. ADRs 0001/0002.
- Acceptance: gates green on macOS; Hermes loads `AGENTS.md` and `hd2-*` skills; CrossOver
  runner executes a program in the bottle. CI defined but not executed (no remote).

## Backlog (ordered; source: docs/knowledge/history.md §8)

| ID | Item | Depends on | Acceptance |
|---|---|---|---|
| B1 | Two-client LAN test: round timer, distinct spawns | runbook, 2 clients | INTEROP record reaches `hud-stable-90s` for both clients, timer > 0:00 |
| B2 | Decode HUD round-start record from a 2-player original-server capture | capture with original HD2DS + 2 clients | spec section `[CONFIRMED: experiment]` + byte-exact test |
| B3 | Confirm the live community master address/protocol | community docs | documented `[CONFIRMED: community]` and a challenge received |
| B4 | GameSpy player/team records and dynamic player counts | B3 optional | byte-exact tests vs captured populated response |
| B5 | Map rotation / game styles from `mpmaplist.txt`; non-Africa1 maps | — | client loads a second map from our server |
| B6 | Replace captured constants in join records 1–6 with decoded fields | B2 | fields documented; tests build records from fields |
| B7 | ~~ISD1 (Sabre Squadron) archive format~~ DONE 2026-12-22 (audio block codec not decoded) | — | reader + real-file test |
| B8 | Sabre Squadron executables interop | B5 | INTEROP record with `HD2_SabreSquadron.exe` |
| B9 | Server structured logging + graceful shutdown + config validation | — | JSON log lines; SIGINT closes sockets; invalid CLI rejected with tests |
| B10 | Interop under CrossOver (macOS) and Wine (Linux) | `hd2dev` | INTEROP record per platform; `docs/platforms.md` updated |
| B11 | ~~Normalize line endings~~ DONE 2026-12-21 (`.gitattributes`, `* text=auto`) | — | no CRLF-only diffs across Windows/macOS |

## Cross-cutting risks
- Remaining game-session semantics are reverse-engineered from few captures; each new feature
  needs a fresh capture with the original server.
- The community master's availability is outside the project's control.
- DirectPlay under CrossOver/Wine is unproven.
