# STATUS.md — current state

Updated: 2026-12-11

## Done
- M0 scaffolding: git repo, `.gitignore`, `pyproject.toml` (py3.15, black/ruff/mypy/pytest),
  `docs/`, `AGENTS.md`, `PLAN.md`, `STATUS.md`, `README.md`.
- Environment discovery: Python 3.15.3 + uv 0.13.14 + git + Scoop available.
  radare2 (`r2`/`rabin2`), `file`, `7z`, `sqlite3`, Wireshark/tshark available.
  Ghidra, LLVM, binwalk NOT installed (binwalk zip present in repo root).
- Binary inventory: all PE32 x86, MSVC, not stripped (symbols present).
- Confirmed networking stack: WSOCK32.dll + DirectPlay-8 message layer; GameSpy for
  server discovery. `rw_data.dll` = `.dta` archive library (ISD0/ISD1).
- `ServerLauncher.exe` behavior: reads `.cfg`/`mpmaplist.txt`, port-check via bind,
  launches `HD2DS.exe` via CreateProcessA.

## In progress
- M1: config/format parsers.

## Blockers
- None requiring user input yet.

## Next actions
1. Write M1 parsers with real-file fixtures + tests (TDD).
2. Set up `.venv` (uv, py3.15) and run quality gates.
3. Deep RE of DirectPlay-8 framing (delegate) and GameSpy query (delegate).
4. Expand `docs/reverse-engineering.md` with evidence as it is gathered.
