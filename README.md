# HD2 Server

An independent, clean-room reimplementation of the Hidden & Dangerous 2 / Sabre Squadron
dedicated multiplayer server, aiming at interoperability with original, unmodified game
clients. Written in Python using only the standard library.

## Status

Early development. Implemented and covered by tests:

- DirectPlay 8 host: LAN enumeration, reliable-layer handshake, connect-info exchange.
- HD2 game-session transport: record codec, join sequence, periodic ticks and heartbeat.
- GameSpy query responder and QR2 heartbeat/challenge to a community master.
- Parsers for `.dta` (ISD0) archives, `mpmaplist.txt` and `ServerLauncher.dat`.

Verified with a real client: one Windows client joined over LAN and stayed in game.
Not yet verified or implemented: multiple simultaneous clients, round timer, public
server-list visibility, other maps and game styles, Sabre Squadron specifics.
Details: [`STATUS.md`](STATUS.md) and [`PLAN.md`](PLAN.md).

## Platforms

The server runs wherever Python 3.15 runs. For interoperability testing the original
Windows game is run natively on Windows, with CrossOver on macOS and with Wine on Linux.
Verified versus expected support is tracked in [`docs/platforms.md`](docs/platforms.md).

## Prerequisites

- Python 3.15
- [uv](https://docs.astral.sh/uv/)
- For interop testing only: a local copy of the game, and CrossOver (macOS) or Wine (Linux)

## Quick start

```bash
uv sync --extra dev
uv run python -m hd2server.server --port 31567 --name testgame
```

The server uses UDP `port` (DirectPlay 8), `port + 1` (game session) and `port + 3`
(GameSpy). On hosts with several network interfaces, bind the LAN address with `--host`.

## Development

```bash
uv run python tools/check.py          # Black, Ruff, mypy, pytest, config validation
uv run python tools/check.py --fix    # apply formatting and autofixes first
uv run python -m hd2dev doctor        # check the local environment and game setup
```

## Local game installation

Place your own copy of the game in `game/` (the folder that contains `HD2.exe`), or point
`HD2_GAME_DIR` at it. The directory is excluded from version control; never commit game
files. Launch it through the test harness:

```bash
uv run python -m hd2dev launch client --check-alive 20
uv run python -m hd2dev stop client
```

Runner settings (`HD2_*` variables or a local `.hd2dev.toml`) are described in
[`docs/platforms.md`](docs/platforms.md).

## Documentation

- [`AGENTS.md`](AGENTS.md): project rules for contributors and AI agents
- [`docs/protocol.md`](docs/protocol.md): network protocol specification
- [`docs/reverse-engineering.md`](docs/reverse-engineering.md): findings with evidence
- [`docs/workflows/lifecycle.md`](docs/workflows/lifecycle.md): development process
- [`docs/workflows/live-game-validation.md`](docs/workflows/live-game-validation.md): testing with the running game
- [`docs/runbooks/client-interop-test.md`](docs/runbooks/client-interop-test.md): real-client test procedure

## Legal

This is an unofficial fan project, not affiliated with the game's developers or
publishers. It contains no original game code or assets; you need your own copy of the
game for interoperability testing. `pyproject.toml` declares the MIT license; a license
file has not been added yet.
