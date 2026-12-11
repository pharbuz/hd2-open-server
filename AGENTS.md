# AGENTS.md — persistent project instructions

Reimplementation of the Hidden & Dangerous 2 (HD2) + Sabre Squadron dedicated multiplayer
server, interoperable with original unmodified game clients.

## Mission

Working software, not analysis. Deliver maximum verified scope. Do not stop at a plan.

## Hard constraints

- **Runtime:** Python 3.15 (installed: `C:\Users\Paweł\scoop\shims\python3.exe` = 3.15.3).
  Do not change the target version without justification and user notification.
- **Platform:** Windows.
- **Tooling:** `uv` (env/deps), `.venv` isolated env, `pyproject.toml` for config.
  Formatter: **Black** (lead). Linter: **Ruff** (complementary, no conflicts).
  Types: **mypy** (strict, no global disables). Tests: **pytest**.
- **Original game files are READ-ONLY reference.** Never modify/overwrite/delete files under
  `Hidden & Dangerous 2/`. Make working copies when needed.
- **Reimplementation code lives OUTSIDE the game directory** (repo root `C:\hd2_multi`).
- **No copying decompiled code into the project; no redistributing original game assets.**
- Do not weaken system security, bypass permission limits, or upload original files to
  external services without user consent.
- Do not push the repo to external services without user consent (local commits only).

## Style

- KISS / YAGNI. Stdlib-first. Minimal dependencies. No speculative abstractions.
- Explicit, debuggable behavior. Validate network input.
- Type annotations everywhere; narrow, justified mypy exceptions only.
- **Code, technical names, comments, and project docs are in English.**
- **Communication with the user is in Polish.**

## Files that keep the project alive between sessions

- `AGENTS.md` — this file (instructions, requirements, constraints, verification procedure).
- `PLAN.md` — milestones, dependencies, acceptance criteria.
- `STATUS.md` — current state, done, blockers, next actions.
- `docs/reverse-engineering.md` — technical findings WITH evidence (offsets, strings, refs).
- `docs/protocol.md` — confirmed protocol/message spec.
- `README.md` — install, configure, run, test, limitations.

Keep them up to date before ending a session. Avoid duplicating info across docs.

## Verification gates (run for real, never report un-run tests)

```bash
uv run black --check .
uv run ruff check .
uv run mypy
uv run pytest
```

## Confidence labels for RE findings

- `[CONFIRMED: static]` / `[CONFIRMED: experiment]` / `[CONFIRMED: community]`
- `[HYPOTHESIS]` (must be verified before it drives implementation)
- `[UNKNOWN]` (unresolved)

## Known confirmed architecture (see docs/reverse-engineering.md for evidence)

- All game binaries: PE32 x86, MSVC, not stripped (symbols present).
- Networking: WSOCK32.dll (WinSock 1.1) + a DirectPlay-8-style message layer
  (`DPN_MSGID_*` message ids present in both server and client).
- Server discovery: GameSpy protocol (`%s.master.gamespy.com`, challenge/response).
- `rw_data.dll` = `.dta` archive library (exports `dta*`, magic `ISD0`/`ISD1`).
- `ServerLauncher.exe` = GUI launcher: reads `.cfg`, `mpmaplist.txt`, checks port via
  raw `bind`, then `CreateProcessA` launches `HD2DS.exe` / `HD2DS_SabreSquadron.exe`.
- Game styles seen: deathmatch, cooperative, teamplay, occupation (+ "hd2multiplayer").
