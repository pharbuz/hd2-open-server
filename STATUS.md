# STATUS.md — current state

Updated: 2026-12-18

## Operating model (multi-agent)

Supervisor distributes work to specialist subagents. Model routing via the
`advanced-delegation` plugin (`delegation.backend: model_map`):

| Route   | Provider     | Model           | Roles                                   |
|---------|--------------|-----------------|-----------------------------------------|
| deepseek| deepseek     | deepseek-v4-pro | Supervisor, Designer, Reverse Engineer, Tester |
| codex   | openai-codex | gpt-6.2-sol     | Python Developer, Computer Operator     |

NOTE: the `model_map` backend was switched on 2026-12-18; it takes effect for NEW
sessions. In the current session subagents run on gpt-6.2-sol (the prior
`delegation.model`). Verify each child's self-reported model.

## Task registry

| ID    | Owner            | Status     | Notes |
|-------|------------------|------------|-------|
| RE-1  | Reverse Engineer | DONE       | Decoded handshake frames → wire-format spec. Handshake is on 2302↔31567 and COMPLETES. |
| QA-1  | Tester           | DONE       | Test-coverage gap analysis for net/ layer. |
| DEV-1 | Python Developer | DONE       | Fixed reliable.py (ControlFlag, CFRAME/DATA classification, SackFrame, keepalive session_id) — 49 tests. |
| DEV-2 | Python Developer | DONE       | Implemented 0xC2 SendConnectInfo in core.py — byte-exact vs frame 185 (57 tests). |
| DEV-3 | Python Developer | DONE       | Built DP8Host (asyncio UDP) — completes Reliable+Core handshake (59 tests, incl. loopback integration). |
| DEV-4 | Python Developer | DONE       | DP8 LAN enumeration responder (00 02 → 00 03) on the host socket, byte-accurate vs capture (61 tests). |
| DSG-1 | Designer         | QUEUED     | Architecture review (deferred; changes so far are small and focused). |

## Done (cumulative)

- M0 scaffolding; M1 config/file-format parsers (`.dta` ISD0, `mpmaplist.txt`,
  `ServerLauncher.dat`, CLI).
- M2 prerequisite: DirectPlay 8 wire protocol = MS Open Specs [MC-DPL8R]/[MC-DPL8CS].
- M3 GameSpy: query `FE FD 00 CORY FF FF FF`, query port = game port + 3,
  null-separated response captured byte-for-byte; `net/gamespy.py` reproduces it
  exactly. Masterlist `78.47.255.224` (RpR) patched into the 4 exes.
- **DP8 session handshake captured (IPv4) and fully decoded** — see
  `docs/reference/session-handshake.md`. The Reliable handshake (CONNECT→CONNECTED),
  KeepAlive, Core connect (0xC1→0xC2→0xC3) and SACK are all byte-mapped on
  `2302↔31567` (the enumeration socket pair). `net/reliable.py` now reproduces the
  wire format byte-exactly (49 tests incl. capture fixtures).
- `net/core.py` 0xC1 (ConnectInfo) verified against the captured frame (name,
  flags, GUIDs decode correctly).

## In progress

- 0xC2 (DN_SEND_CONNECT_INFO, server → client) decode + implementation in
  `net/core.py` (DEV-2 in flight). The 0xC2 response is the server's connect-info
  reply (dwReplyOffset 0xE8, session description + name table + app description).

## Blockers

- None blocking. Model routing to deepseek subagents requires a new session.

## Next actions

1. Apply DEV-2 (0xC2 implementation), then verify against the capture.
2. Build the DP8 host server (UDP listener + Reliable handshake + Core connect) so
   the reimplementation actually completes the handshake with a real client.
3. Re-run the client join test against the reimplemented host.
4. M4: reverse the game's higher-level message payloads.

## Known limitations (honest scope)

- No end-to-end client interop yet — the reimplementation does not yet host a
  session; the wire formats are confirmed but not yet wired into a running server.
- ISD1 (Sabre Squadron patch) archive format not yet reversed.
- Game session payloads (M4) unverified.
