# ADR 0002 — Cross-platform game runner and environment discovery

- Status: accepted
- Date: 2026-12-21

## Context

Interoperability testing needs the original Windows game (client `HD2.exe`, original
dedicated server `HD2DS.exe`) next to our server. Developers use Windows (native), macOS
(CrossOver) and Linux (Wine). History showed Windows-only paths hard-coded in instructions and
in `tests/conftest.py`, and repeated time loss from launching GUI programs from a non-interactive
session (Windows Session 0) and from capturing on the wrong network interface.

The reimplemented server itself is pure Python (stdlib asyncio UDP) and needs no game files.

## Decision

- A separate package `src/hd2dev/` (stdlib only) holds all platform-specific logic:
  platform detection, game-directory and runner discovery, launch-command construction,
  process start/stop of processes it started, port checks, and JSON-lines diagnostic logging.
  `src/hd2server/` must never import `hd2dev` (enforced by `tools/validate_workflow.py`).
- Runner strategies: `native` (Windows), `crossover` (macOS, `wine --bottle <name> --cx-app`),
  `wine` (Linux/macOS, `WINEPREFIX` + `wine`).
- Configuration precedence: CLI flags > environment variables (`HD2_*`) > optional local
  `.hd2dev.toml` (git-ignored) > discovery > failure with an actionable message.
  No usernames, install paths or bottle names in tracked files. Discovery may *find* a
  CrossOver bottle by scanning for `HD2.exe`, but only uses it when the match is unique.
- Launch-command construction is a pure function (unit tested on every OS); actually
  launching is a separate, explicit CLI action.
- `tests/conftest.py` falls back to the repo-relative game directory, so real-file tests run
  wherever the (git-ignored) game copy exists.

## Consequences

- The same commands work on all three OSes; only configuration differs.
- Compatibility claims are tracked per platform in `docs/platforms.md` as verified vs expected.
- Network behaviour under CrossOver/Wine (DirectPlay 8 inside Wine) is a separate, unverified
  question; the runner does not hide it.
