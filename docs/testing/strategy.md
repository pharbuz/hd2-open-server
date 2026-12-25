# Test strategy

| Level | What | Where | Runs in CI |
|---|---|---|---|
| Unit | codecs, parsers, state machines, pure helpers | `tests/*/test_*.py` | yes (3 OSes) |
| Capture replay | byte-exact encode/decode against frames captured from the original game, embedded as hex in tests or `docs/reference/` | `tests/directplay/test_*_capture.py`, `tests/session/test_datagram.py`, `test_gamespy.py` | yes |
| Loopback integration | real asyncio UDP sockets on `127.0.0.1` with ephemeral ports | `tests/directplay/test_host.py`, `test_enum.py`, `test_gamespy_master.py` | yes |
| Real-file fixtures | parsers against the original game files | skipped unless the game dir is present (`HD2_GAME_DIR` or repo copy) | no (no game files in CI) |
| Workflow config | agent/skill/settings/docs consistency | `tests/dev/test_workflow_config.py`, `tools/validate_workflow.py` | yes |
| Dev harness | platform detection, discovery, launch commands (pure) | `tests/dev/test_hd2dev.py` | yes |
| Live game / real client interop | game running; original client joins our server | `docs/workflows/live-game-validation.md` (policy) + `docs/runbooks/client-interop-test.md` | no |

Rules:
- Deterministic: no external network, no fixed ports in automated tests, no sleeps longer than
  necessary for loopback delivery, no dependence on wall-clock dates.
- A protocol change needs a byte-exact test from evidence before it is integrated.
- Regression: every fixed defect gets a test that fails without the fix.
- Skips must state their reason; skipping to get green needs a recorded decision in `STATUS.md`.
- The single entry point is `uv run python tools/check.py`.
