# STATUS.md — current state

Updated: 2026-12-18

## Operating model (multi-agent)

Supervisor distributes work to specialist subagents. Model routing via the
`advanced-delegation` plugin (`delegation.backend: model_map`):

| Route   | Provider     | Model           | Roles                                   |
|---------|--------------|-----------------|-----------------------------------------|
| deepseek| deepseek     | deepseek-v4-pro | Supervisor, Designer, Reverse Engineer, Tester |
| codex   | openai-codex | gpt-6.2-sol     | Python Developer, Computer Operator     |

NOTE: the `model_map` backend was switched on 2026-12-18; the route change takes
effect for NEW sessions. Until then, subagents may still inherit the old
`delegation.model` (gpt-6.2-sol). Verify each child's self-reported model.

## Task registry

| ID  | Owner            | Status     | Notes |
|-----|------------------|------------|-------|
| RE-1| Reverse Engineer | DISPATCHED | Decode captured DP8 handshake frames → wire-format spec (deleg_711261a0) |
| QA-1| Tester           | DISPATCHED | Test-coverage gap analysis for net/ layer (deleg_711261a0) |
| DEV-1| Python Developer | QUEUED     | Fix reliable.py to match decoded frame format (waits on RE-1) |
| DSG-1| Designer         | QUEUED     | Architecture review of net/ + Reliable-fix spec (waits on RE-1) |

## Done (cumulative)

- M0 scaffolding; M1 config/file-format parsers (`.dta` ISD0, `mpmaplist.txt`,
  `ServerLauncher.dat`, CLI) — 19 tests.
- M2 prerequisite: DirectPlay 8 wire protocol = MS Open Specs [MC-DPL8R]/[MC-DPL8CS].
- M3 GameSpy: query packet `FE FD 00 CORY FF FF FF`, query port = game port + 3,
  null-separated response captured byte-for-byte; `net/gamespy.py` reproduces it
  exactly. Masterlist `78.47.255.224` (RpR) patched into the 4 exes
  (originals in `backup_original_exes/`).
- **DP8 session handshake captured (IPv4)** between original client (60207) and
  original server (31568) after disabling IPv6 — see
  `docs/reference/session-handshake.md` and `captures/hd2_v4_loopback.pcapng`.
- `net/reliable.py` bControl flag values corrected (RETRY=0x02, KEEPALIVE=0x04,
  rest marked [VERIFY] against the capture).

## In progress

- Decoding the captured session frames: the client's 12-byte frame
  `40 ff fe cc 05 bc e8 f2 fa bc 28 00` (bCommand 0x40 = USER_1, neither DATA nor
  CFRAME) does not match a standard CONNECT CFRAME (0x88) — the central open
  question for completing the Reliable layer (RE-1 in flight).

## Blockers

- None blocking. Model routing to deepseek subagents requires a new session to
  take effect; in the current session children may run on gpt-6.2-sol.

## Next actions

1. Apply RE-1's decoded frame spec: fix `net/reliable.py` (DEV-1, codex route).
2. Tester writes byte-exact frame tests from the capture (after RE-1).
3. Re-run the client join test to confirm the handshake completes.
4. M4: reverse the game's higher-level message payloads.

## Known limitations (honest scope)

- No end-to-end client interop yet — the Reliable-layer handshake is not yet
  reproduced by the reimplementation.
- ISD1 (Sabre Squadron patch) archive format not yet reversed.
- Game session payloads (M4) unverified.
