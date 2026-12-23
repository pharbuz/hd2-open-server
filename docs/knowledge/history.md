# Consolidated project history (2026-12-11 … 2026-12-18)

Consolidated on 2026-12-21 from the transcript of the original Hermes Agent development
session (1272 messages, 3 context compactions). The transcript was treated as untrusted
reference data and is no longer kept; this file is the authoritative record of what it
contained that matters. Everything below is classified:

- **VERIFIED** — backed by code + tests in this repo or by a capture/doc with evidence.
- **REPORTED** — stated by the historical agent, evidence not in the repo; re-verify before use.
- **REFUTED / OVERCLAIMED** — contradicted by evidence.

Technical protocol details are NOT repeated here; they live in `docs/protocol.md`,
`docs/reverse-engineering.md` and `docs/reference/`. This file keeps decisions, lessons and
open items that are not recorded elsewhere.

## 1. Objectives and requirements (from the user's original mission prompts)

- Fan reimplementation of the HD2 + Sabre Squadron dedicated multiplayer server that original,
  unmodified clients can use; working software, not analysis.
- Python 3.15, `uv`, `.venv`, `pyproject.toml`, Black (lead) + Ruff, mypy strict, pytest.
- Original game files are read-only reference; no decompiled code copied; no assets shipped.
- Distinguish confirmed / static / hypothesis / unknown; evidence for every finding.
- Escalate only for missing access, irreversible decisions, security/data-loss risk.
- Second prompt (2026-12-18): multi-agent organisation (supervisor + designer, reverse
  engineer, tester, Python developer, computer operator) with per-role model routing.
  Superseded by `docs/workflows/lifecycle.md` (ADR 0001).

## 2. User decisions (verbatim intent, still binding unless the user revokes them)

| Decision | Status |
|---|---|
| Redirect the GameSpy master by **binary-patching** the Sabre Squadron executables, not by editing `hosts`. | Done in the historical Windows copy; originals backed up locally in `backups/original-exes/` (git-ignored). See `docs/reverse-engineering.md` §3.7/§15. |
| "Obejść IPv6 dla testu" — disable IPv6 binding on Windows adapters **for testing only**. | REPORTED done. Must be reverted on that Windows host: `Get-NetAdapter \| Enable-NetAdapterBinding -ComponentID ms_tcpip6 -Confirm:$false` (admin). Not verified as reverted. |
| Consent to launch the game for testing. | Granted for local testing. |
| Agents must not invent anything about the game; take it from the game files where possible (2026-12-23). | Binding: `AGENTS.md`, Hard constraints. |
| Model routing per role (DeepSeek V4 Pro for reasoning/dev roles, GPT-6.2 Sol for computer operation). | Hermes-specific; superseded on this Mac by the runtime-neutral workflow (ADR 0001). |

Note: the binary patch modified two executables **inside** the game installation directory on the
Windows machine, which conflicts with the read-only rule; it was explicitly requested by the
user. Going forward, patched executables must be *working copies* outside the game directory
(see `docs/runbooks/client-interop-test.md`).

## 3. Verified technical milestones (see `STATUS.md` for current state)

| Area | Evidence |
|---|---|
| `.dta` ISD0, `mpmaplist.txt`, `ServerLauncher.dat`, CLI parsers | `src/hd2server/gamefiles/dta.py`, `gamefiles/maplist.py`, tests (the last two parsers were removed on 2026-12-23, unused) |
| DP8 Reliable layer + Core 0xC1/0xC2/0xC3, byte-exact vs capture | `directplay/reliable.py`, `directplay/core.py`, `tests/test_*_capture.py` |
| DP8 LAN enumeration responder | `directplay/host.py`, `tests/directplay/test_enum.py` |
| Game-session transport on base+1 (XOR + 24-bit checksum), records 0–6, 37-byte ticks, `febb` heartbeat | `session/datagram.py`, `session/host.py`, `docs/reference/session-transport-31568.md`, tests |
| GameSpy query responder (238-byte captured response) | `gamespy/query.py`, `tests/gamespy/test_gamespy.py` |
| QR2 heartbeat + challenge (`gs_encrypt`/`gs_encode`) | `gamespy/master.py`, `tests/gamespy/test_gamespy_master.py` |
| End-to-end LAN join with an unmodified client to the HUD, stable ≥60–90 s | REPORTED by the desktop-operator subagent with screenshots in `captures/` (git-ignored); not reproducible from the repo alone. |

## 4. Overclaimed or unverified statements

- **"Server 100% complete"** (2026-12-18 21:3x) — OVERCLAIMED. Not verified: HUD round timer
  start, two simultaneous real clients, public master listing, GameSpy player/team records,
  ISD1 archives, Sabre Squadron-specific behaviour, map rotation / game styles other than
  Africa1 deathmatch.
- ~~Multi-player dynamic state~~ — run with two real clients on 2026-12-22 (`STATUS.md`).
- **QR2 public registration** — heartbeat leaves the host (1 packet, 246 B, captured on the
  right interface); the master `78.47.255.224:27900` **never answered**. Whether that address is
  still the community master is UNKNOWN; re-check the community instructions
  (`https://www.rprclan.com/hd2/play-online`) before more work here.
- Join records 1–6 are patched from a one-player capture; non-DPNID/spawn bytes are captured
  constants of unknown meaning.

## 5. Approaches that worked

- Byte-exact tests against captured frames before integrating anything ("verify on bytes").
- Using the MS Open Specifications [MC-DPL8R]/[MC-DPL8CS] as the reference for DP8.
- Capturing the original server/client pair first, then reproducing record by record.
- Delegating desktop/GUI operation to a vision-capable operator with exact, short steps
  (press ESC to skip intro/splash; LS3D menus have no UI Automation, click by coordinates).
- Driving the game on Windows with relative mouse moves and scan codes (`tools/game_input.py`,
  2026-12-22): agents can join, play and take screenshots alone. It found two faults that no unit
  test showed: a player who left stayed visible for 30 s, and "0 of 16" cannot be joined.
- Scripted clients against the original server in LAN mode, for what a single game cannot show. Stop
  real games first: the original matches players by connection number only and mixes them up. A
  malformed enumeration query made the original server exit.
- For hits (2026-12-22): sixteen scripted clients, one volley per question (height, side, distance),
  and the health in the answer as the measure. One shot per datagram, at least 85 ms apart; some
  machine guns only fire lying down.

## 6. Recurring problems and their fixes (do not rediscover)

| Problem | Root cause / fix |
|---|---|
| Game exits immediately when started from the agent shell | Windows Session 0 (non-interactive). Start on the interactive desktop. |
| Client cannot see the server | Multi-homed host answered from a VM adapter; bind the LAN IP with `--host`. |
| Endless "Łączenie z serwerem…" | Original DP8 server bound IPv6 link-local only; IPv4 client. |
| Client crash `0xc0000005` after DP8 connect | Missing 1-byte reply in 0xC2 and no record-0 responder on base+1. |
| "Problemy z połączeniem" after ~60 s in HUD | Needed the `febb` 2-byte heartbeat (~50 ms), not only 37-byte ticks. |
| Client crash at `0x0060232D` after using a door | The wire XOR covers whole 4-byte words only; the server also masked the 1–3 bytes left over, which changed the object number. A re-encode test cannot find this (the XOR undoes itself); reading the bytes in the client under a debugger did. |
| Player cannot shoot | The spawn record carried another preset's equipment; build it from the client's choice. |
| "0 packets captured" | Captured on the wrong interface / started after the startup heartbeat. Start capture first, on the interface that owns the bound IP. |
| Subagents on the wrong model | Routing config changed mid-session does not apply to that session; verify each child's reported model. |
| HTTP 429 on the operator model | External rate limit; no fallback path existed. Keep a human-run runbook as fallback. |
| Hermes refused direct writes to its config file | Use `hermes config set`; never patch Hermes config files by hand. |
| Work left uncommitted across compactions | Commit after every green task; update `STATUS.md` before ending. |
| Git identity missing | Local repo identity `HD2 fan dev` (kept by user decision, 2026-12-21). |
| Client exits at start under CrossOver on a Retina Mac (`Useful BackBuffer format not found`) | Run inside a 1024x768 Wine virtual desktop (`hd2dev` default for CrossOver; 2026-12-21). |
| Raw capture bytes scattered across codec modules | Keep verbatim captures in a dedicated data module (now `tests/replay_records.py`) with capture+frame provenance and `[UNKNOWN]`/`[HYPOTHESIS]` labels; codec logic stays separate from replay data (2026-12-21). |

## 7. Repository facts noted on 2026-12-21

- The repository was copied from Windows to macOS. `.venv/` is a **Windows** venv
  (`pyvenv.cfg` home `C:\Users\…`); it is per-machine and must be recreated, not copied.
- Text files checked out on Windows had CRLF working copies (index is LF); `.gitattributes`
  (`* text=auto`) now normalizes line endings on every platform. The community C# query
  sample formerly in `win_play/` was removed (third-party code; its packet layout is in
  `docs/protocol.md`).
- `STATUS.md` is the progress file (there is no `PROGRESS.md`).

## 8. Outstanding engineering tasks extracted from history

Tracked in `PLAN.md` (backlog). Summary: two-client verification of the round timer; decode
the HUD round-start record; GameSpy player/team records and dynamic counts; confirm the live
community master address; ISD1 archive format; Sabre Squadron executables; other maps / game
styles / map rotation from `mpmaplist.txt`; replace captured constants in join records with
understood fields; structured logging and graceful shutdown in `hd2server.server`.
