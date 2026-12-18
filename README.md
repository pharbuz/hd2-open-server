# HD2 Server — Hidden & Dangerous 2 multiplayer server reimplementation

Independent, fan-made reimplementation of the Hidden & Dangerous 2 / Sabre Squadron
multiplayer server, targeting interoperability with original unmodified game clients.

## Status

Early stage — see `STATUS.md`, `PLAN.md`, `docs/reverse-engineering.md`.

## Requirements

- Windows
- Python 3.15 (`uv` recommended)
- `uv` for environment management

## Install

```bash
uv venv --python 3.15 .venv
uv sync
```

## Run the standalone server

```bash
uv run python -m hd2server.server --port 31567 --name testgame
```

The server sends GameSpy QR2 registration to `78.47.255.224:27900/UDP` and
listens for replies and browser queries on UDP `base + 3` (31570 by default).
The heartbeat interval defaults to 60 seconds (`--heartbeat-interval`). Ensure
UDP `base`, `base + 1`, and `base + 3` are reachable through any firewall or NAT
for internet play. The game browser must be configured to use the community master.

## Quality gates

```bash
uv run black --check .
uv run ruff check .
uv run mypy
uv run pytest
```

## Layout

- `src/hd2server/` — the reimplementation.
- `tests/` — pytest suite.
- `docs/` — reverse-engineering findings and protocol spec.

## Legal / provenance

This project is an independent clean-room reimplementation for the fan community.
It does not include or redistribute any original game assets. Original game files are
treated as read-only reference material and are never distributed.
