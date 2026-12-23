# Live game validation policy (authoritative)

This is the single source for when and how the original game must be running. Other files
link here instead of restating it.

## Scope

Applies to every task that needs **live behavioural observations** or **runtime
interoperability validation**: wire-behaviour changes that must be confirmed with a real
client, new captures from the original client or dedicated server, and any claim of the form
"works with the game". Pure code, unit-test, capture-replay and documentation tasks do not
need a running game.

Authorized use only: the local installation in `game/` (or `HD2_GAME_DIR`), local processes,
and localhost/LAN peers the user controls. Never third-party servers.

## Execution environment

| Platform | Method | Runner (`HD2_RUNNER`) |
|---|---|---|
| Windows | native execution, interactive desktop session | `native` |
| macOS | CrossOver | `crossover` |
| Linux | Wine | `wine` |

## Required pre-flight (before the live part of the task)

1. Installation exists: `uv run python -m hd2dev doctor` → `game_dir` OK.
2. OS detected and runner available: `doctor` → `platform` and `runner` OK.
3. Launch: `uv run python -m hd2dev launch client --check-alive 20` (or `original-server`).
   Exit 0 means the process survived 20 s; exit 3 means it died (log tail is printed).
4. Confirm operational — at least one positive signal **observed in this session**:
   - the game's `game/Log.txt` was updated by this launch and shows engine initialization;
   - for the dedicated server, its UDP ports are bound (`doctor` shows them in use);
   - a screenshot/visual check by a human or an explicitly enabled desktop agent.
   Process survival alone is reported as "started", not "operational".
5. Get past the intro before interacting with the menu: after launch the client plays an
   intro made of several consecutive parts (splash screens and movies). Skip each part with
   the **Esc** key, pressing it once per part until the main menu appears.
   How to operate the game: skill `hd2-operate-game` (`.agents/skills/hd2-operate-game/SKILL.md`).
6. Stop what you started when done: `uv run python -m hd2dev stop <program>`
   (`status <program>` reports whether it is still running).

## Bounded troubleshooting (max 3 attempts, then block)

Allowed, reversible, local actions: read `logs/<program>.log` and `game/Log.txt`; check the
runner settings (`HD2_*`, `.hd2dev.toml`); retry with the documented arguments; stop stale
processes this harness started; try the other executable variant (`--sabre`); change the
per-launch virtual desktop size (`HD2_VIRTUAL_DESKTOP`, CrossOver default `1024x768`); for
CrossOver, launch with `--no-update` (the harness default). Consult `docs/platforms.md` caveats and
`docs/knowledge/history.md` §6 (known failure modes).

Not allowed without explicit user approval: changing system or network settings (firewall,
adapters, IPv6), installing software, modifying CrossOver bottles/Wine prefixes or the game
files, disabling security controls, contacting external services.

## If the game cannot be made operational

1. Stop: do not retry beyond the budget.
2. Record a blocker in `STATUS.md` (template: `docs/workflows/lifecycle.md` §6) with the
   commands run, exit codes, log tails, and each corrective action attempted.
3. Keep completed work committed; mark the dependent validation as **blocked**, not passed.
4. Tell the user in the final report, then continue with tasks that do not need the game.

## Reporting rules

- Never fabricate or extrapolate runtime observations.
- State the verification level of every claim: unit / capture replay / game started /
  game operational / real-client interop (per `docs/runbooks/client-interop-test.md`).
- Record results with platform, runner, commit and date.
