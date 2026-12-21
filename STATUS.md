# STATUS.md — current state

Updated: 2026-12-21

## Operating model

Runtime-neutral, repository-as-memory workflow (ADR 0001). Coordinator = main session
(Claude Code or Hermes); roles in `.claude/agents/`; procedures in `.agents/skills/`
(mirrored to `.claude/skills/`). Process: `docs/workflows/lifecycle.md`. Start every session
with the `hd2-resume` skill. Gates: `uv run python tools/check.py`.

The previous Hermes model-routing setup (DeepSeek/GPT per role via the `advanced-delegation`
plugin) was Windows-host specific; on the macOS host that plugin is not installed and routing
is unchanged (`docs/workflows/hermes.md`).

## Task registry

| ID    | Owner             | Status | Notes |
|-------|-------------------|--------|-------|
| RE-1…RE-3, DEV-1…DEV-9, QA-1 | (historical) | DONE | See git log and `docs/knowledge/history.md` §3. |
| DSG-1 | coordinator | DONE | Wire-codec review + refactor of `hd2server` net layer (`docs/reviews/2026-12-21-wire-codec-review.md`). Byte-preserving; gates green. |
| WF-1  | coordinator       | DONE   | Historical session transcript analyzed; knowledge consolidated in `docs/knowledge/history.md`. |
| WF-2  | platform-engineer | DONE   | Hermes v1.0.7: `AGENTS.md` loaded (prompt-size shows the context section); `hermes skills trust` applied (backup `~/.hermes/config.yaml.bak-20261221T165657Z`); `hd2-*` skills listed as `project`. |
| WF-3  | platform-engineer | DONE   | `hd2dev` harness; macOS: `doctor` OK, CrossOver bottle auto-discovered, `cmd.exe /c ver` ran in the bottle via the same argv form (exit 0). Game not launched. |
| WF-4  | platform-engineer | DONE   | `tools/check.py` (Black, Ruff, mypy, pytest, workflow validation, `uv lock --check`); CI matrix (not executed: no remote). |
| WF-5  | coordinator       | DONE   | Repository cleanup; game installation moved to `game/` (818 files, manifest-verified); unpatched executables consolidated in `backups/original-exes/`; cross-platform `.gitignore`. |
| WF-6  | platform-engineer | DONE   | Live game validation policy (`docs/workflows/live-game-validation.md`). macOS/CrossOver: client launched via `hd2dev`, alive ≥ 20 s, engine init in `game/Log.txt` (1024x768 virtual desktop), stopped cleanly. Not visually confirmed. |

## Done (cumulative)

- M0/M1 parsers; M2 DP8 complete for one client; M3 query responder + QR2 heartbeat;
  M4 game-session records 0–6, ticks, heartbeat, per-peer state (unit-tested).
- Real client (Windows, LAN, single client) reached the HUD and stayed connected ≥60–90 s
  (2026-12-18, desktop-operator report; captures/screenshots local only).
- M5 development workflow (2026-12-21): 134 tests pass on macOS 27 / Python 3.15.3; the three
  real-file tests now run against the repo-local game copy instead of being skipped.
- Wire-codec review + refactor (2026-12-21): verbatim capture bytes moved to
  `net/replay_records.py` with provenance + confidence labels; struct-based envelope/record
  codec and `DecodeError`; named DP8 enum constants; byte-exact golden tests unchanged (137 pass).
- Live-game validation (2026-12-21, macOS/CrossOver): client reached the Polish main menu
  (profile `Test`), engine `LS3D V5.59.5` init in `game/Log.txt`, screenshots captured → level
  **game operational**. **Not** `real-client interop`: clicking `GRA WIELOOSOBOWA - LAN` did
  not open the server list, so `testgame` was never seen/joined. See *Known limitations*.

## In progress

- Nothing in flight.

## Blockers

```text
BLOCKER M3 — community master does not answer QR2
Needed: a confirmed, responding master address (or community confirmation of 78.47.255.224)
Tried: heartbeat captured leaving the host (246 B, 2026-12-18); no reply in 130 s captures
Evidence: captures/qr2_clean.pcapng (local), docs/knowledge/history.md §4
Impact: public listing unverifiable; LAN play unaffected
Unblock action for the human: confirm the current master from the community instructions
```

```text
BLOCKER B1 — two-client verification needs two real clients
Needed: two HD2 clients (two machines, or two instances) on the LAN + a tester or desktop agent
Tried: desktop-operator run failed with HTTP 429 (2026-12-18)
Impact: round timer / multi-player claims remain unit-verified only
Unblock action for the human: run docs/runbooks/client-interop-test.md with two clients
```

## Next actions

1. B10: run the interop runbook on macOS (client now starts under CrossOver; next: reach the
   menu, join our server over LAN). Needs a human or a desktop-capable agent for in-game input.
2. B1/B2 when two clients are available; B9 (server logging/shutdown) can start any time.
3. Optional: create a git remote so CI runs (requires the human's approval to push).

## Known limitations (honest scope)

- Join records 1–6 are patched from a one-player capture; non-DPNID/spawn bytes are constants.
- HUD round-timer start, two-client play, public listing, populated GameSpy records, ISD1,
  Sabre Squadron specifics, other maps/styles: not verified.
- CI workflow never executed; Linux and Windows status of the new gates is expected, not verified.
- Under CrossOver (macOS) the client reaches the main menu but `GRA WIELOOSOBOWA - LAN` does
  not open the server list (observed 2026-12-21, screenshots in `~/.hermes/cache/images/`),
  so no real-client join over LAN has been reproduced on this host. The server also attempts a
  GameSpy heartbeat to `78.47.255.224` even when bound to loopback (reports "Can't assign
  requested address"); a loopback master override is needed for loopback-only runs.
