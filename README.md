# HD2 Server — Hidden & Dangerous 2 multiplayer server reimplementation

Independent, fan-made reimplementation of the Hidden & Dangerous 2 / Sabre Squadron
multiplayer server, targeting interoperability with original unmodified game clients.

## Status

Single-client LAN play verified on Windows; see `STATUS.md` (state, limitations) and
`PLAN.md` (milestones, backlog).

## Requirements

- Python 3.15 and [`uv`](https://docs.astral.sh/uv/)
- The server itself is pure Python (stdlib) and runs on Windows, macOS and Linux
  (verification status per OS: `docs/platforms.md`).
- Interop testing additionally needs the original game: native on Windows, CrossOver on
  macOS, Wine on Linux.

## Install

```bash
uv sync --extra dev
```

`.venv` is per machine; if it was copied from another OS, delete it and run `uv sync` again
(`uv run python -m hd2dev doctor` detects this).

## Run the standalone server

```bash
uv run python -m hd2server.server --port 31567 --name testgame
```

UDP ports: `base` (DirectPlay 8), `base + 1` (game session), `base + 3` (GameSpy query/QR2).
On multi-homed hosts bind the LAN address with `--host`. The server sends GameSpy QR2
heartbeats to `78.47.255.224:27900/UDP` every 60 s (`--heartbeat-interval`).

## Interop test harness (`hd2dev`)

```bash
uv run python -m hd2dev doctor                       # environment diagnostics
uv run python -m hd2dev command client -- -join 127.0.0.1 -port 31567   # dry run
uv run python -m hd2dev launch client -- -join 127.0.0.1 -port 31567
uv run python -m hd2dev stop client
```

Configuration via `HD2_*` environment variables or a git-ignored `.hd2dev.toml`
(`docs/platforms.md`). Manual procedure: `docs/runbooks/client-interop-test.md`.

## Quality gates

```bash
uv run python tools/check.py        # add --fix to apply Black/Ruff fixes first
```

## Development workflow (humans and AI agents)

- Rules: `AGENTS.md` (Claude Code reads it via `CLAUDE.md`; Hermes reads it natively).
- Process: `docs/workflows/lifecycle.md`; Hermes setup: `docs/workflows/hermes.md`.
- Start/resume: the `hd2-resume` skill, or follow lifecycle §4 manually.

## Layout

- `src/hd2server/` — the server (platform-independent).
- `src/hd2dev/` — development harness (platform detection, game runners, diagnostics).
- `tools/` — gate runner, workflow validator, skill sync.
- `tests/` — pytest suite.
- `docs/` — protocol spec, RE findings, decisions, workflows, knowledge, runbooks.

## Legal / provenance

Independent clean-room reimplementation for the fan community. It does not include or
redistribute any original game assets. Original game files are read-only reference material
and are never distributed.
