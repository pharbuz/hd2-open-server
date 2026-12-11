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
